"""用朴素参考引擎在样例语料上生成 api/examples/*.json。改了参考实现或规范后重跑：

    python api/tools/make_examples.py
"""
import json
import sys
from pathlib import Path

API = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API / 'reference'))
from guji_search_ref.naive import NaiveIndex  # noqa: E402

CASES = [
    ('search-plain', '/v1/search', {'q': '学而时习之'}),
    ('search-exact', '/v1/search', {'q': '學而時習之', 'mode': 'exact'}),
    ('search-near', '/v1/search', {'q': '學而習之', 'mode': 'near', 'group': 'none', 'limit': 3}),
    ('search-terms', '/v1/search', {'q': '學而 -子曰', 'group': 'none', 'limit': 3}),
    ('search-filter', '/v1/search', {'q': '學而', 'period': 'song,ming', 'sort': 'order'}),
    ('search-catalog', '/v1/search', {'q': '论语'}),
    ('search-author', '/v1/search', {'q': '學而', 'author': '朱熹'}),
    ('search-headings', '/v1/search', {'q': '學而', 'target': 'headings'}),
    ('search-near-short', '/v1/search', {'q': '學而', 'mode': 'near', 'books': 'd59df01avcw0'}),
    ('fetch', '/v1/fetch', {'id': 'guji:d59df01avcw0.default:001.1@學而時習之[1]', 'context': 1}),
    ('list', '/v1/list', {'book': 'd59df01avcw0'}),
    ('capabilities', '/v1/capabilities', {}),
    ('error-bad-query', '/v1/search', {'q': '，。！'}),
    ('error-not-found', '/v1/fetch', {'id': 'guji:d59df01avcw0.default:009.0'}),
]


def main():
    meta = json.loads((API / 'tests/fixtures/book_meta.json').read_text())
    idx = NaiveIndex(json.loads((API / 'tests/fixtures/corpus.json').read_text()), snapshot='fixture@1', bookmeta=meta,
                     bookinfo=json.loads((API / 'tests/fixtures/bookinfo.json').read_text()))
    out = API / 'examples'
    out.mkdir(exist_ok=True)
    for name, path, params in CASES:
        status, body = idx.handle(path, params)
        doc = {'request': {'path': path, 'params': params}, 'status': status, 'response': body}
        (out / f'{name}.json').write_text(json.dumps(doc, ensure_ascii=False, indent=2) + '\n')
        print(name, status)


if __name__ == '__main__':
    main()
