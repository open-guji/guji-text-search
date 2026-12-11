"""按调用者与全局的分层限流（规范 §4.7，0.6.0 起）。

思路取自 CBDB 全文搜索 API 的 limits.py（https://github.com/cbdb-project/fulltext-search-api，MIT 许可），
改成线程版并按本引擎的部署方式定「谁是一个调用者」：

- 带有效令牌（网站代理）的请求：有 X-Forwarded-For 就按其中的读者 IP 限流；没有就是服务自己（MCP、抽检、跑分），不限。
- 不带令牌（引擎没配令牌时）：对端在 trusted_proxies 里才采信 X-Forwarded-For；本机直连（loopback）不限。
- 其余按 IP 限，同一网段（IPv4 /24、IPv6 /56）另有一个放宽的共用桶，换地址不能成倍拿额度。

每个请求依次过：单个调用者的请求速率桶 → 网段桶 → 单个调用者每分钟成本预算 → 单个调用者并发数 →
全局请求速率桶 → 全局成本预算。全局并发与排队仍由 server.py 的 concurrency／queue 管。
任何一层拒绝，前面已扣的额度都退回。状态在内存里，进程重启清零。
"""
import ipaddress
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field

# 成本（点）：搜索按模式计，单字查询、多短语另加；取原文、列章、能力声明都算 1 点
COSTS = {'search': 5, 'exact': 2, 'near': 5, 'single_character': 3, 'per_extra_term': 1,
         'fetch': 1, 'list': 1, 'capabilities': 0, 'limits': 0}


@dataclass
class Tier:
    name: str
    rate_per_sec: float = 2.0
    burst: float = 10.0
    budget_per_min: float = 60.0
    max_concurrent: int = 2
    unlimited: bool = False


@dataclass
class Policy:
    anonymous: Tier = field(default_factory=lambda: Tier('anonymous'))
    subnet_factor: float = 4.0
    global_rate_per_sec: float = 10.0
    global_burst: float = 20.0
    global_budget_per_min: float = 600.0
    trusted_proxies: tuple = ('127.0.0.1/32', '::1/128')


UNLIMITED = Tier('unlimited', unlimited=True)


class Rejected(Exception):
    def __init__(self, status, code, message, retry_after, headers):
        super().__init__(message)
        self.status, self.code, self.retry_after, self.headers = status, code, retry_after, headers


class Bucket:
    """连续回填的令牌桶。"""
    __slots__ = ('rate', 'cap', 'level', 't', 'clock')

    def __init__(self, rate, cap, clock):
        self.rate, self.cap, self.clock = rate, float(cap), clock
        self.level, self.t = float(cap), clock()

    def _refill(self):
        now = self.clock()
        self.level = min(self.cap, self.level + (now - self.t) * self.rate)
        self.t = now

    def take(self, n=1.0):
        self._refill()
        if self.level >= n:
            self.level -= n
            return True
        return False

    def refund(self, n=1.0):
        self.level = min(self.cap, self.level + n)

    def wait_for(self, n=1.0):
        self._refill()
        return 0.0 if self.level >= n else (n - self.level) / self.rate

    @property
    def remaining(self):
        self._refill()
        return self.level


@dataclass
class Identity:
    key: str
    block: str
    tier: Tier


class _Client:
    __slots__ = ('req', 'budget', 'inflight')

    def __init__(self, tier, clock):
        self.req = Bucket(tier.rate_per_sec, tier.burst, clock)
        self.budget = Bucket(tier.budget_per_min / 60.0, tier.budget_per_min, clock)
        self.inflight = 0


class Ticket:
    def __init__(self, limiter, client, headers):
        self.limiter, self.client, self.headers, self._done = limiter, client, headers, False

    def release(self):
        if not self._done and self.client is not None:
            self._done = True
            with self.limiter.lock:
                self.client.inflight -= 1


def cost_of(path, params):
    """一个请求的成本（点）。"""
    if path == '/v1/search':
        mode = params.get('mode') or 'plain'
        c = COSTS['search'] + COSTS.get(mode, 0)
        q = str(params.get('q') or '')
        parts = [p for p in q.split() if p.strip('-+"“”')]
        if len(parts) > 1:
            c += COSTS['per_extra_term'] * (len(parts) - 1)
        if any(len(p.strip('-+"“”')) == 1 for p in parts) or len(q.strip()) == 1:
            c += COSTS['single_character']
        return c
    return COSTS.get(path.rsplit('/', 1)[-1], 1)


def _addr(s):
    try:
        return ipaddress.ip_address((s or '').strip())
    except ValueError:
        return None


class Limiter:
    MAX_CLIENTS = 50_000

    def __init__(self, policy=None, clock=time.monotonic):
        self.p = policy or Policy()
        self.clock = clock
        self.lock = threading.Lock()
        self.g_req = Bucket(self.p.global_rate_per_sec, self.p.global_burst, clock)
        self.g_budget = Bucket(self.p.global_budget_per_min / 60.0, self.p.global_budget_per_min, clock)
        self.clients = OrderedDict()
        self.blocks = OrderedDict()
        self.trusted = [ipaddress.ip_network(c, strict=False) for c in self.p.trusted_proxies]

    # ---- 谁是调用者 ----
    def identify(self, peer, xff=None, token_ok=False):
        """peer：TCP 对端；xff：X-Forwarded-For；token_ok：请求带了有效的服务令牌。"""
        pa = _addr(peer)
        trusted = token_ok or (pa is not None and any(pa in n for n in self.trusted))
        client = None
        if xff and trusted:
            # 取最右边一个不是受信代理的地址（最左边的可以被读者伪造）
            for h in reversed([x for x in xff.split(',') if x.strip()]):
                a = _addr(h)
                if a is None:
                    continue
                client = a
                if not any(a in n for n in self.trusted):
                    break
        if client is None:
            if token_ok or (pa is not None and pa.is_loopback):
                return Identity('service' if token_ok else 'local', '', UNLIMITED)
            client = pa or ipaddress.ip_address('0.0.0.0')
        net = ipaddress.ip_network(f'{client}/{24 if client.version == 4 else 56}', strict=False)
        return Identity(str(client), str(net), self.p.anonymous)

    # ---- 闸门 ----
    def _client(self, ident):
        c = self.clients.get(ident.key)
        if c is None:
            if len(self.clients) >= self.MAX_CLIENTS:
                self.clients.popitem(last=False)
            c = self.clients[ident.key] = _Client(ident.tier, self.clock)
        self.clients.move_to_end(ident.key)
        return c

    def _block(self, ident):
        b = self.blocks.get(ident.block)
        if b is None:
            if len(self.blocks) >= self.MAX_CLIENTS:
                self.blocks.popitem(last=False)
            f, t = self.p.subnet_factor, ident.tier
            b = self.blocks[ident.block] = Bucket(t.rate_per_sec * f, t.burst * f, self.clock)
        self.blocks.move_to_end(ident.block)
        return b

    def _headers(self, c, tier):
        rem = max(0, int(c.budget.remaining))
        reset = int(max(1, (tier.budget_per_min - c.budget.remaining) / (tier.budget_per_min / 60.0)))
        return {'RateLimit-Limit': f'{int(tier.budget_per_min)};w=60', 'RateLimit-Remaining': str(rem),
                'RateLimit-Reset': str(reset)}

    def acquire(self, ident, cost):
        """过各层；通过返回 Ticket（请求结束调 release），不通过抛 Rejected。"""
        tier = ident.tier
        if tier.unlimited:
            return Ticket(self, None, {})
        with self.lock:
            c, blk = self._client(ident), self._block(ident)
            cost = min(cost, tier.budget_per_min)
            taken = []

            def take(b, n):
                if b.take(n):
                    taken.append((b, n))
                    return True
                return False

            def reject(status, code, msg, wait):
                for b, n in taken:
                    b.refund(n)
                h = self._headers(c, tier)
                h['Retry-After'] = str(max(1, int(wait + 0.999)))
                raise Rejected(status, code, msg, wait, h)

            if not take(c.req, 1):
                reject(429, 'rate_limited', '请求太频繁，请稍后再试', c.req.wait_for(1))
            if not take(blk, 1):
                reject(429, 'rate_limited', '同一网段请求太频繁，请稍后再试', blk.wait_for(1))
            if not take(c.budget, cost):
                reject(429, 'budget_exceeded', '本分钟的搜索额度用完了（单字、近似搜索花费更多），请稍后再试',
                       c.budget.wait_for(cost))
            if c.inflight >= tier.max_concurrent:
                reject(429, 'too_many_concurrent', '同时进行的搜索太多，请等前面的结束', 1)
            if not take(self.g_req, 1) or not take(self.g_budget, cost):
                reject(503, 'busy', '服务繁忙，请稍后再试',
                       max(self.g_req.wait_for(1), self.g_budget.wait_for(cost), 1))
            c.inflight += 1
            return Ticket(self, c, self._headers(c, tier))

    def policy(self, ident):
        t = ident.tier
        with self.lock:
            c = self.clients.get(ident.key)
            remaining = None if t.unlimited else int(c.budget.remaining) if c else int(t.budget_per_min)
        return {
            'you': {'tier': t.name, 'unlimited': t.unlimited, 'budget_remaining': remaining},
            'per_client': {'rate_per_sec': self.p.anonymous.rate_per_sec, 'burst': self.p.anonymous.burst,
                           'budget_per_min': self.p.anonymous.budget_per_min,
                           'max_concurrent': self.p.anonymous.max_concurrent,
                           'subnet_factor': self.p.subnet_factor},
            'global': {'rate_per_sec': self.p.global_rate_per_sec, 'budget_per_min': self.p.global_budget_per_min},
            'costs': COSTS,
        }
