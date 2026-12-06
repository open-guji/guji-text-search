# dataset：评测数据

只放**数据和生成数据的程序**，不放跑分程序（在 `benchmark/`）。

```
corpus/
  corpus.json            语料快照：book-text 的 commit、书目清单、段数字数、所用归一表版本
  build_passages.py      从 book-text 快照切段，出 passages.jsonl（不入库，太大）；切段规则照 api/spec.md
suites/
  S1-plain/              queries.jsonl + truth.tsv（逐书命中段数）
  S2-variants/           groups.jsonl（繁简、异体成组查询，每组写依据和状态 ok/待定）
  S3-near/               queries.jsonl + truth.tsv（段 id 集合）
  S4-exact/              queries.jsonl + truth.tsv
  S5-behavior/           接口行为用例：封顶、超时报错、截断、游标、版本回显
  S6-perf/               冷/热查询清单、限内存档位
  S7-source/             找原典：queries.jsonl + qrels.tsv（BEIR/TREC 格式），最后做
tools/
  gen_truth.py           全库穷举扫描生成 S1/S3/S4 真值（只用 api/reference，不碰任何引擎）
```

- 版本：按语料快照和日期打标签，如 `dataset-2026.12`。真值只对 `corpus.json` 写明的快照有效。
- 现有材料可直接转入：244 条冻结查询、252 条逐书真值、35 组繁简异体、12 条 near、10 条 exact（来自 ai-team `team/网站/全文搜索/low-memory-search/`）。
- 许可：查询与真值只含短句和 id，拟用 CC BY-SA 4.0（与网站一致）；语料本身不入库。
