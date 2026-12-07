"""HTTP 服务：/v1/search、/v1/fetch、/v1/list、/v1/capabilities，另有 /healthz。

    python -m guji_manticore.server --data DATA [--port 19309] [--searchd http://127.0.0.1:19308] [--concurrency 2]

并发受限：同时最多 concurrency 个查询，排队超过 queue 个直接回 busy（503），护住小内存机器。
请求日志：make_server(log=...) 给了就每个 /v1/* 请求记一行 JSON（见 _log_line）：只记摘要，**不记查询词本身**（只记长度），
慢查询（>= SLOW_MS）带 slow=true，journald 里 grep 即可。healthz 不记。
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


SLOW_MS = 2000


def _log_line(path, params, status, body, ms, queued_ms):
    """一行摘要，供 journald／日志聚合；不含查询词、不含客户端地址（令牌后面是边缘函数，地址没意义）。"""
    rec = {'ts': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'kind': 'ft_req', 'path': path,
           'status': status, 'ms': ms, 'wait_ms': queued_ms}
    if path == '/v1/search':
        q = params.get('q') or ''
        rec['mode'] = params.get('mode') or 'plain'
        rec['qlen'] = len(q) if isinstance(q, str) else None
        tot = body.get('total') if isinstance(body, dict) else None
        if isinstance(tot, dict):
            rec['hits'] = tot.get('passages')
            rec['books'] = tot.get('books')
            rec['capped'] = bool(tot.get('capped'))
    err = body.get('error') if isinstance(body, dict) else None
    if isinstance(err, dict):
        rec['err'] = err.get('code')
    if ms >= SLOW_MS:
        rec['slow'] = True
    return json.dumps(rec, ensure_ascii=False, separators=(',', ':'))


def make_server(engine, host='127.0.0.1', port=19309, concurrency=2, queue=8, cors=False, token=None, log=None):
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

        def _authorized(self):
            if not token:
                return True
            got = self.headers.get('X-FT-Token') or ''
            auth = self.headers.get('Authorization') or ''
            if not got and auth.startswith('Bearer '):
                got = auth[7:]
            return hmac.compare_digest(got.encode(), token.encode())

        def _run(self, path, params):
            if path == '/healthz':
                return self._send(200, {'ok': True, 'versions': engine.versions()})
            if not self._authorized():
                return self._send(404, {'error': {'code': 'not_found', 'message': '没有这个地址'}})
            with lock:
                if waiting[0] >= queue:
                    return self._send(503, {'error': {'code': 'busy', 'message': '排队已满，请稍后再试'}})
                waiting[0] += 1
            t0 = time.monotonic()
            try:
                with slots:
                    t1 = time.monotonic()
                    status, body = engine.handle(path, params)
                    t2 = time.monotonic()
                    self._send(status, body)
                if log:
                    try:
                        log(_log_line(path, params, status, body, int((t2 - t1) * 1000), int((t1 - t0) * 1000)))
                    except Exception:  # 日志失败绝不影响请求
                        pass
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
    srv = make_server(eng, a.host, a.port, a.concurrency, a.queue, token=os.environ.get('GUJI_SEARCH_TOKEN') or None,
                      log=lambda line: print(line, flush=True))
    print(f'listening http://{a.host}:{a.port}', flush=True)
    srv.serve_forever()


if __name__ == '__main__':
    main()
