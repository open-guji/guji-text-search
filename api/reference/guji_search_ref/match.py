"""三种查询模式的判定与命中定位。"""
import re
from dataclasses import dataclass

from .text import PLACEHOLDER as PLACE, stream, query_streams

MAX_Q = 64     # 每个短语的可检索字元上限，超出截断并 truncated=true
MAX_TERMS = 8  # 一个查询最多几个短语（含排除）
NEAR_MIN = 4   # near 模式查询至少 4 个字元才放宽，否则等同 plain
MODES = ('plain', 'exact', 'near')

# 查询语法（规范 §3.1）：空白分隔的各段 AND；"…" 或 “…” 里是一个短语（里面的空白忽略）；
# 前缀 - 表示排除，+ 与不写相同。
_PART = re.compile(r'([+\-]?)(?:"([^"]*)"?|“([^”]*)”?|(\S+))')


@dataclass(frozen=True)
class Term:
    exclude: bool
    orig: str          # 截断后的原字流
    norm: str          # 截断后的归一字流


@dataclass(frozen=True)
class Query:
    q: str            # 原样查询串
    mode: str
    orig: str         # 单短语时即该短语的原字流；多短语时为各短语以空格连接（排除的带 -），只作回显
    norm: str         # 同上，归一字流；即响应里的 normalized
    truncated: bool
    near_active: bool  # near 是否真的放宽（单短语且字元数 ≥ NEAR_MIN）
    terms: tuple = ()  # (Term, ...)：先必含、后排除，各自去重

    @property
    def required(self):
        return [t for t in self.terms if not t.exclude]

    @property
    def excluded(self):
        return [t for t in self.terms if t.exclude]

    @property
    def single(self):
        """只有一个必含短语、没有排除：与 0.3 的单短语查询完全相同。"""
        return len(self.terms) == 1


class BadQuery(ValueError):
    pass


def split_terms(q):
    """查询串 → [(exclude, 片段原文)]，不做归一。"""
    out = []
    for sign, quoted, quoted2, bare in _PART.findall(q or ''):
        text = quoted or quoted2 or bare
        if sign and not text and not bare:
            continue
        out.append((sign == '-', text))
    return out


def parse_query(q, mode='plain'):
    if mode not in MODES:
        raise BadQuery(f'mode 必须是 {"/".join(MODES)}')
    terms, truncated, seen = [], False, set()
    for exclude, text in split_terms(q):
        o, n = query_streams(text)
        if not n:
            continue          # 没有可检索字的片段（如单独的标点）忽略
        if PLACE in n:
            raise BadQuery('查询里不能有组字式或阙文占位')
        truncated = truncated or len(n) > MAX_Q
        o, n = o[:MAX_Q], n[:MAX_Q]
        key = (exclude, o if mode == 'exact' else n)
        if key not in seen:
            seen.add(key)
            terms.append(Term(exclude, o, n))
    if not terms:
        raise BadQuery('查询里没有可检索的字')
    if all(t.exclude for t in terms):
        raise BadQuery('查询至少要有一个不带 - 的短语')
    if len(terms) > MAX_TERMS:
        raise BadQuery(f'查询最多 {MAX_TERMS} 个短语')
    terms.sort(key=lambda t: t.exclude)   # 稳定排序：必含在前，各自保持书写顺序
    if mode == 'near' and len(terms) > 1:
        raise BadQuery('near 只接受一个短语，不能用空格、引号或 - 组合多个短语')
    show = lambda f: ' '.join(('-' if t.exclude else '') + getattr(t, f) for t in terms)
    return Query(q=q, mode=mode, orig=show('orig'), norm=show('norm'), truncated=truncated,
                 near_active=(mode == 'near' and len(terms[0].norm) >= NEAR_MIN), terms=tuple(terms))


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
    """单短语时的 (字段, 正则)；多短语不走这里。"""
    if query.mode == 'exact':
        return 'orig', re.compile(re.escape(query.orig))
    if query.near_active:
        return 'norm', near_regex(query.norm)
    return 'norm', re.compile(re.escape(query.norm))


def _all_spans(s, needle, off):
    res = []
    i = s.find(needle)
    while i >= 0:
        res.append((off[i], off[i + len(needle) - 1] + 1))
        i = s.find(needle, i + 1)
    return res


def find_spans(raw, query):
    """在一段原文里找全部命中，返回 [(start, end)]（raw 的码点偏移，右开），按起点排序。

    plain、exact 按字串逐个位置找（允许重叠）；near 用正则从左到右找不重叠的最左匹配。
    多短语时列出每个必含短语的全部位置（合并、去重、按起点再按终点排序）；排除的短语没有位置。
    """
    o, n, off = stream(raw)
    if query.mode == 'near' and query.near_active:
        _, rx = _pattern(query)
        s = ''.join(n)
        return [(off[m.start()], off[m.end() - 1] + 1) for m in rx.finditer(s) if m.end() > m.start()]
    s = ''.join(o if query.mode == 'exact' else n)
    if query.single:
        return _all_spans(s, query.orig if query.mode == 'exact' else query.norm, off)
    res = set()
    for t in query.required:
        res.update(_all_spans(s, t.orig if query.mode == 'exact' else t.norm, off))
    return sorted(res)


def match_streams(orig, norm, query):
    """已算好的原字流串、归一字流串上判定命中（gen_truth 等批量扫描用）。"""
    if query.mode == 'near' and query.near_active:
        return _pattern(query)[1].search(norm) is not None
    s, f = (orig, 'orig') if query.mode == 'exact' else (norm, 'norm')
    return (all(getattr(t, f) in s for t in query.required)
            and not any(getattr(t, f) in s for t in query.excluded))


def matches_passage(raw, query):
    """这一段算不算命中。总数（段数、书数）只按这个判定数。"""
    o, n, _ = stream(raw)
    return match_streams(''.join(o), ''.join(n), query)
