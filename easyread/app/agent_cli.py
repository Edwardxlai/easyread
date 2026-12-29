"""Versioned JSON interface for external agents. Only this command uses machine output."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from . import agent_projection as view, cli, config
from ..library import paperdata
from ..library.library import Library
from ..library.store import DataReadError, read_json
from ..pdf import sources

SUMMARY = {'kind': 'insight', 'title': 'AI 论文总结'}
ERRORS = {
    'INVALID_INPUT': (2, '参数或输入无效'),
    'NOT_FOUND': (3, '找不到论文或文件'),
    'SOURCE_UNAVAILABLE': (3, '无法取得可用 PDF'),
    'BUSY': (4, '任务已排队、运行中或待确认'),
    'OUTCOME_UNKNOWN': (4, '无法确认写入结果，请先查询状态'),
    'UNSUPPORTED_DATA': (5, '数据或当前设置不支持此操作'),
    'INTERNAL': (5, '操作未完成'),
}
OPERATIONS = {
    'list': {'--offset': '>=0, default 0', '--limit': '1..100, default 30'},
    'import': {'SOURCE': 'local PDF, bare DOI or arXiv ID'},
    'status': {'ID': '[0-9a-f]{12}'},
    'read': {'ID': '[0-9a-f]{12}', '--part': 'blocks (default), references, summary', '--offset': '>=0, default 0',
             '--limit': '1..50, default 20', '--char-offset': '>=0, requires --limit 1'},
    'translate': {'ID': '[0-9a-f]{12}'},
    'discuss': {'ID': '[0-9a-f]{12}', 'stdin': {'body': '1..6000 characters', 'anchor': 'optional block ID'}},
}


class Failure(Exception):
    def __init__(self, code, pid=None, *, retryable=False):
        self.exit_code, message = ERRORS[code]
        self.error = dict(code=code, retryable=retryable, message=message)
        if pid:
            self.error['id'] = pid


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Failure('INVALID_INPUT')


def parse(argv):
    if not argv or argv[0] not in OPERATIONS:
        raise Failure('INVALID_INPUT')
    op = argv[0]
    parser = Parser(add_help=False, allow_abbrev=False)
    if op != 'list':
        parser.add_argument('source' if op == 'import' else 'id')
    if op in ('list', 'read'):
        parser.add_argument('--offset', type=int, default=0)
        parser.add_argument('--limit', type=int, default=30 if op == 'list' else 20)
    if op == 'read':
        parser.add_argument('--part', choices=('blocks', 'references', 'summary'), default='blocks')
        parser.add_argument('--char-offset', type=int)
    args = parser.parse_args(argv[1:])
    if hasattr(args, 'id') and not view.ID.fullmatch(args.id):
        raise Failure('INVALID_INPUT')
    if op in ('list', 'read') and (args.offset < 0 or not 1 <= args.limit <= (100 if op == 'list' else 50)):
        raise Failure('INVALID_INPUT')
    if op == 'read' and args.char_offset is not None and (args.char_offset < 0 or args.limit != 1):
        raise Failure('INVALID_INPUT')
    return op, args


class ImportLibrary(Library):
    """Refuse to initialize over an incomplete workspace containing user files."""

    def _create_pdf(self, digest, *args, **kwargs):
        folder = self.root / digest[:12]
        if folder.is_symlink() or (folder.exists() and not (folder / 'paper.json').is_file()):
            raise Failure('UNSUPPORTED_DATA')
        return super()._create_pdf(digest, *args, **kwargs)


def import_pdf(source):
    local = source.lower().endswith('.pdf')
    if local:
        if '://' in source:
            raise Failure('INVALID_INPUT')
        try:
            path = Path(source).expanduser()
        except RuntimeError:
            raise Failure('NOT_FOUND') from None
        if not path.is_file():
            raise Failure('NOT_FOUND')
        source = path
    elif not (sources.DOI_RE.fullmatch(source) or sources.ARXIV_RE.fullmatch(source)):
        raise Failure('INVALID_INPUT')
    root = Path(config.load()['library_dir']).resolve()
    verified_server(root)
    library = ImportLibrary(root)
    try:
        ws, fresh = cli.import_source(library, source, local=local)
    except sources.SourceError:
        raise Failure('SOURCE_UNAVAILABLE') from None
    except ValueError:
        raise Failure('INVALID_INPUT' if local else 'SOURCE_UNAVAILABLE') from None
    except FileNotFoundError:
        raise Failure('NOT_FOUND' if local and not source.is_file() else 'INTERNAL') from None
    except OSError:
        # sources._get wraps download failures in SourceError. Storage may fail separately.
        raise Failure('INTERNAL') from None
    view.require(view.ID.fullmatch(ws.id) and ws.root.parent == library.root)
    try:
        paper = view.paper_for(ws)
        if not fresh and not paper['meta'].get('pages'):
            check_idle(ws)
        cli.prepare_import(ws, fresh)
        view.require(view.translation_info(view.paper_for(ws))['pages'])
    except Failure as exc:
        raise Failure(exc.error['code'], ws.id) from None
    except (DataReadError, view.Unsupported):
        raise Failure('UNSUPPORTED_DATA', ws.id) from None
    except Exception:
        raise Failure('INTERNAL', ws.id) from None
    return dict(id=ws.id, created=fresh, prepared=True)


def check_idle(ws):
    if view.job_info(ws)['job_state'] in view.ACTIVE:
        raise Failure('BUSY')


def check_translation(ws, paper):
    check_idle(ws)
    info = view.translation_info(paper)
    view.require(info['pages'])
    # The existing translator replaces unfinished pages, except original-only
    # pages which it fills in place. Protect manually added blocks on unmarked pages.
    safe = set(info['done_pages']) | set(info['en_pages'])
    for block in view.records(paper, 'blocks'):
        view.require(view.number(block.get('page')) in safe)


def verified_server(root):
    # Only a missing record permits offline writes. A stale record is ambiguous.
    absent = object()
    try:
        info = read_json(config.SERVER_INFO, absent)
        if info is absent:
            return None
        url = info['url']
        if not re.fullmatch(r'http://127\.0\.0\.1:[0-9]{1,5}', url):
            raise Failure('OUTCOME_UNKNOWN')
        with urllib.request.urlopen(url + '/api/library/location', timeout=5) as response:
            location = json.load(response)
        path = Path(location['path'])
        if (location['library_status'] == 'idle' and location['moving'] is False
                and not location.get('restart_required') and path.is_absolute() and path.resolve() == root):
            return url
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        raise Failure('OUTCOME_UNKNOWN') from None
    raise Failure('OUTCOME_UNKNOWN')


def submit(url, ws):
    # The existing endpoint treats a pending confirmation specially. Check again
    # after obtaining the token, immediately before sending the one POST.
    def recheck():
        check_translation(ws, view.paper_for(ws))

    with cli.submit_translation(url, ws, None, before_submit=recheck, timeout=10) as response:
        if json.load(response).get('ok') is not True:
            raise Failure('OUTCOME_UNKNOWN')


def translate(library, ws, paper, cfg):
    from ..engines.engines import CLI_ENGINES
    check_translation(ws, paper)
    view.require(cfg.get('engine') in (*CLI_ENGINES, 'openai'))
    if cfg['engine'] == 'openai':
        from ..engines.detect import ready
        view.require(ready(cfg, {}))
    url = verified_server(library.root)
    try:
        if url:
            submit(url, ws)
            return dict(id=ws.id, mode='queued', failed_pages=[], repair_pages=None)
        check_translation(ws, view.paper_for(ws))
        failed, repair = cli.foreground_translation(ws, None, cfg, library=library)
        return dict(id=ws.id, mode='foreground', failed_pages=view.pages(sorted(failed)), repair_pages=view.pages(repair))
    except Failure:
        raise
    except urllib.error.HTTPError as exc:
        if exc.code == 400:
            try:
                check_idle(ws)
            except (OSError, ValueError):
                raise Failure('OUTCOME_UNKNOWN') from None
        raise Failure('OUTCOME_UNKNOWN') from None
    except (Exception, SystemExit):
        raise Failure('OUTCOME_UNKNOWN') from None


def discussion_input():
    def unique_fields(pairs):
        fields = dict(pairs)
        if len(fields) != len(pairs):
            raise ValueError()
        return fields

    try:
        if sys.stdin is None or sys.stdin.isatty():
            raise ValueError()
        raw = sys.stdin.buffer.read().decode('utf-8')
        item = json.loads(raw, object_pairs_hook=unique_fields)
        if not isinstance(item, dict) or item.keys() - {'body', 'anchor'}:
            raise ValueError()
        body = view.string(item.get('body'))
        if not body.strip() or len(body) > 6000 or ('anchor' in item and not view.string(item['anchor']).strip()):
            raise ValueError()
    except (ValueError, RecursionError):
        raise Failure('INVALID_INPUT') from None
    return item


class AlreadyPresent(Exception):
    """Abort Workspace.update without replacing the discussion file."""


def discuss(ws, item):
    verified_server(ws.root.parent)
    validated = False

    def preflight(disc):
        nonlocal validated
        paper = view.paper_for(ws)
        entries = view.records(view.obj(disc), 'entries')
        view.unique_ids(entries)
        if 'anchor' in item:
            matches = sum(b.get('id') == item['anchor'] for b in view.records(paper, 'blocks'))
            if matches != 1:
                raise Failure('INVALID_INPUT')
        if any(all(e.get(k) == v for k, v in SUMMARY.items()) for e in entries):
            raise AlreadyPresent()
        validated = True

    try:
        if paperdata.add_discussion(ws, {**SUMMARY, **item}, preflight=preflight) != (1, 0):
            raise Failure('OUTCOME_UNKNOWN')
    except AlreadyPresent:
        return dict(id=ws.id, added=False)
    except (Failure, view.Unsupported, DataReadError):
        raise
    except TimeoutError:
        raise Failure('OUTCOME_UNKNOWN' if validated else 'BUSY') from None
    except Exception:
        raise Failure('OUTCOME_UNKNOWN') from None
    return dict(id=ws.id, added=True)


def dispatch(argv, warnings):
    if argv in (['--help'], ['-h']):
        return {'operations': OPERATIONS, 'exit_codes': {k: v[0] for k, v in ERRORS.items()}}
    if len(argv) == 2 and argv[0] in OPERATIONS and argv[1] in ('--help', '-h'):
        return {'operations': {argv[0]: OPERATIONS[argv[0]]}}
    op, args = parse(argv)
    if op == 'import':
        return import_pdf(args.source)
    if op == 'discuss':
        item = discussion_input()
    cfg = config.load()
    root = Path(cfg['library_dir'])
    if not root.exists():
        if op == 'list':
            warnings.append({'code': 'LIBRARY_MISSING'})
            return {'items': [], 'next_offset': None}
        raise Failure('NOT_FOUND')
    view.require(root.is_dir())
    lib = Library(root)
    if op == 'list':
        return view.listing(lib, args.offset, args.limit, warnings)
    ws = lib.ws(args.id)
    if not ws:
        raise Failure('NOT_FOUND')
    view.require(ws.root == lib.root / args.id)
    paper = view.paper_for(ws)
    if op == 'translate':
        return translate(lib, ws, paper, cfg)
    if op == 'discuss':
        return discuss(ws, item)
    if op == 'status':
        return view.status(ws, paper, SUMMARY)
    if op == 'read':
        try:
            return view.read(ws, paper, args, SUMMARY)
        except IndexError:
            raise Failure('INVALID_INPUT') from None
    raise Failure('INVALID_INPUT')


def main(argv):
    warnings = []
    failure = None
    # Legacy progress and third-party diagnostics can contain full paths or model output.
    with open(os.devnull, 'w', encoding='utf-8') as sink, redirect_stdout(sink), redirect_stderr(sink):
        try:
            data = dispatch(argv, warnings)
            output = json.dumps(dict(v=1, ok=True, data=data, warnings=warnings), ensure_ascii=False)
            output.encode('utf-8')
        except Failure as exc:
            failure = exc
        except (view.Unsupported, DataReadError, UnicodeError, json.JSONDecodeError, RecursionError):
            failure = Failure('UNSUPPORTED_DATA')
        except (TimeoutError, BlockingIOError):
            failure = Failure('INTERNAL', retryable=argv[0] in ('list', 'read', 'status'))
        except (Exception, SystemExit):
            failure = Failure('INTERNAL')
    if failure:
        output = json.dumps(dict(v=1, ok=False, error=failure.error), ensure_ascii=False)
    print(output)
    if failure:
        raise SystemExit(failure.exit_code)
