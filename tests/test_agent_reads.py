"""Saved projections, selector isolation and content revisions."""
import json
from unittest.mock import patch

from easyread.library import store
from tests.test_agent_cli import PID, SECRET, TITLE, Sandbox, save, snapshot


class ConsistentRead(Sandbox):
    def setUp(self):
        super().setUp()
        self.paper['blocks'].append({'id': 'q', 'type': 'para', 'en': '😀' * 17000})
        self.seed()

    def test_full_projection_revision_survives_pagination_and_fragmentation(self):
        before = snapshot(self.home)
        self.assertIs(self.call('read', '--help')['capabilities']['consistent_reads'], True)
        args = ('read', PID, '--consistent')
        first = self.call(*args, '--limit', '1')
        guard = first['guard']
        self.assertEqual(guard, {'part': 'blocks', 'revision': guard['revision']})
        self.assertRegex(guard['revision'], '^[0-9a-f]{64}$')
        self.assertEqual(first['items'], self.paper['blocks'][:1])
        page = (*args, '--offset', '1', '--if-revision', guard['revision'])
        head = self.call(*page)
        tail = self.call(*page, '--limit', '1', '--char-offset', str(head['next_char_offset']))
        self.assertEqual([head['guard'], tail['guard']], [guard, guard])
        self.assertEqual(json.loads(head['fragment'] + tail['fragment']), self.paper['blocks'][1])
        self.assertEqual(snapshot(self.home), before)
        self.paper['blocks'][1]['en'] = 'a' * 17000
        self.seed()
        self.call(*page, '--limit', '1', '--char-offset', '16000', error='VERSION_CONFLICT')

    def test_reject_mixed_papers_parts_ranges_and_order(self):
        args = ('read', PID, '--consistent')
        rev = ('--if-revision', self.call(*args)['guard']['revision'])
        save(self.lib / '000000000000' / 'paper.json', self.paper)
        self.call('read', '000000000000', '--consistent', *rev, error='VERSION_CONFLICT')
        self.call(*args, '--anchor', 'p', *rev, error='VERSION_CONFLICT')
        empty = self.call(*args, '--part', 'summary')['guard']
        self.call(*args, '--part', 'references', '--if-revision', empty['revision'], error='VERSION_CONFLICT')
        save(self.ws / 'discussion.json', {'entries': [dict(id='d', kind='insight', title=TITLE, body=SECRET)]})
        self.call(*args, '--part', 'summary', '--if-revision', empty['revision'], error='VERSION_CONFLICT')
        blocks = self.paper['blocks']
        for changed in (blocks[::-1], blocks[:1], [dict(blocks[0], en='Ho'), blocks[1]], [{'id': 'x'}, *blocks]):
            save(self.ws / 'paper.json', dict(self.paper, blocks=changed))
            self.call(*args, '--offset', '1', *rev, error='VERSION_CONFLICT')

    def test_exact_anchor_is_independent_of_other_blocks_and_private_state(self):
        args = ('read', PID, '--anchor', 'p', '--consistent')
        first = self.call(*args)
        self.assertEqual(first['items'], self.paper['blocks'][:1])
        self.assertEqual(first['guard']['anchor'], 'p')
        self.paper['blocks'].pop()
        self.seed()
        save(self.ws / 'reader.json', {'progress': {'ratio': 0.6}, 'paper_note': {'body': SECRET}})
        again = (*args, '--if-revision', first['guard']['revision'])
        self.assertEqual(self.call(*again), first)
        self.paper['blocks'].clear()
        self.seed()
        self.call(*args, error='NOT_FOUND')
        self.call(*again, error='VERSION_CONFLICT')

    def test_change_during_load_discards_result(self):
        original = store.Workspace.load

        def changing(ws, name):
            self.assertEqual(name, 'paper')
            data = original(ws, name)
            save(ws.paper_path, dict(data, blocks=[]))
            return data

        with patch.object(store.Workspace, 'load', changing):
            self.call('read', PID, '--consistent', error='VERSION_CONFLICT')

    def test_reject_ambiguous_selectors_and_revisions_before_open(self):
        with patch.object(self.agent.config, 'load') as config:
            for invalid in (('--anchor', ''), ('--anchor', 'p', '--part', 'summary'),
                            ('--consistent', '--consistent'), ('--limit', '2', '--limit=1'),
                            ('--if-revision', '0' * 64), ('--consistent', '--if-revision', 'A' * 64),
                            ('--consistent', '--if-revision', 'a' * 63)):
                self.call('read', PID, *invalid, error='INVALID_INPUT')
            config.assert_not_called()
        self.paper['blocks'] *= 2
        self.seed()
        self.call('read', PID, '--anchor', 'p', error='UNSUPPORTED_DATA')
