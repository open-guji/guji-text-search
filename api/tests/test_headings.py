"""标题树（规范 0.9.0）：命中的 path、target=headings 与 section。"""
from guji_search_ref.naive import NaiveIndex

BOOK = 'aaaa0000bbbb'
CORPUS = {BOOK: {'default': {
    '001': '# 卷一\n\n## 學而\n\n子曰學而時習之。\n\n### 小節\n\n文一。\n\n## 為政\n\n子曰為政以德。\n',
    '002': '無標題正文學而。\n\n## 學而續\n\n續文。\n',
}}}
ID = lambda ch, seq: f'guji:{BOOK}.default:{ch}.{seq}'


def test_paths():
    idx = NaiveIndex(CORPUS)
    st, b = idx.handle('/v1/search', {'q': '學而', 'group': 'none', 'limit': 50})
    got = {h['id']: h['path'] for h in b['hits']}
    assert got == {ID('001', 1): ['卷一', '學而'], ID('001', 2): ['卷一', '學而'],
                   ID('002', 0): ['002'], ID('002', 1): ['002', '學而續']}
    assert idx.handle('/v1/fetch', {'id': ID('001', 4)})[1]['path'] == ['卷一', '學而', '小節']
    assert idx.handle('/v1/fetch', {'id': ID('001', 6)})[1]['path'] == ['卷一', '為政']


def test_headings_target():
    idx = NaiveIndex(CORPUS)
    st, b = idx.handle('/v1/search', {'q': '学而', 'target': 'headings', 'group': 'none'})   # 简体也能搜到
    assert st == 200 and b['query']['target'] == 'headings' and b['total']['passages'] == 2
    s1, s2 = (h['section'] for h in b['hits'])
    assert s1 == {'level': 2, 'title': '學而', 'path': ['卷一', '學而'], 'first': ID('001', 1), 'last': ID('001', 4),
                  'passages': 4}
    assert s2 == {'level': 2, 'title': '學而續', 'path': ['002', '學而續'], 'first': ID('002', 1),
                  'last': ID('002', 2), 'passages': 2}
    st, b = idx.handle('/v1/search', {'q': '卷一', 'target': 'headings', 'group': 'none'})
    assert b['hits'][0]['section']['passages'] == 7 and b['hits'][0]['section']['last'] == ID('001', 6)  # 章首标题领整章
    st, b = idx.handle('/v1/search', {'q': '小節 -學而', 'target': 'headings'})
    assert b['total'] == {'passages': 1, 'books': 1, 'capped': False}
    assert 'section' not in idx.handle('/v1/search', {'q': '學而'})[1]['groups'][0]['hits'][0]
    assert idx.handle('/v1/search', {'q': '學而', 'target': 'toc'})[0] == 400
    assert idx.handle('/v1/capabilities', {})[1]['targets'] == ['passages', 'headings']
