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

    def glyphs(self, page, rows):
        # Positioned fragments in PDF reading order; cell/column gaps stay wide.
        chars = []
        for y, fragments in enumerate(rows):
            for x, text in fragments:
                for char in text:
                    chars.append([char, x, y * .02, x + .004, y * .02 + .012])
                    x += .005
        (self.ws.root / f"extract/page-{page:03d}.chars.json").write_text(json.dumps(chars), encoding="utf-8")

    def check(self, blocks):
        page_boundary.check(self.ws, [7], blocks)

    def check_body(self, prefix=(), references=()):
        def check(text):
            blocks = [*prefix, block(7, text)]
            page_boundary.check(self.ws, [7], blocks, references)
        check(BODY + " " + LATER)
        for bad in (LATER, BODY + " " + BODY):
            with self.subTest(body=bad), self.assertRaises(page_boundary.BoundaryMismatch):
                check(bad)

    def test_running_journal_and_alternating_folios(self):
        for title in ("Published in Transactions on Machine Learning Research (08/2023)",
                      "Proceedings of the annual measurement conference"):
            for n in (3, 5, 7):
                header = title if title.startswith("Published") else f"{n} | {title}"
                text = f"{header}\n\n{BODY if n == 7 else LATER}\n{LATER}"
                (self.ws.root / f"extract/page-{n:03}.txt").write_text(text, encoding="utf-8")
            with self.subTest(title=title):
                self.check_body()

    def test_repeated_body_text_below_margin_is_never_stripped(self):
        first = "The experiments on this page measure"
        for n in (3, 5, 7):
            (self.ws.root / f"extract/page-{n:03}.txt").write_text(first + "\n" + BODY)
        self.ws.root.joinpath("extract/page-007.chars.json").write_text(
            json.dumps([[c, .1, .25, .11, .27] for c in first]))
        with self.assertRaises(page_boundary.BoundaryMismatch):
            self.check([block(7, BODY)])

    def test_figure_text_in_crop_and_supplement_caption(self):
        label = "Choose the most likely next output."
        caption = "Illustration of the measured sample."
        self.source(PREVIOUS, f"{label}\nFig. S1: {caption}\n{BODY}\n{LATER}")
        self.glyphs(7, [[(.05, s)] for s in (label, "Fig. S1: " + caption, BODY, LATER)])
        for field in ("box", "abox"):
            with self.subTest(field=field):
                fig = block(7, "", type="figure", num="S1", caption_en=caption,
                            **{field: [.04, 0, .45, .02]})
                self.check_body([fig])
        # The same words outside the crop must still be checked as prose.
        fig["abox"] = [.55, 0, .95, .02]
        with self.assertRaises(page_boundary.BoundaryMismatch):
            self.check([fig, block(7, BODY)])

    def test_confirmed_note_after_sentence_stop_and_decimal_measurements(self):
        for note in ("Footnote text from an older paper.", "www.example.org/notes"):
            self.source(PREVIOUS, f"{BODY}92\n{LATER}\n92{note}")
            with self.subTest(note=note):
                self.check_body()
                self.check([block(7, BODY + "[^92] " + LATER)])
        text = "We found the measured value was 3.92 units."
        self.source(PREVIOUS, f"{text}\n92Footnote text from an older paper.")
        with self.assertRaises(page_boundary.BoundaryMismatch):
            self.check([block(7, text.replace("3.92", "3"))])

    def test_appendix_label_separate_from_number_and_title(self):
        self.source(PREVIOUS, f"Appendix E. {TITLE}\n{BODY}\n{LATER}")
        self.check_body([{**self.heading, "appendix": True}])

    def test_lettered_list_marker_stored_outside_item_text(self):
        self.source(PREVIOUS, f"A. {BODY}\nB. {LATER}")
        def check(items):
            self.check([block(7, "", type="list", items=[{"en": text} for text in items])])
        check([BODY, LATER])
        for items in ([LATER], [BODY, BODY, LATER]):
            with self.assertRaises(page_boundary.BoundaryMismatch):
                check(items)

    def test_author_year_reference_then_independent_prose(self):
        self.save([self.previous, block(5, "References", type="references")])
        entry = "Smith and Jones described the original study in 2019."
        self.source(PREVIOUS, f"{entry}\n{BODY}\n{LATER}")
        self.check_body(references=[{"text": entry}])
        with self.assertRaises(page_boundary.BoundaryMismatch):
            self.check([block(7, BODY + " " + LATER)])

    def test_figure_does_not_assign_a_cross_page_continuation_to_its_own_page(self):
        tail = "We repeated the final measurement because"
        seam = "the initial sample had changed during storage."
        caption = "Figure 1: The experimental setup."
        fig = block(7, "", type="figure", num="1", caption_en=caption)
        self.source(tail, f"{caption}\n{seam}\n{BODY}")
        self.save([])
        self.check([fig, block(7, BODY)])  # The other worker may still supply the continuation.
        self.save([block(6, tail)])
        with self.assertRaises(page_boundary.BoundaryMismatch):
            self.check([fig, block(7, BODY)])
        self.save([block(6, tail + " " + seam)])
        self.check([fig, block(7, BODY)])

    def test_complete_numbered_heading(self):
        self.check([self.heading, block(7, BODY + " " + LATER)])

    def test_numbered_heading_and_body_on_one_extracted_line(self):
        for title in (TITLE, TITLE.replace(" and ", "\nand ")):
            self.source(PREVIOUS, f"E. {title} {BODY}\n{LATER}")
            with self.subTest(title=title):
                self.check([self.heading, block(7, BODY + " " + LATER)])
                for bad in (LATER, BODY + " " + BODY):
                    with self.assertRaises(page_boundary.BoundaryMismatch):
                        self.check([self.heading, block(7, bad)])

    def test_unconfirmed_heading_prefix_does_not_hide_prose(self):
        for opening, num in (("Results show which measurements matter.", ""),
                             ("E. ResultsWithSuffix show which measurements matter.", "E")):
            heading = block(7, "Results", type="heading", num=num)
            self.assertEqual(page_boundary._after_heading(opening, [heading]), opening)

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

    def test_table_rows_before_continuation_are_not_prose(self):
        left = "Moreover, the policy shows"
        seam = "robust performance under varying lighting conditions."
        table = ("TABLE III: Human effort in reconstruction. Estimated\n"
                 "scene reconstruction times at the table level, alongside human\n"
                 "effort for object reconstruction using ARCode.\n"
                 "Input Types Video Images ARCode\n"
                 "Human Efforts (s) 51.5 84.5 60.5\n")
        self.source(left, table + seam + "\n" + BODY + f"\n2 Results\n{LATER}")
        self.glyphs(7, [[(.05, line)] for line in table.splitlines()[:3]] + [
            [(.05, "Input Types"), (.30, "Video"), (.45, "Images"), (.60, "ARCode")],
            [(.05, "Human Efforts (s)"), (.30, "51.5"), (.45, "84.5"), (.60, "60.5")],
            *[[(.05, line)] for line in (seam, BODY, "2 Results", LATER)]])
        self.save([block(6, left + " " + seam)])
        blocks = [block(7, "", type="table", caption_en=table.splitlines()[0]),
                  block(7, BODY), block(7, "Results", type="heading", num="2"),
                  block(7, LATER)]
        self.check(blocks)
        # The table must not hide a missing or repeated independent paragraph.
        for text in (LATER, BODY + " " + BODY):
            with self.subTest(text=text), self.assertRaises(page_boundary.BoundaryMismatch):
                self.check([blocks[0], block(7, text), *blocks[2:]])

    def test_text_only_table_with_translated_cells_is_not_prose(self):
        left = "Moreover, the policy shows"
        seam = "robust performance under varying lighting conditions."
        caption = "TABLE III: Measurements recorded during this experimental procedure."
        table = (caption + "\nInput Types Video Images ARCode\n"
                 "Human Efforts (s) low medium high\n")
        self.source(left, table + seam + "\n" + BODY + f"\n2 Results\n{LATER}")
        self.glyphs(7, [[(.05, caption)],
            [(.05, "Input Types"), (.30, "Video"), (.45, "Images"), (.60, "ARCode")],
            [(.05, "Human Efforts (s)"), (.30, "low"), (.45, "medium"), (.60, "high")],
            *[[(.05, line)] for line in (seam, BODY, "2 Results", LATER)]])
        self.save([block(6, left + " " + seam)])
        tab = block(7, "", type="table", caption_en=caption,
                    head=[["输入类型", "视频", "图像", "ARCode"]], rows=[["人工投入", "低", "中", "高"]])
        heading = block(7, "Results", type="heading", num="2")
        for pages in ([7], [6, 7]):
            previous = [block(6, left + " " + seam)] if 6 in pages else []
            blocks = [*previous, tab, block(7, BODY), heading, block(7, LATER)]
            with self.subTest(pages=pages):
                page_boundary.check(self.ws, pages, blocks)
                with self.assertRaises(page_boundary.BoundaryMismatch):
                    page_boundary.check(self.ws, pages, [b for b in blocks if b.get("en") != BODY])
                with self.assertRaises(page_boundary.BoundaryMismatch):
                    page_boundary.check(self.ws, pages, [*blocks, block(7, BODY)])

    def test_normal_word_gaps_do_not_hide_prose(self):
        self.source(PREVIOUS, BODY)
        self.glyphs(7, [[(.05, BODY)]])
        self.check([block(7, BODY)])
        with self.assertRaises(page_boundary.BoundaryMismatch):
            self.check([block(7, LATER)])

    def test_isolated_wide_word_gap_does_not_hide_prose(self):
        self.source(PREVIOUS, BODY)
        self.glyphs(7, [[(.05, "We evaluate"), (.30, "the visual reward using several independent measurements.")]])
        self.check([block(7, BODY)])
        with self.assertRaises(page_boundary.BoundaryMismatch):
            self.check([block(7, LATER)])

    def test_single_symbol_formatting_preserves_missing_and_duplicate_checks(self):
        for original, formatted in (("α", r"$\alpha$"), ("x", r"$\mathrm{x}$"),
                                    ("β", r"$\mathbf{\beta}$"), ("Γ", r"\(\Gamma\)")):
            source = f"We measure the distance using {original} for every sample."
            output = f"We measure the distance using {formatted} for every sample."
            self.source(PREVIOUS, source)
            with self.subTest(symbol=original):
                self.check([block(7, output)])
                for bad in (LATER, output + " " + output,
                            "We measure the distance using for every sample.",
                            "We measure the distance using $z$ for every sample."):
                    with self.subTest(output=bad), self.assertRaises(page_boundary.BoundaryMismatch):
                        self.check([block(7, bad)])

    def test_complex_tex_is_not_reduced_to_its_arguments(self):
        self.source(PREVIOUS, "We measure the distance using x for every sample.")
        for tex in (r"$\sqrt{x}$", r"$\unknown{x}$", r"$\mathrm{x+y}$"):
            with self.subTest(tex=tex), self.assertRaises(page_boundary.BoundaryMismatch):
                self.check([block(7, f"We measure the distance using {tex} for every sample.")])

    def test_entities_in_prose_and_literal_entities_in_code(self):
        for source, output in (("red & blue", "red &amp; blue"),
                               ("α", "&#945;"), ("&amp;", "`&amp;`")):
            self.source(PREVIOUS, f"We compare {source} using several independent measurements.")
            text = f"We compare {output} using several independent measurements."
            with self.subTest(text=text):
                self.check([block(7, text)])
                for bad in (LATER, text + " " + text):
                    with self.assertRaises(page_boundary.BoundaryMismatch):
                        self.check([block(7, bad)])
        self.source(PREVIOUS, "We compare &amp; using several independent measurements.")
        with self.assertRaises(page_boundary.BoundaryMismatch):
            self.check([block(7, "We compare &amp; using several independent measurements.")])

    def test_link_labels_remain_literal_and_targets_are_not_counted(self):
        source = "We compare red &amp; blue using several independent measurements."
        output = "We compare [red &amp; blue](https://example.org) using several independent measurements."
        self.source(PREVIOUS, source)
        self.check([block(7, output)])
        self.source(PREVIOUS, source.replace("&amp;", "&"))
        with self.assertRaises(page_boundary.BoundaryMismatch):
            self.check([block(7, output)])

    def test_list_items_have_independent_markup_boundaries(self):
        first = "We compare `red & blue results."
        second = "A second `valid run completes this experiment."
        self.source(PREVIOUS, first + " " + second)
        output = block(7, "", type="list", items=[{"en": first.replace("&", "&amp;")}, {"en": second}])
        self.check([output])
        with self.assertRaises(page_boundary.BoundaryMismatch):
            self.check([block(7, "", type="list", items=[{"en": second}])])

    def test_letter_and_roman_heading_preserve_independent_paragraph(self):
        left = "The preceding experiment was completed because"
        seam = "the last sample had been stored overnight."
        for printed, num in (("D.", "D"), ("IV.", "IV"), ("2", "2")):
            self.source(left, f"{seam}\n{BODY}\n{printed} Results\n{LATER}")
            self.save([block(6, left + " " + seam)])
            heading = block(7, "Results", type="heading", num=num)
            with self.subTest(heading=printed):
                self.check([block(7, BODY), heading, block(7, LATER)])
                with self.assertRaises(page_boundary.BoundaryMismatch):
                    self.check([heading, block(7, LATER)])
                with self.assertRaises(page_boundary.BoundaryMismatch):
                    self.check([block(7, BODY + " " + BODY), heading, block(7, LATER)])

    def test_letter_list_item_without_confirmed_heading_is_not_a_boundary(self):
        source = f"{LATER}\n{BODY}\nD. Install the device before the experiment."
        self.assertEqual(list(page_boundary._before_heading(source, [])), [])

    def test_prose_with_measurements_is_still_checked(self):
        text = "We tested 20 policies using 100 episodes each."
        self.source(PREVIOUS, text)
        self.check([block(7, text)])
        with self.assertRaises(page_boundary.BoundaryMismatch):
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
