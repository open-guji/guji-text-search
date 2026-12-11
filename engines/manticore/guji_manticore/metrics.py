"""服务自身的运行指标：近 N 分钟的请求数、各状态码数、延迟分位数，以及主机资源。

只在内存里记（环形缓冲，不落盘、不含查询内容），给 /v1/health 用；网站监控（open-guji-monitor）与运维看板读它。
"""
import os
import shutil
import threading
import time
from collections import deque

WINDOW_S = 300           # 统计窗口：近 5 分钟
DAY_S = 86400            # 24 小时错误回溯：每分钟一格，只记总数与 5xx 的状态码分布
MAX_BAD_MINUTES = 120    # 回溯里最多列出多少个有 5xx 的分钟（取最近的）
MAX_SAMPLES = 5000       # 缓冲上限，防止被刷爆
ENDPOINTS = ('search', 'fetch', 'list', 'other')


def _pct(sorted_vals, p):
    if not sorted_vals:
        return None
    i = min(len(sorted_vals) - 1, int(round(p * (len(sorted_vals) - 1))))
    return sorted_vals[i]


class Metrics:
    def __init__(self, clock=time.monotonic, wall=time.time):
        self.clock = clock
        self.wall = wall
        self.started = clock()
        self.started_wall = wall()
        self.minutes = {}   # 分钟（unix 秒 // 60）→ [请求数, {5xx 状态码[:原因]: 次数}]，只留 24 小时
        self.lock = threading.Lock()
        self.samples = deque(maxlen=MAX_SAMPLES)   # (t, endpoint, status, ms, code)
        self.total = 0

    @staticmethod
    def endpoint_of(path):
        name = path.rsplit('/', 1)[-1]
        return name if name in ('search', 'fetch', 'list') else 'other'

    def record(self, path, status, ms, code=None):
        with self.lock:
            self.samples.append((self.clock(), self.endpoint_of(path), status, ms, code))
            self.total += 1
            now = self.wall()
            m = self.minutes.setdefault(int(now // 60), [0, {}])
            m[0] += 1
            if status >= 500:
                key = f'{status}:{code}' if code else str(status)
                m[1][key] = m[1].get(key, 0) + 1
            if len(self.minutes) > DAY_S // 60 + 5:
                cut = int(now // 60) - DAY_S // 60
                for k in [k for k in self.minutes if k < cut]:
                    del self.minutes[k]

    def day_summary(self):
        """过去 24 小时：请求总数、5xx 总数，以及有 5xx 的分钟（最近 MAX_BAD_MINUTES 个）。
        用来分辨偶发（零星几个分钟）还是持续（连续多个分钟）。注意：进程重启后从零算，起点看 started_at。"""
        cut = int(self.wall() // 60) - DAY_S // 60
        with self.lock:
            rows = sorted((k, v[0], dict(v[1])) for k, v in self.minutes.items() if k >= cut)
        bad = [{'t': time.strftime('%Y-%m-%dT%H:%MZ', time.gmtime(k * 60)), 'n': n, 'errors': e} for k, n, e in rows if e]
        return {'requests': sum(r[1] for r in rows), 'errors_5xx': sum(sum(r[2].values()) for r in rows),
                'bad_minutes_total': len(bad), 'bad_minutes': bad[-MAX_BAD_MINUTES:]}

    def snapshot(self):
        now = self.clock()
        with self.lock:
            recent = [s for s in self.samples if now - s[0] <= WINDOW_S]
            total = self.total
        out = {'uptime_s': int(now - self.started), 'requests_total': total, 'window_s': WINDOW_S, 'endpoints': {},
               'started_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(self.started_wall)),
               'last_24h': self.day_summary()}
        for ep in ENDPOINTS:
            rs = [s for s in recent if s[1] == ep]
            if not rs:
                continue
            ms = sorted(s[3] for s in rs if s[2] == 200)
            codes = {}
            for s in rs:
                key = str(s[2]) if s[4] is None else f'{s[2]}:{s[4]}'
                codes[key] = codes.get(key, 0) + 1
            out['endpoints'][ep] = {'count': len(rs), 'codes': codes,
                                    'p50_ms': _pct(ms, 0.5), 'p95_ms': _pct(ms, 0.95), 'max_ms': ms[-1] if ms else None}
        return out


def host_stats(path):
    """磁盘剩余与内存（读 /proc，非 Linux 或读不到的项给 None）。"""
    out = {}
    try:
        du = shutil.disk_usage(path)
        out['disk_free_mb'] = du.free // 1048576
        out['disk_total_mb'] = du.total // 1048576
    except OSError:
        out['disk_free_mb'] = out['disk_total_mb'] = None
    mem = {}
    try:
        with open('/proc/meminfo') as f:
            for line in f:
                k, _, v = line.partition(':')
                if k in ('MemTotal', 'MemAvailable'):
                    mem[k] = int(v.split()[0]) // 1024
    except (OSError, ValueError):
        pass
    out['mem_total_mb'] = mem.get('MemTotal')
    out['mem_available_mb'] = mem.get('MemAvailable')
    try:
        out['load_1m'] = round(os.getloadavg()[0], 2)
    except (OSError, AttributeError):
        out['load_1m'] = None
    return out


def _rss_mb(pid='self'):
    try:
        with open(f'/proc/{pid}/status') as f:
            for line in f:
                if line.startswith('VmRSS:'):
                    return int(line.split()[1]) // 1024
    except (OSError, ValueError):
        return None
    return None


def _dir_mb(p):
    total = 0
    for root, _dirs, files in os.walk(p):
        for n in files:
            try:
                total += os.path.getsize(os.path.join(root, n))
            except OSError:
                pass
    return total // 1048576


def process_stats(data_dir):
    """本服务与 searchd 的常驻内存、数据目录各部分大小（给 /v1/health 与 S6 报告）。读不到的项给 None。"""
    searchd = None
    try:
        for pid in os.listdir('/proc'):
            if pid.isdigit():
                try:
                    with open(f'/proc/{pid}/comm') as f:
                        if f.read().strip() == 'searchd':
                            r = _rss_mb(pid)
                            searchd = (searchd or 0) + (r or 0)
                except OSError:
                    continue
    except OSError:
        pass
    data = {}
    for name in ('store.sqlite', 'rt', 'plain'):
        p = os.path.join(str(data_dir), name)
        if os.path.isdir(p):
            data[name] = _dir_mb(p)
        elif os.path.exists(p):
            data[name] = os.path.getsize(p) // 1048576
    return {'http_rss_mb': _rss_mb(), 'searchd_rss_mb': searchd}, data
