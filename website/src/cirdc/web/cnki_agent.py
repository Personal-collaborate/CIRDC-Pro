"""Bounded, version-pinned reading of the configured CNKI cache. Never submits work."""
from html import escape
import re
import sqlite3

import pymysql
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.routing import Route

from .agent_documents import DocumentError, decode_cursor, page_document
from .cnki_resources import ResourceError


def routes(catalog):
    if catalog is None:
        return []

    def read(paper_id, params):
        paper = catalog.resource_paper(paper_id)
        if not paper:
            raise ResourceError('not_found', 404)
        cursor, version = params.get('cursor'), params.get('version')
        if cursor:
            pinned = decode_cursor(cursor).get('version')
            if version and version != pinned:
                raise DocumentError('cursor_document_mismatch')
            version = pinned
        limit = int(params.get('limit', 12000))
        if not 1000 <= limit <= 48000:
            raise DocumentError('invalid_limit')
        provider = catalog.resources
        try:
            descriptor = provider.document(paper, version)
            document = descriptor.get('document') if descriptor.get('state') == 'ready' else None
            if document is not None:
                version = document['version']
                body = provider.body(paper, version).decode("utf-8")
        except FileNotFoundError:
            document = None
        except ResourceError as exc:
            if exc.code != 'missing_document_body':
                raise
            document = None

        if document is not None:

            def asset(href):
                pattern = rf'/api/cnki/papers/{paper_id}/assets/[A-Za-z0-9_.-]+\?version={re.escape(version)}'
                return href if re.fullmatch(pattern, href) else None
        else:
            pdf_doc = provider.pdf_pages(paper, version)
            if not pdf_doc:
                raise ResourceError('content_not_ready', 409)
            version = pdf_doc['version']
            document = {'version': version, 'source': 'cnki_pdf_text', 'toc': pdf_doc['toc'],
                        'assets_total': 0, 'assets_ready': 0}
            sections = []
            for entry in pdf_doc['pages']:
                page, title = entry['page'], entry.get('section')
                heading = f'<h2>{escape(title)}</h2>' if title else ''
                paragraphs = re.split(r'\n\s*\n', entry['text'])
                text = ''.join(f'<p>{escape(para.strip())}</p>' for para in paragraphs if para.strip())
                sections.append(f'<section id="page-{page}" data-page="{page}">{heading}{text}</section>')
            body = ''.join(sections)
            asset = None

        value = page_document({**document, 'html': body}, 'cnki:' + str(paper_id),
                              params.get('format', 'markdown'), cursor, limit, asset_resolver=asset)
        return {**value, 'source': 'cnki', 'document_source': document.get('source'), 'paper_id': str(paper_id),
                'citation': {'paper_id': str(paper_id), 'cnki_id': paper['cnki_id'],
                             'paper_url': f'/cnki/papers/{paper_id}', 'version': version}}

    async def content(request):
        try:
            value = await run_in_threadpool(read, request.path_params['paper_id'], request.query_params)
            return JSONResponse(value, headers={'Cache-Control': 'private, no-store'})
        except ResourceError as error:
            return JSONResponse({'error': error.code}, status_code=error.status)
        except (ValueError, TypeError):
            return JSONResponse({'error': 'invalid_cnki_content_query'}, status_code=422)
        except (OSError, RuntimeError, sqlite3.Error, pymysql.MySQLError):
            return JSONResponse({'error': 'cnki_content_unavailable'}, status_code=503)

    return [Route('/api/cnki/papers/{paper_id:int}/content', content)]
