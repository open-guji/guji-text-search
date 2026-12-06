import json
import time
import urllib.error
import urllib.parse
import urllib.request


class Client:
    def __init__(self, base, timeout=120, headers=None):
        self.base = base.rstrip('/')
        self.timeout = timeout
        self.headers = dict(headers or {})
        self.calls = 0

    def get(self, path, params=None):
        """返回 (状态码, 响应体, 耗时毫秒)。"""
        q = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v is not None})
        url = f'{self.base}{path}' + (f'?{q}' if q else '')
        t = time.perf_counter()
        self.calls += 1
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=self.headers), timeout=self.timeout) as r:
                status, data = r.status, r.read()
        except urllib.error.HTTPError as e:
            status, data = e.code, e.read()
        ms = (time.perf_counter() - t) * 1000
        try:
            body = json.loads(data)
        except ValueError:
            body = {'_raw': data[:200].decode('utf-8', 'replace')}
        return status, body, ms

    def search(self, **params):
        return self.get('/v1/search', params)

    def walk(self, max_pages=100000, **params):
        """按游标翻完一次搜索，产出每页 (状态, 响应体)。出错即停。"""
        cursor = None
        for _ in range(max_pages):
            status, body, _ = self.search(**params, cursor=cursor)
            yield status, body
            if status != 200:
                return
            cursor = body.get('next_cursor')
            if not cursor:
                return
        raise RuntimeError('翻页超过上限，游标可能不前进')
