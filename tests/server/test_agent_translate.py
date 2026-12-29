import io
import json
import queue
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from email.message import Message
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tests.test_agent_batch import BatchSandbox, PID, save, snapshot


class Admission(BatchSandbox):
    def setUp(self):
        super().setUp()
        from easyread.app.agent_batch import preflight
        from easyread.library.library import Library
        from easyread.server.jobs import Jobs
        from easyread.server.server import Handler
        self.jobs = Jobs.__new__(Jobs)
        self.jobs.lock = threading.Lock()
        self.jobs.bulk = queue.Queue()
        self.jobs.lib = Library(self.lib)
        self.app = SimpleNamespace(jobs=self.jobs, lib=self.jobs.lib, token='test',
                                   location=SimpleNamespace(request=lambda *a: nullcontext()))
        self.handler = Handler
        self.req = preflight(self.plan)[1][0]

    def post(self, raw=None, token='test', length=None):
        req = self.handler.__new__(self.handler)
        req.path = '/api/p/' + PID + '/agent-translate'
        req.headers = Message()
        raw = raw if raw is not None else json.dumps(self.req).encode()
        req.headers['Content-Length'] = str(len(raw) if length is None else length)
        req.headers['X-Token'] = token
        req.rfile = io.BytesIO(raw)
        req.app = self.app
        responses = []
        req._json = lambda code, obj: responses.append((code, obj))
        req.do_POST()
        return responses[0]

    def test_concurrent_single_admission(self):
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: self.post(), range(2)))
        self.assertCountEqual([r['state'] for _, r in results], ['queued', 'rejected'])
        self.assertEqual(self.jobs.bulk.qsize(), 1)
        job = self.jobs.lib.ws(PID).load('job')
        self.assertEqual(job['pages'], [*range(4,10),14,15,16])
        self.assertIs(job['cap_check'], True)
        self.assertIs(job['confirmed'], False)
        self.assertNotIn('retranslate_revisions', job)

    def test_concurrent_change_inside_enqueue_no_rewrite(self):
        for change in ['manual','confirm','settings','extract']:
            original = self.jobs.enqueue
            before = {}
            def race(ws, **kwargs):
                if change == 'manual':
                    ws.update('paper', lambda p: p.update(blocks=[dict(page=4)]))
                elif change == 'confirm':
                    save(self.ws / 'job.json', dict(type='translate', state='confirm'))
                elif change == 'settings':
                    save(self.settings, dict(target='ja'))
                else:
                    (self.ws / 'extract').mkdir()
                    (self.ws / 'extract/page-001.txt').write_bytes(b'changed')
                before.update(snapshot(self.home))
                original(ws, **kwargs)
            with patch.object(self.jobs, 'enqueue', race):
                self.assertEqual(self.post()[1]['state'], 'rejected')
            self.assertEqual(snapshot(self.home), before)
            self.assertTrue(self.jobs.bulk.empty())
            (self.ws / 'job.json').unlink(missing_ok=True)
            save(self.settings, dict(engine='claude'))
            self.item(PID, 17, [], [1, 2, 3])
            from easyread.app.agent_batch import preflight
            if change != 'extract':
                self.req = preflight(self.plan)[1][0]

    def test_token_only_and_sequential_admission_from_cli(self):
        from tests.test_agent_cli import URL
        from easyread.server.library_api import LibraryLocation
        save(self.info, dict(url=URL))
        location = LibraryLocation.__new__(LibraryLocation)
        location.app, location.status = self.app, 'idle'
        self.app.location = location
        location.active, location.lock = 0, threading.RLock()

        def fake(url, path, *, body=None, token=None):
            req = self.handler.__new__(self.handler)
            req.app, req.path = self.app, path
            results = []
            req._json = lambda code, data: results.append((code, data))
            if body is None:
                req._get()
            else:
                raw = json.dumps(body).encode()
                req.rfile = io.BytesIO(raw)
                req.headers = Message()
                req.headers['Content-Length'] = str(len(raw))
                req.headers['X-Token'] = token
                req.do_POST()
            return results[0]

        with patch('easyread.server.library_api.cloudlib.inspect', return_value={}), \
                patch('easyread.server.library_api.cloudlib.detect', return_value=[]), \
                patch.object(self.app.lib, 'list', side_effect=AssertionError('must not repair coverage')), \
                patch('easyread.app.agent_batch.exchange', fake):
            result = self.call('translate-batch', '--submit', '--if-revision', self.dry()['revision'],
                               stdin=json.dumps(self.plan).encode())
        self.assertEqual(result['queued_new_pages'], 15)
        self.assertEqual([self.jobs.bulk.get_nowait() for _ in range(2)], [r['id'] for r in self.plan['items']])
        self.assertEqual(location.active, 0)

    def test_strict_body_and_no_fallback(self):
        before = snapshot(self.home)
        valid = json.dumps(self.req).encode()
        for raw in [b'{"v":1,' + valid[1:], b'{"confirmed":true,' + valid[1:],
                    json.dumps({**self.req,'new_pages':[4]}).encode(), b'{}']:
            self.assertEqual(self.post(raw)[1]['state'], 'rejected')
        self.assertNotEqual(self.post(token='bad')[0], 200)
        self.assertNotEqual(self.post(length=262145)[0], 200)
        self.assertEqual(snapshot(self.home), before)
        self.assertTrue(self.jobs.bulk.empty())

    def test_unreadable_job_before_write_is_definite_rejection(self):
        (self.ws / 'job.json').write_bytes(b'{"state":"done","state":"queued"}')
        before = snapshot(self.home)
        self.assertEqual(self.post(), (409, dict(id=PID, state='rejected', code='UNSUPPORTED_DATA')))
        self.assertEqual(snapshot(self.home), before)
        self.assertTrue(self.jobs.bulk.empty())

    def test_migration_before_write_is_definite_rejection(self):
        self.app.location.request = Mock(side_effect=ValueError('moving'))
        self.assertEqual(self.post(), (409, dict(id=PID, state='rejected', code='BUSY')))
        self.assertFalse((self.ws / 'job.json').exists())

    def test_after_write_error_not_labeled_rejected(self):
        with patch.object(self.jobs.bulk, 'put', side_effect=ValueError('PRIVATE-NOTE-AND-KEY')):
            result = self.post()
        self.assertEqual(result[1], dict(state='unknown', id=PID, code='OUTCOME_UNKNOWN'))
        self.assertTrue((self.ws / 'job.json').exists())
