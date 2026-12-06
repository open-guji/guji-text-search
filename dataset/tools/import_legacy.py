"""把 2026-10 的评测材料转成本仓套件的查询文件（只跑一次；结果已入库，重跑应无变化）。

来源（dataset/legacy/，原样复制）：
- queries-244.json      网站 fulltext/eval/queries.json：244 条冻结查询（234 fuzzy、10 exact）
- semantic_cases.json   网站 fulltext/eval/semantic_cases.json：same 20 组、edits 4×3 条差一字、found、exact_le_fuzzy
- 另 13 条补充查询      ai-team low-memory-search/bench/truth.py 里写死的 S0–S12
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
    dump(SUITES / 'S1-plain/queries.jsonl', s1)

    s4 = [dict(id=q['id'], q=q['q'], mode='exact', kind=q.get('kind'), source=q.get('source'),
               note=q.get('note') or '') for q in qs if q['mode'] == 'exact']
    dump(SUITES / 'S4-exact/queries.jsonl', s4)

    s3 = []
    for i, c in enumerate(cases['edits']):
        for kind, q in c['variants'].items():
            s3.append(dict(id=f'N{len(s3) + 1:02d}', q=q, mode='near', base=c['base'], kind=kind))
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
    dump(SUITES / 'S2-variants/groups.jsonl', groups)
    print(len(s1), len(s3), len(s4), len(groups))


if __name__ == '__main__':
    main()
