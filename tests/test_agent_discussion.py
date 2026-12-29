"""Guarded appends against real, isolated workspaces."""
from unittest.mock import patch

from easyread.library.store import Workspace
from tests.test_agent_cli import PID, SECRET, TITLE, Sandbox, compact, race, save, snapshot


class GuardedDiscussion(Sandbox):
    def setUp(self):
        super().setUp()
        self.seed()
        self.workspace = Workspace(self.ws)
        self.question = dict(id='n', kind='question', anchor='p', body='Why?')
        self.workspace.apply_reader_ops([dict(op='note', note=self.question)])
        self.old = [dict(id='manual', kind='check', anchor=None, body=SECRET)]
        save(self.workspace.discussion_path, dict(entries=self.old))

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
        path = self.workspace.discussion_path
        self.assertEqual({p: v for p, v in after.items() if p != path},
                         {p: v for p, v in before.items() if p != path})
        entries = self.workspace.load('discussion')['entries']
        self.assertEqual(entries[:-1], self.old)
        new = entries[-1]
        new_id = new.pop('id')
        self.assertTrue(new_id)
        self.assertNotIn(new_id, {entry['id'] for entry in self.old})
        self.assertTrue(new.pop('at'))
        self.assertEqual(new, expected)

    def test_reply_requires_private_scope_and_both_sources(self):
        item = self.answer()
        question, block = item['guards']
        with patch.object(self.agent.config, 'load') as config:
            self.send('reply', item, private=False, error='PRIVATE_SCOPE_REQUIRED')
            self.send('summary', dict(body='test', guards=[question, block]), private=False, error='PRIVATE_SCOPE_REQUIRED')
            for guards in ([question], [block], [dict(question, note_id='other'), block]):
                self.send('reply', dict(item, guards=guards), error='INVALID_INPUT')
            config.assert_not_called()

    def test_question_change_while_waiting_for_lock_prevents_reply(self):
        item = self.answer()
        update = Workspace.update

        def edit_then_update(ws, name, merge):
            ws.apply_reader_ops([dict(op='note', note=dict(self.question, body='Changed'))])
            return update(ws, name, merge)

        path = self.workspace.discussion_path
        before = snapshot(self.ws)[path]
        with patch.object(Workspace, 'update', edit_then_update):
            self.send('reply', item, error='VERSION_CONFLICT')
        self.assertEqual(snapshot(self.ws)[path], before)

    def test_concurrent_replies_ignore_progress_but_add_only_once(self):
        item = self.answer()
        self.workspace.apply_reader_ops([dict(op='progress', block='p', ratio=0.5)])
        before = snapshot(self.ws)
        results = race([self.workspace, Workspace(self.ws)],
                       lambda ws: self.agent.discuss(ws, item, action='reply'))
        self.assertCountEqual(results, [dict(id=PID, action='reply', added=True),
                                       dict(id=PID, action='reply', added=False, reason='already_present')])
        self.assert_only_append(before, dict(kind='reply', reply_to='n', body='evidence'))

    def test_summary_checks_every_dependency_and_respects_pending_confirmation(self):
        item = dict(body='summary', guards=[self.guard(), self.guard('--part', 'paper-note', '--private')])
        save(self.ws / 'job.json', dict(state='confirm', type='translate'))
        self.send('summary', item, error='BUSY')
        save(self.ws / 'job.json', {})
        self.workspace.apply_reader_ops([dict(op='paper_note', body='Revised hypothesis')])
        before = snapshot(self.ws)
        self.send('summary', item, error='VERSION_CONFLICT')
        self.assertEqual(snapshot(self.ws), before)
        item['guards'][1] = self.guard('--part', 'paper-note', '--private')
        self.assertTrue(self.send('summary', item)['added'])
        self.assert_only_append(before, dict(kind='insight', title=TITLE, body='summary'))

    def test_suggestion_requires_current_effective_field_and_never_edits_it(self):
        args = ('--anchor', 'p', '--view', 'effective', '--private')
        item = dict(anchor='p', key='p', body='建议', guards=[self.guard(*args)])
        self.send('suggest', dict(item, guards=[self.guard()]), error='INVALID_INPUT')
        self.send('suggest', dict(item, key='p#caption'), error='INVALID_INPUT')
        self.workspace.apply_reader_ops([dict(op='edit', block='p', zh='新校订')])
        before = snapshot(self.ws)
        self.send('suggest', item, error='VERSION_CONFLICT')
        self.assertEqual(snapshot(self.ws), before)
        item['guards'] = [self.guard(*args)]
        self.assertTrue(self.send('suggest', item)['added'])
        self.assert_only_append(before, dict(kind='check', title='AI 译文建议 · p', anchor='p', body='建议'))
        after = snapshot(self.ws)
        self.assertEqual(self.send('suggest', item)['reason'], 'already_present')
        self.assertEqual(snapshot(self.ws), after)
