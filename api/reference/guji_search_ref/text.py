"""文本模型：可检索字流、归一、切段。

移植自 kaiyuanguji-web fulltext/common.py（2026-12-06），语义不变：
- 可检索字元：汉字（含扩展区）、□、〇、ASCII 字母数字（转小写）；组字式／阙文整体算一个字元，记作占位符 〓；
  其余（标点、空白、Markdown 符号等）一律跳过。
- 归一：可检索汉字逐字查归一表（一字对一字），所以原字流与归一字流等长、下标一一对应。
- 偏移：一律是 Python str 下标，即 Unicode 码点下标。
"""
import hashlib
import json
import os
import re
from pathlib import Path

_DEFAULT_CHARMAP = Path(__file__).resolve().parents[2] / 'normalization' / 'charmap.json'

HAN = re.compile('[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U0003134f]')  # 用转义写，免得编辑器把兼容区字归一成统一区字
# 组字式／阙文：整体算一个字位，用占位符进字流（不与任何查询字相等，又不让短语跨过它）
ZI = re.compile(r':zi\[[^\]]*\]|\[\[[^\]]*\]\]|\[[^\[\]\s]{1,12}[*/][^\[\]\s]{1,12}\]|\{[^{}\s]{2,6}\}|\[[0-9A-F]{4,5}\]')
PLACEHOLDER = '〓'

_CMAP = None
_CMAP_BYTES = None
_CLS = {}
_NT = None


def load_charmap(path=None):
    """读归一表；默认 api/normalization/charmap.json，可用环境变量 GUJI_CHARMAP 换。返回 dict。"""
    global _CMAP, _CMAP_BYTES, _NT
    p = Path(path or os.environ.get('GUJI_CHARMAP') or _DEFAULT_CHARMAP)
    _CMAP_BYTES = p.read_bytes()
    _CMAP = json.loads(_CMAP_BYTES)
    _CLS.clear()
    _NT = None
    return _CMAP


def _cmap():
    if _CMAP is None:
        load_charmap()
    return _CMAP


def charmap_version():
    """归一表版本标识：charmap@<文件 SHA-256 前 8 位>。"""
    _cmap()
    return 'charmap@' + hashlib.sha256(_CMAP_BYTES).hexdigest()[:8]


def norm_char(c):
    return _cmap().get(c, c)


def _char_class(c):
    """(0,None) 跳过；(1,norm) 汉字／□／〇；(2,lower) ASCII 字母数字。"""
    r = _CLS.get(c)
    if r is None:
        if 0xD800 <= ord(c) <= 0xDFFF:
            r = (0, None)
        elif HAN.match(c) or c == '□' or c == '〇':
            r = (1, norm_char(c))
        elif c.isascii() and c.isalnum():
            r = (2, c.lower())
        else:
            r = (0, None)
        _CLS[c] = r
    return r


def stream(raw):
    """raw → (orig, norm, offsets)：三个等长列表。offsets[i] 是第 i 个字元在 raw 里的起点。"""
    o, n, off = [], [], []
    i, L = 0, len(raw)
    while i < L:
        c = raw[i]
        if c in ':[{':
            m = ZI.match(raw, i)
            if m:
                o.append(PLACEHOLDER); n.append(PLACEHOLDER); off.append(i); i = m.end()
                continue
        k, v = _char_class(c)
        if k == 1:
            o.append(c); n.append(v); off.append(i)
        elif k == 2:
            o.append(v); n.append(v); off.append(i)
        i += 1
    return o, n, off


def orig_text(raw):
    """原字流（不归一）拼成的串。"""
    return ''.join(stream(raw)[0])


def norm_text(raw):
    """归一字流拼成的串。"""
    return ''.join(stream(raw)[1])


def query_streams(q):
    """查询串 → (原字流, 归一字流)。"""
    o, n, _ = stream(q)
    return ''.join(o), ''.join(n)


TARGET = 600   # 一段凑到约 600 个可检索字
MAXLEN = 1200  # 单行超过此数在句号处切，仍超长则硬切


def passages(md):
    """把一章 Markdown 切成段，返回 [(start, end, heading)]（码点偏移，右开）。

    按行凑段到约 TARGET 字；标题行（# 开头）单独成段并更新 heading；超长行在。！？；处切，
    剩余按 MAXLEN 硬切。可检索字数为 0 的段由调用方丢弃（见 chapter_passages）。
    """
    out = []
    heading = ''
    cur_s = None
    cur_len = 0
    pos = 0

    def flush(end):
        nonlocal cur_s, cur_len
        if cur_s is not None and cur_len > 0:
            out.append((cur_s, end, heading))
        cur_s = None
        cur_len = 0

    for line in md.splitlines(keepends=True):
        ls, le = pos, pos + len(line)
        pos = le
        t = line.strip()
        if not t:
            continue
        if t.startswith('#'):
            flush(ls)
            heading = t.lstrip('#').strip()[:60]
            cur_s = ls
            cur_len = len(stream(line)[0])
            flush(le)
            continue
        n = len(stream(line)[0])
        if n > MAXLEN:
            flush(ls)
            seg_s = ls
            acc = 0
            prev = 0
            for m in re.finditer(r'[。！？；]', line):
                acc += len(stream(line[prev:m.end()])[0])
                prev = m.end()
                if acc >= TARGET:
                    out.append((seg_s, ls + m.end(), heading))
                    seg_s = ls + m.end()
                    acc = 0
            tail = md[seg_s:le]
            o, _, off = stream(tail)
            k = 0
            while k < len(o):
                j = min(k + MAXLEN, len(o))
                a = seg_s + off[k]
                b = seg_s + (off[j] if j < len(o) else len(tail))
                out.append((a, b, heading))
                k = j
            continue
        if cur_s is None:
            cur_s = ls
        cur_len += n
        if cur_len >= TARGET:
            flush(le)
    flush(pos)
    return out


def read_chapter(data):
    """章文件字节 → 规范化的 Markdown 文本（UTF-8，换行统一成 \\n）。"""
    return data.decode('utf-8').replace('\r\n', '\n').replace('\r', '\n')


def chapter_passages(md):
    """一章的检索段：[(seq, start, end, heading, raw)]，丢掉可检索字数为 0 的段后从 0 连续编号。"""
    out = []
    for s, e, h in passages(md):
        raw = md[s:e]
        if not norm_text(raw):
            continue
        out.append((len(out), s, e, h, raw))
    return out
