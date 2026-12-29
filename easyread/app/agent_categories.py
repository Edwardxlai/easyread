"""Private category requests to the running server for this library only."""
import json
import re
import sys
from pathlib import Path

from . import agent_batch as batch, agent_page_map as maps, agent_projection as view, config
from .agent_protocol import ERRORS, Failure
from ..library import categories
from ..library.category_catalog import ancestors, library_key, under
from ..library.store import read_json

READS = ('tree', 'paper', 'members', 'uncategorized')
ACTIONS = ('create', 'add', 'remove', 'rename', 'reparent', 'delete-empty')
ROUTE = '/api/agent/categories'
# Allow the full stdin budget plus the compact transport envelope.
MAX_REQUEST = batch.MAX_BYTES + 512


def _admission():
    try:
        root = Path(config.load()['library_dir'])
        info = read_json(config.SERVER_INFO, strict=True)
        url = info['url']
        port = re.fullmatch(r'http://127\.0\.0\.1:([0-9]{1,5})', url)
        if port and 0 < int(port[1]) <= 65535 and root.is_dir():
            library = library_key(root)
            data = batch.get(url, ROUTE)
            token = data.get('token')
            if (set(data) == {'agent_categories', 'library', 'library_status', 'token'}
                    and type(data['agent_categories']) is int and data['agent_categories'] == 1
                    and data['library'] == library and data['library_status'] == 'idle'
                    and isinstance(token, str) and re.fullmatch(r'[!-~]+', token)):
                return url, library, token
    except (Failure, OSError, ValueError, KeyError, TypeError, RuntimeError):
        pass
    raise Failure('SERVER_UNAVAILABLE')


def _query(args):
    batch.require(args.path is None or args.tree)
    batch.require(not args.include_children or args.members is not None)
    request = dict(offset=args.offset, limit=args.limit, if_revision=args.if_revision)
    if args.tree:
        request['mode'] = 'tree'
        if args.path is not None:
            request['path'] = args.path
    elif args.paper is not None:
        request.update(mode='paper', id=args.paper)
    elif args.members is not None:
        request.update(mode='members', path=args.members, include_children=args.include_children)
    else:
        request['mode'] = 'uncategorized'
    return request


def _unknown(plan):
    failure = Failure('OUTCOME_UNKNOWN')
    failure.error.update(create=[dict(path=path, state='unknown') for path in plan.get('create', [])],
                         items=[dict(id=item['id'], state='unknown') for item in plan.get('items', [])])
    if 'action' in plan:
        failure.error['structure'] = dict(path=plan['path'], target=plan.get('target'), state='unknown')
    return failure


def _read_result(request, data):
    mode, items = request['mode'], data['items']
    fields = {'items', 'revision', 'next_offset', 'skipped'}
    view.require(maps.REVISION.fullmatch(data['revision']) and 'next_offset' in data)
    view.require(not request['if_revision'] or request['if_revision'] == data['revision'])
    view.require(len(items) <= request['limit'])
    nxt = data['next_offset']
    view.require(nxt is None or type(nxt) is int and items and nxt == request['offset'] + len(items))
    if mode == 'paper':
        fields.update(('id', 'membership_revision'))
        view.require(data['id'] == request['id'] and maps.REVISION.fullmatch(data['membership_revision']))
        view.require(all(isinstance(t, str) for t in items))
    elif mode == 'tree':
        allowed = set(ancestors(request['path'])) if 'path' in request else None
        for row in items:
            view.require(row.keys() <= {'path', 'exists', 'registered', 'direct_count', 'subtree_count',
                                        'pdf_count', 'other_count', 'linked', 'auto_translate', 'writable'})
            view.require(isinstance(row['path'], str) and (allowed is None or row['path'] in allowed))
            view.require(all(type(v) in (int, bool) for k, v in row.items() if k != 'path'))
    else:
        for row in items:
            view.require(set(row) == {'id', 'title', 'paths', 'membership_revision'})
            view.require(view.ID.fullmatch(row['id']) and maps.REVISION.fullmatch(row['membership_revision']))
            view.require(row['title'] is None or isinstance(row['title'], str))
            paths = view.array(row['paths'])
            if mode == 'uncategorized':
                view.require(not paths)
            else:
                view.require(paths and all(t == request['path'] or request['include_children'] and under(t, request['path'])
                                           for t in paths))
    view.require(data.keys() <= fields)


def _structure_result(plan, data, submit):
    items = data['items']
    structure = data['structure']
    view.require(structure.keys() <= {'path', 'target', 'state', 'reason', 'mapping'})
    view.require(structure['path'] == plan['path'] and structure['target'] == plan.get('target'))
    for change in view.array(structure.get('mapping', [])):
        view.require(set(change) == {'path', 'target'} and under(change['path'], plan['path']))
        view.require(change['target'] is None or under(change['target'], plan['target']))
    for row in items:
        view.require(row.keys() <= {'id', 'title', 'paths', 'state'} and view.ID.fullmatch(row['id']))
        view.require(row.get('title') is None or isinstance(row['title'], str))
        view.require(all(under(path, plan['path']) for path in view.array(row.get('paths', []))))
    if submit:
        view.require(structure['state'] == ('unknown' if data.get('code') else 'applied'))
        view.require(all(row['state'] == structure['state'] for row in items))


def _membership_result(plan, data, submit):
    items = data['items']
    view.require('structure' not in data)
    fields = {'id', 'state', 'add', 'remove', 'membership_revision'}
    if not submit:
        fields.update(('reason', 'path', 'views', 'retained_count', 'uncategorized'))
    view.require(all(row.keys() <= fields for row in items))
    view.require([row['id'] for row in items] == [item['id'] for item in plan.get('items', [])])
    related = {p for path in plan.get('create', []) for p in ancestors(path)}
    for row, action in zip(items, plan.get('items', [])):
        names = set()
        for key in ('add', 'remove'):
            selected = action.get(key, [])
            view.require(set(view.array(row.get(key, []))) <= set(selected))
            names.update(p for path in selected for p in ancestors(path))
        related.update(names)
        view.require('path' not in row or row['path'] in names)
        for change in view.array(row.get('views', [])):
            view.require(set(change) == {'path', 'direct_before', 'direct_after', 'visible_before', 'visible_after'})
            view.require(change['path'] in names and all(type(v) is bool for k, v in change.items() if k != 'path'))
        if 'membership_revision' in row:
            view.require(maps.REVISION.fullmatch(row['membership_revision']))
    view.require(set(view.array(data.get('disappearing', []))) <= related)


def _batch_result(request, data):
    """Check ordered targets and distinguish complete receipts from truncated replies."""
    plan, submit = request['plan'], request['mode'] == 'submit'
    creates, items = view.array(data['create']), data['items']
    view.require(type(data['ready']) is bool)
    view.require(data['revision'] is None or data['ready'] and maps.REVISION.fullmatch(data['revision']))
    view.require(data.keys() <= {'ready', 'revision', 'create', 'items', 'disappearing', 'skipped', 'structure', 'code'})
    if submit:
        view.require(data['ready'] and data['revision'] == request['if_revision'])
    else:
        view.require('code' not in data)
    for row in creates:
        view.require(row.keys() <= {'path', 'action', 'state', 'reason'})
        view.require(row.get('action') in (None, 'create', 'register'))
    view.require([row['path'] for row in creates] == plan.get('create', []))
    code = data.get('code')
    if 'action' in plan:
        return _structure_result(plan, data, submit)
    _membership_result(plan, data, submit)
    if not submit:
        view.require(all(row['state'] in ('ready', 'blocked', 'unchanged') for row in creates + items))
        return
    stopped = False
    for row in creates + items:
        state = row['state']
        if stopped:
            view.require(state == 'not_submitted')
        elif state in ('unknown', 'rejected'):
            view.require(state == ('unknown' if code == 'OUTCOME_UNKNOWN' else 'rejected'))
            stopped = True
        else:
            view.require(state in ('applied', 'unchanged'))
    view.require(stopped == bool(code))


def _response(request, status, reply):
    view.require(isinstance(reply, dict))
    if status in (403, 409) and set(reply) == {'code'} and reply['code'] in ERRORS:
        if reply['code'] == 'OUTCOME_UNKNOWN' and request['mode'] == 'submit':
            raise _unknown(request['plan'])
        raise Failure(reply['code'])
    view.require(status == 200 and set(reply) == {'data'})
    data = view.obj(reply['data'])
    json.dumps(data, ensure_ascii=False, allow_nan=False).encode('utf-8')
    view.array(data['items'])
    for reason, count in view.obj(data.get('skipped', {})).items():
        view.require(reason in ('UNSUPPORTED_ID', 'UNSUPPORTED_SOURCE', 'UNREADABLE_RECORD') and type(count) is int)
    if request['mode'] in READS:
        _read_result(request, data)
    else:
        _batch_result(request, data)
        if 'code' in data:
            view.require(data['code'] in ('OUTCOME_UNKNOWN', 'VERSION_CONFLICT', 'UNSUPPORTED_DATA'))
            failure = Failure(data['code'])
            failure.error.update({k: data[k] for k in ('create', 'items', 'structure') if k in data})
            raise failure
    return data


def run(op, args):
    if op == 'categories':
        request = _query(args)
    else:
        plan = batch.decode(sys.stdin.buffer.read(batch.MAX_BYTES + 1))
        request = dict(mode='submit' if args.submit else 'dry-run', if_revision=args.if_revision, plan=plan)
    categories.validate(request)
    url, library, token = _admission()
    body = dict(v=1, private=True, library=library, **request)
    try:
        # Expanded receipts and large subtrees may exceed the stdin budget.
        status, reply = batch.exchange(url, ROUTE, body=body, token=token, max_response=4 << 20)
        return _response(request, status, reply)
    except Failure:
        raise
    except Exception:
        if request['mode'] == 'submit':
            raise _unknown(request['plan']) from None
        raise Failure('SERVER_UNAVAILABLE') from None
