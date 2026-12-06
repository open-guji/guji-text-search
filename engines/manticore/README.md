# Manticore 引擎

算法：切段后把归一字流拆成单字与相邻双字，按码点编成 ASCII token 存进 Manticore（带位置，做连续短语匹配）；原文与归一字流存在 SQLite，用于复核、定位、出片段。`near`（差一字）枚举删字和左右切分构造候选，**先复核再封顶**。详见 `ALGORITHM.md`（待搬入）。

```
ALGORITHM.md             算法说明
build/                   从 book-text 快照建 SQLite 原文库和 Manticore 索引；稳定书号映射只追加
service/                 HTTP 服务，实现 api/ 的 /v1/search、/v1/fetch、/v1/list、/v1/capabilities
sync/                    增量同步：按变更书重切段、写 RT、提交版本水位（尚未实现）
deploy/                  systemd 单元、限内存配置、安装与轮换脚本
tests/                   单测（小样本书，不依赖全量语料）
```

来源：ai-team `team/网站/全文搜索/low-memory-search/` 的试运行包（`pilot/`、`bench/`、`manticore.conf.in`、`ALGORITHM.md`），以及网站仓 `fulltext/common.py`（切段与归一）。搬入时改接口：`fuzzy` 改名 `plain`，加稳定 id、`quote`、`versions`、游标。

已知数据（2026-11-25，i5-7400 四核、固态盘、WSL2）：功能全过；「學而習之」近似冷查询 4.1–4.7 秒，超 4 秒预算；限 1 GiB 可运行，2 GB 稳，768 MiB 太紧；必须固态盘。
