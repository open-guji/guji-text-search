# api：接口规范

规范性内容，别的部分都照这里。**本目录不放任何引擎代码。**

```
spec.md                  规范正文：文本模型、稳定标识、三种模式、HTTP 绑定、一致性等级、错误
schema/                  JSON Schema（2020-12）：defs、search-request、search-response、fetch-response、list-response、capabilities、error
normalization/           归一表（charmap.json）及其来源、版本；plain 模式的语义由它决定
reference/guji_search_ref/  参考实现（纯 Python、无第三方依赖），规范的可执行定义：
                         text.py 字流/归一/切段，match.py 三种模式，ids.py 标识，naive.py 朴素参考引擎
examples/                样例请求与响应，由 tools/make_examples.py 用朴素引擎在 tests/fixtures 上生成
tests/                   语义单测、Schema 校验、样例与实现一致
CHANGELOG.md
```

- 版本：`spec.version` 用语义化版本。加可选字段升 minor；改语义或删字段升 major。
- 归一表一改就是新版本（`normalizer` 回显它的哈希），所有引擎须全量重建，`dataset/` 须重生真值。
- 起点：[综合设计 v0.2](../docs/design-v0.2.md) 第二部分。

## 本地跑

```bash
pip install -e '.[test]'      # 在仓根；pyproject.toml 在仓根（spec 包）
python -m pytest -q api/tests
python api/tools/make_examples.py   # 改了实现后重生样例
```

别的部分用参考实现：`pip install -e .`（仓根），然后 `import guji_search_ref`。
