"""Selectable PDF text preserves synthetic whitespace and refreshes stale caches."""
import json
from hashlib import sha256
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from easyread.library.store import Workspace
from easyread.pdf.selectable_text import offline_pages, page_file, search_pages
from scripts.smoke_backend import probe_pdf


class SelectableTextTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "source.pdf"
        self.source.write_bytes(probe_pdf())

    def test_spaces_survive_and_cache_is_reused(self):
        cache = page_file(self.root, self.source, 1)
        rows = json.loads(cache.read_text(encoding="utf-8"))
        self.assertIn("EasyRead packaging smoke test.", "".join(row[0] for row in rows))
        self.assertTrue(any(row[0] == " " for row in rows))
        with patch("easyread.pdf.selectable_text.open_pdf", side_effect=AssertionError("cache missed")):
            self.assertEqual(page_file(self.root, self.source, 1), cache)

    def test_changed_source_invalidates_cache(self):
        cache = page_file(self.root, self.source, 1)
        self.source.write_bytes(probe_pdf().replace(b"packaging", b"selection"))
        page_file(self.root, self.source, 1)
        rows = json.loads(cache.read_text(encoding="utf-8"))
        self.assertIn("EasyRead selection smoke test.", "".join(row[0] for row in rows))

    def test_invalid_page_does_not_write_cache(self):
        with self.assertRaises(ValueError):
            page_file(self.root, self.source, 2)
        self.assertFalse((self.root / "extract/select-v2-002.json").exists())

    def test_page_text_is_read_from_the_local_extraction_only(self):
        extract = self.root / "extract"
        extract.mkdir()
        (extract / "page-002.txt").write_text("القِراءة\n09:15:08", encoding="utf-8")
        (extract / "page-003.txt").write_text("أ" * 100001, encoding="utf-8")
        with patch("easyread.pdf.selectable_text.open_pdf", side_effect=AssertionError("opened PDF")):
            self.assertEqual(search_pages(self.root, "1,2,2"), {2: "القِراءة\n09:15:08"})
            self.assertEqual(len(search_pages(self.root, "3")[3]), 100000)
        for value in ["", "0", "1,", "../reader.json", "1/2", "-3", "1,٠٢", ",".join(["1"]*33)]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                search_pages(self.root, value)

    def test_offline_layer_follows_the_exported_page_and_the_original_digest(self):
        ws = Workspace(self.root)
        digest = sha256(self.source.read_bytes()).hexdigest()
        self.assertEqual(offline_pages(ws, [], digest), {})
        self.assertEqual(offline_pages(ws, [2], digest), {})
        rows = offline_pages(ws, [1], digest)
        self.assertIn("EasyRead packaging smoke test.", "".join(row[0] for row in rows[1]))
        self.source.write_bytes(probe_pdf().replace(b"packaging", b"selection"))
        self.assertEqual(offline_pages(ws, [1], digest), {})
