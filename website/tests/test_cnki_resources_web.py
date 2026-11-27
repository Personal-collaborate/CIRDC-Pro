"""Synthetic reading bundles served through the real read-only CNKI routes."""
import hashlib
import json
from pathlib import Path

import pymupdf as fitz
import pytest
from starlette.applications import Starlette
from starlette.testclient import TestClient
from test_cnki_reader import cnki_catalog as cnki_catalog  # noqa: PLC0414 - pytest fixture re-export

from cirdc.web import cnki, cnki_resources
from cirdc.web.cnki_bundle.builder import build_bundle, safe_item_key


def _pdf(path):
    with fitz.open() as pdf:
        for _ in range(3):
            page = pdf.new_page(width=200, height=240)
            page.insert_text((20, 30), 'Synthetic PDF')
        pdf.set_toc([[1, 'Introduction', 2]])
        pdf.save(path)


@pytest.fixture
def reading(cnki_catalog, tmp_path):
    source, output, raw = tmp_path / 'p.pdf', tmp_path / 'mineru', tmp_path / 'raw'
    _pdf(source)
    output.mkdir()
    blocks = [{'type': 'text', 'page_idx': 1, 'text': 'Introduction', 'text_level': 1},
              {'type': 'text', 'page_idx': 1, 'text': r'A formula $x+1$ and [1].'},
              {'type': 'image', 'page_idx': 1, 'bbox': [0, 0, 500, 500], 'image_caption': ['Synthetic image']}]
    (output / 'content_list.json').write_text(json.dumps(blocks))
    paper = {'cnki_id': 'CDFD:1024839201.nh', 'paper_id': 1}
    result = build_bundle(source, raw, paper, mineru_output=output)
    provider = cnki_resources.LocalBundleProvider(raw)
    cnki_catalog.resources = provider
    cnki_catalog.config['raw_root'] = str(raw)
    target = Path(result['bundle'])
    return cnki_catalog, provider, target, result['manifest']['active_render_id']


def _rehash(target, version, relative, data):
    path = target / 'derived' / version / relative
    path.write_bytes(data)
    manifest = json.loads((target / 'manifest.json').read_text())
    manifest['renders'][version][relative] = hashlib.sha256(data).hexdigest()
    (target / 'manifest.json').write_text(json.dumps(manifest))


def _snapshot(path):
    return {str(p.relative_to(path)): (p.stat().st_size, p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
            for p in path.rglob('*') if p.is_file()}


def test_ready_bundle_document_body_assets_pdf_headers_ranges_and_gets_never_write(reading, monkeypatch, tmp_path):
    catalog, _provider, target, version = reading
    import subprocess

    import requests
    def forbidden(*a, **k):
        pytest.fail('A GET attempted acquisition or a subprocess')
    monkeypatch.setattr(subprocess, 'run', forbidden)
    monkeypatch.setattr(requests.Session, 'request', forbidden)
    before = _snapshot(tmp_path)
    with TestClient(Starlette(routes=cnki.routes(catalog))) as client:
        state = client.get('/api/cnki/papers/1/resources').json()
        assert state['state'] == 'ready' and state['reading_ready']
        assert state['resources']['pdf']['reader_url'] == '/api/cnki/papers/1/pdf/reader'
        doc = client.get('/api/cnki/papers/1/document').json()['document']
        assert doc['version'] == version and doc['toc'][0]['title'] == 'Introduction'
        assert str(target) not in json.dumps(doc)
        body = client.get(doc['body_url'])
        assert body.status_code == 200 and 'data-copy-tex="x+1"' in body.text and 'data-citation-order="1"' in body.text
        assert body.headers['cache-control'] == 'private, max-age=31536000, immutable'
        assert client.get(doc['body_url'], headers={'If-None-Match': body.headers['etag']}).status_code == 304
        asset = client.get('/api/cnki/papers/1/assets/fig_0001.png', params={'version': version})
        assert asset.status_code == 200 and asset.content.startswith(b'\x89PNG')
        assert asset.headers['content-type'] == 'image/png'
        pdf = client.get('/api/cnki/papers/1/files/pdf')
        assert pdf.status_code == 200 and pdf.content.startswith(b'%PDF-')
        assert pdf.headers['content-type'] == 'application/pdf' and pdf.headers['content-disposition'].startswith('inline;')
        partial = client.get('/api/cnki/papers/1/files/pdf', headers={'Range': 'bytes=0-9'})
        assert partial.status_code == 206 and partial.content == pdf.content[:10]
        assert partial.headers['content-range'].startswith('bytes 0-9/')
        assert client.get('/api/cnki/papers/1/files/pdf', headers={'Range': 'bytes=-10'}).content == pdf.content[-10:]
        head = client.head('/api/cnki/papers/1/files/pdf')
        assert head.status_code == 200 and head.content == b'' and int(head.headers['content-length']) == len(pdf.content)
        assert client.get('/api/cnki/papers/1/files/pdf?download=1').headers['content-disposition'].startswith('attachment;')
        for bad_range in ('bytes=99999999-', 'bytes=1-0', 'bytes=0-1,4-5', 'bytes=-0'):
            assert client.get('/api/cnki/papers/1/files/pdf', headers={'Range': bad_range}).status_code == 416
        reader = client.get('/api/cnki/papers/1/pdf/reader')
        assert reader.status_code == 200 and 'object-src' in reader.headers['content-security-policy'] and '<script' not in reader.text
        for response in (body, asset, pdf, reader, head):
            assert response.headers['x-content-type-options'] == 'nosniff'
            assert "frame-ancestors 'self'" in response.headers['content-security-policy']
        for suffix in ('resources', 'document', 'body', 'assets/fig_0001.png', 'files/pdf', 'pdf/reader'):
            assert client.post('/api/cnki/papers/1/' + suffix).status_code == 405
        assert client.get('/api/cnki/papers?has_fulltext=1').json()['total'] == 1
        assert client.get('/api/cnki/papers?has_fulltext=0').json()['total'] == 2
        assert client.get('/api/cnki/overview').json()['fulltext_ready'] == 1
        detail = client.get('/api/cnki/papers/1').json()['paper']
        assert detail['has_document'] and detail['has_fulltext'] and detail['abstract_state'] == 'pending'
    assert _snapshot(tmp_path) == before


def test_missing_not_configured_pdf_only_and_pinned_old_renderings(cnki_catalog, tmp_path):
    source = tmp_path / 'source.pdf'
    _pdf(source)
    with TestClient(Starlette(routes=cnki.routes(cnki_catalog))) as client:
        assert client.get('/api/cnki/papers/1/resources').json()['state'] == 'not_configured'
        assert client.get('/api/cnki/papers/999/resources').status_code == 404
    raw = tmp_path / 'raw'
    cnki_catalog.resources = cnki_resources.LocalBundleProvider(raw)
    with TestClient(Starlette(routes=cnki.routes(cnki_catalog))) as client:
        assert client.get('/api/cnki/papers/1/resources').json()['state'] == 'missing'
        assert not raw.exists()
    result = build_bundle(source, raw, {'cnki_id': 'CDFD:1024839201.nh', 'paper_id': 1})
    with TestClient(Starlette(routes=cnki.routes(cnki_catalog))) as client:
        state = client.get('/api/cnki/papers/1/resources').json()
        assert state['state'] == 'ready' and not state['reading_ready']
        assert state['resources']['document']['state'] == 'not_configured'
        assert client.get('/api/cnki/papers/1/document').json() == {'state': 'not_configured', 'document': None}
        assert client.get('/api/cnki/papers/1/files/pdf').status_code == 200
        version = result['manifest']['active_render_id']
        assert client.get('/api/cnki/papers/1/body', params={'version': version}).status_code == 404
        assert client.get('/api/cnki/papers?has_fulltext=1').json()['items'][0]['has_document'] is False


@pytest.mark.parametrize('target_file', ['original/paper.pdf', 'derived/body'])
def test_symlink_files_never_escape_the_bundle(reading, tmp_path, target_file):
    catalog, _, target, version = reading
    outside = tmp_path / 'outside'
    outside.write_text('PRIVATE SYNTHETIC CONTENT')
    path = target / ('derived/' + version + '/content.html' if target_file == 'derived/body' else target_file)
    path.unlink()
    path.symlink_to(outside)
    url = '/api/cnki/papers/1/body?version=' + version if target_file == 'derived/body' else '/api/cnki/papers/1/files/pdf'
    with TestClient(Starlette(routes=cnki.routes(catalog))) as client:
        response = client.get(url)
        assert response.status_code in (404, 503)
        assert 'PRIVATE' not in response.text and str(outside) not in response.text


@pytest.mark.parametrize('version', ['../escape', 'a' * 31, 'G' * 32, ''])
def test_version_validation_and_traversal_rejection(reading, version):
    catalog, _, _, _ = reading
    with TestClient(Starlette(routes=cnki.routes(catalog))) as client:
        assert client.get('/api/cnki/papers/1/body', params={'version': version}).status_code == 422
        assert client.get('/api/cnki/papers/1/assets/fig_0001.png', params={'version': version}).status_code == 422


@pytest.mark.parametrize('asset', ['file.svg', 'figure.png.exe', '..%5csecret.png', '%2e%2e%2fmanifest.json', 'unknown.png'])
def test_asset_allowlist_blocks_traversal_svg_and_undeclared_files(reading, asset):
    catalog, _, _, version = reading
    with TestClient(Starlette(routes=cnki.routes(catalog))) as client:
        assert client.get('/api/cnki/papers/1/assets/' + asset, params={'version': version}).status_code == 404


def test_forged_raster_and_bad_pdf_signature_fail(reading):
    catalog, _, target, version = reading
    _rehash(target, version, 'assets/fig_0001.png', b'<svg><script>bad()</script></svg>')
    with TestClient(Starlette(routes=cnki.routes(catalog))) as client:
        assert client.get('/api/cnki/papers/1/assets/fig_0001.png', params={'version': version}).status_code == 503
        (target / 'original/paper.pdf').write_bytes(b'not a PDF')
        assert client.get('/api/cnki/papers/1/files/pdf').status_code == 503
        assert client.get('/api/cnki/papers/1/body', params={'version': version}).status_code == 200


def test_manifest_identity_digest_and_version_are_bound_to_paper(reading):
    catalog, _, target, version = reading
    with TestClient(Starlette(routes=cnki.routes(catalog))) as client:
        assert client.get('/api/cnki/papers/1/body?version=' + 'c' * 32).status_code == 404
        path = target / 'derived' / version / 'content.html'
        path.write_text('tampered')
        assert client.get('/api/cnki/papers/1/body?version=' + version).status_code == 409
        manifest = json.loads((target / 'manifest.json').read_text())
        manifest['cnki_id'] = 'CDFD:different-paper'
        (target / 'manifest.json').write_text(json.dumps(manifest))
        assert client.get('/api/cnki/papers/1/resources').status_code == 409


def test_body_rewrites_assets_and_rejects_active_markup_even_for_a_valid_digest(reading):
    catalog, _, target, version = reading
    source = ('<h1 id="section-1" onclick="bad()">Title</h1><script>bad()</script><svg onload="bad()"/>'
              '<iframe src="https://evil.example"/><p style="background:url(https://evil.example)">Body</p>'
              '<a href="javascript:bad()" data-citation-order="7">[7]</a>'
              '<span class="doc-math" data-copy-tex="x+1">x+1</span>'
              '<img src="https://evil.example/fig_0001.png" data-asset-id="fig_0001.png" onerror="bad()">')
    _rehash(target, version, 'content.html', source.encode())
    with TestClient(Starlette(routes=cnki.routes(catalog))) as client:
        response = client.get('/api/cnki/papers/1/body', params={'version': version})
        assert response.status_code == 200
        assert all(fragment not in response.text for fragment in ('<script', '<svg', '<iframe', 'onclick', 'onerror', 'javascript:', 'evil.example', 'style='))
        assert 'data-copy-tex="x+1"' in response.text
        assert f'/api/cnki/papers/1/assets/fig_0001.png?version={version}' in response.text


def test_old_render_is_available_after_switching_to_pdf_only(reading, tmp_path):
    catalog, _, _target, old = reading
    source = tmp_path / 'p.pdf'
    result = build_bundle(source, catalog.config['raw_root'], {'cnki_id': 'CDFD:1024839201.nh', 'paper_id': 1})
    assert result['manifest']['active_render_id'] != old
    with TestClient(Starlette(routes=cnki.routes(catalog))) as client:
        assert client.get('/api/cnki/papers/1/document').json()['state'] == 'not_configured'
        assert client.get('/api/cnki/papers/1/body', params={'version': old}).status_code == 200
        assert client.get('/api/cnki/papers/1/document', params={'version': old}).json()['state'] == 'ready'


def test_safe_keys_match_builder_and_external_provider_route_ownership(reading):
    catalog, provider, _, _ = reading
    for key in ('ordinary.nh', '../escape', 'd.cnki.synthetic.2024.000001', 'title/unsafe'):
        assert cnki_resources._safe_key(key) == safe_item_key(key)
    catalog.config['resource_backend'] = 'external'
    declared = cnki.routes(catalog)
    assert not any(route.path.endswith('/resources') for route in declared)
    # The same read-only interface may be registered by cirdc.web_resources.
    declared += cnki_resources.resource_routes(catalog, provider)
    with TestClient(Starlette(routes=declared)) as client:
        assert client.get('/api/cnki/papers/1/resources').json()['state'] == 'ready'


def test_real_application_mount_and_security_headers(reading, tmp_path, monkeypatch):
    from cirdc.config import Config
    from cirdc.web.app import create_app
    catalog, _, _, version = reading
    profile = tmp_path / 'reader.json'
    profile.write_text(json.dumps(catalog.config))
    monkeypatch.setenv('CIRDC_CNKI_READER_CONFIG', str(profile))
    monkeypatch.setenv('CIRDC_WEB_STATE', str(tmp_path / 'state'))
    with TestClient(create_app(Config(tmp_path, tmp_path / 'runtime', {}), reader_auth="public"), base_url='http://localhost') as client:
        assert client.get('/api/cnki/papers/1/resources').json()['reading_ready']
        body = client.get('/api/cnki/papers/1/body', params={'version': version})
        assert body.status_code == 200 and "frame-ancestors 'self'" in body.headers['content-security-policy']
        assert client.get('/api/cnki/papers/1/files/pdf').content.startswith(b'%PDF-')
        assert client.post('/api/cnki/papers/1/resources').status_code == 405


def test_missing_pdf_does_not_hide_a_ready_document(reading):
    catalog, _, target, version = reading
    (target / 'original/paper.pdf').unlink()
    with TestClient(Starlette(routes=cnki.routes(catalog))) as client:
        state = client.get('/api/cnki/papers/1/resources').json()
        assert state['resources']['pdf']['state'] == 'missing' and state['reading_ready']
        assert client.get('/api/cnki/papers/1/body', params={'version': version}).status_code == 200
        assert client.get('/api/cnki/papers/1/files/pdf').status_code == 404
        assert client.get('/api/cnki/papers?has_fulltext=1').json()['total'] == 1
