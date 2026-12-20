from contextlib import nullcontext
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

from easyread.chat import chat, pdf_context


class NativePdfContextTest(TestCase):
    def setUp(self):
        self.ws = SimpleNamespace(source_pdf="source.pdf", load=lambda _: {"meta": {"pdf": "source.pdf", "native_pdf": True}})
        self.pages = [MagicMock() for _ in range(6)]
        for n, page in enumerate(self.pages, 1):
            page.get_textpage.return_value.get_text_bounded.return_value = f"marker{n}"
        pdf = patch.object(pdf_context, "open_pdf", return_value=nullcontext(self.pages))
        self.open = pdf.start()
        self.addCleanup(pdf.stop)

    def test_selection_and_adjacent_pages_only(self):
        text = chat._context(self.ws, "pdf-3", "sample", [{"anchor": "pdf-4"}])
        self.assertIn("sample", text)
        for n, page in enumerate(self.pages, 1):
            expected = int(2 <= n <= 5)
            self.assertEqual(text.count(f"marker{n}"), expected)
            self.assertEqual(page.get_textpage.call_count, expected)

    def test_edges_and_invalid_anchors(self):
        self.assertEqual(pdf_context.page_context(self.ws, ["pdf--1", "pdf-0", "head", "pdf-1/2", None]), [])
        self.open.assert_not_called()
        text = "\n".join(pdf_context.page_context(self.ws, ["pdf-1", "pdf-6", "pdf-999"]))
        self.assertEqual(text.count("marker"), 4)
        self.assertNotIn("marker3", text)
        self.assertNotIn("marker4", text)

    def test_budget_and_missing_file(self):
        for page in self.pages:
            page.get_textpage.return_value.get_text_bounded.return_value = "x" * 20000
        text = "".join(pdf_context.page_context(self.ws, ["pdf-2", "pdf-5"]))
        self.assertEqual(text.count("x"), 18000)
        self.open.side_effect = FileNotFoundError
        self.assertIn("kept quote", chat._context(self.ws, "pdf-3", "kept quote"))
