"""Translation progress under concurrent model calls and failed job writes."""
import shutil
import threading
import unittest
from unittest.mock import patch

from easyread.engines import engines, usage
from easyread.library.store import write_json_atomic
from easyread.translate import progress, translate
from tests.translate.test_translate import make_ws


MODEL_REPLY = '{"blocks": [{"type": "para", "en": "Text.", "zh": "译文。"}]}'


class TranslationPipelineProgressTest(unittest.TestCase):
    def setUp(self):
        self.ws = make_ws(2)
        self.addCleanup(shutil.rmtree, self.ws.root)
        self.meter = usage.Meter("openai")
        self.meter.progress = progress.Tracker(self.ws)
        write_json_atomic(self.ws.root / "job.json", {
            "type": "translate",
            "state": "running",
            "translation_progress": self.meter.progress.start(),
        })

    def snapshot(self):
        return self.ws.load("job")["translation_progress"]

    def translate_pages(self, pages, report=lambda *args: None):
        cfg = {"engine": "openai", "batch_pages": 1, "concurrency": 2, "openai": {"vision": False}}
        with patch.object(translate.pdfwork, "locate"):
            return translate.translate_pages(self.ws, cfg, pages, threading.Event(), report, self.meter)

    def test_finishing_one_batch_preserves_the_other_model_wait(self):
        observed = {}
        both_waiting = threading.Barrier(2, timeout=5)
        first_saved = threading.Event()
        remaining = {}

        def model(*args):
            if both_waiting.wait() == 0:
                observed.update(self.snapshot())
            elif not first_saved.wait(5):
                raise TimeoutError("no batch finished")
            return MODEL_REPLY

        def report(done, total, message):
            if done == 1:
                self.meter.progress.flush()
                remaining.update(self.snapshot())
                first_saved.set()

        with patch.object(engines, "run_openai", side_effect=model):
            failed = self.translate_pages([1, 2], report)

        self.assertEqual(failed, {})
        self.assertEqual(observed["active_pages"], [1, 2])
        self.assertEqual(observed["batches"], [
            {"pages": [1], "phase": "translating", "waiting_for_model": True},
            {"pages": [2], "phase": "translating", "waiting_for_model": True},
        ])
        self.assertIsNone(observed["last_progress_at"])
        self.assertEqual(len(remaining["active_pages"]), 1)
        self.assertTrue(remaining["waiting_for_model"])
        self.assertIsNotNone(remaining["last_progress_at"])
        final = self.snapshot()
        self.assertEqual(final["batches"], [])
        self.assertFalse(final["waiting_for_model"])

    def test_late_update_cannot_overwrite_a_new_run(self):
        old = self.meter.progress
        new = progress.Tracker(self.ws).start()
        self.ws.update("job", lambda job: job.update(translation_progress=new))
        old.set_phase("translating", [1])
        self.assertEqual(self.snapshot(), new)

    def test_failed_progress_writes_neither_retry_translation_nor_hide_cancellation(self):
        update = self.ws.update
        write_failed = threading.Event()

        def fail_job_write(name, fn):
            if name == "job":
                write_failed.set()
                raise PermissionError("job.json locked")
            return update(name, fn)

        with patch.object(self.ws, "update", side_effect=fail_job_write):
            with patch.object(engines, "run_openai", return_value=MODEL_REPLY) as model:
                self.assertEqual(self.translate_pages([1]), {})
            self.assertTrue(write_failed.is_set())
            model.assert_called_once()
            self.assertEqual(self.ws.load("paper")["translation"]["done_pages"], [1])

            with patch.object(engines, "run_openai", side_effect=engines.Cancelled()):
                with self.assertRaises(engines.Cancelled):
                    self.translate_pages([2])
