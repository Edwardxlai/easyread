"""Reading order in tagged PDFs, including untrusted and partially visible pages."""
from collections import Counter
from contextlib import closing
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest

from pypdf import PdfWriter
from pypdf.generic import BooleanObject, DecodedStreamObject, DictionaryObject, NameObject, RectangleObject
from pypdfium2 import raw

from easyread.chat import documents
from easyread.pdf import pdfwork, selectable_text
from easyread.pdf.marked_text import tagged_pages
from easyread.pdf.tagged_text import _Glyph, _compatible, _project


def marked_document(*, crop=False, rotation=0, mode=0, clip=False):
    writer = PdfWriter()
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                             NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica"),
                             NameObject("/Encoding"): NameObject("/WinAnsiEncoding")})
    root = writer.root_object if hasattr(writer, "root_object") else writer._root_object
    root[NameObject("/ViewerPreferences")] = DictionaryObject({NameObject("/Direction"): NameObject("/R2L")})
    root[NameObject("/MarkInfo")] = DictionaryObject({NameObject("/Marked"): BooleanObject(True)})
    page = writer.add_blank_page(width=600, height=180)
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
    content = DecodedStreamObject()
    prefix = "0 0 300 180 re W n " if clip else ""
    content.set_data((prefix + f"/Span << /MCID 0 >> BDC BT /F1 14 Tf {mode} Tr 35 100 Td "
                      "(Read this note first.) Tj ET EMC\n"
                      "/Span << /MCID 1 >> BDC BT /F1 14 Tf 340 100 Td (Read this note first.) Tj ET EMC")
                     .encode("ascii"))
    page[NameObject("/Contents")] = writer._add_object(content)
    if crop:
        page.cropbox = RectangleObject([0, 0, 220, 180])
    if rotation:
        page.rotate(rotation)
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


class MarkedGeometry(unittest.TestCase):
    def test_only_overlaid_marks_are_removed_and_ligatures_are_not_mirrored(self):
        # Logical word سَلام, painted left to right as م / لا / سَ + a raised copy.
        glyphs = [
            _Glyph("م", 10, 50, 8, 15, 0, True), _Glyph("لا", 18, 50, 9, 15, 0, True),
            _Glyph("سَ", 29, 53, 3, 15, 1, False), _Glyph("سَ", 27, 50, 10, 15, 2, True),
            _Glyph("سَ", 37, 50, 10, 15, 2, True),
        ]
        rows = _project(glyphs, 100, 100)
        self.assertEqual("".join(row[0] for row in rows), "سَسَلام")
        self.assertGreater(rows[0][1], rows[-1][1])
        self.assertEqual(rows[-1][1], .1)

    def test_only_matching_unicode_with_attested_letters_is_usable(self):
        self.assertTrue(_compatible("ُننُ", "نُ", Counter()))
        self.assertTrue(_compatible("بَابَ", "بَا", Counter()))
        self.assertTrue(_compatible("س ٢٤ )PDF)", "س ٢٤ (PDF)", Counter()))
        self.assertTrue(_compatible("القر اة", "القراءة", Counter("ء")))
        for raw_text, candidate in [("ق", "قل"), ("٣", "3"), ("رقم 2", "رقم 3"),
                                     ("قِراءة", "قراءة"), ("س", "hidden"), ("نُ", ""),
                                     ("بَبَ", "بَبَ secret"), ("سُةٌ", "سُ"), ("جميل جميل", "جميل")]:
            with self.subTest(candidate=candidate):
                self.assertFalse(_compatible(raw_text, candidate, Counter()))

    def test_separate_columns_and_lines_keep_their_own_contents(self):
        glyphs = [_Glyph("ت", 310, 65, 9, 12, 0, True), _Glyph("ب", 319, 65, 9, 12, 0, True),
                  _Glyph("2", 10, 65, 9, 12, 1, False), _Glyph("4", 19, 65, 9, 12, 1, False),
                  _Glyph("A", 310, 35, 9, 12, 2, False)]
        rows = _project(glyphs, 400, 100)
        self.assertEqual("".join(x[0] for x in rows).splitlines(), ["بت", "24", "A"])


@unittest.skipUnless(hasattr(raw, "FPDFPageObj_GetIsActive"), "requires PDFium object visibility support")
class TaggedPDF(unittest.TestCase):
    def test_two_columns_and_right_to_left_binding_do_not_reverse_english(self):
        data = marked_document()
        expected = ["Read this note first."] * 2
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "file.pdf"
            path.write_bytes(data)
            self.assertEqual(pdfwork.extract_text(path, root / "extract"), 1)
            text = (root / "extract" / "page-001.txt").read_text("utf8")
            self.assertEqual(text.splitlines(), expected)
            rows = json.loads(selectable_text.page_file(root, path, 1).read_text("utf8"))
            self.assertEqual("".join(row[0] for row in rows).splitlines(), expected)
            self.assertTrue(all(0 <= v <= 1 for g in rows for v in g[1:]))
            self.assertLess(rows[0][1], .2)
            self.assertGreater(rows[-1][1], .6)
            self.assertEqual(path.read_bytes(), data)
        attached, truncated = documents._pdf_text(data)
        self.assertFalse(truncated)
        self.assertEqual(attached.removeprefix("[1] ").splitlines(), expected)

    def test_partial_hidden_cropped_and_rotated_pages_use_the_native_path(self):
        for opts in ({"crop": True}, {"rotation": 90}, {"mode": 3}, {"clip": True}, {}):
            with self.subTest(opts=opts):
                data = marked_document(**opts)
                with pdfwork.open_pdf(data) as doc, tagged_pages(doc, data) as tags:
                    self.assertIsNotNone(tags)
                    limit = None if opts else 5
                    with closing(doc[0]) as page, closing(page.get_textpage()) as tp:
                        native = pdfwork.read_page_text(page, tp, limit=limit)
                        result = pdfwork.read_page_text(page, tp, tagged=tags, limit=limit)
                        self.assertEqual(result, native)
                        if not opts:
                            self.assertLessEqual(len(result[0]), 5)
                        if opts.get("crop"):
                            self.assertEqual(result[0].count("Read"), 1)
