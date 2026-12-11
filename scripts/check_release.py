#!/usr/bin/env python3
"""发版前检查（发版 PR 与 CI 都跑）。规矩见 docs/packaging-and-release.md。只用标准库。

检查每个包：
  1. pyproject 版本 == 代码里的 __version__（spec 包是 SPEC_VERSION）；
  2. CHANGELOG 里有这个版本；
  3. 引擎、compat 声明的 spec 依赖区间包含当前 spec 版本，引擎代码里的 SPEC 也在区间内。
  --tags：另外核对「已发版」：若本地有 tag（git tag），tag 版本须等于对应提交上的 pyproject 版本。
退出码 0 通过，1 有问题。
"""
from __future__ import annotations

import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# 包名（tag 前缀）→ (目录, 版本所在的 python 文件, 版本变量, CHANGELOG)
PACKAGES = {
    'spec': ('.', 'api/reference/guji_search_ref/naive.py', 'SPEC_VERSION', 'api/CHANGELOG.md'),
    'manticore': ('engines/manticore', 'engines/manticore/guji_manticore/__init__.py', '__version__', 'engines/manticore/CHANGELOG.md'),
    'compat': ('compat', 'compat/guji_cbdb_compat/__init__.py', '__version__', 'compat/CHANGELOG.md'),
    'mcp': ('mcp', 'mcp/guji_search_mcp/__init__.py', '__version__', 'mcp/CHANGELOG.md'),
}
# 声明了 spec 依赖区间的包：（引擎里写 SPEC 常量的文件）
SPEC_USERS = {'manticore': 'engines/manticore/guji_manticore/engine.py', 'compat': None}


def vtuple(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.match(r'\d+(?:\.\d+)*', v).group(0).split('.'))


def in_range(version: str, spec: str) -> bool:
    """只支持 `>=a.b,<c.d` 这种逗号分隔的区间。"""
    v = vtuple(version)
    for part in spec.split(','):
        m = re.match(r'\s*(>=|<=|>|<|==)\s*([\d.]+)', part)
        if not m:
            return False
        op, bound = m.group(1), vtuple(m.group(2))
        n = max(len(v), len(bound))
        a, b = v + (0,) * (n - len(v)), bound + (0,) * (n - len(bound))
        if not {'>=': a >= b, '<=': a <= b, '>': a > b, '<': a < b, '==': a == b}[op]:
            return False
    return True


def py_const(path: Path, name: str) -> str | None:
    m = re.search(rf"^{name}\s*=\s*['\"]([^'\"]+)['\"]", path.read_text(encoding='utf-8'), re.M)
    return m.group(1) if m else None


def main() -> int:
    errors: list[str] = []
    versions: dict[str, str] = {}
    pyprojects = {}
    for name, (d, pyfile, var, changelog) in PACKAGES.items():
        meta = tomllib.loads((ROOT / d / 'pyproject.toml').read_text(encoding='utf-8'))
        pyprojects[name] = meta
        ver = meta['project']['version']
        versions[name] = ver
        code = py_const(ROOT / pyfile, var)
        if code != ver:
            errors.append(f'{name}: pyproject 版本 {ver} 与 {pyfile} 的 {var}={code} 不一致')
        cl = (ROOT / changelog).read_text(encoding='utf-8')
        if not re.search(rf'(##\s*\[?{re.escape(ver)}\]?|\*\*{re.escape(ver)}\*\*)', cl):
            errors.append(f'{name}: {changelog} 里没有 {ver} 这一版')
        if '## [未发版]' not in cl:
            errors.append(f'{name}: {changelog} 缺 `## [未发版]` 一节')
    spec_ver = versions['spec']
    for name, engine_file in SPEC_USERS.items():
        deps = pyprojects[name]['project'].get('dependencies', [])
        rng = next((re.sub(r'^guji-search-spec', '', d).strip() for d in deps if d.startswith('guji-search-spec')), None)
        if rng is None:
            errors.append(f'{name}: pyproject 没有声明 guji-search-spec 依赖区间')
            continue
        if not in_range(spec_ver, rng):
            errors.append(f'{name}: 声明的 spec 区间 {rng} 不含当前 spec {spec_ver}')
        if engine_file:
            used = py_const(ROOT / engine_file, 'SPEC')
            if used and not in_range(used, rng):
                errors.append(f'{name}: {engine_file} 的 SPEC={used} 不在声明区间 {rng} 内')
    if '--tags' in sys.argv:
        tags = subprocess.run(['git', 'tag', '--list'], cwd=ROOT, capture_output=True, text=True).stdout.split()
        for t in tags:
            m = re.fullmatch(r'([a-z0-9][a-z0-9-]*)-v(\d+\.\d+\.\d+)', t)
            if not m or m.group(1) not in PACKAGES:
                continue
            d = PACKAGES[m.group(1)][0]
            show = subprocess.run(['git', 'show', f'{t}^{{commit}}:{d}/pyproject.toml'.replace('./', '')],
                                  cwd=ROOT, capture_output=True, text=True)
            if show.returncode != 0:
                errors.append(f'{t}: 读不到该提交上的 pyproject')
            elif tomllib.loads(show.stdout)['project']['version'] != m.group(2):
                errors.append(f'{t}: 与该提交上 pyproject 的版本不符')
    for n, v in versions.items():
        print(f'{n:10s} {v}')
    for e in errors:
        print('错误：' + e, file=sys.stderr)
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main())
