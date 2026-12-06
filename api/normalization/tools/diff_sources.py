"""把归一表和 Unihan、OpenCC 对照，出三方差异清单交人审。

用法：
  python diff_sources.py --unihan Unihan_Variants.txt --opencc-dir OpenCC/data/dictionary \
      [--freq freq.tsv] --out-dir ../review

不改归一表；只出清单。来源文件自己下载（见 ../review/README.md），不进仓。
"""
import argparse
import collections
import hashlib
import json
from pathlib import Path

UNIHAN_FIELDS = ('kTraditionalVariant', 'kSimplifiedVariant', 'kZVariant',
                 'kSemanticVariant', 'kSpecializedSemanticVariant')
OPENCC_FILES = ('TSCharacters', 'STCharacters', 'TWVariants', 'HKVariants', 'JPVariants')


def cp(tok):
    return chr(int(tok.split('<')[0][2:], 16))


def load_unihan(path):
    edges = collections.defaultdict(set)  # 无向：字 → {(邻字, 字段)}
    for line in open(path, encoding='utf-8'):
        if line.startswith('#') or not line.strip():
            continue
        a, field, vals = line.rstrip('\n').split('\t')
        if field not in UNIHAN_FIELDS:
            continue
        a = cp(a)
        for v in vals.split():
            b = cp(v)
            if a != b:
                edges[a].add((b, field))
                edges[b].add((a, field))
    return edges


def load_opencc(d):
    edges = collections.defaultdict(set)
    for name in OPENCC_FILES:
        p = Path(d) / f'{name}.txt'
        if not p.exists():
            continue
        for line in open(p, encoding='utf-8'):
            if line.startswith('#') or '\t' not in line:
                continue
            k, vs = line.rstrip('\n').split('\t', 1)
            if len(k) != 1:
                continue
            for v in vs.split():
                if len(v) == 1 and v != k:
                    edges[k].add((v, name))
                    edges[v].add((k, name))
    return edges


def link(edges, a, b):
    """直接相连给字段名；隔一个字相连给「经X」；都不是给空。"""
    direct = sorted({f for (n, f) in edges.get(a, ()) if n == b})
    if direct:
        return '、'.join(direct)
    na = {n for (n, _) in edges.get(a, ())}
    nb = {n for (n, _) in edges.get(b, ())}
    mid = sorted(na & nb)
    return ('经' + ''.join(mid[:3])) if mid else ''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--charmap', default=str(Path(__file__).resolve().parents[1] / 'charmap.json'))
    ap.add_argument('--unihan', required=True)
    ap.add_argument('--opencc-dir', required=True)
    ap.add_argument('--freq', help='字频表：每行「字\\t次数」')
    ap.add_argument('--out-dir', required=True)
    ap.add_argument('--risk-freq', type=int, default=10000,
                    help='两字在语料里都至少这么多次、又不是两边都有的，列进高风险清单')
    args = ap.parse_args()

    raw = Path(args.charmap).read_bytes()
    ver = hashlib.sha256(raw).hexdigest()[:8]
    cmap = json.loads(raw)
    uh, oc = load_unihan(args.unihan), load_opencc(args.opencc_dir)
    freq = collections.Counter()
    if args.freq:
        for line in open(args.freq, encoding='utf-8'):
            ch, n = line.rstrip('\n').split('\t')
            freq[ch] = int(n)

    rows = []
    for a, b in cmap.items():
        u, o = link(uh, a, b), link(oc, a, b)
        direct_u = bool(u) and not u.startswith('经')
        direct_o = bool(o) and not o.startswith('经')
        if direct_u and direct_o:
            cls = 'A 两边都有'
        elif direct_u or direct_o:
            cls = 'B 一边有'
        elif u or o:
            cls = 'C 只隔字相连'
        else:
            cls = 'D 两边都没有'
        rows.append((cls, a, b, freq[a], freq[b], u, o))
    rows.sort(key=lambda r: (r[0], -(r[3] + r[4]), r[1]))

    # 反方向：两边都说是繁简/异体、却没归一的高频字对
    missing = []
    seen = set()
    for a in set(uh) & set(oc):
        for (b, _) in oc[a]:
            key = frozenset((a, b))
            if key in seen or cmap.get(a, a) == cmap.get(b, b):
                continue
            seen.add(key)
            if not any(n == b for (n, _) in uh[a]):
                continue
            if freq[a] and freq[b]:
                missing.append((a, b, freq[a], freq[b], link(uh, a, b), link(oc, a, b)))
    missing.sort(key=lambda r: -min(r[2], r[3]))

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    head = '类\t原字\t归到\t原字频\t归到字频\tUnihan\tOpenCC\n'
    (out / f'charmap-{ver}-review.tsv').write_text(
        head + ''.join('\t'.join(map(str, r)) + '\n' for r in rows), encoding='utf-8')
    (out / f'charmap-{ver}-missing.tsv').write_text(
        '字1\t字2\t字1频\t字2频\tUnihan\tOpenCC\n'
        + ''.join('\t'.join(map(str, r)) + '\n' for r in missing[:500]), encoding='utf-8')
    risky = [r for r in rows if not r[0].startswith('A') and min(r[3], r[4]) >= args.risk_freq]
    (out / f'charmap-{ver}-risky.tsv').write_text(
        head + ''.join('\t'.join(map(str, r)) + '\n' for r in risky), encoding='utf-8')
    c = collections.Counter(r[0] for r in rows)
    print(json.dumps({'charmap': ver, 'entries': len(rows), 'classes': dict(sorted(c.items())),
                      'missing_pairs': len(missing), 'risky': len(risky)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
