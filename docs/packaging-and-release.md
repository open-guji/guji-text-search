# 分包与发版流程（草案，等 Sheldon 确认）

> 2026-12-11 起草。仿 open-guji-cv 的做法（`doc/版本号规矩.md`：dev 集成、发版切版本、main 只接发版、annotated tag），按本仓「一个仓多个包」的情形改写。
> 状态：**已定（2026-12-11 Sheldon）**：①三个目录不合并，README 写清 spec 与其他包的范围，由一个 `pyproject.toml` 把 api、benchmark、dataset 装成同一个 spec 包；②tag 由 Ops 放宽中转站规则后经中转站打；③默认分支改 `dev`；④spec 版本重置，从 0.1.0 起。以下正文里与此不符的（合并目录、Actions 自动打 tag、沿用 0.6.0）以本段为准。

## 〇、落地情况（2026-12-11）

- spec 包已成立：仓根 `pyproject.toml`（包名 `guji-search-spec`，用 `package-dir` 把 `api/reference/guji_search_ref` 与 `benchmark/guji_bench` 装进一个包；dataset 随仓检出读取，不进 wheel）。`pip install -e .` 只装参考实现，`.[bench]` 加跑分依赖，`.[test]` 加测试依赖。原 `api/pyproject.toml`、`benchmark/pyproject.toml` 已删。
- spec 版本重置为 0.1.0（等同重置前的 0.10.0），响应的 `spec` 字段回完整版本 `0.1.0`；兼容声明按 `X.Y`：`guji-search-spec>=0.1,<0.2`。
- 引擎、compat 的 pyproject 已声明该区间；引擎、compat、mcp 补了 `CHANGELOG.md`（回填）；spec 的 CHANGELOG 仍在 `api/CHANGELOG.md`。
- `scripts/check_release.py`（版本号、CHANGELOG、区间一致性）、工作流 `release-check.yml`、`release.yml`（推 tag 时核对并建 Release）已加；各包 CI 在 `main`、`dev` 上都跑。
- tag 经 ai-team 中转站 `process/tag.py` 打（Ops 已放宽到 `<包名>-vX.Y.Z`、提交在 main 或 dev 上）；不再用 Actions 自动打 tag。
- 以下第一节起是起草时的分析，数字（0.6.0 等）是当时的现状。

## 一、现状（2026-12-11 main@cd474e0）

- 五个 `pyproject.toml`，版本各记各的：`api` 0.6.0（`guji-search-ref`）、`benchmark` 0.1.1（`guji-bench`）、`engines/manticore` 0.4.1、`compat` 0.1.0、`mcp` 0.1.0。`dataset/` 没有版本（只有语料快照号）。
- **仓里一个 tag 都没有**；README 写的 `api-v0.3.0` 之类从没打过。只有 `main` 一条主线，没有 `dev`，PR 直接合 main。
- 各包的 CI 已按路径触发（`.github/workflows/<包>.yml`），但没有发版工作流。
- 依赖没写进 `pyproject`：引擎、compat、benchmark 都 `import guji_search_ref`，却没声明依赖 api 的哪个版本；部署靠把 `api/` 和 `engines/manticore` 一起拷到机器上 `pip install -e`。

## 二、分成几个包

| 包 | 包含 | 谁用 | 版本含义 |
|---|---|---|---|
| **spec**（`guji-search-spec`） | `api/`（规范、schema、归一表、参考实现 `guji_search_ref`）＋`benchmark/`（`guji_bench`）＋`dataset/` | 所有人 | 接口版本＋评测版本，见第三节 |
| **manticore**（`guji-manticore`） | `engines/manticore/` | 上海搜索机 | 引擎自己的功能与修复 |
| **compat**（`guji-cbdb-compat`） | `compat/` | CBDB 网关／兼容端点 | 兼容层自己的版本 |
| **mcp**（`guji-search-mcp`） | `mcp/` | 大模型客户端 | MCP 工具自己的版本 |

- 以后加引擎，就是 `engines/<名>/` 一个新包，tag 前缀 `<名>-v`。
- **`compat/` 和 `mcp/` 各自独立成包**：它们只走 HTTP 与接口，不属于规范，也不属于任何引擎；README 的依赖图本来就把它们画在 `api/` 下面、与引擎并列。放进 spec 会让「改 MCP 描述文字」也抬高规范版本，不对。
- 目录要不要合并成 `spec/`：见第八节待定项。**结论先不动目录**，包的划分先靠「一个版本号管三个目录」落地，目录搬迁等装载器等 PR 合完再做（那几个 PR 正改这些路径）。

## 三、版本号

格式 `MAJOR.MINOR.PATCH`；0.x 阶段 MINOR 可带不兼容改动，定 1.0 之前不升 MAJOR。

### spec 包：`X.Y` 是接口版本，`Z` 管其余

- `X.Y` ＝ 响应里 `spec` 字段回的版本（现在 `SPEC_VERSION = '0.6.0'`，改为只回 `0.6`）。**接口有任何变化（字段、语义、错误码、归一表）才升 Y**，升之前先改 `api/spec.md` 与 schema。
- `Z`（PATCH）：参考实现修复、benchmark 改进、dataset 新增或修订题目与真值、文档。这些不影响引擎实现接口，所以引擎的兼容声明不用跟着动。
- dataset／benchmark 改动会让分数不可比，但这不靠版本号表达，而靠报告回显：每份跑分报告记 `spec` 完整版本、语料快照号（`dataset/corpus/corpus.json`）、各套件的内容哈希、机器配置。比较两份报告看这几项是否一致。
- 起点：沿用 api 的 0.6.0。`guji-bench` 0.1.1、dataset 的快照号并入后不再单独编号，旧编号写进 CHANGELOG 作历史。
- 目前已经在 PR 里的规范升版（装载器之后的 0.7、0.8）不受影响，照样在 `api/CHANGELOG.md` 记，目录搬迁后这份文件成为 spec 的 CHANGELOG。

### 引擎、compat、mcp：各自一个版本

- PATCH：修复、调参、性能、日志、文档；缺省行为不变的新开关。
- MINOR：对外行为变了（排序结果、新接口能力、命令行或配置不兼容、索引需重建）。
- 索引需要重建的改动必须在 CHANGELOG 里单写一行「需重建索引」，Deploy 靠它判断是否要停机重建。

### 兼容声明（引擎／compat 依赖 spec 的哪个版本）

1. **引擎在 `pyproject.toml` 里声明依赖区间**：`dependencies = ["guji-search-spec>=0.6,<0.7"]`（0.x 阶段 MINOR 即不兼容边界；1.0 之后改成 `>=1.2,<2`）。现在这是个没写出来的隐含依赖，补上。
2. **引擎运行时回显**：`/v1/health` 与结果的 `versions` 里已有 `spec`、`engine`，再加 `spec_supported`（区间字符串），benchmark 报告原样记下。
3. **CI 里放一个检查测试**：已安装的 spec 版本必须落在声明区间内（防止升了规范忘了改声明），以及一个「下界 job」：用 `guji-search-spec==<区间下界>` 的最低版本跑一遍引擎测试，保证声明的下界是真的。
4. 升规范 MINOR 时，**同一个 PR 或紧接着的 PR 里把引擎放宽或升级到新区间**；引擎落后于规范是允许的（引擎声明的区间就是它实现的规范），但落后的引擎不能被新版 benchmark 的新套件要求通过：套件按 `spec` 的 `X.Y` 标注适用范围，旧引擎只跑它声明版本以内的套件。
5. compat 与 mcp：compat 现在 import `guji_search_ref`（映射用），也声明同样的区间依赖；mcp 只走 HTTP，不声明 spec 依赖，只在 README 写「对接 spec 0.x 的服务」，由 `/v1/health` 的 `spec` 在运行时核对。
6. 兼容矩阵放 `docs/compat-matrix.md`：一行一个发版（引擎／compat／mcp 版本 ↔ 声明的 spec 区间 ↔ 实测过的 spec 版本 ↔ 线上部署的哪台机器）。每次发版手填一行，由发版检查脚本核对区间与 `pyproject` 一致。

## 四、tag 命名

annotated tag，推出后不改不删；要修正就发新 PATCH。

| 包 | tag | 例 |
|---|---|---|
| spec | `spec-vX.Y.Z` | `spec-v0.6.0` |
| manticore | `manticore-vX.Y.Z` | `manticore-v0.4.1` |
| compat | `compat-vX.Y.Z` | `compat-v0.1.0` |
| mcp | `mcp-vX.Y.Z` | `mcp-v0.1.0` |
| 新引擎 `engines/foo` | `foo-vX.Y.Z` | |

- 打在 **main 的发版合并提交**上；tag 名里的版本必须等于该提交上对应 `pyproject.toml` 的版本（工作流核对）。
- 一次发版可以同时打几个包的 tag（同一个合并提交上），各自独立。
- **基线 tag（获批后补打）**：在现在的 main 上补 `spec-v0.6.0`、`manticore-v0.4.1`、`compat-v0.1.0`、`mcp-v0.1.0`，让历史有锚点；README 里从未存在过的 `api-v0.3.0`、`dataset-2026.12` 写法删掉。
- 谁来打：ai-team 的中转站 `process/tag.py` **只收 `vX.Y.Z`、`k<N>`、`freeze/…` 三类 tag 名，不收带包前缀的**。两个办法，推荐前者：
  - **（推荐）用 GitHub Actions 自动打**：发版合并提交落到 main 后，工作流发现 `pyproject.toml` 的版本还没有对应 tag，就用 `GITHUB_TOKEN`（`contents: write`）建 annotated tag，再建 GitHub Release、挂 wheel。不依赖中转站，也不用云端会话有推 tag 的权限。
  - 或请 Ops 放宽中转站的 tag 名规则（加 `<包名>-vX.Y.Z`）。

## 五、分支与发版流程（仿 cv，去掉 rc 分支）

```
 claude/…、feat/… ──PR──▶ dev ──（发版 PR，merge commit）──▶ main ＋ tag
                           ▲                                   │
                           └──────── main 合回 dev ────────────┘
```

1. **`dev` 是默认分支**，所有功能分支从 dev 开出、PR 投 dev。项目规定 PR 由 thread 自己审、自己合并，这一点不变。
2. **合进 dev 的门槛**：对应包的 CI 绿；改了接口先改 `api/spec.md` 与 schema；每个动了代码的 PR 在**对应包的 CHANGELOG**（`## [未发版]` 一节）下加一行，写明档位（PATCH／MINOR）与是否「需重建索引」；**PR 里不改 `pyproject.toml` 的版本号**（发版时才改，与 cv 一致，避免多 PR 同时改版本互相冲突）。
3. **发版**：谁觉得一波可以发了，在 dev 上提一个「发版提交」：把各包 `## [未发版]` 改成 `## [X.Y.Z] - 日期`，`pyproject.toml` 与 `__version__`（引擎、compat、mcp、`SPEC_VERSION`）改成该版本，兼容矩阵加一行。再开**发版 PR dev → main**，标题写 `发版：spec 0.7.0、manticore 0.5.0`，**用 merge commit，不用 squash**，这样 main 的历史里带着 dev 的提交，下一次发版不冲突。
4. **发版前的检查**（先写成 `scripts/check_release.py`，发版 PR 与 CI 都跑）：各包版本号三处一致（`pyproject`、`__version__`、CHANGELOG 最新一节）；声明的 spec 区间包含当前 spec 版本；CHANGELOG 的 `[未发版]` 为空；本次要发的包全套测试绿。MINOR 另外：跑一遍 benchmark 全套（L3 全过为准），报告放 `benchmark/reports/`，发版 PR 里贴结论。
5. **打 tag 与 Release**：见第四节；Release 页只写一行说明＋CHANGELOG 对应节链接，附 wheel／sdist。引擎的 Release 说明里照抄「需重建索引」那一行。
6. **合回 dev**：发版 PR 合进 main 后，把 main 合回 dev（只带回日期与版本号的改动）。
7. **main 只接发版**。热修：从最新发版 tag 开 `hotfix/…` 分支，修好后同样走发版 PR 进 main，再合回 dev；cv 用 rc 分支的好处（集中测试一波）在这个仓体量上不值，先不设 rc，需要时再加 `rc/<包>-vX.Y.Z`。
8. **部署**：Deploy 按 tag 取代码（`git clone --branch manticore-v0.5.0`，同时取 spec 的对应 tag；`engines/manticore/deploy/README.md` 里现在写的是取 main，改成按 tag），部署记录里写清楚装的是哪个引擎版本、哪个 spec 版本，线上 `/v1/health` 回的版本要与之一致。

## 六、CI（按路径触发，加发版工作流）

- 现有 7 个工作流保留，触发分支从 `main` 改成 `dev` 和 `main` 都跑（PR 目标是 dev 时 `pull_request` 本来就触发）。路径规则已经对：spec 变动会触发引擎、benchmark、compat、dataset 的测试；引擎变动只触发引擎。需补的两处：mcp 的工作流在 spec 变动时也要跑（现在是否带上要核对）；dataset 套件改动要触发 benchmark。
- 新增 `release.yml`：`push` 到 `main` 时，对每个包查 `pyproject.toml` 版本是否已有 tag；没有就核对 CHANGELOG 节与版本号、建 annotated tag、构建 wheel／sdist、建 Release 并挂附件。同名 tag 已存在则跳过，不会重复发。
- 新增 `release-check.yml`：发版 PR（目标 main）上跑 `scripts/check_release.py`。
- `live-check.yml`（每日线上抽检）与发版无关，不动。

## 七、实施步骤（确认后做，每步一个 PR）

1. **只加文件不动路径**：`dev` 分支设为默认；各包补 `CHANGELOG.md`（引擎、compat、mcp 现在没有，从 git 历史与 `decisions.md` 回填大版本）；`scripts/check_release.py`；`release.yml`、`release-check.yml`；引擎与 compat 补 `spec` 依赖区间；`spec` 响应只回 `X.Y`；README 版本一节改写；`docs/compat-matrix.md`；`decisions.md` 记一条。这些都是新增或小改，不会和装载器、块 6 等进行中的 PR 冲突。
2. 补打基线 tag，再试发一个小 PATCH（如 mcp）走通整条流程。
3. **目录整理（最后做，等进行中的 PR 合完）**：见下节。

## 八、定案与后续

1. 目录不合并（见顶部）。spec 包的 `pyproject.toml` 放仓根或 `api/` 下，用 `package-dir` 同时装 `guji_search_ref` 与 `guji_bench`、把 dataset 当 package data；具体放哪处在实施时与装载器等进行中的 PR 对齐，避免冲突。
2. tag 经中转站打，已请 Ops 放宽 tag 名为 `<包名>-vX.Y.Z`；放宽前先不打 tag。
3. 默认分支：`dev` 已建（与 main 同点），**默认分支开关要 Sheldon 在仓库设置里改**（云端会话无权）。改后 Deploy 文档里「取 main」改按 tag 取。
4. spec 版本重置为 0.1.0：这会改 `SPEC_VERSION`、schema、样例、`api/spec.md` 里的版本号，波及面大，**放到进行中的 CBDB 对比线程（装载器、块 6）的 PR 合完之后，作为单独一个 PR 做**；在此之前线上继续回 0.6.0，引擎的 spec 区间声明也等重置后再写。旧版本号（api 0.3.0–0.8.0）写进 CHANGELOG 作历史。
