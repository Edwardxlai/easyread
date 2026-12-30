"""A background reader flush must not undo a just-saved interface language."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from easyread.app import prefs


class ConcurrentPreferences(unittest.TestCase):
    def test_reader_settings_and_ui_language_both_survive(self):
        with tempfile.TemporaryDirectory() as home:
            path = Path(home) / "prefs.json"
            with patch.object(prefs, "path", return_value=path):
                prefs.save({"ui": {"lang": "vi"}, "reader": {"theme": "sepia"}})
                jobs = [
                    {"ui": {"lang": "th"}},
                    {"ui": {"keys_on": True}},
                    {"reader": {"mode": "bi"}},
                    {"reader": {"biOrder": "original"}},
                ]
                barrier = threading.Barrier(len(jobs), timeout=10)
                read_json = prefs.read_json

                def slow_read(*args, **kwargs):
                    data = read_json(*args, **kwargs)
                    time.sleep(0.025)
                    return data

                def flush(obj):
                    barrier.wait()
                    prefs.save(obj)

                with patch.object(prefs, "read_json", side_effect=slow_read):
                    with ThreadPoolExecutor(max_workers=len(jobs)) as workers:
                        list(workers.map(flush, jobs))
                self.assertEqual(prefs.load(), {
                    "ui": {"lang": "th", "keys_on": True},
                    "reader": {"theme": "sepia", "mode": "bi", "biOrder": "original"},
                })
                self.assertEqual(list(Path(home).iterdir()), [path])
