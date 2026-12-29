"""Strict v1 plan input and optimistic, read-only preflight."""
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


def decode(raw):
    require(0 < len(raw) <= MAX_BYTES)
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
    settings = {k: cfg.get(k) for k in ('engine', cfg.get('engine'), 'target', 'page_cap', 'translation_instructions',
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
            remaining -= len(request['target_pages'] or [])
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


def dry_run():
    return preflight(plan_input(sys.stdin.buffer.read(MAX_BYTES + 1)))[0]
