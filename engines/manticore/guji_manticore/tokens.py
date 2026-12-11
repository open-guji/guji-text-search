"""把归一字流编成 Manticore 能原样存的 ASCII token，免得引擎自带的中文分词改变语义。

单字 u+6 位十六进制码点（chars 字段），相邻两字 b+12 位（grams 字段）。
多字查询 = grams 字段上的短语（相邻双字 token 连续出现 ⇔ 连续子串），单字查询 = chars 字段上的词。
"""
_HEX = {}


def _h(c):
    x = _HEX.get(c)
    if x is None:
        x = _HEX[c] = format(ord(c), '06x')
    return x


def chars(s):
    return ' '.join('u' + _h(c) for c in s)


def grams(s):
    hs = [_h(c) for c in s]
    return ' '.join('b' + a + b for a, b in zip(hs, hs[1:]))


def expression(q):
    """归一字流 q 作为连续子串的匹配式。"""
    if not q:
        raise ValueError('空查询')
    if len(q) == 1:
        return '@chars "' + chars(q) + '"'
    return '@grams "' + grams(q) + '"'


def query_expression(query, with_excluded=True):
    """多短语查询（api 0.4.0）：各必含短语 AND，排除短语前加 -。单短语时与 expression 完全相同。

    plain 下各短语都是归一字流上的精确子串条件，所以 AND／NOT 的结果就是精确结果，不用复核。
    exact 召回时 with_excluded=False：排除按原字流比，归一字流上含排除短语的段仍可能命中，不能在倒排里先去掉。
    """
    if query.single:
        return expression(query.terms[0].norm)
    parts = ['(' + expression(t.norm) + ')' for t in query.required]
    if with_excluded:
        parts += ['-(' + expression(t.norm) + ')' for t in query.excluded]
    return ' '.join(parts)


def near_expression(q):
    """差一字的候选式：是 near_regex 语义的超集，必须再用正则复核。

    原串、少一字（删第 i 字），以及多一字／换一字时两侧片段同时出现（左右片段各自连续）。
    """
    clauses = {expression(q)}
    clauses.update(expression(q[:i] + q[i + 1:]) for i in range(len(q)))
    clauses.update('(' + expression(q[:i]) + ' ' + expression(q[i:]) + ')' for i in range(1, len(q)))
    clauses.update('(' + expression(q[:i]) + ' ' + expression(q[i + 1:]) + ')' for i in range(1, len(q) - 1))
    return '(' + ' | '.join('(' + c + ')' for c in sorted(clauses)) + ')'
