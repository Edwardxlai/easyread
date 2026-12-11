import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from easyread.library import store


class AtomicWriteTempNameTest(unittest.TestCase):
    """On Windows with Python 3.12 time.monotonic_ns() ticks every ~15.6 ms,
    so the clock must not be what makes a temp file name unique."""

    def test_temp_names_differ_when_clock_does_not_advance(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / 'data.json'
            names = []
            real_replace = store.os.replace

            def spy(src, dst):
                names.append(Path(src).name)
                return real_replace(src, dst)

            with patch.object(store.time, 'monotonic_ns', return_value=5592984000000), \
                    patch.object(store.os, 'replace', side_effect=spy):
                store.write_json_atomic(target, {'n': 1})
                store.write_json_atomic(target, {'n': 2})
            self.assertEqual(len(names), 2)
            self.assertNotEqual(names[0], names[1])
            self.assertEqual(json.loads(target.read_text(encoding='utf-8')), {'n': 2})
            self.assertEqual([p.name for p in Path(temp).iterdir()], ['data.json'])

    def test_concurrent_writes_in_one_clock_tick_all_succeed(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / 'pdf-xrefs.json'
            barrier = threading.Barrier(4)
            real_replace = store.os.replace
            errors = []

            waited = threading.local()

            def replace_after_all_wrote(src, dst):
                # 让四个线程都写完临时文件后再一起替换，复现同一时钟刻度内的重叠。
                # 只在每个线程的第一次调用时等待：Windows 上 PermissionError 会触发重试，重试不能再卡在屏障上。
                if not getattr(waited, 'done', False):
                    waited.done = True
                    barrier.wait(timeout=10)
                return real_replace(src, dst)

            def write():
                try:
                    store.write_json_atomic(target, {'links': list(range(50))})
                except Exception as exc:
                    errors.append(exc)

            with patch.object(store.time, 'monotonic_ns', return_value=5592984000000), \
                    patch.object(store.os, 'replace', side_effect=replace_after_all_wrote):
                threads = [threading.Thread(target=write) for _ in range(4)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join()
            self.assertEqual(errors, [])
            self.assertEqual(json.loads(target.read_text(encoding='utf-8')), {'links': list(range(50))})
            self.assertEqual([p.name for p in Path(temp).iterdir()], ['pdf-xrefs.json'])

    def test_plain_write_replaces_atomically_and_leaves_no_temp_file(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / 'data.json'
            target.write_text('{"old": true}', encoding='utf-8')
            store.write_json_atomic(target, {'名称': '值'})
            self.assertEqual(target.read_text(encoding='utf-8'), '{\n "名称": "值"\n}\n')
            self.assertEqual([p.name for p in Path(temp).iterdir()], ['data.json'])


if __name__ == '__main__':
    unittest.main()
