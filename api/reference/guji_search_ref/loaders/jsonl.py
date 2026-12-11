"""jsonl 装载器：一行一部书，原文、元数据、标题都在这一行里。兼容 CBDB fulltext-search-api 的 jsonl：

    {"id", "title", "author", "period", "year", "pages": ["第 1 页", …], "sections": [{"title", "start_page", "end_page"}]}

也收本仓的写法（可与上面混用）：
    "edition"（默认 default）、"authors": [{"name","role"}]、"chapters": [{"id", "text"}]（text 为 Markdown，# 行是标题）

- 给 pages 时每页一章，章号是页号补零（0001、0002…）；sections 在起始页开头补一行「## 标题」，标题统一从 Markdown 解析。
  层级取 sections 的 level（1 起），没有就按标题里「!」分出的段数（CBDB 写法，如「卷一!選舉」取「選舉」、第 2 级）；第 n 级用 n+1 个 #。
- period 可以是朝代名（宋、明、清…）或时代键，统一换成时代键；认不出的记在 dynasty，period 为空。
- 纯文本（pages）里以 # 开头的行，# 换成全角 ＃，免得被当成标题。
"""
import hashlib
import re
import json
from pathlib import Path

from ..bookmeta import period_key
from ..ids import valid_book, valid_ns
from . import BookRecord


def _escape(text):
    out = []
    for ln in text.replace('\r\n', '\n').replace('\r', '\n').split('\n'):
        s = ln.lstrip()
        if s.startswith('#'):          # 行首 # 换成全角 ＃（不可检索的符号），免得被当成标题
            n = len(s) - len(s.lstrip('#'))
            ln = ln[:len(ln) - len(s)] + '＃' * n + s[n:]
        out.append(ln)
    return '\n'.join(out)


class JsonlLoader:
    def __init__(self, path, name=None, namespace=None):
        self.path = Path(path)
        self.name = name or self.path.stem
        # 标识前缀：默认取文件名（小写，非字母数字换成 -），如 demo.jsonl → demo
        self.namespace = namespace or (re.sub(r'[^a-z0-9-]+', '-', self.name.lower()).strip('-') or 'jsonl')
        if not self.namespace[0].isalpha():
            self.namespace = 'x-' + self.namespace
        self.namespace = self.namespace[:32]
        if not valid_ns(self.namespace):
            raise ValueError(f'命名空间不合法：{self.namespace!r}（小写字母开头，小写字母数字与 -，至多 32 个）')

    def snapshot(self):
        h = hashlib.sha256(self.path.read_bytes()).hexdigest()[:8]
        return f'jsonl:{self.name}@{h}'

    def units(self):
        out, off = [], 0
        with open(self.path, 'rb') as f:
            for line in f:
                if line.strip():
                    d = json.loads(line)
                    if not valid_book(str(d.get('id', ''))):
                        raise ValueError(f'书 id 不合法：{d.get("id")!r}（字母数字与 _ -，1–64 个）')
                    out.append((str(d['id']), off))
                off += len(line)
        return sorted(out)

    def load(self, unit):
        _, off = unit
        with open(self.path, 'rb') as f:
            f.seek(off)
            line = f.readline()
            d = json.loads(line)
        if d.get('chapters') is not None:
            chs = [(str(c['id']), c.get('text', '').replace('\r\n', '\n').replace('\r', '\n')) for c in d['chapters']]
        else:
            pages = d.get('pages') or []
            width = max(4, len(str(len(pages))))
            heads = {}
            for s in d.get('sections') or []:
                try:
                    p = int(s.get('start_page'))
                except (TypeError, ValueError):
                    continue
                parts = [x for x in str(s.get('title', '')).replace('\n', ' ').split('!') if x.strip()] or ['']
                lv = int(s.get('level') or len(parts))     # CBDB 用「!」连接层级，如「卷一!選舉」
                heads.setdefault(p, []).append('#' * min(lv + 1, 6) + ' ' + parts[-1].strip())
            chs = []
            for i, t in enumerate(pages, 1):
                body = _escape(t or '')
                if i in heads:
                    body = '\n\n'.join(heads[i]) + '\n\n' + body
                chs.append((str(i).zfill(width), body))
        meta = {}
        if d.get('title'):
            meta['title'] = d['title']
        if d.get('authors'):
            meta['authors'] = [{'name': a.get('name'), 'role': a.get('role')} for a in d['authors'] if a.get('name')]
        elif d.get('author'):
            meta['authors'] = [{'name': d['author'], 'role': None}]
        if d.get('period'):
            k = period_key(d['period'])
            if k:
                meta['period'] = k
            if k is None or k != d['period']:
                meta['dynasty'] = d['period']
        if isinstance(d.get('year'), (int, float)) and not isinstance(d.get('year'), bool):
            meta['year'] = int(d['year'])
        for k in ('edition_label', 'script', 'quality', 'dynasty'):
            if d.get(k) and k not in meta:
                meta[k] = d[k]
        return BookRecord(str(d['id']), str(d.get('edition') or 'default'), chs, meta, len(line))
