"""Confirmed subtree changes with a per-library, roll-forward intent journal."""
from __future__ import annotations

from dataclasses import replace

from ..app import agent_page_map as maps, agent_projection as view, prefs
from ..app.agent_protocol import Failure
from ..app.log import log
from . import store
from .category_catalog import Catalog, Rules, ancestors, library_key, paths, sidebar, under, valid_path


def _journal(app):
    key = library_key(app.lib.root)
    return prefs.path().with_name(f'.category-change-{key}.json')


def pending(app):
    return maps.stamp(_journal(app)) is not None


def _move(name, source, target):
    if not under(name, source):
        return name
    return target + name[len(source):] if target else None


def _side_change(side, source, target):
    changes = {}
    for key in prefs.SIDE_FIELDS:
        prefix = 'c:' if key in ('hidden', 'pinned') else ''
        values = []
        for value in paths(side.get(key, [])):
            if value.startswith(prefix):
                name = _move(value[len(prefix):], source, target)
                if not name:
                    continue
                value = prefix + name
            if value not in values:
                values.append(value)
        changes[key] = values
    moves = view.array(side.get('category_moves', []))
    changes['category_moves'] = [*moves, {'from': source, 'to': target}]
    return changes


def _side_version(side):
    return prefs.library_state({'library': side})['library_revision']


def _rules_ok(rules, names):
    for name in names:
        flags = rules.flags(name)
        if not flags['writable'] or flags['auto_translate'] or any(p in rules.projects for p in ancestors(name)):
            return False
    return True


def _preview(catalog, plan):
    source, target, action = plan['path'], plan.get('target'), plan['action']
    parent, _, leaf = source.rpartition('/')
    new_parent, _, new_leaf = (target or '').rpartition('/')
    mapping = {p: _move(p, source, target) for p in sorted(catalog.names) if under(p, source)}
    affected = [r for r in catalog.records.values() if any(t in mapping for t in r.tags)]
    touched = set(mapping) | {t for t in mapping.values() if t}
    reason = None
    if source not in mapping:
        reason = 'MISSING_CATEGORY'
    elif catalog.skipped['UNREADABLE_RECORD']:
        reason = 'INCOMPLETE_INVENTORY'
    elif any(r.reason for r in affected):
        reason = 'UNWRITABLE_MEMBER'
    elif not target and (affected or len(mapping) > 1):
        reason = 'NOT_EMPTY'
    elif target and under(target, source):
        reason = 'CYCLE_OR_SAME_NAME'
    elif target in catalog.names:
        reason = 'ALREADY_EXISTS'
    elif new_parent and new_parent not in catalog.names:
        reason = 'MISSING_PARENT'
    elif (action == 'rename' and parent != new_parent) or (action == 'reparent' and leaf != new_leaf):
        reason = 'INVALID_TARGET'
    elif not all(valid_path(t) for t in touched):
        reason = 'UNSUPPORTED_PATH'
    elif not _rules_ok(catalog.rules, touched):
        reason = 'MANAGED_CATEGORY'
    items = [dict(id=r.id, title=r.title, paths=[t for t in r.tags if t in mapping])
             for r in affected if not r.reason]
    report = dict(ready=not reason, revision=None, create=[], items=items, skipped=dict(catalog.skipped),
                  structure=dict(path=source, target=target, state='blocked' if reason else 'ready',
                                 mapping=[dict(path=p, target=t) for p, t in mapping.items()]))
    if reason:
        report['structure']['reason'] = reason
        return report, None
    changed_side = _side_change(catalog.side, source, target)
    members = {}
    for row in affected:
        after = replace(row, tags=tuple(mapping.get(t, t) for t in row.tags))
        members[row.id] = [row.revision, after.revision]
    intent = dict(library=catalog.key, plan=plan, members=members, before=_side_version(catalog.side),
                  after=_side_version(changed_side), paths=sorted(touched))
    nodes = [catalog.node(p) for p in sorted({name for t in touched for name in ancestors(t)})]
    report['revision'] = maps.digest(['category-structure-v1', intent, nodes, report])
    return report, intent


def _finish(app, catalog, intent):
    """On restart tolerate exactly the two recorded revisions, never infer new members."""
    from .categories import check, write_tags
    plan = intent['plan']
    source, target = plan['path'], plan.get('target')
    members = intent['members']
    check(intent['library'] == catalog.key and not catalog.skipped['UNREADABLE_RECORD'])
    check(_rules_ok(catalog.rules, intent['paths']))
    for row in catalog.records.values():
        if any(under(t, source) or target and under(t, target) for t in row.tags):
            check(row.id in members)
    for pid, versions in members.items():
        row = catalog.records.get(pid)
        check(row and not row.reason and row.revision in versions)
    for name in catalog.names:
        if under(name, source) or target and under(name, target):
            check(name in intent['paths'])

    def verify():
        check(_side_version(sidebar()) in (intent['before'], intent['after']))
        check(_rules_ok(Rules(app.folder_watch), intent['paths']))

    verify()
    for pid, (before, after) in members.items():
        row = catalog.records[pid]
        if row.revision == after:
            continue
        tags = tuple(_move(t, source, target) for t in row.tags)
        check(row.revision == before and replace(row, tags=tags).revision == after)
        write_tags(catalog.root, row, tags, verify)
    verify()
    current = sidebar()
    if _side_version(current) == intent['before']:
        patch = _side_change(current, source, target)
        check(_side_version(patch) == intent['after'])
        prefs.save({'library': patch})
    # The journal remains until both files and tree membership have been checked.
    final = Catalog(app)
    check(_side_version(final.side) == intent['after'] and not final.skipped['UNREADABLE_RECORD'])
    check(not any(under(t, source) for t in final.names))
    check(all(final.records[pid].revision == after for pid, (_, after) in members.items()))
    if target:
        check({r.id for r in final.records.values() if any(under(t, target) for t in r.tags)} == members.keys())
    _journal(app).unlink()


def run(app, catalog, request):
    report, intent = _preview(catalog, request['plan'])
    if request['mode'] == 'dry-run':
        return report
    if not intent or request['if_revision'] != report['revision']:
        raise Failure('VERSION_CONFLICT')
    try:
        store.write_json_atomic(_journal(app), intent)
        _finish(app, catalog, intent)
        state = 'applied'
    except Exception:
        state = 'unknown'
        report['code'] = 'OUTCOME_UNKNOWN'
    report['structure']['state'] = state
    for item in report['items']:
        item['state'] = state
    return report


def recover(app):
    """Run before serving requests or starting the watch thread, never from a read or preview."""
    try:
        with app.folder_watch.lock, prefs.lock, store.item_lock:
            if pending(app):
                from .categories import validate
                intent = store.read_json(_journal(app), strict=True)
                validate(dict(mode='dry-run', plan=intent['plan'], if_revision=None))
                _finish(app, Catalog(app), intent)
    except Exception:
        log.warning('Category recovery needs reconciliation. Agent category writes paused.')
