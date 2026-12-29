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

    def test_summary_tracks_discussion_but_not_concurrent_translation(self):
        original = store.Workspace.load
        save(self.ws / 'discussion.json', dict(entries=[dict(id='s', kind='insight', title=TITLE, body='summary')]))
        args = ('read', PID, '--part', 'summary', '--consistent')
        initial = self.call(*args)

        def translating(ws, name):
            data = original(ws, name)
            if name == 'discussion':
                save(ws.paper_path, dict(self.paper, blocks=[]))
            return data

        with patch.object(store.Workspace, 'load', translating):
            self.assertEqual(self.call(*args, '--if-revision', initial['guard']['revision']), initial)

        def changing(ws, name):
            data = original(ws, name)
            if name == 'discussion':
                save(ws.discussion_path, dict(entries=[]))
            return data

        with patch.object(store.Workspace, 'load', changing):
            self.call(*args, error='VERSION_CONFLICT')

    def test_change_during_load_discards_result(self):
        original = store.Workspace.load

        def changing(ws, name):
            self.assertEqual(name, 'paper')
            data = original(ws, name)
            save(ws.paper_path, dict(data, blocks=[]))
            return data

        with patch.object(store.Workspace, 'load', changing):
            self.call('read', PID, '--consistent', error='VERSION_CONFLICT')

    def test_target_disappearing_during_first_consistent_read_is_a_conflict(self):
        original = store.Workspace.load

        def removed(ws, name):
            if name == 'paper':
                save(ws.paper_path, dict(self.paper, blocks=[]))
            return original(ws, name)

        with patch.object(store.Workspace, 'load', removed):
            self.call('read', PID, '--consistent', '--anchor', 'p', error='VERSION_CONFLICT')
        self.call('read', PID, '--consistent', '--anchor', 'p', error='NOT_FOUND')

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


class SavedRecords(Sandbox):
    def setUp(self):
        super().setUp()
        self.paper['blocks'].append({'id': 'end', 'type': 'para'})
        self.seed()
        self.notes = {
            'z': dict(id='z', kind='question', body='why?', anchor='p', prefix=SECRET, media=[SECRET]),
            'b': dict(id='b', kind='question', body='why?'),
            'a': dict(id='a', kind='question', body='answered', anchor='p'),
            'd': dict(id='d', deleted=True, body=SECRET),
            'h': dict(id='h', kind='highlight', anchor='p', key='p', color='blue', style='underline',
                      quote='one two', parts=[dict(anchor=k, key=k, quote=q, side='en', suffix=SECRET)
                                             for k, q in [('p', 'one'), ('end', 'two')]]),
            'n': dict(id='n', kind='note', anchor='p', body='memo', color=SECRET, created=SECRET)}
        self.entries = [dict(id='one', kind='qa', reply_to='a', body='old', live=True, by=SECRET, quote=SECRET),
                        dict(id='two', kind='check', anchor='p', title='check', q='q', body='text', model=SECRET)]
        save(self.ws / 'discussion.json', {'entries': self.entries})
        save(self.ws / 'reader.json', {'notes': self.notes, 'paper_note': {'body': SECRET}})
        self.before = snapshot(self.ws)

    def read(self, part, *opts, **kw):
        return self.call('read', PID, '--private', '--consistent', '--part', part, *opts, **kw)

    def test_questions_use_any_reply_and_paginate_after_filter(self):
        args = ('questions', '--unanswered')
        first = self.read(*args, '--limit', '1')
        self.assertEqual(first['items'], [dict(id='b', kind='question', body='why?', answered=False)])
        self.assertEqual(first['next_offset'], 1)
        last = self.read(*args, '--offset', '1', '--if-revision', first['guard']['revision'])
        self.assertEqual(last['items'], [dict(id='z', kind='question', body='why?', anchor='p', answered=False)])
        self.assertEqual(last['guard'], first['guard'])
        self.assertEqual(self.read(*args, '--anchor', 'p')['items'], last['items'])
        single = self.read('questions', '--note-id', 'a')
        self.assertEqual(single['items'], [dict(self.notes['a'], answered=True)])
        self.assertEqual(single['guard']['note_id'], 'a')
        for target in ['n', 'd', 'A', '../a']:
            self.read('questions', '--note-id', target, error='NOT_FOUND')
        self.assertEqual(snapshot(self.ws), self.before)

    def test_reader_head_is_an_explicit_note_or_discussion_anchor_only(self):
        head = dict(id='top', kind='question', anchor='head', body='whole?')
        save(self.ws / 'reader.json', {'notes': dict(self.notes, top=head)})
        entry = dict(id='d', kind='qa', anchor='head', body='introduction')
        save(self.ws / 'discussion.json', {'entries': [*self.entries, entry, dict(id='global', body=SECRET)]})
        before = snapshot(self.ws)
        self.assertEqual(self.read('questions', '--anchor', 'head')['items'], [dict(head, answered=False)])
        self.assertEqual(self.read('discussions', '--anchor', 'head')['items'], [entry])
        self.call('read', PID, '--anchor', 'head', error='NOT_FOUND')
        self.read('edits', '--anchor', 'head', error='NOT_FOUND')
        self.assertEqual(snapshot(self.ws), before)

    def test_whole_cross_block_record_once_and_no_neighbor_fields(self):
        expected = dict(id='h', kind='highlight', anchor='p', key='p', quote='one two', color='blue', style='underline',
                        parts=[dict(anchor=k, key=k, quote=q, side='en') for k, q in [('p', 'one'), ('end', 'two')]])
        for opts in [('--note-id', 'h'), ('--anchor', 'p'), ('--anchor', 'end')]:
            self.assertEqual(self.read('highlights', *opts)['items'], [expected])
        self.assertEqual(self.read('annotations', '--anchor', 'end')['items'], [])
        self.assertEqual(self.read('annotations')['items'], [dict(id='n', kind='note', anchor='p', body='memo')])
        self.assertEqual(snapshot(self.ws), self.before)

    def test_discussion_does_not_follow_question_or_load_reader(self):
        (self.ws / 'reader.json').write_bytes(b'broken')
        before = snapshot(self.ws)
        expected = [dict(id='one', kind='qa', reply_to='a', body='old'),
                    dict(id='two', kind='check', anchor='p', title='check', q='q', body='text')]
        self.assertEqual(self.read('discussions')['items'], expected)
        self.assertEqual(self.read('discussions', '--anchor', 'p')['items'], expected[1:])
        self.assertEqual(self.read('discussions', '--reply-to', 'a')['items'], expected[:1])
        self.assertEqual(self.read('discussions', '--reply-to', 'none')['items'], [])
        self.assertEqual(snapshot(self.ws), before)

    def test_media_in_notes_quotes_and_discussion_is_not_returned(self):
        for body in ['<img src="file:///' + SECRET + '">', 'chat-media/' + SECRET, '[file](attachment:' + SECRET + ')',
                     '![alt](data:image/png;base64,' + SECRET * 2000 + ')', '[media](#media:' + SECRET + ')']:
            save(self.ws / 'reader.json', {'paper_note': {'body': body, 'prev': SECRET}})
            before = snapshot(self.ws)
            self.assertEqual(self.read('paper-note')['items'], [{'body': '[媒体已省略]'}])
            self.assertEqual(self.warnings, [{'code': 'MEDIA_OMITTED'}])
            self.assertEqual(snapshot(self.ws), before)
        self.notes['h']['parts'][1]['quote'] = 'data:' + SECRET
        save(self.ws / 'reader.json', {'notes': self.notes, 'paper_note': {'body': '  '}})
        self.assertEqual(self.read('paper-note')['items'], [])
        self.assertEqual(self.read('highlights')['items'][0]['parts'][1]['quote'], '[媒体已省略]')
        save(self.ws / 'discussion.json', {'entries': [dict(self.entries[1], title='blob:' + SECRET)]})
        self.assertEqual(self.read('discussions')['items'][0]['title'], '[媒体已省略]')

    def test_public_summary_retains_prose_around_unambiguous_attachment_links(self):
        for url in ['../files/' + SECRET + '.pdf', 'https://example.org/' + SECRET + '.pdf']:
            text = '结果见[附件](' + url + ')，样本有限。'
            save(self.ws / 'discussion.json', {'entries': [dict(id='d', kind='insight', title=TITLE, body=text)]})
            data = self.call('read', PID, '--part', 'summary')
            self.assertEqual(data['items'], [dict(body='结果见[媒体已省略]，样本有限。', anchor=None)])
            self.assertEqual(self.warnings, [{'code': 'MEDIA_OMITTED'}])

    def test_local_links_and_embedded_media_are_removed_from_discussion_projections(self):
        for text in ['[notes](../private/' + SECRET + '.pdf)', '[file](C:\\docs\\' + SECRET + ')',
                     '[figure](https://host/' + SECRET + '.png)', '<a href="/files/' + SECRET + '">file</a>',
                     '![broken](data:image/png;base64,' + SECRET + '\n' + SECRET,
                     '[[attachment|' + SECRET + ']]', '![alt](<image)' + SECRET + '>)']:
            save(self.ws / 'discussion.json', {'entries': [dict(id='d', kind='insight', title=TITLE, body=text)]})
            before = snapshot(self.ws)
            for part, opts in [('discussions', ['--private']), ('summary', [])]:
                result = self.call('read', PID, '--part', part, *opts)
                self.assertEqual(result['items'][0]['body'], '[媒体已省略]')
                self.assertEqual(self.warnings, [{'code': 'MEDIA_OMITTED'}])
            self.assertEqual(snapshot(self.ws), before)
        body = 'metadata: [引用](#b-p) and [paper](https://example.org/paper)'
        save(self.ws / 'reader.json', {'paper_note': {'body': body}})
        self.assertEqual(self.read('paper-note')['items'], [{'body': body}])
        self.assertFalse(self.warnings)

    def test_duplicate_stored_keys_or_ids_cannot_select_an_arbitrary_record(self):
        (self.ws / 'reader.json').write_bytes(
            b'{"notes":{"n":{"id":"n","kind":"question","body":"first"},"n":{"id":"n","kind":"question","body":"second"}}}')
        self.read('questions', '--note-id', 'n', error='UNSUPPORTED_DATA')
        save(self.ws / 'reader.json', {'notes': {'n': self.notes['n'], 'alias': self.notes['n']}})
        self.read('annotations', '--note-id', 'n', error='UNSUPPORTED_DATA')
        save(self.ws / 'paper.json', dict(self.paper, references=[dict(id='r', text='one'), dict(id='r', text='two')]))
        self.call('read', PID, '--part', 'references', '--consistent', error='UNSUPPORTED_DATA')

    def test_selector_matrix_and_corrupt_records(self):
        with patch.object(self.agent.config, 'load') as config:
            for part in ['questions', 'annotations', 'highlights', 'discussions', 'paper-note']:
                self.call('read', PID, '--part', part, error='PRIVATE_SCOPE_REQUIRED')
            for part, opts in [('questions', ['--note-id', 'z', '--unanswered']),
                               ('annotations', ['--note-id', 'n', '--anchor', 'p']),
                               ('highlights', ['--unanswered']), ('paper-note', ['--anchor', 'p']),
                               ('questions', ['--reply-to', 'a']), ('discussions', ['--note-id', 'a']),
                               ('discussions', ['--reply-to', 'a', '--anchor', 'p'])]:
                self.read(part, *opts, error='INVALID_INPUT')
            config.assert_not_called()
        for bad in [dict(body={'text': SECRET}), dict(parts=[{'quote': [SECRET]}]), dict(id='b'), dict(deleted='no')]:
            save(self.ws / 'reader.json', {'notes': dict(self.notes, a=dict(self.notes['a'], **bad))})
            before = snapshot(self.ws)
            self.read('questions', '--note-id', 'a', error='UNSUPPORTED_DATA')
            self.assertEqual(snapshot(self.ws), before)
        save(self.ws / 'discussion.json', {'entries': self.entries * 2})
        self.read('discussions', error='UNSUPPORTED_DATA')
