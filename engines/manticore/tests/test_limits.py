"""分层限流（规范 §4.7）。单元部分不需要 Manticore；最后两条起真服务。"""
import json
import threading
import urllib.error
import urllib.request

import pytest

from guji_manticore.limits import Limiter, Policy, Rejected, Tier, cost_of


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def lim(**kw):
    clock = Clock()
    return Limiter(Policy(**kw), clock=clock), clock


def test_identity():
    l, _ = lim(trusted_proxies=('10.0.0.1/32',))
    # 不受信的对端：XFF 不采信
    assert l.identify('8.8.8.8', '1.2.3.4').key == '8.8.8.8'
    # 受信代理：取最右一个不是代理的地址（最左的可伪造）
    assert l.identify('10.0.0.1', '6.6.6.6, 1.2.3.4').key == '1.2.3.4'
    # 带服务令牌：有 XFF 按读者 IP 限，没有就是服务自己，不限
    assert l.identify('9.9.9.9', '1.2.3.4', token_ok=True).key == '1.2.3.4'
    assert l.identify('9.9.9.9', None, token_ok=True).tier.unlimited
    # 本机直连不限；同网段共用一个块
    assert l.identify('127.0.0.1').tier.unlimited
    assert l.identify('1.2.3.4').block == l.identify('1.2.3.99').block == '1.2.3.0/24'
    assert l.identify('2001:db8::1').block == '2001:db8::/56'


def test_rate_then_refill():
    l, clock = lim(anonymous=Tier('anonymous', rate_per_sec=1, burst=2, budget_per_min=1000))
    who = l.identify('1.2.3.4')
    for _ in range(2):
        l.acquire(who, 1).release()
    with pytest.raises(Rejected) as e:
        l.acquire(who, 1)
    assert e.value.status == 429 and e.value.code == 'rate_limited' and e.value.headers['Retry-After'] == '1'
    clock.t += 1.0
    l.acquire(who, 1).release()


def test_budget_makes_heavy_searches_cost_more():
    assert cost_of('/v1/search', {'q': '之'}) > cost_of('/v1/search', {'q': '學而時習之'})
    assert cost_of('/v1/search', {'q': '學而時習之', 'mode': 'near'}) > cost_of('/v1/search', {'q': '學而時習之'})
    assert cost_of('/v1/search', {'q': '學而 時習之 -子曰'}) > cost_of('/v1/search', {'q': '學而時習之'})
    assert cost_of('/v1/fetch', {}) == 1 and cost_of('/v1/capabilities', {}) == 0
    l, _ = lim(anonymous=Tier('anonymous', rate_per_sec=100, burst=100, budget_per_min=20))
    who = l.identify('1.2.3.4')
    for _ in range(2):
        l.acquire(who, cost_of('/v1/search', {'q': '學而時習之'})).release()   # 5 点
    with pytest.raises(Rejected) as e:
        l.acquire(who, cost_of('/v1/search', {'q': '之'}))                    # 8 点，只剩 10 点… 再一次就不够
        l.acquire(who, cost_of('/v1/search', {'q': '之'}))
    assert e.value.code == 'budget_exceeded' and int(e.value.headers['RateLimit-Remaining']) < 8


def test_concurrency_per_client():
    l, _ = lim(anonymous=Tier('anonymous', rate_per_sec=100, burst=100, budget_per_min=1000, max_concurrent=2))
    who = l.identify('1.2.3.4')
    a, b = l.acquire(who, 1), l.acquire(who, 1)
    with pytest.raises(Rejected) as e:
        l.acquire(who, 1)
    assert e.value.code == 'too_many_concurrent'
    a.release()
    l.acquire(who, 1).release()
    b.release()


def test_global_sheds_load_with_503():
    l, _ = lim(global_rate_per_sec=1, global_burst=3,
               anonymous=Tier('anonymous', rate_per_sec=100, burst=100, budget_per_min=1000))
    for i in range(3):
        l.acquire(l.identify(f'1.2.{i}.4'), 1).release()
    with pytest.raises(Rejected) as e:
        l.acquire(l.identify('5.6.7.8'), 1)
    assert e.value.status == 503 and e.value.code == 'busy'


def test_rejection_refunds_earlier_layers():
    l, _ = lim(anonymous=Tier('anonymous', rate_per_sec=100, burst=5, budget_per_min=4))
    who = l.identify('1.2.3.4')
    l.acquire(who, 4).release()        # 用完预算，请求桶剩 4
    for _ in range(3):
        with pytest.raises(Rejected) as e:
            l.acquire(who, 1)          # 预算不够：请求桶里先扣的那 1 个要退回
        assert e.value.code == 'budget_exceeded'
    assert l.clients[who.key].req.remaining == pytest.approx(4)


def test_network_block_shared():
    l, _ = lim(subnet_factor=2, anonymous=Tier('anonymous', rate_per_sec=0.001, burst=2, budget_per_min=1000))
    n = 0
    with pytest.raises(Rejected) as e:
        for i in range(10):
            l.acquire(l.identify(f'1.2.3.{i}'), 1).release()
            n += 1
    assert n == 4 and e.value.code == 'rate_limited'    # 每个地址 2 次，但整个 /24 共 4 次


def test_unlimited_and_policy():
    l, _ = lim()
    t = l.acquire(l.identify('127.0.0.1'), 10_000)
    assert t.headers == {}
    t.release()
    pol = l.policy(l.identify('1.2.3.4'))
    assert pol['you'] == {'tier': 'anonymous', 'unlimited': False, 'budget_remaining': 60}
    assert pol['costs']['search'] == 5 and '1.2.3.4' not in json.dumps(pol)


# ---------- 起真服务：429、响应头、/v1/limits、令牌 ----------
def _get(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, dict(r.headers), json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), json.load(e)


@pytest.fixture
def limited(service):
    from guji_manticore.server import make_server
    _, eng, _ = service
    l = Limiter(Policy(anonymous=Tier('anonymous', rate_per_sec=0.01, burst=2, budget_per_min=1000)))
    srv = make_server(eng, port=0, token='tok', limiter=l)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f'http://127.0.0.1:{srv.server_address[1]}'
    srv.shutdown()


def test_server_limits_readers_behind_token(limited):
    q = limited + '/v1/search?q=%E5%AD%B8%E8%80%8C'
    reader = {'X-FT-Token': 'tok', 'X-Forwarded-For': '1.2.3.4'}
    for _ in range(2):
        st, h, body = _get(q, reader)
        assert st == 200 and h['RateLimit-Limit'] == '1000;w=60' and 'RateLimit-Remaining' in h
    st, h, body = _get(q, reader)
    assert st == 429 and body['error']['code'] == 'rate_limited' and int(h['Retry-After']) >= 1
    # 另一个读者不受影响；服务自己（只带令牌）不限
    assert _get(q, {'X-FT-Token': 'tok', 'X-Forwarded-For': '5.6.7.8'})[0] == 200
    for _ in range(5):
        st, h, _ = _get(q, {'X-FT-Token': 'tok'})
        assert st == 200 and 'RateLimit-Limit' not in h
    st, _, pol = _get(limited + '/v1/limits', reader)
    assert st == 200 and pol['you']['tier'] == 'anonymous'
    # 没令牌仍是 404（令牌检查在限流前）
    assert _get(limited + '/v1/limits')[0] == 404
