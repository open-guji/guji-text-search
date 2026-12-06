# mcp：MCP 服务

把任意一个实现了 `api/` 的网址暴露成 MCP 工具，给大模型用。只走 HTTP，不 import 引擎代码。

工具（只读）：
- `search(query, mode?, books?, limit?)`：返回结果列表，每条有 `id`、标题、片段、`url`。书名由本层查网站的元数据接口拼上，全文接口本身不出书名。
- `fetch(id)`：返回该段原文与上下文，带 `url` 便于引用。
- `capabilities()`：可选。

```
server.py                MCP 服务（Python mcp SDK），配置 GUJI_SEARCH_URL 指向某个引擎
tools.md                 给模型看的工具说明：何时用 near、出错时怎么改写查询
tests/                   用假 HTTP 服务做的单测
```

约定照 OpenAI 深度研究对 MCP 的 search＋fetch 形状，结构化结果放 `structuredContent`。
