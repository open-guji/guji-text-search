"""线上抽检：对正在服务读者的网站接口（/api/fulltext）做一小批每日抽样，出一行趋势记录。

和 cli 的完整跑分不同：不查引擎、不翻游标，只发约 20 个请求（站点每分钟限 30 次），看三件事——
  recall  S1 抽样词的线上命中段数 / 真值段数（线上代理可能少几部书，所以看比值与趋势，不要求等于 1）
  variants S2「同组」的简繁异体：组内各写法命中段数是否全相等（线上归一一致性）
  near    S3 抽样词能不能回 200 且有命中
另记每个请求的耗时分位数与错误数。输出 JSON（一行）到 stdout；--append 追加到文件。
    python -m guji_bench.live --site https://www.openguji.com --dataset dataset --n 12
"""
import argparse
import datetime
import json
import statistics
import sys
import time
from pathlib import Path

from .client import Client

THROTTLE_S = 2.5  # 站点限流每分钟 30 次，留足余量
RETRY_WAIT_S = 6  # 5xx 后等多久再试一次（给重启中的引擎／代理缓存一点时间）
RETRY_STATUS = (502, 503, 504)


def _truth_totals(path):
    tot = {}
    with open(path, encoding='utf-8') as f:
        next(f)
        for line in f:
            qid, _, n = line.rstrip('\n').split('\t')
            tot[qid] = tot.get(qid, 0) + int(n)
    return tot


def _jsonl(path):
    return [json.loads(l) for l in open(path, encoding='utf-8') if l.strip()]


def _pick(items, n, day):
    """按日期轮转取 n 个：每天换一批，长期覆盖全集。"""
    if not items:
        return []
    start = (day * n) % len(items)
    return [items[(start + i) % len(items)] for i in range(min(n, len(items)))]


def _pct(vals, p):
    if not vals:
        return None
    vals = sorted(vals)
    return round(vals[min(len(vals) - 1, int(round(p * (len(vals) - 1))))])


def run(site, dataset, n=12, day=None, client=None, sleep=time.sleep):
    ds = Path(dataset)
    day = day if day is not None else datetime.date.today().toordinal()
    c = client or Client(site, timeout=30)
    ms_all, errors, transient = [], [], []

    def _err(body):
        return body.get('error') if isinstance(body, dict) else ''

    def call(params, label):
        """遇到 502/503/504 等 RETRY_WAIT_S 秒再试一次：重试成功记入 transient（偶发），重试仍败才进 errors（持续）。"""
        sleep(THROTTLE_S)
        st, body, ms = c.get('/api/fulltext', params)
        ms_all.append(ms)   # 延迟只统计首次请求
        if st in RETRY_STATUS:
            sleep(RETRY_WAIT_S)
            st2, body2, ms2 = c.get('/api/fulltext', params)
            rec = {'id': label, 'first': f'{st} {_err(body)}'.strip(), 'first_ms': round(ms), 'retry': st2, 'retry_ms': round(ms2)}
            if st2 == 200:
                transient.append(rec)
                return body2
            errors.append(f'{label}：HTTP {st} {_err(body)}，重试仍 HTTP {st2} {_err(body2)}'.strip())
            return None
        if st != 200:
            errors.append(f'{label}：HTTP {st} {_err(body)}'.strip())
            return None
        return body

    truth = _truth_totals(ds / 'suites/S1-plain/truth.tsv')
    s1 = [q for q in _jsonl(ds / 'suites/S1-plain/queries.jsonl') if truth.get(q['id'], 0) > 0]
    recalls, worst = [], []
    for q in _pick(s1, n, day):
        b = call({'q': q['q'], 'mode': 'plain', 'group': 'none', 'limit': 1}, q['id'])
        if b is None or b.get('total', {}).get('capped'):
            continue
        r = b['total']['passages'] / truth[q['id']]
        recalls.append(r)
        if r < 0.9:
            worst.append({'id': q['id'], 'q': q['q'], 'online': b['total']['passages'], 'truth': truth[q['id']]})

    same_total = same_ok = 0
    bad_groups = []
    groups = [g for g in _jsonl(ds / 'suites/S2-variants/groups.jsonl') if g['expect'] == 'same' and g['status'] == 'ok']
    for g in _pick(groups, 4, day):
        counts = []
        for q in g['queries']:
            b = call({'q': q, 'mode': 'plain', 'group': 'none', 'limit': 1}, g['id'])
            if b is not None:
                counts.append(b['total']['passages'])
        if len(counts) == len(g['queries']):
            same_total += 1
            if len(set(counts)) == 1:
                same_ok += 1
            else:
                bad_groups.append({'id': g['id'], 'queries': g['queries'], 'counts': counts})

    near_total = near_ok = 0
    for q in _pick(_jsonl(ds / 'suites/S3-near/queries.jsonl'), 3, day):
        b = call({'q': q['q'], 'mode': 'near', 'group': 'none', 'limit': 1}, q['id'])
        near_total += 1
        if b is not None and b.get('total', {}).get('passages', 0) > 0:
            near_ok += 1

    return {
        't': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'), 'site': site,
        'recall_n': len(recalls),
        'recall_median': round(statistics.median(recalls), 4) if recalls else None,
        'recall_min': round(min(recalls), 4) if recalls else None,
        'variants_ok': same_ok, 'variants_total': same_total,
        'near_ok': near_ok, 'near_total': near_total,
        'p50_ms': _pct(ms_all, 0.5), 'p95_ms': _pct(ms_all, 0.95), 'requests': len(ms_all),
        'errors': errors, 'transient': transient, 'low_recall': worst, 'bad_groups': bad_groups,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(prog='guji_bench.live')
    ap.add_argument('--site', default='https://www.openguji.com')
    ap.add_argument('--dataset', type=Path, default=Path('dataset'))
    ap.add_argument('--n', type=int, default=12, help='S1 抽样词数')
    ap.add_argument('--append', type=Path, help='把这一行追加到该文件（JSONL）')
    a = ap.parse_args(argv)
    rec = run(a.site, a.dataset, a.n)
    line = json.dumps(rec, ensure_ascii=False)
    print(line)
    if a.append:
        a.append.parent.mkdir(parents=True, exist_ok=True)
        with open(a.append, 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
