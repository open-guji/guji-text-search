"""book-text 新格式（char／punct 分层 JSON，没有 .md）→ 规范 Markdown。

book-text 里本项目自己从书影做的文本（`Book/<末三位>/<id>/default/NN.char.json` 等，见 book-text docs/ORIGINAL.md）
一册一组 JSON，main 上没有 .md（lines／rich 只在 derived 分支）。检索只要字流与分段，所以这里只做最小转换，
不追求版面还原：

- 字：按 pages → columns → cells 的读序逐格取 `c`；空栏（kind=blank）与插图栏（kind=figure）跳过；
  阙文（lacuna，或待审占位 □）写 □。
- 夹注：一栏里连续的 jz_r／jz_l 格合成 `<右列|左列>`（与 original_char 的 rich 同写法）；单行小注不特别处理。
- 标点：punct.json 每条挂在格上（`u`，旧数据只有 `anchor` 格位），pos=before／after，写在该字前／后；
  kind=break 的 mark（`\\n\\n`）分段；kind=heading 的 mark（`#`…）写在该字前，独占一段的开头，
  标题到下一个分段符为止（与 rich 一致）。
- 没有标点层、或标点层一个分段符都没有的册：按页分段（每页第一格前插分段），保证至少有页级的段，搜得到。
"""
import json
from pathlib import Path

BOX = '□'


def _cell_path(cell):
    a = cell.get('a') or ''
    return a.split(':')[-1] if a else ''


def _lane(cell):
    lane = cell.get('lane')
    if lane:
        return lane
    p = _cell_path(cell)
    if p.startswith('a'):
        return 'jz_r'
    if p.startswith('b'):
        return 'jz_l'
    return 'main'


def _glyph(cell):
    c = cell.get('c') or ''
    if cell.get('lacuna') or (cell.get('pending_reason') is not None and c == BOX):
        return BOX
    return c


def _cells(char):
    """读序的 [(页, 栏序, 格)]；空栏、插图栏跳过。"""
    out = []
    for page in char.get('pages') or []:
        for ci, col in enumerate(page.get('columns') or []):
            if col.get('kind') in ('blank', 'figure'):
                continue
            for cell in col.get('cells') or []:
                out.append((page.get('page'), ci, cell))
    return out


def _punct_tables(punct, cells):
    """punct → (before, after)：{格下标: [mark…]}，按 original_char 的同字先后排好。对不上格的条目丢掉。"""
    by_u, by_a = {}, {}
    for i, (_p, _c, cell) in enumerate(cells):
        if cell.get('u') is not None:
            by_u[cell['u']] = i
        if cell.get('a'):
            by_a[cell['a']] = i
    items = []
    for n, p in enumerate((punct or {}).get('punctuations') or []):
        i = by_u.get(p.get('u')) if p.get('u') is not None else None
        if i is None:
            i = by_a.get(p.get('anchor'))
        if i is None:
            continue
        pos = p.get('pos') or 'after'
        kind = p.get('kind')
        inner = (p['mark'] == '《') if pos == 'before' else (p['mark'] != '》')
        items.append((i, kind != 'heading', pos != 'before', kind == 'break', inner, n, p))
    items.sort(key=lambda t: t[:6])
    before, after = {}, {}
    for i, *_rest, p in items:
        (before if (p.get('pos') or 'after') == 'before' else after).setdefault(i, []).append(p)
    return before, after


def _mark(p):
    kind = p.get('kind')
    m = p.get('mark') or ''
    if kind == 'break':
        return '\n\n'
    if kind == 'heading':
        return '\n\n' + m.strip() + ' '
    return m


def char_chapter_md(char, punct=None):
    """一章的 char（＋punct）→ Markdown 文本。"""
    cells = _cells(char)
    before, after = _punct_tables(punct, cells)
    has_break = any(p.get('kind') == 'break' for ps in after.values() for p in ps)
    parts = []
    i, n = 0, len(cells)
    last_page = None
    while i < n:
        page, ci, cell = cells[i]
        if not has_break and page != last_page and parts:
            parts.append('\n\n')                      # 兜底：没有分段符的册，每页第一格前分段
        last_page = page
        if _lane(cell) == 'main':
            parts += [_mark(p) for p in before.get(i, [])]
            parts.append(_glyph(cell))
            parts += [_mark(p) for p in after.get(i, [])]
            i += 1
            continue
        j = i                                          # 同一栏里连续的夹注格
        while j < n and cells[j][0] == page and cells[j][1] == ci and _lane(cells[j][2]) != 'main':
            j += 1
        run = list(range(i, j))
        right = [k for k in run if _lane(cells[k][2]) == 'jz_r']
        left = [k for k in run if _lane(cells[k][2]) != 'jz_r']
        def side(ks):
            s = []
            for k in ks:
                s += [_mark(p) for p in before.get(k, [])]
                s.append(_glyph(cells[k][2]))
                s += [_mark(p) for p in after.get(k, [])]
            return ''.join(s)
        a, b = side(right), side(left)
        parts.append(f'<{a}|{b}>' if a and b else f'<{a}>' if a else f'<|{b}>')
        i = j
    text = ''.join(parts)
    return text.strip('\n') + '\n' if text.strip() else ''


def read_char_chapter(char_path):
    """NN.char.json（＋同名 NN.punct.json）→ Markdown 文本。"""
    p = Path(char_path)
    char = json.loads(p.read_text(encoding='utf-8'))
    pf = p.with_name(p.name.replace('.char.json', '.punct.json'))
    punct = json.loads(pf.read_text(encoding='utf-8')) if pf.exists() else None
    return char_chapter_md(char, punct)
