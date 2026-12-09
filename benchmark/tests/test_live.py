from guji_bench import live


class FakeClient:
    """按查询词给固定命中段数；'坏' 词回 503。"""
    def __init__(self, counts, bad=()):
        self.counts, self.bad = counts, set(bad)

    def get(self, path, params=None):
        q = params['q']
        if q in self.bad:
            return 503, {'error': 'upstream'}, 5.0
        return 200, {'total': {'passages': self.counts.get(q, 0), 'capped': False}}, 10.0


def _ds(tmp_path):
    (tmp_path / 'suites/S1-plain').mkdir(parents=True)
    (tmp_path / 'suites/S2-variants').mkdir(parents=True)
    (tmp_path / 'suites/S3-near').mkdir(parents=True)
    (tmp_path / 'suites/S1-plain/truth.tsv').write_text('query_id\tbook_id\tpassages\nQ1\tb1\t5\nQ1\tb2\t5\nQ2\tb1\t4\n')
    (tmp_path / 'suites/S1-plain/queries.jsonl').write_text('{"id":"Q1","q":"甲"}\n{"id":"Q2","q":"乙"}\n')
    (tmp_path / 'suites/S2-variants/groups.jsonl').write_text('{"id":"G1","expect":"same","status":"ok","queries":["丙","丙2"]}\n')
    (tmp_path / 'suites/S3-near/queries.jsonl').write_text('{"id":"N1","q":"丁","mode":"near"}\n')
    return tmp_path


def test_recall_variants_near_and_errors(tmp_path):
    ds = _ds(tmp_path)
    c = FakeClient({'甲': 10, '乙': 3, '丙': 7, '丙2': 7, '丁': 2})
    r = live.run('x', ds, n=2, day=0, client=c, sleep=lambda s: None)
    assert r['recall_n'] == 2 and r['recall_min'] == 0.75 and r['recall_median'] == 0.875
    assert r['variants_ok'] == 1 and r['variants_total'] == 1 and r['near_ok'] == 1
    assert r['low_recall'][0]['id'] == 'Q2' and not r['errors']
    c = FakeClient({'甲': 10, '乙': 4, '丙': 7, '丙2': 6, '丁': 2}, bad=['丁'])
    r = live.run('x', ds, n=2, day=0, client=c, sleep=lambda s: None)
    assert r['variants_ok'] == 0 and r['bad_groups'][0]['counts'] == [7, 6]
    assert r['near_ok'] == 0 and len(r['errors']) == 1


class FlakyClient(FakeClient):
    """'坏' 词第一次回 504、之后正常（偶发）；'死' 词一直 504（持续）。"""
    def __init__(self, counts, flaky=(), dead=()):
        super().__init__(counts)
        self.flaky, self.dead, self.seen = set(flaky), set(dead), set()

    def get(self, path, params=None):
        q = params['q']
        if q in self.dead or (q in self.flaky and q not in self.seen):
            self.seen.add(q)
            return 504, {'error': 'upstream'}, 7000.0
        return super().get(path, params)


def test_retry_5xx_splits_transient_and_persistent(tmp_path):
    ds = _ds(tmp_path)
    waits = []
    c = FlakyClient({'甲': 10, '乙': 4, '丙': 7, '丙2': 7, '丁': 2}, flaky=['甲'], dead=['丁'])
    r = live.run('x', ds, n=2, day=0, client=c, sleep=waits.append)
    assert [t['id'] for t in r['transient']] == ['Q1'] and r['transient'][0]['first'] == '504 upstream'
    assert len(r['errors']) == 1 and '重试仍 HTTP 504' in r['errors'][0]
    assert live.RETRY_WAIT_S in waits
    assert r['recall_n'] == 2   # 偶发的那条重试成功后仍计入召回
