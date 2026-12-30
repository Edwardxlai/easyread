"""图块截图：按框重截、id 去重后才截、旧论文按定位补截，以及图内文字补译。"""
import hashlib
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from pypdf import PdfWriter
from PIL import Image

from easyread.engines import engines
from easyread.pdf import figures
from easyread.library import paperdata
from easyread.translate import figure_images, prompts, prompts_en, translate
from easyread.library.store import Workspace, write_json_atomic


class FigureTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.write_pdf()

    def write_pdf(self, width=100):
        writer = PdfWriter()
        writer.add_blank_page(width=width, height=100)
        writer.add_blank_page(width=100, height=100)
        writer.write(self.root / "source.pdf")

    def figure(self, box=None, page=1):
        return {"id": "fig1", "type": "figure", "page": page,
                "box": box or [.1, .1, .4, .4], "image_en": "Accuracy", "caption_en": "Figure 1"}

    def test_corrected_crop_changes_file_and_dimensions(self):
        a = self.figure()
        b = self.figure([.1, .1, .8, .8])
        with mock.patch.object(figures.pdfwork, "crop", wraps=figures.pdfwork.crop) as crop:
            figures.prepare_figures(self.root, [a, b], 2)
            figures.prepare_figures(self.root, [b], 2)
        self.assertEqual(crop.call_count, 2)
        self.assertNotEqual(a["src"], b["src"])
        self.assertEqual(b["abox"], [.1, .1, .8, .8])  # abox 跟着当前截图走
        with Image.open(self.root / a["src"]) as small, Image.open(self.root / b["src"]) as big:
            self.assertLess(small.width, big.width)

    def test_reused_id_on_another_page_cannot_share_crop(self):
        a, b = self.figure(), self.figure(page=2)
        figures.prepare_figures(self.root, [a, b], 2)
        self.assertNotEqual(a["src"], b["src"])

    def test_invalid_coordinates_and_pages_do_not_crop(self):
        for box in ([0, 0, float("nan"), 1], [0, 0, float("inf"), 1], [.8, 0, .2, 1]):
            self.assertIsNone(figures.figure_box(box))
        a = self.figure(page=0)
        a["src"] = "figures/old.webp"
        with mock.patch.object(figures.pdfwork, "crop") as crop:
            figures.prepare_figures(self.root, [a], 2)
        crop.assert_not_called()
        self.assertEqual(a["src"], "")
        self.assertNotIn("box", a)
        self.assertNotIn("abox", a)

    def test_failed_crop_drops_stale_source(self):
        a = self.figure()
        a["src"] = "figures/old.webp"
        with mock.patch.object(figures.pdfwork, "crop", side_effect=ValueError("bad crop")), mock.patch.object(figures.log, "exception"):
            figures.prepare_figures(self.root, [a], 2)
        self.assertEqual(a["src"], "")
        self.assertNotIn("box", a)

    def test_read_then_fill_keeps_image_and_user_edits(self):
        ws = Workspace(self.root)
        (self.root / "extract").mkdir()
        (self.root / "extract/page-001.txt").write_text("Accuracy", encoding="utf-8")
        write_json_atomic(self.root / "paper.json", {"meta": {"page_count": 2}, "blocks": [], "translation": {}})
        write_json_atomic(self.root / "reader.json", {"edits": {"fig1#image": {"zh": "my edit"}}})
        before = (self.root / "reader.json").read_bytes()
        cfg = {"engine": "openai", "openai": {"vision": False}}
        with mock.patch.object(engines, "run", return_value=json.dumps({"blocks": [self.figure()]})), mock.patch.object(translate, "_problems", return_value=[]), mock.patch.object(translate.pdfwork, "locate"):
            translate._one_batch(ws, cfg, [1], 2, threading.Event(), lambda *a: None, read=True)
        b = ws.load("paper")["blocks"][0]
        crop = b["src"]
        self.assertTrue((self.root / crop).is_file())
        self.assertIn("fig1#image", prompts_en.todo([b]))
        with mock.patch.object(engines, "run", return_value=json.dumps({"zh": {"fig1#image": "translated label", "fig1#caption": "translated caption"}})), mock.patch.object(translate, "_problems", return_value=[]):
            translate._fill_batch(ws, cfg, [1], threading.Event(), lambda *a: None)
        b = ws.load("paper")["blocks"][0]
        self.assertEqual(b["image_zh"], "translated label")
        self.assertEqual(b["src"], crop)
        self.assertEqual(ws.load("paper")["translation"]["en_pages"], [])
        self.assertEqual((self.root / "reader.json").read_bytes(), before)
        self.assertIn("Accuracy", prompts.retranslate(ws, "fig1#image", "")[0])
        paperdata.set_block_text(ws, "fig1#image", "revised")
        self.assertEqual(ws.load("paper")["blocks"][0]["image_zh"], "revised")

    def test_id_dedup_happens_before_crop(self):
        ws = Workspace(self.root)
        (self.root / "extract").mkdir()
        old = self.figure([.5, .5, .9, .9], page=2)
        old["src"] = "figures/kept.webp"
        write_json_atomic(self.root / "paper.json", {"meta": {"page_count": 2}, "blocks": [old], "translation": {}})
        cfg = {"engine": "openai", "openai": {"vision": False}}
        with mock.patch.object(engines, "run", return_value=json.dumps({"blocks": [self.figure()]})), mock.patch.object(translate, "_problems", return_value=[]), mock.patch.object(translate.pdfwork, "locate"):
            translate._one_batch(ws, cfg, [1], 2, threading.Event(), lambda *a: None)
        blocks = {b["id"]: b for b in ws.load("paper")["blocks"]}
        self.assertEqual(blocks["fig1"]["src"], "figures/kept.webp")
        self.assertTrue(blocks["fig1-2"]["src"].startswith("figures/crop-1-"))
        self.assertTrue((self.root / blocks["fig1-2"]["src"]).is_file())

    def test_retranslated_page_gets_fresh_crop(self):
        ws = Workspace(self.root)
        (self.root / "extract").mkdir()
        write_json_atomic(self.root / "paper.json", {"meta": {"page_count": 2}, "blocks": [], "translation": {}})
        cfg = {"engine": "openai", "openai": {"vision": False}}
        srcs = []
        for box in ([.1, .1, .4, .4], [.1, .1, .8, .8]):
            with mock.patch.object(engines, "run", return_value=json.dumps({"blocks": [self.figure(box)]})), mock.patch.object(translate, "_problems", return_value=[]), mock.patch.object(translate.pdfwork, "locate"):
                translate._one_batch(ws, cfg, [1], 2, threading.Event(), lambda *a: None)
            srcs.append(ws.load("paper")["blocks"][0]["src"])
        self.assertNotEqual(srcs[0], srcs[1])

    def test_fill_backfills_old_paper_from_layout(self):
        ws = Workspace(self.root)
        fig = {"id": "fig1", "type": "figure", "page": 1, "src": "", "caption_en": "Figure 1"}
        tiny = {"id": "fig2", "type": "figure", "page": 1, "src": "", "caption_en": "Figure 2"}
        write_json_atomic(self.root / "paper.json", {"meta": {"page_count": 2}, "blocks": [fig, tiny]})
        write_json_atomic(self.root / "layout.json", {"fig1": {"page": 1, "box": [.1, .1, .6, .5]},
                                                      "fig2": {"page": 1, "box": [.1, .6, .6, .62]}})
        self.assertEqual([m[0] for m in figures.missing(ws)], ["fig1"])
        self.assertEqual(figures.fill(ws), 1)
        blocks = {b["id"]: b for b in ws.load("paper")["blocks"]}
        self.assertTrue((self.root / blocks["fig1"]["src"]).is_file())
        self.assertEqual(blocks["fig2"]["src"], "")
        self.assertEqual(figures.missing(ws), [])

    def test_image_translation_missing_even_when_caption_is_done(self):
        b = self.figure()
        b["caption_zh"] = "done"
        self.assertEqual(prompts_en.todo([b]), {"fig1#image": "Accuracy"})
        self.assertIn("image_zh", prompts.rules("zh"))
        self.assertIn("image_ja", prompts.rules("ja"))
        from easyread.translate import model_fields
        translated = model_fields.decode({"blocks": [dict(b, image_ja="精度")]}, "ja")
        self.assertEqual(translated["blocks"][0]["image_zh"], "精度")
        self.assertFalse(prompts_en.todo(translated["blocks"]))

    def auto_figure(self):
        ws = Workspace(self.root)
        block = {"id": "fig1", "type": "figure", "page": 1,
                 "src": figures.crop(self.root, 1, [.5, .4, .9, .7]), "caption_zh": "保留的译文"}
        write_json_atomic(self.root / "paper.json", {"meta": {"page_count": 2}, "blocks": [block]})
        write_json_atomic(self.root / "layout.json", {"fig1": {"page": 1, "box": [.1, .3, .9, .9], "src": "graphic"}})
        return ws, block

    def test_updated_layout_replaces_stale_auto_crop_once_and_keeps_notes(self):
        ws, old = self.auto_figure()
        write_json_atomic(self.root / "reader.json", {"notes": {"n": {"body": "已有笔记"}}})
        notes = (self.root / "reader.json").read_bytes()
        self.assertEqual(figures.fill(ws), 1)
        updated = ws.load("paper")["blocks"][0]
        self.assertNotEqual(updated["src"], old["src"])
        self.assertEqual(updated["caption_zh"], old["caption_zh"])
        self.assertEqual((self.root / "reader.json").read_bytes(), notes)
        with mock.patch.object(figures.pdfwork, "crop") as crop:
            self.assertEqual(figures.fill(ws), 0)
        crop.assert_not_called()

    def synced_figure(self):
        ws, _ = self.auto_figure()
        figures.fill(ws)

        def translated(paper):
            paper["meta"]["source_sha256"] = hashlib.sha256(ws.source_pdf.read_bytes()).hexdigest()
            block = paper["blocks"][0]
            block["image_zh"] = "准确率"
            block["translated_image"] = {**figure_images.identity(block, "zh"), "src": "figures/translated-test.webp"}
            (self.root / "figures/translated-test.webp").write_bytes((self.root / block["src"]).read_bytes())

        ws.update("paper", translated)
        stat = ws.source_pdf.stat()
        os.utime(ws.source_pdf, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10_000_000_000))
        return ws

    def test_sync_timestamp_change_preserves_crop_and_skips_image_generation(self):
        ws = self.synced_figure()
        before = ws.paper_path.read_bytes()
        self.assertEqual(figures.fill(ws), 0)
        self.assertEqual(ws.paper_path.read_bytes(), before)
        cfg = {"target": "zh", "figure_images": {"enabled": True}}
        with mock.patch.object(figure_images.codex_image, "edit") as edit:
            result = figure_images.generate(ws, cfg, {1}, threading.Event(), lambda msg: None)
        edit.assert_not_called()
        self.assertEqual(result, {"generated": 0, "skipped": 1, "failed": {}})

    def test_sync_does_not_mask_changed_pdf_page_box_or_missing_crop(self):
        for change in ("pdf", "page", "box", "missing"):
            with self.subTest(change=change):
                ws = self.synced_figure()
                old = ws.load("paper")["blocks"][0]
                if change == "pdf":
                    stat = ws.source_pdf.stat()
                    self.write_pdf(width=150)
                    os.utime(ws.source_pdf, ns=(stat.st_atime_ns, stat.st_mtime_ns))
                elif change == "page":
                    ws.update("layout", lambda layout: layout["fig1"].update(page=2))
                elif change == "box":
                    ws.update("layout", lambda layout: layout["fig1"].update(box=[.1, .3, .7, .9]))
                else:
                    (ws.root / old["src"]).unlink()
                self.assertEqual(figures.fill(ws), 1)
                new = ws.load("paper")["blocks"][0]
                self.assertNotEqual(new["src"], old["translated_image"]["source"])
                self.assertTrue((ws.root / new["src"]).is_file())

    def test_auto_fill_writes_abox_for_physical_width(self):
        ws, _ = self.auto_figure()
        self.assertEqual(figures.fill(ws), 1)
        updated = ws.load("paper")["blocks"][0]
        self.assertEqual(updated["abox"], [.1, .3, .9, .9])
        # layout 没变时 fill 不再触发，abox 保持稳定
        self.assertNotIn("box", updated)
        with mock.patch.object(figures.pdfwork, "crop") as crop:
            self.assertEqual(figures.fill(ws), 0)
        crop.assert_not_called()

    def test_old_crop_missing_abox_is_backfilled_without_recropping(self):
        ws, old = self.auto_figure()
        write_json_atomic(self.root / "layout.json", {"fig1": {"page": 1, "box": [.5, .4, .9, .7], "src": "graphic"}})
        with mock.patch.object(figures.pdfwork, "crop") as crop:
            self.assertEqual(figures.fill(ws), 1)
            self.assertEqual(figures.fill(ws), 0)
        crop.assert_not_called()
        updated = ws.load("paper")["blocks"][0]
        self.assertEqual(updated["src"], old["src"])
        self.assertEqual(updated["abox"], [.5, .4, .9, .7])

    def test_custom_image_and_unrecognized_model_box_are_not_replaced(self):
        for manual, src in (({"src": "figures/custom.webp"}, "graphic"), ({"box": [.5, .4, .9, .7], "abox": [.5, .4, .9, .7]}, "manual")):
            ws, old = self.auto_figure()
            ws.update("paper", lambda p: p["blocks"][0].update(manual))
            write_json_atomic(self.root / "layout.json", {"fig1": {"page": 1, "box": [.5, .4, .9, .7], "src": src}})
            with mock.patch.object(figures.pdfwork, "crop") as crop:
                self.assertEqual(figures.fill(ws), 0)
            crop.assert_not_called()

    def test_graphic_bounds_replace_model_box_crop_without_caption(self):
        ws, old = self.auto_figure()
        ws.update("paper", lambda p: p["blocks"][0].update({"box": [.5, .4, .9, .7]}))
        write_json_atomic(self.root / "layout.json", {"fig1": {
            "page": 1, "box": [.1, .3, .9, .9], "crop": [.1, .3, .9, .8], "src": "graphic"}})
        self.assertEqual(figures.fill(ws), 1)
        updated = ws.load("paper")["blocks"][0]
        self.assertEqual(updated["src"], figures.crop(self.root, 1, [.1, .3, .9, .8]))
        self.assertEqual(updated["abox"], [.1, .3, .9, .8])  # 定宽用不含题注的截图框，不是 box

    def test_concurrent_retranslation_does_not_get_overwritten(self):
        ws, old = self.auto_figure()
        original_crop = figures.crop

        def recrop(*args):
            ws.update("paper", lambda p: p["blocks"][0].update({"src": "figures/new.webp", "caption_zh": "新的译文"}))
            return original_crop(*args)

        with mock.patch.object(figures, "crop", side_effect=recrop):
            self.assertEqual(figures.fill(ws), 0)
        self.assertEqual(ws.load("paper")["blocks"][0]["src"], "figures/new.webp")

    def test_failed_refresh_retains_existing_crop(self):
        ws, old = self.auto_figure()
        with mock.patch.object(figures, "crop", side_effect=ValueError("bad crop")), mock.patch.object(figures.log, "exception"):
            self.assertEqual(figures.fill(ws), 0)
        self.assertEqual(ws.load("paper")["blocks"][0], old)

    def test_deleted_cached_image_is_recreated(self):
        ws, old = self.auto_figure()
        self.assertEqual(figures.fill(ws), 1)
        src = ws.load("paper")["blocks"][0]["src"]
        (self.root / src).unlink()
        self.assertEqual(figures.fill(ws), 1)
        self.assertTrue((self.root / src).is_file())

    def test_cleanup_does_not_follow_parent_segments_or_symlinks(self):
        ws = Workspace(self.root)
        write_json_atomic(self.root / "paper.json", {"blocks": []})
        (self.root / "figures/crop-dir").mkdir(parents=True)
        name = "crop-1-" + "a" * 20 + ".webp"
        outside = self.root / name
        outside.write_bytes(b"keep")
        figures._drop_orphans(ws, {"figures/crop-dir/../../" + name})
        self.assertTrue(outside.exists())
        linked = self.root / "figures" / name
        try:
            linked.symlink_to(outside)
        except OSError:
            return  # Windows without the symlink privilege still checks traversal.
        figures._drop_orphans(ws, {"figures/" + name})
        self.assertTrue(linked.is_symlink())
        self.assertTrue(outside.exists())

    def test_cleanup_holds_the_write_lock_while_checking_references(self):
        ws = Workspace(self.root)
        name = "figures/crop-1-" + "b" * 20 + ".webp"
        (self.root / "figures").mkdir()
        (self.root / name).write_bytes(b"keep")

        observed = []

        def load(part):
            observed.append((self.root / ".write.lock").exists())
            return {"blocks": [{"src": name}]}

        with mock.patch.object(ws, "load", side_effect=load):
            figures._drop_orphans(ws, {name})
        self.assertEqual(observed, [True])
        self.assertTrue((self.root / name).exists())
        self.assertFalse((self.root / ".write.lock").exists())

    def test_fill_replaces_orphaned_previous_crop(self):
        ws, old = self.auto_figure()
        self.assertTrue((self.root / old["src"]).is_file())
        self.assertEqual(figures.fill(ws), 1)
        updated = ws.load("paper")["blocks"][0]
        self.assertNotEqual(updated["src"], old["src"])
        self.assertFalse((self.root / old["src"]).exists())  # 定位换图后旧截图清掉
        self.assertTrue((self.root / updated["src"]).is_file())

    def test_previous_crop_kept_while_another_block_references_it(self):
        ws = Workspace(self.root)
        shared = figures.crop(self.root, 1, [.5, .4, .9, .7])
        a = {"id": "fig1", "type": "figure", "page": 1, "src": shared}
        b = {"id": "fig2", "type": "figure", "page": 1, "src": shared}
        write_json_atomic(self.root / "paper.json", {"meta": {"page_count": 2}, "blocks": [a, b]})
        write_json_atomic(self.root / "layout.json", {"fig1": {"page": 1, "box": [.1, .3, .9, .9], "src": "graphic"}})
        self.assertEqual(figures.fill(ws), 1)
        blocks = {b["id"]: b for b in ws.load("paper")["blocks"]}
        self.assertNotEqual(blocks["fig1"]["src"], shared)
        self.assertEqual(blocks["fig2"]["src"], shared)
        self.assertTrue((self.root / shared).is_file())  # fig2 还在用，不清理

    def test_previous_crop_kept_for_manual_crop_snapshot(self):
        ws, old = self.auto_figure()
        other = figures.crop(self.root, 2, [.1, .1, .5, .5])
        ws.update("paper", lambda p: p["blocks"].append({
            "id": "fig2", "type": "figure", "page": 2, "src": other,
            "manual_crop": {"src": old["src"], "abox": [.5, .4, .9, .7], "box": [.5, .4, .9, .7], "page": 1},
        }))
        self.assertEqual(figures.fill(ws), 1)
        self.assertTrue((self.root / old["src"]).is_file())  # 快照里留档的旧 src 仍被引用，不清理
        self.assertTrue((self.root / other).is_file())


if __name__ == "__main__":
    unittest.main()
