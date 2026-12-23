"""MCP 服务。

    GUJI_SEARCH_URL=http://127.0.0.1:19309 python -m guji_search_mcp            # stdio
    GUJI_SEARCH_URL=… python -m guji_search_mcp --http --port 8791                # streamable HTTP

可选 GUJI_TITLES：书 id → 书名 的 JSON 文件路径或网址；书名先取搜索响应的 books 书目（规范 0.8.0 起），没有时再用这份表。
"""
import argparse
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Literal, TypedDict

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from . import __version__

INSTRUCTIONS = '''在开源古籍的正文全文里找一句古文出现在哪些书、哪一段。
- 先用 search 找；结果按书排，命中段数多的书在前。要看上下文或引用原文，用 fetch 取那一段（id 原样传）。
- mode：plain（默认）繁简、异体视为同字，忽略标点；exact 只认原字形；near 容许差一个字（多一字、少一字、换一字），记不准原句时用，查询须至少 4 字。
- 查询只写原文里的字，不要写书名、作者或解释性文字；要限定在某几部书里搜，把书 id 传给 books。
- 结果里 text 用【】标出命中处；path 是从卷到节的标题链（出处）。引用时附上 url。'''

_MARK = re.compile(r'</?mark>')


class Result(TypedDict):
    id: str
    book_id: str
    title: str
    chapter: str
    label: str | None
    path: list[str] | None
    text: str
    url: str | None


class SearchOutput(TypedDict):
    query: str
    mode: str
    total_passages: int
    total_books: int
    results: list[Result]
    next_cursor: str | None
    notes: list[str]


class Passage(TypedDict):
    id: str
    text: str


class FetchOutput(TypedDict):
    id: str
    book_id: str
    title: str
    chapter: str
    label: str | None
    path: list[str] | None
    text: str
    before: list[Passage]
    after: list[Passage]
    prev: str | None
    next: str | None
    url: str | None


def _unescape(s):
    return (s.replace('&lt;', '<').replace('&gt;', '>').replace('&quot;', '"').replace('&#x27;', "'")
            .replace('&#39;', "'").replace('&amp;', '&'))


class Backend:
    def __init__(self, base, titles=None, timeout=30):
        self.base = base.rstrip('/')
        self.timeout = timeout
        self.titles = titles or {}

    def get(self, path, params):
        q = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        try:
            with urllib.request.urlopen(f'{self.base}{path}?{q}', timeout=self.timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            try:
                err = json.load(e).get('error', {})
            except ValueError:
                err = {}
            raise ToolError(f'{err.get("code", e.code)}：{err.get("message", "搜索服务出错")}')
        except (OSError, ValueError) as e:
            raise ToolError(f'连不上搜索服务：{e}')

    def title(self, book_id, books=None):
        """书名：先用搜索响应里的 books 字典（引擎有书目时，规范 0.8.0），再用书名表，都没有就用书 id。"""
        t = ((books or {}).get(book_id) or {}).get('title')
        if t:
            self.titles.setdefault(book_id, t)
        return t or self.titles.get(book_id, book_id)


def load_titles(src):
    if not src:
        return {}
    if re.match(r'https?://', src):
        with urllib.request.urlopen(src, timeout=30) as r:
            return json.load(r)
    with open(src, encoding='utf-8') as f:
        return json.load(f)


def build(backend):
    app = MCPServer('guji-text-search', instructions=INSTRUCTIONS, version=__version__)
    ro = ToolAnnotations(readOnlyHint=True, openWorldHint=False, idempotentHint=True)

    @app.tool(description='在古籍正文全文里搜一句古文，返回命中的书和段落（带命中片段与阅读页链接）。', annotations=ro,
              structured_output=True)
    def search(query: str, mode: Literal['plain', 'exact', 'near'] = 'plain', books: list[str] | None = None,
               limit: int = 10, cursor: str | None = None) -> SearchOutput:
        """query：原文里的字（每个短语 ≤64 字）。空格分隔的几个短语须同时出现，"…" 括起来算一个短语，前加 - 表示排除（near 只收一个短语）。books：只在这些书 id 里搜。limit：每页条数 1–50。cursor：上一页给的 next_cursor。"""
        limit = max(1, min(50, int(limit)))
        b = backend.get('/v1/search', {'q': query, 'mode': mode, 'group': 'none', 'limit': limit, 'cursor': cursor,
                                       'books': ','.join(books) if books else None})
        results = []
        for h in b['hits']:
            text = _unescape(_MARK.sub(lambda m: '】' if m.group(0) == '</mark>' else '【', h['snippet']))
            results.append({'id': h['id'], 'book_id': h['book_id'], 'title': backend.title(h['book_id'], b.get('books')),
                            'chapter': h['chapter'], 'label': h.get('label'), 'path': h.get('path'), 'text': text,
                            'url': h.get('url')})
        notes = [d['message'] for d in b.get('diagnostics', [])]
        if b['query']['truncated']:
            notes.append('查询超过 64 字，已截断')
        if b['total']['capped']:
            notes.append('命中太多，总数是下限')
        return {'query': query, 'mode': mode, 'total_passages': b['total']['passages'],
                'total_books': b['total']['books'], 'results': results, 'next_cursor': b.get('next_cursor'),
                'notes': notes}

    @app.tool(description='按 search 结果里的 id 取一段原文，可带前后文。', annotations=ro, structured_output=True)
    def fetch(id: str, context: int = 1) -> FetchOutput:
        """id：search 结果的 id（段标识，可带 @引文）。context：前后各带几段，0–5。"""
        b = backend.get('/v1/fetch', {'id': id, 'context': max(0, min(5, int(context)))})
        return {'id': b['id'], 'book_id': b['book_id'], 'title': backend.title(b['book_id']), 'chapter': b['chapter'],
                'label': b.get('label'), 'path': b.get('path'), 'text': b['text'],
                'before': [{'id': x['id'], 'text': x['text']} for x in b.get('before', [])],
                'after': [{'id': x['id'], 'text': x['text']} for x in b.get('after', [])],
                'prev': b.get('prev'), 'next': b.get('next'), 'url': b.get('url')}

    return app


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--url', default=os.environ.get('GUJI_SEARCH_URL', 'http://127.0.0.1:19309'))
    ap.add_argument('--titles', default=os.environ.get('GUJI_TITLES'))
    ap.add_argument('--http', action='store_true', help='用 streamable HTTP，不用 stdio')
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=8791)
    a = ap.parse_args(argv)
    app = build(Backend(a.url, load_titles(a.titles)))
    if a.http:
        app.run('streamable-http', host=a.host, port=a.port)
    else:
        app.run('stdio')


if __name__ == '__main__':
    main()
