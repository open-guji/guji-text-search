# 古籍正文全文搜索接口规范

版本 **0.1.0**（2026-12-11，草案）。**版本号于 2026-12-11 重置**：重置前的 0.1.0–0.10.0 是历史版本，等同于现在的 0.1.0；正文括号里「0.x.0 起」的标注与文末「变更」里 0.2.0–0.10.0 的小节用的都是重置前的版本号，从 0.1.0 起往后的版本才是新计的。上承[综合设计 v0.2](../docs/design-v0.2.md) 第二部分；与 v0.2 的差别见文末「变更」。
「必须」「应当」「可以」按 RFC 2119 的 MUST / SHOULD / MAY 理解。

本规范只管**正文全文**。全文接口带上本语料各书的基本书目（题名、作者、版本、时代，§4.8，0.8.0 起），用于筛选与显示出处；更复杂的元数据搜索（覆盖没有全文的书、按书目字段检索）另有接口，不在这里。

语义的唯一准绳是参考实现 [`reference/guji_search_ref`](reference/guji_search_ref/)（纯 Python）。下文与参考实现不一致时，以参考实现为准并改正本文。

---

## 1. 文本模型

### 1.1 语料
语料是一份固定快照（如 `book-text@c76c233`），有一个**命名空间**（标识前缀，小写字母开头，小写字母数字与 `-`，至多 32 个；本库语料是 `guji`，换别的文本建库时另起，如 `cbdb-demo`，0.7.0）。每部书有一个书 id（字母数字与 `_`、`-`，1–64 个，大小写有别；本库的书是小写字母数字 8–16 位），每部书有若干**版本**（`default` 为默认版本），每个版本有若干**章**（一章一个 Markdown 文件，章号即文件名去掉 `.md`，如 `001`）。

章文件按 UTF-8 读入，`\r\n`、`\r` 统一成 `\n`（`read_chapter`）。之后所有偏移都基于这个规范化后的文本。

### 1.2 可检索字流
一段文字逐字扫描，得到等长的三列：原字流、归一字流、偏移（`stream`）。
- **汉字**（基本区、扩展 A 至 H、兼容区）、`□`、`〇`：进字流；原字流保留原字，归一字流取归一表映射。
- **ASCII 字母数字**：进字流，两列都转小写。
- **组字式、阙文**（如 `:zi[…]`、`[[…]]`、`[亻*尔]`、`{…}`、`[4E00]`，正则见参考实现 `ZI`）：整体算一个字元，两列都记作占位符 `〓`。占位符不与任何查询字相等，近似匹配的通配也不匹配它。
- **其余一律跳过**：标点、空白、Markdown 符号、注音符号等。所以「學而，時習之」与「學而時習之」在字流上相同。

### 1.3 归一表
[`normalization/charmap.json`](normalization/charmap.json)：一字对一字的映射，把繁体、异体统一到一个检索字形。版本标识为 `charmap@<文件 SHA-256 前 8 位>`。
归一表一变就是新版本：引擎必须全量重建，`dataset/` 必须重生真值。

### 1.4 切段
一章切成若干**段**，段是检索、计数和定位的最小单位（`chapter_passages`）：
- 按行凑段，凑到约 600 个可检索字就断；
- 标题行（`#` 开头）单独成段，并成为后续段的 `label`（取前 60 字）；
- 单行超过 1200 字，在「。！？；」处切，仍超长的部分按 1200 字硬切；
- 可检索字数为 0 的段丢弃；剩下的从 0 起连续编号，即**段序号**。

### 1.5 偏移
所有偏移都是该段原文（`raw`，即章文本按段起止切出的子串）里的 **Unicode 码点下标**，从 0 起，右开区间。
JavaScript 字符串里扩展区汉字（如 `𠮷`）占两个单位，调用方须自行换算。

---

## 2. 稳定标识

```
<命名空间>:<书id>.<版本>                     一部书的一个版本
<命名空间>:<书id>.<版本>:<章>                一章
<命名空间>:<书id>.<版本>:<章>.<段序号>        一段
<命名空间>:<书id>.<版本>:<章>.<段序号>@<引文>[<第几次>]   段内一处命中
```
例：`guji:d59df01avcw0.default:001.3@學而時習之[1]`；别的语料如 `cbdb-demo:lunyu.default:0001.0`。语法见 [`schema/defs.json`](schema/defs.json) 的 `ref`，解析见参考实现 `parse_ref`。

- 命名空间由引擎声明（`capabilities.corpus.namespace`，没有这一项按 `guji`）；`fetch` 收到别的命名空间的标识回 `not_found`。
- 版本、章号只许字母数字、`_`、`-`。
- **引文**取命中范围内的原字流（只含可检索字、不含标点）；**第几次**是这串字在该段原字流里第几次出现（从 1 数，重叠也算）。文本改了标点或别处的字，偏移会错，引文大多仍能找回（同 W3C TextQuoteSelector 的思路）。
- 同一快照内标识不变。换快照后，未改动的章内标识不变；改动过的章可能重新切段，所以须以引文为准重新定位。

---

## 3. 查询模式

### 3.1 查询语法（0.4.0 起）
查询串先按语法拆成若干**短语**（`split_terms`），再各自过 §1.2 得到原字流与归一字流：
- 空白（含全角空格）分隔的各段都必须出现（AND）。
- `"…"` 或 `“…”` 括起来的是一个短语，里面的空白忽略（引号没闭合时到串尾）。
- 段首的 `-` 表示**排除**：含该短语的段不算命中；段首 `+` 与不写相同。词中的 `-` 是普通标点，被 §1.2 跳过。
- 没有可检索字的段（如单独的标点、单独的 `-`）忽略；同一短语重复只算一次；必含的排在前，排除的排在后，各自保持书写顺序。
- 至少要有一个必含短语；短语（含排除）最多 **8** 个；`near` 只接受一个短语。违反任一条报 `bad_query`。含组字式占位的报 `bad_query`。每个短语超过 **64 个字元**截断，`truncated=true`。
- 响应里的 `normalized` 是各短语的归一字流以空格连接、排除的前加 `-`。只有一个短语时与 0.3 完全相同。

语法与 [CBDB 全文搜索 API](https://github.com/cbdb-project/fulltext-search-api) 的 `q` 相同（AND、引号短语、`-` 排除），只是短语按 §1.2 跳过标点，而不是被标点打断。

**与 0.3 不兼容之处**：0.3 里 `學而 時習之` 是一个短语（空白被跳过），0.4 里是两个短语 AND。要一个短语就不写空格或加引号。

### 3.2 三种模式

| 模式 | 一段算命中，当且仅当 | 备注 |
|---|---|---|
| `plain`（默认） | 每个必含短语的归一字流都是该段归一字流的连续子串，且每个排除短语都不是 | 繁简、异体在这一步统一 |
| `exact` | 同上，但比的是**原字流** | 不做归一，只认原字形（大小写仍不分）；必有 exact ⊆ plain（排除也按原字流比，所以 `exact` 下 `-學而` 不排除含「学而」的段） |
| `near` | 该段归一字流里有一个连续子串，与查询归一字流的编辑距离 ≤ 1（多一字、少一字、换一字） | 只接受一个短语；查询不足 **4** 个字元时等同 `plain`，并在 `diagnostics` 里注明；必有 plain ⊆ near |

总数一律按**段**计：一段里出现多次只算一段。命中位置（`matches`）列出该段里的每一处：`plain`、`exact` 逐位置找（允许重叠；多短语时列出每个必含短语的全部位置，按起点排序，排除的短语没有位置），`near` 从左到右取不重叠的最左匹配（`find_spans`）。

---

## 4. HTTP 绑定

只读，`GET`，返回 `application/json; charset=utf-8`。`/v1/search` 另可 `POST` 同样的参数（JSON 体），用于 `books` 很长时。

| 路径 | 作用 | 响应 Schema |
|---|---|---|
| `GET /v1/search` | 搜索 | [`search-response`](schema/search-response.json) |
| `GET /v1/fetch` | 按标识取原文 | [`fetch-response`](schema/fetch-response.json) |
| `GET /v1/list` | 列一部书的章 | [`list-response`](schema/list-response.json) |
| `GET /v1/capabilities` | 能力与版本 | [`capabilities`](schema/capabilities.json) |

出错时返回 [`error`](schema/error.json)，HTTP 状态见 §8。

### 4.1 `search` 参数（[`search-request`](schema/search-request.json)）
| 参数 | 默认 | 说明 |
|---|---|---|
| `q` | 必填 | 原样查询串 |
| `mode` | `plain` | `plain` / `exact` / `near` |
| `books` | 全部 | 书 id，逗号分隔，最多 5000 个；只在这些书里搜 |
| `group` | `book` | `book` 按书分组；`none` 平铺 |
| `limit` | 10 | 1–50。分组时是每页书数，平铺时是每页段数 |
| `per_book` | 3 | 1–20，分组时每书最多带几段 |
| `cursor` | — | 上一页响应的 `next_cursor`，原样传回；不透明，不得解析 |
| `sort` | `default` | `default`：书序由引擎定（见 `capabilities.ranking`）；`order`：书按书 id 升序。书内一律按章号、段序号（0.5.0） |
| `period` | — | 时代键，逗号分隔（`pre-qin` … `modern`，见 §4.6）；只留成书时代在其中的书（0.5.0） |
| `year_from`、`year_to` | — | 成书年上下限（含），公元前用负数（0.5.0，见 §4.6） |
| `target` | `passages` | `passages`：在全部段里搜；`headings`：只在标题段里搜，命中带 `section`（0.9.0，见 §4.9） |
| `author` | — | 作者名包含这串字（归一后比较）的书（0.8.0，见 §4.8） |
| `title` | — | 题名包含这串字（归一后比较）的书（0.8.0，见 §4.8） |

### 4.2 `search` 响应要点
- `query`：回显 `q`、`mode`、归一后的 `normalized`、`truncated`、`near_active`。
- `total`：`passages`（命中段数）、`books`（命中书数）、`capped`。`capped=false` 时两个数**必须精确**；`capped=true` 表示引擎走了封顶，两个数是下限。
- `groups`（`group=book`）：每组 `book_id`、`hit_count`（该书命中段数，`group_capped=true` 时为下限）、`hits`。`hits`（`group=none`）：平铺的段。
- 每个 hit 是一段：`id`（段标识）、`chapter`、`seq`、`label`、`path`（标题链，0.9.0，见 §4.9）、`length`（段原文码点数）、`matches`（`[{start,end,ref}]`，`ref` 为引文定位）、`snippet`、`url`（可选，阅读页链接）。
- `snippet`：段原文的一小段，命中处包 `<mark>…</mark>`，其余 HTML 已转义。长度由引擎定，应当在 200 字以内。
- `next_cursor`：还有下一页时给出，否则为 `null`。用游标翻页没有「只能翻前 N 条」的限制。
- `diagnostics`：降级与提示（如 `near_short_query`、`capped`、`books_unknown`），**不是错误**。
- `catalog`、`books`：引擎有书目时才出，见 §4.8。
- `versions`：见 §7。`took_ms`：可选。

**排序**：书的次序和书内段的次序由引擎定，写在 `capabilities.ranking`，但必须**确定**（同一索引、同一查询，结果顺序不变），以便游标稳定。书内段默认按章号、段序号升序。

**完整性**：引擎超时或资源不够时，必须返回错误（`timeout`、`busy`），不得把不完整的结果当成 `capped=false` 返回。

### 4.3 `fetch`（[`fetch-response`](schema/fetch-response.json)）
`GET /v1/fetch?id=<标识>&context=<0–5>`
- `id` 为段标识或段内引文标识；为引文时，响应带 `match`（引文在本段的偏移），找不到报 `not_found`。
- 返回该段 `text`（原文）、`label`、`path`（0.9.0）、`prev`/`next`（前后段标识，章首章尾跨章，书首书尾为 `null`）、前后各 `context` 段的原文、`url`、`versions`。

### 4.4 `list`（[`list-response`](schema/list-response.json)）
`GET /v1/list?book=<书id>&edition=default` → 该版本的章列表：`chapter`、`label`（首个标题）、`passages`（段数）；引擎有书目时另带 `book`（这部书的书目，§4.8，0.10.0）。对应 CTS `GetValidReff`、DTS Navigation。

### 4.5 `capabilities`（[`capabilities`](schema/capabilities.json)）
声明：`spec`（实现的规范版本）、`engine`、`modes`、`level`（自报的一致性等级，以 benchmark 结果为准）、`ranking`、`sorts`、`targets`（0.9.0）、`filters`（0.5.0）、`catalog`（有书目，0.8.0）、`limits`（`max_q`、`max_limit`、`max_books`、`cap`、`timeout_ms`）、`corpus`（快照、命名空间（0.7.0）、书数、段数）、`versions`。

### 4.6 书目筛选（0.5.0 起）
`period`、`year_from`、`year_to` 按**书**筛选，与 `books` 是 AND；筛选只去掉书，不改变留下的书里的命中段与计数。判定见参考实现 [`bookmeta.py`](reference/guji_search_ref/bookmeta.py)：
- 书目元数据不在语料快照里，来自 [open-guji/book-index](https://github.com/open-guji/book-index)：每部书一个时代序号（Work 的 `period`，12 值时代轴，指成书时代）和一个作者年（第一个有生卒年的责任者：卒年，否则生年＋30，否则活动年）。元数据的版本回显在 `versions.bookmeta`。
- `period`：时代序号在所给时代里的书留下；没有时代的书不留。
- `year_from`／`year_to`：成书年 = 作者年；没有作者年取时代中值（`PERIOD_YEAR`）；两者都没有的书不留。
- 取值不合法（未知时代键、非整数、超出 −3000–2100、`year_from` > `year_to`）报 `bad_query`。
- 筛选是可选能力：引擎在 `capabilities.filters` 里列出支持的参数；不支持时收到这些参数必须报 `unsupported`，不得忽略。

参数名与 [CBDB 全文搜索 API](https://github.com/cbdb-project/fulltext-search-api) 相同（它的 `period` 是朝代名，兼容层负责换算）。

### 4.7 限流（0.6.0 起，公开部署应当实现）
对外公开的部署**应当**按调用者限流，做法与 CBDB 全文搜索 API 的 [RATE_LIMITING](https://github.com/cbdb-project/fulltext-search-api/blob/main/docs/RATE_LIMITING.md) 一致：
- 每个调用者（IP；经受信代理时取 `X-Forwarded-For` 里的读者地址）有请求速率桶、每分钟**成本预算**和并发上限；同一网段（IPv4 /24、IPv6 /56）另有共用桶；全局另有速率与预算。
- 成本按请求轻重计：搜索比取原文贵，单字查询、`near`、多短语更贵（具体点数由实现定，`/v1/limits` 公开）。
- 被拒时回 429（`rate_limited`、`budget_exceeded`、`too_many_concurrent`）或 503（`busy`），带 `Retry-After`（秒）。被拒的请求不扣已过各层的额度。
- 受限的响应带 `RateLimit-Limit: <每分钟预算>;w=60`、`RateLimit-Remaining`、`RateLimit-Reset`。
- `GET /v1/limits`（可选，不计成本）返回限流策略、各类请求的成本和调用者自己的剩余额度；不回显调用者地址。
- 限流不改变任何响应的内容：通过了的请求，结果与不限流时完全相同。参考实现不限流。

### 4.8 书目（0.8.0 起，可选）
引擎可以带上本语料每部书的书目：`title`（题名）、`authors`（`[{name, role}]`）、`edition_label`、`script`、`quality`（版本）、`period`（时代键）、`year`（作者年）、`dynasty`（原始朝代名，与时代键不同时才有）。书目由建库时的装载器给出（本库取 book-index 与 book-text 的 `index/texts`），随语料快照走。有书目时 `capabilities.catalog` 为 `true`，`capabilities.filters` 列出 `author`、`title`；没有时收到 `author`、`title` 必须报 `unsupported`。判定见参考实现 [`catalog.py`](reference/guji_search_ref/catalog.py)：
- **筛选**：`author`（任一作者名包含）、`title`（题名包含），两边都先按 charmap 归一、只留可检索字（与 `plain` 相同），参数里没有可检索字或超过 64 字报 `bad_query`。与 `books`、`period`、`year_*` 都是 AND，只去掉书，不改留下的书的命中与计数。响应 `query` 回显归一后的值。
- **题名、作者也算命中**：`catalog` 列出题名或作者含查询全部必含短语、且题名与作者都不含排除短语的书，最多 10 部，受同样的筛选限定。次序：题名等于查询（`match=exact`）、题名以首个短语开头（`prefix`）、题名包含（`contains`）、作者包含（`field=author`）；同档按书 id。`catalog` 不计入 `total`，正文命中与计数不变。
- **显示出处**：`books` 字典给出本页 `groups`／`hits` 与 `catalog` 里出现的每部书的书目，没有的项不出；一部书只出一次。
- 引擎可以给题名命中的书在默认排序里加分（写在 `capabilities.ranking`）；`sort=order` 不受影响。

### 4.9 标题树与章节检索（0.9.0 起）
切段时标题行（`#` 开头的一行）本来就单独成段（§1.4）。由此得到每个版本的**标题树**，判定见参考实现 [`loaders.book_passages`](reference/guji_search_ref/loaders/__init__.py)：
- 每章一个顶层节点：章的第一段是标题段时取它的文字，否则取章号；那个标题段就归顶层节点。
- 章里其余标题按 `#` 个数分级，上级是同章里前面最近的、`#` 更少的标题。每段归覆盖它的最深那个节点。
- **`path`**：从顶层节点到本段所属节点的标题文字（去掉 `#`，至多 60 字）。hit 与 `fetch` 都带；引擎没有标题树时可以不出。
- **`target=headings`**：只在标题段里搜；语法、模式、归一、筛选、排序都与正文相同，计数只数标题段。每条命中带 `section`：`level`（`#` 个数）、`title`、`path`（含本标题）、`first`（就是这个标题段）、`last`（本节最后一段：同章里下一个 `#` 不多于本标题的标题之前，或章尾；章首标题领整章）、`passages`（本节段数）。不支持时 `capabilities.targets` 不列 `headings`，收到须报 `unsupported`。

---

## 5. 一致性等级

| 等级 | 要求（由 `benchmark/` 判定，引擎不能自评） |
|---|---|
| L0 | `plain` 正确：S1 逐书命中段数全对，S2 成组全同，S8 里 `plain` 的多短语查询逐书段数全对 |
| L1 | L0 ＋ `exact`：S4 全对，S8 里 `exact` 的查询全对 |
| L2 | L1 ＋ `near`：S3 段集合全对 |
| L3 | L2 ＋ 接口行为 S5 全过（封顶、超时报错、截断、游标、版本回显） |

S9（章节 `target=headings`、题名作者 `catalog`）判可选能力：引擎声明了才判，判就要全对，不进上面的等级。S5 的 B24–B26 对没有这些能力的引擎要求回 `unsupported`。

增量更新与崩溃恢复是部署质量，不在接口等级里，记在引擎自己的报告中。

## 6. 计数与封顶

引擎可以给计数设上限（如 10,000 段），超出时 `total.capped=true`、数字为下限。`capabilities.limits.cap` 写明上限。基准测试对 `capped=true` 的查询只检查「下限不超过真值」。

## 7. 版本回显

每个成功响应都带 `versions`：
```json
{"spec": "0.4.0", "engine": "manticore-6.3.6+guji-0.1.0", "corpus": "book-text@c76c233", "normalizer": "charmap@66e5a872"}
```
同一 `corpus` 与 `normalizer` 下，不同引擎的计数必须相同。

## 8. 错误

```json
{"error": {"code": "bad_query", "message": "查询里没有可检索的字"}}
```
| code | HTTP | 何时 |
|---|---|---|
| `bad_query` | 400 | 参数不合法、查询没有可检索字、游标无效 |
| `unsupported` | 400 | 引擎不支持该模式或参数 |
| `not_found` | 404 | `fetch`/`list` 的标识不存在 |
| `rate_limited` | 429 | 单个调用者或其网段请求太频繁（§4.7） |
| `budget_exceeded` | 429 | 单个调用者本分钟的成本预算用完（§4.7） |
| `too_many_concurrent` | 429 | 单个调用者同时进行的请求太多（§4.7） |
| `busy` | 503 | 排队满，或全局额度用完 |
| `unavailable` | 503 | 索引未就绪、维护中 |
| `timeout` | 504 | 超出时间预算，没有完整结果 |

`message` 用中文写给人看，应当说明怎么改（例如「查询不足 4 字，near 等同 plain」）。

---

## 变更

### 0.10.0（2026-12-11）
- `list` 带 `book`（书目），调用方不用另备书名表。
- 澄清 §4.8：`catalog` 的排除短语在题名、作者里都不许出现（参考实现原先只查命中的那一项）。
- 评测：新增 S9（章节 30 条、题名作者 35 条，可选能力，不进等级），S5 新增 B24–B26。

### 0.9.0（2026-12-11）
- 标题树（§4.9）：hit 与 `fetch` 带 `path`；`search` 新增 `target=headings`（只搜标题段，命中带 `section`）；`capabilities.targets`。段与标识、正文计数都不变。

### 0.8.0（2026-12-11）
- 书目（§4.8）：`search` 新增 `author`、`title` 筛选，响应新增 `catalog`（题名、作者命中的书）与 `books`（书目字典）；`capabilities.catalog`。Sheldon 12-11 定：全文带基本书目，复杂元数据搜索另有接口。

### 0.7.0（2026-12-11）
- 标识前缀改为语料的命名空间（§2），`guji` 语料的标识一个不变；`capabilities.corpus.namespace`。
- 书 id 放宽为字母数字与 `_`、`-`，1–64 个，大小写有别（可直接用 CBDB 等别家语料的书 id，如 `lunyu`）。

### 0.6.0（2026-12-11）
- 限流（§4.7）：错误码 `rate_limited`、`budget_exceeded`、`too_many_concurrent`（429），`RateLimit-*`、`Retry-After` 响应头，可选的 `/v1/limits`。

### 0.5.0（2026-12-11）
- `search` 新增 `sort`（`default`／`order`）与书目筛选 `period`、`year_from`、`year_to`（§4.6），响应 `query` 回显；`versions.bookmeta`；`capabilities.sorts`、`capabilities.filters`。
- S5 新增 B19–B23。

### 0.4.0（2026-12-11）
- `q` 支持多短语：空白分隔为 AND，`"…"`／`“…”` 为一个短语，段首 `-` 排除（§3.1）。单短语查询语义不变；含空白的查询从「一个短语」变为「多个短语 AND」。
- 短语最多 8 个，每个短语各自 64 字元截断；`near` 只收一个短语。
- 一致性等级 L0／L1 加上新套件 S8（多短语）。

### 0.3.1（2026-12-06）
- 书 id 放宽为 8–16 位小写字母数字：book-text@c76c233 里有 9 部书是 10 位 id。

### 0.3.0（2026-12-06，相对设计 v0.2）
- 一个 hit 改为**一段**，段内多处命中放进 `matches`，总数一律按段数（与 v0 实现、现有真值一致）。
- `total` 字段改名 `passages` / `books`，去掉含义不清的 `hits`。
- 去掉 `norm` 开关：只有一张归一表，繁简与异体不分开开关；要原字形用 `exact`。
- 引文定位改用原字流（不含标点），比原文子串更稳。
- near 的通配不匹配组字式占位。
- 新增 `edition`、`list`、`not_found`；`books` 上限 5000。
