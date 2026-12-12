"""换文本（规范 0.7.0）：CBDB 格式 jsonl 经装载器建 Manticore 库，带自己的命名空间，与参考引擎逐字节相同。"""
import json
import os
import sys

import pytest

from conftest import BIN, ROOT

sys.path.insert(0, str(ROOT / 'api/reference'))
from guji_search_ref.loaders import corpus_dict  # noqa: E402
from guji_search_ref.loaders.jsonl import JsonlLoader  # noqa: E402
from guji_search_ref.naive import NaiveIndex  # noqa: E402

SRC = ROOT / 'api/tests/fixtures/cbdb-demo.jsonl'


def strip(body):
    body = json.loads(json.dumps(body))
    if 'versions' in body:
        body['versions'].pop('engine', None)
    return body


@pytest.fixture(scope='module')
def pair(tmp_path_factory):
    if not BIN:
        pytest.skip('设 MANTICORE_BIN 指向 Manticore 的 usr/bin 才跑')
    from guji_manticore import build
    from guji_manticore.engine import Engine
    from guji_manticore.searchd import Searchd
    from guji_manticore import bookmeta
    tmp = tmp_path_factory.mktemp('mtj')
    port = 19950 + os.getpid() % 40
    build.main(['all', '--jsonl', str(SRC), '--namespace', 'cbdb-demo', '--data', str(tmp / 'data'),
                '--bin', BIN, '--port', str(port), '--jobs', '1'])
    sd = Searchd(tmp / 'data', BIN, port).__enter__()
    eng = Engine(tmp / 'data/store.sqlite', sd.endpoint, budget_s=10, site_url='https://example.org')
    ld = JsonlLoader(SRC, namespace='cbdb-demo')
    info = {r.id: r.meta for r in (ld.load(u) for u in ld.units())}
    yield eng, NaiveIndex(corpus_dict(ld), snapshot=ld.snapshot(), namespace=ld.namespace, bookinfo=info,
                     bookmeta=bookmeta.from_info(info, 'jsonl:cbdb-demo.jsonl'))
    sd.__exit__(None, None, None)


def test_jsonl_same_as_reference(pair):
    eng, naive = pair
    caps = eng.handle('/v1/capabilities', {})[1]
    assert caps['corpus']['namespace'] == 'cbdb-demo' and caps['corpus']['books'] == 3
    # 0.8.1：建库时由书目写出 book_meta.json，period／year 筛选与原典排序随之打开
    assert eng.bookmeta is not None and eng.bookmeta['source'] == 'jsonl:cbdb-demo.jsonl'
    assert set(eng.bookmeta['books']) == {'lunyu', 'mengzi', 'Gz_A1'} and 'period' in caps['filters']
    st, body = eng.handle('/v1/search', {'q': '學而時習之', 'group': 'none'})
    assert st == 200 and body['total'] == {'passages': 2, 'books': 2, 'capped': False}
    assert {h['id'] for h in body['hits']} == {'cbdb-demo:lunyu.default:0001.1', 'cbdb-demo:Gz_A1.default:0001.1'}
    assert all('url' not in h for h in body['hits'])          # 别的语料没有本站阅读页
    assert body['books']['lunyu']['title'] == '論語' and body['books']['Gz_A1']['period'] == 'qing'
    st, body = eng.handle('/v1/search', {'q': '論語'})                    # 题名命中
    assert body['catalog'] == [{'book_id': 'lunyu', 'field': 'title', 'match': 'exact'}]
    for path, p in [('/v1/search', {'q': '學而', 'mode': 'plain'}),
                    ('/v1/search', {'q': '舉人 知縣', 'group': 'none'}),
                    ('/v1/search', {'q': '學而', 'books': 'lunyu,Gz_A1'}),
                    ('/v1/fetch', {'id': 'cbdb-demo:lunyu.default:0001.1@學而時習之[1]', 'context': 1}),
                    ('/v1/fetch', {'id': 'guji:lunyu.default:0001.1'}),
                    ('/v1/list', {'book': 'Gz_A1'}),
                    ('/v1/search', {'q': '子曰', 'author': '孔子', 'sort': 'order'}),
                    ('/v1/search', {'q': '學而', 'title': '江南', 'group': 'none'})]:
        a, b = eng.handle(path, p), naive.handle(path, p)
        assert a[0] == b[0] and strip(a[1]) == strip(b[1]), (path, p)
    assert eng.handle('/v1/fetch', {'id': 'guji:lunyu.default:0001.1'})[0] == 404
    # 0.9.0 索引属性：时代序号＋1、成书年
    from guji_manticore.searchd import sql
    no = {r['book']: r['period'] for r in sql(eng.endpoint, 'SELECT book, period, year FROM corpus_rt LIMIT 100')}
    years = {r['book']: r['year'] for r in sql(eng.endpoint, 'SELECT book, year FROM corpus_rt LIMIT 100')}
    bn = eng.store.book_no
    assert no[bn['Gz_A1']] == 11 and years[bn['Gz_A1']] == 1737 and no[bn['lunyu']] == 1 and years[bn['lunyu']] == -450
