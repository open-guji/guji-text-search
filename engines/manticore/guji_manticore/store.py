"""SQLite 段库：原文、归一字流、书号映射、章表。只读打开给查询用。"""
import json
import sqlite3
import threading
from pathlib import Path

SCHEMA = '''
CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE books(no INTEGER PRIMARY KEY, book TEXT UNIQUE NOT NULL);
CREATE TABLE p(
  id INTEGER PRIMARY KEY,        -- 全局段号 = Manticore 文档 id；同一书同一版本内按章号、段序号连续
  book_no INTEGER NOT NULL, edition TEXT NOT NULL, chapter TEXT NOT NULL, seq INTEGER NOT NULL,
  label TEXT, raw TEXT NOT NULL, norm TEXT NOT NULL,
  start INTEGER NOT NULL,        -- 段在章文本里的起点（码点），用于阅读页链接
  hlev INTEGER NOT NULL DEFAULT 0,  -- 标题段的级别（# 个数），正文段 0
  toc INTEGER);                  -- 所属标题树节点（toc.id）：覆盖本段的最深标题
CREATE TABLE chapters(book_no INTEGER, edition TEXT, chapter TEXT, label TEXT, first_id INTEGER, n INTEGER,
  PRIMARY KEY(book_no, edition, chapter));
-- 书目：每书每版本一行，来自装载器的元数据（缺的为 NULL）；authors 为 JSON [{"name","role"}]
CREATE TABLE bookinfo(book_no INTEGER, edition TEXT, title TEXT, authors TEXT, edition_label TEXT, script TEXT,
  quality TEXT, period TEXT, year INTEGER, dynasty TEXT, PRIMARY KEY(book_no, edition));
-- 标题树：每章一个第 0 级节点，其下按 # 个数分级；first_id = 标题所在段（章节点为该章第一段）
CREATE TABLE toc(id INTEGER PRIMARY KEY, book_no INTEGER, edition TEXT, chapter TEXT, level INTEGER, parent INTEGER,
  title TEXT, first_id INTEGER);
'''
INDEXES = 'CREATE UNIQUE INDEX p_loc ON p(book_no, edition, chapter, seq);'


class Store:
    def __init__(self, path):
        self.path = Path(path).resolve()
        self.local = threading.local()
        self.meta = dict(self.db.execute('SELECT k, v FROM meta'))
        self.book_no = dict(self.db.execute('SELECT book, no FROM books'))
        self.book_of = {v: k for k, v in self.book_no.items()}
        self.passages = int(self.meta.get('passages', 0))

    def bookinfo(self, edition='default'):
        """书目 {书id: meta}（只含有值的项）；0.4.2 以前的段库没有 bookinfo 表，返回 None。"""
        if not self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='bookinfo'").fetchone():
            return None
        out = {}
        cols = ('title', 'authors', 'edition_label', 'script', 'quality', 'period', 'year', 'dynasty')
        for row in self.db.execute(f'SELECT book_no, {", ".join(cols)} FROM bookinfo WHERE edition = ?', (edition,)):
            m = {k: v for k, v in zip(cols, row[1:]) if v is not None}
            if 'authors' in m:
                m['authors'] = json.loads(m['authors'])
            out[self.book_of[row[0]]] = m
        return out

    @property
    def db(self):
        c = getattr(self.local, 'db', None)
        if c is None:
            c = sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True, check_same_thread=False)
            c.execute('PRAGMA cache_size=-16384')
            c.execute('PRAGMA mmap_size=0')
            c.execute('PRAGMA query_only=ON')
            self.local.db = c
        return c

    def rows(self, ids, cols='id, book_no, edition, chapter, seq, label, raw, norm, start'):
        """按 id 取段，返回 {id: tuple}。"""
        out = {}
        ids = list(ids)
        for i in range(0, len(ids), 900):
            part = ids[i:i + 900]
            q = f'SELECT {cols} FROM p WHERE id IN ({",".join("?" * len(part))})'
            for r in self.db.execute(q, part):
                out[r[0]] = r
        return out

    def chapter_start(self, pid):
        r = self.db.execute('SELECT start FROM p WHERE id=?', (pid,)).fetchone()
        return r[0] if r else None

    def locate(self, book_no, edition, chapter, seq):
        return self.db.execute('SELECT id, book_no, edition, chapter, seq, label, raw, norm, start FROM p '
                               'WHERE book_no=? AND edition=? AND chapter=? AND seq=?',
                               (book_no, edition, chapter, seq)).fetchone()

    def neighbor(self, row, step):
        r = self.db.execute('SELECT id, book_no, edition, chapter, seq, label, raw, norm, start FROM p WHERE id=?',
                            (row[0] + step,)).fetchone()
        return r if r and r[1] == row[1] and r[2] == row[2] else None

    def chapters(self, book_no, edition):
        return self.db.execute('SELECT chapter, label, n FROM chapters WHERE book_no=? AND edition=? ORDER BY chapter',
                               (book_no, edition)).fetchall()
