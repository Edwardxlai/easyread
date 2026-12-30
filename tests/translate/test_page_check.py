"""一批几页里模型整页漏掉一页（#55）：漏的页不算译完，单独再译一次。  python -m unittest tests.translate.test_page_check"""
import json
import re
import shutil
import threading
import unittest
from unittest import mock

from easyread.engines import engines
from easyread.translate import page_boundary, page_check, page_scope, translate
from tests.translate.test_translate import make_ws

PAGE2 = ("Install the filter cartridge before turning on the water supply. Rotate the housing clockwise until it locks, "
         "then flush the system for five minutes and check every joint for leaks before regular use.")


def block(page, en="x"):
    return {"id": f"p{page}-1", "type": "para", "page": page, "en": en, "zh": "译文"}


class MissingPagesTest(unittest.TestCase):
    def setUp(self):
        self.ws = make_ws(2)
        self.addCleanup(shutil.rmtree, self.ws.root, ignore_errors=True)
        (self.ws.root / "extract" / "page-002.txt").write_text(PAGE2 + "\n\n2\n", encoding="utf-8")

    def test_page_with_text_but_no_blocks_is_missing(self):
        self.assertEqual(page_check.missing_pages(self.ws, [1, 2], {"blocks": [block(1)]}), [2])

    def test_missing_and_continued_pages_in_non_latin_scripts(self):
        for sentence in ("يبدأ المؤقّت عندما يفتح القارئ الصفحة الثانية. ",
                         "אנחנו חוזרים אל העמוד הראשון של הספר. ",
                         "请先阅读这一整段正文，然后看下一个例子。", "पाठक दूसरी बार वही पृष्ठ पढ़ता है। "):
            text = sentence * 8
            (self.ws.root / "extract" / "page-002.txt").write_text(text,encoding="utf-8")
            self.assertEqual(page_check.missing_pages(self.ws,[1,2],{"blocks":[block(1)]}),[2])
            self.assertEqual(page_check.missing_pages(self.ws,[1,2],{"blocks":[block(1,text)]}),[])
            self.assertEqual(page_check.stale_done(self.ws,{"blocks":[block(1)], "translation":{"done_pages":[1,2]}}),[2])

    def test_multiline_original_is_not_requested_twice_or_replaced_by_translation(self):
        text = "يبدأ المؤقّت عندما يفتح القارئ الصفحة الثانية. ويتوقّف عندما يعثر القارئ على الجملة نفسها مجددًا. " * 3
        (self.ws.root / "extract/page-002.txt").write_text(text, encoding="utf-8")
        wrapped = text.replace(" ", "\n")
        present = {"blocks": [block(1, "previous\n" + wrapped)], "translation": {"done_pages": [1, 2]}}
        self.assertEqual(page_check.missing_pages(self.ws, [1, 2], present), [])
        self.assertEqual(page_check.stale_done(self.ws, present), [])
        present["blocks"] = [dict(block(1), zh=text)]
        self.assertEqual(page_check.missing_pages(self.ws, [1, 2], present), [2])

    def test_correct_only_a_unique_whole_page_and_an_attested_title(self):
        title = "كيف تعود إلى موضعك في الصفحة؟"
        first = self.ws.root / "extract/page-001.txt"
        first.write_text(title + "\n" + "الصفحة الأولى. " * 20, encoding="utf-8")
        self.ws.update("paper", lambda p: p["meta"].update(title_en=title))
        data = {"meta": {"title_en": "Finding your place on the page"},
                "blocks": [block(1), dict(block(1, PAGE2.replace(" ", "\n")), id="p1-2")]}
        page_check.anchor_source(self.ws, [1, 2], data)
        self.assertEqual(data["meta"]["title_en"], title)
        self.assertEqual([b["page"] for b in data["blocks"]], [1, 2])
        data["blocks"][1]["page"] = 1
        first.write_text(PAGE2, encoding="utf-8")
        page_check.anchor_source(self.ws, [1, 2], data)
        self.assertEqual(data["blocks"][1]["page"], 1)
        first.write_text("First", encoding="utf-8")
        data["blocks"][1]["en"] = "from page one. " + PAGE2
        page_check.anchor_source(self.ws, [1, 2], data)
        self.assertEqual(data["blocks"][1]["page"], 1)

    def test_discard_only_an_attested_model_echo_not_genuine_repetition(self):
        first = self.ws.root / "extract/page-001.txt"
        tail = "يبدأ المؤقّت عندما يفتح القارئ الصفحة الثانية. ويتوقّف عندما يعثر القارئ على الجملة نفسها مجددًا."
        intro = "الوقت والموضع\n"
        first.write_text(intro + tail, encoding="utf-8")
        full = dict(block(1, intro + tail), zh="时间与位置\n计时开始。")
        echo = dict(block(1, tail), zh="计时开始。", id="p1-2")
        data = {"blocks": [full, echo, block(2, PAGE2)]}
        page_check.anchor_source(self.ws, [1], data)
        self.assertEqual(data["blocks"], [full])
        # The provider can also mislabel the next page as the current one,
        # and vary a single word in its second translation of the same tail.
        translated = "نقرأ النص مرة أخرى ونقارن بين الجملتين ونعود إلى الموضع الذي بدأنا عنده. " * 2
        whole = dict(full, zh="عنوان\n" + translated)
        again = dict(echo, zh=translated.replace("الجملتين", "النصين", 1))
        data = {"blocks": [whole, again, dict(block(1, PAGE2), id="p1-3")]}
        page_check.anchor_source(self.ws, [1], data)
        self.assertEqual(data["blocks"], [whole])
        for different in (dict(echo, zh="单独的译文"), dict(echo, role="footnote")):
            data = {"blocks": [full, different]}
            page_check.anchor_source(self.ws, [1], data)
            self.assertEqual(data["blocks"], [full, different])
        first.write_text(intro + tail + "\n" + tail, encoding="utf-8")
        repeated = dict(full, en=intro + tail + "\n" + tail)
        data = {"blocks": [repeated, echo]}
        page_check.anchor_source(self.ws, [1], data)
        self.assertEqual(data["blocks"], [repeated, echo])

    def test_reference_heading_must_be_a_whole_line(self):
        path = self.ws.root / "extract" / "page-002.txt"
        for title in ["٢. قائمة المراجع","المصادر والمراجع","מקורות","संदर्भ सूची","Références bibliographiques",
                      "Literaturverzeichnis","参考文献","參考文獻","참고 문헌","Библиография","Kaynakça","Tài liệu tham khảo"]:
            with self.subTest(title=title):
                path.write_text("Body\n"+title+"\n[1] Smith",encoding="utf-8")
                self.assertEqual(page_scope.references_page(self.ws),2)
                path.write_text("Body\n"+title+" 22\n[1] Smith",encoding="utf-8")
                self.assertIsNone(page_scope.references_page(self.ws))

    def test_continuation_or_wrong_page_number_is_not_missing(self):
        # 上一页那段接着写到这页，或者模型把块标成了第 1 页：原文在块里能找到
        en = "Some text on page one. " + PAGE2.replace("clockwise", "clock-\nwise")
        self.assertEqual(page_check.missing_pages(self.ws, [1, 2], {"blocks": [block(1, en)]}), [])

    def test_blank_or_reference_pages_are_not_checked(self):
        self.assertEqual(page_check.missing_pages(self.ws, [1, 2], {"blocks": [block(1)], "references": [{"n": 1}]}), [])
        (self.ws.root / "extract" / "page-002.txt").write_text("Figure 3\n\n2\n", encoding="utf-8")
        self.assertEqual(page_check.missing_pages(self.ws, [1, 2], {"blocks": [block(1)]}), [])

    def test_bibliography_page_without_entries_is_missing(self):
        # The model gave the References heading block but forgot the entries: they would be lost for good.
        (self.ws.root / "extract" / "page-002.txt").write_text(
            "The end of the conclusion.\nReferences\n" + "Carlos E. Jimenez, John Yang, and Karthik Narasimhan. SWE-bench. In ICLR, 2024.\n" * 3,
            encoding="utf-8")
        heading = {"id": "refs", "type": "references", "page": 2, "en": "References", "zh": "参考文献"}
        self.assertEqual(page_check.missing_pages(self.ws, [1, 2], {"blocks": [block(1), heading]}), [2])
        self.assertEqual(page_check.missing_pages(self.ws, [2], {"blocks": [heading]}), [2])  # a one-page batch too
        entries = [{"id": "Jimenez-2024", "text": "Carlos E. Jimenez …"}]
        self.assertEqual(page_check.missing_pages(self.ws, [1, 2], {"blocks": [block(1), heading], "references": entries}), [])
        # A heading alone at the foot of the page, entries starting on the next page: nothing is lost here.
        (self.ws.root / "extract" / "page-002.txt").write_text(PAGE2 + "\nReferences\n", encoding="utf-8")
        self.assertEqual(page_check.missing_pages(self.ws, [1, 2], {"blocks": [block(1), block(2, PAGE2), heading]}), [])


class RepairOldPapersTest(unittest.TestCase):
    """旧版本按批记完成，漏掉的页也在 done_pages 里：文献库列表里查一次，改回没译。"""

    def setUp(self):
        self.ws = make_ws(3)
        self.addCleanup(shutil.rmtree, self.ws.root, ignore_errors=True)
        other = ("Store the device in a dry place away from direct sunlight. Clean the outer surface with a soft cloth "
                 "and never use solvents, because they damage the coating and void the warranty.")
        (self.ws.root / "extract" / "page-002.txt").write_text(other, encoding="utf-8")
        (self.ws.root / "extract" / "page-003.txt").write_text(PAGE2, encoding="utf-8")
        # 第 3 页的原文其实在第 1 页那段里（续文），不算漏
        cont = "Intro. " + PAGE2
        self.ws.update("paper", lambda p: p.update(blocks=[block(1, cont)], translation={"done_pages": [1, 2, 3]}))

    def test_unmarks_only_empty_pages_once(self):
        from easyread.library.library import Library
        lib = Library(self.ws.root.parent)
        item = lib.summary(self.ws)
        self.assertEqual(sorted(self.ws.load("paper")["translation"]["done_pages"]), [1, 3])
        self.assertEqual((item["done_pages"], item["todo"]), (2, "2"))
        self.ws.update("paper", lambda p: p["translation"].update(done_pages=[1, 2, 3]))
        lib.summary(self.ws)  # 已经查过，不再动
        self.assertEqual(sorted(self.ws.load("paper")["translation"]["done_pages"]), [1, 2, 3])


class RetryMissingPageTest(unittest.TestCase):
    def setUp(self):
        self.ws = make_ws(2)
        self.addCleanup(shutil.rmtree, self.ws.root, ignore_errors=True)
        (self.ws.root / "extract" / "page-002.txt").write_text(PAGE2, encoding="utf-8")
        self.cfg = {"engine": "openai", "batch_pages": 2, "concurrency": 1, "openai": {"vision": False}}
        for p in (mock.patch.object(translate.pdfwork, "locate"), mock.patch.object(translate, "tex_problems", return_value=[]),
                  mock.patch.object(translate.netcheck, "problem", return_value=None)):
            p.start()
            self.addCleanup(p.stop)

    def run_pages(self, replies):
        calls = []

        def run(cfg, prompt, cwd, images=None, cancel=None, meter=None):
            calls.append(prompt)
            reply = replies[len(calls) - 1]
            return json.dumps(reply if isinstance(reply, dict) else {"blocks": reply})
        with mock.patch.object(engines, "run", side_effect=run):
            failed = translate.translate_pages(self.ws, self.cfg, [1, 2], threading.Event(), lambda *a: None)
        return failed, calls, self.ws.load("paper")["translation"]["done_pages"]

    def test_missing_page_is_translated_again_alone(self):
        failed, calls, done = self.run_pages([[block(1)], [block(2)]])
        self.assertEqual(failed, {})
        self.assertEqual(len(calls), 2)
        self.assertEqual(sorted(done), [1, 2])
        self.assertEqual(sorted(b["page"] for b in self.ws.load("paper")["blocks"]), [1, 2])

    def test_still_missing_is_reported_not_marked_done(self):
        failed, calls, done = self.run_pages([[block(1)], []])
        self.assertEqual(list(failed), [2])
        self.assertEqual(done, [1])

    def test_displaced_section_title_and_fused_body_at_page_break(self):
        title = "Selecting the correct volume for the reading room"
        intro = "To find a volume in the archive, readers have two options:"
        items = ["Checking the printed catalogue for its shelf number.",
                 "Checking the online record for its current location."]
        extract = self.ws.root / "extract"
        (extract / "page-001.txt").write_text("Let us begin.\n\nI - " + title, encoding="utf-8")
        (extract / "page-002.txt").write_text("\n\n".join([intro, *items]), encoding="utf-8")
        heading = {**block(1, title), "type": "heading"}
        fused = {**block(2, " ".join([intro, *items])), "type": "heading"}
        self.assertEqual(page_check.displaced_heading(self.ws, [2], [fused]), 2)
        self.assertEqual(page_check.displaced_heading(self.ws, [1], [block(1)]), 1)
        listing = {"type": "list", "page": 2, "items": [{"en": item} for item in items]}
        self.assertEqual(page_check.displaced_heading(self.ws, [1], [heading]), 1)
        failed, calls, done = self.run_pages([[block(1), fused]])
        self.assertEqual((failed, len(calls), sorted(done)), ({}, 1, [1, 2]))
        self.assertEqual(self.ws.load("paper")["blocks"][1]["en"], fused["en"])
        self.assertTrue(self.ws.load("discussion")["entries"])

    def test_skipped_page_opening_before_heading(self):
        end = "Readers can find the correct volume because"
        opening = "each shelf has a unique printed label at the front."
        title = "Finding a volume"
        extract = self.ws.root / "extract"
        (extract / "page-001.txt").write_text(end, encoding="utf-8")
        (extract / "page-002.txt").write_text(opening + "\n" + title, encoding="utf-8")
        cut = block(1, end)
        heading = {**block(2, title), "type": "heading"}
        for saved, current in ((cut, heading), (heading, cut)):
            self.ws.update("paper", lambda paper: paper.update(blocks=[saved]))
            self.assertEqual(page_check.missing_continuation(self.ws, [current["page"]], [current]), 2)
        self.ws.update("paper", lambda paper: paper.update(blocks=[]))
        bad = [cut, heading]
        failed, calls, done = self.run_pages([bad, bad])
        self.assertEqual(len(calls), 2)
        self.assertTrue(failed)
        self.assertEqual(done, [1, 2])
        self.assertEqual(list(failed), [2])
        self.assertEqual(self.ws.load("paper")["translation"]["boundary_pending"], [2])
        with mock.patch.object(engines, "run", return_value='{"zh":"完整的一句。"}') as repair:
            failed = translate.translate_pages(self.ws, self.cfg, [], threading.Event(), lambda *a: None, repair_only=[2])
        self.assertEqual(failed, {})
        self.assertEqual(repair.call_count, 1)
        self.assertIn(end + " " + opening, repair.call_args.args[1])
        self.assertNotIn(title, repair.call_args.args[1])
        self.assertIn(opening, self.ws.load("paper")["blocks"][0]["en"])
        self.assertEqual(self.ws.load("paper")["translation"]["boundary_pending"], [])

    def test_parallel_boundary_repairs_the_last_batch_in_either_commit_order(self):
        tail = "We stopped at the old railway station to collect"
        seam = "the samples that were waiting on the platform."
        next_para = "Their labels were carefully recorded before departure."
        for page, text in [(1, tail), (2, seam + "\n\n" + next_para)]:
            (self.ws.root / "extract" / f"page-{page:03}.txt").write_text(text, encoding="utf-8")
        self.cfg.update(batch_pages=1, concurrency=2)
        for first in (1, 2):
            for left, right in ((True, False), (False, False), (True, True), (False, True)):
                with self.subTest(first=first, left=left, right=right):
                    self.ws.update("paper", lambda p: p.update(blocks=[], translation={"done_pages": []}))
                    committed = threading.Event()
                    calls = {1: [], 2: []}
                    repairs = []
                    original_merge = translate.merge_blocks

                    def merge(ws, data, **kwargs):
                        result = original_merge(ws, data, **kwargs)
                        if first in kwargs["done"]:
                            committed.set()
                        return result

                    def run(cfg, prompt, *args):
                        if "待译原文：" in prompt:
                            self.assertEqual(sorted(self.ws.load("paper")["translation"]["done_pages"]), [1, 2])
                            self.assertIn(tail + " " + seam, prompt)
                            self.assertNotIn(next_para, prompt)
                            self.assertFalse(args[1])
                            repairs.append(prompt)
                            return json.dumps({"zh": "我们在车站采集了站台上的样本。"})
                        page = int(prompt.split("这次只处理第 ")[1].split(" ")[0])
                        calls[page].append(prompt)
                        if page != first:
                            self.assertTrue(committed.wait(3))
                        if page == 1:
                            item = block(1, tail + " " + seam if left else tail)
                            item["zh"] = "我们在车站采集了站台上的样本。" if left else "我们在车站采集"
                        else:
                            item = block(2, seam + " ‖ " + next_para if right else next_para)
                            item["zh"] = "站台上的样本。‖标签已记录。" if right else "标签已记录。"
                        return json.dumps({"blocks": [item]})

                    with mock.patch.object(translate, "merge_blocks", merge), mock.patch.object(engines, "run", run):
                        failed = translate.translate_pages(self.ws, self.cfg, [1, 2], threading.Event(), lambda *a: None)
                    self.assertEqual(failed, {})
                    self.assertEqual([len(calls[i]) for i in (1, 2)], [1, 1])
                    self.assertEqual(len(repairs), int(not left and not right))
                    paper = self.ws.load("paper")
                    self.assertEqual(sorted(paper["translation"]["done_pages"]), [1, 2])
                    self.assertEqual(" ".join(b["en"] for b in paper["blocks"]), " ".join([tail, seam, next_para]))
                    self.assertEqual(sum(b["zh"].count("站台上的样本") for b in paper["blocks"]), 1)
                    self.assertEqual(paper["blocks"][1]["en"], next_para)
                    self.assertEqual(paper["blocks"][1]["zh"], "标签已记录。")

    def test_standalone_opening_is_kept_on_its_page(self):
        first = "The previous experiment ended before the weekend."
        opening = "A second experiment measured the effect of temperature."
        later = "We collected samples from the same location."
        for page, text in [(1, first), (2, opening + "\n\n" + later)]:
            (self.ws.root / "extract" / f"page-{page:03}.txt").write_text(text, encoding="utf-8")
        failed, calls, done = self.run_pages([[block(1, first), block(2, later)],
                                              {"zh": "第二个实验测量了温度的影响。"}])
        self.assertEqual((failed, len(calls), sorted(done)), ({}, 2, [1, 2]))
        self.assertIn(opening, calls[1])
        self.assertNotIn(later, calls[1])
        self.assertEqual([b["en"] for b in self.ws.load("paper")["blocks"]], [first, opening, later])

    def test_first_worker_went_one_sentence_too_far_in_same_paragraph(self):
        left, seam = "We stored the samples", "overnight."
        extra, later = "The sample labels were recorded.", "Temperature was measured after transport."
        (self.ws.root / "extract/page-001.txt").write_text(left, encoding="utf-8")
        (self.ws.root / "extract/page-002.txt").write_text(" ".join([seam, extra, later]), encoding="utf-8")
        self.cfg["batch_pages"] = 1
        ahead = {**block(1, f"{left} {seam} ‖ {extra}"), "zh": "样品放了一夜。‖记录了标签。"}
        failed, calls, _ = self.run_pages([[ahead], [block(2, later)]])
        self.assertEqual((failed, len(calls)), ({}, 2))
        result = self.ws.load("paper")["blocks"]
        self.assertEqual([(b["page"], b["en"]) for b in result], [(1, left + " " + seam), (2, extra), (2, later)])
        self.assertEqual(result[1]["zh"], "记录了标签。")

    def test_confirmed_sentences_are_checkpointed_individually(self):
        left = "We collected the samples"
        end = "before sunset."
        first = "All labels were recorded before departure."
        second = "We also measured the temperature at the station."
        later = "Their final destination was the central laboratory."
        (self.ws.root / "extract/page-001.txt").write_text(left, encoding="utf-8")
        (self.ws.root / "extract/page-002.txt").write_text("\n".join([end, first, second, later]), encoding="utf-8")
        failed, calls, done = self.run_pages([[block(1, left + " " + end), block(2, later)], {"zh": "记录了标签。"}, {}])
        self.assertEqual((list(failed), done), ([2], [1, 2]))
        self.assertIn(first, calls[1])
        self.assertNotIn(second, calls[1])
        self.assertIn(second, calls[2])
        self.assertEqual([b["en"] for b in self.ws.load("paper")["blocks"]], [left + " " + end, first, later])
        with mock.patch.object(engines, "run", return_value='{"zh":"测量了温度。"}') as run:
            self.assertEqual(translate.translate_pages(self.ws, self.cfg, [], threading.Event(), lambda *a: None, repair_only=[2]), {})
        self.assertEqual(run.call_count, 1)
        self.assertIn(second, run.call_args.args[1])
        self.assertNotIn(first, run.call_args.args[1])
        self.assertEqual([b["en"] for b in self.ws.load("paper")["blocks"]], [left + " " + end, first, second, later])

    def test_a_sentence_printed_on_both_pages_can_appear_twice(self):
        source = "These conditions apply throughout the following experiment."
        for page in (1, 2):
            (self.ws.root / "extract" / f"page-{page:03}.txt").write_text(source, encoding="utf-8")
        failed, calls, done = self.run_pages([[block(1, source), block(2, source)]])
        self.assertEqual((failed, len(calls), sorted(done)), ({}, 1, [1, 2]))

    def test_28_pages_survive_a_quota_error_repairing_page_15(self):
        ws = make_ws(28)
        self.addCleanup(shutil.rmtree, ws.root, ignore_errors=True)
        pages = list(range(1, 29))
        texts = {n: f"Experiment {n} recorded measurements for this group." for n in pages}
        texts[14] = "We kept the prepared samples"
        tail = "overnight."
        for page, source in texts.items():
            printed = tail + " " + source if page == 15 else source
            (ws.root / "extract" / f"page-{page:03d}.txt").write_text(printed, encoding="utf-8")
        seen, repairs = [], []
        def run(cfg, prompt, cwd, images, cancel, meter):
            batch = re.search(r"这次只处理第 ([\d, ]+) 页", prompt)
            if batch:
                batch_pages = list(map(int, batch[1].split(",")))
                seen.extend(batch_pages)
                return json.dumps({"blocks": [block(n, texts[n]) for n in batch_pages]})
            self.assertEqual(ws.load("paper")["translation"]["done_pages"], pages)
            self.assertIn(texts[14] + " " + tail, prompt)
            self.assertNotIn(texts[15], prompt)
            self.assertFalse(images)
            repairs.append(prompt)
            if len(repairs) == 1:
                raise engines.EngineError("usage limit")
            return json.dumps({"zh": "我们将制备好的样品留置过夜。"})
        with mock.patch.object(engines, "run", run):
            failed = translate.translate_pages(ws, dict(self.cfg, concurrency=4), pages, threading.Event(), lambda *a: None)
            self.assertEqual(failed, {15: "usage limit"})
            saved = ws.load("paper")
            self.assertEqual(saved["translation"]["boundary_pending"], [15])
            self.assertEqual(sorted(seen), pages)
            self.assertEqual(translate.translate_pages(ws, self.cfg, [], threading.Event(), lambda *a: None, repair_only=[15]), {})
        final = ws.load("paper")
        self.assertEqual(len(repairs), 2)
        self.assertEqual(len(seen), 28)
        self.assertEqual(final["translation"]["boundary_pending"], [])
        self.assertEqual(final["blocks"][:13] + final["blocks"][14:], saved["blocks"][:13] + saved["blocks"][14:])
        self.assertEqual(final["blocks"][13]["en"], texts[14] + " " + tail)
        self.assertEqual(final["blocks"][13]["zh"], "我们将制备好的样品留置过夜。")

    def test_second_paragraph_before_the_heading_missing_after_a_correct_continuation(self):
        tail = "The previous experiment was repeated because"
        continuation = "the first sample had been stored overnight."
        paragraph = "The new samples were collected before the morning train arrived."
        title = "Results from the second experiment"
        (self.ws.root / "extract/page-001.txt").write_text(tail, encoding="utf-8")
        (self.ws.root / "extract/page-002.txt").write_text(
            f"{continuation}\n\n{paragraph}\n\nII – {title}", encoding="utf-8")
        heading = {**block(2, title), "type": "heading"}
        complete_first = block(1, tail + " " + continuation)
        # The second page arrives first: retry the omitted independent paragraph
        # on that page without asking for the continuation expected from page 1.
        with self.assertRaises(page_boundary.BoundaryMismatch) as caught:
            page_boundary.check(self.ws, [2], [heading])
        self.assertIn(paragraph, caught.exception.correction)
        self.assertNotIn(continuation, caught.exception.correction)
        failed, calls, done = self.run_pages([[complete_first, heading],
                                              {"zh": "晨班火车抵达前采集了新样本。"}])
        self.assertEqual((failed, len(calls), sorted(done)), ({}, 2, [1, 2]))
        self.assertEqual([b["en"] for b in self.ws.load("paper")["blocks"]], [complete_first["en"], paragraph, title])


if __name__ == "__main__":
    unittest.main()
