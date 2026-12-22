import io
import json
import os
import tempfile
import threading
from contextlib import ExitStack
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

from PIL import Image
from pypdf import PdfReader, PdfWriter

from easyread.library.library import pdf_digest
from easyread.library.store import Workspace, write_json_atomic
from easyread.pdf import figure_layers, figure_view, figures
from easyread.translate import figure_images, figure_labels
from scripts.smoke_backend import probe_pdf


class FigureLabelsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.ws = Workspace(Path(temp.name))
        self.pdf = probe_pdf()
        self.ws.source_pdf.write_bytes(self.pdf)
        box = [.06, .05, .64, .19]
        self.block = dict(id="fig1", page=1, type="figure", abox=box, src=figures.crop(self.ws.root, 1, box))
        self.cfg = {"engine": "openai", "openai": {"vision": False},
                    "figure_images": {"enabled": True, "provider": "api"}}

    def generate(self):
        write_json_atomic(self.ws.paper_path, {"meta": {"target": "zh"}, "blocks": [self.block]})
        with patch.object(figure_images.image_edit, "edit") as api, patch.object(figure_images.codex_image, "edit") as codex:
            result = figure_images.generate(self.ws, self.cfg, {1}, threading.Event(), lambda msg: None)
        api.assert_not_called()
        codex.assert_not_called()
        self.assertEqual(self.ws.source_pdf.read_bytes(), self.pdf)
        return result, self.ws.load("paper")["blocks"][0].get("translated_image")

    def _cross_page_crop(self):
        writer = PdfWriter()
        writer.add_blank_page(width=612, height=792)
        writer.add_page(PdfReader(io.BytesIO(self.pdf)).pages[0])
        with self.ws.source_pdf.open("wb") as stream:
            writer.write(stream)
        box = self.block["abox"]
        meta = {"target": "zh", "source_sha256": pdf_digest(self.ws.source_pdf)}
        write_json_atomic(self.ws.paper_path, {"meta": meta, "blocks": [{"id": "fig1", "type": "figure", "page": 1}]})
        write_json_atomic(self.ws.root / "layout.json", {"fig1": {"page": 2, "box": box}})
        self.assertEqual(figures.fill(self.ws), 1)
        return self.ws.load("paper")["blocks"][0]

    def test_hd_and_label_translation_follow_the_page_of_the_saved_crop(self):
        block = self._cross_page_crop()
        self.assertEqual(figure_layers.texts(self.ws, block), ["EasyRead packaging smoke test."])
        data = figure_view.variant(self.ws, block["src"], 2048)
        with Image.open(io.BytesIO(data)) as image:
            self.assertLess(image.convert("L").getextrema()[0], 128)

    def test_synced_cross_page_translation_is_reused_and_still_zooms(self):
        block = self._cross_page_crop()
        with patch.object(figure_labels.engines, "run", return_value='{"0":"打包检查"}') as run:
            result = figure_images.generate(self.ws, self.cfg, {1}, threading.Event(), lambda msg: None)
            self.assertEqual(result["generated"], 1, result["failed"])
            asset = self.ws.load("paper")["blocks"][0]["translated_image"]
            self.assertEqual(asset["source"], block["src"])
            stat = self.ws.source_pdf.stat()
            os.utime(self.ws.source_pdf, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10_000_000_000))
            self.assertEqual(figures.fill(self.ws), 0)
            result = figure_images.generate(self.ws, self.cfg, {1}, threading.Event(), lambda msg: None)
            self.assertEqual(result, {"generated": 0, "skipped": 1, "failed": {}})
            run.assert_called_once()
        data = figure_view.variant(self.ws, asset["src"], 2048)
        self.assertEqual(ElementTree.fromstring(data)[-1].text, "打包检查")

    def test_text_engine_safe_svg_original_crop_and_hd(self):
        with patch.object(figure_labels.engines, "run", return_value='{"0":"打包测试 <a> &"}') as run:
            result, asset = self.generate()
        self.assertEqual(result["generated"], 1, result["failed"])
        self.assertFalse(run.call_args.args[3])
        self.assertIn("EasyRead packaging smoke test.", run.call_args.args[1])
        self.assertTrue(asset["src"].endswith(".svg"))
        self.assertEqual(len(asset["regions"]), 1)
        self.assertTrue(all(0 <= n <= 1 for n in asset["regions"][0][1]))
        svg = ElementTree.parse(self.ws.root / asset["src"]).getroot()
        self.assertEqual(svg[-1].text, "打包测试 <a> &")
        self.assertEqual(len(svg), 2)
        for source in (self.block, asset):
            data = figure_view.variant(self.ws, source["src"], 2048)
            if source is asset:
                self.assertEqual(ElementTree.fromstring(data)[-1].text, svg[-1].text)
            else:
                with Image.open(io.BytesIO(data)) as original:
                    self.assertAlmostEqual(original.width, 2048, delta=2)
        with self.assertRaises(ValueError):
            figure_view.variant(self.ws, "other.pdf", 2048)

    def test_exact_translation_and_correction_are_reused_without_a_model(self):
        self.block.update(image_en="EasyRead packaging smoke test.", image_zh="测试")
        write_json_atomic(self.ws.reader_path, {"edits": {"fig1#image": {"zh": "打包检查"}}})
        with patch.object(figure_labels.engines, "run") as run:
            result, asset = self.generate()
        run.assert_not_called()
        self.assertEqual(result["generated"], 1, result["failed"])
        self.assertEqual(asset["labels"][self.block["image_en"]], "打包检查")

    def test_bad_model_results_never_trigger_image_generation(self):
        self.cfg["openai"]["vision"] = True
        for reply in ('{"0":"错误数字 123"}', '{}', '{"mode":"redraw","0":"bad"}', 'invalid'):
            with self.subTest(reply=reply), patch.object(figure_labels.engines, "run", return_value=reply) as run:
                result, asset = self.generate()
                self.assertIn("fig1", result["failed"])
                self.assertIsNone(asset)
                self.assertEqual(run.call_args.args[3], [self.ws.root / self.block["src"]])

    def run_one(self, cancel=None, manual=True):
        write_json_atomic(self.ws.paper_path, {"meta": {"target": "zh"}, "blocks": [self.block]})
        return figure_images.generate(self.ws, self.cfg, {1}, cancel or threading.Event(), lambda msg: None,
                                      allow_no_text=manual)

    def test_missing_text_model_decision_or_unsafe_fit_use_one_configured_service(self):
        self.cfg["figure_images"].update(base_url="https://example.test/v1", model="editor")
        for reason in ("missing", "redraw", "layout"):
            with self.subTest(reason=reason), ExitStack() as stack:
                api = stack.enter_context(patch.object(figure_images.image_edit, "edit", return_value=b"saved"))
                other = stack.enter_context(patch.object(figure_images.codex_image, "edit"))
                reply = '{"mode":"redraw"}' if reason == "redraw" else json.dumps({"0": "测试" * 80})
                run = stack.enter_context(patch.object(figure_labels.engines, "run", return_value=reply))
                if reason == "missing":
                    stack.enter_context(patch.object(figure_layers, "texts", return_value=[]))
                result = self.run_one()
                self.assertEqual(run.call_count, 0 if reason == "missing" else 1)
                self.assertEqual(result["generated"], 1, result)
                api.assert_called_once()
                other.assert_not_called()
                asset = self.ws.load("paper")["blocks"][0]["translated_image"]
                self.assertTrue(asset["src"].endswith(".webp"))
                self.assertNotIn("labels", asset)

    def test_background_job_skips_images_without_any_text(self):
        self.block["abox"] = [0, .5, 1, .9]
        self.cfg["figure_images"]["provider"] = "codex"
        with patch.object(figure_labels.engines, "run") as run:
            result, asset = self.generate()
        run.assert_not_called()
        self.assertEqual(result["skipped"], 1)
        self.assertIsNone(asset)

    def test_no_redraw_after_cancellation_or_recrop_during_model_call(self):
        self.cfg["figure_images"]["provider"] = "codex"
        for action in ("cancel", "recrop"):
            cancel = threading.Event()
            def decide(*args):
                if action == "cancel":
                    cancel.set()
                else:
                    self.ws.update("paper", lambda p: p["blocks"][0].update(src="changed.webp"))
                return '{"mode":"redraw"}'

            with self.subTest(action=action), patch.object(figure_labels.engines, "run", side_effect=decide), \
                    patch.object(figure_images.codex_image, "edit") as draw:
                self.assertEqual(self.run_one(cancel)["generated"], 0)
                draw.assert_not_called()
                self.assertNotIn("translated_image", self.ws.load("paper")["blocks"][0])

    def test_syntax_in_a_diagram_stays_untouched_around_translated_text(self):
        rows = [[{"text": s}] for s in ("<think>", "Pick up the saw", "</think>", "0.75")]
        with patch.object(figure_layers, "_rows", return_value=rows):
            self.assertEqual(figure_layers.texts(self.ws, self.block), ["Pick up the saw"])
