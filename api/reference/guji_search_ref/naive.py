"""朴素参考引擎：把整个语料放内存、逐段扫描，产出符合规范的响应。

只用于：生成样例、给 benchmark 自测、在小语料上对拍。不要拿它上线。
语料格式：{book_id: {edition: {chapter: markdown_text}}}。
"""
import base64
import html
import json

from . import bookmeta as bm
from .catalog import Catalog
from .loaders import BookRecord, book_passages, heading_text, toc_path
from .ids import DEFAULT_NS, format_ref, occurrence_ref, parse_ref, resolve_quote, valid_ns
from .match import MAX_Q, BadQuery, find_spans, matches_passage, parse_query
from .text import charmap_version

SPEC_VERSION = '0.10.0'
SORTS = ('default', 'order')
TARGETS = ('passages', 'headings')
MAX_BOOKS = 5000
SNIPPET_RADIUS = 30


class NotFound(LookupError):
    pass


class Unsupported(ValueError):
    """引擎不支持该参数（如没有书目元数据时用 period／year 筛选）。"""


def _cursor_encode(n):
    return base64.urlsafe_b64encode(json.dumps({'o': n}).encode()).decode().rstrip('=')


def _cursor_decode(c):
    try:
        pad = '=' * (-len(c) % 4)
        n = json.loads(base64.urlsafe_b64decode(c + pad))['o']
        if not isinstance(n, int) or n < 0:
            raise ValueError
        return n
    except Exception:
        raise BadQuery('cursor 无效')


def snippet(raw, spans, radius=SNIPPET_RADIUS):
    """以第一处命中为中心截一段，命中处包 <mark>，其余转义。"""
    a = max(0, spans[0][0] - radius)
    b = min(len(raw), spans[0][1] + radius)
    out, pos = [], a
    for s, e in spans:
        if s < pos or e > b:
            continue
        out.append(html.escape(raw[pos:s]))
        out.append('<mark>' + html.escape(raw[s:e]) + '</mark>')
        pos = e
    out.append(html.escape(raw[pos:b]))
    return ('…' if a > 0 else '') + ''.join(out) + ('…' if b < len(raw) else '')


def _bad(msg):
    raise BadQuery(msg)


def _int(params, name, default, lo, hi):
    v = params.get(name, default)
    try:
        v = int(v)
    except (TypeError, ValueError):
        raise BadQuery(f'{name} 必须是整数')
    if not lo <= v <= hi:
        raise BadQuery(f'{name} 须在 {lo}–{hi} 之间')
    return v


class NaiveIndex:
    def __init__(self, corpus, snapshot='fixture', engine='naive-reference', bookmeta=None, namespace=DEFAULT_NS,
                 bookinfo=None):
        """bookmeta：{'source': 'book-index@…', 'books': {书id: [时代序号, 作者年]}}，没有就不支持 period／year 筛选。"""
        if not valid_ns(namespace):
            raise ValueError(f'命名空间不合法：{namespace!r}')
        self.snapshot = snapshot
        self.namespace = namespace
        self.engine = engine
        self.bookmeta = bookmeta
        # bookinfo：{书id: 书记录 meta}（装载器给的书目），没有就不支持 author／title 筛选，也不出 catalog、books
        self.catalog = Catalog(bookinfo) if bookinfo is not None else None
        # {(book, edition): [(chapter, seq, label, raw), ...]}，按章号、段序号排
        self.passages = {}
        # 标题树（0.9.0）：{(book, edition): (toc, [每段的标题级别], [每段所属 toc 下标], {(章, 段序号): 行号})}
        self.tree = {}
        for book, eds in corpus.items():
            for ed, chapters in eds.items():
                rec = BookRecord(book, ed, [(ch, chapters[ch]) for ch in sorted(chapters)])
                ps, toc = book_passages(rec)
                self.passages[(book, ed)] = [(ch, seq, label, raw) for ch, seq, _s, label, raw, _h, _t in ps]
                self.tree[(book, ed)] = (toc, [x[5] for x in ps], [x[6] for x in ps],
                                         {(x[0], x[1]): i for i, x in enumerate(ps)})

    def versions(self):
        v = {'spec': SPEC_VERSION, 'engine': self.engine, 'corpus': self.snapshot, 'normalizer': charmap_version()}
        if self.bookmeta is not None:
            v['bookmeta'] = self.bookmeta['source']
        return v

    # ---- search ----
    def search(self, params):
        mode = params.get('mode') or 'plain'
        query = parse_query(params.get('q', ''), mode)
        edition = params.get('edition') or 'default'
        group = params.get('group') or 'book'
        if group not in ('book', 'none'):
            raise BadQuery('group 必须是 book 或 none')
        limit = _int(params, 'limit', 10, 1, 50)
        per_book = _int(params, 'per_book', 3, 1, 20)
        offset = _cursor_decode(params['cursor']) if params.get('cursor') else 0
        sort = params.get('sort') or 'default'
        if sort not in SORTS:
            raise BadQuery('sort 必须是 default 或 order')
        target = params.get('target') or 'passages'
        if target not in TARGETS:
            raise BadQuery('target 必须是 passages 或 headings')
        filters = bm.parse_filters(params, _bad)
        if filters and self.bookmeta is None:
            raise Unsupported('本引擎没有书目元数据，不能按 period／year 筛选')
        cfilters = Catalog.parse_filters(params, _bad)
        if cfilters and self.catalog is None:
            raise Unsupported('本引擎没有书目，不能按 author／title 筛选')
        books = params.get('books')
        if isinstance(books, str):
            books = [b for b in books.split(',') if b]
        diagnostics = []
        if books is not None and len(books) > MAX_BOOKS:
            raise BadQuery(f'books 最多 {MAX_BOOKS} 个')
        if mode == 'near' and not query.near_active:
            diagnostics.append({'code': 'near_short_query', 'message': '查询不足 4 字，near 等同 plain'})
        keys = sorted(k for k in self.passages if k[1] == edition and (books is None or k[0] in books))
        if books is not None:
            unknown = sorted(set(books) - {k[0] for k in keys})
            if unknown:
                diagnostics.append({'code': 'books_unknown', 'message': f'{len(unknown)} 个书 id 不在语料里'})
        if filters:
            meta = self.bookmeta['books']
            keys = [k for k in keys if bm.book_passes(meta.get(k[0]), filters)]
        if cfilters:
            keys = [k for k in keys if self.catalog.passes(k[0], cfilters)]

        by_book = []  # [(book, [hit...])]
        for book, ed in keys:
            hits = []
            hl = self.tree[(book, ed)][1]
            for i, (ch, seq, label, raw) in enumerate(self.passages[(book, ed)]):
                if target == 'headings' and not hl[i]:
                    continue
                if matches_passage(raw, query):
                    hits.append((book, ed, ch, seq, label, raw))
            if hits:
                by_book.append((book, hits))
        # 书序：默认命中段数多的在前，同数按书 id；sort=order 按书 id
        by_book.sort(key=(lambda x: x[0]) if sort == 'order' else (lambda x: (-len(x[1]), x[0])))
        total_p = sum(len(h) for _, h in by_book)

        body = {
            'query': {'q': query.q, 'mode': mode, 'normalized': query.norm,
                      'truncated': query.truncated, 'near_active': query.near_active},
            'total': {'passages': total_p, 'books': len(by_book), 'capped': False},
        }
        if books is not None:
            body['query']['books'] = len(books)
        if edition != 'default':
            body['query']['edition'] = edition
        if sort != 'default':
            body['query']['sort'] = sort
        if target != 'passages':
            body['query']['target'] = target
        body['query'].update(bm.echo(filters))
        body['query'].update(cfilters)
        if group == 'book':
            page = by_book[offset:offset + limit]
            body['groups'] = [{'book_id': b, 'hit_count': len(h), 'group_capped': False,
                               'hits': [self._hit(query, *x, target=target) for x in h[:per_book]]} for b, h in page]
            more = offset + limit < len(by_book)
        else:
            flat = [x for _, h in by_book for x in h]
            body['hits'] = [self._hit(query, *x, target=target) for x in flat[offset:offset + limit]]
            more = offset + limit < len(flat)
        body['next_cursor'] = _cursor_encode(offset + limit) if more else None
        if self.catalog is not None:
            body['catalog'] = Catalog.listing(self.catalog.matches(query, {b for b, _ in keys}))
            shown = [g['book_id'] for g in body['groups']] if group == 'book' else [h['book_id'] for h in body['hits']]
            body['books'] = self.catalog.books_dict(shown + [c['book_id'] for c in body['catalog']])
        body['diagnostics'] = diagnostics
        body['versions'] = self.versions()
        return body

    def _path(self, book, ed, ch, seq):
        toc, _hl, node, at = self.tree[(book, ed)]
        return toc_path(toc, node[at[(ch, seq)]])

    def _section(self, book, ed, ch, seq):
        """标题段所领的一节（0.9.0）：到同章里下一个同级或更高级标题之前；章首标题（章节点）领整章。"""
        toc, hl, node, at = self.tree[(book, ed)]
        rows = self.passages[(book, ed)]
        i = at[(ch, seq)]
        j = i + 1
        root = toc[node[i]][2] == 0
        while j < len(rows) and rows[j][0] == ch and (root or not 1 <= hl[j] <= hl[i]):
            j += 1
        mk = lambda k: format_ref(book, ed, rows[k][0], rows[k][1], ns=self.namespace)
        return {'level': hl[i], 'title': heading_text(rows[i][3]), 'path': toc_path(toc, node[i]),
                'first': mk(i), 'last': mk(j - 1), 'passages': j - i}

    def _hit(self, query, book, ed, ch, seq, label, raw, target='passages'):
        pid = format_ref(book, ed, ch, seq, ns=self.namespace)
        spans = find_spans(raw, query)
        hit = {'id': pid, 'book_id': book, 'chapter': ch, 'seq': seq, 'label': label,
               'path': self._path(book, ed, ch, seq), 'length': len(raw),
               'matches': [{'start': s, 'end': e, 'ref': occurrence_ref(pid, raw, s, e)} for s, e in spans],
               'snippet': snippet(raw, spans)}
        if target == 'headings':
            hit['section'] = self._section(book, ed, ch, seq)
        return hit

    # ---- fetch / list ----
    def _locate(self, ref):
        if ref.ns != self.namespace:
            raise NotFound(f'本语料的命名空间是 {self.namespace}，不是 {ref.ns}')
        rows = self.passages.get((ref.book, ref.edition))
        if rows is None:
            raise NotFound('没有这部书或版本')
        for i, (ch, seq, label, raw) in enumerate(rows):
            if ch == ref.chapter and seq == ref.seq:
                return rows, i
        raise NotFound('没有这一段')

    def fetch(self, params):
        try:
            ref = parse_ref(params.get('id', ''))
        except ValueError as e:
            raise BadQuery(str(e))
        if ref.level not in ('passage', 'quote'):
            raise BadQuery('fetch 只接受段标识或引文标识')
        context = _int(params, 'context', 0, 0, 5)
        rows, i = self._locate(ref)
        ch, seq, label, raw = rows[i]
        mk = lambda j: format_ref(ref.book, ref.edition, rows[j][0], rows[j][1], ns=self.namespace)
        body = {'id': mk(i), 'book_id': ref.book, 'edition': ref.edition, 'chapter': ch, 'seq': seq,
                'label': label, 'path': self._path(ref.book, ref.edition, ch, seq), 'text': raw,
                'prev': mk(i - 1) if i > 0 else None, 'next': mk(i + 1) if i + 1 < len(rows) else None,
                'before': [{'id': mk(j), 'text': rows[j][3]} for j in range(max(0, i - context), i)],
                'after': [{'id': mk(j), 'text': rows[j][3]} for j in range(i + 1, min(len(rows), i + 1 + context))],
                'versions': self.versions()}
        if ref.level == 'quote':
            span = resolve_quote(raw, ref.quote, ref.occurrence)
            if span is None:
                raise NotFound('本段找不到这处引文')
            body['match'] = {'start': span[0], 'end': span[1]}
        return body

    def list(self, params):
        book = params.get('book', '')
        ed = params.get('edition') or 'default'
        rows = self.passages.get((book, ed))
        if rows is None:
            raise NotFound('没有这部书或版本')
        chapters = {}
        for ch, seq, label, raw in rows:
            c = chapters.setdefault(ch, {'chapter': ch, 'label': label, 'passages': 0})
            c['passages'] += 1
        body = {'book_id': book, 'edition': ed}
        if self.catalog is not None:
            body['book'] = self.catalog.entry(book)
        body.update({'chapters': list(chapters.values()), 'versions': self.versions()})
        return body

    def capabilities(self):
        return {'spec': SPEC_VERSION, 'engine': self.engine, 'modes': ['plain', 'exact', 'near'], 'level': None,
                'ranking': '书按命中段数降序、同数按书 id；书内按章号、段序号；sort=order 时书按书 id',
                'sorts': list(SORTS),
                'targets': list(TARGETS),
                'filters': (['period', 'year_from', 'year_to'] if self.bookmeta is not None else [])
                + (['author', 'title'] if self.catalog is not None else []),
                'catalog': self.catalog is not None,
                'limits': {'max_q': MAX_Q, 'max_limit': 50, 'max_books': MAX_BOOKS, 'cap': None, 'timeout_ms': 0},
                'corpus': {'snapshot': self.snapshot, 'namespace': self.namespace, 'books': len({b for b, _ in self.passages}),
                           'passages': sum(len(v) for v in self.passages.values())},
                'versions': self.versions()}

    def handle(self, path, params):
        """按 HTTP 路径分派，返回 (状态码, 响应体)。"""
        try:
            if path == '/v1/search':
                return 200, self.search(params)
            if path == '/v1/fetch':
                return 200, self.fetch(params)
            if path == '/v1/list':
                return 200, self.list(params)
            if path == '/v1/capabilities':
                return 200, self.capabilities()
            return 404, {'error': {'code': 'not_found', 'message': '没有这个接口'}}
        except BadQuery as e:
            return 400, {'error': {'code': 'bad_query', 'message': str(e)}}
        except NotFound as e:
            return 404, {'error': {'code': 'not_found', 'message': str(e)}}
        except Unsupported as e:
            return 400, {'error': {'code': 'unsupported', 'message': str(e)}}
