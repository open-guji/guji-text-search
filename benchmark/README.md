# benchmark：跑分

对**任意一个实现了 `api/` 的网址**跑 `dataset/` 的套件，出报告。不 import 任何引擎代码。

```
runner/
  run.py                 python runner/run.py --url http://127.0.0.1:19309 --dataset ../dataset --suites S1,S2,S3,S4,S5
  suites/                每个套件的判定逻辑（S1/S3/S4 完全相等，S2 成组相同，S5 逐条，S6 计时，S7 MRR@10、R@1）
  machine.py             采集机器配置（CPU、内存、盘型、cgroup 限额）写进报告
reports/
  <引擎>-<日期>.json      原始结果，含 versions（spec、engine、corpus、normalizer、dataset）和机器配置
  README.md              历次报告一览
```

- 判定写死在这里，引擎不能自报「通过」。
- 一致性等级 L0–L3 由跑分结果算出来写进报告。
- 性能数字必须附机器配置；没有就不算数。
