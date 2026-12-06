"""新真值与 2026-10-21 旧真值（ai-team low-memory-search）逐项对拍，打印差异。

旧真值用网站 fulltext/common.py 生成、以 corpus.db 内部数字为段号，所以 near 只能按「每书段数」比。
"""
import collections
import csv
import json
import sys
from pathlib import Path

D = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(D.parent / 'api' / 'reference'))
import guji_search_ref as g  # noqa: E402


def rows(p):
    with open(p) as f:
        return list(csv.DictReader(f, delimiter='\t'))


def jl(p):
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()]


def main():
    leg = D / 'legacy'
    bad = 0
    old = json.loads((leg / 'truth-plain-20261021.json').read_text())
    new = collections.defaultdict(dict)
    for r in rows(D / 'suites/S1-plain/truth.tsv'):
        new[r['query_id']][r['book_id']] = int(r['passages'])
    for q in jl(D / 'suites/S1-plain/queries.jsonl'):
        k = g.parse_query(q['q']).norm
        if k not in old:
            print('S1 旧真值没有', q['id'], q['q']); bad += 1; continue
        if old[k] != new.get(q['id'], {}):
            o, n = old[k], new.get(q['id'], {})
            diff = {b: (o.get(b), n.get(b)) for b in set(o) | set(n) if o.get(b) != n.get(b)}
            print('S1 不同', q['id'], q['q'], len(diff), list(diff.items())[:5]); bad += 1
    old = json.loads((leg / 'truth-exact-20261021.json').read_text())
    new = collections.defaultdict(dict)
    for r in rows(D / 'suites/S4-exact/truth.tsv'):
        new[r['query_id']][r['book_id']] = int(r['passages'])
    for q in jl(D / 'suites/S4-exact/queries.jsonl'):
        k = g.parse_query(q['q'], 'exact').orig
        if old.get(k) != new.get(q['id'], {}):
            print('S4 不同', q['id'], q['q'], old.get(k), new.get(q['id'])); bad += 1
    old = json.loads((leg / 'truth-near-books-20261021.json').read_text())
    new = collections.defaultdict(collections.Counter)
    for r in rows(D / 'suites/S3-near/truth.tsv'):
        new[r['query_id']][g.parse_ref(r['passage_id']).book] += 1
    for q in jl(D / 'suites/S3-near/queries.jsonl'):
        if old.get(q['q']) != dict(new[q['id']]):
            o, n = old.get(q['q'], {}), new[q['id']]
            print('S3 不同', q['id'], q['q'], sum(o.values()), sum(n.values())); bad += 1
    print('差异项', bad)
    return bad


if __name__ == '__main__':
    sys.exit(1 if main() else 0)
