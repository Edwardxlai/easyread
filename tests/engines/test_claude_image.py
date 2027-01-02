import io
import json
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from easyread.engines import claude_image, engines, usage
from tests.engines.test_image_edit import png


class ClaudeImageTest(unittest.TestCase):
    def setUp(self):
        self.cancel = threading.Event()
        for replacement in (patch.object(engines, "claude_path", return_value="claude"),
                            patch.object(engines, "_popen", side_effect=self.popen)):
            replacement.start()
            self.addCleanup(replacement.stop)

    def popen(self, args, cwd):
        self.args, self.root = args, Path(cwd)

    def edit(self, work, meter=None, **options):
        def communicate(proc, prompt, timeout, cancel):
            self.prompt = prompt
            work()
            return json.dumps({"type": "result", "subtype": "success", "result": "I could not do it",
                               "usage": {"input_tokens": 40, "output_tokens": 10}})
        with patch.object(engines, "_communicate", side_effect=communicate):
            return claude_image.edit(options, png(), "Translate labels", self.cancel, meter)

    def option(self, name):
        return self.args[len(self.args) - self.args[::-1].index(name)]

    def test_the_edited_picture_comes_back_and_the_folder_is_removed(self):
        meter = usage.Meter("claude")
        result = self.edit(lambda: (self.root / "result.png").write_bytes((self.root / "source.png").read_bytes()),
                           meter, model="chosen-model")
        with Image.open(io.BytesIO(result)) as image:
            self.assertEqual(image.format, "WEBP")
        self.assertIn("chosen-model", self.args)
        self.assertTrue(self.prompt.startswith("Translate labels"))
        self.assertEqual(meter.snapshot()["calls"], 1)
        self.assertFalse(self.root.exists())

    def test_commands_can_only_run_in_a_closed_sandbox(self):
        with self.assertRaises(engines.EngineError):
            self.edit(lambda: None, extra_args=["--settings", "{}", "--permission-mode", "bypassPermissions"])
        settings = json.loads(self.option("--settings"))
        sandbox = settings["sandbox"]
        self.assertTrue(sandbox["enabled"] and sandbox["failIfUnavailable"] and sandbox["network"]["strictAllowlist"])
        self.assertFalse(sandbox["allowUnsandboxedCommands"])
        self.assertEqual(sandbox["network"]["deniedDomains"], ["*"])
        self.assertEqual(settings["permissions"]["ask"], ["Bash"])
        self.assertTrue(settings["permissions"]["blockReadsOutsideWorkingDirectories"])
        self.assertEqual(self.option("--permission-mode"), "dontAsk")
        self.assertEqual(self.option("--tools"), "Bash,Read")
        self.assertEqual(self.option("--allowedTools"), "Read")

    def test_a_missing_or_wrong_picture_is_an_error(self):
        def wrong_size():
            Image.new("RGB", (3, 3)).save(self.root / "result.png")

        def link():
            (self.root / "result.png").symlink_to(self.root / "source.png")

        for work in (lambda: None, wrong_size, link):
            with self.subTest(work=work), self.assertRaises(engines.EngineError):
                self.edit(work)
            self.assertFalse(self.root.exists())

    def test_cancelled_call_never_starts_claude(self):
        self.cancel.set()
        with self.assertRaises(engines.Cancelled):
            self.edit(lambda: None)
        self.assertFalse(hasattr(self, "root"))
