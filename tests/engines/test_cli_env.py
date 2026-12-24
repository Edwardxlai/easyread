import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from easyread.engines import engines


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux dynamic linker environment")
class CliEnvTest(unittest.TestCase):
    def test_external_cli_library_path(self):
        bundled = "/tmp/_MEI-test:/app/lib"
        for frozen, original, expected in [(True, "/app/lib", "/app/lib"), (True, None, "unset"),
                                           (False, "/app/lib", bundled)]:
            with self.subTest(frozen=frozen, original=original), patch.dict(os.environ), \
                    patch.object(sys, "frozen", frozen, create=True):
                os.environ["LD_LIBRARY_PATH"] = bundled
                if original is None:
                    os.environ.pop("LD_LIBRARY_PATH_ORIG", None)
                else:
                    os.environ["LD_LIBRARY_PATH_ORIG"] = original
                with engines._popen(["/bin/sh", "-c", 'printf %s "${LD_LIBRARY_PATH-unset}"'], Path.cwd()) as proc:
                    stdout, stderr = proc.communicate(timeout=5)
                self.assertEqual(proc.returncode, 0, stderr)
                self.assertEqual(stdout, expected)
                self.assertEqual(os.environ["LD_LIBRARY_PATH"], bundled)
