"""Schema 本身合法；样例与朴素引擎的输出都符合 Schema。"""
import json

import pytest
from jsonschema import Draft202012Validator

from conftest import API, SCHEMAS

RESPONSE_SCHEMA = {'/v1/search': 'search-response.json', '/v1/fetch': 'fetch-response.json',
                   '/v1/list': 'list-response.json', '/v1/capabilities': 'capabilities.json'}


@pytest.mark.parametrize('name', sorted(SCHEMAS))
def test_schema_valid(name):
    Draft202012Validator.check_schema(SCHEMAS[name])


@pytest.mark.parametrize('path', sorted((API / 'examples').glob('*.json')), ids=lambda p: p.stem)
def test_examples(path, validator, index):
    doc = json.loads(path.read_text())
    schema = 'error.json' if doc['status'] >= 400 else RESPONSE_SCHEMA[doc['request']['path']]
    validator(schema).validate(doc['response'])
    # 样例必须是当前参考实现的输出（改了实现要重跑 tools/make_examples.py）
    assert index.handle(doc['request']['path'], doc['request']['params']) == (doc['status'], doc['response'])


QUERIES = ['學而時習之', '学而时习之', '學而習之', '學而時學之', '不亦', '之', '三人行必有我師', 'xyz', '學']


@pytest.mark.parametrize('q', QUERIES)
@pytest.mark.parametrize('mode', ['plain', 'exact', 'near'])
@pytest.mark.parametrize('group', ['book', 'none'])
def test_search_output_valid(q, mode, group, validator, index):
    status, body = index.handle('/v1/search', {'q': q, 'mode': mode, 'group': group, 'limit': 2})
    assert status == 200
    validator('search-response.json').validate(body)


def test_request_schema(validator):
    v = validator('search-request.json')
    v.validate({'q': '學', 'mode': 'near', 'books': ['d59df01avcw0'], 'limit': 50})
    assert not v.is_valid({'q': '學', 'limit': 51})
    assert not v.is_valid({'q': '學', 'mode': 'fuzzy'})
