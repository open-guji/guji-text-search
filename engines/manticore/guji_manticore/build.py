"""建库：装载器（book-text＋book-index，或 jsonl）→ SQLite 段库 → Manticore 普通索引 → 挂到 RT 表。

    python -m guji_manticore.build all --text-root BOOK_TEXT [--book-index BOOK_INDEX] --commit c76c233... --data DATA [--bin MANTICORE_BIN_DIR] [--jobs 4]
    python -m guji_manticore.build all --jsonl books.jsonl --data DATA   # CBDB 格式，一行一部书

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

from guji_search_ref.bookmeta import PERIOD_IDX, book_year
from guji_search_ref.loaders import book_passages, open_loader

from .store import INDEXES, SCHEMA
from . import bookmeta, tokens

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


def _book_rows(arg):
    """子进程：装一部书、切段、解析标题树。"""
    loader, unit = arg
    rec = loader.load(unit)
    ps, toc = book_passages(rec)
    rows = [(ch, seq, label, raw, g.norm_text(raw), s, h, t) for ch, seq, s, label, raw, h, t in ps]
    chs = {ch: [None, 0] for ch, _ in rec.chapters}          # 没有可检索段的章也记一行（n=0）
    for ch, seq, label, *_ in rows:
        c = chs[ch]
        c[0] = c[0] or label                                   # 章名：该章第一个标题
        c[1] += 1
    return rec, rows, toc, [(ch, lab, n) for ch, (lab, n) in chs.items()]


_INFO = ('title', 'authors', 'edition_label', 'script', 'quality', 'period', 'year', 'dynasty')


def build_store(loader, data, jobs=4, commit=''):
    """loader：guji_search_ref.loaders 的装载器。段库写到 DATA/store.sqlite（先写 .tmp 再换名）。"""
    data.mkdir(parents=True, exist_ok=True)
    path = data / 'store.sqlite'
    tmp = data / 'store.sqlite.tmp'
    tmp.unlink(missing_ok=True)
    c = sqlite3.connect(tmp)
    c.executescript('PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA cache_size=-262144;' + SCHEMA)
    units = loader.units()
    pid, tid, t0, chars = 0, 0, time.time(), 0
    book_no = {}
    with Pool(jobs) as pool:
        for i, (rec, rows, toc, chs) in enumerate(pool.imap(_book_rows, [(loader, u) for u in units], chunksize=4), 1):
            if not rows:
                continue
            if rec.id not in book_no:
                book_no[rec.id] = len(book_no) + 1
                c.execute('INSERT INTO books(no, book) VALUES (?, ?)', (book_no[rec.id], rec.id))
            no, ed = book_no[rec.id], rec.edition
            m = rec.meta
            c.execute('INSERT INTO bookinfo VALUES (?,?,?,?,?,?,?,?,?,?)',
                      (no, ed, m.get('title'), json.dumps(m['authors'], ensure_ascii=False) if m.get('authors') else None,
                       m.get('edition_label'), m.get('script'), m.get('quality'), m.get('period'), m.get('year'),
                       m.get('dynasty')))
            first, batch, tids = {}, [], []
            for ch, seq, label, raw, norm, start, h, t in rows:
                pid += 1
                first.setdefault(ch, pid)
                chars += len(norm)
                batch.append((pid, no, ed, ch, seq, label, raw, norm, start, h, tid + 1 + t))
            # 标题树节点的首段：章节点 = 该章第一段，标题节点 = 标题段
            pos = {(ch, seq): first[ch] + seq for ch, seq, *_ in rows}
            for k, (ch, seq, lv, parent, title) in enumerate(toc):
                tids.append((tid + 1 + k, no, ed, ch, lv, None if parent is None else tid + 1 + parent, title,
                             pos.get((ch, seq))))
            tid += len(toc)
            c.executemany('INSERT INTO p VALUES (?,?,?,?,?,?,?,?,?,?,?)', batch)
            c.executemany('INSERT INTO toc VALUES (?,?,?,?,?,?,?,?)', tids)
            c.executemany('INSERT INTO chapters VALUES (?,?,?,?,?,?)',
                          [(no, ed, ch, lab, first.get(ch), n) for ch, lab, n in chs])
            if i % 500 == 0:
                c.commit()
                print(json.dumps({'books': i, 'of': len(units), 'passages': pid, 'seconds': round(time.time() - t0)}),
                      flush=True)
    c.executescript(INDEXES)
    meta = {'snapshot': loader.snapshot(), 'commit': commit, 'normalizer': g.charmap_version(),
            'books': str(len(book_no)), 'passages': str(pid), 'searchable_characters': str(chars),
            'loader': type(loader).__name__, 'namespace': getattr(loader, 'namespace', 'guji'),
            'built': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'seconds': str(round(time.time() - t0))}
    c.executemany('INSERT INTO meta VALUES (?, ?)', meta.items())
    c.commit()
    c.close()
    os.replace(tmp, path)
    print('store', json.dumps(meta, ensure_ascii=False), flush=True)
    return meta


YEAR_NONE = -9999     # 年份属性：不明（YEAR_MIN 是 -3000）


def book_attrs(c):
    """{(书号, 版本): (时代属性, 年份属性)}：时代 = 时代序号＋1（0 为不明）；年份 = 作者年，没有取时代中值，都没有为 YEAR_NONE。"""
    out = {}
    for no, ed, period, year in c.execute('SELECT book_no, edition, period, year FROM bookinfo'):
        p = PERIOD_IDX.get(period)
        y = book_year((p, year))
        out[(no, ed)] = (0 if p is None else p + 1, YEAR_NONE if y is None else y)
    return out


def tsv(data):
    """indexer 的 tsvpipe：id、book、hlev、period、year、grams、chars（规范 0.9.0 起多三个整数属性）。"""
    c = sqlite3.connect((data / 'store.sqlite').as_uri() + '?mode=ro', uri=True)
    attrs = book_attrs(c)
    out = sys.stdout
    for pid, book_no, ed, hlev, norm in c.execute('SELECT id, book_no, edition, hlev, norm FROM p ORDER BY id'):
        per, yr = attrs.get((book_no, ed), (0, YEAR_NONE))
        out.write(f'{pid}\t{book_no}\t{hlev}\t{per}\t{yr}\t{tokens.grams(norm)}\t{tokens.chars(norm)}\n')


def write_conf(data, port=19308, threads=2, rt_mem='32M', indexer_mem='256M'):
    for d in ('plain', 'rt', 'state/binlog', 'log'):
        (data / d).mkdir(parents=True, exist_ok=True)
    py = shlex.quote(sys.executable)
    conf = f'''source corpus {{
 type = tsvpipe
 tsvpipe_command = {py} -m guji_manticore.build tsv --data {shlex.quote(str(data))}
 tsvpipe_attr_uint = book
 tsvpipe_attr_uint = hlev
 tsvpipe_attr_uint = period
 tsvpipe_attr_bigint = year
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
 rt_attr_uint = hlev
 rt_attr_uint = period
 rt_attr_bigint = year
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
    ap.add_argument('--text-root', type=Path, help='guji 装载器：book-text 检出')
    ap.add_argument('--book-index', type=Path, help='guji 装载器：book-index 检出（给题名、作者、时代；可不给）')
    ap.add_argument('--jsonl', type=Path, help='改用 jsonl 装载器（CBDB 格式），与 --text-root 二选一')
    ap.add_argument('--namespace', help='标识前缀（jsonl 装载器用；默认取文件名）')
    ap.add_argument('--commit', default='unknown')
    ap.add_argument('--bin', default=os.environ.get('MANTICORE_BIN'))
    ap.add_argument('--port', type=int, default=19308)
    ap.add_argument('--jobs', type=int, default=4)
    a = ap.parse_args(argv)
    data = a.data.resolve()
    if a.step == 'tsv':
        return tsv(data)
    def store():
        if a.jsonl:
            loader = open_loader('jsonl', path=a.jsonl, namespace=a.namespace)
        elif a.text_root:
            loader = open_loader('guji', text_root=a.text_root, commit=a.commit, book_index=a.book_index)
        else:
            ap.error('store 步要给 --text-root 或 --jsonl')
        n = build_store(loader, data, a.jobs, commit=a.commit)
        write_bookmeta(data, a)
        return n
    steps = [('store', store), ('conf', lambda: write_conf(data, a.port)),
             ('index', lambda: build_index(data, a.bin)), ('attach', lambda: attach(data, a.bin, a.port))]
    for name, run in steps:
        if a.step in ('all', name):
            t = time.time()
            run()
            record_seconds(data, name, time.time() - t)


def write_bookmeta(data, a):
    """段库书目里有时代或年份时，同时写 DATA/book_meta.json（period／year 筛选与原典排序靠它，0.8.1）。
    0.8.0 及以前要另跑 python -m guji_manticore.bookmeta，部署时漏了就会静默退回按段数排。没有书目就不动已有文件。"""
    from .store import Store
    info = Store(data / 'store.sqlite').bookinfo() or {}
    if a.jsonl:
        source = f'jsonl:{a.jsonl.name}'
    else:
        try:
            c = subprocess.run(['git', '-C', str(a.book_index), 'rev-parse', '--short=11', 'HEAD'],
                               capture_output=True, text=True, check=True).stdout.strip()
            source = f'book-index@{c}'
        except (OSError, subprocess.CalledProcessError, TypeError):
            source = 'book-index'
    res = bookmeta.from_info(info, source)
    if res['books']:
        bookmeta.write(data / bookmeta.FILE, res)
        print(f'{bookmeta.FILE}: {len(res["books"])}/{len(info)} 部书有时代或作者年', flush=True)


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
