"""CBDB 全文搜索 API 网关的数据源插件：把本仓的全文服务当成网关里的一个远端库「guji」。

在 CBDB 网关的 config.toml 里登记（见 CBDB docs/ADDING_A_SOURCE.md 第 3 种方式）：

    [[sources]]
    type     = "guji_cbdb_compat.source:GujiSource"
    url      = "http://127.0.0.1:19309"     # 本仓 /v1 服务
    token_env = "GUJI_SEARCH_TOKEN"           # 可选：令牌放环境变量，不写进配置
    titles   = "/path/titles.json"           # 可选：书 id → 书名（上游有书目时不用，0.8.0 起）
    bookmeta = "/path/book_meta.json"        # 可选：给结果填 period／year（同上）

之后 CBDB 网关的 /v1/search?db=gazetteers,guji 会把方志与本仓的结果按 RRF 合并。
page scope 总答；book（题名、作者命中）要上游有书目，section（章节标题）要上游支持 target=headings，不支持的组省略。
本模块要在装了 CBDB 网关（fulltext_search 包）的环境里用。
"""
import json
import os

from fulltext_search.models import Group, Hit, SearchTimeout, SourceInfo, EngineUnavailable

from .mapping import (DB, INFO, CompatError, Upstream, book_hits, book_meta, book_title, page_hit, page_hits,
                      section_hit, to_params)


def _load(path):
    if not path:
        return None
    with open(path, encoding='utf-8') as f:
        return json.load(f)


class GujiSource:
    def __init__(self, spec):
        token = os.environ.get(spec['token_env']) if spec.get('token_env') else None
        self.up = Upstream(spec.get('url', 'http://127.0.0.1:19309'), token, timeout=spec.get('timeout', 30))
        self.titles = _load(spec.get('titles')) or {}
        meta = _load(spec.get('bookmeta')) or {}
        self.meta = {k: tuple(v) for k, v in meta.get('books', {}).items()}
        self.info = SourceInfo(spec.get('name', DB), INFO['title'], INFO['description'], INFO['aliases'],
                               scopes=('book', 'section', 'page'), homepage=INFO['homepage'])

    def search(self, req):
        """book、section 要上游支持（书目 0.8.0、target=headings 0.9.0），不支持就不出这一组；各组单独出错。"""
        can = self.up.scopes()
        out, t = {}, req.timeout_ms / 1000
        for scope in ('book', 'section', 'page'):
            if scope not in req.scopes or scope not in can:
                continue
            try:
                params = to_params(req.query.raw, req.sort, req.filters)
                if scope == 'book':
                    hits, n, rel, _ = book_hits(self.up, params, req.offset, req.limit, timeout=t, meta=self.meta)
                    g = Group(total=n, total_relation=rel)
                else:
                    if scope == 'section':
                        params['target'] = 'headings'
                    raw, total, capped, _, _, books = page_hits(self.up, params, req.offset, req.limit, timeout=t)
                    g = Group(total=total['passages'], total_relation='gte' if capped else 'eq')
                    hits = [(section_hit(h, req.offset + i, self.titles, books, req.snippets) if scope == 'section'
                             else page_hit(h, req.offset + i, self.titles, self.meta, req.snippets, books))
                            for i, h in enumerate(raw)]
            except CompatError as e:
                if e.code == 'query_timeout':
                    raise SearchTimeout() from e
                if e.code in ('engine_unavailable', 'server_busy', 'upstream_error') or e.status == 429:
                    out[scope] = Group(error=e.code)
                else:
                    out[scope] = Group(error=f'{e.code}: {e}')
                continue
            for d in hits:
                g.hits.append(Hit(self.info.name, scope, d['id'], d['title'], d['score'], snippet=d['snippet'],
                                  url=d.get('url'), meta=d['meta']))
            out[scope] = g
        return out

    def get_book(self, book_id):
        try:
            lst, _ = self.up.ok('/v1/list', {'book': book_id})
        except CompatError:
            return None
        books = {book_id: lst['book']} if lst.get('book') else {}
        return {'db': self.info.name, 'id': book_id, 'title': book_title(book_id, books, self.titles),
                'meta': book_meta(book_id, books, self.meta),
                'min_page': None,
                'sections': [{'id': c['chapter'], 'title': c.get('label') or c['chapter'], 'level': 0,
                              'start_page': f'{c["chapter"]}.0', 'end_page': f'{c["chapter"]}.{c["passages"] - 1}'}
                             for c in lst['chapters']]}

    def get_page(self, book_id, page_no):
        """page_no：「章.段序号」。CBDB 的路由把它声明成 int，经 CBDB 网关只能取到整数章号的第 0 段以外取不到；
        要按段取请直连兼容端点（server.py）或本仓 /v1/fetch。"""
        pid = self.up.pid(book_id, page_no)
        try:
            body, _ = self.up.ok('/v1/fetch', {'id': pid})
        except CompatError:
            return None
        pno = f'{body["chapter"]}.{body["seq"]}'
        book = self.get_book(book_id) if book_id not in self.titles else None
        return {'db': self.info.name, 'book_id': book_id,
                'book_title': book['title'] if book else book_title(book_id, None, self.titles),
                'page_no': pno, 'local_page': pno, 'text': body['text']}

    def stats(self):
        try:
            caps, _ = self.up.ok('/v1/capabilities')
        except CompatError:
            return {'indexed': False, 'engine': 'guji (unreachable)'}
        return {'indexed': True, 'engine': caps.get('engine'), 'books': caps.get('corpus', {}).get('books'),
                'pages': caps.get('corpus', {}).get('passages')}


__all__ = ['GujiSource', 'EngineUnavailable']
