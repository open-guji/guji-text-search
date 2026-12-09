"""在同一个 systemd cgroup 里一起跑 searchd 与 HTTP 服务；任一退出则整体退出，由 systemd 重启。

    python -m guji_manticore.supervise --data DATA --bin MANTICORE_BIN [--port 19309] [--budget 4]
"""
import argparse
import os
import signal
import sys
import threading
from pathlib import Path

from .engine import Engine
from .searchd import Searchd
from .server import lifecycle_line, make_server


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', type=Path, required=True)
    ap.add_argument('--bin', required=True)
    ap.add_argument('--searchd-port', type=int, default=19308)
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=19309)
    ap.add_argument('--budget', type=float, default=4.0)
    ap.add_argument('--finish', type=float, default=60.0, help='超预算后后台继续复核、算完缓存的上限秒数')
    ap.add_argument('--concurrency', type=int, default=1)
    ap.add_argument('--queue', type=int, default=4)
    ap.add_argument('--manticore-version', default='')
    ap.add_argument('--site-url', default='https://www.openguji.com', help='阅读页链接的站点；空串则不出 url')
    ap.add_argument('--no-request-log', action='store_true', help='不输出请求摘要日志（默认每个 /v1/* 一行 JSON 到 stdout，即 journald）')
    a = ap.parse_args(argv)
    stop = threading.Event()
    why = []   # 退出原因：收到的信号名，或 searchd 意外退出
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda n, _f: (why.append(signal.Signals(n).name), stop.set()))
    with Searchd(a.data, a.bin, a.searchd_port) as sd:
        eng = Engine(a.data / 'store.sqlite', sd.endpoint, budget_s=a.budget, finish_s=a.finish, manticore_version=a.manticore_version,
                     site_url=a.site_url or None)
        srv = make_server(eng, a.host, a.port, a.concurrency, a.queue, token=os.environ.get('GUJI_SEARCH_TOKEN') or None,
                          monitor_token=os.environ.get('GUJI_MONITOR_TOKEN') or None,
                          log=None if a.no_request_log else (lambda line: print(line, flush=True)))
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        print(lifecycle_line('start', eng.versions(), host=a.host, port=a.port), flush=True)
        print(f'listening http://{a.host}:{a.port}', flush=True)
        while not stop.wait(0.5):
            if sd.proc.poll() is not None:
                print('searchd 意外退出', file=sys.stderr)
                print(lifecycle_line('stop', eng.versions(), reason='searchd_exited', code=sd.proc.returncode), flush=True)
                srv.shutdown()
                sys.exit(1)
        print(lifecycle_line('stop', eng.versions(), reason=(why[0] if why else 'stop')), flush=True)
        srv.shutdown()


if __name__ == '__main__':
    main()
