"""把朴素参考引擎挂成 HTTP 服务（只给测试和本地对拍用）。

    python -m guji_search_ref.serve --corpus corpus.json --port 8790
    python -m guji_search_ref.serve --text-root /path/to/book-text --books d59df01avcw0,...

corpus.json 格式同 NaiveIndex：{book_id: {edition: {chapter: markdown}}}。
"""
import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from .naive import NaiveIndex
from .text import read_chapter


def load_tree(root, books=None):
    """从 book-text 检出读语料（Work/ 或 Book/ 下各书各版本的 *.md）。"""
    root = Path(root)
    corpus = {}
    for top in ('Work', 'Book'):
        for d in sorted((root / top).glob('*/*/*/*')):
            if books and d.name not in books:
                continue
            for ed in sorted(p for p in d.iterdir() if p.is_dir()):
                chs = {f.stem: read_chapter(f.read_bytes()) for f in sorted(ed.glob('*.md'))}
                if chs:
                    corpus.setdefault(d.name, {})[ed.name] = chs
    return corpus


def make_server(index, host='127.0.0.1', port=0):
    class H(BaseHTTPRequestHandler):
        def _send(self, status, body):
            data = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            u = urlsplit(self.path)
            self._send(*index.handle(u.path, dict(parse_qsl(u.query, keep_blank_values=True))))

        def do_POST(self):
            u = urlsplit(self.path)
            n = int(self.headers.get('Content-Length') or 0)
            try:
                params = json.loads(self.rfile.read(n) or b'{}')
            except ValueError:
                return self._send(400, {'error': {'code': 'bad_query', 'message': '请求体不是 JSON'}})
            self._send(*index.handle(u.path, params))

        def log_message(self, *a):
            pass

    return ThreadingHTTPServer((host, port), H)


def start_background(index):
    """起在随机端口的后台线程，返回 (server, base_url)。"""
    srv = make_server(index)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f'http://127.0.0.1:{srv.server_address[1]}'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--corpus', type=Path)
    ap.add_argument('--text-root', type=Path)
    ap.add_argument('--books', default='')
    ap.add_argument('--snapshot', default='local')
    ap.add_argument('--port', type=int, default=8790)
    a = ap.parse_args()
    if a.corpus:
        corpus = json.loads(a.corpus.read_text())
    else:
        corpus = load_tree(a.text_root, set(filter(None, a.books.split(','))) or None)
    srv = make_server(NaiveIndex(corpus, snapshot=a.snapshot), port=a.port)
    print(f'listening http://127.0.0.1:{a.port}', flush=True)
    srv.serve_forever()


if __name__ == '__main__':
    main()
