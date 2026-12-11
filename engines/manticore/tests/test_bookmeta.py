"""默认排序的「原典加分」打分与书表生成（不需要 Manticore）。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from guji_manticore import bookmeta  # noqa: E402


def test_earliest_group_gets_bonus():
    meta = {'old': (0, None), 'old2': (0, -380), 'mid': (7, None), 'late': (10, None)}
    counts = [('late', 5), ('mid', 30), ('old', 1), ('old2', 1), ('x', 3)]   # x 不在表里＝年代未知（1300）
    got = [b for b, _ in bookmeta.order(meta, counts)]
    assert got == ['old', 'old2', 'mid', 'late', 'x']      # 最早一批（窗口内）加分排前；其余按命中段数


def test_many_more_hits_still_beats_bonus_and_empty_ok():
    meta = {'old': (0, None), 'late': (10, None)}
    assert [b for b, _ in bookmeta.order(meta, [('old', 1), ('late', 500)])] == ['late', 'old']
    assert bookmeta.order(meta, []) == []


def test_missing_author_year_is_not_zero():
    meta = {'a': (7, None), 'b': (10, None)}
    assert bookmeta.book_year(meta, 'a') == 1100 and bookmeta.book_year(meta, 'zzz') == bookmeta.UNKNOWN_YEAR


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
