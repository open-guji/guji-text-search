#!/usr/bin/env python3
"""S7 找原典：离线对比各排序方案（不需要引擎，只用 hits.tsv + book-index）。
用法：python3 rank_origin.py /path/to/book-index
hits.tsv 是全库穷举命中段数，plain 基线按段数排序可复现报告里的 MRR@10 0.298。
说明：book-index 里的 id 比语料新（有并条），用 .claude/qa 下 merges.json 的 losers→keeper 映射兜底。
"""
import glob, json, math, os, sys, collections
BI = sys.argv[1] if len(sys.argv) > 1 else '/tmp/book-index'
S7 = os.path.join(os.path.dirname(__file__), '..', '..', 'dataset', 'suites', 'S7-source') + '/'
PERIODS = ['pre-qin','qin-han','three-kingdoms','jin','nanbeichao','sui-tang','five-dynasties','song','liao-jin-yuan','ming','qing','modern']
PI = {p: i for i, p in enumerate(PERIODS)}

def load_json(f):
    try: return json.load(open(f))
    except Exception: return None
meta = {}
for t in ('Work', 'Book', 'Collection'):
    for f in glob.glob(f'{BI}/{t}/*/*/*/*.json'):
        d = load_json(f)
        if d: meta[os.path.basename(f).split('-')[0]] = d
merge = {}
for f in glob.glob(f'{BI}/.claude/qa/**/*.json', recursive=True):
    d = load_json(f)
    if isinstance(d, dict) and isinstance(d.get('merges'), list):
        for x in d['merges']:
            if isinstance(x, dict):
                for l in x.get('losers', []): merge[l] = x.get('keeper')
ent = {os.path.basename(f).split('-')[0]: f for f in glob.glob(f'{BI}/Entity/*/*/*/*.json')}
Q = [json.loads(l) for l in open(S7 + 'queries.jsonl')]
hits = collections.defaultdict(dict)
for l in open(S7 + 'hits.tsv').read().split('\n')[1:]:
    if l:
        q, b, n = l.split('\t'); hits[q][b] = int(n)

def M(b): return meta.get(b) or meta.get(merge.get(b))
def pidx(b):  # 成书时代序号；查不到按 song 之后的中间值，不奖不罚太多
    d = M(b); return PI.get(d.get('period') if d else None, 7)
def num(v):
    if isinstance(v, list): v = [x for x in v if isinstance(x, (int, float))]; v = v[0] if v else None
    return v if isinstance(v, (int, float)) else None
_c = {}
def ayear(b):  # 第一个有生卒年的责任者：卒年，否则生年+30，否则活动年
    if b in _c: return _c[b]
    r = None
    for a in (M(b) or {}).get('authors', []):
        e = a.get('entity_id')
        if e in ent:
            dt = (load_json(ent[e]) or {}).get('dates') or {}
            for k, off in (('death', 0), ('birth', 30), ('floruit', 0)):
                v = num(dt.get(k))
                if v is not None: r = v + off; break
        if r is not None: break
    _c[b] = r; return r

def evaluate(f):
    rr = []; r1 = r10 = 0
    for q in Q:
        order = f(hits[q['id']]); g = q['work_ids']
        r = next((k + 1 for k, b in enumerate(order) if b in g), None)
        rr.append(1 / r if r and r <= 10 else 0); r1 += r == 1; r10 += bool(r and r <= 10)
    n = len(Q); return round(sum(rr) / n, 3), round(r1 / n, 3), round(r10 / n, 3)

def soft(w, wf=0.0):
    """score = -period序号 + w*ln(1+命中段数) - wf*作者年/1000；w→∞ 即现状，w=0 即纯时代优先"""
    def f(h):
        def s(b):
            y = ayear(b)
            return -pidx(b) + w * math.log(1 + h[b]) - (wf * y / 1000 if y is not None else 0)
        return sorted(h, key=lambda b: (-s(b), b))
    return f

if __name__ == '__main__':
    ids = {b for q in hits for b in hits[q]}
    print(f'候选书 {len(ids)}；period 可查 {sum(1 for b in ids if M(b) and M(b).get("period"))}；作者生卒年可查 {sum(ayear(b) is not None for b in ids)}')
    rows = [('现状（plain：命中段数多者优先）', soft(1e3)), ('纯时代优先，同代按段数', soft(0)),
            ('软打分 w=0.5', soft(0.5)), ('软打分 w=0.5 + 作者年 wf=0.1', soft(0.5, 0.1))]
    print('| 方案 | MRR@10 | R@1 | R@10 |\n|---|---|---|---|')
    for n, f in rows: print(f'| {n} | ' + ' | '.join(map(str, evaluate(f))) + ' |')
    print('\n软打分 w 灵敏度（wf=0.1）：')
    for w in (0, 0.1, 0.25, 0.5, 1, 1.5, 2, 3, 5, 1e3): print(w, evaluate(soft(w, 0.1)))
