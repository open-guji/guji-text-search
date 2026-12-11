import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

API = Path(__file__).resolve().parents[1]
SCHEMAS = {p.name: json.loads(p.read_text()) for p in (API / 'schema').glob('*.json')}


@pytest.fixture(scope='session')
def registry():
    return Registry().with_resources(
        (s['$id'], Resource.from_contents(s)) for s in SCHEMAS.values())


@pytest.fixture(scope='session')
def validator(registry):
    def make(name):
        return Draft202012Validator(SCHEMAS[name], registry=registry)
    return make


@pytest.fixture(scope='session')
def index():
    from guji_search_ref.naive import NaiveIndex
    return NaiveIndex(json.loads((API / 'tests/fixtures/corpus.json').read_text()), snapshot='fixture@1',
                      bookmeta=json.loads((API / 'tests/fixtures/book_meta.json').read_text()),
                      bookinfo=json.loads((API / 'tests/fixtures/bookinfo.json').read_text()))
