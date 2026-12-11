"""/healthz 与 /v1/health、指标：用桩引擎测，不需要 Manticore。"""
import json
import threading
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

from guji_manticore.metrics import Metrics
from guji_manticore.server import make_server


class StubEngine:
    store = SimpleNamespace(path=Path('/tmp/x/store.sqlite'))

    def __init__(self):
        self.searchd = 'ok'
        self.complete = True
        self.status = 200

    def versions(self):
        return {'spec': 's', 'engine': 'stub', 'corpus': 'c', 'normalizer': 'n'}

    def health(self):
        return {'searchd': self.searchd, 'index_complete': self.complete, 'passages_store': 10, 'passages_indexed': 10 if self.complete else 9}

    def handle(self, path, params):
        if self.status == 200:
            return 200, {'ok': 1}
        return self.status, {'error': {'code': 'timeout', 'message': 'x'}}


def _serve(eng, token=None, monitor_token=None):
    srv = make_server(eng, port=0, token=token, monitor_token=monitor_token)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f'http://127.0.0.1:{srv.server_address[1]}'


def _get(base, path, headers=None):
    req = urllib.request.Request(base + path, headers=headers or {})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def test_health_detail_needs_token_and_reports():
    eng = StubEngine()
    srv, base = _serve(eng, token='t')
    try:
        assert _get(base, '/healthz')[0] == 200
        assert _get(base, '/v1/health')[0] == 404
        for _ in range(3):
            _get(base, '/v1/search?q=a', {'X-FT-Token': 't'})
        eng.status = 504
        _get(base, '/v1/search?q=a', {'X-FT-Token': 't'})
        st, h = _get(base, '/v1/health', {'X-FT-Token': 't'})
        assert st == 200 and h['ok'] is True
        s = h['requests']['endpoints']['search']
        assert s['count'] == 4 and s['codes'] == {'200': 3, '504:timeout': 1}
        assert s['p50_ms'] is not None
        assert h['queue']['waiting'] == 0 and 'disk_free_mb' in h['host']
        assert h['process']['http_rss_mb'] > 0 and 'searchd_rss_mb' in h['process']   # 给 S6 报告
        assert h['index']['build_seconds'] is None and h['index']['data_mb'] == {}
        eng.searchd = 'down'
        assert _get(base, '/v1/health', {'X-FT-Token': 't'})[1]['ok'] is False
        eng.searchd, eng.complete = 'ok', False
        assert _get(base, '/v1/health', {'X-FT-Token': 't'})[1]['ok'] is False
    finally:
        srv.shutdown()


def test_metrics_window_and_percentiles():
    t = [0.0]
    m = Metrics(clock=lambda: t[0])
    for ms in (10, 20, 30, 40, 100):
        m.record('/v1/search', 200, ms)
    t[0] = 1000.0                       # 窗口外的旧样本不计
    m.record('/v1/fetch', 200, 5)
    snap = m.snapshot()
    assert list(snap['endpoints']) == ['fetch'] and snap['requests_total'] == 6
    t[0] = 1001.0
    for ms in range(1, 101):
        m.record('/v1/search', 200, ms)
    s = m.snapshot()['endpoints']['search']
    assert s['count'] == 100 and s['p50_ms'] in (50, 51) and s['p95_ms'] in (95, 96) and s['max_ms'] == 100


def test_monitor_token_only_reads_health():
    srv, base = _serve(StubEngine(), token='t', monitor_token='m')
    try:
        assert _get(base, '/v1/health', {'X-FT-Token': 'm'})[0] == 200
        assert _get(base, '/v1/health', {'Authorization': 'Bearer m'})[0] == 200
        assert _get(base, '/v1/search?q=a', {'X-FT-Token': 'm'})[0] == 404
        assert _get(base, '/v1/health', {'X-FT-Token': 'x'})[0] == 404
        assert _get(base, '/v1/search?q=a', {'X-FT-Token': 't'})[0] == 200
    finally:
        srv.shutdown()


def test_last_24h_bad_minutes_and_lifecycle():
    import json as _j
    from guji_manticore.server import lifecycle_line
    t = [1_000_000.0]
    m = Metrics(wall=lambda: t[0])
    m.record('/v1/search', 200, 5)
    t[0] += 60
    m.record('/v1/search', 504, 7000, 'timeout')
    m.record('/v1/search', 504, 7000, 'timeout')
    m.record('/v1/search', 503, 0, 'busy')
    d = m.snapshot()['last_24h']
    assert d['requests'] == 4 and d['errors_5xx'] == 3 and d['bad_minutes_total'] == 1
    assert d['bad_minutes'][0]['errors'] == {'504:timeout': 2, '503:busy': 1}
    t[0] += 90000                       # 超过 24 小时的旧分钟不再计入
    m.record('/v1/search', 200, 5)
    d = m.snapshot()['last_24h']
    assert d['requests'] == 1 and d['errors_5xx'] == 0 and d['bad_minutes'] == []
    rec = _j.loads(lifecycle_line('stop', {'engine': 'e'}, reason='SIGTERM'))
    assert rec['kind'] == 'ft_life' and rec['event'] == 'stop' and rec['reason'] == 'SIGTERM'
