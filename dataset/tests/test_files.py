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


def test_s8_terms():
    """S8 多短语：每条都能按自己的模式解析；真值格式对；几条可互相核对的关系成立。"""
    qs = jl(S / 'S8-terms/queries.jsonl')
    ids = {q['id'] for q in qs}
    assert len(ids) == len(qs)
    for q in qs:
        assert q['mode'] in ('plain', 'exact')
        assert not g.parse_query(q['q'], q['mode']).truncated
    t = {}
    for r in tsv(S / 'S8-terms/truth.tsv'):
        assert r['query_id'] in ids and int(r['passages']) > 0
        assert (r['query_id'], r['book_id']) not in t
        t[(r['query_id'], r['book_id'])] = int(r['passages'])
    by = lambda qid: {b: c for (i, b), c in t.items() if i == qid}
    s1 = {}
    for r in tsv(S / 'S1-plain/truth.tsv'):
        s1.setdefault(r['query_id'], {})[r['book_id']] = int(r['passages'])
    assert by('T06') == s1['X01'] and by('T07') == s1['X00']        # 引号短语＝不加引号
    assert by('T23') == s1['Q001'] and by('T26') == s1['Q001']      # 去重、忽略标点片段
    assert by('T08') == by('T09')                                    # 简繁一致、+ 与不写相同
    assert not by('T24')
    for a, b in (('T31', 'T01'), ('T01', 'Q001'), ('T02', 'Q001')):  # exact ⊆ plain；AND、排除只会变少
        big = by(b) or s1[b]
        assert all(c <= big.get(k, 0) for k, c in by(a).items())
    for qid in ('T01', 'T02', 'T03', 'T13', 'T14', 'T15', 'T27', 'T28'):
        assert by(qid), qid                                          # 这些题都该有命中


def test_s9_sections():
    """S9 章节：target=headings，每条都有命中的标题段；passage_id 是合法段标识。"""
    qs = jl(S / 'S9-sections/queries.jsonl')
    ids = {q['id'] for q in qs}
    assert len(ids) == len(qs)
    for q in qs:
        assert q['target'] == 'headings' and q['mode'] == 'plain'
        assert not g.parse_query(q['q'], q['mode']).truncated
    seen = set()
    for r in tsv(S / 'S9-sections/truth.tsv'):
        assert r['query_id'] in ids and (r['query_id'], r['passage_id']) not in seen
        seen.add((r['query_id'], r['passage_id']))
        assert g.parse_ref(r['passage_id']) is not None
    assert {i for i, _ in seen} == ids                       # 每条都有命中


def test_s9_titles():
    """S9 题名作者：catalog 前 10、名次连续；有目标书的题，目标书在 catalog 里。"""
    qs = {q['id']: q for q in jl(S / 'S9-titles/queries.jsonl')}
    assert all(q['kind'] in ('title', 'author') for q in qs.values())
    got = {}
    for r in tsv(S / 'S9-titles/catalog.tsv'):
        assert r['query_id'] in qs and r['field'] in ('title', 'author') and r['match'] in ('exact', 'prefix', 'contains')
        got.setdefault(r['query_id'], []).append((int(r['rank']), r['book_id']))
    for qid, rows in got.items():
        assert [n for n, _ in rows] == list(range(1, len(rows) + 1)) and len(rows) <= 10
    for qid, q in qs.items():
        for b in q.get('target_ids', []):
            assert b in [x for _, x in got.get(qid, [])], (qid, b)
