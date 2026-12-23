# mcp：MCP 服务

把任意一个实现了 `api/` 的网址暴露成 MCP 工具，给大模型用。只走 HTTP，不引用引擎代码。依赖 Python MCP SDK 2.x（`MCPServer`）。

| 工具 | 作用 |
|---|---|
| `search(query, mode='plain', books=None, limit=10, cursor=None)` | 平铺返回命中段：`id`、`book_id`、`title`、`label`、`text`（命中处用【】标出）、`url`；另有总段数、总书数、`next_cursor`、`notes`（截断、封顶、near 退化等提示） |
| `fetch(id, context=1)` | 取一段原文与前后文，带上一段、下一段的 id 和阅读页 `url` |

两个工具都是只读（`readOnlyHint`），结构化结果放 `structuredContent`。出错时（查询无可检索字、标识不存在、超时）返回工具错误，消息里带错误码和改法，模型可以据此改写查询。

```bash
pip install -e mcp
GUJI_SEARCH_URL=http://127.0.0.1:19309 python -m guji_search_mcp              # stdio，给 Claude Desktop 等本地客户端
GUJI_SEARCH_URL=http://127.0.0.1:19309 python -m guji_search_mcp --http --port 8791   # streamable HTTP
```

书名先取搜索响应里的 `books` 书目（引擎有书目时，规范 0.8.0 起；线上引擎已有）。可选 `GUJI_TITLES`：书 id → 书名的 JSON（文件或网址），给没有书目的引擎补书名；两者都没有时 `title` 就是书 id。

Claude Desktop 配置示例：
```json
{"mcpServers": {"guji-text-search": {"command": "python", "args": ["-m", "guji_search_mcp"],
  "env": {"GUJI_SEARCH_URL": "http://127.0.0.1:19309"}}}}
```
