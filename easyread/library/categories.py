"""Agent v1 category requests. The caller owns admission and the library migration gate."""
from __future__ import annotations

from collections import Counter
from dataclasses import replace

from ..app import agent_page_map as maps, agent_projection as view, prefs
from ..app.agent_batch import require, revision
from ..app.agent_protocol import Failure
from . import category_structure as structure, store
from .category_catalog import Catalog, Rules, ancestors, read_record, sidebar, under, valid_path


def _path(value, *, write=True):
    require(isinstance(value, str) and value.strip())
    try:
        value.encode('utf-8')
        require(not write or valid_path(value))
    except UnicodeError:
        raise Failure('INVALID_INPUT') from None


def _names(names):
    require(isinstance(names, list))
    for name in names:
        _path(name)
    require(len(set(names)) == len(names))
    return names


def _id(pid):
    require(isinstance(pid, str) and view.ID.fullmatch(pid))


def _plan(plan):
    require(isinstance(plan, dict) and type(plan.get('v')) is int and plan['v'] == 1)
    if 'action' in plan:
        action = plan['action']
        require(action in ('rename', 'reparent', 'delete-empty'))
        fields = {'v', 'action', 'path'}
        if action != 'delete-empty':
            fields.add('target')
            _path(plan.get('target'))
        require(set(plan) == fields)
        _path(plan['path'])
        return
    require(plan.keys() <= {'v', 'create', 'items'})
    create = _names(plan.get('create', []))
    items = plan.get('items', [])
    require(isinstance(items, list) and len(items) <= 50 and len(create) <= 20 and (items or create))
    seen = set()
    for item in items:
        require(isinstance(item, dict) and item.keys() <= {'id', 'membership_revision', 'add', 'remove'})
        _id(item.get('id'))
        require(item['id'] not in seen)
        seen.add(item['id'])
        revision(item.get('membership_revision'))
        add, remove = _names(item.get('add', [])), _names(item.get('remove', []))
        require((add or remove) and not set(add).intersection(remove))


def validate(request):
    require(isinstance(request, dict))
    mode, rev = request.get('mode'), request.get('if_revision')
    if rev is not None:
        revision(rev)
    fields = {'mode', 'if_revision'}
    if mode in ('dry-run', 'submit'):
        require(set(request) == fields | {'plan'} and (mode == 'submit') == (rev is not None))
        return _plan(request['plan'])
    require(mode in ('tree', 'members', 'paper', 'uncategorized'))
    fields.update(('offset', 'limit'))
    if mode == 'paper':
        fields.add('id')
        _id(request.get('id'))
    if mode == 'members' or mode == 'tree' and 'path' in request:
        fields.add('path')
        _path(request.get('path'), write=False)
    if mode == 'members':
        fields.add('include_children')
        require(type(request.get('include_children')) is bool)
    require(set(request) == fields)
    require(type(request['offset']) is int and request['offset'] >= 0 and (not request['offset'] or rev))
    require(type(request['limit']) is int and 1 <= request['limit'] <= 100)


def _diff(catalog, item, available):
    pid = item['id']
    row = catalog.records.get(pid)
    if not row or row.reason:
        return dict(id=pid, state='blocked', reason='UNSUPPORTED_DATA')
    if row.revision != item['membership_revision']:
        return dict(id=pid, state='blocked', reason='VERSION_CONFLICT')
    add, remove = item.get('add', []), item.get('remove', [])
    added = [t for t in add if t not in row.tags]
    removed = [t for t in remove if t in row.tags]
    for name in add + remove:
        flags = catalog.rules.flags(name)
        reason = None
        if name not in available:
            reason = 'MISSING_CATEGORY'
        elif flags['linked']:
            reason = 'LINKED_FOLDER'
        elif name in added and flags['auto_translate']:
            reason = 'AUTO_TRANSLATE'
        elif add and name in remove and name not in removed:
            reason = 'MISSING_SOURCE'
        if reason:
            return dict(id=pid, state='blocked', reason=reason, path=name)
    kept = [t for t in row.tags if t not in removed]
    after = kept + added
    changes = []
    for path in sorted({p for t in add + remove for p in ancestors(t)}):
        changes.append(dict(path=path, direct_before=path in row.tags, direct_after=path in after,
                            visible_before=any(under(t, path) for t in row.tags),
                            visible_after=any(under(t, path) for t in after)))
    return dict(id=pid, state='ready' if added or removed else 'unchanged', add=added, remove=removed,
                retained_count=len(kept), uncategorized=not after, views=changes)


def _related(plan):
    names = set(plan.get('create', []))
    for item in plan.get('items', []):
        names.update(item.get('add', []), item.get('remove', []))
    return {p for name in names for p in ancestors(name)}


def preview(catalog, plan):
    available = catalog.names.copy()
    fixed = catalog.fixed.copy()
    create = []
    for name in plan.get('create', []):
        parent = name.rpartition('/')[0]
        action = 'register' if name in available else 'create'
        reason = None
        if parent and parent not in available:
            reason = 'MISSING_PARENT'
        elif catalog.rules.flags(name)['linked']:
            reason = 'LINKED_FOLDER'
        if reason:
            create.append(dict(path=name, state='blocked', reason=reason))
        else:
            state = 'unchanged' if name in fixed else 'ready'
            create.append(dict(path=name, state=state, action=action))
            fixed.add(name)
            available.add(name)
    items = [_diff(catalog, item, available) for item in plan.get('items', [])]
    counts = Counter(catalog.subtree)
    for item in items:
        for change in item.get('views', []):
            counts[change['path']] += change['visible_after'] - change['visible_before']
    related = _related(plan)
    disappearing = sorted(p for p in related if p in catalog.names and not counts[p]
                          and not any(under(t, p) for t in fixed))
    ready = all(r['state'] != 'blocked' for r in create + items)
    changed = any(r['state'] == 'ready' for r in create + items)
    report = dict(ready=ready, revision=None, create=create, items=items, disappearing=disappearing,
                  skipped=dict(catalog.skipped))
    if ready and changed:
        nodes = [catalog.node(p) for p in sorted(related)]
        report['revision'] = maps.digest(['category-plan-v1', catalog.key, plan, nodes,
                                          catalog.rules.signature(related), report])
    return report


def check(condition):
    if not condition:
        raise Failure('VERSION_CONFLICT')


def write_tags(root, row, after, verify):
    """Validate again inside the individual paper lock. Preserve every unrelated field."""
    ws = maps.workspace(root, row.id)

    def update(item):
        check(read_record(root, row.id) == row and tuple(item.get('tags', [])) == row.tags)
        verify()
        item.update(tags=list(after), updated=store.now_iso())

    ws.update('item', update)
    return replace(row, tags=tuple(after))


def _commit(catalog, plan, report):
    receipts = dict(ready=True, revision=report['revision'], create=[], items=[])
    for key, field in [('create', 'path'), ('items', 'id')]:
        receipts[key] = [{field: r[field], 'state': 'not_submitted'} for r in report[key]]
    names = _related(plan)
    rules = catalog.rules.signature(names)
    cats = catalog.side.get('cats', [])

    def verify():
        check(sidebar().get('cats', []) == cats)
        check(Rules(catalog.rules.watch).signature(names) == rules)

    for key in ('create', 'items'):
        for receipt, change in zip(receipts[key], report[key]):
            try:
                if change['state'] == 'unchanged':
                    if key == 'items':
                        check(read_record(catalog.root, change['id']) == catalog.records[change['id']])
                    verify()
                    receipt.update(state='unchanged')
                elif key == 'create':
                    verify()
                    cats = [*cats, change['path']]
                    prefs.save({'library': {'cats': cats}})
                    receipt.update(state='applied', action=change['action'])
                else:
                    row = catalog.records[change['id']]
                    after = [t for t in row.tags if t not in change['remove']] + change['add']
                    result = write_tags(catalog.root, row, after, verify)
                    receipt.update(state='applied', add=change['add'], remove=change['remove'],
                                   membership_revision=result.revision)
            except Failure:
                receipt.update(state='rejected')
                return dict(receipts, code='VERSION_CONFLICT')
            except Exception:
                receipt.update(state='unknown')
                return dict(receipts, code='OUTCOME_UNKNOWN')
    return receipts


def execute(app, request):
    validate(request)
    with app.folder_watch.lock, prefs.lock, store.item_lock:
        try:
            catalog = Catalog(app, request.get('id'))
            if 'plan' not in request:
                return catalog.query(request)
            if structure.pending(app):
                raise Failure('BUSY')
            plan = request['plan']
            if 'action' in plan:
                return structure.run(app, catalog, request)
            report = preview(catalog, plan)
            if request['mode'] == 'dry-run':
                return report
            check(report['revision'] == request['if_revision'])
            return _commit(catalog, plan, report)
        except (ValueError, OSError, RecursionError):
            raise Failure('UNSUPPORTED_DATA') from None
