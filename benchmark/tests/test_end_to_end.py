"""端到端：在样例语料上生成真值，起朴素参考引擎，跑分应达 L3；再起一个故意出错的引擎，应被判出。"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'api/reference'))
from guji_search_ref.naive import NaiveIndex  # noqa: E402
from guji_search_ref.serve import start_background  # noqa: E402

from guji_bench.cli import main  # noqa: E402

FIXTURE = json.loads((ROOT / 'api/tests/fixtures/corpus.json').read_text())


@pytest.fixture(scope='module')
def dataset(tmp_path_factory):
    tmp = tmp_path_factory.mktemp('ds')
    text = tmp / 'book-text'
    (text / 'index/texts').mkdir(parents=True)
    (text / 'index/texts/a.json').write_text(json.dumps({b: {} for b in FIXTURE}))
    for book, eds in FIXTURE.items():
        t = book[-3:]
        for ed, chs in eds.items():
            d = text / 'Work' / t[0] / t[1] / t[2] / book / ed
            d.mkdir(parents=True)
            for ch, md in chs.items():
                (d / f'{ch}.md').write_text(md)
    ds = tmp / 'dataset'
    shutil.copytree(ROOT / 'dataset/suites', ds / 'suites',
                    ignore=shutil.ignore_patterns('truth.tsv', 'counts.tsv', 'catalog.tsv', 'S7-source'))
    s7 = ds / 'suites/S7-source'
    s7.mkdir()
    # 两条小题：同一句「學而」，原典分别指到命中更多的书（应排第 1）和命中较少的书（应排第 2）
    (s7 / 'queries.jsonl').write_text(
        json.dumps(dict(id='S01', q='學而', mode='plain', source='甲', work_ids=['d59df01avcw0']), ensure_ascii=False) + '\n'
        + json.dumps(dict(id='S02', q='學而', mode='plain', source='乙', work_ids=['d59df01bxyz1']), ensure_ascii=False) + '\n')
    groups = [
        dict(id='G1', name='简繁', mode='plain', queries=['学而时习之', '學而時習之'], basis='t', status='ok', expect='same'),
        dict(id='G2', name='不同', mode='plain', queries=['學而', '三人'], basis='t', status='ok', expect='differ'),
    ]
    (ds / 'suites/S2-variants/groups.jsonl').write_text(''.join(json.dumps(g, ensure_ascii=False) + '\n' for g in groups))
    subprocess.run([sys.executable, str(ROOT / 'dataset/tools/gen_truth.py'), '--text-root', str(text),
                    '--commit', 'fixture0', '--jobs', '1', '--dataset', str(ds)], check=True, capture_output=True)
    return ds


def run(url, ds, tmp_path, suites='S1,S2,S3,S4,S5,S6,S8'):
    out = tmp_path / 'r.json'
    code = main(['--url', url, '--dataset', str(ds), '--suites', suites, '--out', str(out), '--load-seconds', '0.5'])
    return code, json.loads(out.read_text())


def test_reference_engine_reaches_l3(dataset, tmp_path):
    srv, url = start_background(NaiveIndex(FIXTURE, snapshot='book-text@fixture'))
    try:
        code, rep = run(url, dataset, tmp_path)
    finally:
        srv.shutdown()
    assert rep['schema_failures'] == []
    bad = {k: [r for r in v.get('rows', []) if not r['ok']][:3] for k, v in rep['suites'].items() if not v['ok']}
    assert bad == {}
    assert rep['level'] == 'L3' and rep['corpus_match'] and code == 0
    s6 = rep['suites']['S6-perf']
    assert [r['concurrency'] for r in s6['load']] == [1, 2, 4] and all(r['searches'] > 0 for r in s6['load'])
    assert any(c['id'] == 'CBDB11' and c['status'] == 200 for c in s6['cold'])   # 「舉人 -知縣」
    assert all('warm_ms' in c for c in s6['cold']) and s6['resources_before'] is None   # 参考引擎没有 /v1/health


class Broken(NaiveIndex):
    """少数一段、near 退化成 plain、版本写错：每一项都应被判出。"""

    def search(self, params):
        if params.get('mode') == 'near':
            params = {**params, 'mode': 'plain'}
        body = super().search(params)
        if body['total']['passages'] > 1:
            body['total']['passages'] -= 1
        return body

    def versions(self):
        return {**super().versions(), 'normalizer': 'charmap@00000000'}


def test_broken_engine_is_caught(dataset, tmp_path):
    srv, url = start_background(Broken(FIXTURE, snapshot='book-text@fixture'))
    try:
        code, rep = run(url, dataset, tmp_path, suites='S1,S2,S3,S4,S5,S8')
    finally:
        srv.shutdown()
    s = rep['suites']
    assert not s['S1-plain']['ok'] and not s['S3-near']['ok'] and not s['S5-behavior']['ok']
    assert rep['level'] is None and code == 1 and not rep['corpus_match']


def test_s7_ranks_original_book(dataset, tmp_path):
    srv, url = start_background(NaiveIndex(FIXTURE, snapshot='book-text@fixture'))
    try:
        code, rep = run(url, dataset, tmp_path, suites='S7')
    finally:
        srv.shutdown()
    r = rep['suites']['S7-source']
    assert r['n'] == 2 and r['r@1'] == 0.5 and r['mrr@10'] == 0.75 and r['r@10'] == 1.0
    assert [x['id'] for x in r['not_first']] == ['S02'] and r['not_first'][0]['rank'] == 2
    assert code == 0 and rep['level'].startswith('未跑全')


def test_filters_judged_when_engine_has_bookmeta(dataset, tmp_path):
    """有书目元数据的引擎：B22／B23 真的检查「筛选只去书」；B19 检查 sort=order。"""
    meta = json.loads((ROOT / 'api/tests/fixtures/book_meta.json').read_text())
    srv, url = start_background(NaiveIndex(FIXTURE, snapshot='book-text@fixture', bookmeta=meta))
    try:
        code, rep = run(url, dataset, tmp_path, suites='S5')
    finally:
        srv.shutdown()
    rows = {r['id']: r for r in rep['suites']['S5-behavior']['rows']}
    assert all(rows[i]['ok'] for i in ('B19', 'B20', 'B21', 'B22', 'B23')), [rows[i] for i in rows if not rows[i]['ok']]
    assert rep['suites']['S5-behavior']['ok'] and code == 0


class WrongFilter(NaiveIndex):
    """筛选时把书内计数也改了：应被 B22 判出。"""

    def search(self, params):
        body = super().search(params)
        if params.get('period') and body.get('groups'):
            body['groups'][0]['hit_count'] += 1
        return body


def test_wrong_filter_is_caught(dataset, tmp_path):
    meta = json.loads((ROOT / 'api/tests/fixtures/book_meta.json').read_text())
    srv, url = start_background(WrongFilter(FIXTURE, snapshot='book-text@fixture', bookmeta=meta))
    try:
        code, rep = run(url, dataset, tmp_path, suites='S5')
    finally:
        srv.shutdown()
    rows = {r['id']: r for r in rep['suites']['S5-behavior']['rows']}
    assert not rows['B22']['ok'] and rows['B23']['ok'] and code == 1


def test_jsonl_corpus_end_to_end(tmp_path):
    """换文本（规范 0.7.0）：CBDB 格式 jsonl 经装载器生成真值、起参考引擎，标识带自己的命名空间，跑分达 L3。"""
    from guji_search_ref.loaders import corpus_dict
    from guji_search_ref.loaders.jsonl import JsonlLoader
    src = ROOT / 'api/tests/fixtures/cbdb-demo.jsonl'
    ds = tmp_path / 'dataset'
    shutil.copytree(ROOT / 'dataset/suites', ds / 'suites',
                    ignore=shutil.ignore_patterns('truth.tsv', 'counts.tsv', 'hits.tsv', 'qrels.tsv', 'catalog.tsv'))
    subprocess.run([sys.executable, str(ROOT / 'dataset/tools/gen_truth.py'), '--jsonl', str(src),
                    '--namespace', 'cbdb-demo', '--jobs', '1', '--dataset', str(ds)], check=True, capture_output=True)
    corpus = json.loads((ds / 'corpus/corpus.json').read_text())
    assert corpus['books'] == 3 and corpus['namespace'] == 'cbdb-demo' and corpus['snapshot'].startswith('jsonl:cbdb-demo@')
    truth = (ds / 'suites/S1-plain/truth.tsv').read_text()
    assert '\tlunyu\t' in truth and '\tGz_A1\t' in truth
    ld = JsonlLoader(src, namespace='cbdb-demo')
    info = {r.id: r.meta for r in (ld.load(u) for u in ld.units())}
    srv, url = start_background(NaiveIndex(corpus_dict(ld), snapshot=ld.snapshot(), namespace=ld.namespace, bookinfo=info))
    try:
        code, rep = run(url, ds, tmp_path, suites='S1,S2,S3,S4,S5,S8,S9')
    finally:
        srv.shutdown()
    bad = {k: [r for r in v.get('rows', []) if not r['ok']][:3] for k, v in rep['suites'].items() if not v['ok']}
    assert bad == {} and rep['schema_failures'] == []
    assert rep['level'] == 'L3' and rep['corpus_match'] and code == 0
    # S9：jsonl 的 sections 成了标题段，书目来自 jsonl 行；两组都真的判了
    sec, tit = rep['suites']['S9-sections'], rep['suites']['S9-titles']
    assert not sec.get('unsupported') and any(r['want'] for r in sec['rows'])
    assert not tit.get('unsupported') and any(r['want'] for r in tit['rows'])
    rows = {r['id']: r for r in rep['suites']['S5-behavior']['rows']}
    assert all(rows[i]['ok'] for i in ('B24', 'B25', 'B26'))


class WrongCatalog(NaiveIndex):
    """catalog 次序颠倒、章节命中漏一条：S9 两组都应判出。"""

    def search(self, params):
        body = super().search(params)
        if body.get('catalog'):
            body['catalog'] = body['catalog'][::-1] if len(body['catalog']) > 1 else []
        if params.get('target') == 'headings' and body.get('hits'):
            body['hits'] = body['hits'][1:]
        return body


def test_s9_unsupported_and_caught(dataset, tmp_path):
    """没有书目的参考引擎：S9-titles 记 unsupported、B26 要求 unsupported；有书目但 catalog 错的引擎被判出。"""
    srv, url = start_background(NaiveIndex(FIXTURE, snapshot='book-text@fixture'))
    try:
        code, rep = run(url, dataset, tmp_path, suites='S5,S9')
    finally:
        srv.shutdown()
    assert rep['suites']['S9-titles']['unsupported'] and rep['summary']['S9-titles'] == 'unsupported'
    assert rep['suites']['S9-sections']['ok'] and rep['suites']['S5-behavior']['ok'] and code == 0

    from guji_search_ref.loaders import corpus_dict
    from guji_search_ref.loaders.jsonl import JsonlLoader
    src = ROOT / 'api/tests/fixtures/cbdb-demo.jsonl'
    ds = tmp_path / 'ds2'
    shutil.copytree(ROOT / 'dataset/suites', ds / 'suites',
                    ignore=shutil.ignore_patterns('truth.tsv', 'counts.tsv', 'hits.tsv', 'qrels.tsv', 'catalog.tsv'))
    subprocess.run([sys.executable, str(ROOT / 'dataset/tools/gen_truth.py'), '--jsonl', str(src),
                    '--namespace', 'cbdb-demo', '--jobs', '1', '--dataset', str(ds)], check=True, capture_output=True)
    ld = JsonlLoader(src, namespace='cbdb-demo')
    info = {r.id: r.meta for r in (ld.load(u) for u in ld.units())}
    srv, url = start_background(WrongCatalog(corpus_dict(ld), snapshot=ld.snapshot(), namespace=ld.namespace, bookinfo=info))
    try:
        code, rep = run(url, ds, tmp_path, suites='S9')
    finally:
        srv.shutdown()
    assert not rep['suites']['S9-titles']['ok'] and not rep['suites']['S9-sections']['ok'] and code == 1
