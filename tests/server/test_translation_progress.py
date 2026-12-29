"""Persisted progress for background PDF translation jobs."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from easyread.engines import engines
from easyread.library.library import Library
from easyread.library.store import Workspace, write_json_atomic
from easyread.server.jobs import Jobs
from easyread.translate import progress


class TranslationProgressLifecycleTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lib = Library(Path(tmp.name))
        self.ws = Workspace(self.lib.root / "paper0001")
        self.ws.root.mkdir()
        write_json_atomic(self.ws.paper_path, {
            "meta": {"pages": [{"n": 1}], "page_count": 1},
            "translation": {"done_pages": []},
            "blocks": [],
        })
        self.jobs = self.start_jobs()
        self.jobs.enqueue(self.ws)

    def start_jobs(self):
        with patch("easyread.server.jobs.threading.Thread.start"):
            return Jobs(self.lib)

    def process_next(self, model):
        cfg = {"engine": "openai", "openai": {"vision": False}}
        with (
            patch("easyread.server.jobs.config.load", return_value=cfg),
            patch.object(engines, "run_openai", side_effect=model),
            patch("easyread.translate.translate.pdfwork.locate"),
            patch("easyread.chat.category_suggestions.after_translation"),
        ):
            self.jobs._process_bulk(self.jobs.bulk.get_nowait())
        return self.ws.load("job")

    def test_running_cancellation_is_not_terminal_until_worker_exits(self):
        observed = {}

        def cancel_during_model(cfg, prompt, images, cancel, meter):
            self.jobs.cancel(self.ws.id)
            observed["signalled"] = cancel.is_set()
            observed.update(self.ws.load("job"))
            raise engines.Cancelled()

        job = self.process_next(cancel_during_model)
        self.assertTrue(observed["signalled"])
        self.assertEqual(observed["state"], "running")
        self.assertEqual(observed["translation_progress"]["phase"], "translating")
        self.assertTrue(observed["translation_progress"]["waiting_for_model"])
        self.assertEqual(job["state"], "cancelled")
        snapshot = job["translation_progress"]
        self.assertEqual(snapshot["phase"], "cancelled")
        self.assertEqual(snapshot["active_pages"], [])
        self.assertEqual(snapshot["batches"], [])
        self.assertFalse(snapshot["waiting_for_model"])

    def test_restart_discards_interrupted_progress_and_finishes_a_new_run(self):
        old = progress.Tracker(self.ws)
        self.ws.update("job", lambda job: job.update(state="running", translation_progress=old.start()))
        old.set_phase("translating", [1])

        self.jobs = self.start_jobs()
        queued = self.ws.load("job")["translation_progress"]
        self.assertEqual(queued["phase"], "queued")
        self.assertIsNone(queued["run_id"])
        self.assertEqual(queued["active_pages"], [])

        def translate_page(*args):
            return '{"blocks": [{"type": "para", "en": "Text.", "zh": "译文。"}]}'

        job = self.process_next(translate_page)
        self.assertEqual(job["state"], "done")
        snapshot = job["translation_progress"]
        self.assertEqual(snapshot["phase"], "done")
        self.assertTrue(snapshot["run_id"])
        self.assertNotEqual(snapshot["run_id"], old.run_id)
        self.assertIsNotNone(snapshot["last_progress_at"])
        self.assertGreaterEqual(snapshot["elapsed_seconds"], snapshot["seconds_since_progress"])
