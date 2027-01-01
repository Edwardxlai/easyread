import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from easyread.app import prefs
from easyread.library.store import Workspace, write_json_atomic
from easyread.server.server import Handler


class WebCategoriesTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(prefs, 'path', return_value=root / 'prefs.json'))
        stack.enter_context(patch('easyread.server.server.config.load', return_value={'engine': 'none'}))
        stack.enter_context(patch('easyread.server.server.config.is_first_run', return_value=False))
        self.ws = Workspace(root)
        write_json_atomic(self.ws.item_path, {'tags': ['A'], 'category_review': {'state': 'pending'}})
        self.app = SimpleNamespace(
            token='test', lib=Mock(root=root), folder_watch=Mock(), jobs=Mock(),
            location=SimpleNamespace(request=lambda *a: nullcontext(), status='idle', marker=Mock()))
        self.app.lib.ws.return_value = self.ws
        self.app.lib.list.return_value = []
        self.app.folder_watch.projects.return_value = []
        self.item_path = '/api/p/paper/item'

    def request(self, path, body=None):
        req = Handler.__new__(Handler)
        req.app, req.path = self.app, path
        req.headers = {'X-Token': 'test'}
        req._body = lambda: json.dumps(body).encode()
        responses = []
        req._json = lambda code, result: responses.append((code, result))
        if body is None:
            req._get()
        else:
            req.do_POST()
        return responses[0]

    def revision(self):
        return self.request('/api/library')[1]['library_revision']

    def test_empty_categories_change_poll_revision_and_stale_sidebar_cannot_overwrite_them(self):
        first = self.revision()
        self.assertEqual(self.request('/api/prefs', {'reader': {'theme': 'dark'}})[0], 200)
        self.assertEqual(self.revision(), first)
        moves = [{'from': 'Old', 'to': 'A'}]
        prefs.save({'library': {'cats': ['A', 'Empty'], 'category_moves': moves}})
        current = self.request('/api/library')[1]
        self.assertNotEqual(current['library_revision'], first)
        self.assertEqual(current['library']['cats'], ['A', 'Empty'])
        self.assertEqual(current['library']['category_moves'], moves)
        for condition in [{}, {'if_library_revision': first}]:
            self.assertEqual(self.request('/api/prefs', dict(condition, library={'cats': ['A']})),
                             (409, {'error': 'VERSION_CONFLICT'}))
        rev = current['library_revision']
        for bad in ({'category_moves': []}, {'unknown_key': []}):
            self.assertEqual(self.request('/api/prefs', {'if_library_revision': rev, 'library': bad})[0], 400)
        code, saved = self.request('/api/prefs', {'if_library_revision': rev, 'library': {'pinned': ['c:Empty']}})
        self.assertEqual(code, 200)
        self.assertEqual(saved['library_revision'], self.revision())
        self.assertNotEqual(saved['library_revision'], rev)
        self.assertEqual(prefs.load(), {'reader': {'theme': 'dark'}, 'library': {
            'cats': ['A', 'Empty'], 'category_moves': moves, 'pinned': ['c:Empty']}})

    def test_old_item_request_or_stale_destination_does_not_trigger_translation(self):
        rev = self.revision()
        prefs.save({'library': {'cats': ['New']}})
        before = self.ws.item_path.read_bytes()
        for condition in [{}, {'if_tags': ['A'], 'if_library_revision': rev}]:
            self.assertEqual(self.request(self.item_path, dict(condition, tags=['Old'])),
                             (409, {'error': 'VERSION_CONFLICT'}))
        self.assertEqual(self.ws.item_path.read_bytes(), before)
        self.app.folder_watch.maybe_translate_joined.assert_not_called()

    def test_tag_comparison_is_inside_item_update_and_uses_the_actual_added_set(self):
        body = {'tags': ['A', 'B'], 'if_tags': ['A'], 'if_library_revision': self.revision()}
        update = self.ws.update

        def race(name, fn):
            update('item', lambda item: item.update(tags=['A', 'Added elsewhere'], starred=True))
            return update(name, fn)

        with patch.object(self.ws, 'update', side_effect=race):
            self.assertEqual(self.request(self.item_path, body), (409, {'error': 'VERSION_CONFLICT'}))
        self.assertEqual(self.ws.load('item')['tags'], ['A', 'Added elsewhere'])
        joined = self.app.folder_watch.maybe_translate_joined
        joined.assert_not_called()
        body.update(if_tags=['A', 'Added elsewhere'], tags=['A', 'Added elsewhere', 'B'])
        code, saved = self.request(self.item_path, body)
        self.assertEqual(code, 200)
        self.assertTrue(saved['starred'])
        self.assertEqual(saved['category_review'], {'state': 'pending'})
        self.assertNotIn('if_tags', saved)
        self.assertEqual(self.request(self.item_path, {'add_category': 'B'})[0], 200)
        self.assertEqual(self.request(self.item_path, {'starred': False})[0], 200)
        joined.assert_called_once_with(self.ws, {'B'})

    def test_sidebar_fold_in_another_window_keeps_tag_writes_valid(self):
        prefs.save({'library': {'cats': ['A', 'B', 'Other']}})
        side = self.request('/api/library')[1]
        body = {'if_category_revision': side['category_revision'], 'if_tags': ['A'], 'tags': ['B']}
        code, folded = self.request('/api/prefs', {
            'if_library_revision': side['library_revision'], 'library': {'expanded': ['Other']}})
        self.assertEqual(code, 200)
        self.assertNotEqual(folded['library_revision'], side['library_revision'])
        self.assertEqual(folded['category_revision'], body['if_category_revision'])
        self.assertEqual(self.request(self.item_path, body)[0], 200)
        self.assertEqual(self.request(self.item_path, body)[0], 409)  # The paper's own tags changed.
        prefs.save({'library': {'cats': ['A', 'Other']}})
        self.assertEqual(self.request(self.item_path, dict(body, if_tags=['B']))[0], 409)
        self.assertEqual(self.ws.load('item')['tags'], ['B'])
        self.assertEqual(prefs.load()['library']['expanded'], ['Other'])

    def test_concurrent_sidebar_edits_share_one_revision_and_keep_unrelated_preferences(self):
        rev = self.revision()
        writes = [{'if_library_revision': rev, 'library': {'cats': [name]}} for name in ('A', 'B')]
        writes.append({'reader': {'theme': 'dark'}})
        with ThreadPoolExecutor(3) as pool:
            results = list(pool.map(lambda body: self.request('/api/prefs', body)[0], writes))
        self.assertCountEqual(results[:2], [200, 409])
        self.assertEqual(results[2], 200)
        self.assertEqual(prefs.load(), {'library': writes[results.index(200)]['library'], 'reader': {'theme': 'dark'}})

    def test_save_does_not_overwrite_corrupt_preferences(self):
        for text in ['null', '{"library":{"cats":[],"cats":["A"]}}', '{"library": []}', '{"reader":NaN}']:
            prefs.path().write_text(text, encoding='utf-8')
            with self.assertRaises(ValueError):
                prefs.save({'reader': {'theme': 'dark'}})
            self.assertEqual(prefs.path().read_text(encoding='utf-8'), text)
