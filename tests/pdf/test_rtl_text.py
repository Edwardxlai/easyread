"""Keep page geometry and Unicode logical text in sync while recovering visual-order PDFs."""
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from easyread.pdf.pdfwork import page_variant
from easyread.pdf.rtl_text import restore_rtl


def glyphs(text):
    return [[letter,i*10,2,i*10+8,14] for i,letter in enumerate(text)]


class RTLText(unittest.TestCase):
    def test_reorders_only_rtl_runs_without_moving_numbers_or_latin(self):
        text = "PDF 24 مالس (2026) םולש!"
        chars = glyphs(text)
        expected = "PDF 24 سلام (2026) שלום!"
        self.assertEqual(restore_rtl(text,chars),expected)
        self.assertEqual("".join(g[0] for g in chars),expected)
        self.assertEqual(restore_rtl(expected,chars),expected)
        self.assertEqual(chars[7][1],100)  # the same 'س' box, now first in the word

    def test_logical_order_and_stable_combining_marks(self):
        chars = [["ب",0,0,10,16], ["ت",12,0,24,16], ["َ",16,0,20,16]]
        self.assertEqual(restore_rtl("بتَ",chars),"تَب")
        self.assertEqual([x[0] for x in chars],["ت","َ","ب"])
        self.assertEqual(restore_rtl("تَب",chars),"تَب")

    def test_clipping_rotation_and_column_boundaries(self):
        for items,rotation in [(glyphs("مالس"),90),
                               ([["ا",0,0,7,11],["ب",8,40,18,51]],0),
                               ([["ا",0,0,7,11],["ب",220,0,228,11]],0)]:
            before = [g[:] for g in items]
            text = "".join(g[0] for g in items)
            self.assertEqual(restore_rtl(text,items,rotation),text)
            self.assertEqual(before,items)
        chars = glyphs("مالس")
        self.assertEqual(restore_rtl("clipped 123",chars),"clipped 123")
        self.assertEqual(restore_rtl("title\r\nمالس",glyphs("مالس")),"title\r\nسلام")
        self.assertIsNone(restore_rtl(None,glyphs("مالس")))

    def test_line_breaks_and_raised_marks_in_a_chromium_pdf(self):
        first = glyphs("ةلمجلا")
        second = [[g[0], g[1], 35, g[3], 50] for g in glyphs("اهسفن")]
        rows = first + [["\r",0,0,0,0],["\n",0,0,0,0]] + second
        self.assertEqual(restore_rtl("".join(g[0] for g in rows), rows), "الجملة\r\nنفسها")
        # The qaf and shadda in this PDF share a small box above the baseline.
        rows = [["ق",478,1,480,4],["ؤ",481,1,488,19],["م",487,9,494,13],
                ["ل",493,3,497,13],["ا",497,1,500,19],["ّ",477,1,478,4],["ت",465,1,476,19]]
        self.assertEqual(restore_rtl("قؤملاّت", rows), "المؤقّت")
        self.assertEqual(restore_rtl("المؤقّت", rows), "المؤقّت")

    def test_mixed_pdf_numbers_subscripts_and_final_vowels(self):
        rows = glyphs("س ") + list(reversed(glyphs("t_1"))) + glyphs(" ،09:15:08 ")
        rows += [["ن",85,0,89,12],["ا",89,0,92,12],["و",93,0,98,12],["ث",99,0,104,12],
                 [".",76,0,79,12],["ٍ",82,0,84,12]]
        result = restore_rtl("س 1_t ،09:15:08 ناوث.ٍ",rows)
        self.assertEqual(result,"س t_1 09:15:08، ثوانٍ.")
        self.assertEqual("".join(g[0] for g in rows),result)
        untouched = "س 1_t 2026 12،34"
        self.assertEqual(restore_rtl(untouched,glyphs(untouched)),untouched)

    def test_zero_area_spacer_inside_a_marked_word(self):
        def marked(space):
            return [["م",478,7,485,12],space,["ع",474,3,475,6],["ً",473,3,474,6],["ا",469,2,472,12]]
        self.assertEqual(restore_rtl("م عًا",marked([" ",472,15,472,15])),"معًا")
        for space in ([" ",472,7,475,12],[" ",472,10,472,10],[" ",0,0,0,0]):
            self.assertEqual(restore_rtl("م عًا",marked(space)),"م عًا")

    def test_concurrent_page_preview_never_publishes_an_empty_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            src=root/"pages/page-001.webp"
            src.parent.mkdir()
            with Image.new("RGB",(800,1000),"white") as image:
                image.save(src,"WEBP")
            output=root/"pages/w400/page-001.webp"
            save=Image.Image.save
            barrier=threading.Barrier(2,timeout=10)
            def write_at_once(image,path,*args,**kwargs):
                self.assertNotEqual(path,output)
                self.assertFalse(output.exists())
                barrier.wait()
                return save(image,path,*args,**kwargs)
            with patch.object(Image.Image,"save",write_at_once),ThreadPoolExecutor(2) as pool:
                requests=[pool.submit(page_variant,root,"pages/page-001.webp",400) for _ in range(2)]
                for req in requests:
                    self.assertEqual(req.result(),output)
            with Image.open(output) as result:
                self.assertEqual(result.size,(400,500))
                result.load()
            self.assertEqual(list(output.parent.glob("*.part")),[])

    def test_locked_preview_cache_falls_back_to_original_and_can_be_regenerated(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "pages/page-001.webp"
            src.parent.mkdir()
            with Image.new("RGB", (800, 1000), "white") as image:
                image.save(src, "WEBP")
            variant = src.parent / "w400" / src.name
            variant.parent.mkdir()
            variant.touch()
            with patch.object(Path, "replace", side_effect=PermissionError):
                # The fallback resolves TMPDIR aliases such as /var and Windows 8.3 paths.
                self.assertEqual(page_variant(root, "pages/page-001.webp", 400), src.resolve())
            self.assertEqual(list(variant.parent.glob("*.part")), [])
            self.assertEqual(page_variant(root, "pages/page-001.webp", 400), variant)
            self.assertGreater(variant.stat().st_size, 0)
