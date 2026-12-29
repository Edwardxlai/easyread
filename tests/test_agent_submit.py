from unittest.mock import patch

from tests.test_agent_batch import BatchSandbox, B, C
from tests.test_agent_cli import PID, URL, SECRET, compact, save, snapshot


class Submit(BatchSandbox):
    def setUp(self):
        super().setUp()
        self.plan['items'].append(self.item(C, 3, [1], []))
        self.plan['max_new_pages'] = 16
        self.rev = self.dry()['revision']
        self.location = dict(path=str(self.lib), library_status='idle', moving=False,
                             restart_required=False, agent_translation_plan=1)
        save(self.info, dict(url=URL))
        self.sent = []

    def submit(self, **kw):
        return self.call('translate-batch', '--submit', '--if-revision', self.rev,
                         stdin=compact(self.plan).encode(), **kw)

    def transport(self, url, path, *, body=None, token=None):
        self.assertEqual(url, URL)
        if path == '/api/library/location':
            return 200, self.location
        if path == '/api/library?agent_translation_plan=1':
            return 200, dict(token=SECRET)
        self.assertEqual(token, SECRET)
        pid = path.split('/')[3]
        self.assertEqual(path, f'/api/p/{pid}/agent-translate')
        self.sent.append(pid)
        if pid == PID:
            self.assertEqual(body['new_pages'], [4, 5, 6, 7, 8, 9, 14, 15, 16])
            save(self.ws / 'job.json', dict(type='translate', state='queued'))
        if pid == B and self.outcome:
            return self.outcome()
        return 200, dict(state='queued', id=pid)

    def test_help_and_arguments(self):
        for prefix in [(), ('translate-batch',)]:
            self.assertTrue(self.call(*prefix,'--help')['capabilities']['translation_batch'])
        for args in [(), ('--dry',), ('--dry-run','--dry-run'), ('--dry-run','--submit'),
                     ('--dry-run','--if-revision',self.rev), ('--submit',), ('--submit','--if-revision','F'*64)]:
            self.call('translate-batch', *args, stdin=compact(self.plan).encode(), error='INVALID_INPUT')

    def test_success_does_not_recheck_previous_paper(self):
        self.outcome = None
        with patch('easyread.app.agent_batch.exchange', self.transport):
            result = self.submit()
        self.assertEqual(self.sent, [PID, B, C])
        self.assertEqual(result['queued_new_pages'], 16)
        self.assertEqual([r['id'] for r in result['items']], self.sent)
        self.assertTrue(all(r['state'] == 'queued' for r in result['items']))

    def test_unknown_stops_and_reserves(self):
        def timeout():
            raise TimeoutError(SECRET)
        self.outcome = timeout
        with patch('easyread.app.agent_batch.exchange', self.transport):
            result = self.submit(error='OUTCOME_UNKNOWN')
        self.assertEqual(result['id'], B)
        self.assertEqual(result['queued_new_pages'], 9)
        self.assertEqual(result['reserved_new_pages'], 15)
        self.assertEqual(self.sent, [PID, B])
        self.assertEqual([r['state'] for r in result['items']], ['queued','unknown','not_submitted'])

    def test_bad_receipt_is_unknown(self):
        self.outcome = lambda: (409, dict(state='rejected', id=B, code='BUSY', message=SECRET))
        with patch('easyread.app.agent_batch.exchange', self.transport):
            result = self.submit(error='OUTCOME_UNKNOWN')
        self.assertEqual(result['items'][1]['state'], 'unknown')
        self.assertEqual(self.sent, [PID, B])

    def test_rejection(self):
        self.outcome = lambda: (409, dict(state='rejected', id=B, code='BUSY'))
        with patch('easyread.app.agent_batch.exchange', self.transport):
            result = self.submit(error='BUSY')
        self.assertEqual(result['reserved_new_pages'], 9)
        self.assertEqual([r['state'] for r in result['items']], ['queued','rejected','not_submitted'])

    def test_stale_or_blocked_never_contacts_server(self):
        with patch('easyread.app.agent_batch.exchange') as exchange:
            self.plan['items'].reverse()
            self.submit(error='VERSION_CONFLICT')
            self.plan['items'].reverse()
            self.plan['max_new_pages'] = 14
            self.submit(error='VERSION_CONFLICT')
            self.plan['max_new_pages'] = 16
            save(self.settings, dict(engine='claude', target='ja'))
            self.submit(error='VERSION_CONFLICT')
            save(self.lib / C / 'job.json', dict(state='confirm'))
            self.submit(error='VERSION_CONFLICT')
            exchange.assert_not_called()

    def test_old_absent_and_other_library(self):
        with patch('easyread.app.agent_batch.exchange', self.transport):
            self.location['path'] = str(self.home)
            self.submit(error='OUTCOME_UNKNOWN')
            self.location['path'] = str(self.lib)
            self.location.pop('agent_translation_plan')
            self.submit(error='SERVER_UNAVAILABLE')
            self.info.unlink()
            self.submit(error='SERVER_UNAVAILABLE')
        self.assertFalse(self.sent)
        self.translate.assert_not_called()

    def test_all_covered_does_not_require_server(self):
        self.plan['items'] = [{**self.plan['items'][0], 'pages': [1, 2]}]
        self.rev = self.dry()['revision']
        before = snapshot(self.home)
        with patch('easyread.app.agent_batch.exchange') as exchange:
            result = self.submit()
            exchange.assert_not_called()
        self.assertEqual(result['items'][0]['state'], 'already_covered')
        self.assertEqual(result['queued_new_pages'], 0)
        self.assertEqual(snapshot(self.home), before)
