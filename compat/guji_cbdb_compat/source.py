"""CBDB 全文搜索 API 网关的数据源插件：把本仓的全文服务当成网关里的一个远端库「guji」。

在 CBDB 网关的 config.toml 里登记（见 CBDB docs/ADDING_A_SOURCE.md 第 3 种方式）：

    [[sources]]
    type     = "guji_cbdb_compat.source:GujiSource"
    url      = "http://127.0.0.1:19309"     # 本仓 /v1 服务
    token_env = "GUJI_SEARCH_TOKEN"           # 可选：令牌放环境变量，不写进配置
    titles   = "/path/titles.json"           # 可选：书 id → 书名
    bookmeta = "/path/book_meta.json"        # 可选：给结果填 period／year

之后 CBDB 网关的 /v1/search?db=gazetteers,guji 会把方志与本仓的结果按 RRF 合并。只答 page scope。
本模块要在装了 CBDB 网关（fulltext_search 包）的环境里用。
"""
import json
import os

from fulltext_search.models import Group, Hit, SearchTimeout, SourceInfo, EngineUnavailable

from .mapping import DB, INFO, CompatError, Upstream, page_hit, page_hits, to_params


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
                               scopes=('page',), homepage=INFO['homepage'])

    def search(self, req):
        if 'page' not in req.scopes:
            return {}
        try:
            params = to_params(req.query.raw, req.sort, req.filters)
            hits, total, capped, _, _ = page_hits(self.up, params, req.offset, req.limit,
                                                  timeout=req.timeout_ms / 1000)
        except CompatError as e:
            if e.code == 'query_timeout':
                raise SearchTimeout() from e
            if e.code in ('engine_unavailable', 'server_busy', 'upstream_error') or e.status == 429:
                return {'page': Group(error=e.code)}
            return {'page': Group(error=f'{e.code}: {e}')}
        g = Group(total=total['passages'], total_relation='gte' if capped else 'eq')
        for i, h in enumerate(hits):
            d = page_hit(h, req.offset + i, self.titles, self.meta, req.snippets)
            g.hits.append(Hit(self.info.name, 'page', d['id'], d['title'], d['score'], snippet=d['snippet'],
                              url=d.get('url'), meta=d['meta']))
        return {'page': g}

    def get_book(self, book_id):
        try:
            lst, _ = self.up.ok('/v1/list', {'book': book_id})
        except CompatError:
            return None
        return {'db': self.info.name, 'id': book_id, 'title': self.titles.get(book_id, book_id), 'meta': {},
                'min_page': None,
                'sections': [{'id': c['chapter'], 'title': c.get('label') or c['chapter'], 'level': 0,
                              'start_page': f'{c["chapter"]}.0', 'end_page': f'{c["chapter"]}.{c["passages"] - 1}'}
                             for c in lst['chapters']]}

    def get_page(self, book_id, page_no):
        """page_no：「章.段序号」。CBDB 的路由把它声明成 int，经 CBDB 网关只能取到整数章号的第 0 段以外取不到；
        要按段取请直连兼容端点（server.py）或本仓 /v1/fetch。"""
        pid = f'guji:{book_id}.default:{page_no}' if '.' in str(page_no) else f'guji:{book_id}.default:{int(page_no):03d}.0'
        try:
            body, _ = self.up.ok('/v1/fetch', {'id': pid})
        except CompatError:
            return None
        pno = f'{body["chapter"]}.{body["seq"]}'
        return {'db': self.info.name, 'book_id': book_id, 'book_title': self.titles.get(book_id, book_id),
                'page_no': pno, 'local_page': pno, 'text': body['text']}

    def stats(self):
        try:
            caps, _ = self.up.ok('/v1/capabilities')
        except CompatError:
            return {'indexed': False, 'engine': 'guji (unreachable)'}
        return {'indexed': True, 'engine': caps.get('engine'), 'books': caps.get('corpus', {}).get('books'),
                'pages': caps.get('corpus', {}).get('passages')}


__all__ = ['GujiSource', 'EngineUnavailable']
