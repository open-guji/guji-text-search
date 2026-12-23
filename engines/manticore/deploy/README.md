# 部署到上海搜索机（给 Ops）

机器：上海搜索机（与 search-pg 同机；机器情况、登录方式见网站仓 `indexer/README.md` 历史版本与 Ops 自己的记录，本文不写地址与凭据）。
2 vCPU、3.6 GB 内存、60 GB 盘，连不上 GitHub。Meili 已下线，腾出的内存给本服务（systemd 限 2 GB）。

服务：Manticore searchd（只听 127.0.0.1:19308）＋ Python HTTP 服务（对外端口见下，**必须配令牌**）。
网站经 EdgeOne 边缘函数 `/api/fulltext` 访问它（`FULLTEXT_ORIGIN`、`FULLTEXT_TOKEN` 两个环境变量）。

## 0. 先看余量（结果回给 Web）

```bash
df -h /opt /root; free -m; nproc; systemctl is-active postgresql search-api 2>/dev/null; git -C /root/book-text log -1 --format='%H %cd'
```

建库时要约 22 GB 空盘（段库 5.5 GB＋RT 6.6 GB＋建索引临时文件约 8 GB，建完删临时文件后常驻约 12 GB）。

## 1. 放程序

在能连 GitHub 的机器上（美国机）取本仓 main 和 Manticore 包，经 SSH 推过去：

```bash
git clone --depth 1 https://github.com/open-guji/guji-text-search && cd guji-text-search
curl -LO https://repo.manticoresearch.com/repository/manticoresearch_noble/dists/jammy/main/binary-amd64/manticore_29.9.0-26091108-58e88d5ab_amd64.deb
echo '2d783d6f955cc6aca16f225c10da527e5bbd3e14fd29c439b04953657c43a12d  manticore_29.9.0-26091108-58e88d5ab_amd64.deb' | sha256sum -c
tar cf - pyproject.toml api benchmark engines/manticore manticore_29.9.0-*.deb | ssh <搜索机> 'sudo mkdir -p /opt/guji-text-search && sudo tar xf - -C /opt/guji-text-search'
```

搜索机上：

```bash
cd /opt/guji-text-search
sudo dpkg-deb -x manticore_29.9.0-*.deb /opt/guji-text-search/manticore      # 只解包，不装系统服务
sudo python3 -m venv venv && sudo venv/bin/pip install -q -e . -e engines/manticore   # spec 包（仓根）＋引擎，都没有第三方依赖；旧机若曾 -e api，升级时先 pip uninstall -y guji-search-ref 再装，不用联网镜像
sudo useradd --system --home /var/lib/guji-text-search --shell /usr/sbin/nologin guji-search || true
sudo mkdir -p /var/lib/guji-text-search && sudo chown guji-search: /var/lib/guji-text-search
```

## 2. 建库（约 40–60 分钟，错开 search-pg 夜间入库）

用机上的 book-text 检出（只读），记下它的提交号：

```bash
C=$(git -C /root/book-text rev-parse HEAD)
sudo -u guji-search nice -n 10 ionice -c3 /opt/guji-text-search/venv/bin/python -m guji_manticore.build all \
  --text-root /root/book-text --book-index /root/book-index --commit "$C" --data /var/lib/guji-text-search/data \
  --bin /opt/guji-text-search/manticore/usr/bin --jobs 2
```

`--book-index` 是 open-guji/book-index 的检出（公开仓，可匿名克隆），给段库写书目；没有就去掉这一行参数，搜索照常。
带 `--book-index` 时（引擎 0.8.1 起）同时写出 `data/book_meta.json`，store 步打印 `book_meta.json: N/M 部书有时代或作者年`。**0.8.0 及以前不会写**，要按 §6 另生成或从旧目录拷来；少了它，`period`／`year` 筛选和原典排序会静默关闭（12-12 上海机踩过）。建好后核对 `/v1/capabilities` 的 `filters` 里有 `period`。
`guji-search` 用户要能读 `/root/book-text`（只读）；读不了就先 `sudo cp -a` 一份到 `/var/lib/guji-text-search/book-text` 再建。
最后一行是 `attached <段数>`（全库约 185 万）才算成功；成功后可删 `data/plain/` 下的临时文件。

## 3. 令牌、端口、服务

```bash
# 令牌：机上生成，同一把交给 Deploy 配到网站 FULLTEXT_TOKEN；不进仓、不进聊天
echo "GUJI_SEARCH_TOKEN=$(openssl rand -hex 24)" | sudo tee /etc/guji-text-search.env >/dev/null && sudo chmod 600 /etc/guji-text-search.env
sed -e 's#@PYTHON@#/opt/guji-text-search/venv/bin/python#' -e 's#@DATA@#/var/lib/guji-text-search/data#' \
    -e 's#@BIN@#/opt/guji-text-search/manticore/usr/bin#' -e 's#@HOST@#0.0.0.0#' -e 's#@PORT@#8765#' \
    /opt/guji-text-search/engines/manticore/deploy/guji-text-search.service.in | sudo tee /etc/systemd/system/guji-text-search.service >/dev/null
sudo systemctl daemon-reload && sudo systemctl enable --now guji-text-search
curl -s localhost:8765/healthz                                     # 应回 ok 和 versions（无令牌，只说进程活着）
curl -s -H "X-FT-Token: $GUJI_SEARCH_TOKEN" localhost:8765/v1/health | python3 -m json.tool   # 详细自检，见下
curl -s -o /dev/null -w '%{http_code}\n' 'localhost:8765/v1/search?q=%E5%AD%B8'   # 不带令牌应是 404
```

**时间预算**（0.1.4 起）：`--budget 7`（线上用值）是单次请求最多等多久；exact／near 复核超了先回 504，后台继续算完（`--finish`，默认 60 秒）并缓存，同一句再查（网站代理会自动重试一次）直接出结果。改这两个值要在 service 的 ExecStart 里加参数后 `systemctl restart`。

端口 8765 要在轻量服务器防火墙放行（只给 EdgeOne 回源用；能限源 IP 段就限）。

### 监控用的 /v1/health（0.1.2 起，要令牌）

回 JSON：`ok`（searchd 通且索引文档数与段库一致才为 true）、`index`（searchd 状态、`passages_indexed` 对 `passages_store`、`searchd_ms`）、
`queue`（当前排队数、上限、并发）、`requests`（近 5 分钟按 search／fetch／list 的请求数、状态码分布如 `504:timeout`／`503:busy`、p50／p95／max 毫秒；只在内存里，不含查询内容）、
`host`（磁盘剩余、内存可用、1 分钟负载）。供网站监控（open-guji-monitor）与运维排障；`/healthz` 仍不要令牌、只说进程活着。
**监控令牌**：服务环境变量 `GUJI_MONITOR_TOKEN`（0.1.3 起）有值时，带它的请求只能读 `/v1/health`，其余 `/v1/*` 一律 404；监控用这把，不用搜索令牌。
`requests` 旁边的 `last_24h`（0.1.6 起）：过去 24 小时的请求总数、5xx 总数，以及有 5xx 的分钟（`bad_minutes`，最近 120 个，每个带状态码分布）；`started_at` 是进程起点。零星几个分钟是偶发，连续多个分钟是持续故障；进程重启后从零算。
建议告警线：`ok=false`；`host.mem_available_mb` < 300；`host.disk_free_mb` < 2048；`requests` 里 `503:busy` 或 `504:timeout` 占比 > 5%。

## 4. 在机上复测性能（2 GB 限额下）

```bash
cd /tmp && git clone ... 或 tar 推本仓 pyproject.toml benchmark/ dataset/ api/ 过去
sudo /opt/guji-text-search/venv/bin/pip install -q -e "/tmp/guji-text-search[bench]"
TOKEN=$(sudo sed -n 's/^GUJI_SEARCH_TOKEN=//p' /etc/guji-text-search.env)
/opt/guji-text-search/venv/bin/python -m guji_bench --url http://127.0.0.1:8765 --header "X-FT-Token: $TOKEN" \
  --suites S5,S6 --cold-cmd 'sync; echo 3 | sudo tee /proc/sys/vm/drop_caches' --engine-host '上海搜索机 2vCPU 3.6GB（服务限 2GB）' \
  --out /tmp/manticore-shanghai.json
systemctl show guji-text-search -p MemoryCurrent -p MemoryPeak; free -m
```

把 `/tmp/manticore-shanghai.json` 和内存两行回给 Web。判据：S6 冷查询全部在 4 秒内；MemoryPeak 不到 2 GB；search-pg 搜索延迟不明显变差。

## 5. 换语料

现在没有增量：换 book-text 快照就整库重建到新目录（`--data /var/lib/guji-text-search/data-新`），建好后改服务单元里的 `--data`、重启，确认 /healthz 的 corpus 版本变了、`/v1/capabilities` 的 `filters` 含 `period`、`catalog` 为 `true`，再删旧目录。

## 6. 原典加分排序（0.1.8 起，给 Deploy）

引擎 0.1.8 的默认排序给「原典」加分：一次搜索命中的书里成书年代最早的一批（不晚于最早者 50 年）得分加 3，其余按命中段数（见 `docs/ranking-origin.md`）。**没有 `rank` 参数，不设开关**（0.1.7 的 `rank=origin` 已去掉，网站放行 `rank` 的改动可以留着，没有影响）。S7 76 句：MRR@10 0.39 → 0.84、R@1 0.21 → 0.76。
需要数据目录里有 `book_meta.json`（每部书的成书时代与作者年，约 200 KB）；**没有这个文件就按命中段数排，别的功能不受影响**。0.1.7 已经装过的机器不用再装，升级到 0.1.8 重启即生效。

**最省事：用仓里现成的文件**（`engines/manticore/deploy/book_meta.json`，由 book-index@bb42b20502a 对 book-text@c76c233 的全部书生成，8267／8791 部有数据；`source` 字段记了来源）。随代码一起推到搜索机即可，不需要 book-index：

```bash
# 搜索机上（已升到 0.1.7、代码在 /opt/guji-text-search）
sudo install -o guji-search -g guji-search -m 644 /opt/guji-text-search/engines/manticore/deploy/book_meta.json /var/lib/guji-text-search/data/book_meta.json
sudo systemctl restart guji-text-search          # 引擎启动时才加载
TOKEN=$(sudo sed -n 's/^GUJI_SEARCH_TOKEN=//p' /etc/guji-text-search.env)
curl -s -H "X-FT-Token: $TOKEN" localhost:8765/v1/capabilities | grep -o '原典加分'    # 有输出才算加载成功
curl -s -H "X-FT-Token: $TOKEN" 'localhost:8765/v1/search?q=%E5%AD%B8%E8%80%8C%E6%99%82%E7%BF%92%E4%B9%8B%E4%B8%8D%E4%BA%A6%E8%AA%AA%E4%B9%8E&limit=3&per_book=1' \
  | python3 -c "import sys,json;print([g['book_id'] for g in json.load(sys.stdin)['groups']])"   # 第一本应是 d59f1iopaku8（論語）
```

**以后换语料或 book-index 更新后重新生成**（在美国机，不要把 book-index 整个推去搜索机，它有 8 GB）：

```bash
git clone --depth 1 https://github.com/open-guji/book-index && B=$(git -C book-index rev-parse --short HEAD)
python3 -m guji_manticore.bookmeta --ids <book-text>/index/texts --out book_meta.json --book-index book-index --source "book-index@$B"   # 约 3–5 分钟
```

脚本末行打印 `book_meta.json: N/M 部书有时代或作者年`，期望 N/M 在 90% 以上。

## 6·附 书目与标题树（引擎 0.7.0，规范 0.8.0–0.9.0）
书目（`author`／`title` 筛选、`catalog`、`books`）、标题链 `path`、`target=headings` 都要**按 §2 用 `--book-index` 整库重建**（段库与索引都换，约 40–60 分钟；可以另建一个数据目录，建好再切过去）。不重建也能升级程序：旧数据上这些功能自动关闭，`capabilities` 里 `catalog` 为 `false`、`targets` 只有 `passages`，其余结果不变。

## 日志（12-07 起）

- 服务默认每个 `/v1/*` 请求向 stdout 写一行 JSON（`kind=ft_req`：path、status、ms＝引擎耗时、wait_ms＝排队、mode、qlen、hits、books、capped、err；慢于 2 秒带 `slow=true`）。**不含查询词，不含客户端地址。** `/healthz` 不记。关掉用 `--no-request-log`。
- 看：`sudo journalctl -u guji-text-search -o cat | grep ft_req | tail`；慢查询：`... | grep '"slow":true'`。
- journald 限额（机器上配一次，**生产机由 Deploy 做**）：`/etc/systemd/journald.conf.d/guji.conf` 写 `[Journal]` / `SystemMaxUse=500M` / `MaxRetentionSec=30day`，然后 `systemctl restart systemd-journald`。
- 方案见项目文件 `web-logging/网站日志方案-v0.1.md`。
- 启动与退出各写一行 `kind=ft_life`（`event=start|stop`，带 pid、引擎版本；stop 带 `reason`：SIGTERM／SIGINT／searchd_exited）。数重启：`journalctl -u guji-text-search -o cat | grep ft_life`；有 start 没有前一个 stop，就是被强杀（如内存不足）。

## 7. 分层限流（0.4.0 起，给 Deploy 与 Web）

引擎默认开分层限流（规范 §4.7）：按读者 IP 的请求速率（2 次／秒，突发 10）、每分钟成本预算（60 点：一次普通搜索 5 点，单字、near、多短语更贵）、每人并发 2；同一 /24 网段共用 4 倍额度；全局 10 次／秒、600 点／分钟。被拒回 429（或全局满时 503），带 `Retry-After` 与 `RateLimit-*` 头。

- **谁不受限**：只带令牌、不带 `X-Forwarded-For` 的请求（MCP、live-check、跑分）不限；本机直连不带令牌时也不限。
- **读者怎么被限**：网站边缘函数转发时带上读者 IP（`X-Forwarded-For: <读者 IP>`，连同 `X-FT-Token`）。带令牌时引擎才采信这个头。**边缘函数还没转发这个头之前，所有读者请求都算「服务自己」，不受限**，与 0.3 行为相同；要启用按读者限流，需要 Web 在 `/api/fulltext` 里加这个头。
- 关掉：服务参数加 `--no-limits`。前面另有本机反向代理时用 `--trusted-proxy <网段>` 指明它。
- 查看：`curl -s -H "X-FT-Token: $TOKEN" -H "X-Forwarded-For: 1.2.3.4" localhost:8765/v1/limits`。
