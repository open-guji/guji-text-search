"""全库穷举扫描，生成 S1（plain）、S3（near）、S4（exact）的真值，以及 S2 各组的逐书计数和 corpus.json。

只用 api/ 的参考实现判定，不碰任何引擎。语料是 book-text 某个提交的检出（只需 index/texts/ 与各书 default/*.md）：

    python dataset/tools/gen_truth.py --text-root /path/to/book-text --commit c76c233eda8a... [--jobs 4]

输出（覆盖写）：
    corpus/corpus.json
    suites/S1-plain/truth.tsv     query_id  book_id  passages
    suites/S4-exact/truth.tsv     同上
    suites/S3-near/truth.tsv      query_id  passage_id
    suites/S8-terms/truth.tsv     query_id  book_id  passages   （多短语 AND／排除，api 0.4.0；plain 与 exact 都有）
    suites/S2-variants/counts.tsv query  book_id  passages   （参考用，判定只看组内是否相同）
    suites/S7-source/hits.tsv     query_id  book_id  passages   （名句在各书的命中段数，含注疏转引＝难负例）
    suites/S7-source/qrels.tsv    query_id  book_id  grade      （TREC 格式，书级；grade 2＝原典作品，queries.jsonl 的 work_ids；grade 1＝同作品注本／别本，version_ids）
"""
import argparse
import collections
import json
import sys
import time
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parent / 'api' / 'reference'))
import guji_search_ref as g  # noqa: E402

D = HERE
SUITES = D / 'suites'


def load_jsonl(p):
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()]


def book_dirs(root):
    """书 id 列表取自 index/texts/*.json 的键（与 10 月实验同口径），按 id 排序；找 Work/ 或 Book/ 下的 default 目录。"""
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


_PLAIN = _EXACT = _NEAR = _TERMS = None


def _init(plain, exact, near, terms=()):
    global _PLAIN, _EXACT, _NEAR, _TERMS
    _PLAIN, _EXACT = plain, exact
    _NEAR = [(k, g.near_regex(k)) for k in near]
    _TERMS = list(terms)   # [(query_id, Query)]：多短语，用参考实现的 match_streams 判定


def scan_book(arg):
    book, d = arg
    plain = collections.Counter()
    exact = collections.Counter()
    near = []
    terms = collections.Counter()
    n_pass = n_chars = n_ch = n_bytes = 0
    for f in sorted(Path(d).glob('*.md')):
        data = f.read_bytes()
        n_bytes += len(data)
        n_ch += 1
        md = g.read_chapter(data)
        for seq, s, e, label, raw in g.chapter_passages(md):
            o, n, _ = g.stream(raw)
            os_, ns = ''.join(o), ''.join(n)
            n_pass += 1
            n_chars += len(ns)
            for k in _PLAIN:
                if k in ns:
                    plain[k] += 1
            for k in _EXACT:
                if k in os_:
                    exact[k] += 1
            for k, rx in _NEAR:
                if rx.search(ns):
                    near.append((k, g.format_ref(book, 'default', f.stem, seq)))
            for qid, q in _TERMS:
                if g.match_streams(os_, ns, q):
                    terms[qid] += 1
    return book, dict(plain), dict(exact), near, (n_ch, n_pass, n_chars, n_bytes), dict(terms)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--text-root', required=True, type=Path)
    ap.add_argument('--commit', required=True)
    ap.add_argument('--jobs', type=int, default=4)
    ap.add_argument('--dataset', type=Path, default=HERE, help='数据目录（默认本仓 dataset/；测试时指向临时目录）')
    a = ap.parse_args()
    global D, SUITES
    D, SUITES = a.dataset, a.dataset / 'suites'

    s1 = load_jsonl(SUITES / 'S1-plain/queries.jsonl')
    s4 = load_jsonl(SUITES / 'S4-exact/queries.jsonl')
    s3 = load_jsonl(SUITES / 'S3-near/queries.jsonl')
    s2 = load_jsonl(SUITES / 'S2-variants/groups.jsonl')
    s7p = SUITES / 'S7-source/queries.jsonl'
    s7 = load_jsonl(s7p) if s7p.exists() else []
    s8p = SUITES / 'S8-terms/queries.jsonl'
    s8 = load_jsonl(s8p) if s8p.exists() else []
    s8_q = [(q['id'], g.parse_query(q['q'], q['mode'])) for q in s8]
    pq = {}
    for q in s1:
        pq.setdefault(g.parse_query(q['q'], 'plain').norm, []).append(q['id'])
    s7_norm = {}
    for q in s7:
        k = s7_norm[q['id']] = g.parse_query(q['q'], 'plain').norm
        pq.setdefault(k, [])
    s2_norm = {}
    for grp in s2:
        for q in grp['queries']:
            k = g.parse_query(q, 'plain').norm
            s2_norm[q] = k
            pq.setdefault(k, [])
    eq = {}
    for q in s4:
        eq.setdefault(g.parse_query(q['q'], 'exact').orig, []).append(q['id'])
    nq = {}
    for q in s3:
        pq_ = g.parse_query(q['q'], 'near')
        assert pq_.near_active, q
        nq.setdefault(pq_.norm, []).append(q['id'])

    books = book_dirs(a.text_root)
    t0 = time.time()
    plain_t = collections.defaultdict(dict)
    exact_t = collections.defaultdict(dict)
    near_t = collections.defaultdict(list)
    terms_t = collections.defaultdict(dict)
    stats = collections.Counter()
    with Pool(a.jobs, initializer=_init, initargs=(list(pq), list(eq), list(nq), s8_q)) as pool:
        for i, (book, p, e, n, st, tm) in enumerate(pool.imap(scan_book, books, chunksize=4), 1):
            for k, c in p.items():
                plain_t[k][book] = c
            for k, c in e.items():
                exact_t[k][book] = c
            for k, pid in n:
                near_t[k].append(pid)
            for k, c in tm.items():
                terms_t[k][book] = c
            stats['chapters'] += st[0]
            stats['passages'] += st[1]
            stats['searchable_characters'] += st[2]
            stats['default_md_bytes'] += st[3]
            stats['books'] += st[1] > 0
            if i % 500 == 0:
                print(json.dumps({'books': i, 'of': len(books), 'seconds': round(time.time() - t0)}), flush=True)

    def tsv(path, header, rows):
        path.write_text('\t'.join(header) + '\n' + ''.join('\t'.join(map(str, r)) + '\n' for r in rows))

    rows = []
    for q in s1:
        k = g.parse_query(q['q'], 'plain').norm
        rows += [(q['id'], b, c) for b, c in sorted(plain_t.get(k, {}).items())]
    tsv(SUITES / 'S1-plain/truth.tsv', ['query_id', 'book_id', 'passages'], rows)
    rows = []
    for q in s4:
        k = g.parse_query(q['q'], 'exact').orig
        rows += [(q['id'], b, c) for b, c in sorted(exact_t.get(k, {}).items())]
    tsv(SUITES / 'S4-exact/truth.tsv', ['query_id', 'book_id', 'passages'], rows)
    rows = []
    for q in s3:
        k = g.parse_query(q['q'], 'near').norm
        rows += [(q['id'], pid) for pid in sorted(near_t.get(k, []))]
    tsv(SUITES / 'S3-near/truth.tsv', ['query_id', 'passage_id'], rows)
    if s8:
        rows = []
        for q in s8:
            rows += [(q['id'], b, c) for b, c in sorted(terms_t.get(q['id'], {}).items())]
        tsv(SUITES / 'S8-terms/truth.tsv', ['query_id', 'book_id', 'passages'], rows)
    rows, qrels = [], []
    for q in s7:
        hits = plain_t.get(s7_norm[q['id']], {})
        rows += [(q['id'], b, c) for b, c in sorted(hits.items())]
        for w in q['work_ids']:
            assert hits.get(w), f'S7 {q["id"]} {q["q"]}：原典 {w} 里没有命中，换句子或改 work_ids'
            qrels.append((q['id'], w, 2))
        for w in q.get('version_ids', []):   # 同一作品的注本／其他版本，grade 1，不要求有命中以外的断言
            assert hits.get(w), f'S7 {q["id"]}：版本 {w} 里没有命中'
            qrels.append((q['id'], w, 1))
    if s7:
        tsv(SUITES / 'S7-source/hits.tsv', ['query_id', 'book_id', 'passages'], rows)
        tsv(SUITES / 'S7-source/qrels.tsv', ['query_id', 'book_id', 'grade'], qrels)
    rows = []
    for grp in s2:
        for q in grp['queries']:
            rows += [(q, b, c) for b, c in sorted(plain_t.get(s2_norm[q], {}).items())]
    tsv(SUITES / 'S2-variants/counts.tsv', ['query', 'book_id', 'passages'], rows)

    corpus = {'snapshot': f'book-text@{a.commit[:7]}', 'commit': a.commit, 'edition': 'default',
              'normalizer': g.charmap_version(), 'spec': '0.4.0', **dict(stats),
              'book_list': 'index/texts/*.json 的全部键，有 default 目录的才算', 'seconds': round(time.time() - t0)}
    (D / 'corpus').mkdir(exist_ok=True)
    (D / 'corpus/corpus.json').write_text(json.dumps(corpus, ensure_ascii=False, indent=2) + '\n')
    print('DONE', json.dumps(corpus, ensure_ascii=False))


if __name__ == '__main__':
    main()
