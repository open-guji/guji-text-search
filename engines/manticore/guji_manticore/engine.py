"""查询：实现 api/spec.md 的 search、fetch、list、capabilities。

判定语义一律调用 api 参考实现（guji_search_ref），倒排只负责快速找候选：
- plain：grams/chars 短语匹配就是精确的连续子串，不再复核；按书 GROUP BY 计数。
- exact：plain 召回后，逐段在原字流上复核。
- near：near_expression 候选（超集）分批取，逐段用 near_regex 复核。先复核、再分页，绝不先截候选。
复核超过时间预算或候选超过上限时报 timeout，不返回不完整结果。
exact／near 的复核在后台线程里做：超了预算先回 timeout，后台继续算完（最多 finish_s 秒）并缓存，
读者（或网站代理的自动重试）再查同一句就直接拿到结果。
"""
import threading
import time
from pathlib import Path
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from urllib.parse import quote

import guji_search_ref as g
from guji_search_ref.loaders import heading_text
from guji_search_ref import bookmeta as bm
from guji_search_ref.match import BadQuery
from guji_search_ref.naive import MAX_BOOKS, NotFound, _cursor_decode, _cursor_encode, _int, snippet

from . import __version__, bookmeta, tokens
from .searchd import SqlError, SqlTimeout, sql
from .store import Store

SPEC = '0.10.0'
BATCH = 4096
VERIFIED_CACHE = 128   # 复核结果缓存条数（只存 [(id, book_no)]，按最近使用淘汰；索引换了要重启服务）


class Unavailable(RuntimeError):
    pass


class Timeout(RuntimeError):
    pass


class Engine:
    def __init__(self, store_path, endpoint='http://127.0.0.1:19308', table='corpus_rt', budget_s=4.0,
                 max_candidates=400_000, manticore_version='', site_url=None, finish_s=60.0, workers=2):
        self.store = Store(store_path)
        if self.store.meta.get('normalizer') != g.charmap_version():
            raise RuntimeError(f'段库归一表 {self.store.meta.get("normalizer")} 与参考实现 {g.charmap_version()} 不一致，须重建')
        self.endpoint, self.table = endpoint, table
        self.budget_s = budget_s
        self.site_url = site_url.rstrip('/') if site_url else None
        self.max_candidates = max_candidates
        self.finish_s = max(finish_s, budget_s)
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix='verify')
        self._vlock = threading.Lock()
        self._vdone = OrderedDict()   # key -> [(id, book_no)]
        self._vrun = {}               # key -> Future
        self.nbooks = len(self.store.book_no)
        info = self.store.bookinfo()                      # 书目（规范 0.8.0），旧段库没有就为 None
        self.catalog = g.Catalog(info) if info is not None else None
        self.ns = self.store.meta.get('namespace') or 'guji'      # 0.4.2 以前的段库没有这一项
        self._targets = None
        self.bookmeta = bookmeta.load(Path(store_path).parent / bookmeta.FILE)   # 没有就按命中段数排（不加原典分）
        self.engine_name = f'manticore{("-" + manticore_version) if manticore_version else ""}+guji-{__version__}'

    # ---------- 公用 ----------
    def versions(self):
        v = {'spec': SPEC, 'engine': self.engine_name, 'corpus': self.store.meta['snapshot'],
             'normalizer': self.store.meta['normalizer']}
        if self.bookmeta is not None:
            v['bookmeta'] = self.bookmeta['source'] or 'book-index'
        return v

    def health(self):
        """自检：searchd 能不能答、索引文档数是否与段库一致。给 /v1/health 用，任何异常都只记在结果里、不抛。"""
        t0 = time.monotonic()
        out = {'passages_store': self.store.passages, 'books': self.nbooks}
        try:
            rows = self._sql(f'SELECT count(*) AS n FROM {self.table}', deadline=time.monotonic() + 3)
            n = int(rows[0]['n'])
            out.update(searchd='ok', passages_indexed=n, index_complete=(n == self.store.passages),
                       searchd_ms=int((time.monotonic() - t0) * 1000))
        except (Timeout, Unavailable, KeyError, IndexError, ValueError, TypeError) as e:
            out.update(searchd='down', searchd_error=str(e)[:200], passages_indexed=None, index_complete=False)
        return out

    def _sql(self, q, deadline=None):
        timeout = 30.0 if deadline is None else deadline - time.monotonic()
        if timeout <= 0:
            raise Timeout('超出时间预算')
        try:
            return sql(self.endpoint, q, timeout=timeout)
        except SqlTimeout as e:
            raise Timeout(f'索引查询超时：{e}')
        except SqlError as e:
            raise Unavailable(str(e))

    def _where(self, expr, book_filter, headings=False):
        w = "MATCH('" + expr + "')"
        if book_filter is not None:
            w += ' AND book IN (' + ','.join(map(str, sorted(book_filter))) + ')'
        if headings:
            w += ' AND hlev > 0'
        return w

    def targets(self):
        """支持的 target：索引有 hlev 属性、段库有标题树才支持 headings（规范 0.9.0；旧库只有 passages）。"""
        if self._targets is None:
            try:
                cols = {r.get('Field') for r in self._sql(f'DESCRIBE {self.table}')}
            except (Unavailable, Timeout):
                return ['passages']          # 索引暂时连不上：先按不支持，下次再问
            self._targets = ['passages', 'headings'] if 'hlev' in cols and self.store.has_toc else ['passages']
        return self._targets

    # ---------- 计数与候选 ----------
    def _plain_counts(self, query, book_filter, headings=False):
        """[(book_no, n)]：按段数降序、书号升序。"""
        n = max(1, self.nbooks)
        rows = self._sql(f'SELECT book, count(*) AS n FROM {self.table} WHERE '
                         f'{self._where(tokens.query_expression(query), book_filter, headings)} '
                         f'GROUP BY book ORDER BY n DESC, book ASC LIMIT {n} '
                         f'OPTION max_matches={n}, ranker=none, accurate_aggregation=1')
        return [(r['book'], r['n']) for r in rows]

    def _verified(self, query, book_filter, headings=False):
        """exact / near：分批取候选、逐段复核，返回按 id 升序的 [(id, book_no)]。

        复核放后台线程：本次请求最多等 budget_s 秒，超了报 timeout，但后台接着算完（最多 finish_s 秒）并缓存，
        同一句（同模式、同书限定）再来就直接用；正在算的同一句不重复算，等同一个结果。
        """
        key = (query.mode, query.norm, query.orig, None if book_filter is None else frozenset(book_filter), headings)
        with self._vlock:
            hit = self._vdone.get(key)
            if hit is not None:
                self._vdone.move_to_end(key)
                return hit
            fut = self._vrun.get(key)
            if fut is None:
                fut = self._vrun[key] = self._pool.submit(self._verify_scan, query, book_filter,
                                                          time.monotonic() + self.finish_s, headings)
                fut.add_done_callback(lambda f, k=key: self._verify_done(k, f))
        try:
            return fut.result(timeout=self.budget_s)
        except FutureTimeout:
            raise Timeout('复核超出时间预算，后台仍在算，稍后重试同一查询即可') from None

    def _verify_done(self, key, fut):
        with self._vlock:
            self._vrun.pop(key, None)
            if not fut.cancelled() and fut.exception() is None:
                self._vdone[key] = fut.result()
                self._vdone.move_to_end(key)
                while len(self._vdone) > VERIFIED_CACHE:
                    self._vdone.popitem(last=False)

    def _verify_scan(self, query, book_filter, deadline, headings=False):
        if query.mode == 'exact':
            expr = tokens.query_expression(query, with_excluded=False)
            if query.single:
                needle = query.orig
                check = lambda raw, norm: needle in g.orig_text(raw)
            else:
                check = lambda raw, norm: g.match_streams(g.orig_text(raw), norm, query)
            cols = 'id, book_no, raw, norm'
        else:
            expr = tokens.near_expression(query.norm)
            rx = g.near_regex(query.norm)
            check = lambda raw, norm: rx.search(norm) is not None
            cols = 'id, book_no, \'\', norm'
        last, seen, out = 0, 0, []
        while True:
            ids = [r['id'] for r in self._sql(
                f'SELECT id FROM {self.table} WHERE {self._where(expr, book_filter, headings)} AND id > {last} '
                f'ORDER BY id ASC LIMIT {BATCH} OPTION max_matches={BATCH}, ranker=none, '
                f'max_query_time={max(1, int((deadline - time.monotonic()) * 1000))}', deadline)]
            if not ids:
                break
            seen += len(ids)
            if seen > self.max_candidates:
                raise Timeout(f'候选超过 {self.max_candidates} 段，请把查询写长一些或限定书')
            rows = self.store.rows(ids, cols)
            for i in ids:
                r = rows.get(i)
                if r is None:
                    raise Unavailable('索引与段库不一致：缺段 %d' % i)
                if check(r[2], r[3]):
                    out.append((i, r[1]))
            if time.monotonic() > deadline:
                raise Timeout('复核超出时间预算，没有完整结果')
            last = ids[-1]
            if len(ids) < BATCH:
                break
        return out

    # ---------- search ----------
    def search(self, params):
        mode = params.get('mode') or 'plain'
        query = g.parse_query(params.get('q', ''), mode)
        edition = params.get('edition') or 'default'
        if edition != 'default':
            return self._err('unsupported', '本引擎只索引 default 版本')
        group = params.get('group') or 'book'
        if group not in ('book', 'none'):
            raise BadQuery('group 必须是 book 或 none')
        limit = _int(params, 'limit', 10, 1, 50)
        per_book = _int(params, 'per_book', 3, 1, 20)
        offset = _cursor_decode(params['cursor']) if params.get('cursor') else 0
        sort = params.get('sort') or 'default'
        if sort not in ('default', 'order'):
            raise BadQuery('sort 必须是 default 或 order')
        target = params.get('target') or 'passages'
        if target not in ('passages', 'headings'):
            raise BadQuery('target 必须是 passages 或 headings')
        if target not in self.targets():
            return self._err('unsupported', '本索引没有标题级别，不能 target=headings（须按 0.9.0 重建）')
        headings = target == 'headings'
        filters = bm.parse_filters(params, _bad)
        if filters and self.bookmeta is None:
            return self._err('unsupported', '本引擎没有书目元数据，不能按 period／year 筛选')
        cfilters = g.Catalog.parse_filters(params, _bad)
        if cfilters and self.catalog is None:
            return self._err('unsupported', '本引擎没有书目，不能按 author／title 筛选')
        books = params.get('books')
        if isinstance(books, str):
            books = [b for b in books.split(',') if b]
        diagnostics = []
        book_filter = None
        if books is not None:
            if len(books) > MAX_BOOKS:
                raise BadQuery(f'books 最多 {MAX_BOOKS} 个')
            book_filter = {self.store.book_no[b] for b in books if b in self.store.book_no}
            unknown = len(set(books)) - len(book_filter)
            if unknown:
                diagnostics.append({'code': 'books_unknown', 'message': f'{unknown} 个书 id 不在语料里'})
        if filters:
            meta = self.bookmeta['books']
            allowed = {no for b, no in self.store.book_no.items() if bm.book_passes(meta.get(b), filters)}
            book_filter = allowed if book_filter is None else book_filter & allowed
        if cfilters:
            allowed = {no for b, no in self.store.book_no.items() if self.catalog.passes(b, cfilters)}
            book_filter = allowed if book_filter is None else book_filter & allowed
        found = []
        if self.catalog is not None:     # 题名、作者含查询的书（与筛选取交集）
            found = self.catalog.matches(query, None if book_filter is None else {self.store.book_of[n] for n in book_filter})
        if mode == 'near' and not query.near_active:
            diagnostics.append({'code': 'near_short_query', 'message': '查询不足 4 字，near 等同 plain'})

        effective_plain = mode == 'plain' or (mode == 'near' and not query.near_active)
        if book_filter is not None and not book_filter:
            counts, verified = [], []
        elif effective_plain:
            counts, verified = self._plain_counts(query, book_filter, headings), None
        else:
            verified = self._verified(query, book_filter, headings)
            agg = {}
            for _, b in verified:
                agg[b] = agg.get(b, 0) + 1
            counts = sorted(agg.items(), key=lambda x: (-x[1], x[0]))

        if sort == 'order':             # 书按书 id（书号按书 id 顺序分配）
            counts = sorted(counts)
        elif self.bookmeta is not None or found:   # 原典加分、题名加分，见 bookmeta.py
            of, no = self.store.book_of, self.store.book_no
            titled = bookmeta.title_bonus(found)
            meta = self.bookmeta['books'] if self.bookmeta is not None else None
            counts = [(no[b], n) for b, n in bookmeta.order(meta, [(of[b], n) for b, n in counts], titled)]

        body = {'query': {'q': query.q, 'mode': mode, 'normalized': query.norm,
                          'truncated': query.truncated, 'near_active': query.near_active},
                'total': {'passages': sum(n for _, n in counts), 'books': len(counts), 'capped': False}}
        if books is not None:
            body['query']['books'] = len(books)
        if sort != 'default':
            body['query']['sort'] = sort
        if headings:
            body['query']['target'] = target
        body['query'].update(bm.echo(filters))
        body['query'].update(cfilters)

        def ids_for(book_no, start, k):
            if verified is not None:
                return [i for i, b in verified if b == book_no][start:start + k]
            rows = self._sql(f'SELECT id FROM {self.table} WHERE {self._where(tokens.query_expression(query), {book_no}, headings)} '
                             f'ORDER BY id ASC LIMIT {start}, {k} OPTION max_matches={start + k}, ranker=none')
            return [r['id'] for r in rows]

        if group == 'book':
            page = counts[offset:offset + limit]
            want = [(b, ids_for(b, 0, per_book)) for b, _ in page]
            rows = self.store.rows([i for _, ids in want for i in ids])
            body['groups'] = [{'book_id': self.store.book_of[b], 'hit_count': n, 'group_capped': False,
                               'hits': [self._hit(query, rows[i], headings) for i in ids]}
                              for (b, n), (_, ids) in zip(page, want)]
            more = offset + limit < len(counts)
        else:
            picked, skip, need = [], offset, limit
            for b, n in counts:
                if need <= 0:
                    break
                if skip >= n:
                    skip -= n
                    continue
                ids = ids_for(b, skip, min(need, n - skip))
                picked += ids
                need -= len(ids)
                skip = 0
            rows = self.store.rows(picked)
            body['hits'] = [self._hit(query, rows[i], headings) for i in picked]
            more = offset + limit < body['total']['passages']
        body['next_cursor'] = _cursor_encode(offset + limit) if more else None
        if self.catalog is not None:
            body['catalog'] = g.Catalog.listing(found)
            shown = [x['book_id'] for x in body['groups']] if group == 'book' else [h['book_id'] for h in body['hits']]
            body['books'] = self.catalog.books_dict(shown + [c['book_id'] for c in body['catalog']])
        body['diagnostics'] = diagnostics
        body['versions'] = self.versions()
        return body

    def _pid(self, row):
        return g.format_ref(self.store.book_of[row[1]], row[2], row[3], row[4], ns=self.ns)

    def _url(self, row, span=None, q=None):
        """阅读页链接：/read/<书>/<章>，有命中时带 ft=<章>:<章内起>-<止> 与 ftq（网站阅读页的定位参数）。"""
        if not self.site_url or self.ns != 'guji':     # 阅读页只有本库的书
            return None
        u = f'{self.site_url}/read/{self.store.book_of[row[1]]}/{row[3]}'
        if span:
            a, b = row[8] + span[0], row[8] + span[1]
            u += f'?ft={quote(f"{row[3]}:{a}-{b}")}&ftq={quote(q or row[6][span[0]:span[1]])}'
        return u

    def _path(self, pid):
        """段的标题链（规范 0.9.0）；段库没有标题树时为 None。返回 (path, hlev, 节点号)。"""
        if not self.store.has_toc:
            return None, 0, None
        hlev, node = self.store.heads([pid])[pid]
        return self.store.paths([node]).get(node), hlev, node

    def _section(self, row, hlev, node, path):
        root = self.store.toc_level(node) == 0
        last = self.store.section_end(row[0], row[1], row[2], row[3], row[4], hlev, root)
        lrow = self.store.rows([last])[last]
        return {'level': hlev, 'title': heading_text(row[6]), 'path': path, 'first': self._pid(row),
                'last': self._pid(lrow), 'passages': last - row[0] + 1}

    def _hit(self, query, row, headings=False):
        pid = self._pid(row)
        raw = row[6]
        spans = g.find_spans(raw, query)
        if not spans:
            raise Unavailable(f'段 {pid} 被召回但定位不到命中，索引与段库不一致')
        hit = {'id': pid, 'book_id': self.store.book_of[row[1]], 'chapter': row[3], 'seq': row[4],
               'label': row[5]}
        path, hlev, node = self._path(row[0])
        if path is not None:
            hit['path'] = path
        hit.update({'length': len(raw),
               'matches': [{'start': s, 'end': e, 'ref': g.occurrence_ref(pid, raw, s, e)} for s, e in spans],
               'snippet': snippet(raw, spans)})
        url = self._url(row, spans[0])
        if url:
            hit['url'] = url
        if headings:
            hit['section'] = self._section(row, hlev, node, path)
        return hit

    # ---------- fetch / list / capabilities ----------
    def fetch(self, params):
        try:
            ref = g.parse_ref(params.get('id', ''))
        except ValueError as e:
            raise BadQuery(str(e))
        if ref.level not in ('passage', 'quote'):
            raise BadQuery('fetch 只接受段标识或引文标识')
        context = _int(params, 'context', 0, 0, 5)
        if ref.ns != self.ns:
            raise NotFound(f'本语料的命名空间是 {self.ns}，不是 {ref.ns}')
        bn = self.store.book_no.get(ref.book)
        row = bn and self.store.locate(bn, ref.edition, ref.chapter, ref.seq)
        if not row:
            raise NotFound('没有这一段')
        before, after = [], []
        r = row
        for _ in range(context):
            r = self.store.neighbor(r, -1)
            if not r:
                break
            before.insert(0, {'id': self._pid(r), 'text': r[6]})
        r = row
        for _ in range(context):
            r = self.store.neighbor(r, 1)
            if not r:
                break
            after.append({'id': self._pid(r), 'text': r[6]})
        prev, nxt = self.store.neighbor(row, -1), self.store.neighbor(row, 1)
        body = {'id': self._pid(row), 'book_id': ref.book, 'edition': row[2], 'chapter': row[3], 'seq': row[4],
                'label': row[5]}
        path = self._path(row[0])[0]
        if path is not None:
            body['path'] = path
        body.update({'text': row[6],
                'prev': self._pid(prev) if prev else None, 'next': self._pid(nxt) if nxt else None,
                'before': before, 'after': after, 'versions': self.versions()})
        if ref.level == 'quote':
            span = g.resolve_quote(row[6], ref.quote, ref.occurrence)
            if span is None:
                raise NotFound('本段找不到这处引文')
            body['match'] = {'start': span[0], 'end': span[1]}
        url = self._url(row, body.get('match') and span)
        if url:
            body['url'] = url
        return body

    def list(self, params):
        book = params.get('book', '')
        ed = params.get('edition') or 'default'
        bn = self.store.book_no.get(book)
        chs = bn and self.store.chapters(bn, ed)
        if not chs:
            raise NotFound('没有这部书或版本')
        body = {'book_id': book, 'edition': ed}
        if self.catalog is not None:
            body['book'] = self.catalog.entry(book)
        body.update({'chapters': [{'chapter': c, 'label': lab, 'passages': n} for c, lab, n in chs],
                     'versions': self.versions()})
        return body

    def capabilities(self):
        return {'spec': SPEC, 'engine': self.engine_name, 'modes': ['plain', 'exact', 'near'], 'level': None,
                'ranking': ('书按「原典加分」后的得分降序（命中段数多者在前；成书年代最早的一批书额外加分，视为原典）、同分按书 id；'
                            if self.bookmeta else '书按命中段数降序、同数按书 id；')
                + ('题名含查询的书另加分（题名就是查询的加得更多）；' if self.catalog is not None else '') + '书内按章号、段序号；sort=order 时书按书 id',
                'sorts': ['default', 'order'],
                'targets': self.targets(),
                'filters': (['period', 'year_from', 'year_to'] if self.bookmeta is not None else [])
                + (['author', 'title'] if self.catalog is not None else []),
                'catalog': self.catalog is not None,
                'limits': {'max_q': g.MAX_Q, 'max_limit': 50, 'max_books': MAX_BOOKS, 'cap': None,
                           'timeout_ms': int(self.budget_s * 1000)},
                'corpus': {'snapshot': self.store.meta['snapshot'], 'namespace': self.ns, 'books': self.nbooks,
                           'passages': self.store.passages},
                'versions': self.versions()}

    @staticmethod
    def _err(code, msg):
        raise _ApiError(code, msg)

    def handle(self, path, params):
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
        except _ApiError as e:
            return e.status, {'error': {'code': e.code, 'message': str(e)}}
        except Timeout as e:
            return 504, {'error': {'code': 'timeout', 'message': str(e)}}
        except Unavailable as e:
            return 503, {'error': {'code': 'unavailable', 'message': str(e)}}


def _bad(msg):
    raise BadQuery(msg)


class _ApiError(Exception):
    STATUS = {'unsupported': 400, 'busy': 503, 'unavailable': 503, 'timeout': 504}

    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code
        self.status = self.STATUS.get(code, 400)
