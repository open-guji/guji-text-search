# spec 变更记录

本文件是 spec 包（`api/`＋`dataset/`＋`benchmark/`，包名 `guji-search-spec`）的变更记录。规矩见 `docs/packaging-and-release.md`。

## [未发版]

- PATCH（参考实现装载器，规范不变）：guji 装载器支持 book-text 新格式（`NN.char.json`＋`punct.json`，没有 .md）。这些册原来读出来是空的，进不了全文库：main 36937cf 上 11 本书 376 册（四库总目 99 册、汉书 53 册等），约 7.2 万段。转换见 `loaders/charlayer.py`：按读序取字，标点与分段、标题取自 punct（挂 `u`，旧数据用格位），夹注写 `<右|左>`，没有标点层或没有分段符的册按页分段。章号用册号（`01`）。同一册既有 .md 又有 char 时读 .md，现有书的段号不变。建库需重建索引才会收进这批册。

- PATCH（评测集，无接口变化）：金标真值在 book-text@8269116＋book-index@5b2763c7af9＋charmap@b147830c 上重生（14,435 部书、3,079,623 段，与线上一致）。S7 的 S40、S44–S48 去掉已并掉的旧 id（d59f2prr6xoi、d59f28jcpon4），S9 C17 目标书改为并入后的 d59fy0zwmdxe，C18、C32 去掉已不存在的 d59f9bl1uvpe。真值逐书段数、S7 命中表、S3/S4 段号都随之大变，旧快照 c76c233 的数不再适用。

## 0.1.1（2026-12-23）

- PATCH：归一表 charmap@66e5a872 → **b147830c**（`revisions/2026-12-23.tsv`）：同步 kaiyuanguji-web a079b32 的 8 对殿本异体（𤰞卑 𡌨埤 𢚩急 𣗳树 𥨥窜 𡨚冤 𠮓变 𫎇蒙，经 ZM 核过，代表字不变）。在 book-text@c76c233 上重生全部真值，S1–S9 真值与 S2 计数均无变化（8 个异体字在该快照的命中不改变各题答案），只有 corpus.json 的 normalizer 字段变。

## 0.1.0（2026-12-11）版本重置
spec 包成立：接口规范、参考实现（`guji_search_ref`）、评测集（`dataset/`）、跑分程序（`guji_bench`）共用一个版本号，一个仓根 `pyproject.toml`。版本号从 0.1.0 重新计起；下面 0.3.0–0.10.0 是重置前 api 的版本号，其中 0.10.0 的内容就是这一版的起点。`guji-bench` 重置前最后是 0.1.1，不再单独编号。响应里的 `spec` 字段现回 `0.1.0`。

---

# 重置前的历史（api 版本号）

## 0.10.0（2026-12-11）
`list` 响应带 `book`（书目，引擎有书目时）。`catalog` 的排除短语改为题名、作者都不许出现。

## 0.9.0（2026-12-11）
标题树（`spec.md` §4.9）：hit 与 fetch 的 `path`，`target=headings` 与 `section`，`capabilities.targets`。参考实现 `NaiveIndex` 切段改走 `loaders.book_passages`（段不变）；Schema `defs.path`；样例 `search-headings`；测试 `test_headings.py`。

## 0.8.0（2026-12-11）
书目（`spec.md` §4.8）：`author`、`title` 筛选，响应 `catalog`、`books`，`capabilities.catalog`。参考实现新增 `catalog.py`（`Catalog`），`NaiveIndex(bookinfo=…)`；Schema 新增 `defs.bookinfo`；样例 `search-catalog`、`search-author`，测试用书目 `tests/fixtures/bookinfo.json`。

## 0.7.0（2026-12-11）
命名空间与书 id 放宽（`spec.md` §1.1、§2）：标识前缀由语料定（`guji` 语料不变），书 id 为 `[A-Za-z0-9_-]{1,64}`；`capabilities.corpus.namespace`。参考实现 `Ref.ns`、`format_ref(ns=…)`、`NaiveIndex(namespace=…)`，fetch 别的命名空间回 `not_found`；jsonl 装载器命名空间默认取文件名，书 id 不合法时报错；`serve --jsonl`。Schema、样例随之更新。新样例语料 `tests/fixtures/cbdb-demo.jsonl`（CBDB 格式）。

## 0.6.1（2026-12-11）
规范不变（`spec.version` 仍为 0.6.0）。参考实现新增装载器 `guji_search_ref.loaders`：一部书交原文（按章）、书目（`meta`）、标题树（`book_passages` 由 `#` 行解析出 `hlev` 与 `toc`）；`guji` 装载器读 book-text＋book-index，`jsonl` 装载器读一行一部书的 jsonl（含 CBDB `pages`／`sections` 格式）。`serve.load_tree` 与 `dataset/tools/gen_truth.py` 改走 guji 装载器（只读 `default` 版本，与真值一致）。`bookmeta.period_key` 把朝代名映射到时代键。

## 0.6.0（2026-12-11）
限流（`spec.md` §4.7）：429 错误码三个、`RateLimit-*` 响应头、可选 `/v1/limits`。参考实现不限流。

## 0.5.0（2026-12-11）
`sort=order`、书目筛选 `period`／`year_from`／`year_to`（参考实现 `bookmeta.py`，`NaiveIndex(bookmeta=…)`，没有元数据时回 `unsupported`）。Schema 与样例 `examples/search-filter.json`。

## 0.4.0（2026-12-11）
查询语法：多短语 AND、引号短语、`-` 排除（与 CBDB 全文搜索 API 的 `q` 相同）。参考实现新增 `Term`、`split_terms`、`match_streams`；`Query.terms`。含空白的查询语义改变，见 `spec.md` §3.1。新样例 `examples/search-terms.json`。

## 0.3.1（2026-12-06）
书 id 放宽为 8–16 位（语料里有 10 位 id 的书）。

## 0.3.0（2026-12-06）
首个可执行版本：规范正文 `spec.md`、JSON Schema、参考实现 `guji_search_ref`（文本模型、三种模式、稳定标识、朴素参考引擎）、样例与单测。与设计 v0.2 的差别见 `spec.md` 文末。
