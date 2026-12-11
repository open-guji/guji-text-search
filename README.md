# guji-text-search：古籍正文全文搜索

在一个固定的古籍语料里找「一句话出现在哪些书、哪一段」。只管**正文全文**；书名、作者、朝代等元数据搜索另立一套，不在本仓。

本仓分五个部分，**彼此独立**：各有自己的目录、依赖、测试和版本号，只通过 `api/` 定的接口和数据格式相连。

| 目录 | 是什么 | 依赖 |
|---|---|---|
| [`api/`](api/) | 接口规范：请求、响应、错误的 JSON Schema，HTTP 绑定，三种查询模式的语义，归一表 | 无 |
| [`dataset/`](dataset/) | 评测数据：语料快照说明、各套件的查询与真值、生成真值的穷举程序 | `api/`（归一表、id 格式） |
| [`benchmark/`](benchmark/) | 跑分程序：对任意一个实现了接口的网址跑全部套件，出报告 | `api/`、读 `dataset/` 的文件；只走 HTTP |
| [`engines/`](engines/) | 具体算法的实现，一个引擎一个子目录；现在只有 [`manticore/`](engines/manticore/) | `api/` |
| [`mcp/`](mcp/) | MCP 服务（`search`、`fetch`），把任意一个实现接口的网址暴露给大模型 | `api/`；只走 HTTP |
| [`compat/`](compat/) | CBDB 全文搜索 API 兼容层：CBDB 形状的端点，以及 CBDB 网关里的 `guji` 数据源 | `api/`；只走 HTTP |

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

各部分单独打标签：`api-v0.3.0`、`dataset-2026.12`、`engine-manticore-v0.1.0`、`mcp-v0.1.0`。
每份跑分报告都回显这几个版本，加语料快照和机器配置，保证能复现。

## 许可

代码 Apache-2.0（见 [LICENSE](LICENSE)）。`dataset/` 里的数据按 [`dataset/README.md`](dataset/README.md) 写明的许可。

## 文档

- [综合设计 v0.2](docs/design-v0.2.md)：和 Google、ctext、CTS/DTS 的关系，接口与评测集的完整设计（写于 2026-11-26，引擎选型此后改为 Manticore，见 [决定记录](docs/decisions.md)）。
