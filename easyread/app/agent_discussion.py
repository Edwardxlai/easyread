"""Agent-only append policy. The library owns the lock, merge and atomic save."""
from __future__ import annotations

import json
import sys

from . import agent_projection as view, agent_reads as reads
from .agent_protocol import SUMMARY, Failure
from ..library import paperdata
from ..library.store import DataReadError, unique_json_fields

REQUIRED = {'summary': set(), 'reply': {'note_id'}, 'suggest': {'anchor', 'key'}}
ACTIONS = tuple(REQUIRED)


class AlreadyPresent(Exception):
    """Abort Workspace.update without replacing the discussion file."""


def covers(guards, anchor, *, effective=False):
    return any(g['part'] == 'blocks' and ('anchor' not in g or g['anchor'] == anchor)
               and (not effective or g.get('view') == 'effective') for g in guards)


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
    if action == 'summary' and any(map(reads.is_private, scopes)):
        failure = Failure('INVALID_INPUT' if private else 'PRIVATE_SCOPE_REQUIRED')
        failure.error['message'] = '公开总结不能使用私人材料，请仅在对话中交付'
        raise failure
    reads.authorize(action in ('reply', 'suggest'), private)
    if action == 'reply':
        if {'part': 'questions', 'note_id': item['note_id']} not in scopes or not any(g['part'] == 'blocks' for g in scopes):
            raise Failure('INVALID_INPUT')
    elif action == 'suggest':
        if not covers(scopes, item['anchor'], effective=True):
            raise Failure('INVALID_INPUT')
    elif not covers(scopes, item.get('anchor')):
        raise Failure('INVALID_INPUT')


def discussion_input(action, private):
    if action in ('reply', 'suggest') and not private:
        raise Failure('PRIVATE_SCOPE_REQUIRED')
    try:
        if sys.stdin is None or sys.stdin.isatty():
            raise ValueError()
        raw = sys.stdin.buffer.read().decode('utf-8')
        item = view.obj(json.loads(raw, object_pairs_hook=unique_json_fields))
        required = {'body'}
        if action:
            required.update(REQUIRED[action], {'guards'})
        optional = {'anchor'} if action in (None, 'summary') else set()
        if item.keys() - required - optional or required - item.keys():
            raise ValueError()
        for key in item.keys() - {'guards'}:
            if not view.string(item[key]).strip():
                raise ValueError()
        if len(item['body']) > 6000:
            raise ValueError()
        if action:
            validate_guards(item, action, private)
        elif private:
            raise ValueError()
    except (ValueError, RecursionError):
        raise Failure('INVALID_INPUT') from None
    return item


def check_target(snapshot, item, action, entry):
    entries = snapshot.entries
    view.unique_ids(entries)
    for existing in entries:
        view.require(view.string(existing.get('body')).strip())
        for key in ('kind', 'title', 'q', 'anchor', 'reply_to'):
            if existing.get(key) is not None:
                view.string(existing[key])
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
    else:
        match = entry if action == 'suggest' else SUMMARY
        if any(all(e.get(k) == v for k, v in match.items()) for e in entries):
            raise AlreadyPresent()
    return anchor


def verify(snapshot, item, anchor):
    guards = item['guards']
    if view.job_info(snapshot.ws)['job_state'] in view.ACTIVE:
        raise Failure('BUSY')
    for guard in guards:
        scope = guard.copy()
        expected = scope.pop('revision')
        rows = snapshot.project(scope, [], checked=True)
        if reads.revision(snapshot.ws.id, scope, rows) != expected:
            raise Failure('VERSION_CONFLICT')
    # A whole-paper source guard only covers publicly visible anchors.
    if anchor and not covers(guards, anchor, effective=True) and anchor not in snapshot.public_blocks:
        raise Failure('VERSION_CONFLICT')
    if 'key' in item:
        from .agent_private import editable
        keys = [key for key, _, _ in editable(snapshot.blocks[anchor])]
        if keys.count(item['key']) != 1:
            raise Failure('INVALID_INPUT')
    if not covers(guards, anchor):
        raise Failure('INVALID_INPUT')


def append(ws, item, action):
    if action == 'reply':
        entry = dict(kind='reply', reply_to=item['note_id'], body=item['body'])
    elif action == 'suggest':
        entry = dict(kind='check', title='AI 译文建议 · ' + item['key'], anchor=item['anchor'], body=item['body'])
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
        anchor = check_target(snapshot, item, action, entry)
        if action:
            verify(snapshot, item, anchor)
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
    except (Failure, view.Unsupported, DataReadError, UnicodeError, RecursionError):
        raise
    except TimeoutError:
        raise Failure('OUTCOME_UNKNOWN' if validated else 'BUSY') from None
    except Exception:
        raise Failure('OUTCOME_UNKNOWN') from None
    return result
