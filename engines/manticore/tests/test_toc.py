"""标题树（规范 0.9.0）：path、target=headings、section 与参考实现逐字节相同；索引带 hlev／period／year 属性。"""
import json
import os
import sys

import pytest

from conftest import BIN, ROOT, write_tree

sys.path.insert(0, str(ROOT / 'api/reference'))
from guji_search_ref.naive import NaiveIndex  # noqa: E402

CORPUS = {'aaaa0000bbbb': {'default': {          # 同 api/tests/test_headings.py
    '001': '# 卷一\n\n## 學而\n\n子曰學而時習之。\n\n### 小節\n\n文一。\n\n## 為政\n\n子曰為政以德。\n',
    '002': '無標題正文學而。\n\n## 學而續\n\n續文。\n',
}}}

CORPUS2 = {**CORPUS, 'aaaa0000cccc': {'default': {
    '01': '## 甲\n\n學而一。\n\n# 乙\n\n學而二。\n\n## 丙\n\n學而三。\n',     # 章首 ## 之后又有 #
}}}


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
    tmp = tmp_path_factory.mktemp('mth')
    write_tree(tmp / 'book-text', CORPUS2)
    port = 19910 + os.getpid() % 40
    build.main(['all', '--text-root', str(tmp / 'book-text'), '--commit', 'fixture0', '--data', str(tmp / 'data'),
                '--bin', BIN, '--port', str(port), '--jobs', '1'])
    sd = Searchd(tmp / 'data', BIN, port).__enter__()
    eng = Engine(tmp / 'data/store.sqlite', sd.endpoint, budget_s=10)
    yield eng, sd, NaiveIndex(CORPUS2, snapshot='book-text@fixture', bookinfo={b: {} for b in CORPUS2})
    sd.__exit__(None, None, None)


@pytest.mark.parametrize('q', ['學而', '学而', '卷一', '小節 -學而', '甲', '乙', '丙', '學而 續'])
@pytest.mark.parametrize('mode', ['plain', 'exact', 'near'])
@pytest.mark.parametrize('target', ['passages', 'headings'])
@pytest.mark.parametrize('group', ['book', 'none'])
def test_same_as_reference(pair, q, mode, target, group):
    eng, _, naive = pair
    p = {'q': q, 'mode': mode, 'target': target, 'group': group, 'limit': 50, 'per_book': 20}
    a, b = eng.handle('/v1/search', p), naive.handle('/v1/search', p)
    assert a[0] == b[0] and strip(a[1]) == strip(b[1]), p


def test_fetch_and_caps(pair):
    eng, sd, naive = pair
    for pid in ['guji:aaaa0000bbbb.default:001.4', 'guji:aaaa0000cccc.default:01.5', 'guji:aaaa0000bbbb.default:002.0']:
        a, b = eng.handle('/v1/fetch', {'id': pid, 'context': 1}), naive.handle('/v1/fetch', {'id': pid, 'context': 1})
        assert a[0] == b[0] == 200 and strip(a[1]) == strip(b[1])
    assert eng.handle('/v1/capabilities', {})[1]['targets'] == ['passages', 'headings']
    rows = sd.sql('SELECT id, hlev, period, year FROM corpus_rt ORDER BY id ASC LIMIT 3')
    assert [r['hlev'] for r in rows] == [1, 2, 0] and all(r['period'] == 0 and r['year'] == -9999 for r in rows)


def test_old_index_has_no_headings(pair):
    eng, _, _ = pair
    saved = eng._targets
    try:
        eng._targets = ['passages']           # 0.9.0 以前建的索引没有 hlev 属性
        st, b = eng.handle('/v1/search', {'q': '學而', 'target': 'headings'})
        assert b['error']['code'] == 'unsupported'
        assert eng.handle('/v1/search', {'q': '學而'})[0] == 200
    finally:
        eng._targets = saved
