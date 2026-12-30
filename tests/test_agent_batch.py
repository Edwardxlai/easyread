import json
from unittest.mock import patch

from tests.test_agent_cli import PID, SECRET, URL, Sandbox, compact, save, snapshot

B = 'a' * 12
C = 'b' * 12


class BatchSandbox(Sandbox):
    def setUp(self):
        super().setUp()
        save(self.settings, dict(engine='claude', openai=dict(api_key=SECRET)))
        self.plan = dict(v=1, max_new_pages=15, items=[
            self.item(PID, 17, [*range(1, 10), 14, 15, 16], [1, 2, 3]),
            self.item(B, 8, list(range(1, 7)), [2], [2])])

    def item(self, pid, count, selected, done, en=None):
        save(self.lib / pid / 'paper.json',
             dict(meta=dict(page_count=count, pages=[dict(n=n) for n in range(1, count + 1)]),
                  translation=dict(done_pages=done, en_pages=en or [])))
        return dict(id=pid, map_revision=self.call('page-map', pid)['revision'], pages=selected)

    def dry(self, **kw):
        return self.call('translate-batch', '--dry-run', stdin=compact(self.plan).encode(), **kw)


class Preflight(BatchSandbox):
    def test_budget(self):
        before = snapshot(self.home)
        report = self.dry()
        self.assertTrue(report['ready'])
        self.assertEqual(report['new_pages_total'], 15)
        self.assertEqual(report['items'][0]['new_pages'], [[4, 9], [14, 16]])
        self.assertEqual(report['items'][1]['new_pages'], [[1, 6]])
        self.plan['max_new_pages'] = 14
        blocked = self.dry()
        self.assertFalse(blocked['ready'])
        self.assertEqual(blocked['reason'], 'BUDGET_EXCEEDED')
        self.assertIsNone(blocked['revision'])
        self.assertEqual(snapshot(self.home), before)
        self.http.assert_not_called()

    def test_body_requires_reliable_prefix(self):
        item = self.plan['items'][0]
        del item['pages']
        item['scope'] = 'body'
        self.assertIsNone(self.dry()['new_pages_total'])
        folder = self.ws / 'extract'
        folder.mkdir()
        (folder / 'page-002.txt').write_text('Conclusion\nReferences')
        item['map_revision'] = self.call('page-map', PID)['revision']
        self.assertFalse(self.dry()['ready'])
        (folder / 'page-001.txt').write_text('Title')
        item['map_revision'] = self.call('page-map', PID)['revision']
        report = self.dry()
        self.assertEqual(report['items'][0]['state'], 'already_covered')
        self.assertEqual(report['items'][0]['target_pages'], [[1, 2]])
        self.assertTrue(report['ready'])

    def test_state_and_physical_boundaries(self):
        path = self.ws / 'paper.json'
        paper = json.loads(path.read_bytes())
        for pending, ready in [([12], True), ([10], False), ([14], False)]:
            paper['translation']['boundary_pending'] = pending
            save(path, paper)
            self.assertIs(self.dry()['ready'], ready)
        paper['translation']['boundary_pending'] = []
        paper['blocks'] = [dict(page=7)]
        save(path, paper)
        self.assertFalse(self.dry()['ready'])
        paper['blocks'] = []
        save(path, paper)
        for state in ('partial', 'error', 'cancelled', 'confirm', 'queued', 'running'):
            save(self.ws / 'job.json', dict(type='translate', state=state))
            self.assertFalse(self.dry()['ready'])
        save(self.ws / 'job.json', dict(type='figure-images', state='partial', image_failed={'x': SECRET}))
        self.assertTrue(self.dry()['ready'])
        save(self.settings, dict(page_cap=8))
        self.assertFalse(self.dry()['ready'])

    def test_unknown_job_and_inconsistent_coverage_fail_closed(self):
        save(self.ws / 'job.json', dict(state='done', type='figure-images', failed={'4': SECRET}))
        self.assertFalse(self.dry()['ready'])
        save(self.ws / 'job.json', {})
        for pages in [[True], [2, 2], [19]]:
            save(self.ws / 'paper.json',
                 dict(meta=dict(page_count=17, pages=[dict(n=n) for n in range(1, 18)]),
                      translation=dict(done_pages=pages)))
            self.dry(error='UNSUPPORTED_DATA')

    def test_ambiguous_plans_are_rejected(self):
        raw = compact(self.plan).replace('"v":1', '"v":1,"v":1')
        self.call('translate-batch', '--dry-run', stdin=raw.encode(), error='INVALID_INPUT')
        base = self.plan['items'][0]
        for change in (dict(pages=[True]), dict(pages=[1, 1]), dict(pages=[2, 1]), dict(pages=[18]),
                       dict(scope='all'), dict(cap_check=True), dict(id=B)):
            self.plan['items'][0] = {**base, **change}
            self.dry(error='INVALID_INPUT')


class Submit(BatchSandbox):
    def submit(self, revision, **kwargs):
        return self.call('translate-batch', '--submit', '--if-revision', revision,
                         stdin=compact(self.plan).encode(), **kwargs)

    def test_submission_requires_approval_and_plan_aware_server(self):
        self.call('translate-batch', '--submit', stdin=compact(self.plan).encode(), error='INVALID_INPUT')
        revision = self.dry()['revision']
        self.submit(revision, error='SERVER_UNAVAILABLE')
        save(self.info, dict(url=URL))
        old = dict(path=str(self.lib), library_status='idle', moving=False)
        with patch('easyread.app.agent_batch.exchange', return_value=(200, old)):
            self.submit(revision, error='SERVER_UNAVAILABLE')
        for bad_url in ('http://127.0.0.1:0', 'http://127.0.0.1:99999'):
            save(self.info, dict(url=bad_url))
            self.submit(revision, error='SERVER_UNAVAILABLE')
        save(self.info, dict(url=URL))
        with patch('easyread.app.agent_batch.exchange', side_effect=OSError('refused')):
            self.submit(revision, error='SERVER_UNAVAILABLE')
        self.translate.assert_not_called()

    def test_changed_order_budget_or_settings_invalidates_approval(self):
        revision = self.dry()['revision']
        with patch('easyread.app.agent_batch.exchange') as exchange:
            self.plan['items'].reverse()
            self.submit(revision, error='VERSION_CONFLICT')
            self.plan['items'].reverse()
            self.plan['max_new_pages'] += 1
            self.submit(revision, error='VERSION_CONFLICT')
            self.plan['max_new_pages'] -= 1
            save(self.settings, dict(engine='claude', target='ja'))
            self.submit(revision, error='VERSION_CONFLICT')
            exchange.assert_not_called()

    def test_partial_submission_stops_and_reserves_only_uncertain_costs(self):
        self.plan['items'].append(self.item(C, 3, [1], []))
        self.plan['max_new_pages'] = 16
        revision = self.dry()['revision']
        save(self.info, dict(url=URL))
        location = dict(path=str(self.lib), library_status='idle', moving=False, agent_translation_plan=1)
        rejected = dict(state='rejected', id=B, code='BUSY')
        for failure, error, state, reserved in (
            ((409, rejected), 'BUSY', 'rejected', 9),
            ((409, dict(rejected, message=SECRET)), 'OUTCOME_UNKNOWN', 'unknown', 15),
            (TimeoutError(SECRET), 'OUTCOME_UNKNOWN', 'unknown', 15),
        ):
            replies = [(200, location), (200, dict(token=SECRET)), (200, dict(state='queued', id=PID)), failure]
            with self.subTest(failure=failure), patch('easyread.app.agent_batch.exchange', side_effect=replies) as http:
                result = self.submit(revision, error=error)
                self.assertEqual([c.args[1] for c in http.call_args_list if 'body' in c.kwargs],
                                 [f'/api/p/{pid}/agent-translate' for pid in (PID, B)])
                self.assertEqual(result['queued_new_pages'], 9)
                self.assertEqual(result['reserved_new_pages'], reserved)
                self.assertEqual([r['state'] for r in result['items']], ['queued', state, 'not_submitted'])

    def test_all_covered_does_not_require_server(self):
        self.plan['items'] = [{**self.plan['items'][0], 'pages': [1, 2]}]
        before = snapshot(self.home)
        result = self.submit(self.dry()['revision'])
        self.assertEqual(result['items'][0]['state'], 'already_covered')
        self.assertEqual(result['queued_new_pages'], 0)
        self.assertEqual(snapshot(self.home), before)
