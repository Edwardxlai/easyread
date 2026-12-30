"""A tab may reload its language just as a note-save response is delivered."""
import unittest
from unittest.mock import Mock

from easyread.server.server import Handler


class ReaderReload(unittest.TestCase):
    def test_closed_tab_does_not_trigger_a_second_response(self):
        for exc in (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            for stage in ("end_headers", "wfile.write"):
                with self.subTest(error=exc, stage=stage):
                    response = Mock(command="POST", close_connection=False)
                    response.configure_mock(**{stage + ".side_effect": exc()})
                    Handler._send(response, 200, b"{}", "application/json")
                    self.assertTrue(response.close_connection)
                    response.send_response.assert_called_once_with(200)

    def test_unrelated_errors_are_still_visible(self):
        response = Mock(command="POST")
        response.wfile.write.side_effect = OSError("unexpected")
        with self.assertRaisesRegex(OSError, "unexpected"):
            Handler._send(response, 200, b"{}", "application/json")
