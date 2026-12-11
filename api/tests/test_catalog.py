"""书目（规范 0.8.0）：author／title 筛选、catalog 列表、books 字典。"""
import json
from pathlib import Path

from guji_search_ref.catalog import Catalog
from guji_search_ref.match import parse_query
from guji_search_ref.naive import NaiveIndex

FIX = Path(__file__).resolve().parent / 'fixtures'
CORPUS = json.loads((FIX / 'corpus.json').read_text())
INFO = json.loads((FIX / 'bookinfo.json').read_text())


def test_filters(index):
    st, all_ = index.handle('/v1/search', {'q': '學而'})
    assert st == 200 and all_['total']['books'] == 2
    st, b = index.handle('/v1/search', {'q': '學而', 'author': '朱熹'})
    assert [g['book_id'] for g in b['groups']] == ['d59df01bxyz1'] and b['query']['author'] == '朱熹'
    st, b = index.handle('/v1/search', {'q': '學而', 'title': '论语集'})          # 简体也能匹配
    assert [g['book_id'] for g in b['groups']] == ['d59df01bxyz1'] and b['query']['title'] == '论语集'
    # 筛选只去书，书内计数不变
    want = {g['book_id']: g['hit_count'] for g in all_['groups']}
    assert b['groups'][0]['hit_count'] == want['d59df01bxyz1']
    st, b = index.handle('/v1/search', {'q': '學而', 'title': '論語', 'author': '孔子', 'period': 'song'})
    assert st == 200 and b['total']['books'] == 0 and b['catalog'] == []
    assert index.handle('/v1/search', {'q': '學而', 'author': '，'})[0] == 400
    assert index.handle('/v1/search', {'q': '學而', 'title': '字' * 65})[0] == 400


def test_catalog_and_books(index):
    st, b = index.handle('/v1/search', {'q': '論語'})
    assert b['catalog'] == [{'book_id': 'd59df01avcw0', 'field': 'title', 'match': 'exact'},
                            {'book_id': 'd59df01bxyz1', 'field': 'title', 'match': 'prefix'}]
    assert b['books']['d59df01avcw0']['title'] == '論語' and b['books']['d59df01bxyz1']['dynasty'] == '南宋'
    st, b = index.handle('/v1/search', {'q': '朱熹'})
    assert b['catalog'] == [{'book_id': 'd59df01bxyz1', 'field': 'author', 'match': 'contains'}]
    st, b = index.handle('/v1/search', {'q': '論語 -集注'})
    assert [c['book_id'] for c in b['catalog']] == ['d59df01avcw0']
    st, b = index.handle('/v1/search', {'q': '集注', 'books': 'd59df01avcw0'})       # books 也限定 catalog
    assert b['catalog'] == [] and b['books'] == {}
    st, b = index.handle('/v1/search', {'q': '學而時習之', 'group': 'none'})
    assert set(b['books']) == {h['book_id'] for h in b['hits']}
    caps = index.handle('/v1/capabilities', {})[1]
    assert caps['catalog'] is True and caps['filters'][-2:] == ['author', 'title']


def test_without_bookinfo():
    idx = NaiveIndex(CORPUS)
    st, b = idx.handle('/v1/search', {'q': '論語'})
    assert st == 200 and 'catalog' not in b and 'books' not in b
    st, b = idx.handle('/v1/search', {'q': '學而', 'author': '朱熹'})
    assert b['error']['code'] == 'unsupported'
    assert idx.handle('/v1/capabilities', {})[1]['catalog'] is False


def test_catalog_unit():
    c = Catalog({**INFO, 'x': {'title': '', 'authors': [{'name': '朱熹'}], 'period': 'mars'}})
    assert c.entry('x') == {'authors': [{'name': '朱熹', 'role': None}]}            # 空值与认不出的时代不出
    found = c.matches(parse_query('朱熹'))
    assert [(b, f) for b, f, _ in found] == [('d59df01bxyz1', 'author'), ('x', 'author')]


def test_list_carries_book(index):
    assert index.handle('/v1/list', {'book': 'd59df01bxyz1'})[1]['book']['title'] == '論語集注'
    assert 'book' not in NaiveIndex(CORPUS).handle('/v1/list', {'book': 'd59df01bxyz1'})[1]
