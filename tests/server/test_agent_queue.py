"""Frozen Agent pages through enqueue, worker restart and page-cap confirmation."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from easyread.library.library import Library
from easyread.library.store import Workspace, write_json_atomic
from easyread.server.jobs import Jobs
from easyread.translate import translate_api, translation_plan


class AgentQueueTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lib = Library(Path(tmp.name))
        self.ws = Workspace(self.lib.root / "0123456789ab")
        self.ws.root.mkdir()
        self.path = self.ws.root / "job.json"
        write_json_atomic(self.ws.paper_path, {
            "meta": {"pages": [{"n": n} for n in range(1, 11)], "page_count": 10},
            "translation": {"done_pages": [1, 3], "en_pages": [3]},
        })
        self.cfg = {"engine": "codex", "page_cap": 6, "target": "fr"}
        for p in (patch("easyread.server.jobs.threading.Thread.start"),
                  patch("easyread.server.jobs.config.load", return_value=self.cfg),
                  patch("easyread.chat.category_suggestions.after_translation")):
            p.start()
            self.addCleanup(p.stop)
        translate = patch("easyread.server.jobs.translate.translate_pages", return_value={})
        self.translate = translate.start()
        self.addCleanup(translate.stop)
        self.jobs = Jobs(self.lib)

    def enqueue(self):
        self.jobs.enqueue(self.ws, pages=[2, 3, 7, 9], cap_check=True, target="fr",
                          agent_check=lambda job: translation_plan.settings_revision(self.cfg, "fr"))

    def process(self):
        self.jobs._process_bulk(self.jobs.bulk.get_nowait())
        return self.ws.load("job")

    def snapshot(self):
        return self.path.read_bytes(), self.path.stat().st_mtime_ns

    def test_new_plan_resets_manual_options_and_next_manual_task_can_retranslate(self):
        write_json_atomic(self.path, {"state": "done", "retranslate_revisions": {"2": 0}, "confirmed": True,
                                      "sentence_pages": [7], "translation_extra": "old", "read": True})
        self.enqueue()
        job = self.ws.load("job")
        self.assertEqual((job["type"], job["state"], job["pages"]), ("translate", "queued", [2, 3, 7, 9]))
        self.assertTrue(job["agent_plan"] and job["cap_check"] and job["translate"])
        self.assertFalse(job["confirmed"] or job["read"] or job["translation_extra"])
        self.assertNotIn("sentence_pages", job)
        self.assertNotIn("retranslate_revisions", job)
        self.assertEqual(self.process()["state"], "done")
        translate_api.enqueue(self.jobs, self.ws, {"pages": [1]})
        manual = self.ws.load("job")
        self.assertNotIn("agent_plan", manual)
        self.assertNotIn("agent_settings_revision", manual)
        self.assertEqual(manual["retranslate_revisions"], {"1": 0})

    def test_failed_persistence_does_not_publish_to_worker(self):
        with patch("easyread.library.store.write_json_atomic", side_effect=PermissionError), self.assertRaises(PermissionError):
            self.enqueue()
        self.assertFalse(self.path.exists())
        self.assertTrue(self.jobs.bulk.empty())

    def test_restart_only_skips_translations_and_never_recomputes_scope(self):
        self.enqueue()
        self.jobs._write(self.ws, state="running")
        self.ws.update("paper", lambda p: p["translation"].update(done_pages=[1, 2, 3, 7], boundary_pending=[6]))
        self.jobs = Jobs(self.lib)
        self.assertEqual(self.process()["state"], "done")
        self.assertEqual(self.translate.call_args.args[2], [3, 9])

    def test_restart_stops_changed_engine_and_preserves_prior_usage(self):
        self.enqueue()
        self.jobs._write(self.ws, state="running", usage={"calls": 1})
        self.cfg["engine"] = "none"
        self.assertTrue(Jobs(self.lib).bulk.empty())
        job = self.ws.load("job")
        self.assertTrue(job["agent_plan_invalidated"])
        self.assertEqual(job["usage"], {"calls": 1})
        self.translate.assert_not_called()

    def test_restart_rejects_legacy_plan_without_settings_revision(self):
        self.enqueue()
        self.ws.update("job", lambda j: j.pop("agent_settings_revision"))
        self.assertTrue(Jobs(self.lib).bulk.empty())
        job = self.lib.summary(self.ws)["job"]
        self.assertEqual(job["state"], "error")
        self.assertIn("重新预检", job["error"] or job["message"])

    def test_confirmation_cannot_approve_changed_figure_settings(self):
        self.enqueue()
        self.cfg["page_cap"] = 2
        waiting = self.process()
        self.cfg["figure_images"] = {"enabled": True, "provider": "api", "api_key": "private"}
        with self.assertRaisesRegex(ValueError, "重新预检"):
            translate_api.enqueue(self.jobs, self.ws, {"scope": "range:1-3", "confirm_updated": waiting["updated"]})
        self.assertEqual(self.ws.load("job")["state"], "error")
        self.assertTrue(self.jobs.bulk.empty())
        self.translate.assert_not_called()

    def test_worker_rechecks_codex_redraw_model_after_confirmation(self):
        self.cfg.update(engine="claude", claude={}, codex={"model": "approved"},
                        figure_images={"enabled": True, "provider": "codex"})
        self.enqueue()
        self.cfg["page_cap"] = 2
        waiting = self.process()
        translate_api.enqueue(self.jobs, self.ws, {"confirmed": True, "confirm_updated": waiting["updated"]})
        self.cfg["codex"] = {"model": "changed"}
        self.assertTrue(self.process()["agent_plan_invalidated"])
        self.translate.assert_not_called()

    def test_missing_frozen_pages_cannot_resume_as_full_paper(self):
        self.enqueue()
        self.jobs._write(self.ws, pages=None)
        self.jobs = Jobs(self.lib)
        with patch("easyread.server.jobs.log.exception"), patch("easyread.server.jobs.translate.journal"):
            self.assertEqual(self.process()["state"], "error")
        self.translate.assert_not_called()

    def test_shrinking_twice_keeps_cap_target_and_only_translates_remaining_intersection(self):
        self.enqueue()
        self.cfg.update(page_cap=3, target="de")
        waiting = self.process()
        self.assertEqual(waiting["state"], "confirm")
        self.cfg["page_cap"] = 1
        translate_api.enqueue(self.jobs, self.ws, {"scope": "range:1-3", "confirm_updated": waiting["updated"]})
        narrowed = self.process()
        self.assertEqual((narrowed["state"], narrowed["pages"]), ("confirm", [2, 3]))
        self.assertTrue(narrowed["cap_check"] and narrowed["agent_plan"])
        self.translate.assert_not_called()
        self.ws.update("paper", lambda p: p["translation"].update(done_pages=[1, 2, 3]))
        translate_api.enqueue(self.jobs, self.ws, {"confirmed": True, "scope": "all", "pages": [1, 2, 3, 7]})
        self.assertNotIn("retranslate_revisions", self.ws.load("job"))
        self.assertEqual(self.process()["state"], "done")
        self.assertEqual(self.translate.call_args.args[1]["target"], "fr")
        self.assertEqual(self.translate.call_args.args[2], [3])

    def test_stale_or_diverted_confirmation_cannot_queue_work(self):
        self.enqueue()
        self.cfg["page_cap"] = 2
        waiting = self.process()
        before = self.snapshot()
        for body in ({"failed": True}, {"boundaries": True}, {"en": True}, {"scope": "range:1-1"},
                     {"confirmed": True, "confirm_updated": "previous"}):
            with self.assertRaises(ValueError):
                translate_api.enqueue(self.jobs, self.ws, body)
            self.assertEqual(self.snapshot(), before)
        confirm = {"confirmed": True, "confirm_updated": waiting["updated"]}
        enqueue = self.jobs.enqueue

        def cancel_then_enqueue(*args, **kwargs):
            self.jobs.cancel(self.ws.id)
            enqueue(*args, **kwargs)

        with patch.object(self.jobs, "enqueue", side_effect=cancel_then_enqueue), self.assertRaises(ValueError):
            translate_api.enqueue(self.jobs, self.ws, confirm)
        self.assertEqual(self.ws.load("job")["state"], "done")
        self.assertNotIn("agent_plan", self.ws.load("job"))
        with self.assertRaises(ValueError):
            translate_api.enqueue(self.jobs, self.ws, confirm)
        self.assertTrue(self.jobs.bulk.empty())
