"""数据文件自检：格式对、id 能对上、真值与查询一致。不需要语料。"""
import csv
import json
import sys
from pathlib import Path

import pytest

D = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(D.parent / 'api' / 'reference'))
import guji_search_ref as g  # noqa: E402

S = D / 'suites'


def jl(p):
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()]


def tsv(p):
    with open(p) as f:
        return list(csv.DictReader(f, delimiter='\t'))


@pytest.mark.parametrize('suite,mode', [('S1-plain', 'plain'), ('S3-near', 'near'), ('S4-exact', 'exact')])
def test_queries(suite, mode):
    qs = jl(S / suite / 'queries.jsonl')
    ids = [q['id'] for q in qs]
    assert len(ids) == len(set(ids))
    for q in qs:
        assert q['mode'] == mode
        pq = g.parse_query(q['q'], mode)
        assert not pq.truncated
        if mode == 'near':
            assert pq.near_active


@pytest.mark.parametrize('suite', ['S1-plain', 'S4-exact'])
def test_count_truth(suite):
    ids = {q['id'] for q in jl(S / suite / 'queries.jsonl')}
    seen = set()
    for r in tsv(S / suite / 'truth.tsv'):
        assert r['query_id'] in ids
        assert int(r['passages']) > 0
        assert (r['query_id'], r['book_id']) not in seen
        seen.add((r['query_id'], r['book_id']))


def test_near_truth():
    ids = {q['id'] for q in jl(S / 'S3-near/queries.jsonl')}
    for r in tsv(S / 'S3-near/truth.tsv'):
        assert r['query_id'] in ids
        assert g.parse_ref(r['passage_id']).level == 'passage'


def test_exact_within_plain():
    """S4 的每条查询，逐书段数不超过同一串的 plain（plain 真值在 S1 里有同 id）。"""
    plain = {(r['query_id'], r['book_id']): int(r['passages']) for r in tsv(S / 'S1-plain/truth.tsv')}
    for r in tsv(S / 'S4-exact/truth.tsv'):
        assert int(r['passages']) <= plain[(r['query_id'], r['book_id'])]


def test_groups():
    gs = jl(S / 'S2-variants/groups.jsonl')
    assert len({x['id'] for x in gs}) == len(gs)
    for x in gs:
        assert x['status'] in ('ok', '待定') and x['expect'] in ('same', 'differ') and len(x['queries']) >= 2
        assert x['basis']


def test_corpus():
    c = json.loads((D / 'corpus/corpus.json').read_text())
    assert c['normalizer'] == g.charmap_version()
    assert c['snapshot'].startswith('book-text@')


def test_s7_source():
    qs = jl(S / 'S7-source/queries.jsonl')
    ids = [q['id'] for q in qs]
    assert len(ids) == len(set(ids)) and qs
    hits = {}
    for r in tsv(S / 'S7-source/hits.tsv'):
        hits[(r['query_id'], r['book_id'])] = int(r['passages'])
    qrels = {}
    for r in tsv(S / 'S7-source/qrels.tsv'):
        assert r['query_id'] in ids and int(r['grade']) > 0
        if int(r['grade']) >= 2:
            qrels.setdefault(r['query_id'], set()).add(r['book_id'])
        assert hits[(r['query_id'], r['book_id'])] > 0     # 原典（及 grade 1 的别本）里确有这句
    for q in qs:
        assert q['mode'] == 'plain' and not g.parse_query(q['q'], 'plain').truncated
        assert qrels[q['id']] == set(q['work_ids'])
        assert len({b for (i, b) in hits if i == q['id']}) > len(q['work_ids'])   # 有别的书也含这句，才谈得上排序
