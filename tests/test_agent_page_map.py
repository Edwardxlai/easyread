import json
from unittest.mock import patch

from tests.test_agent_cli import Sandbox, PID, SECRET, save, snapshot


class PageMap(Sandbox):
    def setUp(self):
        super().setUp()
        self.paper.update(meta={'pages': [{'n': n} for n in range(1, 8)], 'page_count': 7},
                          blocks=[], translation={})
        self.seed()
        (self.ws / 'reader.json').write_text(SECRET)
        self.folder = self.ws / 'extract'
        self.folder.mkdir()
        for n, data in enumerate(['Title\0', 'x' * 300 + '\nReferences\n' + 'y' * 300,
                                  'Appendix A: Proof', '', b'\xff', b'a' * (2**20 + 1)], 1):
            (self.folder / f'page-{n:03d}.txt').write_bytes(data.encode() if isinstance(data, str) else data)

    def test_untranslated_mixed_and_missing(self):
        before = snapshot(self.home)
        for cmd in [(), ('page-map',)]:
            self.assertTrue(self.call(*cmd, '--help')['capabilities']['page_map'])
        one = self.call('page-map', PID, '--limit', '2')
        self.assertEqual(one['references_page'], 2)
        self.assertEqual(one['next_offset'], 2)
        self.assertEqual(one['items'][0]['head'], 'Title')
        self.assertEqual(one['items'][0]['tail'], '')
        self.assertIn('References', one['items'][1]['headings'])
        self.assertRegex(one['revision'], '^[a-f0-9]{64}$')
        rest = self.call('page-map', PID, '--offset', '2', '--if-revision', one['revision'])
        self.assertEqual(rest['references_page'], 2)
        self.assertEqual([i['text_state'] for i in rest['items']], ['ok','empty','unreadable','oversize','missing'])
        self.assertIn('Appendix', rest['items'][0]['head'])
        self.assertEqual(before, snapshot(self.home))
        self.http.assert_not_called()
        (self.folder / 'page-007.txt').write_bytes(b'more')
        self.call('page-map', PID, '--limit', '1', '--if-revision', one['revision'], error='VERSION_CONFLICT')

    def test_links_invalid_pages_and_options(self):
        for argv in [('--limit','51'), ('--limit','1','--limit=2'), ('--off','0'), ('--if-revision','x')]:
            self.call('page-map', PID, *argv, error='INVALID_INPUT')
        (self.folder / 'page-007.txt').symlink_to(self.ws / 'reader.json')
        self.call('page-map', PID, '--limit', '1', error='UNSUPPORTED_DATA')
        (self.folder / 'page-007.txt').unlink()
        self.paper['meta']['pages'][3]['n'] = True
        save(self.ws / 'paper.json', self.paper)
        self.call('page-map', PID, error='UNSUPPORTED_DATA')

    def test_controls_only_are_not_reliable_extraction(self):
        (self.folder / 'page-001.txt').write_bytes(b'\x00\x01\t')
        item = self.call('page-map', PID, '--limit', '1')['items'][0]
        self.assertEqual(item['text_state'], 'empty')
        self.assertEqual(item['head'], '')

    def test_budget_and_unstable_manifest(self):
        self.paper['meta'] = dict(page_count=50, pages=[dict(n=n) for n in range(1, 51)])
        save(self.ws / 'paper.json', self.paper)
        for n in range(1, 51):
            (self.folder / f'page-{n:03d}.txt').write_text('a' * 400)
        result = self.call('page-map', PID, '--limit', '50')
        self.assertLessEqual(len(json.dumps(result['items'], separators=(',', ':'))), 16000)
        self.assertEqual(len(result['items']), result['next_offset'])
        with patch('easyread.app.agent_page_map.map_revision', side_effect=list('abcd')) as revision:
            self.call('page-map', PID, error='INTERNAL', retryable=True)
            self.assertEqual(revision.call_count, 4)
