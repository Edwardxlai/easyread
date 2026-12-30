"""Read-only projection of optional translation progress in agent status."""
from itertools import count
from unittest.mock import patch

from tests.test_agent_cli import PID, SECRET, Sandbox, save, snapshot


class AgentProgressContract(Sandbox):
    def setUp(self):
        super().setUp()
        self.paper['translation'] = dict(done_pages=[1, 2], en_pages=[2])
        self.seed()
        self.job = self.ws / 'job.json'
        self.progress = dict(v=1, seq=3, run_id=SECRET, phase='translating',
                             active_pages=[2], waiting_for_model=True,
                             batches=[dict(pages=[2], phase='translating', waiting_for_model=True)],
                             started_at='2023-11-14T22:13:20Z', last_progress_at='2023-11-14T22:16:40Z')

    def write_job(self, state='running', **changes):
        save(self.job, dict(type='translate', state=state, done=99, total=100, message=SECRET,
                            translation_progress={**self.progress, **changes}))

    def progress_status(self):
        return self.call('status', PID, '--progress')['progress']

    def test_running_counts_use_paper_not_job_and_only_expose_public_fields(self):
        self.write_job()
        before = snapshot(self.home)
        with patch('easyread.app.agent_progress.time.time', return_value=1_700_000_312.8):
            self.assertEqual(self.progress_status(), dict(
                phase='translating', total_pages=2, translated_pages=1, active_pages=[2],
                active_batches=1, batches=self.progress['batches'], waiting_for_model=True,
                elapsed_seconds=312, seconds_since_progress=112))
        self.assertEqual(snapshot(self.home), before)

    def test_clock_rollback_and_stale_running_snapshot(self):
        self.write_job()
        with patch('easyread.app.agent_progress.time.time', return_value=1_700_000_100):
            live = self.progress_status()
        self.assertIsNone(live['elapsed_seconds'])
        self.assertIsNone(live['seconds_since_progress'])
        self.write_job(state='cancelled')
        stopped = self.progress_status()
        self.assertEqual(stopped['phase'], 'cancelled')
        self.assertEqual(stopped['active_pages'], [])
        self.assertFalse(stopped['waiting_for_model'])
        self.assertIsNone(stopped['elapsed_seconds'])

    def test_bad_progress_is_optional_but_busy_guard_still_applies(self):
        for changes in (dict(v=999), dict(active_pages=[99]), dict(extra=SECRET)):
            self.write_job(**changes)
            base = self.call('status', PID)
            self.assertNotIn('progress', base)
            self.assertEqual(self.warnings, [])
            self.assertEqual(self.call('status', PID, '--progress'), dict(base, progress=None))
            self.assertEqual(self.warnings, [dict(code='PROGRESS_UNAVAILABLE')])
        save(self.settings, dict(engine='claude'))
        self.call('translate', PID, error='BUSY')

    def test_unstable_snapshot_is_retryable(self):
        self.write_job()
        with patch('easyread.app.agent_progress.file_version', side_effect=count()):
            self.call('status', PID, '--progress', error='INTERNAL', retryable=True)
