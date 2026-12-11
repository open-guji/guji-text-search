# benchmark：跑分

对**任意一个实现了 `api/` 的网址**跑 `dataset/` 的套件，出报告。只走 HTTP，不 import 任何引擎代码；判定写死在这里，引擎不能自报通过。

```bash
pip install -e api -e benchmark
python -m guji_bench --url http://127.0.0.1:19309 --suites S1,S2,S3,S4,S5,S6,S7,S8 \
    --cold-cmd 'sync; echo 3 | sudo tee /proc/sys/vm/drop_caches' \
    --engine-host 'i5-7400 4 核 / 16 GB / NVMe' --out benchmark/reports/manticore-2026-12-06.json
```

| 套件 | 判定 |
|---|---|
| S1 plain、S4 exact、S8 多短语 | 按书分组翻完全部游标，逐书段数与真值**完全相等**；`capped=true` 时只查不超过真值。S8 每条查询自带模式（plain 或 exact） |
| S2 繁简异体 | `expect=same` 组内总数全同，`expect=differ` 组内不全同；`status=待定` 只报不计分 |
| S3 near | 平铺翻完，段标识集合与真值**完全相等**、无重复、未封顶 |
| S5 行为 | 逐条：报错码、截断、near 短查询、版本回显、游标不重不漏、`books` 限定、exact ≤ plain ≤ near、引文取回；并且本次运行中**每个响应都符合 `api/schema`** |
| S6 性能 | 冷查询逐条计时（`--cold-cmd` 清缓存；没给时报告注明「冷」实为热），每条随后再跑 3 次取中位数作热值，对照 `plan.json` 的预算；含 CBDB BENCHMARK 的 11 条查询；S1 全部查询热跑 P50/P95/最大；**并发压测** 1、2、4 个客户端各跑 30 秒（`--load-seconds` 可改，0 不压），记吞吐与 p50/p95/最大（引擎排队满的 503 busy、限流的 429 记作「卸载」shed，是设计内的保护，不算错误）；引擎 `/v1/health` 取得到时（要令牌，`--header`）记录压测前后的进程内存、数据目录大小与建库各步耗时。方法仿 CBDB 的 `fairbench.py` |
| S7 找原典 | 每句名句按书分组取前 10 本书，原典排第几：MRR@10、R@1、R@10，列出没排第 1 的句子；**只出数字，不判过，不参与等级**（排序由引擎自定） |

一致性等级：S1＋S2＋S8 的 plain 查询过为 L0，再加 S4＋S8 的 exact 查询为 L1，再加 S3 为 L2，再加 S5 为 L3。只跑部分套件（默认 S1–S5、S8）不评等级。

报告是 JSON（见 `reports/`），含 `versions`（引擎回显）、`dataset`、`corpus_match`（两者语料与归一表是否一致，不一致的分数没有意义）、跑分机器配置 `machine`、引擎机器配置 `engine_host`、每条查询的结果。

自测：`pytest benchmark`（在样例语料上生成真值、起朴素参考引擎应达 L3；起一个故意出错的引擎应被判出）。
