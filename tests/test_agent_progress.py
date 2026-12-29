"""Contract tests for agent status --progress projection, privacy, validation, and consistency."""
import json
from datetime import datetime, timezone
from unittest.mock import patch

from tests.test_agent_cli import PID, SECRET, Sandbox, compact, save, snapshot


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="milliseconds")


def make_tp(**overrides) -> dict:
    base = {
        "v": 1,
        "run_id": SECRET,
        "seq": 3,
        "phase": "translating",
        "active_pages": [1, 2],
        "batches": [{"pages": [1, 2], "phase": "translating", "waiting_for_model": True}],
        "waiting_for_model": True,
        "started_at": iso(1_700_000_000.0),
        "last_progress_at": None,
        "elapsed_seconds": None,
        "seconds_since_progress": None,
    }
    base.update(overrides)
    return base


class AgentProgressContract(Sandbox):
    def setUp(self):
        super().setUp()
        self.paper = {
            "meta": {"title_en": "Paper", "pages": [{"n": 1}, {"n": 2}, {"n": 3}, {"n": 9}]},
            "translation": {"done_pages": [1, 3], "en_pages": [3], "boundary_pending": [2]},
            "blocks": [{"type": "para", "id": "p", "page": 1, "en": "Hi", "zh": "你好"}],
        }
        self.seed()

    def test_help_capabilities_option_validation_and_default_compatibility(self):
        top = self.call("--help")
        sub = self.call("status", "--help")
        for help_data in (top, sub):
            self.assertIs(help_data["capabilities"]["translation_progress"], True)
            self.assertIs(help_data["capabilities"]["consistent_reads"], True)
            status_help = compact(help_data["operations"]["status"])
            self.assertIn("--progress", status_help)
            self.assertIn("seconds", status_help.lower())
            self.assertIn("null", status_help.lower())

        # Invalid option forms and cross-operation usage must fail with INVALID_INPUT (exit 2).
        for args in (
            ("status", PID, "--progress", "--progress"),
            ("status", PID, "--progress=1"),
            ("status", PID, "--progress", "extra"),
            ("status", PID, "--progress", "--private"),
            ("status", "--progress"),
            ("status", "--help", "--progress"),
            ("list", "--progress"),
            ("read", PID, "--progress"),
            ("translate", PID, "--progress"),
            ("discuss", PID, "--progress"),
            ("import", str(self.source), "--progress"),
        ):
            with self.subTest(args=args):
                self.call(*args, error="INVALID_INPUT")

        # Default status response stays deep-equal (no progress key) and read-only, even with broken optional record.
        save(self.ws / "job.json", {
            "type": "translate",
            "state": "running",
            "message": SECRET,
            "error": SECRET,
            "model": SECRET,
            "translation_progress": {"v": 999, "bad": SECRET},
        })
        (self.ws / "reader.json").write_bytes(b"\xff")
        before = snapshot(self.home)
        base = self.call("status", PID)
        self.assertNotIn("progress", base)
        self.assertEqual(self.warnings, [])
        with_prog = self.call("status", PID, "--progress")
        self.assertIsNone(with_prog.pop("progress"))
        self.assertEqual(with_prog, base)
        self.assertEqual(self.warnings, [{"code": "PROGRESS_UNAVAILABLE"}])
        self.assertEqual(snapshot(self.home), before)

    def test_running_time_semantics_clock_skew_and_null_page_counts(self):
        tp = make_tp(
            active_pages=[1, 2, 9],
            batches=[
                {"pages": [9], "phase": "repairing", "waiting_for_model": False},
                {"pages": [1, 2], "phase": "translating", "waiting_for_model": True},
            ],
            started_at=iso(1_700_000_000.0),
            last_progress_at=iso(1_700_000_200.0),
        )
        save(self.ws / "job.json", {
            "type": "translate",
            "state": "running",
            "done": 99,
            "total": 100,
            "message": SECRET,
            "error": SECRET,
            "translation_progress": tp,
        })
        (self.ws / "reader.json").write_bytes(b"\xff")
        before = snapshot(self.home)

        with patch("easyread.app.agent_progress.time.time", return_value=1_700_000_312.8), \
                patch("easyread.translate.page_check.repair_done") as repair, \
                patch("easyread.library.library.Library.summary") as summary:
            data = self.call("status", PID, "--progress")
            repair.assert_not_called()
            summary.assert_not_called()

        self.assertEqual(self.warnings, [])
        self.assertEqual(data["progress"], {
            "phase": "translating",
            "total_pages": 4,
            "translated_pages": 1,  # page 1 only; page 3 is in en_pages; ignores job.done=99
            "active_pages": [1, 2, 9],
            "active_batches": 2,
            "batches": [
                {"pages": [1, 2], "phase": "translating", "waiting_for_model": True},
                {"pages": [9], "phase": "repairing", "waiting_for_model": False},
            ],
            "waiting_for_model": True,
            "elapsed_seconds": 312,
            "seconds_since_progress": 112,
        })

        # Wall-clock rollback or contradictory timestamps yield null times without discarding valid progress.
        for now_val, started, last_prog in (
            (1_699_999_900.0, iso(1_700_000_000.0), None),                      # now < started_at
            (1_700_000_100.0, iso(1_700_000_000.0), iso(1_700_000_200.0)),      # now < last_progress_at
            (1_700_000_300.0, iso(1_700_000_100.0), iso(1_700_000_050.0)),      # last_progress_at < started_at
            (1_700_000_300.0, None, None),                                      # missing started_at
        ):
            save(self.ws / "job.json", {
                "type": "translate",
                "state": "running",
                "translation_progress": make_tp(started_at=started, last_progress_at=last_prog),
            })
            with patch("easyread.app.agent_progress.time.time", return_value=now_val):
                prog = self.call("status", PID, "--progress")["progress"]
            self.assertEqual(self.warnings, [])
            self.assertEqual(prog["phase"], "translating")
            self.assertIsNone(prog["elapsed_seconds"])
            self.assertIsNone(prog["seconds_since_progress"])

        # Before PDF pages are extracted, total_pages and translated_pages must both be null (not job.done/total).
        save(self.ws / "paper.json", {"meta": {"title_en": "Unprepared", "pages": []}, "blocks": []})
        save(self.ws / "job.json", {
            "type": "translate",
            "state": "running",
            "done": 5,
            "total": 10,
            "translation_progress": make_tp(phase="preparing", active_pages=[], batches=[], waiting_for_model=False),
        })
        with patch("easyread.app.agent_progress.time.time", return_value=1_700_000_020.0):
            prog = self.call("status", PID, "--progress")["progress"]
        self.assertEqual((prog["total_pages"], prog["translated_pages"]), (None, None))
        self.assertEqual((prog["elapsed_seconds"], prog["seconds_since_progress"]), (20, 20))
        self.assertEqual(snapshot(self.ws)[self.ws / "reader.json"], before[self.ws / "reader.json"])

    def test_absence_unsupported_types_and_lifecycle_counterexamples(self):
        # No job, legacy job without translation_progress, and unsupported job types return progress=null without warnings.
        for job_doc in (
            None,
            {"type": "translate", "state": "running", "message": SECRET},
            {"type": "prepare", "state": "running", "translation_progress": make_tp()},
            {"type": "read", "state": "running", "translation_progress": make_tp()},
            {"type": "figure-images", "state": "running", "translation_progress": {"v": "bad"}},
        ):
            job_path = self.ws / "job.json"
            if job_doc is None:
                job_path.unlink(missing_ok=True)
            else:
                save(job_path, job_doc)
            data = self.call("status", PID, "--progress")
            self.assertIsNone(data["progress"])
            self.assertEqual(self.warnings, [])

        # Properly finalized terminal and confirm states stay frozen even when wall clock advances.
        for state in ("confirm", "done", "partial", "error", "cancelled"):
            save(self.ws / "job.json", {
                "type": "translate",
                "state": state,
                "translation_progress": make_tp(
                    phase=state, active_pages=[], batches=[], waiting_for_model=False,
                    elapsed_seconds=45, seconds_since_progress=12,
                ),
            })
            with patch("easyread.app.agent_progress.time.time", return_value=1_700_099_999.0):
                prog = self.call("status", PID, "--progress")["progress"]
            self.assertEqual(prog["phase"], state)
            self.assertEqual((prog["active_pages"], prog["active_batches"], prog["batches"]), ([], 0, []))
            self.assertIs(prog["waiting_for_model"], False)
            self.assertEqual((prog["elapsed_seconds"], prog["seconds_since_progress"]), (45, 12))

        # Terminal/queued counterexamples with stale running fields enforce lifecycle-first and never tick live.
        for state in ("queued", "done", "cancelled", "confirm"):
            save(self.ws / "job.json", {
                "type": "translate",
                "state": state,
                "translation_progress": make_tp(
                    phase="translating",
                    active_pages=[1, 2],
                    batches=[{"pages": [1, 2], "phase": "translating", "waiting_for_model": True}],
                    waiting_for_model=True,
                ),
            })
            with patch("easyread.app.agent_progress.time.time", return_value=1_700_000_500.0):
                prog = self.call("status", PID, "--progress")["progress"]
            self.assertEqual(self.warnings, [])
            self.assertEqual(prog["phase"], state)
            self.assertEqual((prog["active_pages"], prog["active_batches"], prog["batches"]), ([], 0, []))
            self.assertIs(prog["waiting_for_model"], False)
            self.assertIsNone(prog["elapsed_seconds"])
            self.assertIsNone(prog["seconds_since_progress"])

        # Independent boundary/figure phases allow batches=[] with non-empty active_pages and waiting_for_model=None.
        save(self.ws / "job.json", {
            "type": "translate",
            "state": "running",
            "translation_progress": make_tp(
                phase="translating_figures", active_pages=[2], batches=[], waiting_for_model=None,
            ),
        })
        with patch("easyread.app.agent_progress.time.time", return_value=1_700_000_050.0):
            prog = self.call("status", PID, "--progress")["progress"]
        self.assertEqual(prog["phase"], "translating_figures")
        self.assertEqual((prog["active_pages"], prog["active_batches"], prog["batches"]), ([2], 0, []))
        self.assertIsNone(prog["waiting_for_model"])

    def test_malformed_optional_records_degrade_safely_without_affecting_guards(self):
        malformed_cases = [
            None,
            [],
            make_tp(v=2),
            make_tp(v=True),
            make_tp(phase="custom_free_text"),
            make_tp(phase="done"),  # non-running phase while job.state == running
            make_tp(active_pages=[True]),
            make_tp(active_pages=[1, 1]),
            make_tp(active_pages=[99]),  # not in paper pages
            make_tp(batches=[{"pages": [1, 2], "phase": "translating", "waiting_for_model": True, "extra": SECRET}]),
            make_tp(batches=[{"pages": [1], "phase": "preparing", "waiting_for_model": False}]),
            make_tp(batches=[{"pages": [1, 2], "phase": "translating", "waiting_for_model": True}], waiting_for_model=False),
            make_tp(phase="preparing", active_pages=[1], batches=[]),
            make_tp(elapsed_seconds=True),
            make_tp(elapsed_seconds=-1),
            make_tp(started_at="2026-12-30T00:00:00"),  # missing timezone
            {**make_tp(), "leak": SECRET},
        ]
        for bad_tp in malformed_cases:
            with self.subTest(bad_tp=bad_tp):
                save(self.ws / "job.json", {"type": "translate", "state": "running", "translation_progress": bad_tp})
                data = self.call("status", PID, "--progress")
                self.assertIsNone(data["progress"])
                self.assertEqual(self.warnings, [{"code": "PROGRESS_UNAVAILABLE"}])

        # Non-finite JSON number inside optional translation_progress degrades to PROGRESS_UNAVAILABLE, not crash.
        (self.ws / "job.json").write_text(
            '{"type":"translate","state":"running","translation_progress":{"v":1,"seq":1,"phase":"preparing",'
            '"active_pages":[],"batches":[],"waiting_for_model":false,"elapsed_seconds":NaN}}',
            encoding="utf-8",
        )
        data = self.call("status", PID, "--progress")
        self.assertIsNone(data["progress"])
        self.assertEqual(self.warnings, [{"code": "PROGRESS_UNAVAILABLE"}])

        # Corrupted translation_progress in valid JSON must never disable check_idle (BUSY guard) or corrupt read guards.
        save(self.ws / "job.json", {"type": "translate", "state": "running", "translation_progress": {"v": 999, "bad": SECRET}})
        save(self.settings, {"engine": "claude", "claude": {"command": "fake"}})
        self.call("translate", PID, error="BUSY")
        guard = self.call("read", PID, "--consistent")["guard"]
        self.assertNotIn("progress", guard)
        self.call("discuss", PID, "--action", "summary",
                  stdin=compact({"body": "summary", "guards": [guard]}).encode(), error="BUSY")

        # Unreadable job.json or invalid base job fields still fail with UNSUPPORTED_DATA (exit 5).
        save(self.ws / "job.json", {"type": "translate", "state": "bogus", "translation_progress": make_tp()})
        self.call("status", PID, "--progress", error="UNSUPPORTED_DATA")

    def test_concurrent_file_version_change_retries_once_then_fails_retryable(self):
        save(self.ws / "job.json", {
            "type": "translate",
            "state": "running",
            "translation_progress": make_tp(phase="preparing", active_pages=[], batches=[], waiting_for_model=False),
        })
        from easyread.library import store
        real_version = store.file_version

        # Changes once during attempt 0, stable on attempt 1 -> succeeds with attempt 1 data and clean warnings.
        calls = 0

        def flip_once(path):
            nonlocal calls
            v = real_version(path)
            if path == self.ws / "job.json":
                calls += 1
                if calls == 2:
                    return v + "-changed"
            return v

        with patch("easyread.app.agent_progress.file_version", side_effect=flip_once), \
                patch("easyread.app.agent_progress.time.time", return_value=1_700_000_010.0):
            data = self.call("status", PID, "--progress")
        self.assertEqual(data["progress"]["phase"], "preparing")
        self.assertEqual(self.warnings, [])
        self.assertEqual(calls, 4)

        # Changes on both attempts -> INTERNAL (exit 5, retryable=True), no speculative data.
        tick = 0

        def always_changing(path):
            nonlocal tick
            tick += 1
            return f"v-{tick}"

        with patch("easyread.app.agent_progress.file_version", side_effect=always_changing):
            self.call("status", PID, "--progress", error="INTERNAL", retryable=True)


if __name__ == "__main__":
    unittest.main()
