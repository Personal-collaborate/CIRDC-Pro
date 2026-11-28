"""Exercise the two independent FTS indexes through the mounted reader routes."""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from starlette.applications import Starlette
from starlette.testclient import TestClient
from test_cnki_reader import cnki_catalog as cnki_catalog  # noqa: PLC0414 - pytest fixture re-export
from test_cnki_reader import native_rows
from test_cnki_resources_web import _rehash
from test_cnki_resources_web import reading as reading  # noqa: PLC0414 - pytest fixture re-export
from test_web_fulltext import body_site as body_site  # noqa: PLC0414 - pytest fixture re-export
from test_web_fulltext import providers

from cirdc.web import cnki, fulltext
from cirdc.web import cnki_fulltext as ft
from cirdc.web.app import create_app
from cirdc.web.cnki_bundle.builder import build_bundle

BODY = ('<h2 id="design">Bandgap Reference</h2><ul><li><p>设计带隙基准源'
        '<span class="doc-math">x+1</span>与其他电路。</p></li></ul>'
        '<p>Measured Ｂａｎｄｇａｐ reference.</p><figcaption>Bandgap Reference 电流</figcaption>')


@pytest.fixture
def library(reading):
    catalog, _, first, version = reading
    _rehash(first, version, "content.html", BODY.encode())
    second = first.parents[1] / "CMFD" / "1023718402.nh"
    shutil.copytree(first, second)
    manifest = json.loads((second / "manifest.json").read_text())
    manifest.update(cnki_id="CMFD:" + second.name, db_code="CMFD", item_key=second.name, paper_id=None)
    (second / "manifest.json").write_text(json.dumps(manifest))
    _rehash(second, version, "content.html", b"<p>English only Bandgap Reference.</p>")
    return catalog, first, second, version


def test_sync_cli_replacement_and_cleanup(library, tmp_path):
    catalog, first, second, _ = library
    profile = tmp_path / "reader.json"
    profile.write_text(json.dumps(catalog.config))
    path = ft.fulltext_path(catalog.config)
    assert path.name == "cnki-fulltext.sqlite"
    def cli(*args):
        return json.loads(subprocess.check_output(
            [sys.executable, "-m", "cirdc.web.cnki_fulltext", "--config", str(profile), "sync", *args],
            env={**os.environ, "PYTHONPATH": str(Path(ft.__file__).resolve().parents[2])}))
    assert cli() == {'status': "complete", 'indexed': 2, 'unchanged': 0, 'removed': 0, 'documents': 2, 'passages': 5, 'path': str(path)}
    assert ft.sync(profile)["unchanged"] == 2
    assert cli("--force")["indexed"] == 2
    (second / "derived" / "v2").mkdir()
    (second / "derived" / "v2" / "content.html").write_text("<p>replacement</p>")
    m = json.loads((second / "manifest.json").read_text())
    m["active_render_id"] = "v2"
    (second / "manifest.json").write_text(json.dumps(m))
    assert ft.sync(profile)["indexed"] == 1
    assert ft.paper_passages(catalog.config, 2, q="bandgap reference")["total"] == 0
    assert ft.paper_passages(catalog.config, 2, q="replacement")["version"] == "v2"
    with sqlite3.connect(catalog.config["index_path"]) as db:
        db.execute("UPDATE documents SET deleted=1 WHERE id=2")
    assert ft.sync(profile)["removed"] == 1
    m = json.loads((first / "manifest.json").read_text())
    m.update(reading_state="failed", resources={})
    (first / "manifest.json").write_text(json.dumps(m))
    result = ft.sync(profile)
    assert (result["removed"], result["documents"], result["passages"]) == (1, 0, 0)
    assert ft.status(catalog.config)["synced_at"]
    assert not (path.parent / "fulltext.sqlite").exists()


def test_builder_hook_and_manifest_only_sync(reading, tmp_path):
    catalog, _, target, version = reading
    path = tmp_path / "configured.sqlite"
    result = build_bundle(tmp_path / "p.pdf", catalog.config["raw_root"], {"cnki_id": "CDFD:" + target.name, "paper_id": 1},
                          mineru_output=tmp_path / "mineru", fulltext_sqlite_path=path)
    cfg = {"raw_root": catalog.config["raw_root"], "fulltext_sqlite_path": str(path)}
    assert result["manifest"]["active_render_id"] == version
    assert ft.paper_passages(cfg, 1, q="formula")["total"] == 1
    assert ft.sync(cfg)["unchanged"] == 1
    (target / "derived" / version / "content.html").unlink()
    assert ft.sync(cfg)["removed"] == 1
    assert ft.fulltext_path({"raw_root": str(tmp_path)}) == tmp_path / "cnki-fulltext.sqlite"


def test_search_filter_order_and_parity(library):
    catalog, _, _, version = library
    ft.sync(catalog.config)
    paths = [Path(catalog.config["index_path"]), ft.fulltext_path(catalog.config)]
    before = [p.read_bytes() for p in paths]
    with TestClient(Starlette(routes=cnki.routes(catalog))) as client:
        def search(**options):
            response = client.get("/api/cnki/papers", params={"field": "body", "q": "带隙基准", **options})
            assert response.status_code == 200, response.text
            return response.json()
        result = search(limit=1)
        first = result["items"][0]
        assert result["scope"] == "fulltext" and result["total"] == 2
        assert first["number"] == "1" and first["match_count"] == first["passage_total"] == 4
        assert [r["ordinal"] for r in first["passages"]] == [1, 2, 3]
        assert search(cursor=result["next_cursor"])["items"][0]["number"] == "2"
        assert search(view="top")["items"][0]["position"] == 1
        assert search(view="top")["next_cursor"] is None
        assert search(terms="exact")["items"][0]["match_count"] == 1
        assert search(totals="only")["items"] == [] and search(totals="defer")["total"] is None
        options = {'degree': "doctoral", 'institution': "交通", 'major': "微电子", 'advisor': "王立新", 'clc': "TN432",
                       'year_from': 2024, 'year_to': 2024, 'has_fulltext': "1"}
        assert search(**options)["total"] == 1
        taxonomy = {"inst_tiers": "cas_ic,me_9", "inst_any": "上海交大,复旦大学", "ic_tracks": "rf_mmwave,analog_power"}
        filtered = search(**taxonomy)
        assert filtered["total"] == 1
        assert filtered["items"][0]["ic_tracks"][0] == {"key": "rf_mmwave", "is_primary": True}
        assert search(**{**taxonomy, "ic_tracks": "memory"})["total"] == 0
        for key, value in {'degree': "master", 'institution': "清华", 'major': "unmatched", 'advisor': "王", 'clc': "ZZ",
                               'year_from': 2025, 'year_to': 2023, 'has_fulltext': "0"}.items():
            filters = dict(options)
            if key == "year_from":
                filters.pop("year_to")
            if key == "year_to":
                filters.pop("year_from")
            assert search(**{**filters, key: value})["total"] == 0
        url = "/api/cnki/papers/1/passages"
        page = client.get(url, params={"q": "带隙基准", "limit": 2}).json()
        assert page["next_offset"] == 2 and page["state"] == "indexed"
        all_hits = page["items"] + client.get(url, params={"q": "带隙基准", "offset": 2}).json()["items"]
        assert page["total"] == len(all_hits) == 4
        assert {"带隙基准", "带 隙 基 准", "bandgap reference"} <= set(page["query"]["alternatives"][0])
        for hit, leaf in zip(all_hits, fulltext.passages(BODY)):
            assert {k: hit[k] for k in leaf} == leaf
            assert hit["version"] == version and hit["fingerprint"] == fulltext.fingerprint(leaf["text"])
            assert hit["excerpt"] == {"text": hit["snippet"], "highlights": hit["highlights"]}
        assert "⋯" in all_hits[1]["text"] and all_hits[1]["section_id"] == "design"
        assert all_hits[1]["highlights"] == [[2, 7]]
        assert all_hits[2]["highlights"] == [[9, 26]]
        for bad in ({"offset": -1}, {"limit": 201}, {"q": "a"*601}, {"terms": "bad"}):
            assert client.get(url, params=bad).status_code == 422
        assert client.get("/api/cnki/papers/999/passages").status_code == 404
    assert [p.read_bytes() for p in paths] == before
    assert not list(paths[1].parent.glob(paths[1].name + "-*"))


def test_missing_index_validation(cnki_catalog):
    config = cnki_catalog.config
    assert ft.status(config) == {'enabled': False, 'phase': "missing", 'documents': 0, 'passages': 0, 'synced_at': None}
    assert ft.paper_passages(config, 1, q="ADC")["state"] == "disabled"
    for q in ("", "a"*600):
        assert cnki_catalog.search(q, field="body")["items"] == []
        with pytest.raises(ValueError, match="invalid_cursor"):
            cnki_catalog.search(q, field="body", cursor="invalid")
    for q in ("a"*601, "!!!"):
        with pytest.raises(ValueError, match="invalid_query"):
            cnki_catalog.search(q, field="body")
    assert not ft.fulltext_path(config).exists()


@pytest.mark.parametrize("concept", cnki.CONCEPTS, ids=lambda c: c["id"])
def test_all_bilingual_concepts(concept, tmp_path):
    path = tmp_path / "cnki-fulltext.sqlite"
    with sqlite3.connect(path) as db:
        ft.initialize(db)
        ft.index_paper(db, paper_id=1, cnki_id="CNKI:forms", render_version="v1",
                       html="".join(f"<p>{form}</p>" for form in concept["forms"]))
    forms = concept["forms"]
    for form in forms:
        hits = ft.paper_passages({"fulltext_sqlite_path": path}, 1, q=form)
        assert [h["text"] for h in hits["items"]] == forms
        assert all(h["highlights"] for h in hits["items"])


def test_real_mixed_unified_body_http(library, body_site, tmp_path, monkeypatch):
    catalog, _, _, _ = library
    cfg, provider = body_site
    provider.documents["203"] = ("v1", "<p>A bandgap reference for a sensor.</p>")
    fulltext.run_fulltext_index(cfg, once=True, providers=providers(provider))
    ft.sync(catalog.config)
    profile = tmp_path / "unified.json"
    profile.write_text(json.dumps(catalog.config))
    monkeypatch.setenv("CIRDC_CNKI_READER_CONFIG", str(profile))
    paths = [Path(catalog.config["index_path"]), ft.fulltext_path(catalog.config),
             fulltext.path(), fulltext.path().with_name("search.sqlite")]
    with TestClient(create_app(cfg, reader_auth="public")) as client:
        before = [p.read_bytes() for p in paths]
        url = "/api/search/unified"
        args = {'field': "body", 'q': "带隙基准"}
        sole = client.get(url, params={**args, "sources": "cnki"}).json()
        assert sole["fulltext"]["documents"] == sole["total"] == 2
        def mixed(**opts):
            return client.get(url, params={**args, "sources": "ieee,cnki", **opts}).json()
        both = mixed()
        assert both["total"] == 3 and both["fulltext"]["documents"] == 5
        assert [(p["source"], p["rrf_rank"]) for p in both["items"]] == [("cnki", 1), ("ieee", 1), ("cnki", 2)]
        assert mixed(terms="exact")["sources"]["ieee"]["total"] == 0
        assert [p.read_bytes() for p in paths] == before


def test_body_native_filters_and_metric_sort(library):
    catalog, *_ = library
    native_rows(catalog)
    ft.sync(catalog.config)
    def search(**options):
        return catalog.search("带隙基准", field="body", **options)
    assert [row["paper_id"] for row in search(sort="downloads")["items"]] == ["2", "1"]
    assert [row["paper_id"] for row in search(sort="cited")["items"]] == ["1", "2"]
    options = dict(sort="downloads", cnki_flag="highly_cited,excellent", fund_filter="nsfc",
                   special_topic="射频", inst_tiers="me_9", inst_any="上海交大", ic_tracks="rf_mmwave")
    result = search(**options)
    assert result["total"] == 1 and result["items"][0]["paper_id"] == "1"
    assert result["items"][0]["ic_tracks"][0] == {"key": "rf_mmwave", "is_primary": True}
    assert search(**{**options, "ic_tracks": "memory"})["total"] == 0
