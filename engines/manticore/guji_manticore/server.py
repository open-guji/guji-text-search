"""HTTP 服务：/v1/search、/v1/fetch、/v1/list、/v1/capabilities，另有 /healthz。

    python -m guji_manticore.server --data DATA [--port 19309] [--searchd http://127.0.0.1:19308] [--concurrency 2]

并发受限：同时最多 concurrency 个查询，排队超过 queue 个直接回 busy（503），护住小内存机器。
"""
import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from .engine import Engine


def make_server(engine, host='127.0.0.1', port=19309, concurrency=2, queue=8, cors=False):
    slots = threading.BoundedSemaphore(concurrency)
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

        def _run(self, path, params):
            if path == '/healthz':
                return self._send(200, {'ok': True, 'versions': engine.versions()})
            with lock:
                if waiting[0] >= queue:
                    return self._send(503, {'error': {'code': 'busy', 'message': '排队已满，请稍后再试'}})
                waiting[0] += 1
            try:
                with slots:
                    self._send(*engine.handle(path, params))
            finally:
                with lock:
                    waiting[0] -= 1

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
    srv = make_server(eng, a.host, a.port, a.concurrency, a.queue)
    print(f'listening http://{a.host}:{a.port}', flush=True)
    srv.serve_forever()


if __name__ == '__main__':
    main()
