"""WO-7 contracts against an isolated CNKI index and the current production app."""
import asyncio
import sqlite3
from types import SimpleNamespace

import pytest
from starlette.applications import Starlette
from starlette.testclient import TestClient

from cirdc.web import app as web_app, cnki_agent
from cirdc.web.agent_mcp import ResearchMCP
from cirdc.web.app import create_app
from cirdc.web.unified_search import unified_search
from test_cnki_reader import native_rows
from test_cnki_reader import cnki_catalog as cnki_catalog  # noqa: PLC0414 - pytest fixture re-export
from test_cnki_resources_web import _rehash, _snapshot
from test_cnki_resources_web import reading as reading  # noqa: PLC0414 - pytest fixture re-export
from test_unified_search import FakeArxivCatalog, SAMPLE_ARXIV, SAMPLE_IEEE, make_fake_ieee
from test_web import website as website  # noqa: PLC0414 - pytest fixture re-export
from test_web_personal import register


@pytest.mark.parametrize('sort,query', [('year', ''), ('relevance', 'CMOS')])
def test_three_sources_page_without_duplicates_or_omissions(cnki_catalog, sort, query):
    expected_cnki = cnki_catalog.search(query)['total']
    cursor, seen = None, []
    for _ in range(30):
        result = unified_search({'sort': sort, 'q': query, 'limit': '2', **({'cursor': cursor} if cursor else {})},
            ieee_search=make_fake_ieee(SAMPLE_IEEE), arxiv_catalog=FakeArxivCatalog(SAMPLE_ARXIV), cnki_catalog=cnki_catalog)
        assert result['selected_sources'] == ['ieee', 'arxiv', 'cnki']
        assert result['total'] == 7 + expected_cnki
        seen.extend(result['items'])
        cursor = result['next_cursor']
        if cursor is None:
            break
    assert cursor is None
    assert len(seen) == len({(p['source'], p.get('number') or str(p['paper_id'])) for p in seen}) == 7 + expected_cnki
    if sort == 'year':
        assert [p['year'] for p in seen] == sorted((p['year'] for p in seen), reverse=True)
    else:
        assert {p['source'] for p in seen[:3]} == {'ieee', 'arxiv', 'cnki'}


def test_optional_cnki_and_source_filters_are_isolated(cnki_catalog):
    calls = []
    ieee, arxiv = make_fake_ieee(SAMPLE_IEEE, calls=calls), FakeArxivCatalog(SAMPLE_ARXIV)
    old = unified_search({'sources': 'cnki,ieee'}, ieee_search=ieee, arxiv_catalog=arxiv)
    assert old['selected_sources'] == ['ieee'] and 'cnki' not in old['sources']
    only = unified_search({'source': 'cnki', 'degree': 'doctoral', 'advisor': '王立新'},
        ieee_search=ieee, arxiv_catalog=arxiv, cnki_catalog=cnki_catalog)
    assert only['total'] == 1 and only['items'][0]['source'] == 'cnki'
    first = unified_search({'limit': '1'}, ieee_search=ieee, arxiv_catalog=arxiv, cnki_catalog=cnki_catalog)
    with pytest.raises(ValueError, match='invalid_cursor'):
        unified_search({'limit': '1', 'cursor': first['next_cursor'], 'degree': 'master'},
            ieee_search=ieee, arxiv_catalog=arxiv, cnki_catalog=cnki_catalog)
    field = unified_search({'field': 'advisor', 'q': '王立新'},
        ieee_search=ieee, arxiv_catalog=arxiv, cnki_catalog=cnki_catalog)
    assert field['sources']['ieee']['status'] == field['sources']['arxiv']['status'] == 'skipped_field'
    assert field['total'] == 1
    mixed = unified_search({'degree': 'master', 'institution': '复旦', 'venue_any': '4'},
        ieee_search=ieee, arxiv_catalog=arxiv, cnki_catalog=cnki_catalog)
    assert 'degree' not in calls[-1] and 'institution' not in calls[-1]
    assert mixed['sources']['ieee']['total'] == 2


def test_bilingual_mixed_queries_and_literal_mode(cnki_catalog):
    calls, arxiv = [], FakeArxivCatalog([])
    ieee = make_fake_ieee([], calls=calls)
    result = unified_search({'q': '低噪声放大器'}, ieee_search=ieee, arxiv_catalog=arxiv, cnki_catalog=cnki_catalog)
    assert result['sources']['cnki']['total'] > 0
    assert calls[-1]['q'] == arxiv.calls[-1]['query'] == 'LNA'
    unified_search({'q': '低噪声放大器', 'terms': 'exact'}, ieee_search=ieee, arxiv_catalog=arxiv, cnki_catalog=cnki_catalog)
    assert calls[-1]['q'] == '低噪声放大器'
    unified_search({'q': '低噪声放大器'}, ieee_search=ieee, arxiv_catalog=arxiv)
    assert calls[-1]['q'] == '低噪声放大器'


def test_cnki_busy_retains_other_sources_and_unknown_total(cnki_catalog, monkeypatch):
    def fail(*args, **kwargs):
        raise sqlite3.OperationalError('isolated index busy')
    monkeypatch.setattr(cnki_catalog, 'search', fail)
    result = unified_search({}, ieee_search=make_fake_ieee(SAMPLE_IEEE), arxiv_catalog=FakeArxivCatalog([]), cnki_catalog=cnki_catalog)
    assert result['partial'] and result['total'] is None
    assert result['sources']['cnki']['status'] == 'error' and len(result['items']) == 3


def test_cnki_account_favorites_and_current_app_routes(website, cnki_catalog, monkeypatch):
    import cirdc.web.cnki as cnki
    monkeypatch.setenv('CIRDC_CNKI_READER_CONFIG', 'test-only-profile')
    monkeypatch.setattr(cnki, 'Catalog', lambda _: cnki_catalog)
    monkeypatch.setattr(web_app, 'search', make_fake_ieee([]))
    client = TestClient(create_app(website, reader_auth='public'))
    assert client.post('/api/me/favorites', json={'items': [{'source': 'cnki', 'paper_id': '1'}]}, headers={'Origin': 'http://testserver'}).status_code == 401
    response, headers = register(client, 'cnki_reader')
    assert response.status_code == 200
    saved = client.post('/api/me/favorites', json={'items': [{'source': 'cnki', 'paper_id': '1', 'title': 'untrusted'}]}, headers=headers)
    assert saved.status_code == 200
    identity = saved.json()['items']['cnki:1']
    listing = client.get('/api/me/favorites?source=cnki').json()
    assert listing['counts']['cnki'] == 1 and listing['items'][0]['status'] == 'ok'
    assert listing['items'][0]['title'] == cnki_catalog.paper(paper_id=1)['title']
    assert listing['items'][0]['version'] == 0
    assert client.get('/api/me/favorites/state?keys=cnki:1').json()['items'] == {'cnki:1': identity}
    assert client.get('/api/cnki/papers/1').status_code == 200
    native_rows(cnki_catalog)
    matches = client.get('/api/search/unified', params={'sources': 'cnki', 'sort': 'cited', 'cnki_flag': 'excellent',
                                                        'fund_filter': 'nsfc', 'special_topic': '射频'})
    assert matches.status_code == 200
    assert [row['paper_id'] for row in matches.json()['items']] == ['1']
    assert client.get('/cnki/papers/1').status_code == 200
    assert '<meta name="cirdc-cnki" content="enabled">' in client.get('/').text
    assert client.get('/api/agent/v1/capabilities').json()['sources']['cnki']['ensure'] is True
    found = client.get('/api/agent/v1/search?sources=cnki').json()
    assert found['items'][0]['detail_url'].startswith('/api/cnki/papers/')
    removed = client.post('/api/me/favorites/remove', json={'ids': [identity]}, headers=headers)
    assert removed.json()['removed'] == 1
    assert client.post('/api/me/favorites', json={'items': [{'source': 'cnki', 'paper_id': '999'}]}, headers=headers).status_code == 404


def test_cnki_cached_content_pagination_is_read_only_and_source_bound(reading, tmp_path):
    catalog, provider, target, version = reading
    body = ''.join(f'<p id="s{i}">' + ('研究内容 ' * 200) + '</p>' for i in range(3))
    _rehash(target, version, 'content.html', body.encode())
    before = _snapshot(tmp_path)
    with TestClient(Starlette(routes=cnki_agent.routes(catalog))) as client:
        first = client.get('/api/cnki/papers/1/content?limit=1000').json()
        assert first['paper_id'] == '1' and first['source'] == 'cnki' and first['version'] == version
        assert first['next_cursor'] and first['citation']['cnki_id']
        second = client.get('/api/cnki/papers/1/content', params={'cursor': first['next_cursor'], 'limit': 1000}).json()
        assert second['offset'] > first['offset'] and second['version'] == version
        assert client.get('/api/cnki/papers/2/content', params={'cursor': first['next_cursor']}).status_code in (404, 409, 422)
        assert client.get('/api/cnki/papers/1/content?limit=1').status_code == 422
        assert client.post('/api/cnki/papers/1/content').status_code == 405
    assert _snapshot(tmp_path) == before


def test_cnki_mcp_tools_are_optional_readonly_and_call_real_routes(cnki_catalog, monkeypatch):
    monkeypatch.delenv('CIRDC_CNKI_READER_CONFIG', raising=False)
    async def names(server):
        return {tool.name: tool for tool in await server.list_tools()}
    assert 'search_cnki' not in asyncio.run(names(ResearchMCP().server()))
    monkeypatch.setenv('CIRDC_CNKI_READER_CONFIG', 'test-only-profile')
    bridge = ResearchMCP()
    tools = asyncio.run(names(bridge.server()))
    expected = {'search_cnki', 'resolve_cnki', 'get_cnki_paper', 'get_cnki_advisors', 'get_cnki_references', 'get_cnki_resources', 'read_cnki_content'}
    assert expected <= tools.keys()
    assert all(tools[name].annotations.readOnlyHint for name in expected)
    assert tools['ensure_cnki_resources'].annotations.readOnlyHint is False
    assert tools['get_cnki_request'].annotations.readOnlyHint is True
    from cirdc.web.cnki import routes
    bridge.app = Starlette(routes=routes(cnki_catalog))
    ctx = SimpleNamespace(request_context=SimpleNamespace(request=SimpleNamespace(base_url='http://localhost/', client=('127.0.0.1', 0), headers={})))
    found = asyncio.run(bridge.request(ctx, '/papers', params={'q': 'LNA'}, prefix='/api/cnki'))
    assert found['items'] and found['http_status'] == 200


@pytest.mark.parametrize(('sort', 'expected'), [('cited', ['1', '2']), ('downloads', ['2', '1'])])
def test_mixed_native_sort_uses_year_for_non_cnki_sources(cnki_catalog, sort, expected):
    native_rows(cnki_catalog)
    calls = []
    ieee = make_fake_ieee(SAMPLE_IEEE, calls=calls)
    arxiv = FakeArxivCatalog(SAMPLE_ARXIV)
    result = unified_search({'sort': sort, 'limit': '2', 'cnki_flag': 'excellent,highly_cited'},
                            ieee_search=ieee, arxiv_catalog=arxiv, cnki_catalog=cnki_catalog)
    assert [(item['source'], item['paper_id']) for item in result['items']] == [('cnki', item) for item in expected]
    assert calls[-1]['sort'] == arxiv.calls[-1]['sort'] == 'year'
    assert 'cnki_flag' not in calls[-1]
    cursor = result['next_cursor']
    with pytest.raises(ValueError, match='invalid_cursor'):
        unified_search({'sort': sort, 'cursor': cursor, 'cnki_flag': 'hot'},
                       ieee_search=ieee, arxiv_catalog=arxiv, cnki_catalog=cnki_catalog)
    rest = unified_search({'sort': sort, 'cursor': cursor, 'cnki_flag': 'excellent,highly_cited'},
                          ieee_search=ieee, arxiv_catalog=arxiv, cnki_catalog=cnki_catalog)
    assert len(rest['items']) == 7 and all(item['source'] != 'cnki' for item in rest['items'])


def test_unified_cnki_taxonomy_filters_and_cursor(cnki_catalog):
    calls, arxiv = [], FakeArxivCatalog([])
    ieee = make_fake_ieee(SAMPLE_IEEE, calls=calls)
    options = {'inst_tiers': 'me_9,cas_ic', 'inst_any': 'gqhau,上海交通大学', 'ic_tracks': 'rf_mmwave,analog_power'}
    result = unified_search(options, ieee_search=ieee, arxiv_catalog=arxiv, cnki_catalog=cnki_catalog)
    assert result['sources']['cnki']['total'] == 2
    assert {row['paper_id'] for row in result['items'] if row['source'] == 'cnki'} == {'1', '2'}
    assert not options.keys() & calls[-1].keys()
    assert not options.keys() & arxiv.calls[-1].keys()
    first = unified_search({**options, 'sources': 'cnki', 'limit': '1'},
                           ieee_search=ieee, arxiv_catalog=arxiv, cnki_catalog=cnki_catalog)
    assert first['next_cursor']
    second = unified_search({**options, 'sources': 'cnki', 'limit': '1', 'cursor': first['next_cursor']},
                            ieee_search=ieee, arxiv_catalog=arxiv, cnki_catalog=cnki_catalog)
    assert first['items'][0]['paper_id'] != second['items'][0]['paper_id']
