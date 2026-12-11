# Manticore 引擎

实现 `api/` 规范 0.6.0。倒排在 Manticore（单字＋相邻双字 token，带位置），原文与归一字流在 SQLite；判定语义一律调用 `api` 的参考实现，所以在同一语料上与朴素参考引擎逐字节相同（`tests/test_engine.py` 对拍）。

```
guji_manticore/
  tokens.py     归一字流 → ASCII token；plain 的短语式、near 的候选式
  store.py      SQLite 段库（段、书号映射、章表）
  build.py      建库：book-text → 段库 → indexer 建普通索引 → ATTACH 到 RT 表
  searchd.py    起停 searchd；/sql 客户端（带 warning/error 一律抛错，不把截断结果当完整）
  engine.py     search / fetch / list / capabilities
  server.py     HTTP 服务（限并发、排队满回 busy；分层限流）
  limits.py     分层限流（规范 §4.7，思路取自 CBDB 全文搜索 API，MIT）
  supervise.py  searchd 与 HTTP 服务一起跑，给 systemd 用
deploy/         systemd 单元模板（限内存）
tests/          样例语料上与参考引擎对拍、benchmark 达 L3（需 MANTICORE_BIN）
```

## 算法
- **plain**：多字查询是 grams 字段上的短语（相邻双字 token 连续出现 ⇔ 归一字流连续子串），单字查 chars 字段；按书 `GROUP BY` 计数，结果精确，不需复核。
- **多短语**（规范 0.4.0）：每个必含短语一个 `(@grams "…")`／`(@chars "…")` 子式 AND，排除短语前加 `-`。plain 下各子式都是精确的子串条件，AND／NOT 的结果就是精确结果，不复核。
- **书目筛选与 sort=order**（规范 0.5.0）：`period`／`year_*` 按数据目录里的 `book_meta.json` 算出留下的书号，与 `books` 取交集，作为 `book IN (…)` 条件；`sort=order` 直接按书号（即书 id 顺序）排，不加原典分。没有 `book_meta.json` 时筛选回 `unsupported`。
- **书目**（规范 0.8.0）：启动时把段库 `bookinfo` 表（default 版本）读进内存，`author`／`title` 在 8,788 条书目上算出书号，同样并入 `book IN (…)`；`catalog`、`books` 也从内存出，不碰 Manticore。默认排序里题名含查询的书加 3 分、题名就是查询的加 10 分（`bookmeta.title_bonus`），作者命中不加分。0.4.2 以前建的段库没有 `bookinfo` 表，书目功能关闭，其余照常；要打开须用 `--book-index` 重建段库。
- **标题树**（规范 0.9.0）：每条命中的 `path` 由段库 `p.toc` 顺着 `toc.parent` 取出（节点缓存在内存）。`target=headings` 在 Manticore 上加 `hlev > 0` 条件，其余与正文同一条路；`section` 的末段是同章里下一个 `1 ≤ hlev ≤ 本级` 的段之前（章首标题领整章）。
- **索引属性**（0.7.0 起建的索引）：`book`、`hlev`（0 正文、1–6 标题级别）、`period`（时代序号＋1，0 为不明）、`year`（作者年，没有取时代中值，不明为 −9999），后两个来自段库 `bookinfo`，供以后直接在索引上筛；现在 period／year 筛选仍按 `book_meta.json` 算书号。旧索引没有 `hlev`，`capabilities.targets` 只有 `passages`，`target=headings` 回 `unsupported`，其余照常。
- **exact**：plain 召回后逐段在原字流上复核。多短语时召回只用必含短语（排除按原字流比，不能在倒排里先去掉），复核用参考实现的 `match_streams`。
- **near**：枚举删字与左右切分构造候选（超集），按 id 游标每批 4096 段取候选，逐段用参考实现的 `near_regex` 复核。**先复核、再分页**；超过时间预算（默认 4 秒）或候选超过 40 万段回 `timeout`，不返回不完整结果。
- 书号按书 id 排序分配，段号按书、章、段序号连续分配；fetch 的上一段、下一段直接取相邻段号。
- 10 月实验的详细说明与数字见 [ALGORITHM-20261021.md](ALGORITHM-20261021.md)（那时的接口与本仓不同，算法相同）。

## 建库与运行

```bash
# Manticore 29.9.0（与 10 月、11 月实测同版本）
curl -LO https://repo.manticoresearch.com/repository/manticoresearch_noble/dists/jammy/main/binary-amd64/manticore_29.9.0-26091108-58e88d5ab_amd64.deb
echo '2d783d6f955cc6aca16f225c10da527e5bbd3e14fd29c439b04953657c43a12d  manticore_29.9.0-26091108-58e88d5ab_amd64.deb' | sha256sum -c
dpkg-deb -x manticore_*.deb /opt/manticore
pip install -e api -e engines/manticore
python -m guji_manticore.build all --text-root BOOK_TEXT --commit <book-text 提交> --book-index BOOK_INDEX --data DATA --bin /opt/manticore/usr/bin
# 换别的文本：CBDB 格式 jsonl（一行一部书）
# python -m guji_manticore.build all --jsonl books.jsonl --namespace cbdb-demo --data DATA --bin /opt/manticore/usr/bin
python -m guji_manticore.supervise --data DATA --bin /opt/manticore/usr/bin --port 19309
```

文本由**装载器**读进来（`guji_search_ref.loaders`）：一部书交三样东西，原文（按章）、书目信息（题名、作者、版本、时代、年）、标题（由原文 `#` 行解析）。`guji` 装载器原文取 book-text、书目取 book-index（`--book-index` 可不给，只少书目）；`jsonl` 装载器三样都从一行 jsonl 里取，`pages`／`sections` 的 CBDB 格式也认。段标识的前缀是语料的命名空间（规范 0.7.0）：guji 装载器是 `guji`，jsonl 默认取文件名、可用 `--namespace` 指定，写在段库 meta 里；别的语料不出本站阅读页链接。段库里随之多了 `bookinfo`（书目）与 `toc`（标题树）两张表、`p.hlev`／`p.toc` 两列。

`DATA` 里是 `store.sqlite`（全库约 5.5 GB）、`plain/`（普通索引，attach 后可删）、`rt/`（RT 表约 6.6 GB）、`state/binlog`、`log/`。

跑分：`python -m guji_bench --url http://127.0.0.1:19309`，结果见 `benchmark/reports/`。

## 尚未做
- **增量同步**：按变更书重切段、写 RT、提交版本水位。现在换语料快照就整库重建（约 40 分钟）。段号按书连续分配，增量时新段只追加、不重排。
- 只索引 `default` 版本；别的版本回 `unsupported`。
