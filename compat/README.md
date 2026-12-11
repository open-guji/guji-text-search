# compat：CBDB 全文搜索 API 兼容层

对照 [cbdb-project/fulltext-search-api](https://github.com/cbdb-project/fulltext-search-api)（MIT）的提交
`85ee2502`。两种用法，都只走 HTTP 调本仓的 `/v1` 服务，判定语义全在上游引擎：

1. **兼容端点**（`guji_cbdb_compat.server`）：CBDB 形状的 `/v1/search`、`/v1/databases`、取书、取页、`/v1/limits`。
   已经在调 CBDB API 的程序改一个网址就能查本仓语料。
2. **CBDB 网关的数据源**（`guji_cbdb_compat.source:GujiSource`）：按 CBDB `docs/ADDING_A_SOURCE.md` 第 3 种方式，
   把本仓服务登记成网关里的远端库 `guji`，和方志等库一起查、按 RRF 合并。

```bash
pip install -e api -e compat
GUJI_SEARCH_URL=http://127.0.0.1:19309 python -m guji_cbdb_compat --port 8792
# 上游引擎有书目（规范 0.8.0）时书名、作者、朝代都从上游来；旧引擎可另给 GUJI_TITLES=titles.json GUJI_BOOKMETA=book_meta.json
curl 'http://127.0.0.1:8792/v1/search?q=舉人%20-知縣&scope=page&period=明'
```

CBDB 网关的 `config.toml`：

```toml
[[sources]]
type      = "guji_cbdb_compat.source:GujiSource"
url       = "http://127.0.0.1:19309"
token_env = "GUJI_SEARCH_TOKEN"     # 令牌放环境变量，不写进配置
# titles、bookmeta 只在上游没有书目时需要
```

## 换算

| CBDB | 本仓 `/v1` | 说明 |
|---|---|---|
| `q`（AND、`"短语"`、`-排除`） | `q`，`mode=plain` | 语法两边相同（spec §3.1）；本仓跳过标点、繁简异体归一，所以结果比 CBDB 宽 |
| `scope=database` | 本层自答 | 库名、标题、别名含全部必含词 |
| `scope=page` | `/v1/search?group=none` | 一条 hit 是一段（不是一页） |
| `scope=book` | `/v1/search` 响应的 `catalog`（0.8.0） | 题名、作者含查询的书，最多 10 部（满 10 部 `total_relation=gte`）；`meta` 有 author、period、year、field、match、edition |
| `scope=section` | `/v1/search?target=headings`（0.9.0） | 一条 hit 是一个标题所领的一节：`id` 是本节首段标识，`meta.start_page`／`end_page` 是「章.段序号」，另有 `level`、`path` |
| 上游不支持 book／section | 省略该组 | 同 CBDB 里不支持某 scope 的远端库；`/v1/databases` 的 `scopes` 按上游实际能力列 |
| `limit`≤50、`offset`，`offset+limit`≤200 | 游标连翻 | 本层按游标翻到窗口为止 |
| `sort=relevance／order` | `sort` 省略／`order` | |
| `period`（朝代名，如 宋、明） | `period`（时代键） | 换算表见 `mapping.DYNASTY`；时代键本身也收 |
| `year_from`、`year_to`、`book` | `year_from`、`year_to`、`books` | |
| hit `id` | 段标识 `<命名空间>:书.版本:章.段`（本库是 `guji`） | 取段时按上游 `capabilities.corpus.namespace` 拼标识 |
| `meta.page_no`、`local_page` | `章.段序号`（字符串） | CBDB 是整数页码；经 CBDB 网关的取页路由只收整数，按段取请用本层端点或 `/v1/fetch` |
| `score` | `1/(名次+1)` | 只表示先后；CBDB 是 bm25 |
| 429／503 错误码 | 原样转 | 限流在上游引擎做（spec §4.7）；本层把读者地址放进 `X-Forwarded-For` 随令牌转给上游，`RateLimit-*` 头原样带回 |

## 测试

```bash
pip install -e 'api[test]' -e 'compat[test]' httpx 'fulltext-search-api @ git+https://github.com/cbdb-project/fulltext-search-api@85ee2502c6c39024e40e85ec2ed28708cbee1f4b'
python -m pytest -q compat
```

`test_compat.py` 对着朴素参考引擎测兼容端点；`test_cbdb_gateway.py` 把 `GujiSource` 登记进真的 CBDB 网关，
和一个本地 jsonl 库一起查（没装 CBDB 网关就跳过）。
