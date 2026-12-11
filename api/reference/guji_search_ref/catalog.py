"""本语料的书目：题名、作者、版本、时代（规范 §4.8，0.8.0 起）。

书目来自装载器的书记录（guji：book-index 加 book-text 的 index/texts；jsonl：行里的 title、author 等），
随语料快照一起建进段库，不另起版本号。三个用处：
    1. 按书目筛选：search 的 author（作者名包含）、title（题名包含），与 books、period、year 取交集；
    2. 题名、作者也算命中：响应的 catalog 列表，最多 CATALOG_MAX 部；
    3. 显示出处：响应的 books 字典（书 id → 题名、作者、版本、时代），本页出现的书各一条。
匹配一律用 charmap 归一后的可检索字（与 plain 相同，跳过标点），与查询模式无关。
"""
from .bookmeta import PERIODS
from .text import norm_text

CATALOG_MAX = 10
FILTER_MAX = 64          # author／title 参数最多这么多个可检索字
SHOW_KEYS = ('title', 'authors', 'edition_label', 'script', 'quality', 'period', 'year', 'dynasty')


def _norm(s):
    return norm_text(s or '')


class Catalog:
    def __init__(self, info):
        """info：{书id: 书记录的 meta}（META_KEYS：title、authors[{name, role}]、edition_label、script、quality、period、year、dynasty）。"""
        self.info = {}
        self._title, self._authors = {}, {}
        for b, m in info.items():
            m = {k: v for k, v in (m or {}).items() if k in SHOW_KEYS and v not in (None, '', [])}
            if m.get('period') not in PERIODS:
                m.pop('period', None)
            if 'authors' in m:
                m['authors'] = [{'name': a['name'], 'role': a.get('role')} for a in m['authors'] if a.get('name')]
            self.info[b] = m
            self._title[b] = _norm(m.get('title'))
            self._authors[b] = [_norm(a['name']) for a in m.get('authors', [])]

    def __len__(self):
        return len(self.info)

    # ---- 1. 筛选 ----
    @staticmethod
    def parse_filters(params, bad):
        """取 author、title 参数，归一；不合法时调用 bad(消息)。返回只含给了的键的 dict。"""
        out = {}
        for k in ('author', 'title'):
            v = params.get(k)
            if v is None or v == '':
                continue
            n = _norm(str(v))
            if not n:
                bad(f'{k} 里没有可检索的字')
            if len(n) > FILTER_MAX:
                bad(f'{k} 最多 {FILTER_MAX} 个字')
            out[k] = n
        return out

    def passes(self, book, f):
        if 'title' in f and f['title'] not in self._title.get(book, ''):
            return False
        if 'author' in f and not any(f['author'] in a for a in self._authors.get(book, ())):
            return False
        return True

    # ---- 2. 题名、作者命中 ----
    def _field(self, book, req, exc):
        t = self._title.get(book, '')
        au = self._authors.get(book, ())
        if any(x in t or any(x in a for a in au) for x in exc):     # 排除短语在题名、作者里都不许出现
            return None
        if t and all(x in t for x in req):
            return 'title'
        if au and all(any(x in a for a in au) for x in req):
            return 'author'
        return None

    def matches(self, query, allowed=None):
        """题名或作者含查询全部必含短语、题名与作者都不含排除短语的书：[(书id, field, match)]，全部、已排好序。
        排序：题名等于查询、题名以查询开头、题名包含、作者包含；同档按书 id。allowed：只在这些书里找。"""
        req = [t.norm for t in query.required if t.norm]
        exc = [t.norm for t in query.excluded if t.norm]
        if not req:
            return []
        out = []
        for b in (sorted(allowed) if allowed is not None else sorted(self.info)):
            f = self._field(b, req, exc)
            if f is None:
                continue
            if f == 'title':
                t = self._title[b]
                m = 'exact' if len(req) == 1 and t == req[0] else 'prefix' if t.startswith(req[0]) else 'contains'
            else:
                m = 'contains'
            out.append((b, f, m))
        tier = {('title', 'exact'): 0, ('title', 'prefix'): 1, ('title', 'contains'): 2, ('author', 'contains'): 3}
        return sorted(out, key=lambda x: (tier[x[1], x[2]], x[0]))

    @staticmethod
    def listing(found):
        return [{'book_id': b, 'field': f, 'match': m} for b, f, m in found[:CATALOG_MAX]]

    # ---- 3. 显示 ----
    def entry(self, book):
        return dict(self.info.get(book, {}))

    def books_dict(self, ids):
        return {b: self.entry(b) for b in sorted(set(ids)) if b in self.info}
