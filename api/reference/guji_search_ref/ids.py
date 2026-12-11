"""稳定标识：<命名空间>:<书id>.<版本>:<章>.<段>[@<引文>[<第几次>]]。

命名空间默认 guji（本库语料）；换别的语料建库时由段库指定，如 cbdb-demo（规范 0.7.0）。
"""
import re
from dataclasses import dataclass

NS_RE = r'[a-z][a-z0-9-]{0,31}'
BOOK_RE = r'[A-Za-z0-9_-]{1,64}'
DEFAULT_NS = 'guji'

_RE = re.compile(
    rf'^(?P<ns>{NS_RE}):(?P<book>{BOOK_RE})' r'\.(?P<edition>[A-Za-z0-9_-]{1,32})'
    r'(?::(?P<chapter>[A-Za-z0-9_-]{1,64})(?:\.(?P<seq>0|[1-9][0-9]{0,6}))?)?'
    r'(?:@(?P<quote>[^\[\]]{1,256})\[(?P<occ>[1-9][0-9]{0,5})\])?$')


@dataclass(frozen=True)
class Ref:
    book: str
    edition: str = 'default'
    chapter: str = None
    seq: int = None
    quote: str = None
    occurrence: int = None
    ns: str = DEFAULT_NS

    @property
    def level(self):
        if self.quote is not None:
            return 'quote'
        if self.seq is not None:
            return 'passage'
        if self.chapter is not None:
            return 'chapter'
        return 'book'


def parse_ref(s):
    m = _RE.match(s or '')
    if not m:
        raise ValueError(f'不是合法的段标识：{s!r}')
    d = m.groupdict()
    if d['quote'] is not None and d['seq'] is None:
        raise ValueError('引文定位只能挂在段上')
    return Ref(book=d['book'], edition=d['edition'], chapter=d['chapter'],
               seq=None if d['seq'] is None else int(d['seq']),
               quote=d['quote'], occurrence=None if d['occ'] is None else int(d['occ']), ns=d['ns'])


def format_ref(book, edition='default', chapter=None, seq=None, quote=None, occurrence=None, ns=DEFAULT_NS):
    s = f'{ns}:{book}.{edition}'
    if chapter is not None:
        s += f':{chapter}'
        if seq is not None:
            s += f'.{seq}'
    if quote is not None:
        s += f'@{quote}[{occurrence}]'
    parse_ref(s)
    return s


def valid_ns(ns):
    return re.fullmatch(NS_RE, ns or '') is not None


def valid_book(book):
    return re.fullmatch(BOOK_RE, book or '') is not None


def occurrence_ref(passage_id, raw, start, end):
    """命中 raw[start:end] 的引文定位。

    引文取命中范围内的原字流（只含可检索字，不含标点），次序按该段原字流里第几次出现（从 1 数，允许重叠）。
    这样标点改动不影响定位。
    """
    from .text import stream
    o, _, off = stream(raw)
    idx = [i for i, p in enumerate(off) if start <= p < end]
    if not idx:
        raise ValueError('命中范围里没有可检索字')
    a, b = idx[0], idx[-1] + 1
    s = ''.join(o)
    quote = s[a:b]
    n, i = 0, s.find(quote)
    while 0 <= i <= a:
        n += 1
        i = s.find(quote, i + 1)
    return f'{passage_id}@{quote}[{n}]'


def resolve_quote(raw, quote, occurrence):
    """occurrence_ref 的逆：在一段原文里找第 occurrence 次出现的引文，返回 (start, end) 或 None。"""
    from .text import stream
    o, _, off = stream(raw)
    s = ''.join(o)
    n, i = 0, s.find(quote)
    while i >= 0:
        n += 1
        if n == occurrence:
            return off[i], off[i + len(quote) - 1] + 1
        i = s.find(quote, i + 1)
    return None
