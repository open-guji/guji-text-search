"""在样例语料上：Manticore 引擎的每个响应必须与朴素参考引擎逐字节相同（除 versions.engine），并跑通 benchmark 达 L3。"""
import json
import shutil
import subprocess
import sys

import pytest

from conftest import FIXTURE, ROOT

sys.path.insert(0, str(ROOT / 'api/reference'))
from guji_search_ref.naive import NaiveIndex  # noqa: E402

QUERIES = ['學而時習之', '学而时习之', '學而習之', '學而時學之', '不亦', '之', '學', '三人行必有我師', 'xyz', '温故而知新',
           # api 0.4.0 多短语：AND、排除、引号；near 下多短语两边都应报 bad_query
           '學而 時習之', '學而 -子曰', '学而 -時習', '"學 而" 之', '子曰 -學而 -有朋', '學而 -学而',
           '爲政 以德', '學 -之', '之 不亦 -學', '学而 -學而']


def strip(body):
    body = json.loads(json.dumps(body))
    if 'versions' in body:
        body['versions'].pop('engine', None)
    return body


@pytest.fixture(scope='module')
def naive():
    corpus = {b: {'default': eds['default']} for b, eds in FIXTURE.items()}
    return NaiveIndex(corpus, snapshot='book-text@fixture', bookinfo={b: {} for b in corpus})   # 样例书没有书目，只有空条


@pytest.mark.parametrize('q', QUERIES)
@pytest.mark.parametrize('mode', ['plain', 'exact', 'near'])
@pytest.mark.parametrize('group', ['book', 'none'])
def test_same_as_reference(service, naive, q, mode, group):
    _, eng, _ = service
    for params in ({'q': q, 'mode': mode, 'group': group, 'limit': 2},
                   {'q': q, 'mode': mode, 'group': group, 'limit': 50, 'per_book': 20}):
        a = eng.handle('/v1/search', params)
        b = naive.handle('/v1/search', params)
        assert a[0] == b[0] and strip(a[1]) == strip(b[1])
        cur = a[1].get('next_cursor')
        if cur:
            a = eng.handle('/v1/search', {**params, 'cursor': cur})
            b = naive.handle('/v1/search', {**params, 'cursor': cur})
            assert strip(a[1]) == strip(b[1])


def test_fetch_list_same(service, naive):
    _, eng, _ = service
    for path, p in [('/v1/fetch', {'id': 'guji:d59df01avcw0.default:001.1@學而時習之[1]', 'context': 2}),
                    ('/v1/fetch', {'id': 'guji:d59df01bxyz1.default:002.0'}),
                    ('/v1/fetch', {'id': 'guji:d59df01avcw0.default:009.0'}),
                    ('/v1/list', {'book': 'd59df01avcw0'}),
                    ('/v1/search', {'q': '學而時習之', 'books': 'd59df01avcw0,zzzzzzzzzzzz'}),
                    ('/v1/search', {'q': '，'})]:
        a, b = eng.handle(path, p), naive.handle(path, p)
        assert a[0] == b[0] and strip(a[1]) == strip(b[1]), (path, p)


def test_benchmark_l3(service, tmp_path):
    tmp, _, url = service
    ds = tmp_path / 'dataset'
    shutil.copytree(ROOT / 'dataset/suites', ds / 'suites', ignore=shutil.ignore_patterns('truth.tsv', 'counts.tsv', 'catalog.tsv', 'S7-source'))
    groups = [dict(id='G1', name='简繁', mode='plain', queries=['学而时习之', '學而時習之'], basis='t', status='ok',
                   expect='same')]
    (ds / 'suites/S2-variants/groups.jsonl').write_text(''.join(json.dumps(x, ensure_ascii=False) + '\n' for x in groups))
    subprocess.run([sys.executable, str(ROOT / 'dataset/tools/gen_truth.py'), '--text-root', str(tmp / 'book-text'),
                    '--commit', 'fixture0', '--jobs', '1', '--dataset', str(ds)], check=True, capture_output=True)
    r = subprocess.run([sys.executable, '-m', 'guji_bench', '--url', url, '--dataset', str(ds),
                        '--out', str(tmp_path / 'r.json')], capture_output=True, text=True,
                       cwd=ROOT / 'benchmark')
    rep = json.loads((tmp_path / 'r.json').read_text())
    bad = {k: [x for x in v.get('rows', []) if not x['ok']][:3] for k, v in rep['suites'].items() if not v['ok']}
    assert bad == {} and rep['level'] == 'L3', r.stderr[-2000:]


def test_reader_url(service):
    tmp, eng, _ = service
    from guji_manticore.engine import Engine
    e2 = Engine(tmp / 'data/store.sqlite', eng.endpoint, site_url='https://www.openguji.com/')
    b = e2.search({'q': '學而時習之', 'books': 'd59df01avcw0'})
    h = b['groups'][0]['hits'][0]
    # 章文本「# 學而第一\n\n子曰：「學而時習之…」：段从第 9 码点起，命中在段内 4–9
    md = next(iter(FIXTURE['d59df01avcw0']['default'].values()))
    a = md.index('學而時習之')
    assert h['url'] == f'https://www.openguji.com/read/d59df01avcw0/001?ft=001%3A{a}-{a + 5}&ftq=%E5%AD%B8%E8%80%8C%E6%99%82%E7%BF%92%E4%B9%8B'
    f = e2.fetch({'id': h['matches'][0]['ref']})
    assert f['url'] == h['url']


def test_token_required_when_configured(service):
    import threading
    import urllib.error
    import urllib.request
    from guji_manticore.server import make_server
    _, eng, _ = service
    srv = make_server(eng, port=0, token='s3cret')
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f'http://127.0.0.1:{srv.server_address[1]}'
    try:
        def get(path, headers=None):
            req = urllib.request.Request(base + path, headers=headers or {})
            try:
                with urllib.request.urlopen(req) as r:
                    return r.status
            except urllib.error.HTTPError as e:
                return e.code
        q = '/v1/search?q=%E5%AD%B8'
        assert get('/healthz') == 200
        assert get(q) == 404
        assert get(q, {'X-FT-Token': 'wrong'}) == 404
        assert get(q, {'X-FT-Token': 's3cret'}) == 200
        assert get(q, {'Authorization': 'Bearer s3cret'}) == 200
    finally:
        srv.shutdown()


def test_health_selfcheck(service):
    _, eng, _ = service
    h = eng.health()
    assert h['searchd'] == 'ok' and h['index_complete'] is True
    assert h['passages_indexed'] == h['passages_store'] > 0


def test_verify_finishes_in_background(service, monkeypatch):
    """复核超预算：本次回 timeout，后台算完缓存，同一句再查直接有结果；正在算的不重复算。"""
    import time as _t
    import guji_search_ref as g
    from guji_manticore.engine import Engine, Timeout
    tmp, eng, _ = service
    e = Engine(tmp / 'data/store.sqlite', eng.endpoint, budget_s=0.2, finish_s=30)
    calls = []
    real = e._verify_scan

    def slow(*a):
        calls.append(1)
        _t.sleep(0.6)
        return real(*a)
    monkeypatch.setattr(e, '_verify_scan', slow)
    q = g.parse_query('學而時習之', 'exact')
    import pytest as _p
    with _p.raises(Timeout):
        e._verified(q, None)
    with _p.raises(Timeout):
        e._verified(q, None)          # 还在算：不另起一份
    _t.sleep(1.0)
    got = e._verified(q, None)        # 后台已算完：直接拿缓存
    assert got and calls == [1]


def test_request_log_is_summary_only(service):
    import json
    import threading
    import urllib.request
    from guji_manticore.server import make_server
    _, eng, _ = service
    lines = []
    srv = make_server(eng, port=0, log=lines.append)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f'http://127.0.0.1:{srv.server_address[1]}'
    try:
        urllib.request.urlopen(base + '/healthz').read()
        urllib.request.urlopen(base + '/v1/search?q=%E5%AD%B8%E8%80%8C&mode=plain').read()
    finally:
        srv.shutdown()
    assert len(lines) == 1  # healthz 不记
    rec = json.loads(lines[0])
    assert rec['kind'] == 'ft_req' and rec['path'] == '/v1/search' and rec['status'] == 200
    assert rec['qlen'] == 2 and rec['mode'] == 'plain' and 'hits' in rec and 'ms' in rec
    assert '學而' not in lines[0] and '学而' not in lines[0]


def test_original_bonus_order(service):
    """装了 book_meta 后默认排序给最早一批书加分；命中段与总数不变；没装则按段数。"""
    _, eng, _ = service
    saved = eng.bookmeta
    try:
        eng.bookmeta = None
        status, base = eng.handle('/v1/search', {'q': '之', 'limit': 50})
        ids = [g['book_id'] for g in base['groups']]
        assert len(ids) >= 2
        # 把按段数排第一的书标成最晚，最后一本标成最早
        eng.bookmeta = {'source': 't', 'books': {ids[0]: (10, None), ids[-1]: (0, None)}}
        status, got = eng.handle('/v1/search', {'q': '之', 'limit': 50})
        assert status == 200
        assert [g['book_id'] for g in got['groups']][0] == ids[-1]
        assert got['total'] == base['total']
        assert sorted(ids) == sorted(g['book_id'] for g in got['groups'])
    finally:
        eng.bookmeta = saved


FILTERS = [{}, {'period': 'pre-qin'}, {'period': 'song,ming'}, {'year_to': 0}, {'year_from': 1000},
           {'year_from': 1101}, {'period': 'song', 'books': 'd59df01avcw0'}]


@pytest.mark.parametrize('params', FILTERS)
@pytest.mark.parametrize('q,mode', [('學而', 'plain'), ('學而時習之', 'exact'), ('學而時習之', 'near'), ('學而 -子曰', 'plain')])
@pytest.mark.parametrize('group', ['book', 'none'])
def test_filters_and_order_same_as_reference(service, q, mode, group, params):
    """api 0.5.0：period／year 筛选与 sort=order，在同一份书目元数据下与参考实现逐字节相同。"""
    _, eng, _ = service
    meta = json.loads((ROOT / 'api/tests/fixtures/book_meta.json').read_text())
    ref = NaiveIndex({b: {'default': eds['default']} for b, eds in FIXTURE.items()},
                     snapshot='book-text@fixture', bookmeta=meta, bookinfo={b: {} for b in FIXTURE})
    saved = eng.bookmeta
    try:
        eng.bookmeta = {'source': meta['source'], 'books': {k: tuple(v) for k, v in meta['books'].items()}}
        p = {'q': q, 'mode': mode, 'group': group, 'sort': 'order', 'limit': 50, 'per_book': 20, **params}
        a, b = eng.handle('/v1/search', p), ref.handle('/v1/search', p)
        assert a[0] == b[0] and strip(a[1]) == strip(b[1])
        # 默认排序（原典加分）与参考实现的书序不同，只比命中的书与总数
        d = {**p, 'sort': 'default'}
        a, b = eng.handle('/v1/search', d), ref.handle('/v1/search', d)
        assert a[1]['total'] == b[1]['total']
    finally:
        eng.bookmeta = saved


def test_filters_without_bookmeta_unsupported(service):
    _, eng, _ = service
    saved = eng.bookmeta
    try:
        eng.bookmeta = None
        st, body = eng.handle('/v1/search', {'q': '學而', 'period': 'song'})
        assert st == 400 and body['error']['code'] == 'unsupported'
        st, body = eng.handle('/v1/search', {'q': '學而', 'sort': 'order'})
        assert st == 200 and body['query']['sort'] == 'order'
    finally:
        eng.bookmeta = saved


@pytest.mark.parametrize('params', [{'q': '學而', 'author': '朱熹'}, {'q': '學而', 'title': '论语'}, {'q': '論語'},
                                    {'q': '朱熹', 'group': 'none'}, {'q': '學而 -集注', 'title': '論語'},
                                    {'q': '學而', 'author': '孔子', 'books': 'd59df01bxyz1'}])
def test_bookinfo_same_as_reference(service, params):
    """api 0.8.0：author／title 筛选、catalog、books 在同一份书目下与参考实现相同（sort=order，避开题名加分）。"""
    import guji_search_ref as g
    _, eng, _ = service
    info = json.loads((ROOT / 'api/tests/fixtures/bookinfo.json').read_text())
    ref = NaiveIndex({b: {'default': eds['default']} for b, eds in FIXTURE.items()},
                     snapshot='book-text@fixture', bookinfo=info)
    saved = eng.catalog
    try:
        eng.catalog = g.Catalog(info)
        p = {'sort': 'order', 'limit': 50, 'per_book': 20, **params}
        a, b = eng.handle('/v1/search', p), ref.handle('/v1/search', p)
        assert a[0] == b[0] and strip(a[1]) == strip(b[1])
        # 默认排序：题名含查询的书加分
        st, body = eng.handle('/v1/search', {'q': '學而', 'title': '論語'})
        assert st == 200
    finally:
        eng.catalog = saved


def test_title_bonus():
    from guji_manticore import bookmeta
    counts = [('a', 50), ('b', 2)]
    assert bookmeta.order(None, counts) == counts
    assert bookmeta.order(None, counts, {'b': 3.0}) == [('b', 2), ('a', 50)]      # ln51≈3.93 < ln3+3≈4.10
    found = [('x', 'title', 'exact'), ('y', 'title', 'prefix'), ('z', 'author', 'contains')]
    assert bookmeta.title_bonus(found) == {'x': bookmeta.TITLE_EXACT_BONUS, 'y': bookmeta.TITLE_BONUS}
    # 搜「論語」：《論語》本身 1 段，《論語正義》62 段，都是题名命中
    assert bookmeta.order(None, [('zhengyi', 62), ('lunyu', 1)], {'lunyu': 10.0, 'zhengyi': 3.0})[0][0] == 'lunyu'
