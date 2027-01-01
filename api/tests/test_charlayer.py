"""book-text 新格式（char＋punct，没有 .md）的装载：转 Markdown、按分段符切段、没有标点时按页分段、有 .md 时读 .md。"""
import json

from guji_search_ref.loaders.charlayer import char_chapter_md
from guji_search_ref.loaders.guji import GujiLoader
from guji_search_ref.text import chapter_passages


def cell(page, col, n, ch, u, **kw):
    return {'a': f'{page}:{col}:{n}', 'c': ch, 'u': u, **kw}


def make_char():
    # 第 1 页：标题「漢書」，正文「高祖沛豐邑人」，夹注右「姓劉」左「字季」；第 2 页：「太史公曰」
    c1 = [cell(1, 1, i + 1, ch, i + 1) for i, ch in enumerate('漢書高祖沛豐邑人')]
    jz = [cell(1, 2, 1, '姓', 9), cell(1, 2, 2, '劉', 10), cell(1, 2, 3, '字', 11, lane='jz_l'), cell(1, 2, 4, '季', 12, lane='jz_l')]
    jz[0]['lane'] = 'jz_r'
    jz[1]['lane'] = 'jz_r'
    c3 = [cell(2, 1, i + 1, ch, 13 + i) for i, ch in enumerate('太史公曰')]
    return {'pages': [
        {'page': 1, 'columns': [{'col': 1, 'cells': c1}, {'col': 2, 'cells': jz}, {'col': 3, 'kind': 'blank', 'cells': []}]},
        {'page': 2, 'columns': [{'col': 1, 'cells': c3}]}]}


def make_punct():
    return {'punctuations': [
        {'mark': '##', 'kind': 'heading', 'pos': 'before', 'anchor': '1:1:1', 'u': 1},
        {'mark': '\n\n', 'kind': 'break', 'pos': 'after', 'anchor': '1:1:2', 'u': 2},
        {'mark': '，', 'kind': 'point', 'pos': 'after', 'anchor': '1:1:5', 'u': 5},
        {'mark': '。', 'kind': 'point', 'pos': 'after', 'anchor': '1:1:8', 'u': 8},
        {'mark': '\n\n', 'kind': 'break', 'pos': 'after', 'anchor': '2:1:4', 'u': 16},
    ]}


def test_punct_heading_break_jiazhu():
    md = char_chapter_md(make_char(), make_punct())
    assert md == '## 漢書\n\n高祖沛，豐邑人。<姓劉|字季>太史公曰\n'
    ps = chapter_passages(md)
    assert [p[4].strip() for p in ps] == ['## 漢書', '高祖沛，豐邑人。<姓劉|字季>太史公曰']


def test_anchor_only_old_punct():
    p = make_punct()
    for x in p['punctuations']:
        x.pop('u')
    assert char_chapter_md(make_char(), p) == char_chapter_md(make_char(), make_punct())


def test_no_punct_splits_by_page():
    md = char_chapter_md(make_char(), None)
    assert md == '漢書高祖沛豐邑人<姓劉|字季>\n\n太史公曰\n'
    assert len(chapter_passages(md)) == 1      # 段按行凑到约 TARGET 字，短段会并在一起（与 .md 一致）


def test_empty_and_blank():
    assert char_chapter_md({'pages': [{'page': 1, 'columns': [{'col': 1, 'kind': 'blank', 'cells': []}]}]}) == ''


def test_loader_char_only_and_md_first(tmp_path):
    root = tmp_path
    (root / 'index/texts').mkdir(parents=True)
    (root / 'index/texts/0.json').write_text(json.dumps({'988aaaaaaa1': [{'key': 'default'}]}))
    d = root / 'Book/a/a/1/988aaaaaaa1/default'
    d.mkdir(parents=True)
    (d / '01.char.json').write_text(json.dumps(make_char()))
    (d / '01.punct.json').write_text(json.dumps(make_punct()))
    (d / '02.char.json').write_text(json.dumps(make_char()))       # 02 没有 punct：按页
    (d / '03.char.json').write_text(json.dumps(make_char()))
    (d / '03.md').write_text('只读这个\n')                        # 03 同时有 md：读 md，不读 char
    loader = GujiLoader(root, 'abc1234')
    (unit,) = loader.units()
    rec = loader.load(unit)
    by = dict(rec.chapters)
    assert sorted(by) == ['01', '02', '03']
    assert by['01'].startswith('## 漢書')
    assert by['02'] == '漢書高祖沛豐邑人<姓劉|字季>\n\n太史公曰\n'
    assert by['03'] == '只读这个\n'
