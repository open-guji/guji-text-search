"""读 open-guji/book-index：书 id → 元数据（题名、作者、时代、年份、朝代显示名）。

- 时代取 Work 的 `period`（12 值时代轴，成书时代）；不用显示用的 `dynasty` 判时代（它会取整理本／注者的时代），只原样记下供显示。
- 年份取第一个有生卒年的责任者（Entity `dates`：卒年，否则生年+30，否则活动年）。
- 语料比 book-index 旧时，书可能已被并条：按 .claude/qa 里的 merges（losers→keeper）找到并入的那条。
"""
import glob
import json
import os

from ..bookmeta import PERIOD_IDX


def _json(f):
    try:
        with open(f, encoding='utf-8') as fh:
            return json.load(fh)
    except Exception:
        return None


def _num(v):
    if isinstance(v, list):
        v = [x for x in v if isinstance(x, (int, float))]
        v = v[0] if v else None
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def read(book_index, book_ids):
    """返回 {书id: {'title', 'authors': [{'name','role'}], 'period'(时代键或 None), 'year', 'dynasty'}}，
    只含 book_ids 里在 book-index 找得到的书。"""
    bi = str(book_index)
    ids = set(book_ids)
    files = {}
    for t in ('Work', 'Book', 'Collection'):
        for f in glob.glob(f'{bi}/{t}/*/*/*/*.json'):
            i = os.path.basename(f).split('-')[0]
            if i in ids and i not in files:
                files[i] = f
    merge = {}
    for f in glob.glob(f'{bi}/.claude/qa/**/*.json', recursive=True):
        d = _json(f)
        if isinstance(d, dict) and isinstance(d.get('merges'), list):
            for x in d['merges']:
                if isinstance(x, dict):
                    for loser in x.get('losers', []):
                        merge[loser] = x.get('keeper')
    for i in ids - set(files):
        k = merge.get(i)
        if k:
            for t in ('Work', 'Book', 'Collection'):
                g = glob.glob(f'{bi}/{t}/*/*/*/{k}-*.json')
                if g:
                    files[i] = g[0]
                    break
    ent = {os.path.basename(f).split('-')[0]: f for f in glob.glob(f'{bi}/Entity/*/*/*/*.json')}
    dates, out = {}, {}
    for i, f in files.items():
        d = _json(f) or {}
        y = None
        authors = []
        for a in d.get('authors') or []:
            if not isinstance(a, dict):
                continue
            if a.get('name'):
                authors.append({'name': a['name'], 'role': a.get('role')})
            e = a.get('entity_id')
            if y is None and e in ent:
                if e not in dates:
                    dates[e] = (_json(ent[e]) or {}).get('dates') or {}
                dt = dates[e]
                for k, off in (('death', 0), ('birth', 30), ('floruit', 0)):
                    v = _num(dt.get(k))
                    if v is not None:
                        y = v + off
                        break
        p = d.get('period') if d.get('period') in PERIOD_IDX else None
        out[i] = {'title': d.get('title') or None, 'authors': authors, 'period': p, 'year': y,
                  'dynasty': d.get('dynasty') if isinstance(d.get('dynasty'), str) else None}
    return out
