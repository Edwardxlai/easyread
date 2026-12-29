import json
from tests.test_agent_cli import PID, Sandbox, save, snapshot, compact, SECRET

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
        self.assertEqual(report['items'][0]['new_pages'], [[4,9],[14,16]])
        self.assertEqual(report['items'][1]['new_pages'], [[1,6]])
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
        for state in ('partial','error','cancelled','confirm','queued','running'):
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
        for pages in [[True], [2,2], [19]]:
            save(self.ws / 'paper.json',
                 dict(meta=dict(page_count=17, pages=[dict(n=n) for n in range(1,18)]),
                      translation=dict(done_pages=pages)))
            self.dry(error='UNSUPPORTED_DATA')

    def test_strict_input(self):
        valid = compact(self.plan)
        for raw in [valid + '{}', valid.replace('"v":1', '"v":1,"v":1'),
                    valid.replace('"pages"', '"id":"x","pages"'), b' ' * 262145, b'\xff',
                    valid.replace('15,"items"', '15.0,"items"'), valid.replace('15,"items"', 'NaN,"items"')]:
            self.call('translate-batch','--dry-run',stdin=raw if isinstance(raw, bytes) else raw.encode(),
                      error='INVALID_INPUT')
        base = self.plan['items'][0]
        for change in [dict(pages=pages) for pages in ([], [True], [1,1], [2,1], [18], [0])] + [
                dict(scope='all'), dict(cap_check=True), dict(id=B), dict(map_revision='f'*63)]:
            self.plan['items'][0] = {**base, **change}
            self.dry(error='INVALID_INPUT')
        self.http.assert_not_called()
