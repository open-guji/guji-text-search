"""装载器：把各种来源的语料统一成「书记录」，建库（引擎）、参考实现、生成真值都只吃书记录。

一部书的一个版本 = 一条书记录，由三部分拼成：
    原文    chapters：[(章号, Markdown)]，章号按字典序即阅读顺序
    元数据  meta：题名、作者（带角色）、版本说明、时代、年份等，缺了可以为空
    标题    不单独给：统一从原文的 # 标题行解析（toc()），来源只有目录树的（如 CBDB 的 sections）由装载器先换成标题行

装载器接口（两个方法，便于多进程：units() 在主进程列清单，load(unit) 在子进程读一部书）：
    snapshot()     语料快照标识，如 book-text@c76c233
    units()        [unit, …]，可 pickle 的轻量描述，按书 id 排序
    load(unit)     → BookRecord
现有两个：guji（book-text 原文＋标题，book-index 元数据，见 guji.py）、jsonl（三部分都在一行 JSON 里，兼容 CBDB，见 jsonl.py）。
"""
from dataclasses import dataclass, field

from ..text import chapter_passages

META_KEYS = ('title', 'authors', 'edition_label', 'script', 'quality', 'period', 'year', 'dynasty')


@dataclass
class BookRecord:
    id: str
    edition: str = 'default'
    chapters: list = field(default_factory=list)     # [(章号, Markdown 文本)]，文本已规范换行（read_chapter）
    meta: dict = field(default_factory=dict)         # META_KEYS 的子集；authors = [{'name':…, 'role':…}]
    source_bytes: int = 0                            # 读入的原始字节数（统计用，不知道就 0）


def heading_level(raw):
    """段是标题段（# 开头的一行）时返回 # 的个数，否则 0。"""
    t = raw.strip()
    if not t.startswith('#'):
        return 0
    return min(len(t) - len(t.lstrip('#')), 6)


def heading_text(raw):
    return raw.strip().lstrip('#').strip()[:60]


def book_passages(rec):
    """一条书记录切段，并解析标题树。返回 (passages, toc)：
    passages：[(章号, 段序号, start, label, raw, hlev, toc 下标)]，按章号、段序号；
    toc：[(章号, 段序号, 级别, 上级 toc 下标或 None, 标题)]。

    标题树：每章一个第 0 级节点（标题取该章第一段若是标题段的文字，否则章号；那个标题段就归这个节点，不另立节点），
    其下按 # 个数分级，上级是同章里前面最近的、级别更小的节点。每段归到覆盖它的最深节点。"""
    out, toc = [], []
    for ch, md in rec.chapters:
        ps = chapter_passages(md)
        if not ps:
            continue
        first_h = heading_level(ps[0][4])
        root = len(toc)
        toc.append((ch, 0, 0, None, heading_text(ps[0][4]) if first_h else ch))
        stack = [(0, root)]            # (级别, 下标)
        cur = root
        for seq, s, _e, label, raw in ps:
            h = heading_level(raw)
            if h and not (seq == 0 and first_h):
                while stack[-1][0] >= h:
                    stack.pop()
                cur = len(toc)
                toc.append((ch, seq, h, stack[-1][1], heading_text(raw)))
                stack.append((h, cur))
            out.append((ch, seq, s, label or None, raw, h, cur))
    return out, toc


def toc_path(toc, i):
    """toc 下标 → 从章到该节点的标题链。"""
    path = []
    while i is not None:
        path.append(toc[i][4])
        i = toc[i][3]
    return path[::-1]


def open_loader(kind, **kw):
    if kind == 'guji':
        from .guji import GujiLoader
        return GujiLoader(**kw)
    if kind == 'jsonl':
        from .jsonl import JsonlLoader
        return JsonlLoader(**kw)
    raise ValueError(f'不认识的装载器 {kind!r}（可用 guji、jsonl）')


def corpus_dict(loader, books=None):
    """装成 NaiveIndex 的语料格式 {书id: {版本: {章号: Markdown}}}（测试、对拍用，全读进内存）。"""
    out = {}
    for u in loader.units():
        if books and u[0] not in books:      # 两个装载器的 unit 第一项都是书 id
            continue
        rec = loader.load(u)
        if rec.chapters:
            out.setdefault(rec.id, {})[rec.edition] = dict(rec.chapters)
    return out


__all__ = ['BookRecord', 'META_KEYS', 'heading_level', 'heading_text', 'book_passages', 'toc_path', 'open_loader',
           'corpus_dict']
