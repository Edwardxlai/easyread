"""Conditional discussion appends using real, isolated Workspace updates."""
import io
from unittest.mock import patch

from easyread.library import store
from tests.test_agent_cli import PID, SECRET, TITLE, URL, Sandbox, compact, race, save, snapshot


class Guarded(Sandbox):
    def setUp(self):
        super().setUp()
        self.paper['blocks'].append(dict(id='q', type='para', page=2, en='next'))
        self.seed()
        self.workspace = store.Workspace(self.ws)
        self.path = self.workspace.discussion_path
        self.question = dict(id='n', kind='question', anchor='p', body='Why?')
        self.workspace.apply_reader_ops([dict(op='note', note=self.question)])
        self.old = self.workspace.load('discussion')['entries']

    def guard(self, *args):
        return self.call('read', PID, '--consistent', *args)['guard']

    def send(self, action, item, *, private=True, error=None):
        opts = ['--private'] if private else []
        return self.call('discuss', PID, '--action', action, *opts, stdin=compact(item).encode(), error=error)

    def answer(self):
        return dict(note_id='n', body='evidence', guards=[
            self.guard('--part', 'questions', '--private', '--note-id', 'n'), self.guard('--anchor', 'p')])

    def assert_only_append(self, before, expected):
        after = snapshot(self.ws)
        self.assertEqual({p: v for p, v in after.items() if p != self.path},
                         {p: v for p, v in before.items() if p != self.path})
        entries = self.workspace.load('discussion')['entries']
        self.assertEqual(entries[:-1], self.old)
        new = entries[-1]
        self.assertTrue(new.pop('id'))
        self.assertTrue(new.pop('at'))
        self.assertEqual(new, expected)


class Answers(Guarded):
    def test_progress_and_unrelated_operations_do_not_invalidate_reply(self):
        item = self.answer()
        self.workspace.apply_reader_ops([dict(op='progress', block='q'), dict(op='note', note=dict(self.question, id='n2'))])
        before = snapshot(self.ws)
        self.assertEqual(self.send('reply', item), dict(id=PID, added=True, action='reply'))
        self.assert_only_append(before, dict(kind='reply', reply_to='n', body='evidence'))
        after = snapshot(self.ws)
        self.assertEqual(self.send('reply', item), dict(id=PID, added=False, action='reply', reason='already_present'))
        self.assertEqual(snapshot(self.ws), after)

    def test_stale_target_or_evidence_aborts_inside_merge(self):
        item = self.answer()
        for patch_note in [dict(body='new'), dict(anchor='q'), dict(anchor='lost'), dict(kind='note'), dict(deleted=True)]:
            save(self.workspace.reader_path, {'notes': {'n': dict(self.question, **patch_note)}})
            before = snapshot(self.ws)
            self.send('reply', item, error='VERSION_CONFLICT')
            self.assertEqual(snapshot(self.ws), before)
        save(self.workspace.reader_path, {'notes': {}})
        self.send('reply', item, error='VERSION_CONFLICT')
        save(self.workspace.reader_path, {'notes': {'n': self.question}})
        before = snapshot(self.ws)
        with patch.object(self.agent, 'verified_server', side_effect=lambda root: save(
                self.workspace.paper_path, dict(self.paper, blocks=[dict(self.paper['blocks'][0], en='Ho')]))):
            self.send('reply', item, error='VERSION_CONFLICT')
        self.assertEqual(snapshot(self.ws)[self.path], before[self.path])

    def test_racing_answers_leave_exactly_one_reply(self):
        item = self.answer()
        before = snapshot(self.ws)
        results = race([store.Workspace(self.ws), store.Workspace(self.ws)],
                       lambda ws: self.agent.discuss(ws, item, action='reply'))
        self.assertCountEqual(results, [dict(id=PID, action='reply', added=True),
                                       dict(id=PID, action='reply', added=False, reason='already_present')])
        self.assert_only_append(before, dict(kind='reply', reply_to='n', body='evidence'))

    def test_live_or_historical_answer_is_never_updated_but_lost_target_wins(self):
        item = self.answer()
        for kind in ('reply', 'qa'):
            save(self.path, {'entries': [*self.old, dict(id='d', kind=kind, live=True, reply_to='n', body=SECRET)]})
            before = snapshot(self.ws)
            self.assertEqual(self.send('reply', item)['reason'], 'already_present')
            self.assertEqual(snapshot(self.ws), before)
        self.workspace.apply_reader_ops([dict(op='note_del', id='n')])
        before = snapshot(self.ws)
        self.send('reply', item, error='VERSION_CONFLICT')
        self.assertEqual(snapshot(self.ws), before)

    def test_preconditions_and_private_scope_before_library_access(self):
        item = self.answer()
        question, block = item['guards']
        with patch.object(self.agent.config, 'load') as config:
            self.send('reply', item, private=False, error='PRIVATE_SCOPE_REQUIRED')
            self.send('summary', dict(body='test', guards=[question, block]), private=False, error='PRIVATE_SCOPE_REQUIRED')
            for invalid in [[], [question], [block], [dict(question, note_id='other'), block],
                            [question, block, block], [question, dict(block, view='source')],
                            [question, dict(block, revision='A' * 64)], [question, dict(block, offset=1)],
                            [question, dict(block, anchor=None)], [question, dict(block, part=[])],
                            [question, block, None], [question] + [dict(block, anchor=str(i)) for i in range(8)]]:
                self.send('reply', dict(item, guards=invalid), error='INVALID_INPUT')
            for extra in ['live', 'id', 'at', 'kind', 'reply_to', 'anchor', 'by', 'title', 'quote', 'delete']:
                self.send('reply', dict(item, **{extra: 'bad'}), error='INVALID_INPUT')
            raw = compact(item).replace('"part":"blocks"', '"part":"blocks","part":"blocks"')
            self.call('discuss', PID, '--private', '--action', 'reply', stdin=raw.encode(), error='INVALID_INPUT')
            config.assert_not_called()
        self.send('reply', dict(item, guards=[question, self.guard('--anchor', 'q')]), error='INVALID_INPUT')

    def test_unanchored_question_requires_whole_paper(self):
        self.question.pop('anchor')
        self.workspace.apply_reader_ops([dict(op='note', note=self.question)])
        item = self.answer()
        self.send('reply', item, error='INVALID_INPUT')
        item['guards'][1] = self.guard()
        self.assertTrue(self.send('reply', item)['added'])

    def test_busy_wrong_library_lock_and_unknown_outcome(self):
        item = self.answer()
        for state in ('queued', 'running', 'confirm'):
            save(self.ws / 'job.json', dict(state=state, type='translate'))
            before = snapshot(self.ws)
            self.send('reply', item, error='BUSY')
            self.assertEqual(snapshot(self.ws), before)
        save(self.ws / 'job.json', {})
        save(self.info, {'url': URL})
        before = snapshot(self.ws)
        location = dict(path=str(self.home), library_status='idle', moving=False)
        self.http.side_effect = [io.BytesIO(compact(location).encode())]
        self.send('reply', item, error='OUTCOME_UNKNOWN')
        self.http.assert_called_once_with(URL + '/api/library/location', timeout=5)
        self.assertEqual(snapshot(self.ws), before)
        self.info.unlink()
        with patch.object(store, 'dir_lock', side_effect=TimeoutError(SECRET)):
            self.send('reply', item, error='BUSY')
        self.assertEqual(snapshot(self.ws), before)
        write = store.write_json_atomic

        def disconnect(path, data):
            write(path, data)
            raise ConnectionResetError(SECRET)

        with patch.object(store, 'write_json_atomic', side_effect=disconnect) as save_once:
            self.send('reply', item, error='OUTCOME_UNKNOWN')
            data = self.call('read', PID, '--part', 'questions', '--note-id', 'n', '--private')
            self.assertTrue(data['items'][0]['answered'])
            save_once.assert_called_once()
        self.assert_only_append(before, dict(kind='reply', reply_to='n', body='evidence'))

    def test_unanchored_translator_check_survives_legacy_and_guarded_appends(self):
        from easyread.translate import sentence_repair
        save(self.path, {'entries': []})
        sentence_repair._review(self.workspace, 3, 'boundary', self.paper['blocks'])
        prior = self.workspace.load('discussion')['entries']
        check = prior[-1]
        self.assertIsNone(check['anchor'])
        self.assertEqual(check['kind'], 'check')
        self.assertTrue(self.call('discuss', PID, stdin=b'{"body":"summary"}')['added'])
        self.assertTrue(self.send('reply', self.answer())['added'])
        entries = self.workspace.load('discussion')['entries']
        self.assertEqual(entries[:-2], prior)
        self.assertEqual([e['kind'] for e in entries[-2:]], ['insight', 'reply'])
        projected = self.call('read', PID, '--part', 'discussions', '--private')['items']
        self.assertEqual(projected[0], {k: check[k] for k in ('id', 'kind', 'anchor', 'title', 'body')})

    def test_invalid_utf8_in_saved_question_is_known_to_prevent_append(self):
        item = self.answer()
        self.workspace.reader_path.write_bytes(
            b'{"notes":{"n":{"id":"n","kind":"question","anchor":"p","body":"\\ud800"}}}')
        before = snapshot(self.ws)
        self.send('reply', item, error='UNSUPPORTED_DATA')
        self.assertEqual(snapshot(self.ws), before)

    def test_corrupt_discussion_is_not_normalized_by_an_append(self):
        item = dict(body='public', guards=[self.guard()])
        for raw in [b'{"entries":[{"id":"d","body":"lost"}],"entries":[]}',
                    b'{"entries":[{"id":"d","body":"first","body":"last"}]}',
                    b'{"entries":[{"id":"d","body":"valid","internal":NaN}]}',
                    b'{"entries":[{"id":"d","body":[] }]}',
                    b'{"entries":[{"id":"d","body":"x","reply_to":{}}]}']:
            self.path.write_bytes(raw)
            before = snapshot(self.ws)
            self.send('summary', item, private=False, error='UNSUPPORTED_DATA')
            self.assertEqual(snapshot(self.ws), before)

    def test_summary_requires_all_supplied_evidence_and_correct_coverage(self):
        block = self.guard('--anchor', 'p')
        item = dict(body='summary', guards=[block])
        self.send('summary', item, private=False, error='INVALID_INPUT')
        self.send('summary', dict(item, anchor='q'), private=False, error='INVALID_INPUT')
        note = self.guard('--part', 'paper-note', '--private')
        dependent = dict(item, guards=[self.guard(), note])
        self.workspace.apply_reader_ops([dict(op='paper_note', body=SECRET)])
        before = snapshot(self.ws)
        self.send('summary', dependent, error='VERSION_CONFLICT')
        self.assertEqual(snapshot(self.ws), before)
        self.assertEqual(self.send('summary', dict(item, anchor='p'), private=False),
                         dict(id=PID, added=True, action='summary'))
        self.assert_only_append(before, dict(kind='insight', title=TITLE, body='summary', anchor='p'))
        self.assertEqual(self.send('summary', dependent)['reason'], 'already_present')


class Suggestions(Guarded):
    def setUp(self):
        super().setUp()
        self.paper['blocks'].extend([
            dict(id='f', type='figure', caption_en='Caption', image_zh='图'),
            dict(id='t', type='table', caption_en='Table', rows=[['a']]),
            dict(id='l', type='list', items=[{'zh': '甲'}, {'en': 'b'}])])
        save(self.workspace.paper_path, self.paper)
        self.workspace.apply_reader_ops([dict(op='edit', block='f#image', zh='图像')])

    def suggest(self, anchor, key):
        guard = self.guard('--anchor', anchor, '--view', 'effective', '--private')
        return dict(anchor=anchor, key=key, body='建议译为图形，依据为原文用词，语境待核对。', guards=[guard])

    def test_append_only_preserves_prior_advice_and_history(self):
        item = self.suggest('f', 'f#image')
        title = 'AI 译文建议 · f#image'
        self.old.extend([dict(id='prior', kind='check', title=title, anchor='f', body=SECRET),
                         dict(id='other', kind='check', title=title, anchor='p', body=item['body'])])
        save(self.path, {'entries': self.old})
        before = snapshot(self.ws)
        with patch.object(store.Workspace, 'apply_reader_ops') as ops, \
                patch.object(self.cli.paperdata, 'merge_blocks') as merge, \
                patch.object(self.cli.paperdata, 'set_block_text') as edit:
            self.assertEqual(self.send('suggest', item), dict(id=PID, added=True, action='suggest'))
            self.assert_only_append(before, dict(kind='check', title=title, anchor='f', body=item['body']))
            after = snapshot(self.ws)
            self.assertEqual(self.send('suggest', item),
                             dict(id=PID, added=False, action='suggest', reason='already_present'))
            self.assertEqual(snapshot(self.ws), after)
            for forbidden in (ops, merge, edit, self.translate):
                forbidden.assert_not_called()

    def test_key_must_be_an_actual_field_covered_by_effective_guard(self):
        item = self.suggest('l', 'l#1')
        before = snapshot(self.ws)
        self.send('suggest', item, private=False, error='PRIVATE_SCOPE_REQUIRED')
        for key in ['l#2', 'l#01', 'p', 't#caption', 'l#caption']:
            self.send('suggest', dict(item, key=key), error='INVALID_INPUT')
        for guards in [[self.guard()], [self.guard('--anchor', 'l')], self.suggest('t', 't#caption')['guards']]:
            self.send('suggest', dict(item, guards=guards), error='INVALID_INPUT')
        self.assertEqual(snapshot(self.ws), before)
        whole = self.guard('--view', 'effective', '--private')
        self.assertTrue(self.send('suggest', dict(item, guards=[whole]))['added'])

    def test_changed_edit_missing_caption_and_removed_anchor_conflict(self):
        image = self.suggest('f', 'f#image')
        caption = self.suggest('t', 't#caption')
        self.workspace.apply_reader_ops([dict(op='edit', block='f#image', zh='新校订')])
        before = snapshot(self.ws)
        self.send('suggest', image, error='VERSION_CONFLICT')
        self.assertEqual(snapshot(self.ws), before)
        self.paper['blocks'][3].pop('caption_en')
        for blocks in [self.paper['blocks'], self.paper['blocks'][:2]]:
            save(self.workspace.paper_path, dict(self.paper, blocks=blocks))
            before = snapshot(self.ws)
            self.send('suggest', caption, error='VERSION_CONFLICT')
            self.assertEqual(snapshot(self.ws), before)

    def test_new_block_id_cannot_alias_a_list_field_under_an_anchored_guard(self):
        item = self.suggest('l', 'l#0')
        self.paper['blocks'].append(dict(id='l#0', type='para', en='collision'))
        save(self.workspace.paper_path, self.paper)
        before = snapshot(self.ws)
        self.send('suggest', item, error='UNSUPPORTED_DATA')
        self.assertEqual(snapshot(self.ws), before)

    def test_concurrent_identical_suggestions_append_once(self):
        item = self.suggest('t', 't#caption')
        before = snapshot(self.ws)
        results = race([store.Workspace(self.ws), store.Workspace(self.ws)],
                       lambda ws: self.agent.discuss(ws, item, action='suggest'))
        self.assertCountEqual([r['added'] for r in results], [True, False])
        self.assert_only_append(before, dict(kind='check', anchor='t', title='AI 译文建议 · t#caption', body=item['body']))
