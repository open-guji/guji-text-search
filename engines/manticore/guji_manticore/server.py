"""HTTP 服务：/v1/search、/v1/fetch、/v1/list、/v1/capabilities，另有 /healthz（无令牌，只回 ok 与版本）与 /v1/health（要令牌，详细自检与近 5 分钟指标；另可配 GUJI_MONITOR_TOKEN，它只能读 /v1/health）。

    python -m guji_manticore.server --data DATA [--port 19309] [--searchd http://127.0.0.1:19308] [--concurrency 2]

并发受限：同时最多 concurrency 个查询，排队超过 queue 个直接回 busy（503），护住小内存机器。
令牌：环境变量 GUJI_SEARCH_TOKEN 有值时，/v1/* 要带请求头 X-FT-Token（或 Authorization: Bearer）且一致，否则一律 404，
不暴露服务在不在；/healthz 不要令牌。服务对公网开端口时必须配。
"""
import argparse
import hmac
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from .engine import Engine
from .metrics import Metrics, host_stats


def make_server(engine, host='127.0.0.1', port=19309, concurrency=2, queue=8, cors=False, token=None, monitor_token=None):
    slots = threading.BoundedSemaphore(concurrency)
    metrics = Metrics()
    data_dir = Path(engine.store.path).parent
    waiting = [0]
    lock = threading.Lock()

    class H(BaseHTTPRequestHandler):
        def _send(self, status, body):
            data = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            if cors:
                self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            self.wfile.write(data)

        def _given(self):
            got = self.headers.get('X-FT-Token') or ''
            auth = self.headers.get('Authorization') or ''
            if not got and auth.startswith('Bearer '):
                got = auth[7:]
            return got.encode()

        def _authorized(self, path=''):
            if not token:
                return True
            got = self._given()
            if hmac.compare_digest(got, token.encode()):
                return True
            # 监控令牌只认 /v1/health：泄露了也搜不了正文
            return bool(monitor_token) and path == '/v1/health' and hmac.compare_digest(got, monitor_token.encode())

        def _run(self, path, params):
            if path == '/healthz':
                return self._send(200, {'ok': True, 'versions': engine.versions()})
            if not self._authorized(path):
                return self._send(404, {'error': {'code': 'not_found', 'message': '没有这个地址'}})
            if path == '/v1/health':
                return self._send(*self._health())
            t0 = time.monotonic()
            with lock:
                if waiting[0] >= queue:
                    metrics.record(path, 503, 0, 'busy')
                    return self._send(503, {'error': {'code': 'busy', 'message': '排队已满，请稍后再试'}})
                waiting[0] += 1
            try:
                with slots:
                    status, body = engine.handle(path, params)
                metrics.record(path, status, int((time.monotonic() - t0) * 1000),
                               body.get('error', {}).get('code') if status != 200 else None)
                self._send(status, body)
            finally:
                with lock:
                    waiting[0] -= 1

        def _health(self):
            """详细自检（要令牌）：searchd、索引完整性、排队、近 5 分钟请求与延迟、主机资源。ok = searchd 通且索引完整。"""
            h = engine.health()
            with lock:
                w = waiting[0]
            queue_info = {'waiting': w, 'queue_max': queue, 'concurrency': concurrency}
            return 200, {'ok': h['searchd'] == 'ok' and h['index_complete'], 'versions': engine.versions(),
                         'index': h, 'queue': queue_info, 'requests': metrics.snapshot(), 'host': host_stats(data_dir)}

        def do_GET(self):
            u = urlsplit(self.path)
            self._run(u.path, dict(parse_qsl(u.query, keep_blank_values=True)))

        def do_POST(self):
            u = urlsplit(self.path)
            n = int(self.headers.get('Content-Length') or 0)
            try:
                params = json.loads(self.rfile.read(n) or b'{}')
            except ValueError:
                return self._send(400, {'error': {'code': 'bad_query', 'message': '请求体不是 JSON'}})
            self._run(u.path, params)

        def log_message(self, *a):
            pass

    return ThreadingHTTPServer((host, port), H)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', type=Path, required=True)
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=19309)
    ap.add_argument('--searchd', default='http://127.0.0.1:19308')
    ap.add_argument('--budget', type=float, default=4.0, help='exact/near 复核的时间预算（秒）')
    ap.add_argument('--concurrency', type=int, default=2)
    ap.add_argument('--queue', type=int, default=8)
    ap.add_argument('--manticore-version', default='')
    ap.add_argument('--site-url', default='https://www.openguji.com', help='阅读页链接的站点；空串则不出 url')
    a = ap.parse_args(argv)
    eng = Engine(a.data / 'store.sqlite', a.searchd, budget_s=a.budget, manticore_version=a.manticore_version,
                     site_url=a.site_url or None)
    srv = make_server(eng, a.host, a.port, a.concurrency, a.queue, token=os.environ.get('GUJI_SEARCH_TOKEN') or None,
                      monitor_token=os.environ.get('GUJI_MONITOR_TOKEN') or None)
    print(f'listening http://{a.host}:{a.port}', flush=True)
    srv.serve_forever()


if __name__ == '__main__':
    main()
