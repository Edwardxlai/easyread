"""Exercise category admission, the migration gate and real loopback transport."""
import io
import threading
from email.message import Message
from http.server import ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import patch

from easyread.app.agent_categories import MAX_REQUEST, ROUTE
from easyread.bulk.folder_watch import FolderWatch
from easyread.library.category_catalog import library_key
from easyread.library.library import Library
from easyread.server.library_api import LibraryLocation
from easyread.server.server import Handler
from tests.test_agent_categories import DRY, QUERY, REV
from tests.test_agent_cli import PID, SECRET, Sandbox, compact, save, snapshot


class CategoryHTTP(Sandbox):
    def setUp(self):
        super().setUp()
        self.seed()
        app = self.app = SimpleNamespace(lib=Library(self.lib), token='test-token')
        app.folder_watch = FolderWatch(app)
        app.location = LibraryLocation.__new__(LibraryLocation)
        app.location.app, app.location.status = app, 'idle'
        app.location.active, app.location.lock = 0, threading.RLock()
        self.handler = type('CategoryHandler', (Handler,), {'app': app, 'log_message': lambda *args: None})
        self.body = dict(v=1, private=True, library=library_key(self.lib), mode='tree', offset=0, limit=30,
                         if_revision=None)

    def request(self, body=None, *, token='test-token', extra=()):
        handler = self.handler.__new__(self.handler)
        handler.path = ROUTE
        replies = []
        handler._json = lambda status, reply: replies.append((status, reply))
        if body is None:
            handler._get()
        else:
            raw = body if isinstance(body, bytes) else compact(body).encode()
            handler.headers = Message()
            handler.headers['Content-Length'] = str(len(raw))
            if token:
                handler.headers['X-Token'] = token
            for key, value in extra:
                handler.headers[key] = value
            handler.rfile = io.BytesIO(raw)
            handler.do_POST()
            self.assertTrue(handler.close_connection)
        self.assertEqual(len(replies), 1)
        self.assertNotIn(SECRET, compact(replies))
        self.assertNotIn(str(self.home), compact(replies))
        return replies[0]

    def test_token_only_admission_and_strict_private_post(self):
        before = snapshot(self.home)
        with patch('easyread.library.categories.execute') as execute:
            self.assertEqual(self.request(), (200, dict(agent_categories=1, library=library_key(self.lib),
                                                       library_status='idle', token='test-token')))
            for token in [None, 'wrong']:
                self.assertEqual(self.request(b'invalid', token=token)[0], 403)
            self.assertEqual(self.request(self.body, extra=[('X-Token', 'test-token')])[0], 403)
            for private in [False, 1, 'yes']:
                self.assertEqual(self.request(dict(self.body, private=private))[1]['code'], 'PRIVATE_SCOPE_REQUIRED')
            self.assertEqual(self.request(dict(self.body, library=REV))[1]['code'], 'SERVER_UNAVAILABLE')
            for body in [dict(self.body, v=True), dict(self.body, other=SECRET), dict(self.body, limit=True),
                         b'{"v":1,' + compact(self.body).encode()[1:], b'x' * (MAX_REQUEST + 1)]:
                self.assertEqual(self.request(body)[1]['code'], 'INVALID_INPUT')
            for extra in [[('Content-Length', '1')], [('Transfer-Encoding', 'chunked')]]:
                self.assertEqual(self.request(self.body, extra=extra)[1]['code'], 'INVALID_INPUT')
            for state in ('moving', 'restart_required'):
                self.app.location.status = state
                self.assertEqual(self.request(self.body)[1]['code'], 'BUSY')
            execute.assert_not_called()
        self.assertEqual(snapshot(self.home), before)

    def test_write_exception_is_unknown_and_releases_gate(self):
        body = dict(v=1, private=True, library=library_key(self.lib), mode='submit', if_revision=REV,
                    plan=dict(v=1, create=['A']))
        with patch('easyread.library.categories.execute', side_effect=ValueError(SECRET)):
            self.assertEqual(self.request(body), (500, dict(code='OUTCOME_UNKNOWN')))
        self.assertEqual(self.app.location.active, 0)

    def serve(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), self.handler)
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        save(self.info, dict(url=f'http://127.0.0.1:{server.server_port}'))

    def test_structure_preview_and_receipts(self):
        self.serve()
        save(self.ws / 'item.json', dict(tags=['A', SECRET]))
        save(self.lib / '.prefs.json', dict(library=dict(cats=['A', 'B', 'C'])))
        for action, path, target in [('rename', 'A', 'X'), ('reparent', 'X', 'B/X'), ('delete-empty', 'C', None)]:
            plan = dict(v=1, action=action, path=path)
            if target:
                plan['target'] = target
            raw = compact(plan).encode()
            preview = self.call(*DRY, stdin=raw)
            self.assertTrue(preview['ready'])
            result = self.call('category-batch', '--private', '--submit', '--if-revision', preview['revision'], stdin=raw)
            self.assertEqual(result['structure']['state'], 'applied')
            self.assertEqual(result['structure']['target'], target)
            self.assertEqual([row['id'] for row in result['items']], [PID] if target else [])

    def test_real_cli_queries_preview_and_submit_only_authorized_paths(self):
        self.serve()
        save(self.ws / 'item.json', dict(tags=[]))
        save(self.lib / '.prefs.json', dict(library=dict(cats=[SECRET, '对齐'])))
        before = snapshot(self.home)
        with patch.object(self.app.lib, 'list', side_effect=AssertionError('no library listing')), \
                patch.object(self.app.folder_watch, 'projects', side_effect=AssertionError('no folder listing')):
            tree = (*QUERY, '--tree', '--path', '对齐/DPO', '--limit', '1')
            first = self.call(*tree)
            self.assertEqual(first['items'][0]['path'], '对齐')
            second = self.call(*tree, '--offset', str(first['next_offset']), '--if-revision', first['revision'])
            self.assertFalse(second['items'][0]['exists'])
            row = self.call(*QUERY, '--uncategorized')['items'][0]
            self.assertEqual(row['id'], PID)
            plan = dict(v=1, create=['对齐/DPO'], items=[dict(id=PID, membership_revision=row['membership_revision'],
                                                          add=['对齐/DPO'])])
            raw = compact(plan).encode()
            preview = self.call(*DRY, stdin=raw)
            self.assertTrue(preview['ready'])
            self.assertEqual(snapshot(self.home), before)
            submit = ('category-batch', '--private', '--submit', '--if-revision', preview['revision'])
            result = self.call(*submit, stdin=raw)
            self.assertEqual(result['create'][0]['state'], 'applied')
            self.assertEqual(result['items'][0]['state'], 'applied')
            self.call(*submit, stdin=raw, error='VERSION_CONFLICT')
            self.assertEqual(self.call(*QUERY, '--paper', PID)['items'], ['对齐/DPO'])
            self.assertEqual(self.call(*QUERY, '--members', '对齐')['items'], [])
            children = self.call(*QUERY, '--members', '对齐', '--include-children')['items']
            self.assertEqual(children[0]['paths'], ['对齐/DPO'])
        self.assertEqual(self.app.location.active, 0)
        self.translate.assert_not_called()
