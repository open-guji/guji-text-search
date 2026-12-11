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

MID = [-400, 0, 250, 320, 500, 750, 950, 1100, 1250, 1500, 1750, 1930]
def year_est(b):  # 作者年；没有取时代中值；都没有 1300（不能当 0）
    y = ayear(b)
    if y is not None: return y
    d = M(b); p = PI.get(d.get('period')) if d else None
    return MID[p] if p is not None else 1300

def early_bonus(bonus=3.0, window=50):
    """默认排序（12-11 Sheldon 定：只给原典加分）：命中的书里成书年代最早的一批（不晚于最早者 window 年）加 bonus，
    得分 = ln(1+段数) + 加分；bonus=0 即现状。与 engines/manticore/guji_manticore/bookmeta.py 的 order 同一公式。"""
    def f(h):
        ys = {b: year_est(b) for b in h}; first = min(ys.values())
        return sorted(h, key=lambda b: (-(math.log(1 + h[b]) + (bonus if ys[b] <= first + window else 0.0)), b))
    return f

def score_fn(scale=200.0, w=0.5):
    """备选：全体按年代连续打分 −年代/scale + w·ln(1+段数)；12-10 版推荐，12-11 改用上面的只加分"""
    def f(h):
        return sorted(h, key=lambda b: (-(-year_est(b) / scale + w * math.log(1 + h[b])), b))
    return f

if __name__ == '__main__':
    ids = {b for q in hits for b in hits[q]}
    print(f'候选书 {len(ids)}；period 可查 {sum(1 for b in ids if M(b) and M(b).get("period"))}；作者生卒年可查 {sum(ayear(b) is not None for b in ids)}')
    old = [q for q in Q if int(q['id'][1:]) < 42]; new = [q for q in Q if int(q['id'][1:]) >= 42]
    def ev(f, qs):
        global Q
        keep, Q = Q, qs
        try: return evaluate(f)
        finally: Q = keep
    print('| 方案 | 旧 41 句（先秦） MRR/R@1/R@10 | 新 35 句（唐以后） | 全部 76 句 |\n|---|---|---|---|')
    for n, f in [('现状（命中段数多者优先）', early_bonus(0)), ('**默认：最早一批加 3 分（窗口 50 年）**', early_bonus(3, 50)),
                 ('备选：全体按年代连续打分', score_fn(200, 0.5))]:
        print(f'| {n} | ' + ' | '.join('/'.join(map(str, ev(f, qs))) for qs in (old, new, Q)) + ' |')
    print('\n灵敏度（全部 76 句 MRR@10，行＝窗口年数，列＝加分 1,2,3,5,8）：')
    for win in (0, 25, 50, 100, 150, 300):
        print(win, [ev(early_bonus(bn, win), Q)[0] for bn in (1, 2, 3, 5, 8)])
