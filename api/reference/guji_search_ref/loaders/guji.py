"""guji 装载器：原文与标题取自 book-text 检出，元数据取自 book-index（可选）。

    GujiLoader(text_root, commit, book_index=None, editions=('default',))

- 书单取 book-text `index/texts/*.json` 的全部键（与金标真值同口径），按书 id 排序；书目录在 Work/ 或 Book/ 下（先 Work）。
- 默认只装 default 版本（与现有段库、真值一致）。版本说明（来源、繁简、质量）取 index/texts 里该版本的条目。
- book-index 不给时元数据只有版本说明。
"""
import json
from pathlib import Path

from ..text import read_chapter
from . import BookRecord


class GujiLoader:
    def __init__(self, text_root, commit='', book_index=None, editions=('default',)):
        self.root = Path(text_root)
        self.commit = commit or ''
        self.book_index = book_index
        self.editions = tuple(editions)
        self.namespace = 'guji'

    def snapshot(self):
        return f'book-text@{self.commit[:7]}' if self.commit else 'book-text'

    def _index(self):
        idx = {}
        for f in sorted((self.root / 'index' / 'texts').glob('*.json')):
            idx.update(json.loads(f.read_text(encoding='utf-8')))
        return idx

    def units(self):
        idx = self._index()
        meta = {}
        if self.book_index:
            from .bookindex import read
            meta = read(self.book_index, idx.keys())
        out = []
        for book in sorted(idx):
            t = book[-3:]
            for top in ('Work', 'Book'):
                d = self.root / top / t[0] / t[1] / t[2] / book
                if not d.is_dir():
                    continue
                eds = {e.get('key'): e for e in idx[book] if isinstance(e, dict)} if isinstance(idx[book], list) else {}
                for ed in self.editions:
                    if (d / ed).is_dir():
                        info = eds.get(ed) or {}
                        m = dict(meta.get(book) or {})
                        m.update({'edition_label': info.get('label'), 'script': info.get('script'),
                                  'quality': info.get('quality')})
                        out.append((book, ed, str(d / ed), m))
                break
        return out

    def load(self, unit):
        book, ed, d, meta = unit
        chs, n = [], 0
        for f in sorted(Path(d).glob('*.md')):
            data = f.read_bytes()
            n += len(data)
            chs.append((f.stem, read_chapter(data)))
        return BookRecord(book, ed, chs, {k: v for k, v in meta.items() if v not in (None, [], '')}, n)
