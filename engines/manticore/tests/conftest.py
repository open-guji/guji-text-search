import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = json.loads((ROOT / 'api/tests/fixtures/corpus.json').read_text())
BIN = os.environ.get('MANTICORE_BIN')


def write_tree(text, corpus):
    (text / 'index/texts').mkdir(parents=True)
    (text / 'index/texts/a.json').write_text(json.dumps({b: {} for b in corpus}))
    for book, eds in corpus.items():
        t = book[-3:]
        for ed, chs in eds.items():
            d = text / 'Work' / t[0] / t[1] / t[2] / book / ed
            d.mkdir(parents=True)
            for ch, md in chs.items():
                (d / f'{ch}.md').write_text(md)


@pytest.fixture(scope='session')
def built(tmp_path_factory):
    if not BIN:
        pytest.skip('设 MANTICORE_BIN 指向 Manticore 的 usr/bin 才跑')
    tmp = tmp_path_factory.mktemp('mt')
    write_tree(tmp / 'book-text', FIXTURE)
    port = 19400 + os.getpid() % 500
    from guji_manticore import build
    build.main(['all', '--text-root', str(tmp / 'book-text'), '--commit', 'fixture0', '--data', str(tmp / 'data'),
                '--bin', BIN, '--port', str(port), '--jobs', '1'])
    return tmp, port


@pytest.fixture(scope='session')
def service(built):
    tmp, port = built
    from guji_manticore.engine import Engine
    from guji_manticore.searchd import Searchd
    from guji_manticore.server import make_server
    sd = Searchd(tmp / 'data', BIN, port).__enter__()
    eng = Engine(tmp / 'data/store.sqlite', sd.endpoint, budget_s=10)
    srv = make_server(eng, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield tmp, eng, f'http://127.0.0.1:{srv.server_address[1]}'
    srv.shutdown()
    sd.__exit__(None, None, None)
