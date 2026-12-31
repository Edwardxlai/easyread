"""Scope boundaries for saved content and paginated reads."""
from unittest.mock import patch

from easyread.library.store import text_hash
from tests.test_agent_cli import PID, SECRET, Sandbox, save, snapshot


class ScopedReads(Sandbox):
    def test_private_selectors_fail_before_library_access(self):
        with patch.object(self.agent.config, 'load') as config:
            for part in ('edits', 'questions', 'annotations', 'highlights', 'discussions', 'paper-note'):
                self.call('read', PID, '--part', part, error='PRIVATE_SCOPE_REQUIRED')
            self.call('read', PID, '--view', 'effective', '--anchor', 'absent', error='PRIVATE_SCOPE_REQUIRED')
            self.call('read', PID, '--private', error='INVALID_INPUT')
            self.call('read', PID, '--private', '--part', 'questions', '--note-id', 'n', '--unanswered',
                      error='INVALID_INPUT')
            config.assert_not_called()

    def test_source_excludes_margin_notes_before_projection_and_revision(self):
        self.seed()
        args = ('read', PID, '--consistent', '--limit', '1')
        source = self.call(*args)
        note = dict(id='margin', type='note', zh='private comment')
        self.paper['blocks'].insert(0, note)
        save(self.ws / 'paper.json', self.paper)
        self.assertEqual(self.call(*args, '--if-revision', source['guard']['revision']), source)
        self.assertEqual(self.call('status', PID)['block_count'], 1)
        self.call(*args, '--anchor', 'margin', error='NOT_FOUND')
        effective = self.call(*args, '--anchor', 'margin', '--private', '--view', 'effective')
        self.assertEqual(effective['items'], [dict(note, fields=[])])

    def test_revision_binds_the_whole_selection_across_fragments(self):
        self.paper['blocks'].append(dict(id='q', type='para', en='😀' * 17000))
        self.seed()
        args = ('read', PID, '--consistent', '--limit', '1')
        guard = self.call(*args)['guard']
        page = (*args, '--offset', '1', '--if-revision', guard['revision'])
        fragment = self.call(*page)
        self.assertEqual(fragment['guard'], guard)
        self.call(*page, '--anchor', 'q', error='VERSION_CONFLICT')
        # A same-length change on the previous page invalidates this otherwise unchanged fragment.
        self.paper['blocks'][0]['en'] = 'Ho'
        save(self.ws / 'paper.json', self.paper)
        self.call(*page, '--char-offset', str(fragment['next_char_offset']), error='VERSION_CONFLICT')

    def test_effective_fields_preserve_source_and_distinguish_clear_from_revert(self):
        self.paper['blocks'] = [dict(id='l', type='list', items=[{'zh': '甲'}, {'en': 'b'}]),
                                dict(id='f', type='figure', caption_zh='图注', image_en='😀')]
        self.seed()
        edits = {'l#0': dict(zh='', base='old'), 'l#1': dict(reverted=True, prev=SECRET),
                 'f#image': dict(zh='标签', base=text_hash('😀')), 'gone': dict(zh=SECRET)}
        save(self.ws / 'reader.json', dict(edits=edits))
        before = snapshot(self.ws)
        source = self.call('read', PID)['items']
        self.assertFalse(self.warnings)
        rows = self.call('read', PID, '--private', '--view', 'effective')['items']
        self.assertEqual(self.warnings, [dict(code='ORPHAN_EDIT', count=1)])
        self.assertEqual(rows[0].pop('fields'), [
            dict(key='l#0', text='', origin='user', stale=True),
            dict(key='l#1', text='b', origin='original', stale=False)])
        self.assertEqual(rows[1].pop('fields'), [
            dict(key='f#caption', text='图注', origin='translation', stale=False),
            dict(key='f#image', text='标签', origin='user', stale=False)])
        self.assertEqual(rows, source)
        self.assertEqual(self.call('read', PID, '--private', '--part', 'edits')['items'], [
            dict(key='l#0', anchor='l', text='', stale=True),
            dict(key='f#image', anchor='f', text='标签', stale=False)])
        self.assertEqual(snapshot(self.ws), before)

    def test_unanswered_filter_precedes_paging_and_never_exposes_replies(self):
        self.seed()
        notes = {k: dict(id=k, kind='question', body='why?', anchor='p') for k in ('z', 'b', 'a')}
        notes['z'].update(anchor='head', media=[SECRET])
        notes['d'] = dict(id='d', deleted=True, kind='question', body=SECRET)
        save(self.ws / 'reader.json', dict(notes=notes, paper_note=dict(body=SECRET)))
        save(self.ws / 'discussion.json', dict(entries=[dict(id='d', kind='qa', reply_to='a', body=SECRET)]))
        args = ('read', PID, '--private', '--part', 'questions')
        first = self.call(*args, '--unanswered', '--limit', '1')
        self.assertEqual(first['items'], [dict(notes['b'], answered=False)])
        self.assertEqual(first['next_offset'], 1)
        self.assertEqual(self.call(*args, '--anchor', 'head')['items'],
                         [dict(id='z', kind='question', body='why?', anchor='head', answered=False)])
        self.assertEqual(self.call(*args, '--note-id', 'a')['items'], [dict(notes['a'], answered=True)])

    def test_cross_block_highlight_only_returns_allowed_excerpt_fields(self):
        self.paper['blocks'].append(dict(id='end', type='para'))
        self.seed()
        parts = [dict(anchor=k, key=k, quote=q, side='en') for k, q in [('p', 'one'), ('end', 'two')]]
        highlight = dict(id='h', kind='highlight', anchor='p', color='blue', quote='one two', parts=parts)
        notes = dict(h=dict(highlight, parts=[dict(p, suffix=SECRET) for p in parts]),
                     n=dict(id='n', kind='note', anchor='end', body='memo', created=SECRET))
        save(self.ws / 'reader.json', dict(notes=notes))
        args = ('read', PID, '--private', '--anchor', 'end', '--part')
        self.assertEqual(self.call(*args, 'highlights')['items'], [highlight])
        self.assertEqual(self.call(*args, 'annotations')['items'],
                         [dict(id='n', kind='note', anchor='end', body='memo')])

    def test_media_is_withheld_before_fragmentation_and_discussions_do_not_load_reader(self):
        self.seed()
        body = '前![file](data:image/png;base64,' + SECRET * 2000 + ')后'
        save(self.ws / 'reader.json', dict(paper_note=dict(body=body, prev=SECRET)))
        args = ('read', PID, '--private', '--part')
        self.assertEqual(self.call(*args, 'paper-note')['items'], [dict(body='前[媒体已省略]后')])
        self.assertEqual(self.warnings, [dict(code='MEDIA_OMITTED')])
        (self.ws / 'reader.json').write_bytes(b'broken')
        save(self.ws / 'discussion.json', dict(entries=[
            dict(id='d', kind='reply', reply_to='n', body='![broken](data:' + SECRET, by=SECRET, live=True),
            dict(id='other', kind='check', anchor='p', body=SECRET)]))
        self.assertEqual(self.call(*args, 'discussions', '--reply-to', 'n')['items'],
                         [dict(id='d', kind='reply', reply_to='n', body='[媒体已省略]')])
