# 决定记录

按时间倒序，一条一行，写清谁定的。

- **2026-12-07（Web 自定）**：exact／near 复核超了预算先回 timeout，但后台继续算完（引擎 0.1.4，`--finish` 默认 60 秒）并缓存 128 句；同一句正在算时不重复算。起因：上海搜索机（2 核）近似「學而習之」候选 1.9 万段、逐段读段库约 8 秒，超 7 秒预算；网站代理遇 504 会自动重试一次，第二次就能拿到。线上 `--budget 7`。
- **2026-12-06 sheldon 授权自定**：归一表换成 **charmap@66e5a872**：拆开 64 个音义不同却被合并的字（光水、子只、大写数字等），偏旁改归本字；繁简一对多仍照 OpenCC 合并。依据与逐条理由见 `api/normalization/review/README.md`、`api/normalization/revisions/2026-12-06.tsv`。
- **2026-12-06 sheldon**：Manticore 全文搜索上线网站；网页搜索界面另行设计。
- **2026-12-06 sheldon**：引擎用 **Manticore**，不再用 Tantivy。网站仓 `kaiyuanguji-web/fulltext/`（Tantivy 版）不再发展，等本仓 Manticore 引擎接上网站后删除。
- **2026-12-06 sheldon**：新建本仓 `open-guji/guji-text-search`，接口、评测数据、跑分、引擎实现、MCP 五部分独立分开。
- **2026-12-06（默认，未有异议）**：稳定段落 id 用 `guji:<书id>.<版本>:<章>.<段>`；C3Bench 许可暂不去问，S7 最后做。
- **2026-11-26 sheldon**：全文搜索与元数据搜索分成两套接口和评测集，先只做全文。设计和研究都在云端做。
