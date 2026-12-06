# api：接口规范

规范性内容，别的部分都照这里。**本目录不放任何引擎代码。**

```
spec.md                  规范正文：概念、三种模式语义、search / fetch / list / capabilities、错误、一致性等级 L0–L3
openapi.yaml             HTTP 绑定（GET /v1/search、/v1/fetch、/v1/list、/v1/capabilities）
schema/                  JSON Schema：search-request、search-response、fetch-response、capabilities、error
normalization/           归一表（charmap.json）及其来源、版本；plain 模式的语义由它决定
reference/               参考实现（纯 Python、无第三方依赖）：normalize()、near 判定、id 解析；只为说清语义，给 dataset 生成真值用
examples/                请求与响应样例，CI 用 schema 校验
CHANGELOG.md
```

- 版本：`spec.version` 用语义化版本。加可选字段升 minor；改语义或删字段升 major。
- 归一表一改就是新版本（`normalizer` 回显它的哈希），所有引擎须全量重建，`dataset/` 须重生真值。
- 起点：[综合设计 v0.2](../docs/design-v0.2.md) 第二部分。
