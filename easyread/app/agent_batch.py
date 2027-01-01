"""Strict v1 plan input and optimistic, read-only preflight."""
import http.client
import json
import sys
from pathlib import Path

from . import agent_page_map as maps, agent_projection as view, config
from .agent_protocol import Failure
from ..library.store import unique_json_fields
from ..translate import langs, translation_plan

MAX_BYTES = 256 * 1024
MAX_PAGES = 5000


def require(valid):
    if not valid:
        raise Failure('INVALID_INPUT')


def _reject_number(_):
    raise ValueError


def read_stdin(*, max_bytes=MAX_BYTES):
    require(sys.stdin is not None and not sys.stdin.isatty())
    return sys.stdin.buffer.read(max_bytes + 1)


def decode(raw, *, max_bytes=MAX_BYTES):
    require(0 < len(raw) <= max_bytes)
    try:
        obj = json.loads(raw.decode('utf-8'), object_pairs_hook=unique_json_fields,
                         parse_constant=_reject_number, parse_float=_reject_number)
    except (ValueError, RecursionError):
        raise Failure('INVALID_INPUT') from None
    require(isinstance(obj, dict))
    return obj


def revision(value):
    require(isinstance(value, str) and maps.REVISION.fullmatch(value))


def numbers(pages):
    require(isinstance(pages, list) and 0 < len(pages) <= MAX_PAGES)
    last = 0
    for n in pages:
        require(type(n) is int and last < n)
        last = n


def plan_input(raw):
    plan = decode(raw)
    require(set(plan) == {'v', 'max_new_pages', 'items'} and type(plan['v']) is int and plan['v'] == 1)
    maximum, items = plan['max_new_pages'], plan['items']
    require(type(maximum) is int and 1 <= maximum <= MAX_PAGES)
    require(isinstance(items, list) and 1 <= len(items) <= 50)
    seen = set()
    for item in items:
        require(isinstance(item, dict) and set(item) in ({'id', 'map_revision', 'pages'}, {'id', 'map_revision', 'scope'}))
        pid = item['id']
        require(isinstance(pid, str) and view.ID.fullmatch(pid) and pid not in seen)
        seen.add(pid)
        revision(item['map_revision'])
        if 'pages' in item:
            numbers(item['pages'])
        else:
            require(item['scope'] in ('body', 'all'))
    return plan


def versions(ws):
    return maps.stamp(ws.paper_path), maps.stamp(ws.root / 'job.json')


def evaluate(ws, paper, job, cfg, selector, remaining, stamps):
    """The server always supplies explicit targets, never resolves a scope under lock."""
    count = maps.page_count(paper)
    version = maps.map_revision(ws, count)
    if version != selector['map_revision']:
        raise Failure('VERSION_CONFLICT', ws.id)
    if 'pages' in selector:
        targets = selector['pages']
        require(len(targets) <= remaining and targets[-1] <= count)
    else:
        end = count
        if selector['scope'] == 'body':
            ref, reliable, _ = maps.scan(ws, count)
            end = ref if reliable else None
        require(not end or end <= remaining)
        targets = list(range(1, end + 1)) if end else None
    report, new = translation_plan.assess(ws.id, paper, job, cfg, targets)
    target = langs.of_paper(paper['meta'], cfg)
    view.require(isinstance(cfg.get('engine'), str))
    settings = {k: cfg.get(k) for k in ('engine', cfg['engine'], 'target', 'page_cap', 'translation_instructions',
                                        'translation_prompt', 'translate_figure_text', 'figure_images', 'batch_pages',
                                        'paper_concurrency', 'concurrency')}
    item_rev = maps.digest(['agent-translate-v1', ws.id, version, stamps, targets, new, target, settings])
    request = dict(v=1, map_revision=version, item_revision=item_rev, target_pages=targets, new_pages=new)
    return report, request, target


def preflight(plan):
    for _ in range(2):
        cfg = config.load()
        root = Path(cfg['library_dir']).resolve()
        reports, requests, checks = [], [], []
        remaining = MAX_PAGES
        for item in plan['items']:
            ws = maps.workspace(root, item['id'])
            before = versions(ws)
            paper = view.paper_for(ws)
            job = view.obj(ws.load('job'))
            report, request, _ = evaluate(ws, paper, job, cfg, item, remaining, before)
            checks.append((ws, before, maps.page_count(paper), item['map_revision']))
            reports.append(report)
            requests.append(request)
            # Only expanded targets can be counted. An unresolved selector blocks
            # the whole plan, with unknown total and no revision.
            if request['target_pages'] is not None:
                remaining -= len(request['target_pages'])
        if cfg == config.load() and all(versions(ws) == before and maps.map_revision(ws, count) == rev
                                        for ws, before, count, rev in checks):
            break
    else:
        raise Failure('INTERNAL', retryable=True)
    limit = plan['max_new_pages']
    total = sum(len(r['new_pages']) for r in requests) if all(r['new_pages'] is not None for r in requests) else None
    reason = 'BUDGET_EXCEEDED' if total is not None and total > limit else None
    ready = not reason and all(r['state'] != 'blocked' for r in reports)
    rev = maps.digest([plan, [r['item_revision'] for r in requests]]) if ready else None
    report = dict(ready=ready, revision=rev, max_new_pages=limit, new_pages_total=total, items=reports, reason=reason)
    return report, requests, root


def exchange(url, path, *, body=None, token=None, max_response=MAX_BYTES):
    """Exactly one loopback request; no proxies, redirects or automatic retries."""
    connection = http.client.HTTPConnection('127.0.0.1', int(url.rsplit(':', 1)[1]), timeout=10)
    try:
        if body is None:
            connection.request('GET', path)
        else:
            data = json.dumps(body, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
            connection.request('POST', path, data, {'Content-Type': 'application/json', 'X-Token': token})
        response = connection.getresponse()
        raw = response.read(max_response + 1)
        if len(raw) > max_response or response.length:
            raise ValueError
        return response.status, json.loads(raw.decode('utf-8'), object_pairs_hook=unique_json_fields)
    finally:
        connection.close()


def get(url, path):
    try:
        status, data = exchange(url, path)
        if status == 200 and isinstance(data, dict):
            return data
    except (OSError, ValueError, http.client.HTTPException, RecursionError):
        pass
    raise Failure('OUTCOME_UNKNOWN')


def _post(url, pid, request, token):
    try:
        status, data = exchange(url, f'/api/p/{pid}/agent-translate', body=request, token=token)
        if status == 200 and data == dict(id=pid, state='queued'):
            return 'queued', None
        if status in (403, 409) and isinstance(data, dict):
            code = data.get('code')
            if (code in ('INVALID_INPUT', 'BUSY', 'NOT_FOUND', 'VERSION_CONFLICT', 'SERVER_UNAVAILABLE', 'UNSUPPORTED_DATA')
                    and data == dict(id=pid, state='rejected', code=code)):
                return 'rejected', code
    except Exception:
        pass
    return 'unknown', 'OUTCOME_UNKNOWN'


def _token(url):
    try:
        token = get(url, '/api/library?agent_translation_plan=1').get('token')
    except Failure:
        raise Failure('SERVER_UNAVAILABLE') from None
    if not isinstance(token, str) or not token or not token.isascii() or not token.isprintable():
        raise Failure('SERVER_UNAVAILABLE')
    return token


def submit_one(url, pid, request):
    _, code = _post(url, pid, request, _token(url))
    if code:
        raise Failure(code, pid)


def run(args, verified_server):
    plan = plan_input(read_stdin())
    try:
        report, requests, root = preflight(plan)
    except Failure as exc:
        if args.submit and exc.error['code'] == 'NOT_FOUND':
            raise Failure('VERSION_CONFLICT') from None
        raise
    if not args.submit:
        return report
    if not report['ready'] or args.if_revision != report['revision']:
        raise Failure('VERSION_CONFLICT')

    receipts = [dict(id=r['id'], target_pages=r['target_pages'], new_pages=r['new_pages'], state='not_submitted')
                for r in report['items']]
    if report['new_pages_total']:
        url = verified_server(root, for_batch=True)
        if not url:
            raise Failure('SERVER_UNAVAILABLE')
        token = _token(url)

    queued = 0
    for receipt, request in zip(receipts, requests):
        size = len(request['new_pages'])
        if not size:
            receipt['state'] = 'already_covered'
            continue
        state, code = _post(url, receipt['id'], request, token)
        receipt['state'] = state
        if code:
            failure = Failure(code, receipt['id'])
            failure.error.update(items=receipts, queued_new_pages=queued,
                                 reserved_new_pages=queued + (size if state == 'unknown' else 0))
            raise failure
        queued += size
    return dict(items=receipts, queued_new_pages=queued)
