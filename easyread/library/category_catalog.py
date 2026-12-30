"""Read-only category projection. Never invoke Library.summary, a folder scan or a job."""
from __future__ import annotations

import os
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from ..app import agent_page_map as maps, agent_projection as view, prefs
from ..app.agent_protocol import Failure
from .store import Workspace, read_json


BUILTINS = {'all', 'reading', 'unread', 'done', 'starred', 'questions', 'translating', 'uncategorized'}


def valid_path(path):
    parts = path.split('/')
    return (len(parts) <= 2 and parts[0] not in BUILTINS
            and all(s and s == s.strip().strip('\ufeff') and s not in ('.', '..')
                    and len(s.encode('utf-16-le')) <= 60 for s in parts)
            and not any(c in '*?' or unicodedata.category(c) == 'Cc' for c in path))


def under(tag, path):
    return tag == path or tag.startswith(path + '/')


def ancestors(path):
    while path:
        yield path
        path = path.rpartition('/')[0]


def paths(values):
    view.require(all(view.string(s).strip() for s in view.array(values)))
    view.require(len(set(values)) == len(values))
    return values


def library_key(root):
    return maps.digest(['category-library-v1', os.path.normcase(str(root.resolve()))])


def sidebar():
    maps.stamp(prefs.path())
    data = view.obj(read_json(prefs.path(), {}, strict=True))
    side = view.obj(data.get('library', {}))
    paths(side.get('cats', []))
    return side


class Rules:
    def __init__(self, watch):
        # A stale cache or an unreadable rule file must not grant write access.
        maps.stamp(watch.path)
        saved = view.obj(read_json(watch.path, {}, strict=True))
        view.require(watch._roots() == saved)
        self.watch = watch
        self.projects = set()
        self.links = set()
        self.rules = {}
        for entry in saved.values():
            view.obj(entry)
            view.require(type(entry.get('auto_translate', False)) is bool)
            folder = view.string(entry.get('path', ''))
            name = entry.get('category')
            if name is None:
                # Plain watched folders also import into a category derived from their basename.
                if folder and 'project' not in entry:
                    from ..bulk.runner import cat_path
                    root = Path(folder)
                    self.links.add(cat_path(root.name or str(root.anchor).rstrip('/\\:')))
                continue
            view.require(view.string(name).strip() and 'project' in entry and name not in self.rules)
            children = paths(entry.get('subcategories', []))
            self.projects.update([name, *children])
            if folder:
                self.links.update([name, *children])
            self.rules[name] = [folder, children, entry.get('auto_translate', False)]

    def flags(self, path):
        linked = any(p in self.links for p in ancestors(path))
        auto = any(self.rules.get(p, (None, None, False))[2] for p in ancestors(path))
        return dict(linked=linked, auto_translate=auto, writable=valid_path(path) and not linked)

    def signature(self, names):
        return maps.digest([[name, self.rules.get(name), self.flags(name)] for name in sorted(names)])


@dataclass(frozen=True)
class Record:
    id: str
    title: str | None
    identity: str
    tags: tuple[str, ...]
    reason: str | None = None

    @property
    def revision(self):
        return maps.digest(['category-membership-v1', self.identity, self.tags])


def read_record(root, pid):
    folder = root / pid
    view.require(maps.stamp(folder, directory=True) and maps.stamp(folder / 'paper.json'))
    # The importer commits item.json before making paper.json visible.
    view.require(maps.stamp(folder / 'item.json'))
    ws = Workspace(folder)
    view.require(ws.root == folder)
    ws.strict_json = True
    item = view.obj(read_json(ws.item_path, strict=True))
    tags = tuple(paths(item.get('tags', [])))
    paper = view.obj(ws.load('paper'))
    meta = view.obj(paper.get('meta'))
    if not view.ID.fullmatch(pid):
        return Record(pid, None, '', tags, 'UNSUPPORTED_ID')
    if meta.get('source_type', 'pdf') != 'pdf':
        return Record(pid, None, '', tags, 'UNSUPPORTED_SOURCE')
    details = view.metadata(ws, paper, item=item)
    digest = meta.get('source_sha256')
    if digest is not None:
        view.require(maps.REVISION.fullmatch(view.string(digest)) and digest.startswith(pid))
    identity = maps.digest([library_key(root), details, digest])
    return Record(pid, details['title'], identity, tags)


class Catalog:
    def __init__(self, app, only=None):
        self.root = app.lib.root
        self.key = library_key(self.root)
        self.side = sidebar()
        self.rules = Rules(app.folder_watch)
        self.registered = set(self.side.get('cats', []))
        self.fixed = self.registered | self.rules.projects
        self.records = {}
        self.skipped = Counter()
        self.direct = Counter()
        self.subtree = Counter()
        self.other = Counter()
        folders = [self.root / only] if only else sorted(self.root.iterdir())
        for folder in folders:
            if folder.name.startswith('.') or folder.is_file() and not folder.is_symlink():
                continue
            try:
                if not maps.stamp(folder, directory=True) or not maps.stamp(folder / 'paper.json'):
                    continue
                row = read_record(self.root, folder.name)
            except (OSError, ValueError, RecursionError):
                self.skipped['UNREADABLE_RECORD'] += 1
                continue
            self.records[row.id] = row
            if row.reason:
                self.skipped[row.reason] += 1
            self.direct.update(row.tags)
            hits = {p for t in row.tags for p in ancestors(t)}
            self.subtree.update(hits)
            if row.reason:
                self.other.update(hits)
        self.names = self.subtree.keys() | {p for name in self.fixed for p in ancestors(name)}

    def node(self, path):
        return dict(path=path, exists=path in self.names, registered=path in self.registered,
                    direct_count=self.direct[path], subtree_count=self.subtree[path],
                    pdf_count=self.subtree[path] - self.other[path], other_count=self.other[path],
                    **self.rules.flags(path))

    def query(self, request):
        mode, path = request['mode'], request.get('path')
        data = dict(skipped=dict(self.skipped))
        if mode == 'tree':
            names = reversed(list(ancestors(path))) if path else sorted(self.names, key=lambda s: s.split('/'))
            items = [self.node(name) for name in names]
        elif mode == 'paper':
            row = self.records.get(request['id'])
            if not row or row.reason:
                raise Failure('UNSUPPORTED_DATA' if self.skipped else 'NOT_FOUND')
            data.update(id=row.id, membership_revision=row.revision)
            items = list(row.tags)
        else:
            items = []
            for row in self.records.values():
                if row.reason:
                    continue
                matches = [t for t in row.tags if path and (t == path or request.get('include_children') and under(t, path))]
                if matches or (mode == 'uncategorized' and not row.tags):
                    items.append(dict(id=row.id, title=row.title, paths=matches, membership_revision=row.revision))
        scope = {k: v for k, v in request.items() if k not in ('offset', 'limit', 'if_revision')}
        revision = maps.digest(['category-query-v1', self.key, scope, data, items])
        if request['if_revision'] and request['if_revision'] != revision:
            raise Failure('VERSION_CONFLICT')
        start = request['offset']
        end = start + request['limit']
        return dict(data, revision=revision, items=items[start:end], next_offset=end if end < len(items) else None)
