"""rank=origin 的打分与书表生成（不需要 Manticore）。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from guji_manticore import bookmeta  # noqa: E402


def test_earlier_beats_more_hits():
    meta = {'old': (0, None), 'late': (10, None)}
    assert bookmeta.origin_score(meta, 'old', 1) > bookmeta.origin_score(meta, 'late', 500)


def test_author_year_beats_period_and_missing_is_not_zero():
    meta = {'a': (7, 1090), 'b': (7, 1155), 'c': (7, None), 'u': (None, None)}
    assert bookmeta.origin_score(meta, 'a', 1) > bookmeta.origin_score(meta, 'b', 1)        # 同代作者年早者先
    assert bookmeta.book_year(meta, 'c') == 1100 and bookmeta.book_year(meta, 'u') == bookmeta.UNKNOWN_YEAR
    assert bookmeta.origin_score(meta, 'a', 1) > bookmeta.origin_score(meta, 'zzz', 1)       # 书不在表里按未知算，不当 0 年
    assert bookmeta.origin_score(meta, 'a', 5) > bookmeta.origin_score(meta, 'a', 1)


def test_build_from_book_index(tmp_path):
    bi = tmp_path
    (bi / 'Work/a/b/c').mkdir(parents=True)
    (bi / 'Work/a/b/c/d59f00000abc-論語.json').write_text(json.dumps(
        {'period': 'pre-qin', 'dynasty': '清', 'authors': [{'entity_id': 'e1'}]}))
    (bi / 'Entity/x/y/z').mkdir(parents=True)
    (bi / 'Entity/x/y/z/e1-某.json').write_text(json.dumps({'dates': {'birth': -551, 'death': [-479]}}))
    (bi / 'Work/d/e/f').mkdir(parents=True)
    (bi / 'Work/d/e/f/d59f00000def-無.json').write_text(json.dumps({'title': 'x'}))
    out = bookmeta.build(bi, ['d59f00000abc', 'd59f00000def', 'd59f00000nope'])
    assert out['books'] == {'d59f00000abc': [0, -479]}   # period 优先于 dynasty；死年取列表首项
