# 决定记录

按时间倒序，一条一行，写清谁定的。

- **2026-12-06 sheldon**：引擎用 **Manticore**，不再用 Tantivy。网站仓 `kaiyuanguji-web/fulltext/`（Tantivy 版）不再发展，等本仓 Manticore 引擎接上网站后删除。
- **2026-12-06 sheldon**：新建本仓 `open-guji/guji-text-search`，接口、评测数据、跑分、引擎实现、MCP 五部分独立分开。
- **2026-12-06（默认，未有异议）**：稳定段落 id 用 `guji:<书id>.<版本>:<章>.<段>`；C3Bench 许可暂不去问，S7 最后做。
- **2026-11-26 sheldon**：全文搜索与元数据搜索分成两套接口和评测集，先只做全文。设计和研究都在云端做。
