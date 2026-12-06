"""古籍全文搜索接口的参考实现（纯 Python，无第三方依赖）。

只为把规范的语义说清楚、给 dataset/ 生成真值用，不追求速度。
引擎可以用任何方式实现，但对同一语料、同一归一表，结果必须与这里一致。
"""
from .text import (PLACEHOLDER, charmap_version, load_charmap, norm_char, orig_text,
                   norm_text, passages, chapter_passages, read_chapter, query_streams, stream)
from .match import MAX_Q, NEAR_MIN, BadQuery, Query, find_spans, matches_passage, near_regex, parse_query
from .ids import Ref, format_ref, parse_ref, occurrence_ref, resolve_quote

__all__ = [
    'PLACEHOLDER', 'charmap_version', 'load_charmap', 'norm_char', 'orig_text', 'norm_text',
    'passages', 'chapter_passages', 'read_chapter', 'query_streams', 'stream',
    'MAX_Q', 'NEAR_MIN', 'BadQuery', 'Query', 'find_spans', 'matches_passage', 'near_regex', 'parse_query',
    'Ref', 'format_ref', 'parse_ref', 'occurrence_ref', 'resolve_quote',
]
