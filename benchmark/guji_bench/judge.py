"""各套件的判定。判定写死在这里，引擎不能自报通过。"""
import collections
import csv
import json
import statistics
import subprocess
import time
from pathlib import Path


def jl(p):
    return [json.loads(x) for x in Path(p).read_text().splitlines() if x.strip()]


def tsv(p):
    with open(p) as f:
        return list(csv.DictReader(f, delimiter='\t'))


def _err(status, body):
    return f'HTTP {status} ' + json.dumps(body.get('error', body), ensure_ascii=False)[:200]


# ---------- 公用：数一次搜索的逐书段数 ----------
def book_counts(client, q, mode, order=None, **extra):
    """按书分组翻完，返回 ({book: hit_count}, total, capped, 错误或 None)。order 给了 list 时按出现顺序记下书 id。"""
    counts, total, capped = {}, None, False
    for status, body in client.walk(q=q, mode=mode, group='book', limit=50, per_book=1, **extra):
        if status != 200:
            return counts, total, capped, _err(status, body)
        total = body['total']
        capped = capped or total['capped'] or any(g.get('group_capped') for g in body['groups'])
        for g in body['groups']:
            if g['book_id'] in counts:
                return counts, total, capped, f'游标翻页重复出现书 {g["book_id"]}'
            counts[g['book_id']] = g['hit_count']
            if order is not None:
                order.append(g['book_id'])
    return counts, total, capped, None


def passage_ids(client, q, mode):
    ids, total = [], None
    for status, body in client.walk(q=q, mode=mode, group='none', limit=50):
        if status != 200:
            return ids, total, _err(status, body)
        total = body['total']
        ids += [h['id'] for h in body['hits']]
    return ids, total, None


# ---------- S7：找原典（排序，只出数字不判过） ----------
def suite_source(client, ds, progress=print, k=10):
    """每句名句搜一次（plain、按书分组、取前 k 本书），看原典作品（qrels 里 grade 2 的书）排第几；同作品注本／别本（grade 1）另算一个宽松的 mrr_any。
    MRR@k、R@1、R@k；注疏转引排在原典前面就是扣分（排名往后）。引擎排序是自己定的，所以本套件只出数字，不参与等级。"""
    ds = Path(ds)
    qrels = collections.defaultdict(set)
    qrels_any = collections.defaultdict(set)   # 含 grade 1（同作品注本／别本）
    for r in tsv(ds / 'suites/S7-source/qrels.tsv'):
        qrels_any[r['query_id']].add(r['book_id'])
        if int(r['grade']) >= 2:
            qrels[r['query_id']].add(r['book_id'])
    queries = jl(ds / 'suites/S7-source/queries.jsonl')
    ranks, any_ranks, rows, errors = [], [], [], []
    for q in queries:
        status, body, _ = client.search(**{'q': q['q'], 'mode': 'plain', 'group': 'book', 'limit': k, 'per_book': 1})
        if status != 200:
            errors.append({'id': q['id'], 'q': q['q'], 'error': _err(status, body)})
            ranks.append(None)
            any_ranks.append(None)
            continue
        order = [g['book_id'] for g in body['groups']][:k]
        rank = next((i + 1 for i, b in enumerate(order) if b in qrels[q['id']]), None)
        ranks.append(rank)
        any_ranks.append(next((i + 1 for i, b in enumerate(order) if b in qrels_any[q['id']]), None))
        if rank != 1:
            rows.append({'id': q['id'], 'q': q['q'], 'source': q['source'], 'rank': rank, 'top3': order[:3]})
    n = len(queries)
    rr = [1 / r if r else 0.0 for r in ranks]
    out = {'ok': not errors, 'report_only': True, 'n': n, 'k': k,
           f'mrr@{k}': round(sum(rr) / n, 4) if n else None,
           'r@1': round(sum(1 for r in ranks if r == 1) / n, 4) if n else None,
           f'r@{k}': round(sum(1 for r in ranks if r) / n, 4) if n else None,
           f'mrr_any@{k}': round(sum(1 / r if r else 0.0 for r in any_ranks) / n, 4) if n else None,
           'not_first': rows, 'errors': errors}
    progress(f'S7 n={n} mrr@{k}={out[f"mrr@{k}"]} r@1={out["r@1"]}')
    return out


# ---------- S9：章节（target=headings）与题名作者（catalog） ----------
def _caps(client):
    st, caps, _ = client.get('/v1/capabilities')
    return caps if st == 200 else {}


def suite_sections(client, ds, progress=print):
    """规范 0.9.0：target=headings 只在标题段里找。平铺翻完，命中的标题段集合要与真值完全相同；
    每条命中的 section.first 要是它自己（标题段是章节的头）。不支持 headings 的引擎记 unsupported，不算错。"""
    ds = Path(ds)
    if 'headings' not in (_caps(client).get('targets') or []):
        return {'suite': 'S9-sections', 'ok': True, 'unsupported': True, 'scored': 0, 'passed': 0, 'rows': []}
    truth = collections.defaultdict(set)
    for r in tsv(ds / 'suites/S9-sections/truth.tsv'):
        truth[r['query_id']].add(r['passage_id'])
    rows = []
    for q in jl(ds / 'suites/S9-sections/queries.jsonl'):
        t = time.perf_counter()
        ids, bad, err = [], [], None
        for status, body in client.walk(q=q['q'], mode=q.get('mode', 'plain'), target='headings', group='none', limit=50):
            if status != 200:
                err = _err(status, body)
                break
            for h in body['hits']:
                ids.append(h['id'])
                sec = h.get('section') or {}
                if sec.get('first') != h['id'] or not sec.get('title'):
                    bad.append(h['id'])
        want = truth[q['id']]
        row = {'id': q['id'], 'q': q['q'], 'seconds': round(time.perf_counter() - t, 3), 'want': len(want)}
        if err:
            row.update(ok=False, error=err)
        else:
            got = set(ids)
            row.update(ok=got == want and len(ids) == len(got) and not bad, got=len(got), duplicates=len(ids) - len(got),
                       missing=sorted(want - got)[:5], extra=sorted(got - want)[:5], bad_section=bad[:5])
        rows.append(row)
    progress(f'S9-sections {sum(r["ok"] for r in rows)}/{len(rows)}')
    return {'suite': 'S9-sections', 'scored': len(rows), 'passed': sum(r['ok'] for r in rows),
            'ok': all(r['ok'] for r in rows), 'rows': rows}


def suite_titles(client, ds, progress=print, k=10):
    """规范 0.8.0：响应里的 catalog（题名／作者命中的书，至多 10 部）要与真值逐项相同（书、field、match、次序）。
    另出两个只报不判的数：目标书在 catalog 里的 MRR，题名题里目标书在按书分组结果（groups）里的 MRR@k。
    不支持 catalog 的引擎记 unsupported。"""
    ds = Path(ds)
    if not _caps(client).get('catalog'):
        return {'suite': 'S9-titles', 'ok': True, 'unsupported': True, 'scored': 0, 'passed': 0, 'rows': []}
    truth = collections.defaultdict(list)
    for r in tsv(ds / 'suites/S9-titles/catalog.tsv'):
        truth[r['query_id']].append((int(r['rank']), r['book_id'], r['field'], r['match']))
    rows, cat_rr, grp_rr = [], [], []
    for q in jl(ds / 'suites/S9-titles/queries.jsonl'):
        want = [(b, f, m) for _, b, f, m in sorted(truth[q['id']])]
        status, body, _ = client.search(q=q['q'], mode='plain', group='book', limit=k, per_book=1)
        row = {'id': q['id'], 'q': q['q'], 'kind': q['kind'], 'want': len(want)}
        if status != 200:
            row.update(ok=False, error=_err(status, body))
            rows.append(row)
            continue
        got = [(c['book_id'], c['field'], c['match']) for c in body.get('catalog') or []]
        books = body.get('books') or {}
        no_meta = [c[0] for c in got if c[0] not in books]
        row.update(ok=got == want and not no_meta, got=len(got), no_meta=no_meta[:3])
        if got != want:
            row['diff'] = {'want': want[:5], 'got': got[:5]}
        targets = set(q.get('target_ids') or [])
        if targets:
            order = [b for b, _, _ in got]
            r = next((i + 1 for i, b in enumerate(order) if b in targets), None)
            cat_rr.append(1 / r if r else 0.0)
            row['catalog_rank'] = r
            if q['kind'] == 'title':
                order = [g['book_id'] for g in body.get('groups', [])][:k]
                r = next((i + 1 for i, b in enumerate(order) if b in targets), None)
                grp_rr.append(1 / r if r else 0.0)
                row['groups_rank'] = r
        rows.append(row)
    out = {'suite': 'S9-titles', 'scored': len(rows), 'passed': sum(r['ok'] for r in rows),
           'ok': all(r['ok'] for r in rows), 'rows': rows,
           'catalog_mrr': round(sum(cat_rr) / len(cat_rr), 4) if cat_rr else None,
           f'groups_mrr@{k}': round(sum(grp_rr) / len(grp_rr), 4) if grp_rr else None}
    progress(f'S9-titles {out["passed"]}/{out["scored"]} catalog_mrr={out["catalog_mrr"]} groups_mrr@{k}={out[f"groups_mrr@{k}"]}')
    return out


# ---------- S1 / S4 / S8：逐书段数完全相等 ----------
def suite_counts(client, ds, suite, mode, progress=print):
    """mode 是本套件的默认模式；查询行自带 mode 时以行为准（S8 里 plain、exact 都有）。"""
    qs = jl(ds / 'suites' / suite / 'queries.jsonl')
    truth = collections.defaultdict(dict)
    for r in tsv(ds / 'suites' / suite / 'truth.tsv'):
        truth[r['query_id']][r['book_id']] = int(r['passages'])
    rows = []
    for i, q in enumerate(qs, 1):
        t = time.perf_counter()
        m = q.get('mode') or mode
        got, total, capped, err = book_counts(client, q['q'], m)
        want = truth.get(q['id'], {})
        row = {'id': q['id'], 'q': q['q'], 'mode': m, 'seconds': round(time.perf_counter() - t, 3),
               'want_passages': sum(want.values()), 'want_books': len(want)}
        if err:
            row.update(ok=False, error=err)
        elif capped:
            # 封顶：只查下限不超过真值，且出现的书都对得上
            over = [b for b, c in got.items() if c > want.get(b, 0)]
            row.update(ok=not over and total['passages'] <= sum(want.values()), capped=True,
                       got_passages=total['passages'], over_books=over[:5])
        else:
            diff = {b: (want.get(b), got.get(b)) for b in set(want) | set(got) if want.get(b) != got.get(b)}
            row.update(ok=not diff and total['passages'] == sum(want.values()) and total['books'] == len(want),
                       got_passages=total['passages'], got_books=total['books'],
                       diff_books=len(diff), diff_sample=dict(list(diff.items())[:5]))
        rows.append(row)
        if i % 25 == 0:
            progress(f'{suite} {i}/{len(qs)}')
    capped_n = sum(1 for r in rows if r.get('capped'))
    by_mode = {m: all(r['ok'] for r in rows if r['mode'] == m) for m in {r['mode'] for r in rows}}
    return {'suite': suite, 'scored': len(rows), 'passed': sum(r['ok'] for r in rows), 'capped': capped_n,
            'ok': all(r['ok'] for r in rows), 'ok_by_mode': by_mode, 'rows': rows}


# ---------- S3：段集合完全相等 ----------
def suite_near(client, ds, progress=print):
    qs = jl(ds / 'suites/S3-near/queries.jsonl')
    truth = collections.defaultdict(set)
    for r in tsv(ds / 'suites/S3-near/truth.tsv'):
        truth[r['query_id']].add(r['passage_id'])
    rows = []
    for q in qs:
        t = time.perf_counter()
        ids, total, err = passage_ids(client, q['q'], 'near')
        want = truth[q['id']]
        row = {'id': q['id'], 'q': q['q'], 'seconds': round(time.perf_counter() - t, 3), 'want': len(want)}
        if err:
            row.update(ok=False, error=err)
        else:
            got = set(ids)
            row.update(ok=got == want and len(ids) == len(got) and not total['capped'], got=len(got),
                       duplicates=len(ids) - len(got), capped=total['capped'],
                       missing=sorted(want - got)[:5], extra=sorted(got - want)[:5])
        rows.append(row)
    return {'suite': 'S3-near', 'scored': len(rows), 'passed': sum(r['ok'] for r in rows),
            'ok': all(r['ok'] for r in rows), 'rows': rows}


# ---------- S2：成组相同 / 不同 ----------
def suite_groups(client, ds, progress=print):
    # 真值计数（gen_truth 写的 counts.tsv）：换了语料、一组里各句在这套语料上本来就一样多时，「不同」无从判，不计分
    truth = collections.defaultdict(lambda: [0, 0])
    cp = ds / 'suites/S2-variants/counts.tsv'
    if cp.exists():
        for r in tsv(cp):
            truth[r['query']][0] += int(r['passages'])
            truth[r['query']][1] += 1
    rows = []
    for g in jl(ds / 'suites/S2-variants/groups.jsonl'):
        moot = cp.exists() and g['expect'] == 'differ' and len({tuple(truth[q]) for q in g['queries']}) == 1
        vals, err = [], None
        for q in g['queries']:
            status, body, _ = client.search(q=q, mode=g['mode'], limit=1)
            if status != 200:
                err = _err(status, body)
                break
            vals.append((body['total']['passages'], body['total']['books'], body['total']['capped']))
        if err:
            ok = False
        elif g['expect'] == 'same':
            ok = len({v[:2] for v in vals}) == 1
        else:
            ok = len({v[:2] for v in vals}) > 1
        rows.append({'id': g['id'], 'name': g['name'], 'expect': g['expect'], 'status': g['status'],
                     'scored': g['status'] == 'ok' and not moot, 'ok': ok, 'values': vals, 'error': err,
                     **({'moot': '本语料里各句真值相同'} if moot else {})})
    scored = [r for r in rows if r['scored']]
    return {'suite': 'S2-variants', 'scored': len(scored), 'passed': sum(r['ok'] for r in scored),
            'ok': all(r['ok'] for r in scored), 'rows': rows}


# ---------- S5：接口行为 ----------
def suite_behavior(client, ds, corpus, schema_failures, progress=print):
    cases = jl(ds / 'suites/S5-behavior/cases.jsonl')
    s1 = collections.defaultdict(dict)
    for r in tsv(ds / 'suites/S1-plain/truth.tsv'):
        s1[r['query_id']][r['book_id']] = int(r['passages'])
    rows = []
    first_ref = None
    st0, caps, _ = client.get('/v1/capabilities')
    has_filters = bool(st0 == 200 and 'period' in (caps.get('filters') or []))   # period／year 筛选（0.5.0）
    for c in cases:
        e, p = c['expect'], dict(c['params'])
        if e.get('needs_filters') and not has_filters:
            # 规范 0.5.0：period／year 筛选是可选能力；capabilities.filters 为空的引擎必须回 unsupported
            e = {'status': 400, 'error': 'unsupported'}
        if e.get('needs_targets') and e['needs_targets'] not in ((caps.get('targets') or []) if st0 == 200 else []):
            e = {'status': 400, 'error': 'unsupported'}      # 规范 0.9.0：不支持的 target 回 unsupported
        if e.get('needs_catalog') and not (st0 == 200 and caps.get('catalog')):
            e = {'status': 400, 'error': 'unsupported'}      # 规范 0.8.0：没有书目的引擎，author／title 筛选回 unsupported
        why = []
        if c['path'] == '*':
            ok = not schema_failures
            why = schema_failures[:5]
            rows.append({'id': c['id'], 'name': c['name'], 'ok': ok, 'why': why})
            continue
        if p.get('books') == '$truth.S1.top3_books':
            want = s1.get('X01') or next(iter(s1.values()))
            p['books'] = ','.join(sorted(want, key=lambda b: -want[b])[:3])
        if p.get('id') == '$first_match_ref':
            if first_ref is None:
                st, b, _ = client.search(q='學而時習之', limit=1)
                first_ref = b['groups'][0]['hits'][0]['matches'][0]['ref'] if st == 200 and b.get('groups') else ''
            p['id'] = first_ref
        status, body, _ = client.get(c['path'], p)
        if status != e['status']:
            why.append(f'状态 {status}，应为 {e["status"]}')
        if 'error' in e and body.get('error', {}).get('code') != e['error']:
            why.append(f'错误码 {body.get("error")}，应为 {e["error"]}')
        if status == 200:
            if e.get('query.truncated') is not None and body['query']['truncated'] != e['query.truncated']:
                why.append('truncated 不对')
            if 'query.normalized.len' in e and len(body['query']['normalized']) != e['query.normalized.len']:
                why.append(f'normalized 长 {len(body["query"]["normalized"])}')
            if 'query.near_active' in e and body['query']['near_active'] != e['query.near_active']:
                why.append('near_active 不对')
            if 'diagnostics.has' in e and e['diagnostics.has'] not in [d['code'] for d in body['diagnostics']]:
                why.append(f'diagnostics 缺 {e["diagnostics.has"]}')
            if 'same_total_as' in e:
                st2, b2, _ = client.search(**e['same_total_as'])
                if st2 != 200 or b2['total'] != body['total']:
                    why.append('与 plain 总数不同')
            for k in ('versions.corpus', 'versions.normalizer'):
                if k in e:
                    want = corpus['snapshot'] if k.endswith('corpus') else corpus['normalizer']
                    if body['versions'][k.split('.')[1]] != want:
                        why.append(f'{k}={body["versions"][k.split(".")[1]]}，语料是 {want}')
            if 'cursor_walk' in e:
                if e['cursor_walk'] == 'passages':
                    ids, total, err = passage_ids(client, p['q'], p.get('mode', 'plain'))
                    if err or len(ids) != len(set(ids)) or (not total['capped'] and len(ids) != total['passages']):
                        why.append(f'平铺翻页得 {len(ids)}（去重 {len(set(ids))}），总数 {total and total["passages"]}')
                else:
                    counts, total, capped, err = book_counts(client, p['q'], p.get('mode', 'plain'))
                    if err or (not capped and len(counts) != total['books']):
                        why.append(f'按书翻页得 {len(counts)} 本，总数 {total and total["books"]}；{err or ""}')
            if e.get('sort_order'):
                seq = []
                counts, total, capped, err = book_counts(client, p['q'], p.get('mode', 'plain'), order=seq, sort='order')
                base, _, _, err2 = book_counts(client, p['q'], p.get('mode', 'plain'))
                if err or err2 or seq != sorted(seq) or counts != base:
                    why.append(f'sort=order 书序不是按书 id 递增，或与默认排序的书和计数不同；{err or err2 or ""}')
            if e.get('filtered_subset'):
                extra = {k: p[k] for k in ('period', 'year_from', 'year_to') if k in p}
                got, _, _, err = book_counts(client, p['q'], p.get('mode', 'plain'), **extra)
                base, _, _, err2 = book_counts(client, p['q'], p.get('mode', 'plain'))
                bad = [b for b, n in got.items() if base.get(b) != n]
                if err or err2 or bad or not got or len(got) >= len(base):
                    why.append(f'筛选后应只少书、不改书内计数：得 {len(got)} 本，原 {len(base)} 本，计数不符 {bad[:3]}；{err or err2 or ""}')
            if e.get('groups.book_ids_subset_of_param'):
                allowed = set(p['books'].split(','))
                got = {g['book_id'] for g in body.get('groups', [])}
                if not got <= allowed or not got:
                    why.append(f'出了限定外的书或没有结果：{sorted(got - allowed)[:3]}')
            if e.get('hits.section_first'):
                bad = [h['id'] for h in body.get('hits', []) if (h.get('section') or {}).get('first') != h['id']]
                if bad:
                    why.append(f'命中的 section.first 不是自己：{bad[:3]}')
            if 'groups.author_contains' in e:
                name, books = e['groups.author_contains'], body.get('books') or {}
                bad = [g['book_id'] for g in body.get('groups', [])
                       if not any(name in a.get('name', '') for a in (books.get(g['book_id']) or {}).get('authors', []))]
                if bad:
                    why.append(f'作者不含「{name}」或 books 里缺书目：{bad[:3]}')
            if e.get('monotone_modes'):
                tot = {}
                for m in ('exact', 'plain', 'near'):
                    st3, b3, _ = client.search(q=p['q'], mode=m, limit=1)
                    tot[m] = b3['total']['passages'] if st3 == 200 else None
                if None in tot.values() or not tot['exact'] <= tot['plain'] <= tot['near']:
                    why.append(f'各模式总数 {tot}')
            if e.get('match.text_equals_quote'):
                m = body.get('match')
                quote = p['id'].split('@', 1)[1].rsplit('[', 1)[0] if '@' in p['id'] else None
                if not m or not quote:
                    why.append('没有 match')
                else:
                    seg = body['text'][m['start']:m['end']]
                    if quote[0] not in seg or quote[-1] not in seg:
                        why.append(f'match 处原文「{seg}」与引文「{quote}」对不上')
        rows.append({'id': c['id'], 'name': c['name'], 'ok': not why, 'why': why})
    return {'suite': 'S5-behavior', 'scored': len(rows), 'passed': sum(r['ok'] for r in rows),
            'ok': all(r['ok'] for r in rows), 'rows': rows}


# ---------- S6：性能 ----------
def _pct(xs, p):
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(len(xs) * p))], 1) if xs else None


def _timed(client, q, mode):
    status, body, ms = client.search(q=q, mode=mode, limit=10)
    return status, ms


def _load(make_client, queries, conc, seconds):
    """conc 个客户端各自循环发查询 seconds 秒（仿 CBDB fairbench.py 的 load）。
    引擎排队满回的 503 busy、限流回的 429 是设计内的卸载，记进 shed，不算错误。"""
    import threading
    lat, errors, shed, stop = [], [], [], threading.Event()
    lock = threading.Lock()

    def worker(i):
        c, k = make_client(), i
        while not stop.is_set():
            q = queries[k % len(queries)]
            k += 1
            status, body, ms = c.search(q=q, mode='plain', limit=10)
            code = ((body or {}).get('error') or {}).get('code') if isinstance(body, dict) else None
            with lock:
                if status == 200:
                    lat.append(ms)
                elif (status, code) in ((503, 'busy'), (429, 'rate_limited'), (429, 'too_many_concurrent')):
                    shed.append(code)
                else:
                    errors.append(status)

    ts = [threading.Thread(target=worker, args=(i,), daemon=True) for i in range(conc)]
    t0 = time.perf_counter()
    for t in ts:
        t.start()
    time.sleep(seconds)
    stop.set()
    for t in ts:
        t.join(timeout=300)
    took = time.perf_counter() - t0
    return {'concurrency': conc, 'seconds': round(took, 1), 'searches': len(lat),
            'per_sec': round(len(lat) / took, 2) if took else None, 'p50_ms': _pct(lat, .5),
            'p95_ms': _pct(lat, .95), 'max_ms': round(max(lat), 1) if lat else None,
            'shed': len(shed), 'errors': len(errors), 'error_statuses': sorted(set(errors))[:5]}


def _resources(client):
    """引擎的 /v1/health（要令牌，取不到就是 None）：进程内存、索引大小、建库耗时、主机。"""
    status, body, _ = client.get('/v1/health')
    if status != 200:
        return None
    return {k: body.get(k) for k in ('process', 'host')} | {'index': {k: (body.get('index') or {}).get(k)
            for k in ('build_seconds', 'data_mb', 'passages_indexed')}}


def suite_perf(client, ds, cold_cmd=None, progress=print, load_seconds=None, make_client=None):
    plan = json.loads((ds / 'suites/S6-perf/plan.json').read_text())
    q1 = {q['id']: q for q in jl(ds / 'suites/S1-plain/queries.jsonl')}
    q3 = {q['id']: q for q in jl(ds / 'suites/S3-near/queries.jsonl')}
    out = {'suite': 'S6-perf', 'budget_ms': plan['budget_ms'], 'cold_cache_dropped': bool(cold_cmd)}
    if not cold_cmd:
        out['cold_note'] = '没给 --cold-cmd：「冷」列实际是热缓存，只能当首次查询看'
    todo = [(mode, (q3 if mode == 'near' else q1)[qid]) for mode, ids in plan['cold'].items() for qid in ids]
    todo += [('plain', {'id': f'CBDB{i + 1:02d}', 'q': q}) for i, q in enumerate(plan.get('cbdb', []))]
    cold = []
    for mode, q in todo:
        if cold_cmd:
            subprocess.run(cold_cmd, shell=True, check=True)
        status, ms = _timed(client, q['q'], mode)
        warm = sorted(_timed(client, q['q'], mode)[1] for _ in range(3))[1]
        cold.append({'id': q['id'], 'q': q['q'], 'mode': mode, 'status': status, 'ms': round(ms, 1),
                     'warm_ms': round(warm, 1), 'over_budget': ms > plan['budget_ms'][mode] or status != 200})
    out['cold'] = cold
    warm = []
    for q in q1.values():
        status, body, ms = client.search(q=q['q'], limit=10)
        warm.append(ms if status == 200 else float('inf'))
    errors = sum(1 for x in warm if x == float('inf'))
    ok_ms = [x for x in warm if x != float('inf')]
    out['warm'] = {'n': len(warm), 'errors': errors, 'p50_ms': _pct(ok_ms, .5), 'p95_ms': _pct(ok_ms, .95),
                   'max_ms': round(max(ok_ms), 1) if ok_ms else None,
                   'mean_ms': round(statistics.mean(ok_ms), 1) if ok_ms else None}
    out['resources_before'] = _resources(client)
    load = plan.get('load')
    out['load'] = []
    if load and make_client and load_seconds != 0:
        qs = plan['cbdb'] if load.get('queries') == 'cbdb' else [q['q'] for q in q1.values()]
        secs = load_seconds or load['seconds']
        for conc in load['concurrency']:
            if cold_cmd:
                subprocess.run(cold_cmd, shell=True, check=True)
            r = _load(make_client, qs, conc, secs)
            out['load'].append(r)
            progress(f'S6 并发 {conc}：{r["per_sec"]} 次/秒，p95 {r["p95_ms"]} ms，卸载 {r["shed"]}，错误 {r["errors"]}')
        out['resources_after_load'] = _resources(client)
    load_errors = sum(r['errors'] for r in out['load'])
    out['ok'] = not errors and not load_errors and not any(c['over_budget'] for c in cold)
    return out
