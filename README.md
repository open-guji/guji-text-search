# guji-text-search：古籍正文全文搜索

在一个固定的古籍语料里找「一句话出现在哪些书、哪一段」。只管**正文全文**；书名、作者、朝代等元数据搜索另立一套，不在本仓。

本仓是一个仓、四个发版包。目录不合并，但**版本按包算**：

| 包 | 目录 | 是什么 | 版本与 tag |
|---|---|---|---|
| **spec** | [`api/`](api/)、[`dataset/`](dataset/)、[`benchmark/`](benchmark/) | 接口规范（请求、响应、错误的 JSON Schema，HTTP 绑定，三种查询模式，归一表）＋参考实现；评测数据（语料快照说明、各套件的查询与真值、生成真值的程序）；跑分程序（对任意一个实现了接口的网址跑全部套件，出报告）。三者一起发版、共用一个版本号 | `spec-vX.Y.Z` |
| **manticore** | [`engines/manticore/`](engines/manticore/) | 具体算法的实现，一个引擎一个包；以后加引擎就是 `engines/<名>/` 一个新包，tag 前缀 `<名>-v` | `manticore-vX.Y.Z` |
| **compat** | [`compat/`](compat/) | CBDB 全文搜索 API 兼容层：CBDB 形状的端点，以及 CBDB 网关里的 `guji` 数据源 | `compat-vX.Y.Z` |
| **mcp** | [`mcp/`](mcp/) | MCP 服务（`search`、`fetch`），把任意一个实现接口的网址暴露给大模型 | `mcp-vX.Y.Z` |

**spec 的范围**：凡是「不同实现之间要共同遵守、或用来比较实现」的东西都归 spec：接口、归一表、参考实现、评测集、跑分程序。**引擎、compat、mcp 都不属于 spec**：它们各自升版，引擎和 compat 在 `pyproject.toml` 里写依赖的 spec 区间（如 `guji-search-spec>=0.1,<0.2`），mcp 只走 HTTP、不依赖 spec 的代码。

## 依赖规则

```
            api/
   ┌─────┬────┴────┬──────┐
dataset/ benchmark/ engines/* mcp/ compat/
```

- 只许依赖 `api/`。`benchmark/` 读 `dataset/` 的**文件**，不 import 它的代码。
- `benchmark/`、`mcp/`、`compat/` 与引擎之间只走 HTTP，不 import 任何引擎代码；换引擎不改它们一行。
- 一个引擎不 import 另一个引擎。
- 改接口先改 `api/`（带版本号和变更记录），再改其他部分。

## 版本与发布

- 四个包各自独立版本（spec 的 `X.Y` 就是接口版本，响应里的 `spec` 字段回它）。
- 日常开发在 `dev`，PR 都投 `dev`；发版时开 `dev → main` 的发版 PR（merge commit），在 main 的合并提交上打各包的 annotated tag，如 `spec-v0.1.0`、`manticore-v0.4.1`、`compat-v0.1.0`、`mcp-v0.1.0`。
- 每份跑分报告都回显 spec 版本、语料快照号和机器配置，保证能复现。
- 完整规矩（版本号、兼容声明、tag、CI、发版步骤）：[`docs/packaging-and-release.md`](docs/packaging-and-release.md)。

## 许可

代码 Apache-2.0（见 [LICENSE](LICENSE)）。`dataset/` 里的数据按 [`dataset/README.md`](dataset/README.md) 写明的许可。

## 文档

- [综合设计 v0.2](docs/design-v0.2.md)：和 Google、ctext、CTS/DTS 的关系，接口与评测集的完整设计（写于 2026-11-26，引擎选型此后改为 Manticore，见 [决定记录](docs/decisions.md)）。
