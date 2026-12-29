"""Lifecycle, clock semantics, and safe write guards for translation progress snapshots."""
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from easyread.app import agent_progress
from easyread.app.agent_protocol import SUMMARY
from easyread.engines.engines import Cancelled, EngineError
from easyread.library.library import Library
from easyread.library.store import Workspace, write_json_atomic
from easyread.server.jobs import Jobs
from easyread.translate import progress, translate_api
from tests.server.test_jobs import StopWorker


class FakeClock:
    def __init__(self, wall=1_700_000_000.0, mono=100.0):
        self._lock = threading.Lock()
        self.wall = wall
        self.mono = mono

    def advance(self, seconds, *, wall_delta=None):
        with self._lock:
            self.mono += seconds
            self.wall += seconds if wall_delta is None else wall_delta

    def get_wall(self):
        with self._lock:
            return self.wall

    def get_mono(self):
        with self._lock:
            return self.mono


class TranslationProgressLifecycleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.lib = Library(Path(self.tmp.name))
        self.clock = FakeClock()
        self.ws = self.make_paper("a1b2c3d4e5f6", 10)
        self.patches = [
            patch("easyread.server.jobs.threading.Thread.start"),
            patch("easyread.translate.progress.time.time", side_effect=self.clock.get_wall),
            patch("easyread.translate.progress.time.monotonic", side_effect=self.clock.get_mono),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        self.jobs = Jobs(self.lib)

    def make_paper(self, pid, count, *, source_type=None):
        root = self.lib.root / pid
        root.mkdir(parents=True, exist_ok=True)
        ws = Workspace(root)
        meta = {"pages": [{"n": n} for n in range(1, count + 1)], "page_count": count}
        if source_type is not None:
            meta["source_type"] = source_type
        write_json_atomic(ws.paper_path, {"meta": meta, "translation": {"done_pages": []}, "blocks": []})
        return ws

    def drain(self):
        q = self.jobs.bulk
        get = q.get

        def next_job():
            if q.empty():
                raise StopWorker()
            return get()

        with patch.object(q, "get", side_effect=next_job), self.assertRaises(StopWorker):
            self.jobs._bulk_loop()

    def test_enqueue_confirm_reenqueue_and_restart_lifecycle(self):
        ws = self.make_paper("b1b2c3d4e5f6", 80)
        self.jobs.enqueue(ws)
        queued = ws.load("job")["translation_progress"]
        self.assertEqual(queued["v"], 1)
        self.assertEqual(queued["phase"], "queued")
        self.assertIsNone(queued["run_id"])
        self.assertIsNone(queued["started_at"])
        self.assertIsNone(queued["elapsed_seconds"])
        self.assertIsNone(queued["seconds_since_progress"])
        self.assertFalse(queued["waiting_for_model"])
        self.assertEqual((queued["active_pages"], queued["batches"]), ([], []))

        # Exceeding page_cap freezes elapsed time at confirm and clears active state.
        self.clock.advance(50)  # queued time must not count toward elapsed_seconds
        with patch("easyread.server.jobs.config.load", return_value={"engine": "codex", "page_cap": 60}):
            def slow_scope(w, scope):
                self.clock.advance(7)
                return None
            with patch("easyread.server.jobs.translate.scope_pages", side_effect=slow_scope):
                self.drain()
        confirm_job = ws.load("job")
        self.assertEqual(confirm_job["state"], "confirm")
        confirm_tp = confirm_job["translation_progress"]
        self.assertEqual(confirm_tp["phase"], "confirm")
        self.assertEqual((confirm_tp["elapsed_seconds"], confirm_tp["seconds_since_progress"]), (7, 7))
        self.assertEqual((confirm_tp["active_pages"], confirm_tp["batches"]), ([], []))
        self.assertFalse(confirm_tp["waiting_for_model"])
        first_run = confirm_tp["run_id"]
        self.assertTrue(first_run)

        # Confirming and re-enqueuing starts a fresh round without carrying over prior duration.
        self.clock.advance(120)
        translate_api.enqueue(self.jobs, ws, {"confirmed": True})
        requeued = ws.load("job")["translation_progress"]
        self.assertEqual(requeued["phase"], "queued")
        self.assertIsNone(requeued["run_id"])
        self.assertIsNone(requeued["elapsed_seconds"])
        self.assertIsNone(requeued["started_at"])

        # Simulate crash while running and service restart via _resume(): old run is wiped.
        seen_runs = []

        def fake_translate(w, cfg, pages, cancel, report, meter, read):
            tp = w.load("job")["translation_progress"]
            seen_runs.append(tp["run_id"])
            self.assertNotEqual(tp["run_id"], first_run)
            self.clock.advance(12)
            meter.progress.record_progress()
            self.clock.advance(5)
            return {}

        with patch("easyread.server.jobs.config.load", return_value={"engine": "codex", "page_cap": 60}), \
                patch("easyread.server.jobs.translate.translate_pages", side_effect=fake_translate), \
                patch("easyread.chat.category_suggestions.after_translation"):
            self.drain()
        done_tp = ws.load("job")["translation_progress"]
        self.assertEqual(done_tp["phase"], "done")
        self.assertEqual(done_tp["elapsed_seconds"], 17)
        self.assertEqual(done_tp["seconds_since_progress"], 5)
        self.assertFalse(done_tp["waiting_for_model"])
        self.assertEqual((done_tp["active_pages"], done_tp["batches"]), ([], []))

        # Resume after simulated running crash resets snapshot to clean queued state.
        self.jobs._write(ws, state="running", translation_progress={**done_tp, "phase": "translating", "active_pages": [1]})
        self.jobs._resume()
        resumed = ws.load("job")["translation_progress"]
        self.assertEqual(resumed["phase"], "queued")
        self.assertIsNone(resumed["run_id"])
        self.assertIsNone(resumed["started_at"])
        self.assertIsNone(resumed["elapsed_seconds"])
        self.assertEqual((resumed["active_pages"], resumed["batches"]), ([], []))

    def test_non_translate_jobs_and_web_papers_clear_stale_progress(self):
        self.jobs.enqueue(self.ws)
        self.assertIn("translation_progress", self.ws.load("job"))

        # Converting queued translate to prepare clears snapshot.
        write_json_atomic(self.ws.paper_path, {"meta": {}})
        self.jobs.stop_model_work([self.ws.id])
        self.assertEqual(self.ws.load("job")["type"], "prepare")
        self.assertNotIn("translation_progress", self.ws.load("job"))

        # Restore pages and seed a stale snapshot, then enqueue prepare, read, and figure-images.
        write_json_atomic(self.ws.paper_path, {
            "meta": {"pages": [{"n": 1}], "page_count": 1},
            "blocks": [{"id": "f1", "type": "figure", "page": 1, "src": "figures/f1.png"}],
        })
        for action in (
            lambda: self.jobs.enqueue(self.ws, translate_after=False),
            lambda: self.jobs.enqueue(self.ws, translate_after=True, read=True),
            lambda: self.jobs.enqueue_figures(self.ws, {}),
        ):
            self.jobs._write(self.ws, state="done", type="translate", translation_progress=progress.queued_snapshot())
            with patch("easyread.server.jobs.config.load", return_value={"figure_images": {"enabled": True, "provider": "codex"}}):
                action()
            self.assertNotIn("translation_progress", self.ws.load("job"))
            self.jobs.cancel(self.ws.id)

        # Web papers never receive translation_progress.
        web = self.make_paper("c1b2c3d4e5f6", 2, source_type="web")
        self.jobs.enqueue(web)
        self.assertNotIn("translation_progress", web.load("job"))

    def test_cancel_and_error_preserve_or_freeze_durations_without_premature_terminal(self):
        # Cancelling queued translate clears active state with null durations.
        self.jobs.enqueue(self.ws)
        self.jobs.cancel(self.ws.id)
        cancelled_q = self.ws.load("job")["translation_progress"]
        self.assertEqual(cancelled_q["phase"], "cancelled")
        self.assertIsNone(cancelled_q["elapsed_seconds"])
        self.assertIsNone(cancelled_q["seconds_since_progress"])

        # Cancelling confirm keeps frozen confirm duration as done.
        ws_cap = self.make_paper("d1b2c3d4e5f6", 80)
        self.jobs.enqueue(ws_cap)
        with patch("easyread.server.jobs.config.load", return_value={"engine": "codex", "page_cap": 60}), \
                patch("easyread.server.jobs.translate.scope_pages", side_effect=lambda *a: (self.clock.advance(9), None)[1]):
            self.drain()
        self.clock.advance(300)
        self.jobs.cancel(ws_cap.id)
        done_confirm = ws_cap.load("job")["translation_progress"]
        self.assertEqual(done_confirm["phase"], "done")
        self.assertEqual((done_confirm["elapsed_seconds"], done_confirm["seconds_since_progress"]), (9, 9))

        # Cancelling running does not fabricate terminal state before worker exits.
        self.jobs.enqueue(self.ws)

        def on_translate(w, cfg, pages, cancel, report, meter, read):
            self.clock.advance(11)
            self.jobs.cancel(w.id)
            self.assertEqual(w.load("job")["state"], "running")
            self.assertNotEqual(w.load("job")["translation_progress"]["phase"], "cancelled")
            self.clock.advance(4)
            raise Cancelled()

        with patch("easyread.server.jobs.config.load", return_value={"engine": "codex"}), \
                patch("easyread.server.jobs.translate.translate_pages", side_effect=on_translate):
            self.drain()
        cancelled_run = self.ws.load("job")["translation_progress"]
        self.assertEqual(cancelled_run["phase"], "cancelled")
        self.assertEqual((cancelled_run["elapsed_seconds"], cancelled_run["seconds_since_progress"]), (15, 15))

        # Error freezes duration and clears active batches.
        self.jobs.enqueue(self.ws)

        def fail_translate(w, cfg, pages, cancel, report, meter, read):
            with meter.progress.batch([1, 2]):
                self.clock.advance(6)
                raise EngineError("boom")

        with patch("easyread.server.jobs.config.load", return_value={"engine": "codex"}), \
                patch("easyread.server.jobs.translate.translate_pages", side_effect=fail_translate):
            self.drain()
        err_job = self.ws.load("job")
        self.assertEqual(err_job["state"], "error")
        err_tp = err_job["translation_progress"]
        self.assertEqual(err_tp["phase"], "error")
        self.assertEqual((err_tp["active_pages"], err_tp["batches"]), ([], []))
        self.assertFalse(err_tp["waiting_for_model"])
        self.assertEqual((err_tp["elapsed_seconds"], err_tp["seconds_since_progress"]), (6, 6))

    def test_tracker_aggregation_deduplication_and_stale_write_guards(self):
        tracker = progress.Tracker(self.ws, wall=self.clock.get_wall, monotonic=self.clock.get_mono)
        initial = tracker.start()
        self.jobs._write(self.ws, type="translate", state="running", translation_progress=initial)

        # Identical phase update does not rewrite job.json.
        job_path = self.ws.root / "job.json"
        before_stat = (job_path.stat().st_mtime_ns, job_path.read_bytes())
        tracker.set_phase("preparing", ())
        self.assertEqual((job_path.stat().st_mtime_ns, job_path.read_bytes()), before_stat)

        # Mixed translating + repairing batches keep top-level translating and sorted union.
        with tracker.batch([9], phase="repairing") as b9, tracker.batch([1, 2], phase="translating"):
            with tracker.model_wait():
                tp = self.ws.load("job")["translation_progress"]
                self.assertEqual(tp["phase"], "translating")
                self.assertEqual(tp["active_pages"], [1, 2, 9])
                self.assertEqual(tp["batches"], [
                    {"pages": [1, 2], "phase": "translating", "waiting_for_model": True},
                    {"pages": [9], "phase": "repairing", "waiting_for_model": False},
                ])
                self.assertTrue(tp["waiting_for_model"])
            stale_snap = dict(tp)
            tracker.update_batch(b9, pages=[9], phase="repairing")

        # Out-of-range batch or boundary pages are filtered against paper.meta.pages so self-written snapshots stay valid.
        with tracker.batch([999], phase="translating"):
            with tracker.model_wait():
                warnings = []
                with patch("easyread.app.agent_progress.time.time", side_effect=self.clock.get_wall):
                    status = agent_progress.status_with_progress(self.ws, SUMMARY, warnings)
                self.assertEqual(warnings, [])
                self.assertIsNotNone(status["progress"])
                self.assertEqual((status["progress"]["active_pages"], status["progress"]["batches"]), ([], []))
                self.assertTrue(status["progress"]["waiting_for_model"])
        tracker.set_phase("checking_boundaries", [998, 999])
        warnings = []
        with patch("easyread.app.agent_progress.time.time", side_effect=self.clock.get_wall):
            status = agent_progress.status_with_progress(self.ws, SUMMARY, warnings)
        self.assertEqual(warnings, [])
        self.assertEqual(status["progress"]["phase"], "checking_boundaries")
        self.assertEqual(status["progress"]["active_pages"], [])

        # Out-of-order / stale seq snapshot cannot overwrite newer seq without rewriting file.
        after_batches = (job_path.stat().st_mtime_ns, job_path.read_bytes())
        tracker._publish(stale_snap)
        self.assertEqual((job_path.stat().st_mtime_ns, job_path.read_bytes()), after_batches)

        # Late publish from old tracker cannot revert terminal state or overwrite a new run.
        final = tracker.finish("done")
        self.jobs._write(self.ws, state="done", translation_progress=final)
        done_stat = (job_path.stat().st_mtime_ns, job_path.read_bytes())
        tracker._publish({**stale_snap, "seq": 999})
        self.assertEqual((job_path.stat().st_mtime_ns, job_path.read_bytes()), done_stat)

        newer = progress.Tracker(self.ws, wall=self.clock.get_wall, monotonic=self.clock.get_mono)
        self.jobs._write(self.ws, state="running", translation_progress=newer.start())
        newer_stat = (job_path.stat().st_mtime_ns, job_path.read_bytes())
        tracker._publish({**stale_snap, "seq": 999})
        self.assertEqual((job_path.stat().st_mtime_ns, job_path.read_bytes()), newer_stat)

        # Removed paper directory is never recreated by optional progress writes.
        self.lib.trash(self.ws.id)
        self.assertFalse(self.ws.root.exists())
        newer.set_phase("finalizing", ())
        self.assertFalse(self.ws.root.exists())


if __name__ == "__main__":
    unittest.main()
