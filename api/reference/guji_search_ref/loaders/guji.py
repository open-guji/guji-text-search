"""guji 装载器：原文与标题取自 book-text 检出，元数据取自 book-index（可选）。

    GujiLoader(text_root, commit, book_index=None, editions=('default',))

- 书单取 book-text `index/texts/*.json` 的全部键（与金标真值同口径），按书 id 排序；书目录在 Work/ 或 Book/ 下（先 Work）。
- 章来自 `*.md`；没有 .md 的册若有 `NN.char.json`（＋punct）则由 charlayer 转成 Markdown（同一册两者都有读 .md）。
- 默认只装 default 版本（与现有段库、真值一致）。版本说明（来源、繁简、质量）取 index/texts 里该版本的条目。
- book-index 不给时元数据只有版本说明。
"""
import json
from pathlib import Path

from ..text import read_chapter
from . import BookRecord
from .charlayer import read_char_chapter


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
        mds = {f.stem: f for f in Path(d).glob('*.md')}
        # book-text 新格式（原创整理本，只有 NN.char.json＋punct 分层，没有 .md）：同一册有 .md 就读 .md，
        # 现有书的段号不变；只有 char 的册由 charlayer 转成 Markdown 再切段（见 charlayer.py）
        chars = {f.name[:-len('.char.json')]: f for f in Path(d).glob('*.char.json')}
        for stem in sorted(set(mds) | set(chars)):
            if stem in mds:
                data = mds[stem].read_bytes()
                n += len(data)
                chs.append((stem, read_chapter(data)))
            else:
                md = read_char_chapter(chars[stem])
                n += len(md.encode('utf-8'))
                if md:
                    chs.append((stem, md))
        return BookRecord(book, ed, chs, {k: v for k, v in meta.items() if v not in (None, [], '')}, n)
