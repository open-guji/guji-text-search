"""装载器：guji（book-text＋book-index）与 jsonl（CBDB 格式）都装成同样的书记录；标题树解析。"""
import json

import pytest
from pathlib import Path

from guji_search_ref.loaders import book_passages, corpus_dict, open_loader, toc_path
from guji_search_ref.loaders.guji import GujiLoader
from guji_search_ref.loaders.jsonl import JsonlLoader
from guji_search_ref.naive import NaiveIndex

FIX = Path(__file__).parent / 'fixtures'
CORPUS = json.loads((FIX / 'corpus.json').read_text())


def write_booktext(root):
    for book, eds in CORPUS.items():
        t = book[-3:]
        for ed, chs in eds.items():
            d = root / 'Work' / t[0] / t[1] / t[2] / book / ed
            d.mkdir(parents=True)
            for ch, md in chs.items():
                (d / f'{ch}.md').write_text(md, encoding='utf-8')
    (root / 'index/texts').mkdir(parents=True)
    (root / 'index/texts/0.json').write_text(json.dumps(
        {b: [{'key': 'default', 'kind': 'transcription', 'label': '維基文庫', 'script': 'hant', 'quality': 'source'}]
         for b in CORPUS}, ensure_ascii=False), encoding='utf-8')


def write_bookindex(root):
    w = root / 'Work/v/c/w'
    w.mkdir(parents=True)
    (w / 'd59df01avcw0-論語.json').write_text(json.dumps(
        {'title': '論語', 'period': 'pre-qin', 'dynasty': '春秋',
         'authors': [{'name': '孔子弟子', 'role': '撰', 'entity_id': 'e0000001'}]}, ensure_ascii=False), encoding='utf-8')
    e = root / 'Entity/0/0/1'
    e.mkdir(parents=True)
    (e / 'e0000001-孔子弟子.json').write_text(json.dumps({'dates': {'death': -450}}), encoding='utf-8')


def test_guji_loader(tmp_path):
    write_booktext(tmp_path / 'bt')
    write_bookindex(tmp_path / 'bi')
    ld = GujiLoader(tmp_path / 'bt', 'abcdef123', tmp_path / 'bi')
    assert ld.snapshot() == 'book-text@abcdef1'
    units = ld.units()
    assert [u[0] for u in units] == sorted(CORPUS)
    recs = {r.id: r for r in map(ld.load, units)}
    lun = recs['d59df01avcw0']
    assert dict(lun.chapters) == CORPUS['d59df01avcw0']['default']
    assert lun.meta == {'title': '論語', 'authors': [{'name': '孔子弟子', 'role': '撰'}], 'period': 'pre-qin',
                        'year': -450, 'dynasty': '春秋', 'edition_label': '維基文庫', 'script': 'hant',
                        'quality': 'source'}
    assert lun.source_bytes == sum(len(m.encode()) for m in CORPUS['d59df01avcw0']['default'].values())
    assert recs['d59df01bxyz1'].meta == {'edition_label': '維基文庫', 'script': 'hant', 'quality': 'source'}
    # 没有 book-index 也能装
    assert GujiLoader(tmp_path / 'bt').load(units[0]).chapters == lun.chapters
    # 参考实现经装载器读到的语料与 fixture 相同
    assert corpus_dict(ld) == {b: {'default': e['default']} for b, e in CORPUS.items()}


def test_toc_tree():
    from guji_search_ref.loaders import BookRecord
    rec = BookRecord('d59df01test01', chapters=[
        ('001', '## 卷1\n\n## 巡幸\n天皇幸於蒼梧。\n\n## 燕言\n征君遊古息國。\n'),
        ('002', '# 卷二\n\n## 選舉\n\n### 舉人\n李安仁授知縣。\n\n## 兵事\n總兵禦之。\n'),
        ('003', '無標題之章。\n'),
    ])
    ps, toc = book_passages(rec)
    paths = {(ch, seq): (h, toc_path(toc, t)) for ch, seq, _s, _l, _r, h, t in ps}
    assert paths[('001', 0)] == (2, ['卷1'])                 # 章首标题并入章节点
    assert paths[('001', 2)] == (0, ['卷1', '巡幸'])
    assert paths[('001', 4)] == (0, ['卷1', '燕言'])          # 同级标题不嵌套
    assert paths[('002', 2)] == (3, ['卷二', '選舉', '舉人'])
    assert paths[('002', 3)] == (0, ['卷二', '選舉', '舉人'])
    assert paths[('002', 5)] == (0, ['卷二', '兵事'])          # 回到 ## 级
    assert paths[('003', 0)] == (0, ['003'])                  # 没有标题用章号
    assert [t[2] for t in toc] == [0, 2, 2, 0, 2, 3, 2, 0]


CBDB = [
    {'id': 'jiangnan_TZ', 'title': '江南通志', 'author': '尹繼善', 'period': '清', 'year': 1737,
     'pages': ['乾隆元年 舉人 李安仁 授知縣。', '# 非標題\n水利志：修築隄岸。', '鄭成功入崇明界。'],
     'sections': [{'title': '卷一!選舉', 'start_page': 1, 'end_page': 2}, {'title': '卷二!兵事', 'start_page': 3}]},
    {'id': 'mou-shu', 'title': '某書', 'authors': [{'name': '甲', 'role': '注'}], 'period': 'song',
     'edition': 'v2', 'chapters': [{'id': '001', 'text': '# 序\n\n學而時習之。'}]},
    {'id': 'x3', 'title': '無朝代', 'period': '火星', 'pages': ['天地玄黃。']},
]


def test_jsonl_loader(tmp_path):
    p = tmp_path / 'books.jsonl'
    p.write_text('\n'.join(json.dumps(b, ensure_ascii=False) for b in CBDB) + '\n', encoding='utf-8')
    ld = open_loader('jsonl', path=p)
    assert ld.snapshot().startswith('jsonl:books@')
    recs = {r.id: r for r in map(ld.load, ld.units())}
    a = recs['jiangnan_TZ']
    assert [c for c, _ in a.chapters] == ['0001', '0002', '0003']
    assert a.chapters[0][1].startswith('### 選舉\n\n乾隆元年')       # 「卷一!選舉」= 第 2 级
    assert a.chapters[1][1].startswith('＃ 非標題')                          # 正文里的 # 行被转义
    assert a.meta == {'title': '江南通志', 'authors': [{'name': '尹繼善', 'role': None}], 'period': 'qing',
                      'dynasty': '清', 'year': 1737}
    ps, toc = book_passages(a)
    assert [t[4] for t in toc if t[2]] == []                      # 页首标题并入章节点
    assert [t[4] for t in toc] == ['選舉', '0002', '兵事']
    assert all(h == 0 for *_x, h, _t in ps[1:2])
    b = recs['mou-shu']
    assert b.edition == 'v2' and b.meta['authors'] == [{'name': '甲', 'role': '注'}] and b.meta['period'] == 'song'
    c = recs['x3']
    assert 'period' not in c.meta and c.meta['dynasty'] == '火星'
    # 参考实现能直接查
    assert ld.namespace == 'books'                                # 命名空间默认取文件名
    idx = NaiveIndex(corpus_dict(ld), snapshot=ld.snapshot(), namespace=ld.namespace)
    st, body = idx.handle('/v1/search', {'q': '舉人 知縣', 'group': 'none'})
    assert st == 200 and body['total']['passages'] == 1
    pid = body['hits'][0]['id']
    assert pid == 'books:jiangnan_TZ.default:0001.1'
    assert idx.handle('/v1/fetch', {'id': pid})[0] == 200
    assert idx.handle('/v1/fetch', {'id': pid.replace('books:', 'guji:')})[0] == 404
    assert idx.handle('/v1/capabilities', {})[1]['corpus']['namespace'] == 'books'


def test_jsonl_bad_ids(tmp_path):
    p = tmp_path / '2024 Demo.jsonl'
    p.write_text(json.dumps({'id': 'a.b', 'pages': ['x']}) + '\n')
    ld = JsonlLoader(p)
    assert ld.namespace == 'x-2024-demo'
    with pytest.raises(ValueError):
        ld.units()
    with pytest.raises(ValueError):
        JsonlLoader(p, namespace='Bad')
