"""Category domain regression tests using ordinary EasyRead workspaces and folder rules."""
from types import SimpleNamespace
from unittest.mock import Mock, patch

from easyread.app import prefs
from easyread.app.agent_protocol import Failure
from easyread.bulk.folder_watch import FolderWatch
from easyread.library import categories, category_structure, store
from easyread.library.library import Library
from tests.test_agent_cli import PID, SECRET, Sandbox, compact, save, snapshot

B, C = 'b' * 12, 'c' * 12


class CategoryPlans(Sandbox):
    def setUp(self):
        super().setUp()
        self.app = SimpleNamespace(lib=Library(self.lib), jobs=Mock())
        self.app.folder_watch = FolderWatch(self.app)
        self.seed()
        self.put(PID, ['A', 'A/d', 'B/d', SECRET])
        self.put(B, ['A/d'])
        self.put(C, [])
        prefs.save({'library': {'cats': ['Empty']}})

    def put(self, pid, tags, source='pdf'):
        save(self.lib / pid / 'paper.json', {'meta': {'title_en': pid, 'source_type': source}})
        save(self.lib / pid / 'item.json', dict(tags=tags, category_review={'original': True}))

    def query(self, mode, **kwargs):
        request = dict(mode=mode, limit=100, offset=0, if_revision=None)
        if mode == 'members':
            request['include_children'] = False
        request.update(kwargs)
        return categories.execute(self.app, request)

    def item(self, pid, **actions):
        rev = self.query('paper', id=pid)['membership_revision']
        return dict(id=pid, membership_revision=rev, **actions)

    def run_plan(self, plan, revision=None):
        mode = 'submit' if revision else 'dry-run'
        return categories.execute(self.app, dict(mode=mode, if_revision=revision, plan=dict(v=1, **plan)))

    def apply(self, plan):
        report = self.run_plan(plan)
        self.assertTrue(report['revision'], report)
        return self.run_plan(plan, report['revision'])

    def conflict(self, callback, *args, **kwargs):
        with self.assertRaises(Failure) as caught:
            callback(*args, **kwargs)
        self.assertEqual(caught.exception.error['code'], 'VERSION_CONFLICT')

    def test_scoped_counts_and_selection_revision(self):
        self.put('legacy', ['A/d'])
        self.put('e' * 12, ['A', 'Deep/Old/Path'], 'web')
        self.put('f' * 12, [None])
        save(self.lib / ('d' * 12) / 'paper.json', {'meta': {}})
        before = snapshot(self.home)
        result = self.query('tree', path='A/d')
        a, d = result['items']
        self.assertEqual((a['direct_count'], a['subtree_count'], a['pdf_count'], a['other_count']), (2, 4, 2, 2))
        self.assertEqual(d['path'], 'A/d')
        self.assertNotIn(SECRET, compact(result))
        self.assertFalse(self.query('tree', path='Deep/Old/Path')['items'][-1]['writable'])
        direct = self.query('members', path='A')['items']
        self.assertEqual([r['paths'] for r in direct], [['A']])
        uncategorized = self.query('uncategorized')
        self.assertEqual([r['id'] for r in uncategorized['items']], [C])
        self.assertEqual(uncategorized['skipped'], dict(UNSUPPORTED_ID=1, UNSUPPORTED_SOURCE=1, UNREADABLE_RECORD=2))
        page = self.query('members', path='A', include_children=True, limit=1)
        self.assertNotIn(SECRET, compact(page))
        self.assertEqual(page['next_offset'], 1)
        self.assertEqual(snapshot(self.home), before)
        self.put(B, ['B/d'])
        self.conflict(self.query, 'members', path='A', include_children=True, offset=1, if_revision=page['revision'])

    def test_exact_move_and_view_visibility_preserve_other_fields(self):
        plan = dict(items=[self.item(PID, remove=['A'], add=['B/d']), self.item(B, add=['A'])])
        before = snapshot(self.home)
        report = self.run_plan(plan)
        self.assertEqual(snapshot(self.home), before)
        self.assertNotIn(SECRET, compact(report))
        remove, add = report['items']
        self.assertEqual(remove['add'], [])
        self.assertTrue(remove['views'][0]['visible_after'])
        self.assertFalse(add['views'][0]['direct_before'])
        self.assertTrue(add['views'][0]['visible_before'])
        ws = self.app.lib.ws(PID)
        ws.patch_item({'starred': True, 'last_opened': 'today'})
        receipts = self.run_plan(plan, report['revision'])['items']
        self.assertEqual([r['state'] for r in receipts], ['applied', 'applied'])
        self.assertEqual(receipts[0]['add'], [])
        item = ws.load('item')
        self.assertEqual(item['tags'], ['A/d', 'B/d', SECRET])
        self.assertTrue(item['starred'] and item['category_review']['original'])
        self.assertEqual(item['last_opened'], 'today')
        self.assertEqual(self.query('paper', id=B)['items'], ['A/d', 'A'])
        self.assertFalse(self.run_plan(dict(items=[self.item(C, remove=['A'], add=['Empty'])]))['ready'])
        self.assertIsNone(self.run_plan(dict(items=[self.item(B, add=['A'])]))['revision'])

    def test_rules_and_stale_plan_block_entire_batch(self):
        plan = dict(create=['New'], items=[self.item(C, add=['A/d'])])
        old = self.run_plan(plan)['revision']
        self.app.folder_watch.configure_project('', True, category='A', auto_translate=True)
        self.conflict(self.run_plan, plan, old)
        report = self.run_plan(plan)
        self.assertFalse(report['ready'])
        self.assertEqual(report['items'][0]['reason'], 'AUTO_TRANSLATE')
        self.assertTrue(self.query('tree', path='A/d')['items'][1]['auto_translate'])
        self.assertIsNone(report['revision'])
        self.app.jobs.enqueue.assert_not_called()
        self.assertEqual(prefs.load()['library']['cats'], ['Empty'])
        folder = self.home / SECRET
        (folder / 'sub').mkdir(parents=True)
        self.app.folder_watch.configure_project(folder, True, category='A')
        self.assertEqual(self.run_plan(dict(items=[self.item(B, remove=['A/d'])]))['items'][0]['reason'], 'LINKED_FOLDER')
        tree = self.query('tree', path='A/sub')
        self.assertNotIn(SECRET, compact(tree))
        self.assertTrue(tree['items'][1]['exists'] and tree['items'][1]['linked'])
        self.assertFalse(tree['items'][1]['writable'])
        self.app.folder_watch.path.write_bytes(b'{')
        with self.assertRaises(Failure):
            self.run_plan(plan)

    def test_new_parent_order_keep_derived_and_reject_wrong_revisions(self):
        self.assertFalse(self.run_plan(dict(create=['New/Sub', 'New']))['ready'])
        self.apply(dict(create=['New', 'New/Sub']))
        self.assertTrue(self.query('tree', path='New/Sub')['items'][1]['registered'])
        plan = dict(items=[self.item(PID, remove=['B/d'])])
        self.assertEqual(self.run_plan(plan)['disappearing'], ['B', 'B/d'])
        plan['create'] = ['B/d']
        report = self.run_plan(plan)
        self.assertEqual(report['disappearing'], [])
        self.assertEqual(report['create'][0]['action'], 'register')
        self.conflict(self.run_plan, plan, self.query('paper', id=PID)['revision'])
        self.apply(plan)
        self.assertTrue(self.query('tree', path='B/d')['items'][1]['exists'])
        plan = dict(create=['Blank'], items=[self.item(C, add=['A'])])
        old = self.run_plan(plan)['revision']
        self.put(C, ['manual'])
        self.conflict(self.run_plan, plan, old)
        self.assertFalse(self.run_plan(plan)['ready'])
        self.assertNotIn('Blank', prefs.load()['library']['cats'])

    def test_interrupt_after_write_keeps_known_results_and_stops(self):
        plan = dict(create=['New'], items=[self.item(pid, add=['New']) for pid in (PID, B, C)])
        write = store.write_json_atomic

        def interrupted(path, data):
            write(path, data)
            if path.parent.name == B:
                raise OSError(SECRET)

        with patch.object(store, 'write_json_atomic', interrupted):
            result = self.apply(plan)
        self.assertEqual(result['code'], 'OUTCOME_UNKNOWN')
        self.assertEqual([r['state'] for r in result['items']], ['applied', 'unknown', 'not_submitted'])
        self.assertNotIn('add', result['items'][1])
        self.assertEqual([r['id'] for r in self.query('members', path='New')['items']], [PID, B])

    def test_malformed_actions_and_paths(self):
        item = self.item(C, add=['A'])
        for plan in [dict(items=[item, item]), dict(items=[dict(item, remove=['A'])]),
                     dict(items=[dict(item, add=['A', 'A'])]), dict(create=['A'] * 2),
                     dict(create=['A', 'B'], extra=[]), dict(create=[str(i) for i in range(21)])]:
            with self.assertRaises(Failure):
                self.run_plan(plan)
        for name in ['/', 'A//X', 'A/ X', 'A\tX', 'A/B/C', 'all', 'A/*', '😀' * 16, '\ud800']:
            with self.assertRaises(Failure):
                self.run_plan(dict(create=[name]))
        self.assertTrue(self.run_plan(dict(create=['😀' * 15]))['ready'])

    def test_structure_recovery_is_idempotent_and_syncs_sidebar(self):
        prefs.save({'library': dict(cats=['A', 'A/d', 'Empty'], pinned=['c:A/d', 'starred'],
                                    hidden=['c:A'], collapsed=['A/d'], expanded=['A'])})
        plan = dict(action='rename', path='A', target='Z')
        with patch.object(prefs, 'save', side_effect=OSError):
            report = self.apply(plan)
        self.assertEqual(report['structure']['state'], 'unknown')
        self.assertTrue(category_structure.pending(self.app))
        self.assertIn('Z/d', self.query('paper', id=B)['items'])
        self.app.lib.ws(B).patch_item({'starred': True})
        category_structure.recover(self.app)
        category_structure.recover(self.app)
        self.assertFalse(category_structure.pending(self.app))
        side = prefs.load()['library']
        self.assertEqual(side, dict(cats=['Z', 'Z/d', 'Empty'], pinned=['c:Z/d', 'starred'], hidden=['c:Z'],
                                    collapsed=['Z/d'], expanded=['Z'], category_moves=[{'from': 'A', 'to': 'Z'}]))
        self.assertTrue(self.app.lib.ws(B).load('item')['starred'])
        self.apply(dict(action='reparent', path='Z/d', target='d'))
        self.assertEqual(self.query('paper', id=PID)['items'], ['Z', 'd', 'B/d', SECRET])
        self.apply(dict(action='delete-empty', path='Empty'))
        self.assertFalse(self.query('tree', path='Empty')['items'][0]['exists'])

    def test_recovery_stops_if_another_writer_changed_the_confirmed_scope(self):
        plan = dict(action='rename', path='A', target='Z')
        with patch.object(prefs, 'save', side_effect=OSError):
            self.apply(plan)
        self.put(B, ['manual'])
        before = snapshot(self.home)
        category_structure.recover(self.app)
        self.assertEqual(snapshot(self.home), before)
        self.assertTrue(category_structure.pending(self.app))
        self.assertEqual(self.query('paper', id=B)['items'], ['manual'])
        with self.assertRaises(Failure) as err:
            self.run_plan(dict(create=['Next']))
        self.assertEqual(err.exception.error['code'], 'BUSY')

    def test_structure_scope_guards(self):
        for plan in [dict(action='delete-empty', path='A'), dict(action='rename', path='A', target='B'),
                     dict(action='reparent', path='A', target='B/A'), dict(action='reparent', path='A', target='A/A')]:
            self.assertFalse(self.run_plan(plan)['ready'])
        plan = dict(action='rename', path='A', target='Z')
        self.put('legacy', ['A/d'])
        self.assertFalse(self.run_plan(plan)['ready'])
        self.put('legacy', [])
        self.assertTrue(self.run_plan(plan)['ready'])
        self.put(C, [None])
        self.assertFalse(self.run_plan(plan)['ready'])

    def test_managed_project_rule_blocks_structure_and_deep_auto_translate_inherits(self):
        self.app.folder_watch._save({
            'project:category:Empty': {'project': 'p1', 'path': '', 'category': 'Empty', 'auto_translate': False},
            'project:category:A/d': {'project': 'p2', 'path': '', 'category': 'A/d', 'auto_translate': True},
        })
        self.put('e' * 12, ['A/d/sub'], 'web')
        for plan in [dict(action='delete-empty', path='Empty'), dict(action='rename', path='Empty', target='Renamed')]:
            report = self.run_plan(plan)
            self.assertFalse(report['ready'])
            self.assertEqual(report['structure']['reason'], 'MANAGED_CATEGORY')
        tree = self.query('tree', path='A/d/sub')['items']
        self.assertTrue(tree[-1]['auto_translate'])
        self.assertFalse(tree[-1]['writable'])
