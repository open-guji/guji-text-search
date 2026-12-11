"""书的成书年代，给默认排序「原典加分」用。

数据来自 open-guji/book-index：Work 的 `period`（12 值时代轴，成书时代，不用显示用的 `dynasty`，它会取整理本／注者的时代而出错），
加第一个有生卒年的责任者的年份（Entity `dates`：卒年，否则生年+30，否则活动年）。研究与对比见 docs/ranking-origin.md。

排序（Sheldon 12-11 定：只给原典加分，不设开关）：
    一次搜索命中的书里，成书年代最早的那一批（不晚于最早者 EARLY_WINDOW 年）视为原典，得分加 EARLY_BONUS；
    其余不动。 得分 = ln(1+命中段数) + 加分，高者在前，同分按书 id，保证确定。
    S7 76 句：MRR@10 0.387 → 0.839，R@1 0.211 → 0.763（线上机 count 数字）。
年代 = 作者年；没有就取时代中值（PERIOD_YEAR）；时代也没有就 UNKNOWN_YEAR。
作者年缺失**不能**当 0（会让没年份的总集、类书算成最早），所以退回时代中值。
没有 book_meta.json 时引擎退回按命中段数排。

用法（生成 data/book_meta.json，只含语料里的书）：
    python -m guji_manticore.bookmeta --data DATA_DIR --book-index /path/to/book-index
    python -m guji_manticore.bookmeta --ids /path/to/book-text/index/texts --out book_meta.json --book-index /path/to/book-index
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
PERIOD_YEAR = [-400, 0, 250, 320, 500, 750, 950, 1100, 1250, 1500, 1750, 1930]   # 与 PERIODS 对应的中值年
UNKNOWN_YEAR = 1300
EARLY_WINDOW = 50      # 年：与最早者相差不超过这个数的书都算「最早一批」
EARLY_BONUS = 3.0      # 加在 ln(1+命中段数) 上；3 约等于抵 20 倍的命中段数
FILE = 'book_meta.json'


def book_year(meta, book_id):
    """meta: {book_id: (时代序号|None, 作者年|None)}"""
    p, y = meta.get(book_id, (None, None))
    if y is not None:
        return y
    return PERIOD_YEAR[p] if p is not None else UNKNOWN_YEAR


def order(meta, counts):
    """counts: [(book_id, 命中段数)] → 同样的元素，按「原典加分」后的得分降序，同分按书 id。"""
    if not counts:
        return []
    years = {b: book_year(meta, b) for b, _ in counts}
    first = min(years.values())
    def key(x):
        b, n = x
        return (-(math.log(1 + n) + (EARLY_BONUS if years[b] <= first + EARLY_WINDOW else 0.0)), b)
    return sorted(counts, key=key)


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
    dates = {}
    for i, f in files.items():
        d = _json(f) or {}
        p = PERIOD_IDX.get(d.get('period'))
        y = None
        for a in d.get('authors', []):
            e = a.get('entity_id')
            if e in ent:
                if e not in dates:
                    dates[e] = (_json(ent[e]) or {}).get('dates') or {}
                dt = dates[e]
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
    ap.add_argument('--data', type=Path, help='数据目录：书 id 取自 store.sqlite，输出 DATA/book_meta.json')
    ap.add_argument('--ids', type=Path, help='不连库时用：书 id 清单（每行一个，或 book-text 的 index/texts 目录），需配 --out')
    ap.add_argument('--out', type=Path)
    ap.add_argument('--book-index', type=Path, required=True)
    ap.add_argument('--source', default='', help='记 book-index 的 commit，便于追溯')
    a = ap.parse_args(argv)
    if a.data:
        from .store import Store
        ids = list(Store(a.data / 'store.sqlite').book_no.keys())
        out = a.out or a.data / FILE
    elif a.ids and a.out:
        if a.ids.is_dir():
            ids = [b for f in sorted(a.ids.glob('*.json')) for b in json.loads(f.read_text())]
        else:
            ids = [x.strip() for x in a.ids.read_text().split() if x.strip()]
        out = a.out
    else:
        ap.error('要么给 --data，要么同时给 --ids 和 --out')
    res = build(a.book_index, ids, a.source)
    out.write_text(json.dumps(res, ensure_ascii=False, separators=(',', ':'), sort_keys=True))
    print(f'{out.name}: {len(res["books"])}/{len(set(ids))} 部书有时代或作者年')


if __name__ == '__main__':
    main()
