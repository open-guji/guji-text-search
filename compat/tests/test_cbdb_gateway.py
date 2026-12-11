"""把 guji 数据源登记进真的 CBDB 网关（fulltext_search，装在对照提交），和一个本地 jsonl 库一起查。
没装 CBDB 网关就跳过（CI 的 compat 任务会装）。"""
import json
from pathlib import Path

import pytest

fs = pytest.importorskip('fulltext_search')

from fastapi.testclient import TestClient  # noqa: E402
from fulltext_search.app import create_app  # noqa: E402
from fulltext_search.config import load  # noqa: E402
from fulltext_search.models import SourceInfo  # noqa: E402
from fulltext_search.service import Registry  # noqa: E402
from fulltext_search.sources import build_source  # noqa: E402
from fulltext_search.sources.jsonl import JsonlSource  # noqa: E402

from guji_search_ref.naive import NaiveIndex  # noqa: E402
from guji_search_ref.serve import start_background  # noqa: E402

FIX = Path(__file__).resolve().parents[2] / 'api/tests/fixtures'
GZ = [{'id': 'A1', 'title': '江南通志', 'author': '尹繼善', 'period': '清', 'year': 1737,
       'pages': ['學而時習之 見於志中。', '物產：稻、麥。'], 'sections': []}]


@pytest.fixture(scope='module')
def gw(tmp_path_factory):
    tmp = tmp_path_factory.mktemp('gw')
    srv, url = start_background(NaiveIndex(json.loads((FIX / 'corpus.json').read_text()), snapshot='fixture',
                                           bookmeta=json.loads((FIX / 'book_meta.json').read_text())))
    titles = tmp / 'titles.json'
    titles.write_text(json.dumps({'d59df01avcw0': '論語'}, ensure_ascii=False))
    guji = build_source({'type': 'guji_cbdb_compat.source:GujiSource', 'url': url, 'titles': str(titles),
                         'bookmeta': str(FIX / 'book_meta.json')})
    data = tmp / 'gz.jsonl'
    data.write_text('\n'.join(json.dumps(b, ensure_ascii=False) for b in GZ), encoding='utf-8')
    gz = JsonlSource(SourceInfo('gz', {'en': 'Test gazetteers', 'zh-Hant': '測試方志'}, {'en': 'demo'}, []),
                     tmp / 'gz.sqlite', data)
    gz.build(progress=lambda *_: None)
    c = TestClient(create_app(load(None), Registry([gz, guji])), client=('127.0.0.1', 5000))
    yield c
    srv.shutdown()


def test_guji_listed(gw):
    dbs = {d['name']: d for d in gw.get('/v1/databases').json()['databases']}
    assert dbs['guji']['scopes'] == ['page'] and dbs['guji']['stats']['books'] == 2


def test_guji_alone(gw):
    b = gw.get('/v1/search', params={'q': '学而时习之', 'db': 'guji'}).json()   # 简体也查得到
    assert set(b['groups']) == {'database', 'page'}
    p = b['groups']['page']
    assert p['total'] == 3 and p['hits'][0]['db'] == 'guji'


def test_merged_with_local_source(gw):
    b = gw.get('/v1/search', params={'q': '學而時習之', 'db': 'gz,guji', 'scope': 'page'}).json()
    p = b['groups']['page']
    assert {h['db'] for h in p['hits']} == {'gz', 'guji'}
    assert p['total'] == 4 and 'error' not in p


def test_period_filter_passes_through(gw):
    b = gw.get('/v1/search', params={'q': '學而', 'db': 'guji', 'scope': 'page', 'period': '先秦'}).json()
    assert {h['meta']['book_id'] for h in b['groups']['page']['hits']} == {'d59df01avcw0'}
    assert b['groups']['page']['hits'][0]['meta']['period'] == '先秦'


def test_alias_and_offset(gw):
    a = gw.get('/v1/search', params={'q': '學而', 'db': '開源古籍', 'scope': 'page', 'limit': 50}).json()
    ids = [h['id'] for h in a['groups']['page']['hits']]
    b = gw.get('/v1/search', params={'q': '學而', 'db': 'guji', 'scope': 'page', 'limit': 2, 'offset': 2}).json()
    assert [h['id'] for h in b['groups']['page']['hits']] == ids[2:4]


def test_book_lookup(gw):
    r = gw.get('/v1/databases/guji/books/d59df01avcw0')
    assert r.status_code == 200 and r.json()['title'] == '論語'
