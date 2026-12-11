"""python -m guji_bench --url http://127.0.0.1:19309 [--dataset ../dataset] [--suites S1,S2,S3,S4,S5,S6,S7,S8,S9] [--out reports/x.json]"""
import argparse
import datetime as dt
import json
import sys
from pathlib import Path

from . import __version__
from .client import Client
from .judge import (suite_behavior, suite_counts, suite_groups, suite_near, suite_perf, suite_sections, suite_source,
                    suite_titles)
from .machine import collect

ROOT = Path(__file__).resolve().parents[2]


def _validator():
    """用 api/schema 校验每个响应；缺 jsonschema 时跳过并在报告里注明。"""
    try:
        from jsonschema import Draft202012Validator
        from referencing import Registry, Resource
    except ImportError:
        return None
    schemas = {p.name: json.loads(p.read_text()) for p in (ROOT / 'api/schema').glob('*.json')}
    reg = Registry().with_resources((s['$id'], Resource.from_contents(s)) for s in schemas.values())
    by_path = {'/v1/search': 'search-response.json', '/v1/fetch': 'fetch-response.json',
               '/v1/list': 'list-response.json', '/v1/capabilities': 'capabilities.json'}
    vs = {k: Draft202012Validator(schemas[v], registry=reg) for k, v in by_path.items()}
    ve = Draft202012Validator(schemas['error.json'], registry=reg)

    def check(path, status, body):
        v = vs.get(path) if status == 200 else ve
        if v is None:
            return None
        errs = sorted(v.iter_errors(body), key=str)
        return f'{path} {status}: {errs[0].message[:160]}' if errs else None
    return check


class CheckedClient(Client):
    def __init__(self, base, check, **kw):
        super().__init__(base, **kw)
        self.check = check
        self.schema_failures = []

    def get(self, path, params=None):
        status, body, ms = super().get(path, params)
        if self.check:
            msg = self.check(path, status, body)
            if msg and len(self.schema_failures) < 50:
                self.schema_failures.append(msg)
        return status, body, ms


def level(res):
    """规范 §5：S8（多短语）的 plain 查询算进 L0，exact 查询算进 L1。"""
    ok = lambda s: s in res and res[s]['ok']
    s8 = lambda m: 'S8-terms' in res and res['S8-terms'].get('ok_by_mode', {}).get(m, True)
    lv = None
    if ok('S1-plain') and ok('S2-variants') and s8('plain'):
        lv = 'L0'
        if ok('S4-exact') and s8('exact'):
            lv = 'L1'
            if ok('S3-near'):
                lv = 'L2'
                if ok('S5-behavior'):
                    lv = 'L3'
    return lv


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--url', required=True)
    ap.add_argument('--dataset', type=Path, default=ROOT / 'dataset')
    ap.add_argument('--suites', default='S1,S2,S3,S4,S5,S8')
    ap.add_argument('--cold-cmd', help='S6 每条冷查询前执行的清缓存命令，如 "sync; echo 3 | sudo tee /proc/sys/vm/drop_caches"')
    ap.add_argument('--engine-host', default='', help='引擎所在机器的配置（人写），引擎不在本机时必填')
    ap.add_argument('--load-seconds', type=float, help='S6 每档并发压测的秒数（默认取 plan.json，0 不压测）')
    ap.add_argument('--out', type=Path)
    ap.add_argument('--timeout', type=float, default=120)
    ap.add_argument('--header', action='append', default=[], help='加请求头，如 "X-FT-Token: …"（引擎要令牌时用），可多次')
    a = ap.parse_args(argv)
    headers = dict(h.split(':', 1) for h in a.header)
    headers = {k.strip(): v.strip() for k, v in headers.items()}
    want = {s.strip() for s in a.suites.split(',') if s.strip()}
    client = CheckedClient(a.url, _validator(), timeout=a.timeout, headers=headers)
    corpus = json.loads((a.dataset / 'corpus/corpus.json').read_text())
    log = lambda m: print(m, file=sys.stderr, flush=True)

    st, caps, _ = client.get('/v1/capabilities')
    if st != 200:
        sys.exit(f'取不到 capabilities：HTTP {st}')
    started = dt.datetime.now(dt.timezone.utc)
    res = {}
    if 'S1' in want:
        log('S1 …'); res['S1-plain'] = suite_counts(client, a.dataset, 'S1-plain', 'plain', log)
    if 'S2' in want:
        log('S2 …'); res['S2-variants'] = suite_groups(client, a.dataset, log)
    if 'S3' in want:
        log('S3 …'); res['S3-near'] = suite_near(client, a.dataset, log)
    if 'S4' in want:
        log('S4 …'); res['S4-exact'] = suite_counts(client, a.dataset, 'S4-exact', 'exact', log)
    if 'S8' in want:
        log('S8 …'); res['S8-terms'] = suite_counts(client, a.dataset, 'S8-terms', 'plain', log)
    if 'S5' in want:
        log('S5 …'); res['S5-behavior'] = suite_behavior(client, a.dataset, corpus, client.schema_failures, log)
    if 'S9' in want:
        log('S9 …'); res['S9-sections'] = suite_sections(client, a.dataset, log)
        res['S9-titles'] = suite_titles(client, a.dataset, log)
    if 'S7' in want:
        log('S7 …'); res['S7-source'] = suite_source(client, a.dataset, log)
    if 'S6' in want:
        log('S6 …'); res['S6-perf'] = suite_perf(
            client, a.dataset, a.cold_cmd, log, load_seconds=a.load_seconds,
            make_client=lambda: Client(a.url, timeout=a.timeout, headers=headers))

    report = {
        'benchmark': __version__, 'started': started.isoformat(timespec='seconds'),
        'seconds': round((dt.datetime.now(dt.timezone.utc) - started).total_seconds(), 1),
        'engine': caps.get('engine'), 'versions': caps.get('versions'),
        'dataset': {'snapshot': corpus['snapshot'], 'normalizer': corpus['normalizer']},
        'corpus_match': (caps.get('versions') or {}).get('corpus') == corpus['snapshot']
                        and (caps.get('versions') or {}).get('normalizer') == corpus['normalizer'],
        'machine': collect(a.url), 'engine_host': a.engine_host,
        'level': level(res) if {'S1', 'S2', 'S3', 'S4', 'S5', 'S8'} <= want else '未跑全 S1–S5、S8，不评等级',
        'requests': client.calls, 'schema_failures': client.schema_failures, 'suites': res,
    }
    summary = {k: ('unsupported' if v.get('unsupported') else f'{v["passed"]}/{v["scored"]}' if 'scored' in v else ('ok' if v['ok'] else '未达标'))
               for k, v in res.items()}
    report['summary'] = summary
    text = json.dumps(report, ensure_ascii=False, indent=1)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(text + '\n')
    print(json.dumps({'engine': report['engine'], 'level': report['level'], 'summary': summary,
                      'corpus_match': report['corpus_match'], 'schema_failures': len(client.schema_failures)},
                     ensure_ascii=False))
    return 0 if all(v['ok'] for v in res.values()) else 1


if __name__ == '__main__':
    sys.exit(main())
