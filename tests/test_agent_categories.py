"""Agent category authorization, admission and one-shot submissions."""
from unittest.mock import patch

from easyread.app import agent_batch, agent_categories
from easyread.library.category_catalog import library_key
from tests.test_agent_cli import PID, SECRET, URL, Sandbox, compact, save, snapshot

REV = 'a' * 64
SUBMIT = ('category-batch', '--private', '--submit', '--if-revision', REV)
DRY = ('category-batch', '--private', '--dry-run')
QUERY = ('categories', '--private')


class CategoryCommands(Sandbox):
    def setUp(self):
        super().setUp()
        self.seed()
        self.admission = dict(agent_categories=1, library=library_key(self.lib), library_status='idle', token=SECRET)
        self.plan = dict(v=1, create=['对齐'], items=[dict(id=pid, membership_revision=REV, add=['对齐'])
                                                    for pid in (PID, 'b' * 12, 'c' * 12)])
        self.raw = compact(self.plan).encode()
        self.exchange = self.start(patch.object(agent_batch, 'exchange'))

    def test_help_and_authorization_precede_input_and_network(self):
        caps = self.call('--help')['capabilities']
        self.assertEqual(caps['category_reads'], ['tree', 'paper', 'members', 'uncategorized'])
        self.assertEqual(caps['category_actions'], ['create', 'add', 'remove', 'rename', 'reparent', 'delete-empty'])
        for op in ('categories', 'category-batch'):
            self.assertIn('--private', self.call(op, '-h')['operations'][op])
        for args in [('categories', '--members', SECRET), ('category-batch', '--dry-run'),
                     ('category-batch', '--submit', '--if-revision', REV)]:
            self.call(*args, stdin=b'not JSON', error='PRIVATE_SCOPE_REQUIRED')
        self.exchange.assert_not_called()

    def test_invalid_selectors_and_plans_are_local_errors(self):
        save(self.info, dict(url=URL))
        for args in [(), ('--tree', '--uncategorized'), ('--paper', PID, '--path', SECRET),
                     ('--tree', '--include-children'), ('--paper', 'bad'), ('--tree', '--offset', '1'),
                     ('--members', 'A', '--limit', '101'), ('--tree', '--limit', '1', '--limit=2'),
                     ('--tree', '--private'), ('--tree', '--if-revision', 'bad')]:
            self.call(*QUERY, *args, error='INVALID_INPUT')
        for args in [('--submit',), ('--submit', '--if-revision', 'bad'), ('--dry-run', '--submit'),
                     ('--dry-run', '--if-revision', REV)]:
            self.call('category-batch', '--private', *args, stdin=self.raw, error='INVALID_INPUT')
        for raw in [b'\xff', b'{}', self.raw.replace(b'"v":1', b'"v":1,"v":1'),
                    self.raw.replace(b'"add":', b'"other":1,"add":'), b' ' * agent_batch.MAX_BYTES + self.raw]:
            self.call(*DRY, stdin=raw, error='INVALID_INPUT')
        self.exchange.assert_not_called()

    def test_missing_wrong_old_or_moving_server_never_receives_private_body(self):
        for op in [(*QUERY, '--tree'), DRY, SUBMIT]:
            self.call(*op, stdin=self.raw, error='SERVER_UNAVAILABLE')
        for url in ['http://localhost:8765', 'https://127.0.0.1:8765', URL + '/other']:
            save(self.info, dict(url=url))
            self.call(*DRY, stdin=self.raw, error='SERVER_UNAVAILABLE')
        self.exchange.assert_not_called()
        save(self.info, dict(url=URL))
        before = snapshot(self.home)
        for response in [(404, dict(error=SECRET)), (302, self.admission), (200, dict(token=SECRET)),
                         (200, dict(self.admission, agent_categories=True)), (200, dict(self.admission, token='bad\n')),
                         (200, dict(self.admission, library=library_key(self.home))),
                         (200, dict(self.admission, library_status='moving')),
                         (200, dict(self.admission, library_status='restart_required'))]:
            self.exchange.reset_mock()
            self.exchange.return_value = response
            self.call(*SUBMIT, stdin=self.raw, error='SERVER_UNAVAILABLE')
            self.exchange.assert_called_once_with(URL, agent_categories.ROUTE)
        self.assertEqual(snapshot(self.home), before)

    def test_incompatible_projection_cannot_expand_a_private_query(self):
        save(self.info, dict(url=URL))
        for row in [dict(path=SECRET), dict(path='A', directory=SECRET)]:
            data = dict(items=[row], revision=REV, next_offset=None)
            self.exchange.side_effect = [(200, self.admission), (200, dict(data=data))]
            self.call(*QUERY, '--tree', '--path', 'A', error='SERVER_UNAVAILABLE')

    def test_submission_preserves_ordered_partial_receipts(self):
        save(self.info, dict(url=URL))
        for code, state in [('OUTCOME_UNKNOWN', 'unknown'), ('VERSION_CONFLICT', 'rejected')]:
            data = dict(code=code, ready=True, revision=REV, create=[dict(path='对齐', state='applied', action='create')],
                        items=[dict(id=PID, state='applied', add=['对齐'], remove=[], membership_revision=REV),
                               dict(id='b' * 12, state=state), dict(id='c' * 12, state='not_submitted')])
            self.exchange.side_effect = [(200, self.admission), (200, dict(data=data))]
            error = self.call(*SUBMIT, stdin=self.raw, error=code)
            self.assertEqual(error['items'], data['items'])
            self.assertEqual(error['create'], data['create'])

    def test_lost_truncated_or_invalid_receipt_is_unknown_for_each_action_without_retry(self):
        save(self.info, dict(url=URL))
        for reply in [TimeoutError(SECRET), (409, dict(code='VERSION_CONFLICT', message=SECRET)),
                      (200, dict(data=dict(ready=True, revision=REV, create=[], items=[]))),
                      (500, dict(code='OUTCOME_UNKNOWN'))]:
            self.exchange.reset_mock()
            self.exchange.side_effect = [(200, self.admission), reply]
            error = self.call(*SUBMIT, stdin=self.raw, error='OUTCOME_UNKNOWN')
            self.assertEqual(error['create'], [dict(path='对齐', state='unknown')])
            self.assertEqual(error['items'], [dict(id=r['id'], state='unknown') for r in self.plan['items']])
            self.assertEqual(self.exchange.call_count, 2)
        self.exchange.side_effect = [(200, self.admission), ConnectionResetError(SECRET)]
        plan = dict(v=1, action='rename', path='A', target='B')
        result = self.call(*SUBMIT, stdin=compact(plan).encode(), error='OUTCOME_UNKNOWN')
        self.assertEqual(result['structure'], dict(path='A', target='B', state='unknown'))
        self.assertEqual(result['items'], [])
