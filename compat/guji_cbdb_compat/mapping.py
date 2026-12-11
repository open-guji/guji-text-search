"""CBDB 全文搜索 API（cbdb-project/fulltext-search-api，对照提交 CBDB_COMMIT）与本仓 /v1 之间的参数、结果换算。

兼容端点（server.py）和 CBDB 网关的数据源插件（source.py）共用这里。只做换算，判定语义全在上游引擎。
"""
import time
import urllib.error
import urllib.parse
import urllib.request
import json

CBDB_COMMIT = '85ee2502c6c39024e40e85ec2ed28708cbee1f4b'   # 2026-12-11 读的 main
DB = 'guji'
INFO = {
    'name': DB,
    'title': {'en': 'Open Guji full text', 'zh-Hant': '開源古籍全文'},
    'description': {'en': 'Full text of classical Chinese books edited by the Open Guji project '
                          '(simplified/traditional and variant characters are treated as the same).',
                    'zh-Hant': '開源古籍整理的古籍正文全文（繁簡、異體視為同字）。'},
    'aliases': ['open-guji', 'openguji', '開源古籍', '开源古籍', '古籍'],
    'scopes': ['book', 'section', 'page'],    # 实际能答哪些看上游（Upstream.scopes）
    'homepage': 'https://www.openguji.com',
}
SCOPES = ('database', 'book', 'section', 'page')
MAX_LIMIT, MAX_WINDOW = 50, 200

# CBDB 的 period 是上游库里的朝代名；换成本仓的时代键（spec §4.6）。也接受时代键本身。换算表以 api 参考实现为准。
from guji_search_ref.bookmeta import DYNASTY, PERIODS  # noqa: E402,F401
from guji_search_ref.bookmeta import PERIOD_ZH as _ZH  # noqa: E402
PERIOD_ZH = dict(zip(PERIODS, _ZH))


class CompatError(Exception):
    """换成 CBDB 形状的错误：status、code、message、附加响应头。"""

    def __init__(self, status, code, message, headers=None):
        super().__init__(message)
        self.status, self.code, self.headers = status, code, dict(headers or {})


# 本仓错误码 → CBDB 错误码与状态
ERRORS = {'timeout': (503, 'query_timeout', '5'), 'busy': (503, 'server_busy', '5'),
          'unavailable': (503, 'engine_unavailable', '30'), 'unsupported': (400, 'bad_query', None),
          'bad_query': (400, 'bad_query', None), 'not_found': (404, 'not_found', None)}


class Upstream:
    """本仓 /v1 的 HTTP 客户端。token：服务令牌；client_ip：读者地址（随令牌转发，上游按读者限流）。"""

    def __init__(self, base, token=None, timeout=30):
        self.base, self.token, self.timeout = base.rstrip('/'), token, timeout
        self._caps = None

    def caps(self):
        """上游的 capabilities，取到一次就记住；取不到返回 {}（下次再取）。"""
        if self._caps is None:
            try:
                st, body, _ = self.get('/v1/capabilities')
            except CompatError:
                return {}
            if st != 200:
                return {}
            self._caps = body
        return self._caps

    def namespace(self):
        """上游语料的标识前缀（capabilities.corpus.namespace，规范 0.7.0；旧引擎没有这一项按 guji）。"""
        return (self.caps().get('corpus') or {}).get('namespace') or 'guji'

    def scopes(self):
        """上游能答的 CBDB scope：page 总有；book 要有书目（catalog，0.8.0），section 要有 target=headings（0.9.0）。"""
        c = self.caps()
        return tuple(x for x, ok in (('book', c.get('catalog')), ('section', 'headings' in (c.get('targets') or [])),
                                     ('page', True)) if ok)

    def pid(self, book, page):
        """page：「章.段序号」、整数章号（取第 0 段），或完整段标识。"""
        page = str(page)
        if ':' in page:
            return page
        if '.' not in page:
            page = f'{int(page):03d}.0' if page.isdigit() else f'{page}.0'
        return f'{self.namespace()}:{book}.default:{page}'

    def get(self, path, params=None, client_ip=None, timeout=None):
        q = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v is not None})
        h = {}
        if self.token:
            h['X-FT-Token'] = self.token
        if client_ip:
            h['X-Forwarded-For'] = client_ip
        req = urllib.request.Request(f'{self.base}{path}' + (f'?{q}' if q else ''), headers=h)
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as r:
                return r.status, json.load(r), _rl(r.headers)
        except urllib.error.HTTPError as e:
            try:
                body = json.load(e)
            except ValueError:
                body = {}
            return e.code, body, _rl(e.headers)
        except TimeoutError as e:
            raise CompatError(503, 'query_timeout', f'上游全文服务超时：{e}', {'Retry-After': '5'})
        except (OSError, ValueError) as e:
            raise CompatError(503, 'engine_unavailable', f'上游全文服务连不上：{e}', {'Retry-After': '30'})

    def ok(self, path, params=None, client_ip=None, timeout=None):
        """取 200 响应体；否则抛 CompatError（错误码换成 CBDB 的）。"""
        status, body, headers = self.get(path, params, client_ip, timeout)
        if status == 200:
            return body, headers
        code = (body.get('error') or {}).get('code', '')
        msg = (body.get('error') or {}).get('message', f'上游 HTTP {status}')
        if status == 429:     # 限流码两边同名，原样转
            raise CompatError(429, code or 'rate_limited', msg, headers)
        st, cc, retry = ERRORS.get(code, (502, 'upstream_error', None))
        if retry and 'Retry-After' not in headers:
            headers['Retry-After'] = retry
        raise CompatError(st, cc, msg, headers)


def _rl(h):
    return {k: h[k] for k in ('RateLimit-Limit', 'RateLimit-Remaining', 'RateLimit-Reset', 'Retry-After') if h.get(k)}


def period_key(v):
    """CBDB 的 period（朝代名）→ 本仓时代键；认不出抛 CompatError。"""
    v = (v or '').strip()
    if v in PERIOD_ZH:
        return v
    if v in DYNASTY:
        return DYNASTY[v]
    raise CompatError(400, 'bad_query', f'不认识的 period「{v}」；可用朝代名（如 宋、明、清）或 {",".join(PERIODS)}')


def to_params(q, sort='relevance', filters=None):
    """CBDB 的 q、sort、filters → 本仓 /v1/search 的参数（不含分页）。q 的语法两边相同（AND、"短语"、-排除）。"""
    if sort not in ('relevance', 'order'):
        raise CompatError(400, 'bad_query', 'sort 只能是 relevance 或 order')
    p = {'q': q, 'mode': 'plain', 'group': 'none', 'sort': 'order' if sort == 'order' else None}
    f = filters or {}
    if f.get('period'):
        p['period'] = period_key(f['period'])
    for k in ('year_from', 'year_to'):
        if f.get(k) is not None:
            p[k] = int(f[k])
    if f.get('book'):
        p['books'] = f['book']
    return p


def page_hits(up, params, offset, limit, client_ip=None, timeout=None):
    """按 offset/limit 取平铺的段：本仓用游标，这里连续翻页凑出窗口（最深 MAX_WINDOW）。
    返回 (hits, total, capped, 上游响应头, 毫秒, books)；books 是各页响应里 books 字典的合并（引擎有书目时）。"""
    t0 = time.perf_counter()
    want, got, cursor, body, headers, books = offset + limit, [], None, None, {}, {}
    while True:
        page = min(50, want - len(got)) or 1
        left = None if timeout is None else max(0.5, timeout - (time.perf_counter() - t0))
        body, headers = up.ok('/v1/search', {**params, 'limit': page, 'cursor': cursor}, client_ip, left)
        got += body['hits']
        books.update(body.get('books') or {})
        cursor = body.get('next_cursor')
        if not cursor or len(got) >= want:
            break
    return (got[offset:want], body['total'], body['total']['capped'], headers,
            round((time.perf_counter() - t0) * 1000), books)


def book_title(book, books=None, titles=None):
    """书名：上游 books 字典（0.8.0）优先，其次外部书名表，都没有用书 id。"""
    return ((books or {}).get(book) or {}).get('title') or (titles or {}).get(book) or book


def book_meta(book, books=None, meta=None):
    """CBDB 书的 meta：author、period（朝代名）、year。上游 books 字典优先，其次 book_meta.json。"""
    info = (books or {}).get(book) or {}
    p, y = (meta or {}).get(book, (None, None))
    period = info.get('period') or (PERIODS[p] if p is not None else None)
    authors = [a['name'] for a in info.get('authors', []) if a.get('name')]
    m = {'author': '、'.join(authors) or None,
         'period': info.get('dynasty') or (PERIOD_ZH[period] if period in PERIOD_ZH else None),
         'year': info['year'] if info.get('year') is not None else y}
    return {k: v for k, v in m.items() if v is not None}


def page_hit(h, rank, titles, meta, snippets=True, books=None):
    """本仓的一段 → CBDB 的 page hit。id 用段标识；page_no／local_page 用「章.段序号」（不是整数页码）。"""
    book = h['book_id']
    bt = book_title(book, books, titles)
    pno = f'{h["chapter"]}.{h["seq"]}'
    m = {'book_id': book, 'book_title': bt, 'page_no': pno, 'local_page': pno, 'section': h.get('label'),
         'ref': h['matches'][0]['ref'] if h.get('matches') else h['id']}
    bm = book_meta(book, books, meta)
    m['period'] = bm.get('period')
    m['year'] = bm.get('year')
    if h.get('path'):
        m['path'] = h['path']
    where = ' › '.join(h['path']) if h.get('path') else (h.get('label') or h['chapter'])
    out = {'db': DB, 'type': 'page', 'id': h['id'], 'title': f'{bt} · {where}',
           'score': round(1.0 / (rank + 1), 6), 'snippet': h.get('snippet') if snippets else None, 'meta': m}
    if h.get('url'):
        out['url'] = h['url']
    return out


def section_hit(h, rank, titles, books=None, snippets=True):
    """本仓 target=headings 的一条命中 → CBDB 的 section hit：id 用本节首段标识，起止页用「章.段序号」。"""
    s, book = h['section'], h['book_id']
    start = s['first'].rsplit(':', 1)[1]
    end = s['last'].rsplit(':', 1)[1]
    out = {'db': DB, 'type': 'section', 'id': s['first'], 'title': s['title'], 'score': round(1.0 / (rank + 1), 6),
           'snippet': h.get('snippet') if snippets else None,
           'meta': {'book_id': book, 'book_title': book_title(book, books, titles), 'level': s['level'],
                    'path': s['path'], 'start_page': start, 'end_page': end, 'passages': s['passages']}}
    if h.get('url'):
        out['url'] = h['url']
    return out


def book_hits(up, params, offset, limit, client_ip=None, timeout=None, meta=None):
    """scope=book：上游 search 响应里的 catalog（题名、作者含查询的书，最多 10 部，0.8.0）。
    返回 (hits, total, relation, 上游响应头)。catalog 封顶 10 部，满 10 部时 total_relation=gte。"""
    body, headers = up.ok('/v1/search', {**params, 'limit': 1, 'group': 'book', 'per_book': 1}, client_ip, timeout)
    cat, books = body.get('catalog') or [], body.get('books') or {}
    hits = []
    for i, c in enumerate(cat[offset:offset + limit]):
        b = c['book_id']
        m = book_meta(b, books, meta)
        m.update({'field': c['field'], 'match': c['match']})
        info = books.get(b) or {}
        if info.get('edition_label'):
            m['edition'] = info['edition_label']
        hits.append({'db': DB, 'type': 'book', 'id': b, 'title': book_title(b, books), 'score': round(1.0 / (offset + i + 1), 6),
                     'snippet': None, 'meta': m})
    return hits, len(cat), ('gte' if len(cat) >= 10 else 'eq'), headers


def database_hits(q_phrases):
    """scope=database：库名、标题、说明、别名里含全部必含短语（与 CBDB service._db_hits 同法，不归一）。"""
    hay = ''.join([INFO['name'], *INFO['title'].values(), *INFO['description'].values(), *INFO['aliases']]).lower()
    hay = ''.join(hay.split())
    if q_phrases and all(p.lower() in hay for p in q_phrases):
        return [{'db': DB, 'type': 'database', 'id': DB, 'title': INFO['title']['en'], 'score': 1.0,
                 'snippet': INFO['description']['en'], 'url': INFO['homepage'],
                 'meta': {'title': INFO['title'], 'description': INFO['description'], 'scopes': INFO['scopes']}}]
    return []


def required_phrases(q):
    """查询里的必含短语（原样，去空白）：给 scope=database 用。"""
    from guji_search_ref import split_terms
    return [''.join(t.split()).lower() for ex, t in split_terms(q) if not ex and t.strip()]
