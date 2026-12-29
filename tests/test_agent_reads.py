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


class SavedEdits(Sandbox):
    def setUp(self):
        super().setUp()
        self.paper['blocks'] = [
            {'id': 'h', 'type': 'heading', 'zh': '译', 'en': 'Title'},
            {'id': 'p', 'type': 'para', 'zh': '', 'en': '😀'},
            {'id': 'l', 'type': 'list', 'items': [{'zh': '甲'}, {'en': 'b'}, {}]},
            {'id': 't', 'type': 'table', 'caption_en': 'Table', 'rows': [['cell']]},
            {'id': 'f', 'type': 'figure', 'image_zh': '图', 'caption_zh': '图注'},
            {'id': 'm', 'type': 'math'}, {'id': 'r', 'type': 'references'}, {'id': 'n', 'type': 'note'}]
        self.seed()
        self.edits = {'f#image': {'zh': '标签'}, 'l#0': {'zh': '', 'base': 'old'},
                      'l#1': {'prev': SECRET, 'reverted': True}, 't#caption': {'zh': '表'},
                      'p': {'zh': '改', 'base': store.text_hash('😀'), 'prev': SECRET}, 'gone': {'zh': SECRET}}
        save(self.ws / 'reader.json', {'edits': self.edits})

    def test_reader_fields_and_edits_share_order_and_text(self):
        before = snapshot(self.ws)
        args = ('read', PID, '--private', '--consistent')
        effective = self.call(*args, '--view', 'effective')
        self.assertEqual(effective['guard']['view'], 'effective')
        self.assertEqual(self.warnings, [{'code': 'ORPHAN_EDIT', 'count': 1}])
        fields = [item.pop('fields') for item in effective['items']]
        self.assertEqual(effective['items'], self.call('read', PID, '--view', 'source')['items'])
        self.assertEqual(effective['items'][1]['en'], '😀')
        self.assertEqual(fields, [[dict(key=k, text=t, origin=o, stale=s) for k, t, o, s in group] for group in [
            [('h', '译', 'translation', False)], [('p', '改', 'user', False)],
            [('l#0', '', 'user', True), ('l#1', 'b', 'original', False), ('l#2', '', 'missing', False)],
            [('t#caption', '表', 'user', False)],
            [('f#caption', '图注', 'translation', False), ('f#image', '标签', 'user', False)], [], [], []]])
        edits = self.call(*args, '--part', 'edits')
        self.assertEqual(edits['items'], [dict(key=k, anchor=a, text=t, stale=s) for k, a, t, s in [
            ('p', 'p', '改', False), ('l#0', 'l', '', True), ('t#caption', 't', '表', False),
            ('f#image', 'f', '标签', False)]])
        self.assertEqual(self.call(*args, '--part', 'edits', '--anchor', 'l')['items'], edits['items'][1:2])
        self.assertFalse(self.warnings)
        self.assertEqual(snapshot(self.ws), before)

    def test_public_reads_never_open_reader_or_report_edits(self):
        original = store.Workspace.load
        opened = []

        def watch(ws, name):
            opened.append(name)
            return original(ws, name)

        with patch.object(store.Workspace, 'load', watch):
            for args in [('list',), ('status', PID), ('read', PID, '--consistent'), ('read', PID, '--part', 'summary')]:
                self.call(*args)
                self.assertFalse(self.warnings)
            self.assertNotIn('reader', opened)
        with patch.object(self.agent.config, 'load') as config:
            for option in [('--part', 'edits'), ('--view', 'effective')]:
                self.call('read', PID, *option, '--anchor', 'absent', error='PRIVATE_SCOPE_REQUIRED')
            for extra in [(), ('--view', 'source'), ('--part', 'edits', '--view', 'source'), ('--private',)]:
                self.call('read', PID, '--private', *extra, error='INVALID_INPUT')
            config.assert_not_called()

    def test_only_selected_text_affects_revision_and_media_is_removed_before_slicing(self):
        args = ('read', PID, '--anchor', 'p', '--view', 'effective', '--consistent', '--private')
        rev = self.call(*args)['guard']['revision']
        self.edits['l#0']['zh'] = SECRET
        save(self.ws / 'reader.json', {'edits': self.edits})
        self.assertEqual(self.call(*args, '--if-revision', rev)['guard']['revision'], rev)
        self.edits['p']['zh'] = '前![' + SECRET + '](data:image/png;base64,' + SECRET * 2000 + ')后'
        save(self.ws / 'reader.json', {'edits': self.edits})
        self.call(*args, '--if-revision', rev, error='VERSION_CONFLICT')
        self.assertEqual(self.call(*args)['items'][0]['fields'][0]['text'], '前[媒体已省略]后')
        self.assertEqual(self.warnings, [{'code': 'MEDIA_OMITTED'}])
        self.edits['p']['zh'] = '![bad](data:broken,' + SECRET
        save(self.ws / 'reader.json', {'edits': self.edits})
        self.assertEqual(self.call('read', PID, '--part', 'edits', '--anchor', 'p', '--private')['items'][0]['text'],
                         '[媒体已省略]')

    def test_ambiguous_fields_and_invalid_edits(self):
        for bad in [{'zh': [SECRET]}, {'zh': 'x', 'base': {}}, SECRET]:
            save(self.ws / 'reader.json', {'edits': {'p': bad}})
            self.call('read', PID, '--part', 'edits', '--private', error='UNSUPPORTED_DATA')
        for block in [{'id': 'p'}, {'id': 'l#0', 'type': 'para'}, {'id': 'new', 'type': 'list', 'items': [SECRET]}]:
            save(self.ws / 'reader.json', {})
            save(self.ws / 'paper.json', dict(self.paper, blocks=self.paper['blocks'] + [block]))
            self.call('read', PID, '--view', 'effective', '--private', error='UNSUPPORTED_DATA')
