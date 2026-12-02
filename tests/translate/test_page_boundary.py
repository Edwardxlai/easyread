"""Page-opening prose is checked independently of structured headings."""
import shutil
import json
import threading
import unittest
from unittest import mock

from easyread.translate import page_boundary, translate
from tests.translate.test_translate import make_ws

TITLE = "Independent Measurements and Experimental Readout"
BODY = "We evaluate the visual reward using several independent measurements."
LATER = "The final results are reported in the following table."
PREVIOUS = "The previous experiment ended before the weekend."


def block(page, en, **extra):
    return {"id": f"p{page}-1", "type": "para", "page": page, "en": en, "zh": "译文", **extra}


class BoundaryContract(unittest.TestCase):
    def setUp(self):
        self.ws = make_ws(8)
        self.addCleanup(shutil.rmtree, self.ws.root)
        self.previous = block(6, PREVIOUS)
        self.heading = block(7, TITLE, type="heading", num="E", id="p7-h")
        self.source(PREVIOUS, f"E. {TITLE}\n{BODY}\n{LATER}")
        self.save([self.previous])

    def source(self, left, right):
        for page, text in ((6, left), (7, right)):
            (self.ws.root / f"extract/page-{page:03d}.txt").write_text(text, encoding="utf-8")

    def save(self, blocks):
        self.ws.update("paper", lambda paper: paper.update(blocks=blocks))

    def check(self, blocks):
        page_boundary.check(self.ws, [7], blocks)

    def test_complete_numbered_heading(self):
        self.check([self.heading, block(7, BODY + " " + LATER)])

    def test_missing_body_is_rejected(self):
        with self.assertRaises(page_boundary.BoundaryMismatch):
            self.check([self.heading, block(7, LATER)])

    def test_duplicate_body_is_rejected(self):
        with self.assertRaises(page_boundary.BoundaryMismatch):
            self.check([self.heading, block(7, BODY + " " + BODY + " " + LATER)])

    def test_wrapped_heading_is_separate_from_body(self):
        self.source(PREVIOUS, f"E. Independent Measurements\nand Experimental Readout\n{BODY}\n{LATER}")
        self.check([self.heading, block(7, BODY + " " + LATER)])

    def test_wrapped_heading_does_not_hide_missing_body(self):
        self.source(PREVIOUS, f"E. Independent Measurements\nand Experimental Readout\n{BODY}\n{LATER}")
        with self.assertRaises(page_boundary.BoundaryMismatch):
            self.check([self.heading, block(7, LATER)])

    def test_wrapped_heading_does_not_hide_duplicate_body(self):
        self.source(PREVIOUS, f"E. Independent Measurements\nand Experimental Readout\n{BODY}\n{LATER}")
        with self.assertRaises(page_boundary.BoundaryMismatch):
            self.check([self.heading, block(7, BODY + " " + BODY + " " + LATER)])

    def test_different_heading_numbers_preserve_body_validation(self):
        for printed, number in (("E.", "E"), ("IV.", "IV"), ("IV –", "IV"),
                                ("2.1", "2.1"), ("2.1.", "2.1")):
            with self.subTest(number=printed):
                self.source(PREVIOUS, f"{printed} {TITLE}\n{BODY}\n{LATER}")
                heading = {**self.heading, "num": number}
                self.check([heading, block(7, BODY + " " + LATER)])
                with self.assertRaises(page_boundary.BoundaryMismatch):
                    self.check([heading, block(7, LATER)])
                with self.assertRaises(page_boundary.BoundaryMismatch):
                    self.check([heading, block(7, BODY + " " + BODY + " " + LATER)])

    def test_no_previous_blocks_complete_body(self):
        self.save([])
        self.check([self.heading, block(7, BODY + " " + LATER)])

    def test_heading_body_is_independent_of_unfinished_previous_page(self):
        self.source("The preceding experiment was completed because", f"E. {TITLE}\n{BODY}\n{LATER}")
        self.save([])
        with self.assertRaises(page_boundary.BoundaryMismatch):
            self.check([self.heading, block(7, LATER)])

    def test_previous_batch_must_not_be_asked_to_supply_body_after_heading(self):
        left = "The preceding experiment was completed because"
        self.source(left, f"E. {TITLE}\n{BODY}\n{LATER}")
        self.save([self.heading, block(7, LATER)])
        page_boundary.check(self.ws, [6], [block(6, left)])

    def test_prose_without_heading_still_detects_missing_opening(self):
        self.source(PREVIOUS, BODY + "\n" + LATER)
        with self.assertRaises(page_boundary.BoundaryMismatch):
            self.check([block(7, LATER)])

    def test_correct_unfinished_continuation_still_passes(self):
        left = "The preceding experiment was completed because"
        seam = "the last sample had been stored overnight."
        self.source(left, seam + "\n" + LATER)
        self.save([block(6, left + " " + seam)])
        self.check([block(7, LATER)])

    def test_ambiguous_nonprose_openings_remain_unchecked(self):
        for opening in ("Figure 2. The measured values are shown below.",
                        "Table 2. The measured values are shown below.",
                        "1. Install the device before the experiment.",
                        "$x = y$", "[1] A. Author. The measured values. 2026."):
            with self.subTest(opening=opening):
                self.assertEqual(list(page_boundary._opening(opening + "\n" + BODY)), [])

    def test_only_source_confirmed_headings_are_separated(self):
        source = f"E. {TITLE}\n{BODY}"
        for candidate in (block(7, TITLE), {**self.heading, "en": "A different title"},
                          {**self.heading, "num": "F"}):
            with self.subTest(candidate=candidate):
                self.assertEqual(page_boundary._after_heading(source, [candidate]), source)
        # A later heading must not hide preceding prose.
        source = f"{BODY}\nE. {TITLE}\n{LATER}"
        self.assertEqual(page_boundary._after_heading(source, [self.heading]), source)

    def test_unnumbered_and_short_headings_preserve_body_checks(self):
        for title in ("Results", TITLE):
            with self.subTest(title=title):
                heading = {**self.heading, "num": "", "en": title}
                self.source(PREVIOUS, f"{title}\n{BODY}\n{LATER}")
                self.check([heading, block(7, BODY + " " + LATER)])
                with self.assertRaises(page_boundary.BoundaryMismatch):
                    self.check([heading, block(7, LATER)])

    def test_consecutive_headings_do_not_hide_body(self):
        section = {**self.heading, "num": "2", "en": "Results", "id": "p7-section"}
        self.source(PREVIOUS, f"2 Results\nE. {TITLE}\n{BODY}\n{LATER}")
        headings = [section, self.heading]
        self.check([*headings, block(7, BODY + " " + LATER)])
        with self.assertRaises(page_boundary.BoundaryMismatch):
            self.check([*headings, block(7, LATER)])

    def test_heading_link_targets_are_not_part_of_printed_title(self):
        heading = {**self.heading, "en": TITLE.replace("Measurements", "[Measurements](#measurements)")}
        self.check([heading, block(7, BODY + " " + LATER)])
        with self.assertRaises(page_boundary.BoundaryMismatch):
            self.check([heading, block(7, LATER)])

    def test_single_and_two_page_batches_save_only_complete_results(self):
        for pages in ([7], [7, 8]):
            for complete in (False, True):
                with self.subTest(pages=pages, complete=complete):
                    self.save([self.previous])
                    self.ws.update("paper", lambda p: p.update(translation={"done_pages": [6]}))
                    (self.ws.root / "extract/page-008.txt").write_text(LATER, encoding="utf-8")
                    body = BODY + " " + LATER if complete else LATER
                    blocks = [self.heading, block(7, body)] + ([block(8, LATER)] if 8 in pages else [])
                    with mock.patch.object(translate.engines, "run", return_value=json.dumps({"blocks": blocks})) as engine, \
                         mock.patch.object(translate.pdfwork, "locate"), \
                         mock.patch.object(translate, "tex_problems", return_value=[]), \
                         mock.patch.object(translate.netcheck, "problem", return_value=None):
                        failed = translate.translate_pages(self.ws,
                            {"engine": "openai", "batch_pages": 2, "concurrency": 1, "openai": {"vision": False}},
                            pages, threading.Event(), lambda *args: None)
                    paper = self.ws.load("paper")
                    self.assertEqual(sorted(failed), [] if complete else pages)
                    self.assertEqual(engine.call_count, 1 if complete else 2)
                    self.assertEqual(sorted(paper["translation"]["done_pages"]), [6, *pages] if complete else [6])
                    self.assertEqual({b["page"] for b in paper["blocks"]}, {6, *pages} if complete else {6})
                    if not complete:
                        retry = engine.call_args.args[1]
                        self.assertIn(f"「{BODY}」", retry)
                        self.assertNotIn(f"「E. {TITLE}", retry)

    def test_parallel_heading_body_is_owned_by_its_page_in_either_commit_order(self):
        left = "The preceding experiment was completed because"
        self.source(left, f"E. {TITLE}\n{BODY}\n{LATER}")
        for first in (6, 7):
            with self.subTest(first=first):
                self.save([])
                self.ws.update("paper", lambda p: p.update(translation={"done_pages": []}))
                committed = threading.Event()
                merge = translate.merge_blocks

                def save(ws, data, **kwargs):
                    result = merge(ws, data, **kwargs)
                    if first in kwargs["done"]:
                        committed.set()
                    return result

                def run(cfg, prompt, *args):
                    page = int(prompt.split("这次只处理第 ")[1].split(" ")[0])
                    if page != first:
                        self.assertTrue(committed.wait(3))
                    blocks = [block(6, left)] if page == 6 else [self.heading, block(7, BODY + " " + LATER)]
                    return json.dumps({"blocks": blocks})

                with mock.patch.object(translate.engines, "run", side_effect=run) as engine, \
                     mock.patch.object(translate, "merge_blocks", side_effect=save), \
                     mock.patch.object(translate.pdfwork, "locate"), \
                     mock.patch.object(translate, "tex_problems", return_value=[]), \
                     mock.patch.object(translate.netcheck, "problem", return_value=None):
                    failed = translate.translate_pages(self.ws,
                        {"engine": "openai", "batch_pages": 1, "concurrency": 2, "openai": {"vision": False}},
                        [6, 7], threading.Event(), lambda *args: None)
                self.assertEqual(failed, {})
                self.assertEqual(engine.call_count, 2)
                paper = self.ws.load("paper")
                self.assertEqual(sorted(paper["translation"]["done_pages"]), [6, 7])
                self.assertEqual(next(b["en"] for b in paper["blocks"] if b["page"] == 6), left)
                self.assertEqual(sum(b.get("en", "").count(BODY) for b in paper["blocks"]), 1)


if __name__ == "__main__":
    unittest.main()
