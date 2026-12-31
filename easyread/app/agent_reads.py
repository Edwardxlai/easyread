"""Read scopes and semantic preconditions shared by pagination and discussion writes."""
from __future__ import annotations

import hashlib
import json
import re
from functools import cached_property

from . import agent_private as private, agent_projection as view
from .agent_protocol import SUMMARY, Failure
from ..library.store import file_version

PRIVATE_PARTS = ('edits', *private.KINDS, 'paper-note', 'discussions')
SCOPED = ('effective', *PRIVATE_PARTS)
PARTS = ('blocks', 'references', 'summary', *PRIVATE_PARTS)
REVISION = re.compile('[0-9a-f]{64}')


def validate_scope(scope):
    part = scope.get('part')
    allowed = {'part'}
    if not isinstance(part, str):
        raise Failure('INVALID_INPUT')
    if part in ('blocks', 'edits', *private.KINDS, 'discussions'):
        allowed.add('anchor')
    if 'anchor' not in scope:
        if part in private.KINDS:
            allowed.add('note_id')
        if part == 'discussions':
            allowed.add('reply_to')
    if part == 'questions' and 'note_id' not in scope and scope.get('unanswered') is True:
        allowed.add('unanswered')
    if part == 'blocks' and scope.get('view') == 'effective':
        allowed.add('view')
    if part not in PARTS or scope.keys() - allowed:
        raise Failure('INVALID_INPUT')
    for key, value in scope.items():
        if key == 'unanswered':
            continue
        if not isinstance(value, str) or not value.strip():
            raise Failure('INVALID_INPUT')
        try:
            value.encode('utf-8')
        except UnicodeError:
            raise Failure('INVALID_INPUT') from None


def is_private(scope):
    return scope['part'] in PRIVATE_PARTS or scope.get('view') == 'effective'


def authorize(required, enabled):
    if required and not enabled:
        raise Failure('PRIVATE_SCOPE_REQUIRED')
    if enabled and not required:
        raise Failure('INVALID_INPUT')


def selection(args):
    scope = {'part': args.part}
    for key in ('anchor', 'note_id', 'reply_to'):
        if getattr(args, key) is not None:
            scope[key] = getattr(args, key)
    if args.unanswered:
        scope['unanswered'] = True
    if args.view is not None:
        if args.part != 'blocks':
            raise Failure('INVALID_INPUT')
        if args.view != 'source':
            scope['view'] = args.view
    validate_scope(scope)
    authorize(is_private(scope), args.private)
    if args.if_revision is not None and (not args.consistent or not REVISION.fullmatch(args.if_revision)):
        raise Failure('INVALID_INPUT')
    return scope


class Snapshot:
    """Reuse loaded files within one read or one locked merge."""

    def __init__(self, ws):
        self.ws = ws
        self.paper = view.paper_for(ws)

    @cached_property
    def reader(self):
        return view.obj(self.ws.load('reader'))

    @cached_property
    def entries(self):
        return view.records(view.obj(self.ws.load('discussion')), 'entries')

    @cached_property
    def blocks(self):
        return block_index(view.records(self.paper, 'blocks'))

    @cached_property
    def public_blocks(self):
        return block_index(view.public_blocks(self.paper))

    def project(self, scope, warnings, *, checked=False):
        part = scope['part']
        anchor = scope.get('anchor')
        if anchor and needs_blocks(scope):
            blocks = self.blocks if is_private(scope) else self.public_blocks
            if anchor not in blocks:
                raise Failure('VERSION_CONFLICT' if checked else 'NOT_FOUND')
        if part == 'paper-note':
            return private.paper_note(self.reader, warnings)
        if part == 'discussions':
            return private.discussions(self.entries, scope, warnings)
        if part in private.KINDS:
            entries = self.entries if part == 'questions' else []
            rows = private.notes(self.reader, entries, scope, warnings)
            if not rows and 'note_id' in scope:
                raise Failure('VERSION_CONFLICT' if checked else 'NOT_FOUND')
            return rows
        if is_private(scope):
            return private.edited_blocks(self.blocks, self.reader, scope, warnings)
        if part == 'summary':
            rows = [e for e in self.entries if all(e.get(k) == v for k, v in SUMMARY.items())]
            items = [view.project(row, part) for row in rows]
            for item in items:
                item['body'] = private.clean(item['body'], warnings)
            return items
        elif part == 'blocks':
            rows = [self.public_blocks[anchor]] if anchor else self.public_blocks.values()
        else:
            rows = view.records(self.paper, part)
            ids = [row['id'] for row in rows if 'id' in row]
            view.require(all(type(i) in (int, str) for i in ids) and len(ids) == len(set(ids)))
        return [view.project(row, part) for row in rows]


def block_index(rows):
    view.unique_ids(rows)
    return {b['id']: b for b in rows}


def revision(pid, scope, items):
    data = ['easyread.agent.v1', pid, scope, items]
    encoded = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(encoded.encode('utf-8')).hexdigest()


def needs_blocks(scope):
    # The reader's heading sentinel is a real note/discussion anchor, not a block.
    return scope['part'] in ('blocks', 'edits') or scope.get('anchor') not in (None, 'head')


def versions(ws, scope):
    paths = []
    if needs_blocks(scope) or scope['part'] == 'references':
        paths.append(ws.paper_path)
    if is_private(scope) and scope['part'] != 'discussions':
        paths.append(ws.reader_path)
    if scope['part'] in ('summary', 'discussions', 'questions'):
        paths.append(ws.discussion_path)
    return tuple(file_version(path) for path in paths)


def read(ws, args, warnings):
    scope = args.scope
    if args.consistent:
        before = versions(ws, scope)
    try:
        items = Snapshot(ws).project(scope, warnings, checked=args.if_revision is not None)
        if args.consistent:
            rev = revision(ws.id, scope, items)
            if args.if_revision and args.if_revision != rev:
                raise Failure('VERSION_CONFLICT')
        data = view.paginate(items, args)
    except IndexError:
        raise Failure('INVALID_INPUT') from None
    finally:
        # Even a missing target may be the result of a concurrent replacement.
        if args.consistent and before != versions(ws, scope):
            raise Failure('VERSION_CONFLICT')
    if args.consistent:
        data['guard'] = dict(scope, revision=rev)
    return data
