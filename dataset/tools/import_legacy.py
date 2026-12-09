"""把 2026-10 的评测材料转成本仓套件的查询文件（只跑一次；结果已入库，重跑应无变化）。

来源（dataset/legacy/，原样复制）：
- queries-244.json      网站 fulltext/eval/queries.json：244 条冻结查询（234 fuzzy、10 exact）
- semantic_cases.json   网站 fulltext/eval/semantic_cases.json：same 20 组、edits 4×3 条差一字、found、exact_le_fuzzy
- 另 13 条补充查询      ai-team low-memory-search/bench/truth.py 里写死的 S0–S12
- 2026-12-09 扩充（见下 NEW_*）：S1／S4 10 条、S3 18 条、S2 10 组，直接写在本文件里，保证重跑结果一致
"""
import json
from pathlib import Path

D = Path(__file__).resolve().parents[1]
LEG = D / 'legacy'
SUITES = D / 'suites'

EXTRA = ['学而时习之', '學而時習之', '淸明', '清明', '道可道非常道', '𠮷', '之', '人', '天',
         '學而時時習之', '學而習之', '學而時學之', '不存在的測試字符串甲乙丙丁']


DIFFER = [('光', '水'), ('子', '只'), ('完', '烟'), ('玄', '滚'), ('寡', '关'), ('砌', '纤')]
# 2026-12-06 归一表审定（charmap@66e5a872）后定下的：(id 名, 两字, 依据, 期望)
DECIDED = [
    ('不同·三叁', '三', '叁', '大写数字在契约帐目里有区分意义；charmap@66e5a872 起不合并', 'differ'),
    ('不同·二贰', '二', '贰', '大写数字在契约帐目里有区分意义；charmap@66e5a872 起不合并', 'differ'),
    ('异体·天靔', '天', '靔', '靔是天的罕用异体；charmap@66e5a872 起归到天', 'same'),
    ('不同·予余', '予', '余', '予（我、给予）与余／餘分用', 'differ'),
    ('不同·象像', '象', '像', '象与像在古文里分用', 'differ'),
    ('不同·豫预', '豫', '预', '豫州、犹豫之豫与預不同', 'differ'),
    ('不同·魏巍', '魏', '巍', '巍与魏不同', 'differ'),
    ('不同·匈胸', '匈', '胸', '匈奴之匈不同于胸', 'differ'),
    ('不同·一壹', '一', '壹', '大写数字不合并', 'differ'),
    ('不同·它他', '它', '他', '它与他不同', 'differ'),
    ('不同·柳柽', '柳', '柽', '柳与柽（檉）不同', 'differ'),
    ('偏旁·金钅', '金', '钅', '偏旁归到本字（charmap@66e5a872 起反过来）', 'same'),
]

# 2026-12-09 扩充。S4 的 id 与 S1 同一串查询的 plain 版对应（test_exact_within_plain）。
NEW_EXACT = ['米顛起來', '星圖春分', '蒼髯縁底', '聴杜鵑餐薇蕨', '皇帝論政事書', '鄭伯克段', '靖初經筵講', '羅或皁或', '開宗明義章', '经纔石砚']
NEW_EXACT_NOTE = 'exact 模式用原字查询（只应命中字形相同处）；12-09 随机抽取含异体／繁体字的原文片段'
# (基句, 少一字, 多一字, 错一字)
NEW_NEAR = [
    ('溫故而知新', '溫故知新', '溫故而後知新', '溫故以知新'),
    ('有朋自遠方來', '有朋遠方來', '有朋自遠方而來', '有朋自遠方至'),
    ('天行健君子以自強不息', '天行健君子自強不息', '天行健君子以自強而不息', '天行健君子以自強不止'),
    ('君子喻於義', '君子喻義', '君子喻於大義', '君子喻於利'),
    ('逝者如斯夫', '逝者如斯', '逝者如是斯夫', '逝者如此夫'),
    ('不義而富且貴', '不義富且貴', '不義而又富且貴', '不義而富且賤'),
]
# (名, 各写法, 期望)
NEW_GROUPS = [
    ('简繁·书籍', ['书籍', '書籍'], 'same'), ('简繁·龙门', ['龙门', '龍門'], 'same'),
    ('简繁·万物', ['万物', '萬物'], 'same'), ('简繁·东汉', ['东汉', '東漢'], 'same'),
    ('简繁·剑气', ['剑气', '劍氣'], 'same'), ('简繁异体·为政', ['为政', '為政', '爲政'], 'same'),
    ('不同·己已', ['己', '已'], 'differ'), ('不同·未末', ['未', '末'], 'differ'),
    ('不同·戊戌', ['戊', '戌'], 'differ'), ('不同·日曰', ['日', '曰'], 'differ'),
]


def dump(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows))


def main():
    qs = json.loads((LEG / 'queries-244.json').read_text())
    cases = json.loads((LEG / 'semantic_cases.json').read_text())

    s1 = [dict(id=q['id'], q=q['q'], mode='plain', kind=q.get('kind'), source=q.get('source'),
               note=q.get('note') or '') for q in qs]
    s1 += [dict(id=f'X{i:02d}', q=q, mode='plain', kind='extra', source='ai-team-bench',
                note='10 月对比实验补充查询') for i, q in enumerate(EXTRA)]
    new_ids = [f'Q{245 + i}' for i in range(len(NEW_EXACT))]
    s1 += [dict(id=i, q=q, mode='plain', kind='variant', source='corpus_extract', note=NEW_EXACT_NOTE)
           for i, q in zip(new_ids, NEW_EXACT)]
    dump(SUITES / 'S1-plain/queries.jsonl', s1)

    s4 = [dict(id=q['id'], q=q['q'], mode='exact', kind=q.get('kind'), source=q.get('source'),
               note=q.get('note') or '') for q in qs if q['mode'] == 'exact']
    s4 += [dict(id=i, q=q, mode='exact', kind='variant', source='corpus_extract', note=NEW_EXACT_NOTE)
           for i, q in zip(new_ids, NEW_EXACT)]
    dump(SUITES / 'S4-exact/queries.jsonl', s4)

    s3 = []
    for i, c in enumerate(cases['edits']):
        for kind, q in c['variants'].items():
            s3.append(dict(id=f'N{len(s3) + 1:02d}', q=q, mode='near', base=c['base'], kind=kind))
    for base, a, m, c in NEW_NEAR:
        for kind, q in (('少一字', a), ('多一字', m), ('错一字', c)):
            s3.append(dict(id=f'N{len(s3) + 1:02d}', q=q, mode='near', base=base, kind=kind))
    dump(SUITES / 'S3-near/queries.jsonl', s3)

    groups = []
    for i, g in enumerate(cases['same']):
        basis = '简繁对应' if g['name'].startswith('简繁') else '异体字' if g['name'].startswith('异体') else '去标点'
        groups.append(dict(id=f'G{i + 1:02d}', name=g['name'], mode='plain', queries=g['queries'],
                           basis=basis, status='ok', expect='same'))
    groups.append(dict(id=f'G{len(groups) + 1:02d}', name='待定·著着', mode='plain', queries=['顯著', '顯着'],
                       basis='古文里「著」「着」义不全同，是否归一属产品决定', status='待定', expect='same'))
    # 必须不同：意义完全不同的字不能归到一起（2026-12-06 查 charmap@61ed28e2 发现被错误合并）
    for a, b in DIFFER:
        groups.append(dict(id=f'G{len(groups) + 1:02d}', name=f'不同·{a}{b}', mode='plain', queries=[a, b],
                           basis='两字音义皆不同，不是繁简或异体', status='ok', expect='differ'))
    for name, a, b, why, expect in DECIDED:
        groups.append(dict(id=f'G{len(groups) + 1:02d}', name=name, mode='plain', queries=[a, b],
                           basis=why, status='ok', expect=expect))
    for name, qs_, expect in NEW_GROUPS:
        groups.append(dict(id=f'G{len(groups) + 1:02d}', name=name, mode='plain', queries=qs_,
                           basis='简繁对应／异体' if expect == 'same' else '形近但音义不同，不应合并', status='ok', expect=expect))
    dump(SUITES / 'S2-variants/groups.jsonl', groups)
    print(len(s1), len(s3), len(s4), len(groups))


if __name__ == '__main__':
    main()
