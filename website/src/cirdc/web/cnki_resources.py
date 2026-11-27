"""SELECT-only local bundle provider. No acquisition or conversion dependencies."""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote

from lxml import etree
from lxml import html as markup
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from .pdf_files import pdf_file_stat

VERSION = re.compile(r"[a-f0-9]{32}\Z")
ASSET = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}\.(?:png|jpg|jpeg|webp)\Z", re.IGNORECASE)
BASE_HEADERS = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin",
                "X-Frame-Options": "SAMEORIGIN", "Cache-Control": "private, no-store",
                "Content-Security-Policy": "default-src 'none'; img-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'"}
IMMUTABLE = "private, max-age=31536000, immutable"


class ResourceError(RuntimeError):
    def __init__(self, code, status=503):
        self.code, self.status = code, status
        super().__init__(code)


def _safe_key(value):
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,119}", value) and ".." not in value:
        return value
    return "item-" + hashlib.sha256(value.encode()).hexdigest()[:32]


class LocalBundleProvider:
    """Read-only provider protocol: summary, ready_ids, document, body, asset, pdf.

    Provider instances can be injected at route construction by a future
    cirdc.web_resources plugin. GETs never discover or load plugins themselves.
    """
    identifier = "cnki-local"

    def __init__(self, raw_root=None):
        self.root = Path(raw_root).expanduser().resolve() if raw_root else None
        self._validated_pdfs = {}

    @contextmanager
    def _open(self, relative):
        parts = Path(relative).parts
        if not self.root or not parts or Path(relative).is_absolute() or any(p in {".", "..", ""} or "\\" in p for p in parts):
            raise ResourceError("invalid_resource_path", 404)
        descriptors = []
        try:
            directory = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            descriptors.append(directory)
            for part in parts[:-1]:
                directory = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
                descriptors.append(directory)
            fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            with os.fdopen(fd, "rb") as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    raise ResourceError("invalid_resource_file", 404)
                yield stream
        finally:
            for fd in reversed(descriptors):
                os.close(fd)

    def _bytes(self, relative, limit):
        with self._open(relative) as stream:
            if os.fstat(stream.fileno()).st_size > limit:
                raise ResourceError("resource_size_limit")
            data = stream.read(limit + 1)
            if len(data) > limit:
                raise ResourceError("resource_size_limit")
            return data

    def _json(self, relative, limit=4 * 1024**2):
        try:
            value = json.loads(self._bytes(relative, limit))
        except (ValueError, UnicodeError) as exc:
            raise ResourceError("invalid_bundle_json") from exc
        if not isinstance(value, dict):
            raise ResourceError("invalid_bundle_json")
        return value

    def _bundle(self, paper):
        db_code, sep, key = paper["cnki_id"].partition(":")
        if not sep or not key or db_code not in {"CDFD", "CMFD", "CDMD", "CNKI"}:
            raise ResourceError("invalid_bundle_identity")
        prefix = Path("papers") / db_code / _safe_key(key)
        if self.root is None:
            return prefix, None
        try:
            manifest = self._json(prefix / "manifest.json")
        except FileNotFoundError:
            return prefix, None
        if (manifest.get("schema_version") != 1 or manifest.get("cnki_id") != paper["cnki_id"] or
                manifest.get("db_code") != db_code or manifest.get("item_key") != _safe_key(key) or
                manifest.get("paper_id") is not None and str(manifest["paper_id"]) != str(paper["paper_id"])):
            raise ResourceError("bundle_identity_mismatch", 409)
        if not isinstance(manifest.get("renders"), dict):
            raise ResourceError("invalid_bundle_manifest")
        return prefix, manifest

    def _render(self, prefix, manifest, version=None):
        selected = version if version is not None else manifest.get("active_render_id")
        if not isinstance(selected, str) or not VERSION.fullmatch(selected):
            raise ResourceError("invalid_document_version", 422 if version is not None else 503)
        hashes = manifest["renders"].get(selected)
        if not isinstance(hashes, dict):
            raise ResourceError("document_version_not_found", 404)
        directory = prefix / "derived" / selected
        data = self._bytes(directory / "document.json", 4 * 1024**2)
        self._digest(data, hashes.get("document.json"))
        try:
            doc = json.loads(data)
        except (ValueError, UnicodeError) as exc:
            raise ResourceError("invalid_document_json") from exc
        if (not isinstance(doc, dict) or doc.get("version") != selected or
                doc.get("state") not in {"ready", "not_configured", "failed", "missing"} or
                doc.get("source") not in {"cnki_caj_parse", "cnki_pdf_parse", "pdf_parse"}):
            raise ResourceError("invalid_document_metadata")
        return directory, selected, hashes, doc

    @staticmethod
    def _digest(data, expected):
        if not isinstance(expected, str) or not re.fullmatch(r"[a-f0-9]{64}", expected) or hashlib.sha256(data).hexdigest() != expected:
            raise ResourceError("resource_digest_mismatch", 409)

    def _pdf_stream(self, prefix, manifest, *, verify_hash):
        path = prefix / "original" / "paper.pdf"
        # The fd walk rejects symlinks; pdf_file_stat remains the shared signature
        # boundary. Comparing inode/stat binds its result to the opened stream.
        cm = self._open(path)
        stream = cm.__enter__()
        try:
            checked = pdf_file_stat(self.root / path, signature=True)
            actual = os.fstat(stream.fileno())
            if (actual.st_dev, actual.st_ino, actual.st_mtime_ns, actual.st_size) != (checked.st_dev, checked.st_ino, checked.st_mtime_ns, checked.st_size):
                raise ResourceError("resource_changed", 409)
            expected = manifest.get("conversion", {}).get("sha256")
            cache_key = (str(path), actual.st_ino, actual.st_mtime_ns, actual.st_size, expected)
            if verify_hash and cache_key not in self._validated_pdfs:
                digest = hashlib.sha256()
                for chunk in iter(lambda: stream.read(1024**2), b""):
                    digest.update(chunk)
                if digest.hexdigest() != expected:
                    raise ResourceError("pdf_digest_mismatch", 409)
                if len(self._validated_pdfs) > 256:
                    self._validated_pdfs.clear()
                self._validated_pdfs[cache_key] = True
            stream.seek(0)
            return cm, stream, actual
        except ValueError as exc:
            cm.__exit__(None, None, None)
            raise ResourceError("invalid_pdf_signature") from exc
        except BaseException:
            cm.__exit__(None, None, None)
            raise

    def summary(self, paper):
        prefix, manifest = self._bundle(paper)
        absent = "not_configured" if self.root is None else "missing"
        out = {"state": absent, "reading_ready": False, "source_format": None, "toc_count": 0,
               "resources": {"caj": {"state": absent}, "pdf": {"state": absent}, "document": {"state": absent, "version": None}}}
        if manifest is None:
            return out
        base = "/api/cnki/papers/" + str(paper["paper_id"])
        out.update(source_format=manifest.get("source_format"), toc_count=manifest.get("toc_count", 0))
        pdf_declared = manifest.get("resources", {}).get("pdf", {}).get("state", "missing")
        out["resources"]["pdf"]["state"] = pdf_declared
        if pdf_declared == "ready":
            try:
                cm, _, _ = self._pdf_stream(prefix, manifest, verify_hash=False)
                cm.__exit__(None, None, None)
            except FileNotFoundError:
                out["resources"]["pdf"]["state"] = "missing"
            else:
                out["resources"]["pdf"].update(download_url=base + "/files/pdf?download=1", reader_url=base + "/pdf/reader")
        if manifest.get("source_format") in {"CAJ", "C8", "HN-A", "HN-B", "KDH"}:
            source = manifest.get("source", {}).get("path", "")
            if not re.fullmatch(r"original/source\.(?:caj|nh|kdh)", source):
                raise ResourceError("invalid_source_path")
            try:
                with self._open(prefix / source):
                    pass
                out["resources"]["caj"]["state"] = "ready"
            except FileNotFoundError:
                out["resources"]["caj"]["state"] = "missing"
        if manifest.get("active_render_id"):
            directory, version, hashes, doc = self._render(prefix, manifest)
            state = doc["state"]
            if state == "ready":
                # A descriptor alone must never claim an absent body is ready.
                with self._open(directory / "content.html") as body:
                    if os.fstat(body.fileno()).st_size == 0 or "content.html" not in hashes:
                        raise ResourceError("missing_document_body")
            out["resources"]["document"] = {"state": state, "version": version}
            out["reading_ready"] = state == "ready"
        out["state"] = "ready" if out["reading_ready"] or out["resources"]["pdf"]["state"] == "ready" else "missing"
        return out

    def ready_ids(self):
        if self.root is None or not self.root.exists():
            return []
        ready, visited, deadline = [], 0, time.monotonic() + 8
        papers = self.root / "papers"
        if not papers.exists():
            return ready
        if papers.is_symlink():
            raise ResourceError("unsafe_bundle_directory")
        for db_code in ("CDFD", "CMFD", "CDMD", "CNKI"):
            directory = papers / db_code
            if not directory.exists():
                continue
            if directory.is_symlink():
                raise ResourceError("unsafe_bundle_directory")
            for path in directory.iterdir():
                visited += 1
                if visited > 10000 or time.monotonic() > deadline:
                    raise ResourceError("bundle_listing_limit")
                if path.name.endswith(".lock") or path.name.startswith(".cnki-build-"):
                    continue
                if path.is_symlink() or not path.is_dir():
                    raise ResourceError("unsafe_bundle_directory")
                manifest = self._json(path.relative_to(self.root) / "manifest.json")
                paper = {"cnki_id": manifest.get("cnki_id", ""), "paper_id": manifest.get("paper_id")}
                if self.summary(paper)["state"] == "ready":
                    ready.append(paper["cnki_id"])
                if len(ready) > 10000:
                    raise ResourceError("bundle_listing_limit")
        return sorted(set(ready))

    def document(self, paper, version=None):
        prefix, manifest = self._bundle(paper)
        if manifest is None:
            return {"state": "not_configured" if self.root is None else "missing", "document": None}
        directory, selected, hashes, doc = self._render(prefix, manifest, version)
        if doc["state"] != "ready":
            return {"state": doc["state"], "document": None}
        with self._open(directory / "content.html") as body:
            if os.fstat(body.fileno()).st_size == 0 or "content.html" not in hashes:
                raise ResourceError("missing_document_body")
        base = "/api/cnki/papers/" + str(paper["paper_id"])
        public = {k: doc.get(k) for k in ("version", "source", "toc", "assets_total", "assets_ready", "fetched_at")}
        public["toc"] = [{k: v for k, v in entry.items() if k in {"id", "title", "level", "page"}} for entry in doc.get("toc", [])]
        public["body_url"] = base + "/body?version=" + selected
        return {"state": "ready", "document": public}

    def _ready_render(self, paper, version):
        if not isinstance(version, str) or not VERSION.fullmatch(version):
            raise ResourceError("invalid_document_version", 422)
        prefix, manifest = self._bundle(paper)
        if manifest is None:
            raise ResourceError("resource_not_found", 404)
        directory, selected, hashes, doc = self._render(prefix, manifest, version)
        if doc["state"] != "ready":
            raise ResourceError("document_not_ready", 404)
        return directory, selected, hashes, doc

    def body(self, paper, version):
        directory, selected, hashes, doc = self._ready_render(paper, version)
        data = self._bytes(directory / "content.html", 32 * 1024**2)
        self._digest(data, hashes.get("content.html"))
        return _clean_body(data.decode("utf-8"), paper["paper_id"], selected, doc)

    def asset(self, paper, version, asset_id):
        if not ASSET.fullmatch(asset_id):
            raise ResourceError("invalid_asset_id", 404)
        directory, _, hashes, doc = self._ready_render(paper, version)
        if not any(a.get("id") == asset_id and a.get("state") == "ready" for a in doc.get("assets", [])):
            raise ResourceError("asset_not_found", 404)
        data = self._bytes(directory / "assets" / asset_id, 64 * 1024**2)
        self._digest(data, hashes.get("assets/" + asset_id))
        kind = "image/png" if data.startswith(b"\x89PNG\r\n\x1a\n") else "image/jpeg" if data.startswith(b"\xff\xd8\xff") else "image/webp" if data[:4] == b"RIFF" and data[8:12] == b"WEBP" else None
        if not kind or kind != {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp"}[asset_id.rsplit(".", 1)[1].lower()]:
            raise ResourceError("invalid_asset_signature")
        return data, kind

    def pdf(self, paper):
        prefix, manifest = self._bundle(paper)
        if manifest is None or manifest.get("resources", {}).get("pdf", {}).get("state") != "ready":
            raise ResourceError("pdf_not_found", 404)
        return self._pdf_stream(prefix, manifest, verify_hash=True)


def _clean_body(value, paper_id, version, doc):
    root = markup.fragment_fromstring(value, create_parent="article")
    allowed = {"article", "section", "div", "p", "br", "h1", "h2", "h3", "h4", "h5", "h6", "a", "span", "sup", "sub",
               "b", "i", "em", "strong", "ul", "ol", "li", "blockquote", "pre", "code", "table", "thead", "tbody", "tfoot",
               "tr", "th", "td", "figure", "figcaption", "img", "hr"}
    assets = {a["id"] for a in doc.get("assets", []) if ASSET.fullmatch(a.get("id", "")) and a.get("state") == "ready"}
    for node in list(root.iterdescendants()):
        if not isinstance(node.tag, str):
            if node.getparent() is not None:
                node.getparent().remove(node)
            continue
        if node.tag not in allowed:
            node.drop_tree()
            continue
        attrs = {}
        for key, val in node.attrib.items():
            if key == "id" and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,127}", val):
                attrs[key] = val
            elif key == "class":
                attrs[key] = " ".join(v for v in val.split() if re.fullmatch(r"(?:doc|cnki)-[a-z0-9_-]+", v))
            elif key in {"data-page", "data-citation-order", "colspan", "rowspan"} and re.fullmatch(r"[0-9]{1,6}", val) or key == "data-copy-tex" and node.tag == "span" and len(val) <= 100000 or key == "href" and node.tag == "a" and re.fullmatch(r"#[A-Za-z][A-Za-z0-9_-]{0,127}", val) or key == "alt" and node.tag == "img":
                attrs[key] = val
        if node.tag == "img":
            asset_id = node.get("data-asset-id") or Path(node.get("src", "")).name
            if asset_id not in assets:
                node.drop_tree()
                continue
            attrs.update({"data-asset-id": asset_id, "src": f"/api/cnki/papers/{paper_id}/assets/{quote(asset_id)}?version={version}"})
        node.attrib.clear()
        node.attrib.update(attrs)
    return etree.tostring(root, method="html", encoding="unicode").encode("utf-8")


def resource_routes(catalog, provider):
    async def endpoint(request):
        cm = None
        try:
            paper = await run_in_threadpool(catalog.resource_paper, request.path_params["paper_id"])
            if paper is None:
                raise ResourceError("not_found", 404)
            action = request.url.path.rsplit("/", 1)[-1]
            version = request.query_params.get("version")
            headers = dict(BASE_HEADERS)
            if action == "resources":
                return JSONResponse(await run_in_threadpool(provider.summary, paper), headers=headers)
            if action == "document":
                return JSONResponse(await run_in_threadpool(provider.document, paper, version), headers=headers)
            if "/assets/" in request.url.path:
                data, kind = await run_in_threadpool(provider.asset, paper, version, request.path_params["asset_id"])
            elif action == "body":
                data, kind = await run_in_threadpool(provider.body, paper, version), "text/html"
            elif action == "reader":
                import html
                url = f'/api/cnki/papers/{paper["paper_id"]}/files/pdf'
                # Native browser PDF rendering; no scripts, external URLs or tools.
                reader = ('<!doctype html><html lang="zh"><meta charset="utf-8"><title>PDF</title>'
                          f'<body><p><a href="{html.escape(url)}?download=1">下载 PDF</a></p>'
                          f'<object type="application/pdf" data="{html.escape(url)}" width="100%" height="900">'
                          f'<a href="{html.escape(url)}">打开 PDF</a></object></body></html>')
                # Validate readiness before returning a reader for a missing PDF.
                cm, _, _ = await run_in_threadpool(provider.pdf, paper)
                cm.__exit__(None, None, None)
                cm = None
                headers["Content-Security-Policy"] = "default-src 'none'; object-src 'self'; frame-src 'self'; frame-ancestors 'self'; base-uri 'none'"
                return HTMLResponse(reader, headers=headers)
            else:
                cm, stream, info = await run_in_threadpool(provider.pdf, paper)
                headers.update({"Accept-Ranges": "bytes", "Content-Disposition":
                                ('attachment' if request.query_params.get("download") == "1" else 'inline') +
                                f'; filename="paper-{paper["paper_id"]}.pdf"'})
                start, end, status_code = 0, info.st_size - 1, 200
                range_header = request.headers.get("range")
                if range_header:
                    match = re.fullmatch(r"bytes=(\d{0,20})-(\d{0,20})", range_header)
                    if not match or not any(match.groups()):
                        raise ResourceError("invalid_pdf_range", 416)
                    if match[1]:
                        start = int(match[1])
                        end = min(end, int(match[2])) if match[2] else end
                    else:
                        start = max(0, info.st_size - int(match[2]))
                    if not 0 <= start <= end < info.st_size:
                        raise ResourceError("invalid_pdf_range", 416)
                    status_code = 206
                    headers["Content-Range"] = f"bytes {start}-{end}/{info.st_size}"
                headers["Content-Length"] = str(end - start + 1)
                if request.method == "HEAD":
                    cm.__exit__(None, None, None)
                    cm = None
                    return Response(status_code=status_code, media_type="application/pdf", headers=headers)
                def content(owned=cm):
                    try:
                        stream.seek(start)
                        remaining = end - start + 1
                        while remaining:
                            chunk = stream.read(min(1024**2, remaining))
                            if not chunk:
                                raise ResourceError("pdf_read_interrupted")
                            remaining -= len(chunk)
                            yield chunk
                    finally:
                        owned.__exit__(None, None, None)
                response = StreamingResponse(content(), status_code=status_code, media_type="application/pdf", headers=headers,
                                             background=BackgroundTask(cm.__exit__, None, None, None))
                cm = None
                return response
            headers.update({"Cache-Control": IMMUTABLE, "ETag": '"' + hashlib.sha256(data).hexdigest() + '"'})
            if request.headers.get("if-none-match") == headers["ETag"]:
                return Response(status_code=304, headers=headers)
            return Response(data, media_type=kind, headers=headers)
        except ResourceError as exc:
            headers = dict(BASE_HEADERS)
            if exc.status == 416:
                headers["Content-Range"] = f"bytes */{info.st_size}"
            return JSONResponse({"error": exc.code}, status_code=exc.status, headers=headers)
        except FileNotFoundError:
            return JSONResponse({"error": "resource_not_found"}, status_code=404, headers=BASE_HEADERS)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError):
            # Translate at the HTTP boundary. Never send paths or internal traces.
            return JSONResponse({"error": "cnki_resource_unavailable"}, status_code=503, headers=BASE_HEADERS)
        finally:
            if cm is not None:
                cm.__exit__(None, None, None)

    prefix = "/api/cnki/papers/{paper_id:int}"
    return [Route(prefix + suffix, endpoint, methods=["GET", "HEAD"]) for suffix in (
        "/resources", "/document", "/body", "/assets/{asset_id}", "/files/pdf", "/pdf/reader")]
