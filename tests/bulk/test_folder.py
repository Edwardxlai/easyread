import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from easyread.bulk import folder, runner
from easyread.bulk.folder_watch import FolderWatch
from easyread.library.library import Library
from tests.zotero.fake_zotero import pdf_bytes


class FolderTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "论文"
        for rel, text in [("a.pdf", "a"), ("CV/YOLO/b.pdf", "b"), ("CV/c.PDF", "c"), ("CV/notes.txt", ""), (".hidden/d.pdf", "d"), ("NLP/copy-of-a.pdf", "a")]:
            p = self.src / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(pdf_bytes(text) if rel.lower().endswith(".pdf") else b"x")

    def test_folders_become_categories(self):
        snap = folder.read(str(self.src))
        got = {e.pdf.name: e.cats for e in snap.entries}
        self.assertEqual(got, {"a.pdf": ["论文"], "b.pdf": ["论文/CV/YOLO"], "c.PDF": ["论文/CV"], "copy-of-a.pdf": ["论文/NLP"]})
        self.assertEqual(snap.collections, ["论文", "论文/CV", "论文/CV/YOLO", "论文/NLP"])

    def test_missing_folder(self):
        with self.assertRaises(ValueError):
            folder.read(str(self.root / "nope"))

    def test_project_scan_distinguishes_pending_error_and_empty(self):
        app = MagicMock()
        app.lib = Library(self.root / "library")
        with patch("easyread.bulk.folder_watch.config.HOME", self.root):
            watch = FolderWatch(app)
        project = self.root / "Attention"
        project.mkdir()
        source = project / "attention.pdf"
        source.write_bytes(b"%PDF unfinished")
        watch.configure_project(str(project), True)
        key, = watch._roots()

        def state():
            return watch.projects()[0]["scan"]["state"]

        self.assertEqual(state(), "scanning")
        watch._scan(key)
        self.assertEqual(state(), "scanning")
        watch._scan(key)
        self.assertEqual(state(), "error")
        self.assertIn(source.name, watch.projects()[0]["scan"]["message"])
        data = pdf_bytes("Attention")
        existing, _ = app.lib.create_from_pdf(data, source.name)
        source.write_bytes(data)
        watch._scan(key)
        self.assertEqual(state(), "scanning")
        watch._scan(key)
        self.assertEqual(state(), "ready")
        self.assertEqual(watch.projects()[0]["papers"], [existing.id])
        source.unlink()
        watch._scan(key)
        self.assertEqual(state(), "ready")
        self.assertEqual(watch.projects()[0]["papers"], [])

    def test_import_same_pdf_twice_gets_both_categories(self):
        (self.root / "lib").mkdir()
        app = MagicMock()
        app.lib = Library(self.root / "lib")
        saved = {}
        with patch.object(runner.threading, "Thread", lambda target, args, daemon: MagicMock(start=lambda: target(*args))), \
                patch.object(runner.prefs, "load", return_value={}), patch.object(runner.prefs, "save", side_effect=saved.update):
            st = runner.Migration(app).start("folder", str(self.src))
        self.assertEqual((st["state"], st["imported"], st["existing"]), ("done", 3, 1))
        tags = sorted(sorted(ws.load("item")["tags"]) for ws in app.lib.all())
        self.assertIn(["论文", "论文/NLP"], tags)  # 两个文件夹里是同一个 PDF：一篇论文，两个分类
        self.assertEqual(saved["library"]["cats"], ["论文", "论文/CV", "论文/CV/YOLO", "论文/NLP"])

    def test_folder_auto_translate_works_without_local_path_and_on_join(self):
        app = MagicMock()
        app.lib = Library(self.root / "lib2")
        with patch("easyread.bulk.folder_watch.config.HOME", self.root), \
                patch("easyread.bulk.folder_watch.config.load", return_value={"engine": "codex"}):
            watch = FolderWatch(app)
            watch.configure_project("", False, auto_translate=True, category="精读")
            self.assertEqual(len(watch.projects()), 1)
            self.assertEqual(watch.projects()[0]["path"], "")
            self.assertTrue(watch.projects()[0]["auto_translate"])
            ws, _ = app.lib.create_from_pdf(pdf_bytes("hello"), "hello.pdf")
            self.assertTrue(watch.maybe_translate_joined(ws, {"精读"}))
            app.jobs.enqueue.assert_called_once_with(ws, translate_after=True, scope=None)
            watch.configure_project("", False, auto_translate=False, category="精读")
            self.assertEqual(watch.projects(), [])

    def test_linked_folder_syncs_first_level_subfolders_and_cascades_rename(self):
        app = MagicMock()
        app.lib = Library(self.root / "lib3")
        with patch("easyread.bulk.folder_watch.config.HOME", self.root), \
                patch("easyread.bulk.folder_watch.config.load", return_value={"engine": "codex"}):
            watch = FolderWatch(app)
            weekly = self.root / "Weekly"
            (weekly / "2026-10").mkdir(parents=True)
            (weekly / "2026-11" / "extra").mkdir(parents=True)
            (weekly / "2026-12").mkdir(parents=True)
            (weekly / "root.pdf").write_bytes(pdf_bytes("root"))
            (weekly / "2026-10" / "oct.pdf").write_bytes(pdf_bytes("oct"))
            (weekly / "2026-11" / "extra" / "nov.pdf").write_bytes(pdf_bytes("nov"))

            watch.configure_project(str(weekly), True, auto_translate=True, category="Weekly Papers")
            self.assertEqual(
                watch.projects()[0]["subcategories"],
                ["Weekly Papers/2026-10", "Weekly Papers/2026-11", "Weekly Papers/2026-12"],
            )
            self.assertTrue(watch.should_auto_translate(["Weekly Papers/2026-10"]))

            key, = watch._roots()
            watch._scan(key)
            watch._scan(key)
            members = watch._roots()[key]["members"]
            by_id = {ws.id: ws for ws in app.lib.all()}
            by_rel = {rel: by_id[pid].load("item")["tags"] for rel, pid in members.items()}
            self.assertEqual(by_rel["root.pdf"], ["Weekly Papers"])
            self.assertEqual(by_rel["2026-10/oct.pdf"], ["Weekly Papers/2026-10"])
            self.assertEqual(by_rel["2026-11/extra/nov.pdf"], ["Weekly Papers/2026-11"])

            watch.move_categories("Weekly Papers", "Reading List")
            self.assertEqual(watch.projects()[0]["category"], "Reading List")
            self.assertEqual(
                watch.projects()[0]["subcategories"],
                ["Reading List/2026-10", "Reading List/2026-11", "Reading List/2026-12"],
            )


if __name__ == "__main__":
    unittest.main()
