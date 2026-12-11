"""兼容层对着朴素参考引擎（HTTP）测：形状、错误、取书取段、offset 窗口。仿 CBDB tests/test_api.py。"""
import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from guji_search_ref.naive import NaiveIndex
from guji_search_ref.serve import start_background

from guji_cbdb_compat.mapping import CompatError, Upstream, period_key, to_params
from guji_cbdb_compat.server import App, make_server

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / 'api/tests/fixtures'
TITLES = {'d59df01avcw0': '論語', 'd59df01bxyz1': '某注'}


@pytest.fixture(scope='module')
def upstream():
    meta = json.loads((FIX / 'book_meta.json').read_text())
    srv, url = start_background(NaiveIndex(json.loads((FIX / 'corpus.json').read_text()), snapshot='fixture',
                                           bookmeta=meta))
    yield url, {k: tuple(v) for k, v in meta['books'].items()}
    srv.shutdown()


@pytest.fixture(scope='module')
def app(upstream):
    url, meta = upstream
    return App(Upstream(url), TITLES, meta)


@pytest.fixture(scope='module')
def http(app):
    srv = make_server(app, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f'http://127.0.0.1:{srv.server_address[1]}'

    def get(path):
        try:
            with urllib.request.urlopen(base + path) as r:
                return r.status, json.load(r), dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e), dict(e.headers)
    yield get
    srv.shutdown()


def test_index_and_health(http):
    st, body, _ = http('/')
    assert st == 200 and body['databases'] == ['guji']
    assert http('/healthz')[1]['status'] == 'ok'


def test_databases(http):
    st, body, _ = http('/v1/databases')
    assert st == 200
    db = body['databases'][0]
    assert db['name'] == 'guji' and db['scopes'] == ['section', 'page']      # 上游没有书目：不答 book and db['stats']['books'] == 2
    assert http('/v1/databases/' + __import__('urllib.parse').parse.quote('開源古籍'))[0] == 200
    assert http('/v1/databases/nope')[0] == 404


def test_search_shape(http):
    st, body, _ = http('/v1/search?q=%E5%AD%B8%E8%80%8C%E6%99%82%E7%BF%92%E4%B9%8B')   # 學而時習之
    assert st == 200
    assert set(body) == {'took_ms', 'databases', 'groups', 'query'}
    assert body['query'] == {'q': '學而時習之', 'scope': ['database', 'book', 'section', 'page'], 'limit': 10,
                             'offset': 0, 'sort': 'relevance'}
    assert set(body['groups']) == {'database', 'section', 'page'}      # 上游没有书目：book 省略
    g = body['groups']['page']
    assert g['total'] == 3 and g['total_relation'] == 'eq' and len(g['hits']) == 3
    h = g['hits'][0]
    assert set(h) >= {'db', 'type', 'id', 'title', 'score', 'snippet', 'meta'}
    assert h['db'] == 'guji' and h['type'] == 'page' and h['id'].startswith('guji:')
    assert h['meta']['book_title'] in TITLES.values() and '.' in h['meta']['page_no']
    assert [x['score'] for x in g['hits']] == sorted((x['score'] for x in g['hits']), reverse=True)
    lun = [x for x in g['hits'] if x['meta']['book_id'] == 'd59df01avcw0'][0]
    assert lun['meta']['period'] == '先秦' and lun['meta']['year'] == -479


def test_simplified_matches_traditional(http):
    st, body, _ = http('/v1/search?q=%E5%AD%A6%E8%80%8C%E6%97%B6%E4%B9%A0%E4%B9%8B&scope=page')   # 学而时习之
    assert st == 200 and body['groups']['page']['total'] == 3


def test_terms_and_exclude(http):
    import urllib.parse as u
    q = u.quote('學而 -子曰')
    st, body, _ = http(f'/v1/search?q={q}&scope=page')
    assert st == 200
    assert all('子曰' not in x['snippet'] for x in body['groups']['page']['hits'])
    st, body, _ = http(f'/v1/search?q={u.quote("-子曰")}&scope=page')
    assert st == 400 and body['error']['code'] == 'bad_query'


def test_database_scope(http):
    import urllib.parse as u
    st, body, _ = http(f'/v1/search?q={u.quote("開源古籍")}&scope=database')
    assert st == 200 and body['groups']['database']['hits'][0]['id'] == 'guji'
    st, body, _ = http(f'/v1/search?q={u.quote("方志")}&scope=database')
    assert body['groups']['database']['total'] == 0


def test_errors(http):
    import urllib.parse as u
    q = u.quote('學而')
    assert http(f'/v1/search?q={q}&scope=chapter')[1]['error']['code'] == 'bad_scope'
    assert http(f'/v1/search?q={q}&limit=51')[1]['error']['code'] == 'bad_limit'
    st, body, _ = http(f'/v1/search?q={q}&offset=195&limit=10')
    assert st == 400 and body['error']['code'] == 'window_too_deep'
    assert http(f'/v1/search?q={q}&db=gazetteers')[0] == 404
    assert http('/v1/search')[0] == 422
    assert http(f'/v1/search?q={q}&period={u.quote("火星")}')[1]['error']['code'] == 'bad_query'
    assert http('/nope')[0] == 404


def test_offset_window_is_consistent(http):
    import urllib.parse as u
    q = u.quote('學而')
    all_ids = [x['id'] for x in http(f'/v1/search?q={q}&scope=page&limit=50')[1]['groups']['page']['hits']]
    assert len(all_ids) >= 3
    parts = []
    for off in range(0, len(all_ids), 2):
        parts += [x['id'] for x in http(f'/v1/search?q={q}&scope=page&limit=2&offset={off}')[1]['groups']['page']['hits']]
    assert parts == all_ids


def test_filters_and_sort(http):
    import urllib.parse as u
    q = u.quote('學而')
    st, body, _ = http(f'/v1/search?q={q}&scope=page&period={u.quote("先秦")}')
    assert st == 200 and {x['meta']['book_id'] for x in body['groups']['page']['hits']} == {'d59df01avcw0'}
    st, body, _ = http(f'/v1/search?q={q}&scope=page&year_to=-400')
    assert {x['meta']['book_id'] for x in body['groups']['page']['hits']} == {'d59df01avcw0'}
    st, body, _ = http(f'/v1/search?q={q}&scope=page&book=d59df01bxyz1')
    assert {x['meta']['book_id'] for x in body['groups']['page']['hits']} == {'d59df01bxyz1'}
    st, body, _ = http(f'/v1/search?q={q}&scope=page&sort=order')
    assert st == 200 and body['query']['sort'] == 'order'


def test_book_and_page(http):
    st, book, _ = http('/v1/databases/guji/books/d59df01avcw0')
    assert st == 200 and book['title'] == '論語' and book['sections'][0]['id'] == '001'
    assert book['meta']['period'] == '先秦'
    st, hit, _ = http('/v1/search?q=%E5%AD%B8%E8%80%8C%E6%99%82%E7%BF%92%E4%B9%8B&scope=page&book=d59df01avcw0')
    pno = hit['groups']['page']['hits'][0]['meta']['page_no']
    st, page, _ = http(f'/v1/databases/guji/books/d59df01avcw0/pages/{pno}')
    assert st == 200 and '學而時習之' in page['text'] and page['page_no'] == pno
    assert http('/v1/databases/guji/books/nope')[0] == 404
    assert http('/v1/databases/guji/books/d59df01avcw0/pages/999.9')[0] == 404


def test_limits_without_upstream_limiter(http):
    st, body, _ = http('/v1/limits')
    assert st == 200


def test_upstream_down():
    app = App(Upstream('http://127.0.0.1:9', timeout=2))
    st, body, h = app.handle('/v1/search', {'q': '學而', 'scope': 'page'})
    assert st == 503 and body['error']['code'] == 'engine_unavailable' and h['Retry-After'] == '30'
    st, body, _ = app.handle('/v1/databases', {})
    assert st == 200 and body['databases'][0]['stats']['indexed'] is False


def test_mapping():
    assert period_key('宋') == 'song' and period_key('qing') == 'qing'
    with pytest.raises(CompatError):
        period_key('火星')
    p = to_params('舉人 -知縣', 'order', {'period': '明', 'year_from': '1400'})
    assert p['q'] == '舉人 -知縣' and p['sort'] == 'order' and p['period'] == 'ming' and p['year_from'] == 1400


def test_other_namespace_upstream():
    """上游是别的语料（命名空间 cbdb-demo，规范 0.7.0）：取段按上游声明的命名空间拼标识。"""
    from guji_search_ref.loaders import corpus_dict
    from guji_search_ref.loaders.jsonl import JsonlLoader
    ld = JsonlLoader(FIX / 'cbdb-demo.jsonl', namespace='cbdb-demo')
    srv, url = start_background(NaiveIndex(corpus_dict(ld), snapshot=ld.snapshot(), namespace=ld.namespace))
    try:
        up = Upstream(url)
        assert up.namespace() == 'cbdb-demo' and up.pid('lunyu', '0001.1') == 'cbdb-demo:lunyu.default:0001.1'
        app = App(up)
        st, page, _ = app.handle('/v1/databases/guji/books/lunyu/pages/0001.1', {})
        assert st == 200 and '學而時習之' in page['text'] and page['id'] == 'cbdb-demo:lunyu.default:0001.1'
        assert app.handle('/v1/databases/guji/books/Gz_A1', {})[0] == 200
    finally:
        srv.shutdown()


def test_scopes_with_bookinfo_upstream():
    """上游有书目（0.8.0）与标题树（0.9.0）：book、section 两组都答，书名不用外部书名表。"""
    meta = json.loads((FIX / 'book_meta.json').read_text())
    info = json.loads((FIX / 'bookinfo.json').read_text())
    srv, url = start_background(NaiveIndex(json.loads((FIX / 'corpus.json').read_text()), snapshot='fixture',
                                           bookmeta=meta, bookinfo=info))
    try:
        app = App(Upstream(url))
        assert app.handle('/v1/databases', {})[1]['databases'][0]['scopes'] == ['book', 'section', 'page']
        st, b, _ = app.handle('/v1/search', {'q': '朱熹 -論語'})
        assert st == 200 and b['groups']['book']['total'] == 0
        st, b, _ = app.handle('/v1/search', {'q': '朱熹', 'scope': 'book'})
        assert b['groups']['book']['hits'][0]['meta'] == {'author': '朱熹', 'period': '南宋', 'field': 'author',
                                                          'match': 'contains', 'edition': '維基文庫'}
        st, b, _ = app.handle('/v1/search', {'q': '卷', 'scope': 'section,page', 'sort': 'order'})
        assert [h['title'] for h in b['groups']['section']['hits']] == ['卷一', '卷二']
        assert b['groups']['page']['hits'][0]['title'] == '論語集注 · 卷一'
        st, book, _ = app.handle('/v1/databases/guji/books/d59df01avcw0', {})
        assert book['title'] == '論語' and book['meta'] == {'author': '孔子弟子', 'period': '先秦', 'year': -479}
        st, page, _ = app.handle('/v1/databases/guji/books/d59df01avcw0/pages/001.1', {})
        assert page['book_title'] == '論語' and page['path'] == ['學而第一']
    finally:
        srv.shutdown()
