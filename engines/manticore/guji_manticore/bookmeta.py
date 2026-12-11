"""书的成书时代与作者年：给 `rank=origin`（找原典排序）用。

数据来自 open-guji/book-index：Work 的 `period`（12 值时代轴，成书时代，不用显示用的 `dynasty`，它会取整理本／注者的时代而出错），
加第一个有生卒年的责任者的年份（Entity `dates`：卒年，否则生年+30，否则活动年）。离线研究见 docs/ranking-origin.md。

打分（S7 41 句上 MRR@10 0.298 → 0.963）：
    score = −时代序号 + W_COUNT·ln(1+命中段数) − W_YEAR·作者年/1000
时代序号不明的按 UNKNOWN_PERIOD 算（不奖不罚太多），作者年不明的不扣。分高者在前，同分按书 id，保证确定。

用法（生成 data/book_meta.json，只含语料里的书）：
    python -m guji_manticore.bookmeta --data DATA_DIR --book-index /path/to/book-index
"""
import argparse
import glob
import json
import math
import os
from pathlib import Path

PERIODS = ['pre-qin', 'qin-han', 'three-kingdoms', 'jin', 'nanbeichao', 'sui-tang', 'five-dynasties',
           'song', 'liao-jin-yuan', 'ming', 'qing', 'modern']
PERIOD_IDX = {p: i for i, p in enumerate(PERIODS)}
UNKNOWN_PERIOD = 7
W_COUNT = 0.5
W_YEAR = 0.1
FILE = 'book_meta.json'


def origin_score(meta, book_id, count):
    """meta: {book_id: [时代序号|None, 作者年|None]}"""
    p, y = meta.get(book_id, (None, None))
    return -(UNKNOWN_PERIOD if p is None else p) + W_COUNT * math.log(1 + count) - (W_YEAR * y / 1000 if y is not None else 0.0)


def load(path):
    path = Path(path)
    if not path.exists():
        return None
    d = json.loads(path.read_text())
    return {'source': d.get('source', ''), 'books': {k: tuple(v) for k, v in d['books'].items()}}


def _json(f):
    try:
        return json.load(open(f))
    except Exception:
        return None


def _num(v):
    if isinstance(v, list):
        v = [x for x in v if isinstance(x, (int, float))]
        v = v[0] if v else None
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def build(book_index, book_ids, source=''):
    bi = str(book_index)
    ids = set(book_ids)
    files = {}
    for t in ('Work', 'Book', 'Collection'):
        for f in glob.glob(f'{bi}/{t}/*/*/*/*.json'):
            i = os.path.basename(f).split('-')[0]
            if i in ids and i not in files:
                files[i] = f
    # 语料比 book-index 旧时，书已被并条：losers→keeper
    merge = {}
    for f in glob.glob(f'{bi}/.claude/qa/**/*.json', recursive=True):
        d = _json(f)
        if isinstance(d, dict) and isinstance(d.get('merges'), list):
            for x in d['merges']:
                if isinstance(x, dict):
                    for l in x.get('losers', []):
                        merge[l] = x.get('keeper')
    for i in ids - set(files):
        k = merge.get(i)
        if k:
            for t in ('Work', 'Book', 'Collection'):
                g = glob.glob(f'{bi}/{t}/*/*/*/{k}-*.json')
                if g:
                    files[i] = g[0]
                    break
    ent = {os.path.basename(f).split('-')[0]: f for f in glob.glob(f'{bi}/Entity/*/*/*/*.json')}
    out = {}
    for i, f in files.items():
        d = _json(f) or {}
        p = PERIOD_IDX.get(d.get('period'))
        y = None
        for a in d.get('authors', []):
            e = a.get('entity_id')
            if e in ent:
                dt = (_json(ent[e]) or {}).get('dates') or {}
                for k, off in (('death', 0), ('birth', 30), ('floruit', 0)):
                    v = _num(dt.get(k))
                    if v is not None:
                        y = v + off
                        break
            if y is not None:
                break
        if p is not None or y is not None:
            out[i] = [p, y]
    return {'source': source, 'periods': PERIODS, 'books': out}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', type=Path, required=True)
    ap.add_argument('--book-index', type=Path, required=True)
    ap.add_argument('--source', default='', help='记 book-index 的 commit，便于追溯')
    a = ap.parse_args(argv)
    from .store import Store
    st = Store(a.data / 'store.sqlite')
    res = build(a.book_index, st.book_no.keys(), a.source)
    (a.data / FILE).write_text(json.dumps(res, ensure_ascii=False, separators=(',', ':')))
    n, tot = len(res['books']), len(st.book_no)
    print(f'{FILE}: {n}/{tot} 部书有时代或作者年')


if __name__ == '__main__':
    main()
