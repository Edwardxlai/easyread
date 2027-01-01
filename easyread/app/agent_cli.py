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
from . import agent_batch, agent_categories, agent_discussion, agent_page_map, agent_progress, agent_reads
from .agent_protocol import ERRORS, SUMMARY, Failure
from ..library.library import Library
from ..library.store import DataReadError, read_json
from ..pdf import sources

OPERATIONS = {
    'list': {'--offset': '>=0, default 0', '--limit': '1..100, default 30'},
    'import': {'SOURCE': 'local PDF (offline by default), bare DOI or arXiv ID (online)',
               '--lookup-metadata': 'local PDF only, allow online lookup by first-page DOI or arXiv ID during preparation'},
    'status': {'ID': '[0-9a-f]{12}',
               '--progress': 'optional structured snapshot for background PDF job.type=translate; '
                             'elapsed_seconds and seconds_since_progress are non-negative integer seconds; '
                             'progress or time fields may be null when absent, unsupported, unstarted, unavailable or unreliable'},
    'read': {'ID': '[0-9a-f]{12}', '--part': ', '.join(agent_reads.PARTS), '--offset': '>=0, default 0',
             '--limit': '1..50, default 20', '--char-offset': '>=0, requires --limit 1',
             '--anchor': 'block ID except references, summary and paper-note; head for notes and discussions',
             '--view': 'blocks: source (default) or effective',
             '--note-id': 'annotations, highlights or questions, excludes --anchor and --unanswered',
             '--reply-to': 'discussions only, excludes --anchor', '--unanswered': 'questions only',
             '--private': 'required per request except source blocks (default), references and summary',
             '--consistent': 'return guard for entire selection',
             '--if-revision': '64 lowercase hex, requires --consistent, reuse on every page and fragment',
             'budget': '16000 compact JSON code points, continue at next_offset or next_char_offset'},
    'page-map': {'ID': '[0-9a-f]{12}, prepared PDF; obtain permission before sharing excerpts',
                 '--offset': '>=0, default 0', '--limit': '1..50, default 20',
                 '--if-revision': '64 lowercase hex, reuse revision across the entire map',
                 'returns': 'page_count, references_page, revision, items (physical page, text_state, char_count, '
                            'head, tail, headings), next_offset; 16000 compact JSON code points; not a write guard'},
    'categories': {'--private': 'required for every page after authorization, including separate permission for full tree',
                   '--tree': 'show direct and deduplicated subtree counts, linked, auto_translate and writable',
                   '--path': 'only with --tree, restrict to this exact path and necessary ancestors',
                   '--paper': '[0-9a-f]{12}, direct memberships and membership_revision',
                   '--members': 'exact category path, direct members by default',
                   '--include-children': 'only with --members', '--uncategorized': 'PDFs with no direct memberships',
                   '--offset': '>=0, default 0', '--limit': '1..100, default 30',
                   '--if-revision': '64 lowercase hex selection revision, required with nonzero offset',
                   'scope': 'choose one of tree, paper, members or uncategorized, requires running same-library server'},
    'category-batch': {'--private': 'required for both modes after authorization, requires running same-library server',
                       '--dry-run': 'read-only preview, inspect ready, revision, create and items before confirmation',
                       '--submit': 'once after explicit confirmation of the exact preview, same stdin, no retry or rollback',
                       '--if-revision': 'required only for --submit, 64 lowercase hex plan revision from a ready preview',
                       'stdin': 'one UTF-8 JSON object (<=256 KiB), v=1, create (up to 20 ordered paths), '
                                'items (up to 50 PDFs) with id, membership_revision, add and/or remove path arrays',
                       'structure': 'separate v=1 object with action rename, reparent or delete-empty, path and full '
                                    'target path (omit target for delete-empty)',
                       'receipts': 'applied, unchanged, rejected, unknown or not_submitted in create, items or structure. '
                                   'Inspect partial receipts in error and verify unknown results by reading before further action'},
    'translate-batch': {'--dry-run': 'read-only preflight; no queue or network',
                        '--submit': 'instead of --dry-run, once after explicit user confirmation; same stdin; '
                                    'requires compatible running server for the same library; no retries or rollback',
                        '--if-revision': 'required only for --submit: 64 lowercase hex plan revision from ready dry-run',
                        'scope': 'new body pages only; adjacent material may reach the model or be repaired; '
                                 'figures and other processing may cost extra; not a token or spend cap',
                        'receipts': 'ordered items: queued or already_covered; on failure error.items may also '
                                    'contain rejected, unknown or not_submitted. Reserve unknown pages; never resend. '
                                    'queued_new_pages is not completion; use status to verify each target',
                        'stdin': 'one UTF-8 JSON object (<=256 KiB): v=1, max_new_pages=1..5000, '
                                 'items (1..50): id, map_revision and either strictly increasing physical '
                                 'pages (integer array) or scope all|body (through References inclusive); '
                                 '5000 target pages total',
                        'returns': 'ready, revision, max_new_pages, new_pages_total, items with state, reason, '
                                   'target_pages, already_translated_pages, new_pages, excluded_pages and '
                                   'pending_boundaries as inclusive [[start,end],...]'},
    'translate': {'ID': '[0-9a-f]{12}'},
    'discuss': {'ID': '[0-9a-f]{12}', '--action': agent_discussion.ACTIONS,
                '--private': 'reply and suggest only. Use public guards for summary. Deliver private findings in chat',
                'stdin': {'body': '1..6000 nonblank characters', 'anchor': 'optional for summary',
                          'guards': 'required, 1..8 distinct scopes copied from read --consistent',
                          'summary': 'blocks guard for whole paper or covering anchor',
                          'reply': 'note_id, exact questions --note-id guard and blocks covering primary anchor',
                          'suggest': 'anchor, key, effective blocks guard covering the field'},
                'preconditions': '--action is required. Writes require an idle task and unchanged evidence. '
                                 'No automatic retries.'},
}


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Failure('INVALID_INPUT')


def parse(argv):
    if not argv or argv[0] not in OPERATIONS:
        raise Failure('INVALID_INPUT')
    op = argv[0]
    parser = Parser(add_help=False, allow_abbrev=False)
    if op not in ('list', 'translate-batch', 'categories', 'category-batch'):
        parser.add_argument('source' if op == 'import' else 'id')
    if op in ('list', 'read', 'page-map', 'categories'):
        parser.add_argument('--offset', type=int, default=0)
        parser.add_argument('--limit', type=int, default=30 if op in ('list', 'categories') else 20)
    if op == 'import':
        parser.add_argument('--lookup-metadata', action='store_true')
    if op in ('import', 'status', 'read', 'discuss', 'page-map', 'translate-batch', 'categories', 'category-batch'):
        options = [arg.partition('=')[0] for arg in argv[1:] if arg.startswith('--')]
        if len(set(options)) != len(options):
            raise Failure('INVALID_INPUT')
    if op in ('translate-batch', 'category-batch'):
        mode = parser.add_mutually_exclusive_group(required=True)
        mode.add_argument('--dry-run', action='store_true')
        mode.add_argument('--submit', action='store_true')
        parser.add_argument('--if-revision')
    if op in ('page-map', 'categories'):
        parser.add_argument('--if-revision')
    if op in ('categories', 'category-batch'):
        parser.add_argument('--private', action='store_true')
    if op == 'categories':
        mode = parser.add_mutually_exclusive_group(required=True)
        mode.add_argument('--tree', action='store_true')
        mode.add_argument('--paper')
        mode.add_argument('--members')
        mode.add_argument('--uncategorized', action='store_true')
        parser.add_argument('--path')
        parser.add_argument('--include-children', action='store_true')
    if op == 'status':
        parser.add_argument('--progress', action='store_true')
    if op == 'read':
        parser.add_argument('--part', choices=agent_reads.PARTS, default='blocks')
        parser.add_argument('--anchor')
        parser.add_argument('--note-id')
        parser.add_argument('--reply-to')
        parser.add_argument('--unanswered', action='store_true')
        parser.add_argument('--view', choices=('source', 'effective'))
        parser.add_argument('--private', action='store_true')
        parser.add_argument('--consistent', action='store_true')
        parser.add_argument('--if-revision')
        parser.add_argument('--char-offset', type=int)
    if op == 'discuss':
        parser.add_argument('--action', choices=agent_discussion.ACTIONS, required=True)
        parser.add_argument('--private', action='store_true')
    args = parser.parse_args(argv[1:])
    if hasattr(args, 'id') and not view.ID.fullmatch(args.id):
        raise Failure('INVALID_INPUT')
    if op in ('categories', 'category-batch'):
        agent_reads.authorize(True, args.private)
    if op in ('translate-batch', 'category-batch'):
        agent_batch.require(args.submit == (args.if_revision is not None))
        if args.submit:
            agent_batch.revision(args.if_revision)
    if op == 'page-map' and args.if_revision is not None and not agent_page_map.REVISION.fullmatch(args.if_revision):
        raise Failure('INVALID_INPUT')
    if op in ('list', 'read', 'page-map') and (args.offset < 0 or not 1 <= args.limit <= (100 if op == 'list' else 50)):
        raise Failure('INVALID_INPUT')
    if op == 'read' and args.char_offset is not None and (args.char_offset < 0 or args.limit != 1):
        raise Failure('INVALID_INPUT')
    if op == 'read':
        args.scope = agent_reads.selection(args)
    return op, args


class ImportLibrary(Library):
    """Refuse to initialize over an incomplete workspace containing user files."""

    def _create_pdf(self, digest, *args, **kwargs):
        folder = self.root / digest[:12]
        if folder.is_symlink() or (folder.exists() and not (folder / 'paper.json').is_file()):
            raise Failure('UNSUPPORTED_DATA')
        return super()._create_pdf(digest, *args, **kwargs)


def import_pdf(source, *, lookup_metadata=False):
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
    elif lookup_metadata or not (sources.DOI_RE.fullmatch(source) or sources.ARXIV_RE.fullmatch(source)):
        raise Failure('INVALID_INPUT')
    root = Path(config.load()['library_dir']).resolve()
    verified_server(root, local_import=local)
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
        cli.prepare_import(ws, fresh, lookup_metadata=not local or lookup_metadata)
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


def verified_server(root, *, for_batch=False, local_import=False):
    # Only a missing record permits offline writes. A stale record is ambiguous.
    absent = object()
    fail = 'SERVER_UNAVAILABLE' if for_batch else 'OUTCOME_UNKNOWN'
    try:
        info = read_json(config.SERVER_INFO, absent, strict=for_batch)
        if info is absent:
            return None
        url = info['url']
        port = re.fullmatch(r'http://127\.0\.0\.1:([0-9]{1,5})', url)
        if not port or not 0 < int(port[1]) <= 65535:
            raise Failure(fail)
        if for_batch or local_import:
            # Keep the library check on loopback even with a proxy or redirect.
            location = agent_batch.get(url, '/api/library/location')
        else:
            with urllib.request.urlopen(url + '/api/library/location', timeout=5) as response:
                location = json.load(response)
        path = Path(location['path'])
        if (location['library_status'] == 'idle' and location['moving'] is False
                and not location.get('restart_required') and path.is_absolute() and path.resolve() == root):
            if for_batch:
                capability = location.get('agent_translation_plan')
                if type(capability) is not int or capability != 1:
                    raise Failure('SERVER_UNAVAILABLE')
            return url
    except Failure:
        if for_batch:
            raise Failure('SERVER_UNAVAILABLE') from None
        raise
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        raise Failure(fail) from None
    raise Failure(fail)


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


def discuss(ws, item, action):
    verified_server(ws.root.parent)
    return agent_discussion.append(ws, item, action)


def dispatch(argv, warnings):
    if argv in (['--help'], ['-h']) or (len(argv) == 2 and argv[0] in OPERATIONS and argv[1] in ('--help', '-h')):
        return {'operations': OPERATIONS if len(argv) == 1 else {argv[0]: OPERATIONS[argv[0]]},
                'capabilities': {'consistent_reads': True, 'scoped_reads': agent_reads.SCOPED,
                                 'guarded_discussions': agent_discussion.ACTIONS,
                                 'translation_progress': True, 'page_map': True, 'translation_batch': True,
                                 'category_reads': agent_categories.READS, 'category_actions': agent_categories.ACTIONS},
                'exit_codes': {k: v[0] for k, v in ERRORS.items()}}
    op, args = parse(argv)
    if op in ('categories', 'category-batch'):
        return agent_categories.run(op, args)
    if op == 'translate-batch':
        return agent_batch.run(args, verified_server)
    if op == 'import':
        return import_pdf(args.source, lookup_metadata=args.lookup_metadata)
    if op == 'discuss':
        item = agent_discussion.discussion_input(args.action, args.private)
    cfg = config.load()
    root = Path(cfg['library_dir'])
    if not root.exists():
        if op == 'list':
            warnings.append({'code': 'LIBRARY_MISSING'})
            return {'items': [], 'next_offset': None}
        raise Failure('NOT_FOUND')
    view.require(root.is_dir())
    if op == 'page-map':
        return agent_page_map.read(root, args)
    lib = Library(root)
    if op == 'list':
        return view.listing(lib, args.offset, args.limit, warnings)
    ws = lib.ws(args.id)
    if not ws:
        if op == 'discuss' or (op == 'read' and args.if_revision):
            raise Failure('VERSION_CONFLICT')
        raise Failure('NOT_FOUND')
    view.require(ws.root == lib.root / args.id)
    if op in ('read', 'discuss'):
        # Never collapse duplicate stored keys into a guard or an atomic replacement.
        ws.strict_json = True
    if op == 'read':
        return agent_reads.read(ws, args, warnings)
    if op == 'discuss':
        return discuss(ws, item, args.action)
    if op == 'status' and args.progress:
        return agent_progress.status_with_progress(ws, SUMMARY, warnings)
    paper = view.paper_for(ws)
    if op == 'translate':
        return translate(lib, ws, paper, cfg)
    if op == 'status':
        return view.status(ws, paper, SUMMARY)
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
            failure = Failure('INTERNAL', retryable=argv[0] in ('list', 'read', 'status', 'page-map'))
        except (Exception, SystemExit):
            failure = Failure('INTERNAL')
    if failure:
        output = json.dumps(dict(v=1, ok=False, error=failure.error), ensure_ascii=False)
    print(output)
    if failure:
        raise SystemExit(failure.exit_code)
