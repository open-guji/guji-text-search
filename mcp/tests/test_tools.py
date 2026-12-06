"""用朴素参考引擎（HTTP）当后端，直接调 MCP 工具。"""
import asyncio
import json
import sys
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'api/reference'))
from guji_search_ref.naive import NaiveIndex  # noqa: E402
from guji_search_ref.serve import start_background  # noqa: E402

from guji_search_mcp.server import Backend, build  # noqa: E402


@pytest.fixture(scope='module')
def app():
    corpus = json.loads((ROOT / 'api/tests/fixtures/corpus.json').read_text())
    srv, url = start_background(NaiveIndex(corpus, snapshot='fixture'))
    yield build(Backend(url, {'d59df01avcw0': '論語'}))
    srv.shutdown()


def call(app, name, args):
    return asyncio.run(app.call_tool(name, args))


def test_list_tools(app):
    tools = {t.name: t for t in asyncio.run(app.list_tools())}
    assert set(tools) == {'search', 'fetch'}
    assert tools['search'].annotations.read_only_hint


def test_search_and_fetch(app):
    r = call(app, 'search', {'query': '学而时习之'})
    assert not r.is_error
    out = r.structured_content
    assert out['total_passages'] == 3 and out['total_books'] == 2
    lun = [x for x in out['results'] if x['book_id'] == 'd59df01avcw0'][0]
    assert lun['title'] == '論語' and '【學而時習之】' in lun['text']
    f = call(app, 'fetch', {'id': lun['id'], 'context': 1}).structured_content
    assert '學而時習之' in f['text'] and f['before'] and f['title'] == '論語'


def test_near_and_notes(app):
    out = call(app, 'search', {'query': '學而', 'mode': 'near'}).structured_content
    assert any('near' in n for n in out['notes'])


def test_errors_become_tool_errors(app):
    with pytest.raises(ToolError, match='bad_query'):
        call(app, 'search', {'query': '，。'})
    with pytest.raises(ToolError, match='not_found'):
        call(app, 'fetch', {'id': 'guji:d59df01avcw0.default:009.0'})


def test_paging(app):
    seen, cur = [], None
    while True:
        out = call(app, 'search', {'query': '之', 'limit': 2, 'cursor': cur}).structured_content
        seen += [x['id'] for x in out['results']]
        cur = out['next_cursor']
        if not cur:
            break
    assert len(seen) == len(set(seen)) == out['total_passages']
