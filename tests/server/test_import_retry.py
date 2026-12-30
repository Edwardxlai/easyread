import argparse
import json
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from pypdf import PdfWriter

from easyread.app import cli
from easyread.library.library import Library
from easyread.server.server import Handler
from easyread.library.store import write_json_atomic
from easyread.translate import langs
from easyread.weblog import snapshot


class ImportRetryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.pdf = self.root / "test.pdf"
        writer = PdfWriter()
        writer.add_blank_page(width=60, height=80)
        writer.write(self.pdf)
        self.lib = Library(self.root / "lib")
        self.ws, _ = self.lib.create_from_pdf(self.pdf.read_bytes(), self.pdf.name)

    def test_explicit_language_is_available_before_initial_preparation_only(self):
        handler = object.__new__(Handler)
        languages_at_enqueue = []
        def queued(ws, **_):
            languages_at_enqueue.append(langs.source_code(ws, ws.load("paper")["meta"]))
        handler.app = types.SimpleNamespace(jobs=types.SimpleNamespace(enqueue=queued))
        handler._json = lambda code, obj: obj
        handler._import_result(self.ws, True, False, "all", source_lang="pa-Arab")
        self.assertEqual(languages_at_enqueue, ["pa-Arab"])
        self.assertEqual(self.ws.load("item")["meta_override"]["source_lang"], "pa-Arab")
        self.assertFalse(self.ws.load("paper")["meta"].get("source_lang"))
        self.ws.patch_item({"source_lang": "sd"})
        handler._import_result(self.ws, False, True, "all", source_lang="ar")
        self.assertEqual(self.ws.load("item")["meta_override"]["source_lang"], "sd")
        self.assertEqual(langs.source_code(self.ws, {}, {"source_lang": "ug"}), "ug")

    def test_import_language_is_bounded_and_automatic_by_default(self):
        self.assertEqual(langs.import_source(None), "")
        self.assertEqual(langs.import_source(""), "")
        self.assertEqual(langs.import_source("pa-PK"), "pa-Arab")
        for bad in ("unlisted", True, 12, [], {}):
            with self.assertRaises(ValueError):
                langs.import_source(bad)

    def test_reimport_after_cli_prepare_failure_retries(self):
        args = argparse.Namespace(source=str(self.pdf), no_translate=True)
        with patch.object(cli, "lib", return_value=self.lib), patch.object(cli, "out"), \
                patch("easyread.translate.translate.prepare", side_effect=OSError("missing native library")):
            with self.assertRaises(OSError):
                cli.cmd_import(args)
        with patch.object(cli, "lib", return_value=self.lib), patch.object(cli, "out"), \
                patch("easyread.translate.translate.prepare") as prepare:
            cli.cmd_import(args)
        prepare.assert_called_once()

    def test_api_retries_incomplete_entry_but_skips_active_and_prepared(self):
        handler = object.__new__(Handler)
        handler.app = types.SimpleNamespace(jobs=Mock())
        handler._json = lambda code, obj: obj
        for state, prepared, expected in [("error", False, True), ("cancelled", False, True),
                                          ("queued", False, False), ("running", False, False), ("done", True, False)]:
            with self.subTest(state=state):
                paper = self.ws.load("paper")
                paper["meta"]["pages"] = [{"n": 1}] if prepared else []
                write_json_atomic(self.ws.paper_path, paper)
                write_json_atomic(self.ws.root / "job.json", {"state": state})
                handler.app.jobs.reset_mock()
                result = handler._import_result(self.ws, False, False, "range:1-1")
                self.assertFalse(result["new"])
                self.assertEqual(result["queued"], expected)
                self.assertEqual(handler.app.jobs.enqueue.call_count, int(expected))
                if expected:
                    handler.app.jobs.enqueue.assert_called_with(self.ws, translate_after=False, scope="range:1-1", read=False, model="", translation_extra="")

    def test_interactive_reimport_queues_original_only_pages_once_requested(self):
        url = "https://example.org/article"
        page = b"<html><body><article><p>" + b"Article text. " * 30 + b"</p></article></body></html>"
        with patch.object(snapshot.sources, "_get", return_value=(page, "text/html", url)):
            ws, _ = self.lib.import_reference(url, "interactive")
        handler = object.__new__(Handler)
        handler.app = types.SimpleNamespace(lib=self.lib, jobs=Mock())
        handler.path = "/api/import-url"
        handler._json = lambda code, obj: obj
        for translate, state, original_pages, expected in [
            (False, "done", [1], False), (True, "done", [1], True),
            (True, "running", [1], False), (True, "done", [], False),
        ]:
            with self.subTest(translate=translate, state=state, original_pages=original_pages):
                ws.update("paper", lambda p: p["translation"].update(en_pages=original_pages))
                write_json_atomic(ws.root / "job.json", {"state": state})
                handler._body = lambda: json.dumps({"ref": url, "kind": "interactive", "translate": translate}).encode()
                handler.app.jobs.reset_mock()
                result = handler._post()
                self.assertEqual(result, {"id": ws.id, "new": False, "queued": expected})
                self.assertEqual(handler.app.jobs.enqueue.call_count, int(expected))
                if expected:
                    self.assertEqual(handler.app.jobs.enqueue.call_args.kwargs["scope"], "all")
