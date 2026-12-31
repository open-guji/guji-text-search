"""HTTP 服务：/v1/search、/v1/fetch、/v1/list、/v1/capabilities，另有 /healthz（无令牌，只回 ok 与版本）与 /v1/health（要令牌，详细自检与近 5 分钟指标；另可配 GUJI_MONITOR_TOKEN，它只能读 /v1/health）。

    python -m guji_manticore.server --data DATA [--port 19309] [--searchd http://127.0.0.1:19308] [--concurrency 2]

并发受限：同时最多 concurrency 个查询，排队超过 queue 个直接回 busy（503），护住小内存机器。
请求日志：make_server(log=...) 给了就每个 /v1/search|fetch|list 请求记一行 JSON 摘要（_log_line）：不记查询词（只记长度）、不记客户端地址，慢于 SLOW_MS 带 slow=true。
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
from .limits import Limiter, Policy, Rejected, cost_of
from .metrics import Metrics, host_stats, process_stats


SLOW_MS = 2000


def _log_line(path, params, status, body, ms):
    """一行摘要，供 journald／日志聚合；不含查询词和客户端地址。"""
    rec = {'ts': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'kind': 'ft_req', 'path': path,
           'status': status, 'ms': ms}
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


def lifecycle_line(event, versions, **extra):
    """启动／退出各一行（kind=ft_life）：事后能数出进程被重启过几次、为什么退出。"""
    rec = {'ts': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'kind': 'ft_life', 'event': event,
           'pid': os.getpid(), 'engine': (versions or {}).get('engine')}
    rec.update(extra)
    return json.dumps(rec, ensure_ascii=False, separators=(',', ':'))


def make_server(engine, host='127.0.0.1', port=19309, concurrency=2, queue=8, cors=False, token=None, monitor_token=None,
                log=None, limiter=None):
    """limiter：limits.Limiter，给了就对 /v1/search、fetch、list、capabilities 分层限流并开 /v1/limits（规范 §4.7）。"""
    slots = threading.BoundedSemaphore(concurrency)
    metrics = Metrics()
    data_dir = Path(engine.store.path).parent
    waiting = [0]
    lock = threading.Lock()

    def _emit(path, params, status, body, ms):
        if log:
            try:
                log(_log_line(path, params, status, body, ms))
            except Exception:  # 日志失败绝不影响请求
                pass

    class H(BaseHTTPRequestHandler):
        def _send(self, status, body, headers=None):
            data = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            if cors:
                self.send_header('Access-Control-Allow-Origin', '*')
                self.send_header('Access-Control-Expose-Headers',
                                 'RateLimit-Limit, RateLimit-Remaining, RateLimit-Reset, Retry-After')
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
            ticket = None
            if limiter is not None:
                token_ok = bool(token) and hmac.compare_digest(self._given(), token.encode())
                ident = limiter.identify(self.client_address[0], self.headers.get('X-Forwarded-For'), token_ok)
                if path == '/v1/limits':
                    return self._send(200, limiter.policy(ident))
                try:
                    ticket = limiter.acquire(ident, cost_of(path, params))
                except Rejected as e:
                    metrics.record(path, e.status, 0, e.code)
                    _emit(path, params, e.status, {'error': {'code': e.code}}, 0)
                    return self._send(e.status, {'error': {'code': e.code, 'message': str(e)}}, e.headers)
            try:
                return self._serve(path, params, ticket.headers if ticket else None)
            finally:
                if ticket:
                    ticket.release()
                engine.store.close_local()

        def _serve(self, path, params, extra):
            t0 = time.monotonic()
            with lock:
                if waiting[0] >= queue:
                    metrics.record(path, 503, 0, 'busy')
                    _emit(path, params, 503, {'error': {'code': 'busy'}}, 0)
                    return self._send(503, {'error': {'code': 'busy', 'message': '排队已满，请稍后再试'}},
                                      {**(extra or {}), 'Retry-After': '2'})
                waiting[0] += 1
            try:
                with slots:
                    status, body = engine.handle(path, params)
                ms = int((time.monotonic() - t0) * 1000)
                metrics.record(path, status, ms, body.get('error', {}).get('code') if status != 200 else None)
                _emit(path, params, status, body, ms)
                self._send(status, body, extra)
            finally:
                with lock:
                    waiting[0] -= 1

        def _health(self):
            """详细自检（要令牌）：searchd、索引完整性、排队、近 5 分钟请求与延迟、主机资源。ok = searchd 通且索引完整。"""
            h = engine.health()
            proc, data_mb = process_stats(data_dir)
            h['data_mb'] = data_mb
            try:
                h['build_seconds'] = json.loads((data_dir / 'build.json').read_text())
            except (OSError, ValueError):
                h['build_seconds'] = None
            with lock:
                w = waiting[0]
            queue_info = {'waiting': w, 'queue_max': queue, 'concurrency': concurrency}
            return 200, {'ok': h['searchd'] == 'ok' and h['index_complete'], 'versions': engine.versions(),
                         'index': h, 'queue': queue_info, 'requests': metrics.snapshot(), 'host': host_stats(data_dir),
                         'process': proc}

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
    ap.add_argument('--no-limits', action='store_true', help='关掉分层限流（规范 §4.7）')
    ap.add_argument('--trusted-proxy', action='append', default=[],
                    help='可采信 X-Forwarded-For 的反向代理网段，可多次；默认只有本机。带服务令牌的请求总是采信')
    a = ap.parse_args(argv)
    pol = Policy(trusted_proxies=tuple(a.trusted_proxy) or Policy().trusted_proxies)
    eng = Engine(a.data / 'store.sqlite', a.searchd, budget_s=a.budget, manticore_version=a.manticore_version,
                     site_url=a.site_url or None)
    srv = make_server(eng, a.host, a.port, a.concurrency, a.queue, token=os.environ.get('GUJI_SEARCH_TOKEN') or None,
                      monitor_token=os.environ.get('GUJI_MONITOR_TOKEN') or None,
                      log=lambda line: print(line, flush=True), limiter=None if a.no_limits else Limiter(pol))
    print(lifecycle_line('start', eng.versions(), host=a.host, port=a.port), flush=True)
    print(f'listening http://{a.host}:{a.port}', flush=True)
    try:
        srv.serve_forever()
    finally:
        print(lifecycle_line('stop', eng.versions(), reason='exit'), flush=True)


if __name__ == '__main__':
    main()
