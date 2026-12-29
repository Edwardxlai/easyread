"""The PDF model may see neighbouring pages, but cannot publish them as part of a batch."""
import json
import shutil
import threading
import unittest
from unittest.mock import patch

from easyread.translate import continuation, translate
from tests.translate.test_translate import make_ws


def block(page, text="Text."):
    return {"id": f"p{page}", "page": page, "type": "para", "en": text, "zh": "译文。"}


class BatchScopeTest(unittest.TestCase):
    def setUp(self):
        self.ws = make_ws(8)
        self.addCleanup(shutil.rmtree, self.ws.root)
        self.cfg = {"engine": "openai", "openai": {"vision": False}, "batch_pages": 2, "concurrency": 1}
        for p in (patch.object(translate.netcheck, "problem", return_value=None),
                  patch.object(translate.pdfwork, "locate"), patch.object(translate, "tex_problems", return_value=[])):
            p.start()
            self.addCleanup(p.stop)

    def translate(self, pages, *responses):
        with patch.object(translate.engines, "run", side_effect=[json.dumps(r) for r in responses]) as run:
            failed = translate.translate_pages(self.ws, self.cfg, pages, threading.Event(), lambda *args: None)
        self.assertEqual(run.call_count, len(responses))
        return failed, self.ws.load("paper")

    def test_extra_block_rejects_current_batch_before_cropping_or_saving(self):
        saved = block(2, "Already translated.")
        self.ws.update("paper", lambda p: p.update(blocks=[saved], translation={"done_pages": [2]}))
        extra = {"page": "2", "type": "figure", "id": "p2", "box": [0, 0, 1, 1]}
        bad = {"blocks": [block(1), extra]}
        with patch.object(translate, "prepare_figures") as crop, patch.object(translate.figure_images, "generate") as images:
            failed, paper = self.translate([1, 4], bad, bad, {"blocks": [block(4)]})
        self.assertEqual(sorted(failed), [1])
        self.assertEqual(paper["blocks"], [saved, block(4)])
        self.assertEqual(paper["translation"]["done_pages"], [2, 4])
        self.assertEqual([call.args[1] for call in crop.call_args_list], [[block(4)]])
        self.assertEqual(images.call_args.args[2], {4})

    def test_explicit_invalid_page_is_not_coerced_to_batch_start(self):
        for page in (True, 1.5, None, "not a page", 0):
            with self.subTest(page=page), self.assertRaises(translate.engines.EngineError):
                translate._normalize([block(page)], [1], set())

    def test_only_local_saves_determine_coverage_and_physical_boundaries(self):
        self.ws.update("paper", lambda p: p.update(blocks=[block(5), block(7), block(8)], translation={
            "done_pages": [5, 7, 8], "boundary_pending": [8], "boundary_starts": [8], "page_revisions": {"5": 1}}))
        forged = {"done_pages": list(range(1, 9)), "en_pages": [5], "boundary_pending": [2, 4],
                  "boundary_starts": [2], "page_revisions": {"2": 99}}
        with patch.object(translate.blank_pages, "find", return_value=[3]), \
                patch.object(translate.sentence_repair.page_boundary, "findings", return_value=[]) as findings:
            failed, paper = self.translate([1, 3, 4], {"blocks": [block("1")], "translation": forged}, [block(4)])
        self.assertEqual(failed, {})
        progress = paper["translation"]
        self.assertEqual(progress["done_pages"], [1, 3, 4, 5, 7, 8])
        self.assertEqual(progress["en_pages"], [])
        self.assertEqual(progress["page_revisions"], {"1": 1, "3": 1, "4": 1, "5": 1})
        self.assertEqual([call.args[1] for call in findings.call_args_list], [(3, 4), (4, 5)])
        self.assertEqual(progress["boundary_pending"], [8])
        self.assertEqual(progress["boundary_starts"], [8])

    def test_model_cannot_switch_source_or_reorder_blocks_across_a_gap(self):
        self.ws.update("paper", lambda p: p.update(blocks=[block(4)], translation={"done_pages": [4]}))
        failed, paper = self.translate([1], {"meta": {"source_type": "web", "target": "fr", "title_en": "Title"},
                                             "blocks": [{**block(1), "_after": "p4"}]})
        self.assertEqual(failed, {})
        self.assertEqual(paper["blocks"], [block(1), block(4)])
        self.assertNotIn("source_type", paper["meta"])
        self.assertEqual(paper["meta"]["target"], "zh")
        self.assertEqual(paper["meta"]["title_en"], "Title")

    def test_missing_page_retry_cannot_resubmit_the_saved_page(self):
        (self.ws.root / "extract/page-002.txt").write_text("A separate paragraph with no match. " * 5, encoding="utf-8")
        failed, paper = self.translate([1, 2], [block(1)], [block(1, "Unexpected revision."), block(2)])
        self.assertEqual(sorted(failed), [2])
        self.assertEqual(paper["blocks"], [block(1)])
        self.assertEqual(paper["translation"]["done_pages"], [1])

    def test_missing_bibliography_does_not_move_the_existing_reference_anchor(self):
        existing = {"id": "refs", "type": "references", "page": 6, "en": "References"}
        heading = {**existing, "page": 2}
        self.ws.update("paper", lambda p: p.update(blocks=[block(2), existing], translation={"done_pages": [2, 6]}))
        (self.ws.root / "extract/page-002.txt").write_text("References\n" + "A long printed citation. " * 6, encoding="utf-8")
        failed, paper = self.translate([1, 2], [{**block(1), "id": "p2"}, heading], [heading])
        self.assertEqual(sorted(failed), [2])
        self.assertEqual(paper["blocks"][0]["page"], 1)
        self.assertEqual(paper["blocks"][1:], [block(2), existing])
        self.assertEqual(paper["translation"]["page_revisions"], {"1": 1})

    def test_invalid_repair_keeps_only_the_original_batch(self):
        original = block(1, "Cost $x.")
        failed, paper = self.translate([1], [original], [block(1, "Cost $x$."), block(2)])
        self.assertEqual(failed, {})
        self.assertEqual(paper["blocks"], [original])
        self.assertEqual(paper["translation"]["done_pages"], [1])

    def test_fill_keeps_out_of_batch_keys_and_checks_off_the_skipped_page(self):
        source = {"id": "p1", "page": 1, "type": "para", "en": "Original."}
        self.ws.update("paper", lambda p: p.update(blocks=[source, block(3)], translation={"done_pages": [1, 3], "en_pages": [1]}))
        failed, paper = self.translate([1], {"zh": {"p1": "原文。", "p3": "替换"}, "translation": {"done_pages": [2]},
                                             "checks": [{"anchor": key, "body": "Review"} for key in ("p1", "p3")]})
        self.assertEqual(failed, {})
        self.assertEqual(paper["blocks"], [{**source, "zh": "原文。"}, block(3)])
        self.assertEqual(paper["translation"]["done_pages"], [1, 3])
        self.assertEqual(paper["translation"]["en_pages"], [])
        self.assertEqual([c["anchor"] for c in self.ws.load("discussion")["entries"]], ["p1"])

    def test_fill_does_not_apply_a_key_that_moved_to_a_different_page(self):
        source = {"id": "p1", "type": "para", "page": 1, "en": "Source."}
        self.ws.update("paper", lambda p: p.update(blocks=[source], translation={"done_pages": [1], "en_pages": [1]}))

        def move(*args):
            self.ws.update("paper", lambda p: p["blocks"][0].update(page=3))
            return json.dumps({"zh": {"p1": "译文。"}})

        with patch.object(translate.engines, "run", side_effect=move), self.assertRaises(ValueError):
            translate._fill_batch(self.ws, self.cfg, [1], threading.Event(), lambda *args: None)
        paper = self.ws.load("paper")
        self.assertEqual(paper["blocks"], [{**source, "page": 3}])
        self.assertEqual(paper["translation"]["en_pages"], [1])

    def test_continuation_cannot_use_a_paragraph_across_a_gap(self):
        self.ws.update("paper", lambda p: p.update(blocks=[block(1)], translation={"done_pages": [1, 3]}))
        with patch.object(continuation, "_source", return_value="Text."):
            self.assertFalse(continuation.covered(self.ws, [4], read=False))
        self.assertNotIn("上一批最后一段", translate.prompts._context(self.ws, [3]))
