"""Contract tests for the versioned agent CLI. All workspaces and settings are disposable."""
import io
import json
import os
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfWriter

PID = 'abc123456789'
SECRET = 'PRIVATE-NOTE-AND-KEY'
TITLE = 'AI 论文总结'
URL = 'http://127.0.0.1:18765'
CODES = {'PAGE_CAP': 4, 'PREVIOUS_FAILURE': 4, 'PENDING_BOUNDARIES': 4, 'SERVER_UNAVAILABLE': 4,
          'PRIVATE_SCOPE_REQUIRED': 2, 'VERSION_CONFLICT': 4, 'INVALID_INPUT': 2, 'NOT_FOUND': 3, 'SOURCE_UNAVAILABLE': 3, 'BUSY': 4,
         'OUTCOME_UNKNOWN': 4, 'UNSUPPORTED_DATA': 5, 'INTERNAL': 5}


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(compact(data), encoding='utf-8')


def snapshot(root):
    return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in root.rglob('*') if p.is_file()}


def pdf():
    writer = PdfWriter()
    writer.add_blank_page(100, 100)
    stream = io.BytesIO()
    writer.write(stream)
    return stream.getvalue()


class Sandbox(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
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
        self.enrich = self.start(patch('easyread.pdf.sources.enrich', return_value={}))
        self.render = self.start(patch('easyread.pdf.pdfwork.prepare', return_value=[{'n': 1}]))
        self.start(patch('easyread.engines.engines.run', side_effect=AssertionError('unexpected model')))
        self.translate = self.start(patch('easyread.translate.translate.translate_pages', return_value={}))
        self.start(patch('easyread.chat.category_suggestions.after_translation'))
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

    def summary_input(self, body='new', **fields):
        guard = self.call('read', PID, '--consistent')['guard']
        return compact(dict(body=body, guards=[guard], **fields)).encode()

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
            fields = {'code', 'message', 'retryable', 'id'}
            if args and args[0] == 'translate-batch' and '--submit' in args:
                fields.update(('items', 'queued_new_pages', 'reserved_new_pages'))
            if args and args[0] == 'category-batch' and '--submit' in args:
                fields.update(('create', 'items', 'structure'))
            self.assertLessEqual(detail.keys(), fields)
            return detail
        self.assertEqual(set(result), {'v', 'ok', 'data', 'warnings'})
        self.assertIsInstance(result['warnings'], list)
        self.warnings = result['warnings']
        return result['data']


class Queries(Sandbox):
    def test_public_queries_filter_private_fields_without_writing(self):
        self.paper['blocks'] = [
            {'id': 'l', 'type': 'list', 'items': [{'en': 'one', 'internal': SECRET}]},
            {'id': 'f', 'type': 'figure', 'src': SECRET, 'translated_image': {'src': SECRET}},
        ]
        self.paper['references'] = [{'text': 'citation', 'cite_key': SECRET}]
        self.seed()
        (self.ws / 'reader.json').write_bytes(b'\xff')
        save(self.ws / 'job.json', {'state': 'partial', 'failed': {'2': SECRET}, 'model': SECRET})
        before = snapshot(self.home)
        self.assertEqual(self.call('list')['items'][0]['id'], PID)
        self.assertEqual(self.call('status', PID)['failed_pages'], [2])
        self.assertEqual(self.call('read', PID)['items'], [
            {'id': 'l', 'type': 'list', 'items': [{'en': 'one'}]},
            {'id': 'f', 'type': 'figure', 'has_src': True},
        ])
        self.assertEqual(self.call('read', PID, '--part', 'references')['items'], [{'text': 'citation'}])
        self.assertEqual(snapshot(self.home), before)

    def test_summary_fragments_do_not_expose_neighbor_discussions(self):
        self.seed()
        body = '\n"😀' * 4000
        save(self.ws / 'discussion.json', {'entries': [
            {'kind': 'qa', 'title': TITLE, 'body': SECRET},
            {'kind': 'reply', 'title': TITLE, 'body': SECRET},
            {'kind': 'insight', 'title': 'other', 'body': SECRET},
            {'kind': 'insight', 'title': TITLE, 'agent_summary': 'public', 'body': body, 'anchor': 'p', 'quote': SECRET},
        ]})
        args = ('read', PID, '--part', 'summary', '--limit', '1')
        first = self.call(*args)
        self.assertEqual(first['next_char_offset'], 16000)
        tail = self.call(*args, '--char-offset', '16000')
        self.assertIsNone(tail['next_char_offset'])
        self.assertIsNone(tail['next_offset'])
        self.assertEqual(json.loads(first['fragment'] + tail['fragment']), {'body': body, 'anchor': 'p'})

    def test_nested_data_never_passes_through(self):
        for block in ({'type': 'para', 'en': {'x': SECRET}}, {'type': 'list', 'items': [{'en': [SECRET]}]},
                      {'type': 'table', 'rows': [[{'note': SECRET}]]}):
            self.paper['blocks'] = [dict(block, id='p')]
            self.seed()
            self.call('read', PID, error='UNSUPPORTED_DATA')

    def test_only_temporary_read_errors_are_retryable(self):
        self.seed()
        summary = self.summary_input()
        with patch('easyread.library.store.Workspace.load', side_effect=BlockingIOError(SECRET)):
            for op in ('read', 'status'):
                self.call(op, PID, error='INTERNAL', retryable=True)
            self.call('discuss', PID, '--action', 'summary', stdin=summary, error='OUTCOME_UNKNOWN')
            self.call('translate', PID, error='INTERNAL')
        self.translate.assert_not_called()


class Imports(Sandbox):
    def render_with_identifier(self, root):
        (root / 'extract').mkdir()
        (root / 'extract' / 'page-001.txt').write_text('arXiv:2301.12345v3', encoding='utf-8')
        return [{'n': 1}]

    def test_local_import_prepares_without_metadata_lookup(self):
        self.render.side_effect = self.render_with_identifier
        result = self.call('import', str(self.source))
        self.assertEqual(self.call('status', result['id'])['pages'], [1])
        self.enrich.assert_not_called()
        self.fetch.assert_not_called()
        self.http.assert_not_called()

    def test_local_import_allows_explicit_metadata_lookup(self):
        self.render.side_effect = self.render_with_identifier
        self.enrich.return_value = {'authors': 'A. Author'}
        result = self.call('import', str(self.source), '--lookup-metadata')
        self.assertEqual(self.call('status', result['id'])['authors'], 'A. Author')
        self.fetch.assert_not_called()

    def test_local_import_checks_running_library_without_proxies_or_redirects(self):
        save(self.info, {'url': URL})
        location = dict(path=str(self.lib), library_status='idle', moving=False)
        with patch('easyread.app.agent_batch.exchange', side_effect=[(302, location), (200, location)]):
            self.call('import', str(self.source), error='OUTCOME_UNKNOWN')
            self.assertTrue(self.call('import', str(self.source))['created'])
        self.http.assert_not_called()

    def test_reject_unsafe_inputs(self):
        for source in ('https://example.org/a.pdf', 'https://arxiv.org/abs/2301.12345', 'folder/2301.12345'):
            self.call('import', source, error='INVALID_INPUT')
        self.call('import', '10.1234/missing.pdf', error='NOT_FOUND')
        for source in ('10.1234/example', '2301.12345v3'):
            self.call('import', source, '--lookup-metadata', error='INVALID_INPUT')
        self.fetch.assert_not_called()
        self.http.assert_not_called()

    def test_download_and_disk_failures_are_distinct(self):
        from easyread.pdf.sources import SourceError
        self.fetch.side_effect = [SourceError(SECRET), (pdf(), 'x.pdf', {'arxiv': '2301.12345v3'})]
        self.call('import', '2301.12345v3', error='SOURCE_UNAVAILABLE')
        with patch('easyread.library.library.Library._create_pdf', side_effect=OSError(SECRET)) as create:
            self.call('import', '2301.12345v3', error='INTERNAL')
            create.assert_called_once()
        self.render.assert_not_called()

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
        for _ in range(2):
            self.assertEqual(self.call('import', str(self.source)), {'id': error['id'], 'created': False, 'prepared': True})
        self.render.assert_called_once()


class Translation(Sandbox):
    def setUp(self):
        super().setUp()
        self.paper['meta']['page_count'] = 2
        self.paper['translation'].update(done_pages=[1, 2], en_pages=[2])
        self.seed()
        save(self.settings, {'engine': 'claude', 'claude': {'command': 'fake-engine'}})
        self.job = self.ws / 'job.json'
        self.location = {'path': str(self.lib / '..' / 'library'), 'library_status': 'idle', 'moving': False, 'restart_required': False}

    def test_foreground_skips_translated_pages(self):
        self.assertEqual(self.call('translate', PID)['mode'], 'foreground')
        self.assertEqual(self.translate.call_args.args[2], [2])

    def test_whole_paper_blocks_the_same_work_as_batch_before_submission(self):
        self.paper['meta'].update(page_count=3, pages=[{'n': n} for n in (1, 2, 3)])
        self.seed()
        save(self.settings, dict(engine='claude', page_cap=1))
        with patch('easyread.app.agent_batch.exchange') as exchange:
            self.call('translate', PID, error='PAGE_CAP')
            save(self.info, dict(url=URL))
            self.call('translate', PID, error='PAGE_CAP')
            exchange.assert_not_called()
        save(self.settings, dict(engine='claude', page_cap=0))
        save(self.job, dict(type='translate', state='partial'))
        self.call('translate', PID, error='PREVIOUS_FAILURE')
        save(self.job, {})
        self.paper['translation']['boundary_pending'] = [2]
        self.seed()
        self.call('translate', PID, error='PENDING_BOUNDARIES')
        self.translate.assert_not_called()
        self.http.assert_not_called()

    def test_no_implicit_replacement_of_unmarked_blocks(self):
        self.paper['translation'] = {'done_pages': []}
        self.seed()
        before = snapshot(self.ws)
        self.call('translate', PID, error='UNSUPPORTED_DATA')
        self.assertEqual(snapshot(self.ws), before)
        self.translate.assert_not_called()
        self.http.assert_not_called()

    def server(self, location):
        save(self.info, {'url': URL})
        self.posts = []

        def respond(request, **kwargs):
            if request != URL + '/api/library/location':
                self.posts.append(request)
                raise AssertionError('unexpected write')
            if isinstance(location, Exception):
                raise location
            return io.BytesIO(compact(location).encode())
        self.http.side_effect = respond

    def test_unverified_library_stops_all_writes(self):
        guard = self.call('read', PID, '--consistent')['guard']
        summary = compact(dict(body='test', guards=[guard])).encode()
        for location in (dict(self.location, library_status='moving', moving=True),
                         dict(self.location, path=str(self.home)), TimeoutError(SECRET)):
            self.server(location)
            before = snapshot(self.lib)
            self.call('import', '2401.12345', error='OUTCOME_UNKNOWN')
            self.call('discuss', PID, '--action', 'summary', stdin=summary, error='OUTCOME_UNKNOWN')
            reply = location if isinstance(location, Exception) else (200, location)
            with patch('easyread.app.agent_batch.exchange', side_effect=[reply, reply]):
                self.call('import', str(self.source), error='OUTCOME_UNKNOWN')
                with self.assertRaises(self.agent.Failure):
                    self.agent.dispatch(['translate', PID], [])
            self.fetch.assert_not_called()
            self.render.assert_not_called()
            self.translate.assert_not_called()
            self.assertFalse(self.posts)
            self.assertEqual(snapshot(self.lib), before)

    def test_invalid_server_record_never_falls_back_to_local_translation(self):
        self.info.write_text('{', encoding='utf-8')
        self.call('translate', PID, error='SERVER_UNAVAILABLE')
        self.translate.assert_not_called()

    def test_whole_paper_uses_frozen_plan_and_never_falls_back_after_post(self):
        save(self.info, dict(url=URL))
        location = dict(self.location, agent_translation_plan=1)
        for answer, error in [((200, dict(state='queued', id=PID)), None), (TimeoutError(), 'OUTCOME_UNKNOWN'),
                              ((409, dict(state='rejected', id=PID, code='BUSY')), 'BUSY')]:
            replies = [(200, location), (200, dict(token=SECRET)), answer]
            with patch('easyread.app.agent_batch.exchange', side_effect=replies) as exchange:
                result = self.call('translate', PID, error=error)
                if not error:
                    self.assertEqual(result['mode'], 'queued')
                self.assertEqual(exchange.call_count, 3)
                self.assertEqual(exchange.call_args.args[1], f'/api/p/{PID}/agent-translate')
                self.assertEqual(exchange.call_args.kwargs['body']['new_pages'], [2])
        self.translate.assert_not_called()

    def test_foreground_exception_is_not_success(self):
        def interrupt(*args, **kwargs):
            print(SECRET)
            print(SECRET, file=sys.stderr)
            raise RuntimeError(SECRET)

        self.translate.side_effect = interrupt
        self.call('translate', PID, error='OUTCOME_UNKNOWN')
        self.translate.assert_called_once()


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

    def test_invalid_discussion_requests_fail_before_library_access(self):
        summary = self.summary_input()
        overwrite = self.summary_input(id='old')
        before = snapshot(self.ws)
        with patch.object(self.agent.config, 'load') as config:
            self.call('discuss', PID, stdin=b'{"body":"new"}', error='INVALID_INPUT')
            self.call('discuss', PID, stdin=summary, error='INVALID_INPUT')
            self.call('discuss', '../' + PID, '--action', 'summary', stdin=summary, error='INVALID_INPUT')
            for data in (b'{"body":"new"}', b'{"body":"new","guards":[]}', b'{"body":"other",' + summary[1:], overwrite):
                self.call('discuss', PID, '--action', 'summary', stdin=data, error='INVALID_INPUT')
            config.assert_not_called()
        self.assertEqual(snapshot(self.ws), before)

    def test_duplicate_block_id_prevents_anchored_summary(self):
        summary = self.summary_input(anchor='p')
        self.paper['blocks'] *= 2
        save(self.ws / 'paper.json', self.paper)
        before = snapshot(self.ws)
        self.call('discuss', PID, '--action', 'summary', stdin=summary, error='UNSUPPORTED_DATA')
        self.assertEqual(snapshot(self.ws), before)

    def test_existing_manual(self):
        save(self.path, {'entries': [{'kind': 'insight', 'title': TITLE, 'agent_summary': 'public', 'id': 'user', 'body': 'manual'}]})
        before = snapshot(self.ws)
        result = self.call('discuss', PID, '--action', 'summary', stdin=self.summary_input())
        self.assertEqual(result, dict(id=PID, action='summary', added=False, reason='already_present'))
        self.assertEqual(snapshot(self.ws), before)

    def test_save_disconnect(self):
        from easyread.library import store
        original = store.write_json_atomic

        def disconnect(path, data):
            original(path, data)
            raise TimeoutError(SECRET)

        with patch.object(store, 'write_json_atomic', side_effect=disconnect) as write:
            self.call('discuss', PID, '--action', 'summary', stdin=self.summary_input('x', anchor='p'),
                      error='OUTCOME_UNKNOWN')
            write.assert_called_once()
        self.assertTrue(self.call('status', PID)['summary_present'])
        self.assertEqual(self.call('read', PID, '--part', 'summary')['items'], [{'anchor': 'p', 'body': 'x'}])

    def test_broken_discussion_never_updated(self):
        for raw in [b'{"entries":[{"id":null,"body":"manual"}]}',
                    b'{"entries":[{"id":"d","body":"manual"}],"entries":[]}']:
            self.path.write_bytes(raw)
            before = snapshot(self.ws)
            self.call('discuss', PID, '--action', 'summary', stdin=self.summary_input(), error='UNSUPPORTED_DATA')
            self.assertEqual(snapshot(self.ws), before)
