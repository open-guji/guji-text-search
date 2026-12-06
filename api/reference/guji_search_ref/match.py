"""三种查询模式的判定与命中定位。"""
import re
from dataclasses import dataclass

from .text import PLACEHOLDER as PLACE, stream, query_streams

MAX_Q = 64     # 查询的可检索字元上限，超出截断并 truncated=true
NEAR_MIN = 4   # near 模式查询至少 4 个字元才放宽，否则等同 plain
MODES = ('plain', 'exact', 'near')


@dataclass(frozen=True)
class Query:
    q: str            # 原样查询串
    mode: str
    orig: str         # 截断后的原字流
    norm: str         # 截断后的归一字流
    truncated: bool
    near_active: bool  # near 是否真的放宽（字元数 ≥ NEAR_MIN）


class BadQuery(ValueError):
    pass


def parse_query(q, mode='plain'):
    if mode not in MODES:
        raise BadQuery(f'mode 必须是 {"/".join(MODES)}')
    o, n = query_streams(q or '')
    if not n:
        raise BadQuery('查询里没有可检索的字')
    if '〓' in n:
        raise BadQuery('查询里不能有组字式或阙文占位')
    truncated = len(n) > MAX_Q
    o, n = o[:MAX_Q], n[:MAX_Q]
    return Query(q=q, mode=mode, orig=o, norm=n, truncated=truncated,
                 near_active=(mode == 'near' and len(n) >= NEAR_MIN))


def near_regex(qn):
    """与 qn 编辑距离 ≤1 的连续子串：原串、原文多一字、错一字、原文少一字。

    边上多一字或错一字，对子串匹配等价于少一字后的串，所以通配只放在中间。
    """
    n = len(qn)
    E = re.escape
    W = '[^' + PLACE + ']'   # 通配：任一可检索字，但不是组字式／阙文占位
    alts = [E(qn)]
    alts += [E(qn[:k]) + W + E(qn[k:]) for k in range(1, n)]
    alts += [E(qn[:i]) + W + E(qn[i + 1:]) for i in range(1, n - 1)]
    alts += [E(qn[:i] + qn[i + 1:]) for i in range(n)]
    seen = []
    for a in alts:
        if a not in seen:
            seen.append(a)
    return re.compile('|'.join(seen))


def _pattern(query):
    if query.mode == 'exact':
        return 'orig', re.compile(re.escape(query.orig))
    if query.near_active:
        return 'norm', near_regex(query.norm)
    return 'norm', re.compile(re.escape(query.norm))


def find_spans(raw, query):
    """在一段原文里找全部命中，返回 [(start, end)]（raw 的码点偏移，右开），按起点排序。

    plain、exact 按字串逐个位置找（允许重叠）；near 用正则从左到右找不重叠的最左匹配。
    """
    o, n, off = stream(raw)
    field, rx = _pattern(query)
    s = ''.join(o if field == 'orig' else n)
    res = []
    if query.mode == 'near' and query.near_active:
        return [(off[m.start()], off[m.end() - 1] + 1) for m in rx.finditer(s) if m.end() > m.start()]
    needle = query.orig if field == 'orig' else query.norm
    i = s.find(needle)
    while i >= 0:
        res.append((off[i], off[i + len(needle) - 1] + 1))
        i = s.find(needle, i + 1)
    return res



def matches_passage(raw, query):
    """这一段算不算命中。总数（段数、书数）只按这个判定数。"""
    o, n, _ = stream(raw)
    field, rx = _pattern(query)
    s = ''.join(o if field == 'orig' else n)
    if query.mode == 'near' and query.near_active:
        return rx.search(s) is not None
    return (query.orig if field == 'orig' else query.norm) in s
