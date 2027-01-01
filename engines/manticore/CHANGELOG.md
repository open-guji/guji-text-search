# manticore 引擎变更记录

包 `guji-manticore`，tag `manticore-vX.Y.Z`。规矩见 `docs/packaging-and-release.md`。每条写明档位；**需要重建索引的版本单写「需重建索引」**，Deploy 靠它决定要不要停机重建。

## [未发版]

- 建库装载器（随 spec 包的 guji 装载器）支持 book-text 新格式的册（char＋punct，无 .md），见 api/CHANGELOG.md。**需重建索引**才会收进这批册（约 7.2 万段，11 本书）。

## 0.8.3（2026-12-31）

- PATCH：修句柄泄漏。HTTP 服务每个请求一个线程，每线程各开一个 sqlite 只读连接却不关，连接随线程累积，12-31 线上运行 8 天后句柄到 1024 上限，/api/fulltext 全部 503。现在每个请求结束（`_run` 的 finally）调 `Store.close_local()` 关掉本线程的连接（Deploy 836d10f）；补测试 `test_store_close.py`。不需重建索引。

## 0.8.2（2026-12-23）

- PATCH：跟随 spec 0.1.1 的归一表 charmap@b147830c（新增 8 对殿本异体：𤰞卑 𡌨埤 𢚩急 𣗳树 𥨥窜 𡨚冤 𠮓变 𫎇蒙），响应里的 `spec` 回 0.1.1。**需重建索引**：归一表变了，旧索引里这 8 个字仍是原字形，要换新表整库重建才能互搜；代码本身无其他改动。

## 0.8.1（2026-12-12）

- PATCH：`build store`／`build all` 带书目（`--book-index` 或 jsonl 里的 period／year）时同时写 `DATA/book_meta.json`。0.8.0 及以前要另跑 `python -m guji_manticore.bookmeta`，12-12 上海机重建时漏了这步，period／year 筛选与原典排序静默关闭。不需重建索引；已有的数据目录照旧可用。

## 回填（2026-12-11，据 git 提交标题整理，细节以对应提交为准；除 0.7.0 外是否需重建索引未逐条核对）

- **0.8.0**：`list` 带书目（兼容 spec 0.10.0）。
- **0.7.0**：标题树（`path`、`target=headings`、`section`），索引加 `hlev`／`period`／`year`。**需重建索引**。
- **0.6.0**：书目进全文接口（author／title 筛选、`catalog`、`books`）。
- **0.5.0**：标识命名空间与书 id 放宽，可换文本建库。
- **0.4.2**：接入装载器（原文、书目、标题；`guji` 与 `jsonl` 两种）。
- **0.4.1**：（提交里未单列，随 #29 的 S6 压测改动）。
- **0.4.0**：分层限流与 `/v1/limits`。
- **0.3.0**：书目筛选 `period`／`year`，`sort=order`。
- **0.2.0**：查询语法：多短语 AND、引号短语、`-` 排除。
- **0.1.8**：默认排序给原典加分，去掉 `rank` 参数。
- **0.1.7**：找原典排序（年代打分改进、`book_meta`）。
- **0.1.6**：启动／退出日志（`ft_life`），`/v1/health` 增加过去 24 小时 5xx 分钟回溯。
- **0.1.4**：复核超预算后台算完并缓存；`supervise` 入口也传 `GUJI_MONITOR_TOKEN`。
- **0.1.3**：`GUJI_MONITOR_TOKEN` 只读 `/v1/health`。
- **0.1.2**：`/v1/health` 详细自检与近 5 分钟指标（要令牌）；请求摘要日志（不含查询词）、慢查询标记。
- **0.1.1**：访问令牌（`GUJI_SEARCH_TOKEN`）、上海搜索机部署手册。
- **0.1.0**：首个版本：Manticore 引擎实现 api 0.3.1，对拍朴素参考引擎逐字节一致。
