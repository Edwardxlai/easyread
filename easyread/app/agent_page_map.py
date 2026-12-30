"""Bounded, read-only PDF evidence. No source PDF, reader state or service access."""
import hashlib
import json
import os
import re
import stat
import unicodedata
from pathlib import Path

from . import agent_projection as view
from .agent_protocol import Failure
from ..library.store import Workspace
from ..translate.page_scope import REFERENCE_HEADING

MAX_TEXT = 1 << 20
REVISION = re.compile('[0-9a-f]{64}')
HEADING = re.compile(r'^(?:\d+(?:\.\d+)*\.?\s+\S|[A-Z][. ]\s*[A-Z]|[A-Z][A-Z ]{3,}$)')
SECTION = re.compile(r'^(?:appendix|proof|supplementary|abstract|conclusions?|checklist|acknowledg\w*)\b', re.I)


def digest(value):
    raw = json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def stamp(path, *, directory=False):
    try:
        s = path.lstat()
    except FileNotFoundError:
        return None
    view.require((stat.S_ISDIR if directory else stat.S_ISREG)(s.st_mode))
    view.require(not getattr(s, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    return s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def workspace(root, pid):
    view.require(view.ID.fullmatch(pid))
    folder = Path(root).resolve() / pid
    if not stamp(folder, directory=True) or not stamp(folder / 'paper.json'):
        raise Failure('NOT_FOUND', pid)
    ws = Workspace(folder)
    view.require(ws.root == folder)
    ws.strict_json = True
    return ws


def page_count(paper):
    meta = paper['meta']
    count = view.number(meta.get('page_count'))
    pages = view.records(meta, 'pages')
    view.require(len(pages) == count and all(view.number(p.get('n')) == n for n, p in enumerate(pages, 1)))
    return count


def _path(ws, n):
    return ws.root / 'extract' / f'page-{n:03d}.txt'


def map_revision(ws, count):
    stamp(ws.root, directory=True)
    stamp(ws.root / 'extract', directory=True)
    files = [stamp(_path(ws, n)) for n in range(1, count + 1)]
    # Index in this list determines the physical page; page_count enforces 1..N.
    return digest(['page-map-v1', ws.id, files])


def _open_text(path, flags):
    return os.open(path, flags | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))


def _text(ws, n):
    try:
        stamp(ws.root / 'extract', directory=True)
        path = _path(ws, n)
        version = stamp(path)
        if version is None:
            return 'missing', ''
        with open(path, 'rb', buffering=0, opener=_open_text) as f:
            opened = os.fstat(f.fileno())
            view.require(stat.S_ISREG(opened.st_mode))
            # Some Windows filesystems don't expose an inode for an open handle.
            if opened.st_ino and version[0] and opened.st_ino != version[0]:
                return 'unreadable', ''
            raw = f.read(MAX_TEXT + 1)
        if len(raw) > MAX_TEXT:
            return 'oversize', ''
        text = raw.decode('utf-8')
        visible = any(not c.isspace() and unicodedata.category(c) not in ('Cc', 'Cf') for c in text)
        return ('ok' if visible else 'empty'), text
    except FileNotFoundError:
        return 'missing', ''
    except (OSError, UnicodeError):
        return 'unreadable', ''


def _item(n, state, text):
    clean = ''.join(c for c in text.replace('\r\n', '\n').replace('\r', '\n').replace('\t', ' ')
                    if c == '\n' or unicodedata.category(c) not in ('Cc', 'Cf')).strip()
    headings, other = [], []
    for line in clean.splitlines():
        line = line.strip()
        if not line or len(line) > 160:
            continue
        if REFERENCE_HEADING.fullmatch(line) and line[:80] not in headings:
            headings = [line[:80], *headings[:3]]
        elif len(headings) < 4 and SECTION.match(line):
            headings.append(line[:80])
        elif len(other) < 4 and HEADING.match(line):
            other.append(line[:80])
    return dict(page=n, text_state=state, char_count=len(text) if state in ('ok', 'empty') else None,
                head=clean[:160], tail=clean[160:][-160:], headings=list(dict.fromkeys(headings + other))[:4])


def scan(ws, count, offset=0, limit=0):
    """Find the first reference heading even outside the requested window."""
    ref, reliable = None, True
    items, remaining = [], view.BUDGET - 2
    for n in range(1, count + 1):
        wanted = n > offset and len(items) < limit
        if ref and not wanted:
            if n <= offset and limit:
                continue
            break
        state, text = _text(ws, n)
        if not ref:
            reliable &= state == 'ok'
            if n >= 2 and any(REFERENCE_HEADING.fullmatch(line.strip()) for line in text.splitlines()):
                ref = n
        if wanted:
            item = _item(n, state, text)
            remaining -= len(json.dumps(item, ensure_ascii=False, separators=(',', ':'))) + bool(items)
            if remaining < 0:
                limit = 0
            else:
                items.append(item)
    return ref, reliable, items


def read(root, args):
    for _ in range(2):
        try:
            ws = workspace(root, args.id)
        except Failure as exc:
            if args.if_revision and exc.error['code'] == 'NOT_FOUND':
                raise Failure('VERSION_CONFLICT') from None
            raise
        before = stamp(ws.paper_path)
        count = page_count(view.paper_for(ws))
        version = map_revision(ws, count)
        ref, _, items = scan(ws, count, args.offset, args.limit)
        if version == map_revision(ws, count) and before == stamp(ws.paper_path):
            if args.if_revision and args.if_revision != version:
                raise Failure('VERSION_CONFLICT')
            end = args.offset + len(items)
            return dict(id=ws.id, page_count=count, references_page=ref, revision=version,
                        items=items, next_offset=end if end < count else None)
    raise Failure('INTERNAL', retryable=True)
