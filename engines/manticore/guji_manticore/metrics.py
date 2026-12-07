"""服务自身的运行指标：近 N 分钟的请求数、各状态码数、延迟分位数，以及主机资源。

只在内存里记（环形缓冲，不落盘、不含查询内容），给 /v1/health 用；网站监控（open-guji-monitor）与运维看板读它。
"""
import os
import shutil
import threading
import time
from collections import deque

WINDOW_S = 300           # 统计窗口：近 5 分钟
MAX_SAMPLES = 5000       # 缓冲上限，防止被刷爆
ENDPOINTS = ('search', 'fetch', 'list', 'other')


def _pct(sorted_vals, p):
    if not sorted_vals:
        return None
    i = min(len(sorted_vals) - 1, int(round(p * (len(sorted_vals) - 1))))
    return sorted_vals[i]


class Metrics:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.started = clock()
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

    def snapshot(self):
        now = self.clock()
        with self.lock:
            recent = [s for s in self.samples if now - s[0] <= WINDOW_S]
            total = self.total
        out = {'uptime_s': int(now - self.started), 'requests_total': total, 'window_s': WINDOW_S, 'endpoints': {}}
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
