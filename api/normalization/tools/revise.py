"""按修订文件改归一表：python revise.py revisions/2026-12-06.tsv [--charmap ../charmap.json]

修订文件每行：drop<TAB>字  或  map<TAB>字<TAB>新目标，#开头为注释。
改完检查：一对一、没有链（目标本身不再被映射）。版本号是文件内容 SHA-256 前 8 位。
"""
import argparse
import hashlib
import json
from pathlib import Path


def apply(cm, lines):
    cm = dict(cm)
    for line in lines:
        if not line.strip() or line.startswith('#'):
            continue
        op, ch, tgt, *_ = (line.rstrip('\n').split('\t') + ['', ''])[:4]
        if op == 'drop':
            if ch not in cm:
                raise SystemExit(f'drop {ch}：原表里没有')
            del cm[ch]
        elif op == 'map':
            if not tgt or tgt == ch:
                raise SystemExit(f'map {ch}：目标不对')
            cm[ch] = tgt
        else:
            raise SystemExit(f'不认识的操作 {op}')
    chains = [a for a, b in cm.items() if b in cm]
    if chains:
        raise SystemExit(f'有链：{"".join(chains)}')
    return cm


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('revision')
    ap.add_argument('--charmap', default=str(Path(__file__).resolve().parents[1] / 'charmap.json'))
    a = ap.parse_args()
    old_raw = Path(a.charmap).read_bytes()
    cm = apply(json.loads(old_raw), Path(a.revision).read_text(encoding='utf-8').splitlines())
    raw = json.dumps(dict(sorted(cm.items())), ensure_ascii=False, separators=(',', ':')).encode()
    Path(a.charmap).write_bytes(raw)
    print(json.dumps({'from': hashlib.sha256(old_raw).hexdigest()[:8], 'to': hashlib.sha256(raw).hexdigest()[:8],
                      'entries': len(cm)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
