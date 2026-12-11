"""书的元数据：时代与成书年，给 search 的 period／year_from／year_to 筛选用（规范 §4.6，0.5.0 起）。

元数据不在语料快照里，来自 open-guji/book-index，另有版本（如 book-index@bb42b20502a），响应的 versions.bookmeta 回显。
文件格式（引擎目录里的 book_meta.json）：
    {"source": "book-index@…", "periods": [PERIODS…], "books": {书id: [时代序号或 null, 作者年或 null]}}
时代取 Work 的 period（12 值时代轴，成书时代）；作者年取第一个有生卒年的责任者（卒年，否则生年+30，否则活动年）。
"""
PERIODS = ['pre-qin', 'qin-han', 'three-kingdoms', 'jin', 'nanbeichao', 'sui-tang', 'five-dynasties',
           'song', 'liao-jin-yuan', 'ming', 'qing', 'modern']
PERIOD_IDX = {p: i for i, p in enumerate(PERIODS)}
PERIOD_YEAR = [-400, 0, 250, 320, 500, 750, 950, 1100, 1250, 1500, 1750, 1930]   # 与 PERIODS 对应的中值年
YEAR_MIN, YEAR_MAX = -3000, 2100
PERIOD_ZH = ['先秦', '秦漢', '三國', '晉', '南北朝', '隋唐', '五代', '宋', '遼金元', '明', '清', '民國']   # 显示名，与 PERIODS 对应

# 朝代名 → 时代键（装载器读外部数据、CBDB 兼容层换算 period 用）
DYNASTY = {
    '先秦': 'pre-qin', '春秋': 'pre-qin', '戰國': 'pre-qin', '战国': 'pre-qin', '周': 'pre-qin',
    '秦': 'qin-han', '漢': 'qin-han', '汉': 'qin-han', '西漢': 'qin-han', '东汉': 'qin-han', '東漢': 'qin-han',
    '西汉': 'qin-han', '秦漢': 'qin-han', '秦汉': 'qin-han',
    '三國': 'three-kingdoms', '三国': 'three-kingdoms', '魏': 'three-kingdoms', '蜀': 'three-kingdoms', '吳': 'three-kingdoms',
    '晉': 'jin', '晋': 'jin', '西晉': 'jin', '東晉': 'jin', '西晋': 'jin', '东晋': 'jin',
    '南北朝': 'nanbeichao', '南朝': 'nanbeichao', '北朝': 'nanbeichao',
    '隋': 'sui-tang', '唐': 'sui-tang', '隋唐': 'sui-tang',
    '五代': 'five-dynasties', '五代十國': 'five-dynasties', '五代十国': 'five-dynasties',
    '宋': 'song', '北宋': 'song', '南宋': 'song',
    '遼': 'liao-jin-yuan', '辽': 'liao-jin-yuan', '金': 'liao-jin-yuan', '元': 'liao-jin-yuan', '遼金元': 'liao-jin-yuan',
    '辽金元': 'liao-jin-yuan',
    '明': 'ming', '清': 'qing', '民國': 'modern', '民国': 'modern', '近代': 'modern', '現代': 'modern', '现代': 'modern',
}


def period_key(v):
    """朝代名或时代键 → 时代键；认不出返回 None。"""
    v = (v or '').strip()
    if v in PERIOD_IDX:
        return v
    return DYNASTY.get(v)


def book_year(entry):
    """一部书的成书年：作者年；没有就取时代中值；都没有为 None（年代筛选时不命中）。"""
    p, y = entry if entry else (None, None)
    if y is not None:
        return y
    return PERIOD_YEAR[p] if p is not None else None


def parse_filters(params, bad):
    """从请求参数取 period（逗号分隔的时代键）、year_from、year_to；不合法时调用 bad(消息) 抛错。
    返回 dict（只含给了的键），没给任何筛选时为 {}。"""
    out = {}
    per = params.get('period')
    if per:
        ps = [p for p in (per if isinstance(per, list) else str(per).split(',')) if p]
        unknown = [p for p in ps if p not in PERIOD_IDX]
        if unknown:
            bad(f'period 只能是 {",".join(PERIODS)} 中的值，逗号分隔')
        out['period'] = sorted({PERIOD_IDX[p] for p in ps})
    for k in ('year_from', 'year_to'):
        v = params.get(k)
        if v is None or v == '':
            continue
        try:
            v = int(v)
        except (TypeError, ValueError):
            bad(f'{k} 必须是整数（公元前用负数）')
        if not YEAR_MIN <= v <= YEAR_MAX:
            bad(f'{k} 须在 {YEAR_MIN}–{YEAR_MAX} 之间')
        out[k] = v
    if 'year_from' in out and 'year_to' in out and out['year_from'] > out['year_to']:
        bad('year_from 不能大于 year_to')
    return out


def book_passes(entry, f):
    """这部书是否通过筛选。entry 为 [时代序号, 作者年]，书不在元数据里时为 None。"""
    if 'period' in f:
        if not entry or entry[0] is None or entry[0] not in f['period']:
            return False
    if 'year_from' in f or 'year_to' in f:
        y = book_year(entry)
        if y is None:
            return False
        if 'year_from' in f and y < f['year_from']:
            return False
        if 'year_to' in f and y > f['year_to']:
            return False
    return True


def echo(f):
    """响应 query 里回显的筛选（时代用键名）。"""
    out = {}
    if 'period' in f:
        out['period'] = [PERIODS[i] for i in f['period']]
    for k in ('year_from', 'year_to'):
        if k in f:
            out[k] = f[k]
    return out
