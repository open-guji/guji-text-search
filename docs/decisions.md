# 决定记录

按时间倒序，一条一行，写清谁定的。

- **2026-12-11 sheldon（「然后就开始实现 先装载器，再块 6」）**：全文索引带上基本书目（题名、作者、版本、朝代／年），用于筛选与结果展示；更复杂、更智能的元数据搜索另有接口（修正 11-26「全文与元数据完全分开」：全文只带基本书目）。装载器分原文、书目、标题三部分：我们分别来自 book-text、book-index、book-text 的 `#` 行解析，CBDB 三样都在 jsonl 里，各写一个装载器。先做装载器，再做块 6（书名与章节检索、标题路径）。设计见 Claude Doc「块 6 书名章节检索详细设计，与换文本建索引」。
- **2026-12-11 sheldon（分包与发版）**：仓内分四个包：spec（api＋dataset＋benchmark，目录不合并，仓根一个 pyproject，README 写清范围）、manticore 引擎、compat、mcp，版本各自独立；spec 版本重置为 0.1.0（等同旧 0.10.0）；仿 open-guji-cv：`dev` 为默认分支，发版 PR dev→main（merge commit），tag 为 `<包名>-vX.Y.Z` 打在 main 合并提交上，经 ai-team 中转站（Ops 已放宽规则）。基线 tag：spec-v0.1.0、manticore-v0.8.0、compat-v0.2.0、mcp-v0.1.2。详见 `docs/packaging-and-release.md`。
- **2026-12-11 sheldon（选「开工块 1–5，块 6 暂缓」）**：吸收 CBDB 全文搜索 API（cbdb-project/fulltext-search-api）的功能并做接口兼容，计划见 Claude Doc「吸收 CBDB 全文搜索 API：功能补齐与接口兼容计划」。块 1 查询语法（规范 0.4.0：空白 AND、引号短语、`-` 排除，新套件 S8）；块 2 period/year 筛选与 `sort=order`；块 3 分层限流；块 4 S6 并发与冷查询；块 5 CBDB 兼容端点与 `guji` 数据源。书名／章节检索（块 6）暂缓。文本模型（段、跳过标点、charmap 归一）不向 CBDB 靠拢。
- **2026-12-09 sheldon（「都同意」）**：S7 找原典做种子集：手写 41 句经典名句，按书评分（原典排第几，MRR@10、R@1），原典用 book-index 书名表里同名整理本；只出数字、不参与等级；C3Bench 仍不用。题目与评分见 `dataset/suites/S7-source/README.md`。
- **2026-12-09 sheldon（「做」）**：金标测试集扩充：S1 257→267、S2 39→49 组、S3 12→30 条（新增 6 句名句）、S4 10→20 条（随机抽含异体字的原文片段，同步进 S1）；全库真值按 book-text@c76c233 与 charmap@66e5a872 重生，旧题真值不变。S2 待定组 G21（著／着）仍待产品决定。引擎对新题的对拍待下次全库重跑。
- **2026-12-09 sheldon**：线上 504 查不清根因，补日志：引擎 0.1.6 加启动／退出日志（`ft_life`）与 `/v1/health` 的 `last_24h`；抽检对 504 重试并分别记录；网站代理对上游失败写结构化日志（不含查询词）。三项各开 PR，自己合并。
- **2026-12-07（Web 自定）**：exact／near 复核超了预算先回 timeout，但后台继续算完（引擎 0.1.4，`--finish` 默认 60 秒）并缓存 128 句；同一句正在算时不重复算。起因：上海搜索机（2 核）近似「學而習之」候选 1.9 万段、逐段读段库约 8 秒，超 7 秒预算；网站代理遇 504 会自动重试一次，第二次就能拿到。线上 `--budget 7`。
- **2026-12-06 sheldon 授权自定**：归一表换成 **charmap@66e5a872**：拆开 64 个音义不同却被合并的字（光水、子只、大写数字等），偏旁改归本字；繁简一对多仍照 OpenCC 合并。依据与逐条理由见 `api/normalization/review/README.md`、`api/normalization/revisions/2026-12-06.tsv`。
- **2026-12-06 sheldon**：Manticore 全文搜索上线网站；网页搜索界面另行设计。
- **2026-12-06 sheldon**：引擎用 **Manticore**，不再用 Tantivy。网站仓 `kaiyuanguji-web/fulltext/`（Tantivy 版）不再发展，等本仓 Manticore 引擎接上网站后删除。
- **2026-12-06 sheldon**：新建本仓 `open-guji/guji-text-search`，接口、评测数据、跑分、引擎实现、MCP 五部分独立分开。
- **2026-12-06（默认，未有异议）**：稳定段落 id 用 `guji:<书id>.<版本>:<章>.<段>`；C3Bench 许可暂不去问，S7 最后做。
- **2026-11-26 sheldon**：全文搜索与元数据搜索分成两套接口和评测集，先只做全文。设计和研究都在云端做。
