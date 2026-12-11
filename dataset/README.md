# dataset：评测数据

只放**数据和生成数据的程序**，不放跑分程序（在 `benchmark/`）。判定语义全部来自 `api/` 的参考实现，不碰任何引擎。

```
corpus/corpus.json       语料快照：book-text 提交、书数、章数、段数、字数、归一表版本
suites/
  S1-plain/              queries.jsonl（267 条）＋ truth.tsv（query_id、book_id、passages：逐书命中段数）
  S2-variants/           groups.jsonl（49 组：expect=same 28 组繁简、异体、跨标点；expect=differ 20 组不该合并的字；status=待定 的 1 组不计分）＋ counts.tsv（参考）
  S3-near/               queries.jsonl（30 条差一字：10 句名句各少一字、多一字、错一字）＋ truth.tsv（query_id、passage_id：完整段集合）
  S4-exact/              queries.jsonl（20 条，id 与 S1 同一串查询的 plain 版对应）＋ truth.tsv（同 S1 格式）
  S5-behavior/           cases.jsonl：接口行为用例（报错、截断、游标、版本回显、Schema）
  S6-perf/               plan.json：冷/热查询清单、时间预算、限内存档位
  S8-terms/              queries.jsonl（31 条多短语：AND、-排除、引号；plain 27 条、exact 4 条，api 0.4.0）＋ truth.tsv（同 S1 格式）
  S7-source/             找原典（排序）：queries.jsonl（41 句名句）＋ qrels.tsv（原典书，TREC 格式）＋ hits.tsv（各书命中段数，含难负例）；只出 MRR@10／R@1，不参与等级
  S9-sections/           queries.jsonl（30 条篇名、章名，target=headings，规范 0.9.0）＋ truth.tsv（query_id、passage_id：命中的标题段全集）
  S9-titles/             queries.jsonl（35 条书名、作者名，带 target_ids）＋ catalog.tsv（query_id、rank、book_id、field、match：catalog 前 10 部，规范 0.8.0）
tools/
  import_legacy.py       把 legacy/ 里 10 月的材料转成上面的查询文件（已跑过）
  gen_truth.py           全库穷举扫描，生成 S1/S3/S4/S8/S9 真值、S7 的 hits／qrels、S2 计数和 corpus.json
  compare_legacy.py      新真值与 10 月旧真值对拍
legacy/                  原样保留的 10 月材料与旧真值（只供对拍）
```

## 重生真值

```bash
# 取语料（只要 index/texts 与各书 default/*.md，约 2.5 GB）
git init book-text && cd book-text
git remote add origin https://github.com/open-guji/book-text
git sparse-checkout set --no-cone '/index/texts/' '/Work/*/*/*/*/default/*.md' '/Book/*/*/*/*/default/*.md'
git fetch --depth 1 --filter=blob:none origin c76c233eda8aa3bd46a6689e6e0f17cfe461848f && git checkout FETCH_HEAD
cd -
pip install -e api
git clone --filter=blob:none https://github.com/open-guji/book-index && git -C book-index checkout 78ea2b999c4   # 书目与标题（S9 要）
python dataset/tools/gen_truth.py --text-root book-text --commit c76c233eda8aa3bd46a6689e6e0f17cfe461848f \
    --book-index book-index --book-index-commit 78ea2b999c4
python dataset/tools/compare_legacy.py
```

换别的语料（规范 0.7.0）：`python dataset/tools/gen_truth.py --jsonl books.jsonl --namespace cbdb-demo --dataset 另一个目录`。一行一部书，CBDB 格式也认；S7 找原典针对本库书目，不跑；S2 里「应不同」的组若在这套语料上真值本来就相同，跑分时不计分。真值别写回本仓 `dataset/`。

S9 两组是可选能力（标题树、书目）的套件，不进 L0–L3：引擎在 capabilities 里声明了 `targets` 含 headings、`catalog` 为真，才判，判就要全对；没声明记 unsupported。不给 `--book-index` 时不生成 `S9-titles/catalog.tsv`。

## 口径
- 真值只对 `corpus/corpus.json` 写明的快照和归一表有效。换快照或改归一表，打新标签 `dataset-<年>.<月>`。
- S1、S3、S4 的真值与被测引擎共用同一张归一表，只能证明召回与复核没错，**不能证明归一表本身对**；归一表对不对靠 S2 成组用例单独审。
- 许可：查询与真值只含短句和 id，拟用 CC BY-SA 4.0（与网站一致）；语料本身不入库。
