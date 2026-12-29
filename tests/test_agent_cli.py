"""Contract tests for the versioned agent CLI. All workspaces and settings are disposable."""
import io
import json
import os
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from pypdf import PdfWriter

PID = 'abc123456789'
SECRET = 'PRIVATE-NOTE-AND-KEY'
TITLE = 'AI 论文总结'
URL = 'http://127.0.0.1:18765'
CODES = {'PRIVATE_SCOPE_REQUIRED': 2, 'VERSION_CONFLICT': 4, 'INVALID_INPUT': 2, 'NOT_FOUND': 3, 'SOURCE_UNAVAILABLE': 3, 'BUSY': 4,
         'OUTCOME_UNKNOWN': 4, 'UNSUPPORTED_DATA': 5, 'INTERNAL': 5}


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(compact(data), encoding='utf-8')


def snapshot(root):
    return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in root.rglob('*') if p.is_file()}


def pdf(width=100):
    writer = PdfWriter()
    writer.add_blank_page(width, 100)
    stream = io.BytesIO()
    writer.write(stream)
    return stream.getvalue()


class Sandbox(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.start(patch('sys.stdout', io.TextIOWrapper(io.BytesIO(), encoding='utf-8')))
        self.lib = self.home / 'library'
        self.ws = self.lib / PID
        self.source = self.home / '双语 论文.pdf'
        self.source.write_bytes(pdf())
        self.start(patch.dict(os.environ, EASYREAD_HOME=str(self.home), EASYREAD_LIBRARY=str(self.lib)))
        from easyread.app import agent_cli, cli, config
        self.cli, self.agent = cli, agent_cli
        self.info = self.home / '.server.json'
        self.settings = self.home / 'config.json'
        self.start(patch.multiple(config, HOME=self.home, CONFIG_PATH=self.settings, SERVER_INFO=self.info))
        save(self.settings, {'engine': 'none', 'openai': {'api_key': SECRET}})
        self.http = self.start(patch('urllib.request.urlopen', side_effect=AssertionError('unexpected HTTP')))
        self.fetch = self.start(patch('easyread.pdf.sources.fetch', side_effect=AssertionError('unexpected source')))
        self.start(patch('easyread.pdf.sources.enrich', return_value={}))
        self.render = self.start(patch('easyread.pdf.pdfwork.prepare', return_value=[{'n': 1}]))
        self.start(patch('easyread.engines.engines.run', side_effect=AssertionError('unexpected model')))
        self.translate = self.start(patch('easyread.translate.translate.translate_pages', return_value={}))
        self.after = self.start(patch('easyread.chat.category_suggestions.after_translation'))
        self.paper = {'meta': {'title_en': 'Original', 'pages': [{'n': 1}, {'n': 2}]},
                      'translation': {'done_pages': [1]}, 'blocks': [{'type': 'para', 'id': 'p', 'page': 1, 'en': 'Hi'}]}

    def start(self, mock):
        self.addCleanup(mock.stop)
        return mock.start()

    def seed(self):
        save(self.ws / 'paper.json', self.paper)
        save(self.ws / 'reader.json', {'notes': {'n': {'id': 'n', 'body': SECRET}}})
        save(self.ws / 'item.json', {'tags': [SECRET]})
        save(self.ws / 'discussion.json', {'entries': [{'id': 'old', 'kind': 'qa', 'title': TITLE, 'body': SECRET}]})

    def call(self, *args, error=None, stdin=b'', retryable=False):
        # In-process adapter boundary. No console entry point, PDF worker, service or model.
        out, err = io.StringIO(), io.StringIO()
        with patch('sys.stdout', out), patch('sys.stderr', err), patch('sys.stdin', io.TextIOWrapper(io.BytesIO(stdin))):
            try:
                code = self.agent.main(list(args)) or 0
            except SystemExit as exc:
                code = exc.code
        output, diag = out.getvalue(), err.getvalue()
        self.assertNotIn(SECRET, output + diag)
        self.assertNotIn(str(self.home), output + diag)
        self.assertNotIn('Traceback', diag)
        self.assertEqual(output.count('\n'), 1, (args, diag))
        self.assertTrue(output.endswith('\n'))
        result = json.loads(output)
        self.assertEqual(code, CODES.get(error, 0), result)
        self.assertEqual(result['v'], 1)
        self.assertIs(result['ok'], error is None)
        if error:
            self.assertEqual(set(result), {'v', 'ok', 'error'})
            detail = result['error']
            self.assertEqual(detail['code'], error)
            self.assertIs(detail['retryable'], retryable)
            self.assertTrue(detail['message'])
            self.assertLessEqual(detail.keys(), {'code', 'message', 'retryable', 'id'})
            return detail
        self.assertEqual(set(result), {'v', 'ok', 'data', 'warnings'})
        self.assertIsInstance(result['warnings'], list)
        self.warnings = result['warnings']
        return result['data']


class Legacy(Sandbox):
    def test_default_and_worker(self):
        with patch.object(self.cli, 'cmd_serve') as serve, patch('easyread.pdf.prepare_worker.main', return_value=73) as worker:
            self.cli.main([])
            self.assertTrue(serve.call_args.args[0].open)
            with self.assertRaises(SystemExit) as exit_code:
                self.cli.main(['--pdf-prepare-worker', 'x'])
            self.assertEqual(exit_code.exception.code, 73)
            worker.assert_called_once_with(['x'])
            serve.assert_called_once()

    def test_import_messages_and_translation_policy(self):
        self.seed()
        with patch.object(self.cli, 'cmd_translate') as translate, patch.object(self.cli, 'out') as out:
            args = Namespace(source=str(self.source), no_translate=True)
            self.cli.cmd_import(args)
            pid = next(p.name for p in self.lib.iterdir() if p.name != PID)
            out.assert_called_once_with(f'已导入：{pid}（{self.lib / pid}）')
            self.render.assert_called_once_with(self.lib / pid)
            args.no_translate = False
            self.cli.cmd_import(args)
            out.assert_called_with(f'已在库里：{pid}')
            translate.assert_not_called()
            self.source.write_bytes(pdf(110))
            self.cli.cmd_import(args)
            added = [p.name for p in self.lib.iterdir() if p.name not in (PID, pid)]
            self.assertEqual(len(added), 1)
            translate.assert_called_once_with(Namespace(id=added[0], pages=None))

    def test_list_status_and_discuss(self):
        self.seed()
        self.paper['translation']['gaps_checked'] = True
        save(self.ws / 'paper.json', self.paper)
        with patch.object(self.cli, 'out') as out:
            self.cli.cmd_list(None)
            self.assertIn(f'{PID}  Original', out.call_args.args[0])
            self.cli.cmd_status(Namespace(id=PID[:5]))
            self.assertIn(f'目录：{self.ws}', [c.args[0] for c in out.call_args_list])
            save(self.home / 'message', {'body': 'old'})
            self.cli.cmd_discuss(Namespace(id=PID, delete=None, from_file=self.home / 'message'))
            out.assert_called_with('讨论：新增 1 条，更新 0 条。页面几秒内自动出现。')
            with self.assertRaisesRegex(SystemExit, '找不到唯一的论文'):
                self.cli.find('missing')

    def test_missing_legacy_arguments(self):
        for args in (['discuss', PID], ['list', '--bad'], ['import']):
            with self.subTest(args=args), patch('sys.stderr', io.StringIO()), self.assertRaises(SystemExit) as error:
                self.cli.main(args)
            self.assertEqual(error.exception.code, 2)

    def test_old_translate_fallback(self):
        self.seed()
        self.translate.return_value = {2: 'fail'}
        with patch.object(self.cli, 'running_server', return_value=URL), patch.object(self.cli, 'out') as out:
            self.http.side_effect = OSError()
            self.cli.cmd_translate(Namespace(id=PID[:4], pages='2'))
            self.assertIn('没译成功的页：[2]', out.call_args.args[0])
            self.assertEqual(self.translate.call_args.args[2], [2])
            self.after.assert_called_once()


class Protocol(Sandbox):
    def test_entry_dispatch_keeps_agent_arguments_opaque(self):
        with patch.object(self.agent, 'main') as agent, patch.object(self.cli, 'cmd_serve') as serve:
            self.cli.main(['agent', 'import', str(self.source)])
            agent.assert_called_once_with(['import', str(self.source)])
            serve.assert_not_called()

    def test_help(self):
        help_data = self.call('--help')
        for name in ('list', 'import', 'status', 'read', 'translate', 'discuss'):
            self.assertIn(name, help_data['operations'])
            self.assertIn(name, self.call(name, '--help')['operations'])
        self.assertIn('--char-offset', compact(help_data))
        self.assertIn('stdin', compact(help_data))
        self.assertFalse(self.lib.exists())

    def test_parse_errors(self):
        self.seed()
        for args in [(), ('unknown',), ('list', '--foo'), ('read',), ('status', PID[:5]), ('read', PID.upper()),
                     ('status', '../' + PID), ('list', '--limit', '101'), ('list', '--offset', '-1'),
                     ('list', '--lim', '2'), ('read', PID, '--limit', '51'), ('read', PID, '--part', 'reader'),
                     ('read', PID, '--limit', '0'), ('translate', PID, '--pages', '2'), ('discuss', PID)]:
            with self.subTest(args=args):
                self.call(*args, error='INVALID_INPUT')
        for data in (b'\xff', b'[]', b'{"body":3}', b'{"body":"\\ud800"}', b'{"body":"a"}{}',
                     b'{"body":"a","body":"b"}'):
            self.call('discuss', PID, stdin=data, error='INVALID_INPUT')


class Queries(Sandbox):
    def test_missing_and_empty(self):
        self.assertEqual(self.call('list'), {'items': [], 'next_offset': None})
        self.assertIn('LIBRARY_MISSING', compact(self.warnings))
        for op in ('status', 'read', 'translate', 'discuss'):
            self.call(op, PID, stdin=b'{"body":"abc"}', error='NOT_FOUND')
        self.assertFalse(self.lib.exists())
        self.lib.mkdir()
        self.assertFalse(self.call('list')['items'])
        self.assertFalse(self.warnings)

    def test_mixed_library_and_read_only(self):
        self.paper['meta'].update(doi='10.1234/orig', arxiv='arXiv:2401.12345v3 [cs.AI]', date='Jan 2024', authors='A')
        self.paper['translation'].update(en_pages=[1], boundary_pending=[2])
        self.seed()
        save(self.ws / 'item.json', {'meta_override': {'display_title': 'Override', 'doi': '', 'authors': ''}, 'tags': [SECRET]})
        save(self.ws / 'job.json', {'state': 'partial', 'type': 'translate', 'failed': {'2': SECRET, '1': SECRET},
                                    'boundary_failed': [2], 'model': SECRET, 'error': SECRET})
        save(self.lib / 'legacy' / 'paper.json', {})
        save(self.lib / '000000000000' / 'paper.json', {'meta': {}})
        save(self.lib / '111111111111' / 'paper.json', {'meta': {'source_type': 'web'}})
        bad = self.lib / '222222222222' / 'paper.json'
        bad.parent.mkdir()
        bad.write_text('{', encoding='utf-8')
        before = snapshot(self.home)
        with patch('easyread.translate.page_check.repair_done') as repair, patch('easyread.library.library.Library.summary') as summary:
            first = self.call('list', '--limit', '1')
            self.assertEqual(first, {'items': [{'id': '000000000000', 'title': None, 'arxiv': None, 'doi': None}], 'next_offset': 1})
            self.assertEqual({w['code']: w['count'] for w in self.warnings},
                             {'UNSUPPORTED_ID': 1, 'UNSUPPORTED_SOURCE': 1, 'UNREADABLE_RECORD': 1})
            second = self.call('list', '--offset', '1')
            common = {'id': PID, 'title': 'Override', 'doi': None, 'arxiv': 'arXiv:2401.12345v3 [cs.AI]'}
            self.assertEqual(second, {'items': [common], 'next_offset': None})
            self.assertEqual(self.call('status', PID), dict(common, authors='A', year='2024', pages=[1, 2], done_pages=[1],
                             en_pages=[1], boundary_pending=[2], failed_pages=[1, 2], boundary_failed=[2], job_state='partial',
                             job_type='translate', block_count=1, reference_count=0, summary_present=False))
            self.assertEqual(self.call('read', PID)['items'], self.paper['blocks'])
            for pid in ('111111111111', '222222222222'):
                for op in ('status', 'read'):
                    self.call(op, pid, error='UNSUPPORTED_DATA')
            repair.assert_not_called()
            summary.assert_not_called()
        self.assertEqual(snapshot(self.home), before)
        self.http.assert_not_called()
        self.translate.assert_not_called()

    def test_projection_never_loads_reader_or_replies(self):
        self.seed()
        (self.ws / 'reader.json').write_bytes(b'\xff')
        save(self.ws / 'discussion.json', {'entries': [
            {'kind': 'reply', 'title': TITLE, 'body': SECRET},
            {'kind': 'insight', 'title': 'other', 'body': SECRET},
            {'kind': 'insight', 'title': TITLE, 'body': 'public', 'quote': SECRET, 'id': SECRET},
        ]})
        before = snapshot(self.ws)
        self.assertEqual(self.call('list')['items'][0]['id'], PID)
        self.assertTrue(self.call('status', PID)['summary_present'])
        self.assertEqual(self.call('read', PID, '--part', 'summary')['items'], [{'body': 'public', 'anchor': None}])
        self.assertEqual(snapshot(self.ws), before)

    def test_default_limits_are_item_cursors(self):
        for n in range(31):
            save(self.lib / f'{n:012x}' / 'paper.json', {'meta': {}})
        self.paper['blocks'] = [{'id': str(n), 'type': 'para', 'en': str(n)} for n in range(21)]
        self.seed()
        page = self.call('list')
        self.assertEqual([p['id'] for p in page['items']], [f'{n:012x}' for n in range(30)])
        self.assertEqual(page['next_offset'], 30)
        tail = self.call('list', '--offset', '30', '--limit', '100')
        self.assertEqual([p['id'] for p in tail['items']], [f'{30:012x}', PID])
        self.assertIsNone(tail['next_offset'])
        self.assertEqual(self.call('read', PID), {'part': 'blocks', 'items': self.paper['blocks'][:20], 'next_offset': 20})
        self.assertEqual(self.call('read', PID, '--offset', '20', '--limit', '50'),
                         {'part': 'blocks', 'items': self.paper['blocks'][20:], 'next_offset': None})

    def test_only_temporary_read_errors_are_retryable(self):
        self.seed()
        with patch('easyread.library.store.Workspace.load', side_effect=BlockingIOError(SECRET)):
            for op in ('read', 'status'):
                self.call(op, PID, error='INTERNAL', retryable=True)
            self.call('discuss', PID, stdin=b'{"body":"ok"}', error='INTERNAL')
            self.call('translate', PID, error='INTERNAL')
        self.translate.assert_not_called()

    def test_summary_fragments_do_not_expose_neighbor_discussions(self):
        self.seed()
        body = '\n"😀' * 4000
        save(self.ws / 'discussion.json', {'entries': [
            {'kind': 'qa', 'title': TITLE, 'body': SECRET},
            {'kind': 'insight', 'title': TITLE, 'body': body, 'anchor': 'p', 'quote': SECRET},
        ]})
        args = ('read', PID, '--part', 'summary', '--limit', '1')
        first = self.call(*args)
        self.assertEqual(first['next_char_offset'], 16000)
        tail = self.call(*args, '--char-offset', '16000')
        self.assertIsNone(tail['next_char_offset'])
        self.assertIsNone(tail['next_offset'])
        self.assertEqual(json.loads(first['fragment'] + tail['fragment']), {'body': body, 'anchor': 'p'})

    def test_malformed_and_missing(self):
        self.seed()
        self.assertIsNone(self.call('status', PID)['job_state'])
        self.assertEqual(self.call('read', PID, '--part', 'references')['items'], [])
        for field in ('en_pages', 'boundary_pending', 'done_pages'):
            save(self.ws / 'paper.json', dict(self.paper, translation={field: [True]}))
            self.call('status', PID, error='UNSUPPORTED_DATA')
        for pages in (None, [0], [{'n': 1}, {'n': 1}], [{'n': '1'}], [{'n': 0}], [{}]):
            save(self.ws / 'paper.json', {'meta': {'pages': pages}})
            self.call('status', PID, error='UNSUPPORTED_DATA')
        self.seed()
        self.assertEqual(self.call('list', '--offset', '100'), {'items': [], 'next_offset': None})
        for bad in (None, {'state': 'unknown'}, {'state': 'done', 'failed': []}, {'state': 'done', 'failed': {'x': SECRET}}):
            save(self.ws / 'job.json', bad)
            self.call('status', PID, error='UNSUPPORTED_DATA')
        for part in ('job', 'item', 'discussion'):
            path = self.ws / (part + '.json')
            path.write_bytes(b'\xff')
            self.call('status', PID, error='UNSUPPORTED_DATA')
            path.unlink()

    def test_projections_and_order(self):
        blocks = [{'id': 'h', 'page': 2, 'type': 'heading', 'level': 1, 'num': 'A', 'appendix': True, 'zh': '附录'},
                  {'id': 'p', 'page': 1, 'type': 'para', 'role': 'abstract', 'cont': True, 'en': 'a'},
                  {'id': 'l', 'type': 'list', 'items': [{'zh': '一', 'en': 'one'}]},
                  {'id': 't', 'type': 'table', 'head': [['甲']], 'rows': [['2']], 'caption_zh': '表'},
                  {'id': 'm', 'type': 'math', 'tex': r'\alpha', 'tag': '1'},
                  {'id': 'f', 'type': 'figure', 'image_zh': '图', 'image_en': 'fig', 'caption_en': 'test'}]
        refs = [{'id': 'a', 'text': 'Same', 'page': 2}, {'id': 'b', 'text': 'Same', 'page': 1}]
        self.paper.update(blocks=[dict(b, extra=SECRET) for b in blocks], references=[dict(r, cite_key=SECRET) for r in refs])
        self.paper['blocks'][2] = dict(blocks[2], items=[dict(blocks[2]['items'][0], internal=SECRET)])
        self.paper['blocks'][-1].update(src=SECRET, translated_image={'src': SECRET})
        blocks[-1]['has_src'] = True
        self.seed()
        for part, data in [('blocks', blocks), ('references', refs)]:
            for i in range(0, len(data), 2):
                self.assertEqual(self.call('read', PID, '--part', part, '--limit', '2', '--offset', str(i)),
                                 {'items': data[i:i+2], 'part': part, 'next_offset': i+2 if i+2 < len(data) else None})
        self.assertEqual(self.call('read', PID, '--offset', '99')['items'], [])
        self.paper['blocks'][1]['en'] = 'updated'
        self.seed()
        self.assertEqual(self.call('read', PID)['items'][1]['en'], 'updated')

    def test_nested_data_never_passes_through(self):
        for block in ({'type': 'para', 'en': {'x': SECRET}}, {'type': 'list', 'items': [{'en': [SECRET]}]},
                      {'type': 'table', 'rows': [[{'note': SECRET}]]}):
            self.paper['blocks'] = [block]
            self.seed()
            self.call('read', PID, error='UNSUPPORTED_DATA')

    def test_exact_budget_and_final_reference_fragment(self):
        ref = {'id': 'r', 'text': ''}
        ref['text'] = '界' * (16000 - len(compact(ref)))
        self.paper['references'] = [ref]
        self.seed()
        args = ('read', PID, '--part', 'references')
        self.assertEqual(self.call(*args), {'part': 'references', 'items': [ref], 'next_offset': None})
        ref['text'] += '尾'
        self.seed()
        first = self.call(*args)
        self.assertEqual(first['next_char_offset'], 16000)
        last = self.call(*args, '--limit', '1', '--char-offset', '16000')
        self.assertEqual(json.loads(first['fragment'] + last['fragment']), ref)
        self.assertIsNone(last['next_char_offset'])
        self.assertIsNone(last['next_offset'])
        self.call(*args, '--limit', '1', '--char-offset', '16001', error='INVALID_INPUT')

    def test_characters_and_cursor(self):
        blocks = [{'type': 'para', 'id': str(i), 'en': '中😀"\n' * n} for i, n in enumerate((1500, 1500, 6000, 1))]
        self.paper['blocks'] = blocks
        self.seed()
        for index in (0, 1):
            data = self.call('read', PID, '--offset', str(index))
            self.assertEqual(data['items'], [blocks[index]])
            self.assertEqual(data['next_offset'], index+1)
        data = self.call('read', PID, '--offset', '2')
        buf = ''
        while True:
            self.assertEqual(data['offset'], 2)
            self.assertEqual(data['part'], 'blocks')
            buf += data['fragment']
            if data['next_char_offset'] is None:
                break
            self.assertEqual(len(data['fragment']), 16000)
            self.assertEqual(data['next_char_offset'], len(buf))
            data = self.call('read', PID, '--limit', '1', '--offset', '2', '--char-offset', str(len(buf)))
        self.assertEqual(json.loads(buf), blocks[2])
        self.assertEqual(len(buf), len(compact(blocks[2])))
        self.assertEqual(data['next_offset'], 3)
        self.assertEqual(self.call('read', PID, '--offset', '3')['items'], blocks[3:])
        for args in [('--limit', '2', '--char-offset', '0'), ('--limit', '1', '--char-offset', '-1'),
                     ('--limit', '1', '--char-offset', '99999'), ('--offset', '4', '--limit', '1', '--char-offset', '0')]:
            self.call('read', PID, *args, error='INVALID_INPUT')


class Imports(Sandbox):
    def test_content_identity_and_prepare_once(self):
        data = self.call('import', str(self.source))
        pid = data['id']
        self.assertRegex(pid, r'^[a-f0-9]{12}$')
        self.assertEqual(data, {'id': pid, 'created': True, 'prepared': True})
        self.assertEqual(self.call('status', pid)['pages'], [1])
        with patch('easyread.translate.translate.prepare') as prepare:
            self.assertEqual(self.call('import', str(self.source)), dict(data, created=False))
            prepare.assert_not_called()
        self.source.write_bytes(pdf(101))
        self.assertNotEqual(self.call('import', str(self.source))['id'], pid)
        self.translate.assert_not_called()
        self.fetch.assert_not_called()

    def test_identifiers_and_failure(self):
        from easyread.pdf.sources import SourceError
        self.fetch.side_effect = [(pdf(), 'x.pdf', {'arxiv': '2301.12345v3'}),
                                  (pdf(112), 'y.pdf', {'doi': '10.1234/hello'}), SourceError(SECRET)]
        with patch('easyread.weblog.snapshot.fetch') as web:
            for ref, key, actual in [('2301.12345v2', 'arxiv', '2301.12345v3'), ('10.1234/hello', 'doi', '10.1234/hello')]:
                data = self.call('import', ref)
                self.assertEqual(self.call('status', data['id'])[key], actual)
            self.call('import', 'cs/1234567', error='SOURCE_UNAVAILABLE')
            web.assert_not_called()
        self.assertEqual(self.fetch.call_count, 3)
        self.translate.assert_not_called()

    def test_disk_failure_after_fetch_is_not_a_missing_source(self):
        self.fetch.side_effect = [(pdf(), 'x.pdf', {'arxiv': '2301.12345v3'})]
        with patch('easyread.library.library.Library._create_pdf', side_effect=OSError(SECRET)) as create:
            self.call('import', '2301.12345v3', error='INTERNAL')
            create.assert_called_once()
        self.fetch.assert_called_once_with('2301.12345v3')
        self.render.assert_not_called()

    def test_reject_unsafe_inputs(self):
        for source in ('https://example.org/a.pdf', 'https://arxiv.org/abs/2301.12345', 'paper 2301.12345',
                       'Long paper title', 'doi:10.1234/hello', 'folder/2301.12345', 'x.txt'):
            self.call('import', source, error='INVALID_INPUT')
        self.call('import', str(self.home / 'bad file.pdf'), error='NOT_FOUND')
        self.call('import', '10.1234/missing.pdf', error='NOT_FOUND')
        self.source.write_bytes(b'not a pdf')
        self.call('import', str(self.source), error='INVALID_INPUT')
        self.fetch.assert_not_called()
        self.http.assert_not_called()

    def test_reimport_preserves_orphaned_user_files(self):
        from easyread.library.library import sha256_bytes
        partial = self.lib / sha256_bytes(self.source.read_bytes())[:12]
        save(partial / 'reader.json', {'paper_note': {'body': SECRET}})
        save(partial / 'discussion.json', {'entries': [{'id': 'original', 'body': SECRET}]})
        before = snapshot(self.lib)
        self.call('import', str(self.source), error='UNSUPPORTED_DATA')
        self.assertEqual(snapshot(self.lib), before)
        self.render.assert_not_called()

    def test_does_not_race_background_preparation(self):
        library = self.cli.lib()
        ws, _ = library.import_pdf_path(self.source)
        save(ws.root / 'job.json', {'state': 'running', 'type': 'prepare'})
        before = snapshot(self.lib)
        self.assertEqual(self.call('import', str(self.source), error='BUSY')['id'], ws.id)
        self.assertEqual(snapshot(self.lib), before)
        self.render.assert_not_called()

    def test_prepare_recovery(self):
        with patch('easyread.translate.translate.prepare', side_effect=RuntimeError(SECRET)):
            error = self.call('import', str(self.source), error='INTERNAL')
        self.assertFalse(self.call('status', error['id'])['pages'])
        self.assertEqual(self.call('import', str(self.source)), {'id': error['id'], 'created': False, 'prepared': True})


class Translation(Sandbox):
    def setUp(self):
        super().setUp()
        self.paper['translation'].update(done_pages=[1, 2], en_pages=[2], boundary_pending=[2])
        self.seed()
        save(self.settings, {'engine': 'claude', 'claude': {'command': 'fake-engine'}})
        self.job = self.ws / 'job.json'
        self.location = {'path': str(self.lib / '..' / 'library'), 'library_status': 'idle', 'moving': False, 'restart_required': False}

    def test_foreground(self):
        save(self.job, {'type': 'translate', 'state': 'partial', 'failed': {'1': SECRET}})
        self.translate.return_value = {2: SECRET}
        self.assertEqual(self.call('translate', PID), {'id': PID, 'mode': 'foreground', 'failed_pages': [2], 'repair_pages': [2]})
        self.assertEqual(self.translate.call_args.args[2], [2])
        self.assertEqual(self.translate.call_args.kwargs['repair_only'], [2])
        self.assertEqual(self.call('status', PID)['failed_pages'], [1])
        self.after.assert_called_once()
        self.paper['translation']['en_pages'] = []
        self.seed()
        self.translate.return_value = {}
        self.assertEqual(self.call('translate', PID)['failed_pages'], [])
        self.assertEqual(self.translate.call_args.args[2], [])
        self.http.assert_not_called()

    def test_busy_and_unknown(self):
        for state in ('queued', 'running', 'confirm'):
            save(self.job, {'type': 'figure-images', 'state': state, 'image_failed': {'x': SECRET}})
            status = self.call('status', PID)
            self.assertEqual((status['job_state'], status['job_type']), (state, 'figure-images'))
            self.call('translate', PID, error='BUSY')
        save(self.job, {'state': 'broken'})
        self.call('translate', PID, error='UNSUPPORTED_DATA')
        self.http.assert_not_called()
        self.translate.assert_not_called()

    def test_no_implicit_replacement_of_unmarked_blocks(self):
        self.paper['translation'] = {'done_pages': []}
        self.seed()
        before = snapshot(self.ws)
        self.call('translate', PID, error='UNSUPPORTED_DATA')
        self.assertEqual(snapshot(self.ws), before)
        self.translate.assert_not_called()
        self.http.assert_not_called()

    def test_no_pages_and_no_engine(self):
        save(self.settings, {'engine': 'none'})
        self.call('translate', PID, error='UNSUPPORTED_DATA')
        save(self.settings, {'engine': 'claude'})
        self.paper['meta']['pages'] = []
        self.seed()
        self.call('translate', PID, error='UNSUPPORTED_DATA')
        self.translate.assert_not_called()
        self.http.assert_not_called()

    def server(self, answer, location=None):
        save(self.info, {'url': URL})
        self.posts = []

        def respond(request, **kwargs):
            if request == URL + '/api/library/location':
                data = self.location if location is None else location
            elif request == URL + '/api/library':
                data = {'token': SECRET}
            else:
                self.posts.append(request)
                data = answer() if callable(answer) else answer
            if isinstance(data, Exception):
                raise data
            return io.BytesIO(compact(data).encode())
        self.http.side_effect = respond

    def test_unusable_model_settings_do_not_submit(self):
        self.server({'ok': True})
        for engine in ('unknown', 'openai'):
            save(self.settings, {'engine': engine})
            self.call('translate', PID, error='UNSUPPORTED_DATA')
        self.http.assert_not_called()
        self.translate.assert_not_called()

    def test_queue(self):
        self.server({'ok': True})
        self.assertEqual(self.call('translate', PID), {'id': PID, 'mode': 'queued', 'failed_pages': [], 'repair_pages': None})
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(self.posts[0].full_url, URL + '/api/p/' + PID + '/translate')
        self.assertEqual(json.loads(self.posts[0].data), {'pages': None})
        self.translate.assert_not_called()

    def test_migration_or_other_library_stops_all_writes(self):
        for location in (dict(self.location, library_status='moving', moving=True), dict(self.location, path=str(self.home))):
            self.server({'ok': True}, location)
            before = snapshot(self.lib)
            self.call('import', '2401.12345', error='OUTCOME_UNKNOWN')
            self.call('import', str(self.source), error='OUTCOME_UNKNOWN')
            self.call('discuss', PID, stdin=b'{"body":"test"}', error='OUTCOME_UNKNOWN')
            self.call('translate', PID, error='OUTCOME_UNKNOWN')
            self.fetch.assert_not_called()
            self.render.assert_not_called()
            self.translate.assert_not_called()
            self.assertFalse(self.posts)
            self.assertEqual(snapshot(self.lib), before)

    def test_bad_server_no_fallback(self):
        for location in ({}, dict(self.location, moving=True), dict(self.location, library_status='restart_required'),
                         dict(self.location, path=str(self.home)), TimeoutError(SECRET)):
            self.server({'ok': True}, location)
            self.call('translate', PID, error='OUTCOME_UNKNOWN')
            self.assertFalse(self.posts)
        self.info.write_text('{', encoding='utf-8')
        self.call('translate', PID, error='OUTCOME_UNKNOWN')
        self.translate.assert_not_called()

    def test_confirmation_arrives_during_token_lookup(self):
        self.server({'ok': True})
        respond = self.http.side_effect

        def changed(request, **kwargs):
            result = respond(request, **kwargs)
            if request == URL + '/api/library':
                save(self.job, {'state': 'confirm', 'type': 'translate'})
            return result

        self.http.side_effect = changed
        self.call('translate', PID, error='BUSY')
        self.assertEqual(self.posts, [])
        self.translate.assert_not_called()

    def test_submit_uncertain(self):
        for failure in (TimeoutError(SECRET), ConnectionResetError(SECRET), {'ok': False}, {},
                        HTTPError(URL, 400, SECRET, {}, None)):
            self.server(failure)
            self.call('translate', PID, error='OUTCOME_UNKNOWN')
            self.assertEqual(len(self.posts), 1)
        self.translate.assert_not_called()

    def test_http_400_rereads(self):
        def race():
            save(self.job, {'state': 'confirm'})
            return HTTPError(URL, 400, SECRET, {}, None)
        self.server(race)
        self.call('translate', PID, error='BUSY')
        self.assertEqual(len(self.posts), 1)
        self.translate.assert_not_called()

    def test_foreground_exception_is_not_success(self):
        emitted = []

        def interrupt(*args, **kwargs):
            print(SECRET)
            print(SECRET, file=sys.stderr)
            emitted.append(True)
            raise RuntimeError(SECRET)

        self.translate.side_effect = interrupt
        self.call('translate', PID, error='OUTCOME_UNKNOWN')
        self.translate.assert_called_once()
        self.assertEqual(emitted, [True])


def race(workspaces, write):
    # Each caller has finished its preflight before either can enter update's lock.
    barrier = Barrier(len(workspaces), timeout=5)

    def run(ws):
        update = ws.update

        def contend(name, merge):
            barrier.wait()
            return update(name, merge)

        with patch.object(ws, 'update', contend):
            return write(ws)

    with ThreadPoolExecutor(max_workers=len(workspaces)) as pool:
        return list(pool.map(run, workspaces))


class Discussion(Sandbox):
    def setUp(self):
        super().setUp()
        self.seed()
        self.path = self.ws / 'discussion.json'

    def test_append_and_repeat(self):
        body = '中文 \"引用\" \nnext'
        before = snapshot(self.ws)
        old = json.loads(self.path.read_bytes())['entries']
        self.assertEqual(self.call('discuss', PID, stdin=compact({'body': body}).encode()), {'id': PID, 'added': True})
        self.assertTrue(self.call('status', PID)['summary_present'])
        self.assertEqual(self.call('read', PID, '--part', 'summary')['items'], [{'body': body, 'anchor': None}])
        entries = json.loads(self.path.read_bytes())['entries']
        self.assertEqual(entries[:-1], old)
        self.assertNotIn('anchor', entries[-1])
        self.assertEqual((entries[-1]['kind'], entries[-1]['title']), ('insight', TITLE))
        after = snapshot(self.ws)
        self.assertEqual({p for p in before if before[p] != after[p]}, {self.path})
        self.assertFalse(self.call('discuss', PID, stdin=b'{"body":"other"}')['added'])
        self.assertEqual(snapshot(self.ws), after)

    def test_invalid(self):
        before = snapshot(self.ws)
        for data in ([], {}, {'body': '  '}, {'body': 'a'*6001}, {'body': False}, {'body': None},
                     *({'body': 'x', 'anchor': a} for a in ('', None, 0, 'missing', '  ')),
                     *({'body': 'x', key: 'old'} for key in ('id', 'reply_to', 'kind', 'quote', 'title', 'other'))):
            self.call('discuss', PID, stdin=compact(data).encode(), error='INVALID_INPUT')
        self.assertEqual(snapshot(self.ws), before)

    def test_ambiguous_anchor_and_exact_body_limit(self):
        self.paper['blocks'] *= 2
        self.seed()
        before = snapshot(self.ws)
        self.call('discuss', PID, stdin=b'{"anchor":"p","body":"test"}', error='INVALID_INPUT')
        self.assertEqual(snapshot(self.ws), before)
        body = '😀' * 6000
        self.assertTrue(self.call('discuss', PID, stdin=compact({'body': body}).encode())['added'])
        self.assertEqual(json.loads(self.path.read_bytes())['entries'][-1]['body'], body)

    def test_existing_manual(self):
        save(self.path, {'entries': [{'kind': 'insight', 'title': TITLE, 'id': 'user', 'body': 'manual'}]})
        before = snapshot(self.ws)
        self.assertFalse(self.call('discuss', PID, stdin=b'{"body":"new"}')['added'])
        self.assertEqual(snapshot(self.ws), before)

    def test_concurrent_append_preserves_manual_entries(self):
        from easyread.library.store import Workspace
        old = json.loads(self.path.read_bytes())['entries']
        results = race([Workspace(self.ws), Workspace(self.ws)],
                       lambda ws: self.agent.discuss(ws, {'body': 'agent'}))
        self.assertCountEqual(results, [{'id': PID, 'added': added} for added in (True, False)])
        entries = json.loads(self.path.read_bytes())['entries']
        self.assertEqual(entries[:-1], old)
        self.assertEqual(entries[-1]['body'], 'agent')

    def test_revalidate_under_lock_and_preserve_legacy_updates(self):
        ws = self.cli.lib().ws(PID)
        add = self.cli.paperdata.add_discussion
        self.assertEqual(add(ws, [{'kind': 'check', 'anchor': 'p', 'body': 'verify'},
                                  {'kind': 'reply', 'reply_to': 'n', 'body': 'answer'}]), (2, 0))
        self.assertEqual(add(ws, {'id': 'old', 'kind': 'qa', 'body': 'updated'}), (0, 1))
        entries = ws.load('discussion')['entries']
        self.assertEqual([e['body'] for e in entries], ['updated', 'verify', 'answer'])
        self.assertEqual(entries[-1]['reply_to'], 'n')
        before = snapshot(self.ws)
        with patch.object(self.agent, 'verified_server', side_effect=lambda root: save(ws.paper_path, dict(self.paper, blocks=[]))):
            self.call('discuss', PID, stdin=b'{"body":"summary","anchor":"p"}', error='INVALID_INPUT')
        after = snapshot(self.ws)
        self.assertEqual({p for p in after if after[p] != before.get(p)}, {ws.paper_path})

    def test_timeout_and_duplicate_id_cannot_write(self):
        with patch('easyread.library.store.dir_lock', side_effect=TimeoutError(SECRET)):
            before = snapshot(self.ws)
            self.call('discuss', PID, stdin=b'{"body":"x"}', error='BUSY')
            self.assertEqual(snapshot(self.ws), before)
        save(self.path, {'entries': [{'id': 'old', 'body': SECRET}] * 2})
        before = snapshot(self.ws)
        self.call('discuss', PID, stdin=b'{"body":"x"}', error='UNSUPPORTED_DATA')
        self.assertEqual(snapshot(self.ws), before)

    def test_save_disconnect(self):
        from easyread.library import store
        original = store.write_json_atomic

        def disconnect(path, data):
            original(path, data)
            raise TimeoutError(SECRET)

        with patch.object(store, 'write_json_atomic', side_effect=disconnect) as write:
            self.call('discuss', PID, stdin=b'{"body":"x","anchor":"p"}', error='OUTCOME_UNKNOWN')
            after = snapshot(self.ws)
            self.assertTrue(self.call('status', PID)['summary_present'])
            self.assertFalse(self.call('discuss', PID, stdin=b'{"body":"again"}')['added'])
            write.assert_called_once()
            self.assertEqual(snapshot(self.ws), after)
        self.assertEqual(self.call('read', PID, '--part', 'summary')['items'], [{'anchor': 'p', 'body': 'x'}])

    def test_broken_discussion_never_updated(self):
        save(self.path, {'entries': [{'id': None, 'body': SECRET}]})
        before = snapshot(self.ws)
        self.call('discuss', PID, stdin=b'{"body":"new"}', error='UNSUPPORTED_DATA')
        self.assertEqual(snapshot(self.ws), before)
