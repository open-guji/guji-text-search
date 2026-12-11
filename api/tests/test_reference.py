"""参考实现的语义单测：这些断言就是规范。"""
import pytest

import guji_search_ref as g
from guji_search_ref.naive import NaiveIndex


def test_charmap_version():
    assert g.charmap_version() == 'charmap@66e5a872'


def test_stream_skips_punct_and_maps():
    o, n, off = g.stream('學而，時習之！AbC')
    assert ''.join(o) == '學而時習之abc'
    assert ''.join(n) == '学而时习之abc'
    assert off == [0, 1, 3, 4, 5, 7, 8, 9]


def test_zi_placeholder():
    o, n, off = g.stream(':zi[亻爾]曰')
    assert o == ['〓', '曰'] and off == [0, 7]


def test_query_rules():
    with pytest.raises(g.BadQuery):
        g.parse_query('，。')
    with pytest.raises(g.BadQuery):
        g.parse_query('學', mode='fuzzy')
    q = g.parse_query('之' * 70)
    assert q.truncated and len(q.norm) == g.MAX_Q
    assert not g.parse_query('學而時', 'near').near_active
    assert g.parse_query('學而時習', 'near').near_active


@pytest.mark.parametrize('raw,q,mode,hit', [
    ('子曰學而時習之', '学而时习之', 'plain', True),
    ('子曰學而時習之', '学而时习之', 'exact', False),
    ('子曰學而，時習之', '學而時習之', 'exact', True),
    ('學而時時習之', '學而時習之', 'plain', False),
    ('學而時時習之', '學而時習之', 'near', True),     # 原文多一字
    ('學而習之', '學而時習之', 'near', True),        # 原文少一字
    ('學而時學之', '學而時習之', 'near', True),      # 换一字
    ('學而時時學之', '學而時習之', 'near', False),   # 差两字
    ('學而:zi[亻爾]習之', '學而時習之', 'near', False),  # 通配不匹配占位
])
def test_modes(raw, q, mode, hit):
    assert g.matches_passage(raw, g.parse_query(q, mode)) is hit


def test_containment():
    texts = ['學而時習之', '学而时习之', '學而習之', '學而時時習之', '學,而時習之', '學而時學之', '不相干']
    for q in ['學而時習之', '学而时习之', '學而習之']:
        e, p, n = (g.parse_query(q, m) for m in ('exact', 'plain', 'near'))
        for t in texts:
            assert not g.matches_passage(t, e) or g.matches_passage(t, p)
            assert not g.matches_passage(t, p) or g.matches_passage(t, n)


def test_spans_overlap_and_offsets():
    raw = '之之之'
    assert g.find_spans(raw, g.parse_query('之之')) == [(0, 2), (1, 3)]
    raw = '𠮷學而'
    assert g.find_spans(raw, g.parse_query('學而')) == [(1, 3)]  # 码点偏移，𠮷 算 1


def test_passages_and_seq():
    md = '# 卷一\n\n甲乙丙。\n\n，。\n\n丁戊。\n'
    ps = g.chapter_passages(md)
    assert [p[0] for p in ps] == list(range(len(ps)))
    assert ps[0][3] == '卷一' and ps[0][4].startswith('# 卷一')
    assert all(g.norm_text(p[4]) for p in ps)


def test_long_line_split():
    md = ('甲' * 400 + '。') * 5 + '\n'
    ps = g.passages(md)
    assert len(ps) > 1 and all(len(g.orig_text(md[s:e])) <= g.text.MAXLEN for s, e, _ in ps)


def test_ids_roundtrip():
    r = g.parse_ref('guji:d59df01avcw0.default:001.3@學而時習之[1]')
    assert (r.book, r.edition, r.chapter, r.seq, r.quote, r.occurrence, r.level) == \
        ('d59df01avcw0', 'default', '001', 3, '學而時習之', 1, 'quote')
    assert g.format_ref('d59df01avcw0', 'default', '001', 3) == 'guji:d59df01avcw0.default:001.3'
    assert g.parse_ref('guji:d59df01avcw0.default').level == 'book'
    # 0.7.0：命名空间与书 id 放宽（大小写保留）
    r = g.parse_ref('cbdb-demo:Lunyu_1.default:0001.0')
    assert (r.ns, r.book, r.chapter, r.seq) == ('cbdb-demo', 'Lunyu_1', '0001', 0)
    assert g.parse_ref('guji:d59df01avcw0.default').ns == 'guji'
    assert g.format_ref('lunyu', 'default', '0001', 2, ns='demo') == 'demo:lunyu.default:0001.2'
    for bad in ['guji:D5.9.default', 'Guji:d59df01avcw0.default', '1ns:abc.default', 'guji:.default',
                'guji:' + 'a' * 65 + '.default', 'guji:d59df01avcw0.default:001.03', 'guji:d59df01avcw0.default:001@x[1]',
                'guji:d59df01avcw0.default:001.0@x[0]']:
        with pytest.raises(ValueError):
            g.parse_ref(bad)


def test_quote_ref_survives_punctuation_edit():
    raw = '學而時習之，又學而時習之。'
    pid = 'guji:d59df01avcw0.default:001.0'
    ref = g.occurrence_ref(pid, raw, 7, 12)
    assert ref.endswith('@學而時習之[2]')
    edited = '學而時習之；又「學而時習之」。'
    r = g.parse_ref(ref)
    s, e = g.resolve_quote(edited, r.quote, r.occurrence)
    assert edited[s:e] == '學而時習之'


def test_naive_counts_and_cursor(index):
    b = index.search({'q': '学而时习之'})
    assert b['total'] == {'passages': 3, 'books': 2, 'capped': False}
    first = index.search({'q': '之', 'group': 'none', 'limit': 2})
    seen = [h['id'] for h in first['hits']]
    cur = first['next_cursor']
    while cur:
        page = index.search({'q': '之', 'group': 'none', 'limit': 2, 'cursor': cur})
        seen += [h['id'] for h in page['hits']]
        cur = page['next_cursor']
    assert len(seen) == len(set(seen)) == first['total']['passages']


def test_naive_books_filter(index):
    b = index.search({'q': '学而时习之', 'books': 'd59df01avcw0,zzzzzzzzzzzz'})
    assert b['total']['books'] == 1
    assert [d['code'] for d in b['diagnostics']] == ['books_unknown']


def test_naive_edition(index):
    assert index.search({'q': '維基本', 'edition': 'wiki'})['total']['passages'] == 1
    assert index.search({'q': '維基本'})['total']['passages'] == 0


def test_han_ranges():
    from guji_search_ref.text import HAN
    for c in ['㐀', '一', '鿿', '豈', '﫿', '𠀀', '\U0003134f']:
        assert HAN.match(c), hex(ord(c))
    for c in ['', '쨥', 'Ａ', '', 'ﬀ', '。']:
        assert not HAN.match(c), hex(ord(c))
    assert g.orig_text('并州汾水溢。曰') == '并州汾水溢曰'


# ---- 0.4.0 查询语法：多短语 AND、"短语"、-排除 ----
@pytest.mark.parametrize('q,terms', [
    ('學而時習之', [(False, '学而时习之')]),
    ('學而 時習之', [(False, '学而'), (False, '时习之')]),
    ('舉人 -知縣', [(False, '举人'), (True, '知县')]),
    ('-知縣 舉人', [(False, '举人'), (True, '知县')]),          # 必含在前
    ('"學 而 時"', [(False, '学而时')]),                        # 引号里的空白忽略
    ('“学而 时习”　孔子', [(False, '学而时习'), (False, '孔子')]),  # 全角引号、全角空格
    ('+孔子 +孟子', [(False, '孔子'), (False, '孟子')]),
    ('孔子 孔子 孔子', [(False, '孔子')]),                      # 去重
    ('，。 孔子 -', [(False, '孔子')]),                          # 无可检索字的片段忽略
    ('學-而', [(False, '学而')]),                               # 词中的 - 只是标点
])
def test_terms(q, terms):
    got = g.parse_query(q)
    assert [(t.exclude, t.norm) for t in got.terms] == terms
    assert got.norm == ' '.join(('-' if e else '') + n for e, n in terms)


@pytest.mark.parametrize('q,mode', [
    ('-孔子', 'plain'),                       # 只有排除
    ('一 二 三 四 五 六 七 八 九', 'plain'),   # 超过 MAX_TERMS
    ('學而 時習之', 'near'),                   # near 只收一个短语
    ('學而時習之 -子曰', 'near'),
])
def test_terms_rejected(q, mode):
    with pytest.raises(g.BadQuery):
        g.parse_query(q, mode)


@pytest.mark.parametrize('raw,q,mode,hit', [
    ('子曰學而時習之', '學而 時習之', 'plain', True),
    ('學而，不亦說乎。時習之', '學而 時習之', 'plain', True),   # AND 不要求相邻
    ('學而，不亦說乎', '學而 時習之', 'plain', False),
    ('子曰學而時習之', '子曰 -學而', 'plain', False),
    ('子曰有朋', '子曰 -學而', 'plain', True),
    ('子曰学而', '子曰 -學而', 'plain', False),                 # 排除也走归一
    ('子曰学而', '子曰 -學而', 'exact', True),                  # exact 下排除只认原字形
    ('子曰學而', '子曰 -學而', 'exact', False),
    ('爲政以德', '爲政 以德', 'exact', True),
    ('為政以德', '爲政 以德', 'exact', False),
])
def test_terms_match(raw, q, mode, hit):
    assert g.matches_passage(raw, g.parse_query(q, mode)) is hit


def test_terms_spans_and_single_unchanged():
    raw = '學而時習之，學而'
    assert g.find_spans(raw, g.parse_query('學而 習之')) == [(0, 2), (3, 5), (6, 8)]
    assert g.find_spans(raw, g.parse_query('學而 -子曰')) == [(0, 2), (6, 8)]   # 排除的不出位置
    one, quoted = g.parse_query('學而'), g.parse_query('"學而"')
    assert one == g.parse_query('學而') and one.norm == quoted.norm and one.single


def test_terms_containment():
    """多短语时仍有 exact ⊆ plain；AND 的命中 ⊆ 每个短语单查的命中；加排除只会变少。"""
    texts = ['子曰學而時習之', '子曰学而时习之', '學而時習之', '子曰有朋', '子曰', '学而']
    for t in texts:
        both = g.matches_passage(t, g.parse_query('子曰 學而'))
        assert not both or (g.matches_passage(t, g.parse_query('子曰')) and g.matches_passage(t, g.parse_query('學而')))
        assert not g.matches_passage(t, g.parse_query('子曰 學而', 'exact')) or both
        assert not g.matches_passage(t, g.parse_query('子曰 -學而')) or g.matches_passage(t, g.parse_query('子曰'))


# ---- 0.5.0 书目筛选与 sort=order ----
import json as _json  # noqa: E402
from pathlib import Path as _Path  # noqa: E402

_FIX = _Path(__file__).parent / 'fixtures'


def _idx(meta=True):
    corpus = _json.loads((_FIX / 'corpus.json').read_text())
    return NaiveIndex(corpus, bookmeta=_json.loads((_FIX / 'book_meta.json').read_text()) if meta else None)


def _books(body):
    return [x['book_id'] for x in body['groups']]


@pytest.mark.parametrize('params,books', [
    ({'period': 'pre-qin'}, ['d59df01avcw0']),
    ({'period': ['song']}, ['d59df01bxyz1']),
    ({'period': 'pre-qin,song'}, None),                      # None：与不筛选相同
    ({'year_to': 0}, ['d59df01avcw0']),                      # 作者年 -479
    ({'year_from': 1000}, ['d59df01bxyz1']),                 # 无作者年，取宋的中值 1100
    ({'year_from': 1101}, []),
    ({'year_from': -479, 'year_to': -479}, ['d59df01avcw0']),  # 两端都含
    ({'period': 'song', 'books': 'd59df01avcw0'}, []),       # 与 books 是 AND
])
def test_filters(params, books):
    idx = _idx()
    st, base = idx.handle('/v1/search', {'q': '學而'})
    st, body = idx.handle('/v1/search', {'q': '學而', **params})
    assert st == 200
    want = _books(base) if books is None else books
    assert sorted(_books(body)) == sorted(want)
    counts = {x['book_id']: x['hit_count'] for x in base['groups']}
    assert all(x['hit_count'] == counts[x['book_id']] for x in body['groups'])   # 筛选只去书，不改书内计数
    assert body['versions']['bookmeta'] == 'book-index@fixture'


@pytest.mark.parametrize('params,code', [
    ({'period': 'tang'}, 'bad_query'),
    ({'year_from': 'abc'}, 'bad_query'),
    ({'year_from': 1500, 'year_to': 1000}, 'bad_query'),
    ({'year_to': 99999}, 'bad_query'),
    ({'sort': 'random'}, 'bad_query'),
])
def test_filter_errors(params, code):
    st, body = _idx().handle('/v1/search', {'q': '學而', **params})
    assert st == 400 and body['error']['code'] == code


def test_filters_need_bookmeta():
    idx = _idx(meta=False)
    st, body = idx.handle('/v1/search', {'q': '學而', 'period': 'song'})
    assert st == 400 and body['error']['code'] == 'unsupported'
    assert 'bookmeta' not in idx.versions() and idx.capabilities()['filters'] == []


def test_sort_order():
    idx = _idx()
    st, d = idx.handle('/v1/search', {'q': '學而'})
    st, o = idx.handle('/v1/search', {'q': '學而', 'sort': 'order'})
    assert _books(o) == sorted(_books(d)) and o['total'] == d['total'] and o['query']['sort'] == 'order'
    st, flat = idx.handle('/v1/search', {'q': '學而', 'sort': 'order', 'group': 'none', 'limit': 50})
    ids = [h['id'] for h in flat['hits']]
    assert [i.split('.')[0] for i in ids] == sorted(i.split('.')[0] for i in ids)
