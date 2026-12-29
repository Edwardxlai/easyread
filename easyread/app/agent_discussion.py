"""Agent-only append policy. The library owns the lock, merge and atomic save."""
from __future__ import annotations

import json
import sys

from . import agent_projection as view, agent_reads as reads
from .agent_protocol import SUMMARY, Failure
from ..library import paperdata
from ..library.store import DataReadError

ACTIONS = ('summary', 'reply')


class AlreadyPresent(Exception):
    """Abort Workspace.update without replacing the discussion file."""


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError()
    return fields


def covers(guards, anchor):
    return any(g['part'] == 'blocks' and ('anchor' not in g or g['anchor'] == anchor) for g in guards)


def validate_guards(item, action, private):
    guards = view.array(item.get('guards'))
    if not 1 <= len(guards) <= 8:
        raise Failure('INVALID_INPUT')
    scopes = []
    for guard in guards:
        scope = view.obj(guard).copy()
        if not reads.REVISION.fullmatch(view.string(scope.pop('revision', None))):
            raise Failure('INVALID_INPUT')
        reads.validate_scope(scope)
        if scope in scopes:
            raise Failure('INVALID_INPUT')
        scopes.append(scope)
    reads.authorize(action == 'reply' or any(map(reads.is_private, scopes)), private)
    if action == 'reply':
        if {'part': 'questions', 'note_id': item['note_id']} not in scopes or not any(g['part'] == 'blocks' for g in scopes):
            raise Failure('INVALID_INPUT')
    elif not covers(scopes, item.get('anchor')):
        raise Failure('INVALID_INPUT')


def discussion_input(action, private):
    if action == 'reply' and not private:
        raise Failure('PRIVATE_SCOPE_REQUIRED')
    try:
        if sys.stdin is None or sys.stdin.isatty():
            raise ValueError()
        raw = sys.stdin.buffer.read().decode('utf-8')
        item = view.obj(json.loads(raw, object_pairs_hook=unique_fields))
        allowed = {'body', 'note_id'} if action == 'reply' else {'body', 'anchor'}
        if action:
            allowed.add('guards')
        if item.keys() - allowed or (action == 'reply' and 'note_id' not in item):
            raise ValueError()
        for key in item.keys() - {'guards'}:
            if not view.string(item[key]).strip():
                raise ValueError()
        if 'body' not in item or len(item['body']) > 6000:
            raise ValueError()
        if action:
            validate_guards(item, action, private)
        elif private:
            raise ValueError()
    except (ValueError, RecursionError):
        raise Failure('INVALID_INPUT') from None
    return item


def check_target(snapshot, item, action):
    entries = snapshot.entries
    view.unique_ids(entries)
    anchor = item.get('anchor')
    if action == 'reply':
        target = {'part': 'questions', 'note_id': item['note_id']}
        question = snapshot.project(target, [], checked=True)[0]
        anchor = question.get('anchor')
        if anchor == 'head':
            anchor = None
    if action and anchor and anchor not in snapshot.blocks:
        raise Failure('VERSION_CONFLICT')
    if not action and anchor:
        if sum(b.get('id') == anchor for b in view.records(snapshot.paper, 'blocks')) != 1:
            raise Failure('INVALID_INPUT')
    if action == 'reply':
        if question['answered']:
            raise AlreadyPresent()
    elif any(all(e.get(k) == v for k, v in SUMMARY.items()) for e in entries):
        raise AlreadyPresent()
    return anchor


def verify(snapshot, guards, anchor):
    if view.job_info(snapshot.ws)['job_state'] in view.ACTIVE:
        raise Failure('BUSY')
    for guard in guards:
        scope = guard.copy()
        expected = scope.pop('revision')
        rows = snapshot.project(scope, [], checked=True)
        if reads.revision(snapshot.ws.id, scope, rows) != expected:
            raise Failure('VERSION_CONFLICT')
    if not covers(guards, anchor):
        raise Failure('INVALID_INPUT')


def append(ws, item, action):
    if action == 'reply':
        entry = dict(kind='reply', reply_to=item['note_id'], body=item['body'])
    else:
        entry = dict(SUMMARY, body=item['body'])
        if 'anchor' in item:
            entry['anchor'] = item['anchor']
    validated = False

    def preflight(disc):
        nonlocal validated
        if action and not ws.paper_path.is_file():
            raise Failure('VERSION_CONFLICT')
        snapshot = reads.Snapshot(ws)
        snapshot.entries = view.records(view.obj(disc), 'entries')
        digest = snapshot.paper['meta'].get('source_sha256')
        if digest is not None:
            view.require(view.string(digest).startswith(ws.id))
        anchor = check_target(snapshot, item, action)
        if action:
            verify(snapshot, item['guards'], anchor)
        validated = True

    result = dict(id=ws.id, added=True)
    if action:
        result['action'] = action
    try:
        if paperdata.add_discussion(ws, entry, preflight=preflight) != (1, 0):
            raise Failure('OUTCOME_UNKNOWN')
    except AlreadyPresent:
        result['added'] = False
        if action:
            result['reason'] = 'already_present'
    except (Failure, view.Unsupported, DataReadError):
        raise
    except TimeoutError:
        raise Failure('OUTCOME_UNKNOWN' if validated else 'BUSY') from None
    except Exception:
        raise Failure('OUTCOME_UNKNOWN') from None
    return result
