"""高清原图只读取已保存的裁剪框，页码可以与图注不同。"""
import io
import os
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from pypdf import PdfReader, PdfWriter

from easyread.library.library import pdf_digest
from easyread.library.store import Workspace, write_json_atomic
from easyread.pdf import figure_view, figures
from scripts.smoke_backend import probe_pdf


class FigureViewTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.ws = Workspace(Path(temp.name))
        pdf = PdfWriter()
        pdf.add_blank_page(width=612, height=792)
        pdf.add_page(PdfReader(io.BytesIO(probe_pdf())).pages[0])
        with self.ws.source_pdf.open("wb") as stream:
            pdf.write(stream)
        block = {"id": "fig1", "type": "figure", "page": 1}
        meta = {"source_sha256": pdf_digest(self.ws.source_pdf)}
        write_json_atomic(self.ws.paper_path, {"meta": meta, "blocks": [block]})
        write_json_atomic(self.ws.root / "layout.json", {"fig1": {"page": 2, "box": [.06, .05, .64, .19]}})
        self.assertEqual(figures.fill(self.ws), 1)
        self.src = self.ws.load("paper")["blocks"][0]["src"]

    def test_zoom_after_sync_uses_the_actual_crop_page(self):
        stat = self.ws.source_pdf.stat()
        os.utime(self.ws.source_pdf, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10_000_000_000))
        self.assertEqual(figures.fill(self.ws), 0)
        before = self.ws.load("paper")
        with Image.open(io.BytesIO(figure_view.variant(self.ws, self.src, 2048))) as image:
            self.assertAlmostEqual(image.width, 2048, delta=2)
            self.assertLess(image.convert("L").getextrema()[0], 128)
        self.assertEqual(self.ws.load("paper"), before)

    def test_rejects_unknown_crops_translated_images_and_unbounded_sizes(self):
        for src, width in [("figures/crop-1-unknown.webp", 2048), (self.src, 99999),
                           ("figures/translated-example.webp", 2048), ("source.pdf", 1024)]:
            with self.subTest(src=src, width=width), self.assertRaises(ValueError):
                figure_view.variant(self.ws, src, width)
