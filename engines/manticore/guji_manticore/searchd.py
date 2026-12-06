"""起停 searchd，和走 HTTP /sql 的小客户端。"""
import json
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


class SqlError(RuntimeError):
    pass


class SqlTimeout(TimeoutError):
    pass


def sql(endpoint, query, timeout=10.0, raw=False):
    """执行一条 SQL，返回 data 行列表。带 warning 或 error 一律抛错，绝不把截断结果当完整结果。"""
    req = urllib.request.Request(endpoint.rstrip('/') + '/sql?mode=raw',
                                 data=urllib.parse.urlencode({'query': query}).encode())
    try:
        with urllib.request.urlopen(req, timeout=max(0.05, timeout)) as r:
            res = json.load(r)
    except TimeoutError as e:
        raise SqlTimeout(str(e))
    except urllib.error.HTTPError as e:
        raise SqlError(e.read()[:300].decode('utf-8', 'replace'))
    except (OSError, ValueError) as e:
        raise SqlError(str(e))
    if not isinstance(res, list) or not res:
        raise SqlError(str(res)[:300])
    row = res[0]
    msg = row.get('error') or row.get('warning')
    if msg:
        if 'time' in str(msg).lower():
            raise SqlTimeout(str(msg))
        raise SqlError(str(msg))
    return row if raw else row.get('data', [])


class Searchd:
    """上下文管理：起 searchd（前台子进程），等端口就绪，退出时停。"""

    def __init__(self, data, bindir, port=19308):
        self.data = Path(data)
        self.bin = str(Path(bindir) / 'searchd') if bindir else 'searchd'
        self.endpoint = f'http://127.0.0.1:{port}'
        self.proc = None

    def __enter__(self):
        self.proc = subprocess.Popen([self.bin, '--config', str(self.data / 'manticore.conf'), '--nodetach'],
                                     stdout=open(self.data / 'log/searchd.console.log', 'ab'), stderr=subprocess.STDOUT)
        deadline = time.time() + 120
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError('searchd 启动即退出，见 log/searchd.console.log')
            try:
                sql(self.endpoint, 'SHOW STATUS', timeout=2)
                return self
            except (SqlError, SqlTimeout):
                time.sleep(0.5)
        raise RuntimeError('searchd 两分钟内没就绪')

    def sql(self, q, raw=False):
        return sql(self.endpoint, q, timeout=600, raw=raw)

    def __exit__(self, *exc):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(60)
            except subprocess.TimeoutExpired:
                self.proc.kill()
