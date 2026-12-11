"""建库：book-text 检出 → SQLite 段库 → Manticore 普通索引 → 挂到 RT 表。

    python -m guji_manticore.build all --text-root BOOK_TEXT --commit c76c233... --data DATA [--bin MANTICORE_BIN_DIR] [--jobs 4]

分步：store（段库）、conf（写 manticore.conf）、index（indexer 建普通索引）、attach（起 searchd，ATTACH 到 RT 后停）。
DATA 目录：store.sqlite、manticore.conf、plain/、rt/、state/、log/。
"""
import argparse
import json
import os
import shlex
import shutil
import sqlite3
import subprocess
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import guji_search_ref as g

from .store import INDEXES, SCHEMA
from . import tokens

TABLE = 'corpus_rt'
COMMON = '''
 charset_table = 0..9, a..z
 min_word_len = 1
 stored_fields =
 access_doclists = file
 access_hitlists = file
 access_plain_attrs = mmap
 access_blob_attrs = mmap
 access_dict = mmap'''


def book_list(root):
    """书 id 取自 index/texts/*.json 的键（与 dataset 真值同口径），按 id 排序，返回 [(book, default 目录)]。"""
    ids = set()
    for f in (root / 'index' / 'texts').glob('*.json'):
        ids.update(json.loads(f.read_text()))
    out = []
    for book in sorted(ids):
        t = book[-3:]
        for top in ('Work', 'Book'):
            d = root / top / t[0] / t[1] / t[2] / book / 'default'
            if d.is_dir():
                out.append((book, str(d)))
                break
    return out


def _book_rows(arg):
    book, d = arg
    rows, chs = [], []
    for f in sorted(Path(d).glob('*.md')):
        md = g.read_chapter(f.read_bytes())
        ps = g.chapter_passages(md)
        first_label = next((h for _, _, _, h, _ in ps if h), None)
        chs.append((f.stem, first_label, len(ps)))
        for seq, s, e, label, raw in ps:
            rows.append((f.stem, seq, label or None, raw, g.norm_text(raw), s))
    return book, rows, chs


def build_store(text_root, commit, data, jobs=4):
    data.mkdir(parents=True, exist_ok=True)
    path = data / 'store.sqlite'
    tmp = data / 'store.sqlite.tmp'
    tmp.unlink(missing_ok=True)
    c = sqlite3.connect(tmp)
    c.executescript('PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA cache_size=-262144;' + SCHEMA)
    books = book_list(Path(text_root))
    pid, t0, nbooks, chars = 0, time.time(), 0, 0
    with Pool(jobs) as pool:
        for i, (book, rows, chs) in enumerate(pool.imap(_book_rows, books, chunksize=4), 1):
            if not rows:
                continue
            nbooks += 1
            c.execute('INSERT INTO books(no, book) VALUES (?, ?)', (nbooks, book))
            first = {}
            batch = []
            for ch, seq, label, raw, norm, start in rows:
                pid += 1
                first.setdefault(ch, pid)
                chars += len(norm)
                batch.append((pid, nbooks, 'default', ch, seq, label, raw, norm, start))
            c.executemany('INSERT INTO p VALUES (?,?,?,?,?,?,?,?,?)', batch)
            c.executemany('INSERT INTO chapters VALUES (?,?,?,?,?,?)',
                          [(nbooks, 'default', ch, lab, first.get(ch), n) for ch, lab, n in chs])
            if i % 500 == 0:
                c.commit()
                print(json.dumps({'books': i, 'of': len(books), 'passages': pid, 'seconds': round(time.time() - t0)}),
                      flush=True)
    c.executescript(INDEXES)
    meta = {'snapshot': f'book-text@{commit[:7]}', 'commit': commit, 'normalizer': g.charmap_version(),
            'books': str(nbooks), 'passages': str(pid), 'searchable_characters': str(chars),
            'built': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'seconds': str(round(time.time() - t0))}
    c.executemany('INSERT INTO meta VALUES (?, ?)', meta.items())
    c.commit()
    c.close()
    os.replace(tmp, path)
    print('store', json.dumps(meta, ensure_ascii=False), flush=True)
    return meta


def tsv(data):
    """indexer 的 tsvpipe：id、book、grams、chars。"""
    c = sqlite3.connect((data / 'store.sqlite').as_uri() + '?mode=ro', uri=True)
    out = sys.stdout
    for pid, book_no, norm in c.execute('SELECT id, book_no, norm FROM p ORDER BY id'):
        out.write(f'{pid}\t{book_no}\t{tokens.grams(norm)}\t{tokens.chars(norm)}\n')


def write_conf(data, port=19308, threads=2, rt_mem='32M', indexer_mem='256M'):
    for d in ('plain', 'rt', 'state/binlog', 'log'):
        (data / d).mkdir(parents=True, exist_ok=True)
    py = shlex.quote(sys.executable)
    conf = f'''source corpus {{
 type = tsvpipe
 tsvpipe_command = {py} -m guji_manticore.build tsv --data {shlex.quote(str(data))}
 tsvpipe_attr_uint = book
 tsvpipe_field = grams
 tsvpipe_field = chars
}}
index corpus {{
 source = corpus
 path = {data}/plain/corpus{COMMON}
}}
index {TABLE} {{
 type = rt
 path = {data}/rt/{TABLE}
 rt_field = grams
 rt_field = chars
 rt_attr_uint = book
 rt_mem_limit = {rt_mem}{COMMON}
}}
indexer {{
 mem_limit = {indexer_mem}
}}
searchd {{
 listen = 127.0.0.1:{port}:http
 log = {data}/log/searchd.log
 query_log = {data}/log/query.log
 pid_file = {data}/state/searchd.pid
 binlog_path = {data}/state/binlog
 binlog_flush = 1
 threads = {threads}
}}
'''
    (data / 'manticore.conf').write_text(conf)
    return data / 'manticore.conf'


def _bin(bindir, name):
    p = Path(bindir) / name if bindir else shutil.which(name)
    if not p or not Path(p).exists():
        raise SystemExit(f'找不到 Manticore 的 {name}；用 --bin 指向 usr/bin 目录')
    return str(p)


def build_index(data, bindir):
    env = {**os.environ, 'PYTHONPATH': os.pathsep.join(filter(None, [str(Path(__file__).resolve().parents[1]),
                                                                    os.environ.get('PYTHONPATH', '')]))}
    t = time.time()
    subprocess.run([_bin(bindir, 'indexer'), '--config', str(data / 'manticore.conf'), 'corpus'], check=True, env=env)
    print('index', round(time.time() - t), 's', flush=True)


def attach(data, bindir, port=19308):
    from .searchd import Searchd
    with Searchd(data, bindir, port) as sd:
        n = sd.sql(f'SELECT count(*) AS n FROM {TABLE}')
        if n and n[0]['n']:
            raise SystemExit('RT 表已有数据，不重复 attach')
        sd.sql(f'ATTACH TABLE corpus TO TABLE {TABLE}', raw=True)
        n = sd.sql(f'SELECT count(*) AS n FROM {TABLE}')[0]['n']
        print('attached', n, flush=True)
        return n


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('step', choices=['all', 'store', 'conf', 'index', 'attach', 'tsv'])
    ap.add_argument('--data', type=Path, required=True)
    ap.add_argument('--text-root', type=Path)
    ap.add_argument('--commit', default='unknown')
    ap.add_argument('--bin', default=os.environ.get('MANTICORE_BIN'))
    ap.add_argument('--port', type=int, default=19308)
    ap.add_argument('--jobs', type=int, default=4)
    a = ap.parse_args(argv)
    data = a.data.resolve()
    if a.step == 'tsv':
        return tsv(data)
    steps = [('store', lambda: build_store(a.text_root, a.commit, data, a.jobs)), ('conf', lambda: write_conf(data, a.port)),
             ('index', lambda: build_index(data, a.bin)), ('attach', lambda: attach(data, a.bin, a.port))]
    for name, run in steps:
        if a.step in ('all', name):
            t = time.time()
            run()
            record_seconds(data, name, time.time() - t)


BUILD_FILE = 'build.json'


def record_seconds(data, step, seconds):
    """各步建库耗时记进 DATA/build.json（/v1/health 与 S6 报告读它）。"""
    f = data / BUILD_FILE
    try:
        d = json.loads(f.read_text())
    except (OSError, ValueError):
        d = {}
    d[step] = round(seconds)
    d['total'] = sum(v for k, v in d.items() if k in ('store', 'conf', 'index', 'attach'))
    f.write_text(json.dumps(d))


if __name__ == '__main__':
    main()
