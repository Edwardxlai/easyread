"""Component tests for translation pipeline progress hooks, model waits, and error isolation."""
import json
import re
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from easyread.engines import engines, usage
from easyread.engines.timing import Timeline
from easyread.library.store import Workspace, write_json_atomic
from easyread.translate import consistency, figure_images, page_check, progress, sentence_repair, translate
from tests.engines.test_image_edit import png


class FakeClock:
    def __init__(self, wall=1_700_000_000.0, mono=100.0):
        self._lock = threading.Lock()
        self.wall = wall
        self.mono = mono

    def advance(self, seconds):
        with self._lock:
            self.mono += seconds
            self.wall += seconds

    def get_wall(self):
        with self._lock:
            return self.wall

    def get_mono(self):
        with self._lock:
            return self.mono


def make_paper_ws(n_pages: int) -> Workspace:
    root = Path(tempfile.mkdtemp(prefix="easyread-tr-prog-"))
    (root / "extract").mkdir()
    for n in range(1, n_pages + 1):
        (root / "extract" / f"page-{n:03d}.txt").write_text(
            f"Paragraph text on page {n} with enough words to pass checks.", encoding="utf-8"
        )
    pages = [{"n": n, "w": 600, "h": 800, "img": f"pages/page-{n:03d}.webp"} for n in range(1, n_pages + 1)]
    write_json_atomic(root / "paper.json", {
        "meta": {"pages": pages, "page_count": n_pages, "target": "zh"},
        "translation": {"done_pages": []},
        "glossary": [],
        "references": [],
        "blocks": [],
    })
    return Workspace(root)


class TranslationPipelineProgressTest(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.ws = make_paper_ws(4)
        self.addCleanup(shutil.rmtree, self.ws.root, True)
        self.cfg = {"engine": "openai", "batch_pages": 2, "concurrency": 2, "openai": {"vision": False}}
        self.patches = [
            patch("easyread.translate.translate.netcheck.problem", return_value=""),
            patch("easyread.engines.engines.netcheck.problem", return_value=""),
            patch("easyread.translate.translate.pdfwork.locate"),
            patch("easyread.translate.translate.tex_problems", return_value=[]),
            patch("easyread.translate.progress.time.time", side_effect=self.clock.get_wall),
            patch("easyread.translate.progress.time.monotonic", side_effect=self.clock.get_mono),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def start_tracker(self, ws=None):
        ws = ws or self.ws
        tracker = progress.Tracker(ws, wall=self.clock.get_wall, monotonic=self.clock.get_mono)
        write_json_atomic(ws.root / "job.json", {
            "type": "translate",
            "state": "running",
            "translation_progress": tracker.start(),
        })
        meter = usage.Meter("openai")
        meter.timing = Timeline()
        meter.progress = tracker
        return tracker, meter

    def current_tp(self, ws=None):
        return (ws or self.ws).load("job")["translation_progress"]

    def test_concurrent_batches_interleave_model_waits_and_repair_phase(self):
        tracker, meter = self.start_tracker()
        b1_entered = threading.Event()
        b2_entered = threading.Event()
        release_b2 = threading.Event()
        b2_repair_entered = threading.Event()
        release_b2_repair = threading.Event()
        b2_saved = threading.Event()
        release_b1 = threading.Event()
        observed = {}
        calls = []

        def report(done, total, msg):
            if done == 2:
                tracker.flush()
                observed["after_b2_saved"] = self.current_tp()
                b2_saved.set()

        def fake_run(cfg, prompt, cwd, images, cancel, m):
            if "p3-1" in prompt:
                calls.append("repair-3-4")
                observed["during_repair"] = self.current_tp()
                b2_repair_entered.set()
                self.assertTrue(release_b2_repair.wait(5))
                return json.dumps({"blocks": [
                    {"id": "p3-1", "type": "para", "page": 3, "en": "Page 3 text.", "zh": "第3页 $x$ 译文"},
                ]})
            match = re.search(r"这次只(?:处理|翻译)第 ([\d, ]+) 页", prompt)
            pages = [int(x) for x in match[1].split(",")]
            calls.append(tuple(pages))
            if pages == [1, 2]:
                b1_entered.set()
                self.assertTrue(b2_entered.wait(5))
                observed["both_waiting"] = self.current_tp()
                release_b2.set()
                self.assertTrue(release_b1.wait(5))
                return json.dumps({"blocks": [
                    {"id": f"p{p}-1", "type": "para", "page": p, "en": f"Page {p} text.", "zh": f"第{p}页译文"}
                    for p in pages
                ]})
            b2_entered.set()
            self.assertTrue(release_b2.wait(5))
            # Return an unpaired '$' to trigger batch_repair.repair on batch [3, 4].
            return json.dumps({"blocks": [
                {"id": "p3-1", "type": "para", "page": 3, "en": "Page 3 text.", "zh": "第3页 $x 译文"},
                {"id": "p4-1", "type": "para", "page": 4, "en": "Page 4 text.", "zh": "第4页译文"},
            ]})

        def controller():
            self.assertTrue(b2_repair_entered.wait(5))
            self.clock.advance(10)
            release_b2_repair.set()
            self.assertTrue(b2_saved.wait(5))
            self.clock.advance(5)
            release_b1.set()

        thread = threading.Thread(target=controller, daemon=True)
        thread.start()
        with patch.object(engines, "_run", side_effect=fake_run), \
                patch("easyread.translate.sentence_repair.settle", return_value={}), \
                patch("easyread.translate.consistency.check", return_value=0):
            failed = translate.translate_pages(self.ws, self.cfg, [1, 2, 3, 4], threading.Event(), report, meter)
        thread.join(5)

        self.assertEqual(failed, {})
        self.assertEqual(len(calls), 3)
        self.assertEqual(self.ws.load("paper")["translation"]["done_pages"], [1, 2, 3, 4])
        # Timeline still recorded all 3 model calls intact.
        self.assertEqual(sum(1 for e in meter.timing.snapshot()["events"] if e["stage"] == "model"), 3)

        both = observed["both_waiting"]
        self.assertEqual(both["phase"], "translating")
        self.assertEqual(both["active_pages"], [1, 2, 3, 4])
        self.assertTrue(both["waiting_for_model"])
        self.assertIsNone(both["last_progress_at"])
        self.assertEqual(both["batches"], [
            {"pages": [1, 2], "phase": "translating", "waiting_for_model": True},
            {"pages": [3, 4], "phase": "translating", "waiting_for_model": True},
        ])

        repair = observed["during_repair"]
        self.assertEqual(repair["phase"], "translating")  # batch 1 is still translating
        self.assertEqual(repair["batches"], [
            {"pages": [1, 2], "phase": "translating", "waiting_for_model": True},
            {"pages": [3, 4], "phase": "repairing", "waiting_for_model": True},
        ])

        after_b2 = observed["after_b2_saved"]
        self.assertEqual(after_b2["phase"], "translating")
        self.assertEqual(after_b2["active_pages"], [1, 2])
        self.assertTrue(after_b2["waiting_for_model"])  # batch 2 exiting must not clear batch 1 wait
        self.assertIsNotNone(after_b2["last_progress_at"])

        end_tp = self.current_tp()
        self.assertEqual(end_tp["phase"], "finalizing")
        self.assertEqual(end_tp["batches"], [])
        self.assertFalse(end_tp["waiting_for_model"])

    def test_missing_pages_narrowing_failed_batch_and_fill_en_pages(self):
        # Seed page 3 as en_only to test _fill_batch progress too.
        self.ws.update("paper", lambda p: (
            p["translation"].update(done_pages=[3], en_pages=[3]),
            p["blocks"].append({"id": "p3-1", "type": "para", "page": 3, "en": "Original page 3."}),
        ))
        tracker, meter = self.start_tracker()
        cfg = {**self.cfg, "concurrency": 1, "batch_pages": 2}
        snapshots_at_call = []
        attempt_12 = 0

        def fake_run(c, prompt, cwd, images, cancel, m):
            nonlocal attempt_12
            self.clock.advance(4)
            snapshots_at_call.append(self.current_tp())
            if "要翻译的内容（键 → 英文）：\n" in prompt:
                return json.dumps({"zh": {"p3-1": "第3页补译"}})
            match = re.search(r"这次只(?:处理|翻译)第 ([\d, ]+) 页", prompt)
            pages = [int(x) for x in match[1].split(",")]
            if pages == [1, 2]:
                attempt_12 += 1
                # Omit page 2 so MissingPages narrows todo to [2].
                return json.dumps({"blocks": [{"id": "p1-1", "type": "para", "page": 1, "en": "Page 1.", "zh": "第一页"}]})
            if pages == [2]:
                # Fail page 2 on retry; must NOT update last_progress_at.
                raise engines.EngineError("model failed on page 2")
            return json.dumps({"blocks": [{"id": "p4-1", "type": "para", "page": 4, "en": "Page 4.", "zh": "第四页"}]})

        with patch.object(engines, "_run", side_effect=fake_run), \
                patch.object(page_check, "missing_pages", side_effect=lambda ws, batch, data: [2] if batch == [1, 2] else []), \
                patch("easyread.translate.sentence_repair.settle", return_value={}), \
                patch("easyread.translate.consistency.check", return_value=0):
            failed = translate.translate_pages(self.ws, cfg, [1, 2, 3, 4], threading.Event(), lambda *a: None, meter)

        self.assertEqual(list(failed), [2])
        # Call 0: [1, 2] translating; Call 1: narrowed [2] repairing with last_progress_at from page 1 save.
        self.assertEqual(snapshots_at_call[0]["batches"], [{"pages": [1, 2], "phase": "translating", "waiting_for_model": True}])
        self.assertIsNone(snapshots_at_call[0]["last_progress_at"])
        self.assertEqual(snapshots_at_call[1]["phase"], "repairing")
        self.assertEqual(snapshots_at_call[1]["batches"], [{"pages": [2], "phase": "repairing", "waiting_for_model": True}])
        self.assertIsNotNone(snapshots_at_call[1]["last_progress_at"])
        saved_after_p1 = snapshots_at_call[1]["last_progress_at"]
        # Call 2 is _fill_batch for page 3: failed page 2 retry must not have advanced last_progress_at!
        self.assertEqual(snapshots_at_call[2]["batches"], [{"pages": [3], "phase": "translating", "waiting_for_model": True}])
        self.assertEqual(snapshots_at_call[2]["last_progress_at"], saved_after_p1)
        # Call 3 is page 4: page 3 fill_zh saved, so last_progress_at advanced!
        self.assertNotEqual(snapshots_at_call[3]["last_progress_at"], saved_after_p1)
        self.assertEqual(self.ws.load("paper")["translation"]["en_pages"], [])

    def test_boundary_repair_reports_adjacent_pages_and_only_clears_progress_on_settle(self):
        self.ws.update("paper", lambda p: (
            p["translation"].update(done_pages=[1, 2], boundary_pending=[2]),
            p["blocks"].extend([
                {"id": "p1-1", "type": "para", "page": 1, "en": "First sentence.", "zh": "第一句。"},
                {"id": "p2-1", "type": "para", "page": 2, "en": "Second paragraph.", "zh": "第二段。"},
            ]),
        ))
        tracker, meter = self.start_tracker()
        seen_during_model = []

        class FakeFinding:
            page = 2
            phrase = "Missing opening sentence on page two."
            printed = "Missing opening sentence on page two. Second paragraph."
            independent = True
            copies = False

        def fake_run(cfg, prompt, cwd, images, cancel, m):
            self.clock.advance(8)
            seen_during_model.append(self.current_tp())
            return json.dumps({"zh": "第二页开头补译句。"})

        # Non-matching edges must NOT enter checking_boundaries.
        with patch.object(engines, "_run", side_effect=AssertionError("unexpected call")):
            self.assertEqual(sentence_repair.settle(self.ws, self.cfg, [4], threading.Event(), meter), {})
        self.assertEqual(self.current_tp()["phase"], "preparing")

        # Matching repair_only=[2] enters checking_boundaries with active_pages=[1, 2] and updates last_progress_at on clear.
        with patch.object(engines, "_run", side_effect=fake_run), \
                patch("easyread.translate.sentence_repair.page_check.displaced_heading", return_value=None), \
                patch("easyread.translate.sentence_repair.page_boundary.findings", return_value=[FakeFinding()]), \
                patch("easyread.translate.sentence_repair.pdfwork.locate"):
            failed = translate.translate_pages(self.ws, self.cfg, [], threading.Event(), lambda *a: None, meter, repair_only=[2])

        self.assertEqual(failed, {})
        self.assertEqual(len(seen_during_model), 1)
        during = seen_during_model[0]
        self.assertEqual(during["phase"], "checking_boundaries")
        self.assertEqual(during["active_pages"], [1, 2])
        self.assertEqual(during["batches"], [])
        self.assertTrue(during["waiting_for_model"])
        self.assertIsNone(during["last_progress_at"])

        after = self.current_tp()
        self.assertEqual(after["phase"], "finalizing")
        self.assertEqual(after["active_pages"], [])
        self.assertFalse(after["waiting_for_model"])
        self.assertIsNotNone(after["last_progress_at"])
        self.assertEqual(self.ws.load("paper")["translation"]["boundary_pending"], [])

    def test_terms_check_and_figure_redraw_degrade_waiting_state(self):
        (self.ws.root / "figures").mkdir()
        (self.ws.root / "figures" / "f1.png").write_bytes(png())
        self.ws.update("paper", lambda p: (
            p.update(
                glossary=[{"en": "reward model", "zh": "奖励模型"}],
                blocks=[
                    {"id": "p1-1", "type": "para", "page": 1, "en": "The reward model works.", "zh": "奖赏模型有效。"},
                    {"id": "f-skip", "type": "figure", "page": 1, "src": "", "image_en": "A", "image_zh": "甲"},
                    {"id": "f-draw", "type": "figure", "page": 2, "src": "figures/f1.png", "image_en": "A", "image_zh": "甲"},
                ],
            ),
            p["translation"].update(done_pages=[1, 2]),
        ))
        tracker, meter = self.start_tracker()
        seen = {}

        def fake_terms_run(cfg, prompt, cwd, images, cancel, m):
            seen["terms"] = self.current_tp()
            return json.dumps({"use": {"reward model": "奖励模型"}, "fixes": []})

        with patch.object(engines, "_run", side_effect=fake_terms_run):
            consistency.check(self.ws, self.cfg, [1, 2], threading.Event(), meter, lambda *a: None, threading.Lock())

        self.assertEqual(seen["terms"]["phase"], "checking_terms")
        self.assertEqual(seen["terms"]["active_pages"], [])
        self.assertEqual(seen["terms"]["batches"], [])
        self.assertTrue(seen["terms"]["waiting_for_model"])
        self.assertEqual(self.current_tp()["phase"], "finalizing")
        self.assertFalse(self.current_tp()["waiting_for_model"])

        # Figure redraw bypasses engines.run and must report waiting_for_model=None (unknown), not False.
        fig_cfg = {**self.cfg, "figure_images": {"enabled": True, "provider": "api",
                                                 "base_url": "https://img.example/v1", "model": "edit"}}

        def fake_redraw(options, source, prompt, cancel):
            seen["figure_redraw"] = self.current_tp()
            return png()

        with patch.object(figure_images.figure_labels, "make", return_value=None), \
                patch.object(figure_images.image_edit, "edit", side_effect=fake_redraw):
            res = figure_images.generate(self.ws, fig_cfg, {1, 2}, threading.Event(), lambda msg: None, meter)

        self.assertEqual(res["generated"], 1)
        self.assertEqual(res["skipped"], 1)
        self.assertEqual(seen["figure_redraw"]["phase"], "translating_figures")
        self.assertEqual(seen["figure_redraw"]["active_pages"], [2])
        self.assertEqual(seen["figure_redraw"]["batches"], [])
        self.assertIsNone(seen["figure_redraw"]["waiting_for_model"])
        self.assertEqual(self.current_tp()["phase"], "finalizing")
        self.assertFalse(self.current_tp()["waiting_for_model"])

    def test_optional_progress_write_failure_never_triggers_retry_or_swallows_cancel(self):
        tracker, meter = self.start_tracker()
        cfg = {**self.cfg, "concurrency": 1, "batch_pages": 1}
        real_update = self.ws.update
        job_write_attempts = 0

        def failing_job_update(name, fn):
            nonlocal job_write_attempts
            if name == "job":
                job_write_attempts += 1
                raise PermissionError("job.json locked")
            return real_update(name, fn)

        calls = []

        def fake_run(c, prompt, cwd, images, cancel, m):
            match = re.search(r"这次只(?:处理|翻译)第 ([\d, ]+) 页", prompt)
            p = int(match[1])
            calls.append(p)
            return json.dumps({"blocks": [{"id": f"p{p}-1", "type": "para", "page": p, "en": "Text.", "zh": "译文"}]})

        with patch.object(self.ws, "update", side_effect=failing_job_update), \
                patch.object(engines, "_run", side_effect=fake_run), \
                patch("easyread.translate.sentence_repair.settle", return_value={}), \
                patch("easyread.translate.consistency.check", return_value=0):
            failed = translate.translate_pages(self.ws, cfg, [1, 2], threading.Event(), lambda *a: None, meter)

        self.assertEqual(failed, {})
        self.assertEqual(calls, [1, 2])  # ZERO extra retries despite every progress write failing!
        self.assertGreater(job_write_attempts, 0)
        self.assertEqual(self.ws.load("paper")["translation"]["done_pages"], [1, 2])

        # Progress write failure during cleanup must never swallow Cancelled.
        with patch.object(self.ws, "update", side_effect=failing_job_update), \
                patch.object(engines, "_run", side_effect=engines.Cancelled()):
            with self.assertRaises(engines.Cancelled):
                translate.translate_pages(self.ws, cfg, [3], threading.Event(), lambda *a: None, meter)

        # Non-Tracker truthy meter.progress must not raise AttributeError or trigger retries in stage(meter, "model").
        non_tracker_meter = usage.Meter("openai")
        non_tracker_meter.progress = object()
        calls.clear()
        with patch.object(engines, "_run", side_effect=fake_run), \
                patch("easyread.translate.sentence_repair.settle", return_value={}), \
                patch("easyread.translate.consistency.check", return_value=0):
            failed = translate.translate_pages(self.ws, cfg, [4], threading.Event(), lambda *a: None, non_tracker_meter)
        self.assertEqual(failed, {})
        self.assertEqual(calls, [4])


if __name__ == "__main__":
    unittest.main()
