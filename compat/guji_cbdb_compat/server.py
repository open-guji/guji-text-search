"""CBDB 形状的 HTTP 端点：现有 CBDB 全文搜索 API 的调用方改一个网址就能查本仓语料。

    GUJI_SEARCH_URL=http://127.0.0.1:19309 [GUJI_SEARCH_TOKEN=…] [GUJI_TITLES=titles.json] [GUJI_BOOKMETA=book_meta.json] \\
        python -m guji_cbdb_compat --port 8792

端点与参数照 CBDB 的 app.py（对照提交见 mapping.CBDB_COMMIT）：/、/healthz、/v1/search、/v1/databases、
/v1/databases/{db}、/v1/databases/{db}/books/{id}、/v1/databases/{db}/books/{id}/pages/{page}、/v1/limits。
只有一个库 guji。scope：database 与 page 总答；book（题名、作者命中）要上游有书目（规范 0.8.0），section（章节标题）要上游支持
target=headings（0.9.0），上游不支持时结果里省略该组（同 CBDB 里不支持某 scope 的远端库）。
限流由上游引擎做：这一层把读者地址放进 X-Forwarded-For 连同令牌转给上游，上游的 RateLimit-* 头原样带回。
"""
import argparse
import json
import os
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, unquote, urlsplit

from . import __version__
from .mapping import (DB, INFO, MAX_LIMIT, MAX_WINDOW, SCOPES, CompatError, Upstream, book_hits, book_meta, book_title,
                      database_hits, page_hit, page_hits, required_phrases, section_hit, to_params)

_BOOK = re.compile(r'^/v1/databases/([^/]+)/books/([^/]+)$')
_PAGE = re.compile(r'^/v1/databases/([^/]+)/books/([^/]+)/pages/([^/]+)$')


def _bool(v, default):
    if v is None:
        return default
    return str(v).lower() in ('1', 'true', 'yes', 'on')


def _int(v, name, default):
    if v is None or v == '':
        return default
    try:
        return int(v)
    except ValueError:
        raise CompatError(422, 'bad_request', f'{name} 必须是整数')


class App:
    def __init__(self, upstream, titles=None, bookmeta=None):
        self.up = upstream
        self.titles = titles or {}
        self.meta = bookmeta or {}

    def _db(self, name):
        if name != DB and name not in INFO['aliases']:
            raise CompatError(404, 'unknown_database', f'unknown database {name!r}')

    def search(self, p, ip):
        q = p.get('q')
        if not q:
            raise CompatError(422, 'bad_request', '缺参数 q')
        scopes = tuple(dict.fromkeys(x.strip() for x in (p.get('scope') or ','.join(SCOPES)).split(',') if x.strip()))
        if not scopes or any(x not in SCOPES for x in scopes):
            return 400, {'error': {'code': 'bad_scope', 'message': f'scope must be a subset of {",".join(SCOPES)}'}}, {}
        limit, offset = _int(p.get('limit'), 'limit', 10), _int(p.get('offset'), 'offset', 0)
        if limit < 1 or limit > MAX_LIMIT:
            return 400, {'error': {'code': 'bad_limit', 'message': f'limit must be <= {MAX_LIMIT}'}}, {}
        if offset < 0 or offset + limit > MAX_WINDOW:
            return 400, {'error': {'code': 'window_too_deep', 'message':
                         f'offset + limit must be <= {MAX_WINDOW}; narrow the query with filters instead'}}, {}
        if p.get('db'):
            for d in (x.strip() for x in p['db'].split(',') if x.strip()):
                self._db(d)
        sort = p.get('sort') or 'relevance'
        filters = {k: p.get(k) for k in ('period', 'year_from', 'year_to', 'book') if p.get(k) not in (None, '')}
        t0 = time.perf_counter()
        groups, headers = {}, {}
        if 'database' in scopes:
            hits = database_hits(required_phrases(q))
            groups['database'] = {'total': len(hits), 'total_relation': 'eq', 'hits': hits[offset:offset + limit]}
        can = self.up.scopes()
        snippets = _bool(p.get('snippets'), True)
        if 'book' in scopes and 'book' in can:
            hits, n, rel, headers = book_hits(self.up, to_params(q, sort, filters), offset, limit, ip, meta=self.meta)
            groups['book'] = {'total': n, 'total_relation': rel, 'hits': hits}
        if 'section' in scopes and 'section' in can:
            params = {**to_params(q, sort, filters), 'target': 'headings'}
            hits, total, capped, headers, _, books = page_hits(self.up, params, offset, limit, ip)
            groups['section'] = {'total': total['passages'], 'total_relation': 'gte' if capped else 'eq',
                                 'hits': [section_hit(h, offset + i, self.titles, books, snippets)
                                          for i, h in enumerate(hits)]}
        if 'page' in scopes:
            params = to_params(q, sort, filters)
            hits, total, capped, headers, _, books = page_hits(self.up, params, offset, limit, ip)
            groups['page'] = {'total': total['passages'], 'total_relation': 'gte' if capped else 'eq',
                              'hits': [page_hit(h, offset + i, self.titles, self.meta, snippets, books)
                                       for i, h in enumerate(hits)]}
        body = {'took_ms': round((time.perf_counter() - t0) * 1000), 'databases': [DB], 'groups': groups,
                'query': {'q': q, 'scope': list(scopes), 'limit': limit, 'offset': offset, 'sort': sort}}
        return 200, body, headers

    def databases(self):
        try:
            caps, _ = self.up.ok('/v1/capabilities')
        except CompatError:      # 同 CBDB：库列表照答，stats 标成不可用
            return {**INFO, 'stats': {'indexed': False, 'engine': 'guji (unreachable)'}}
        return {**INFO, 'scopes': list(self.up.scopes()), 'stats': {'indexed': True, 'engine': caps.get('engine'),
                                  'books': caps.get('corpus', {}).get('books'),
                                  'pages': caps.get('corpus', {}).get('passages'),
                                  'versions': caps.get('versions')}}

    def book(self, db, book, ip):
        self._db(db)
        try:
            lst, _ = self.up.ok('/v1/list', {'book': book}, ip)
        except CompatError as e:
            if e.status == 404:
                return 404, {'detail': 'unknown book'}, {}
            raise
        secs = [{'id': c['chapter'], 'title': c.get('label') or c['chapter'], 'level': 0,
                 'start_page': f'{c["chapter"]}.0', 'end_page': f'{c["chapter"]}.{c["passages"] - 1}'}
                for c in lst['chapters']]
        books = {book: lst['book']} if lst.get('book') else {}
        meta = {k: v for k, v in book_meta(book, books, self.meta).items() if v}
        return 200, {'db': DB, 'id': book, 'title': book_title(book, books, self.titles), 'meta': meta, 'min_page': None,
                     'sections': secs}, {}

    def page(self, db, book, page, ip):
        """page：「章.段序号」（搜索结果 meta.page_no），或完整段标识。"""
        self._db(db)
        pid = self.up.pid(book, page)
        try:
            body, headers = self.up.ok('/v1/fetch', {'id': pid}, ip)
        except CompatError as e:
            if e.status in (400, 404):
                return 404, {'detail': 'unknown page'}, {}
            raise
        pno = f'{body["chapter"]}.{body["seq"]}'
        out = {'db': DB, 'book_id': book, 'book_title': self._title(book), 'page_no': pno,
               'local_page': pno, 'section': body.get('label'), 'id': body['id'], 'text': body['text']}
        if body.get('path'):
            out['path'] = body['path']
        return 200, out, headers

    def _title(self, book):
        """取段时的书名：外部书名表有就用，否则问上游 list（0.10.0 带书目）。"""
        if book in self.titles:
            return self.titles[book]
        try:
            lst, _ = self.up.ok('/v1/list', {'book': book})
        except CompatError:
            return book
        return book_title(book, {book: lst.get('book') or {}})

    def handle(self, path, p, ip=None):
        """返回 (状态, 响应体, 响应头)。"""
        try:
            if path == '/':
                return 200, {'name': 'Full-text Search API (Open Guji compatibility layer)', 'version': __version__,
                             'description': {'en': 'CBDB fulltext-search-api compatible endpoints over the Open Guji '
                                                   'full-text engine.', 'zh-Hant': '以 CBDB 全文檢索 API 的介面查開源古籍全文。'},
                             'source_code': 'https://github.com/open-guji/guji-text-search/tree/main/compat',
                             'databases': [DB],
                             'examples': ['/v1/search?q=學而時習之', '/v1/search?q=舉人%20知縣&scope=page&limit=5',
                                          '/v1/databases', '/v1/limits']}, {}
            if path == '/healthz':
                return 200, {'status': 'ok', 'version': __version__}, {}
            if path == '/v1/databases':
                return 200, {'databases': [self.databases()]}, {}
            m = re.match(r'^/v1/databases/([^/]+)$', path)
            if m:
                self._db(m.group(1))
                return 200, self.databases(), {}
            m = _PAGE.match(path)
            if m:
                return self.page(*m.groups(), ip)
            m = _BOOK.match(path)
            if m:
                return self.book(*m.groups(), ip)
            if path == '/v1/search':
                return self.search(p, ip)
            if path == '/v1/limits':
                st, body, h = self.up.get('/v1/limits', {}, ip)
                return (200, body, h) if st == 200 else (200, {'you': None, 'note': '上游没有开限流'}, {})
            return 404, {'detail': 'Not Found'}, {}
        except CompatError as e:
            if e.code == 'unknown_database':
                return 404, {'error': {'code': 'unknown_database', 'message': str(e)}}, {}
            return e.status, {'error': {'code': e.code, 'message': str(e)}}, e.headers


def make_server(app, host='127.0.0.1', port=8792, trusted_proxies=('127.0.0.1', '::1')):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            u = urlsplit(self.path)
            peer = self.client_address[0]
            ip = peer
            xff = self.headers.get('X-Forwarded-For')
            if xff and peer in trusted_proxies:
                ip = xff.split(',')[-1].strip() or peer
            status, body, headers = app.handle(unquote(u.path), dict(parse_qsl(u.query, keep_blank_values=True)), ip)
            data = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Access-Control-Allow-Origin', '*')
            self.send_header('Access-Control-Expose-Headers', 'RateLimit-Limit, RateLimit-Remaining, RateLimit-Reset, Retry-After')
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    return ThreadingHTTPServer((host, port), H)


def _load_json(src):
    if not src:
        return None
    if re.match(r'https?://', src):
        import urllib.request
        with urllib.request.urlopen(src, timeout=30) as r:
            return json.load(r)
    with open(src, encoding='utf-8') as f:
        return json.load(f)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=8792)
    a = ap.parse_args(argv)
    meta = _load_json(os.environ.get('GUJI_BOOKMETA'))
    app = App(Upstream(os.environ.get('GUJI_SEARCH_URL', 'http://127.0.0.1:19309'), os.environ.get('GUJI_SEARCH_TOKEN')),
              titles=_load_json(os.environ.get('GUJI_TITLES')) or {},
              bookmeta={k: tuple(v) for k, v in (meta or {}).get('books', {}).items()})
    srv = make_server(app, a.host, a.port)
    print(f'listening http://{a.host}:{a.port}', flush=True)
    srv.serve_forever()
