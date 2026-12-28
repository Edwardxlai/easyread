"""Versioned JSON interface for external agents. Only this command uses machine output."""
from __future__ import annotations

import argparse
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from . import agent_projection as view, config
from ..library.library import Library
from ..library.store import DataReadError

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
    'status': {'ID': '[0-9a-f]{12}'},
    'read': {'ID': '[0-9a-f]{12}', '--part': 'blocks (default), references, summary', '--offset': '>=0, default 0',
             '--limit': '1..50, default 20', '--char-offset': '>=0, requires --limit 1'},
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
        parser.add_argument('id')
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


def dispatch(argv, warnings):
    if argv in (['--help'], ['-h']):
        return {'operations': OPERATIONS, 'exit_codes': {k: v[0] for k, v in ERRORS.items()}}
    if len(argv) == 2 and argv[0] in OPERATIONS and argv[1] in ('--help', '-h'):
        return {'operations': {argv[0]: OPERATIONS[argv[0]]}}
    op, args = parse(argv)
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
