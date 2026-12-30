"""PDFs with no tags and a separate positioning command for each shaped glyph."""
from contextlib import closing
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest

from pypdf import PdfWriter
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, NameObject, NumberObject, RectangleObject
from pypdfium2 import raw

from easyread.chat import documents
from easyread.pdf import pdfwork, selectable_text
from easyread.pdf.marked_text import tagged_pages
from easyread.pdf.placed_text import _cells, _line
from easyread.pdf.tagged_text import _Ambiguous, _Glyph


def cells(seq):
    return [_Glyph(text, 12 + 8*i, 40, 8, 16, 0, False) for i, text in enumerate(seq)]


def text(seq):
    return "".join(g.text for g in seq)


class PlacedGeometry(unittest.TestCase):
    def test_numbers_urls_and_split_ligatures_keep_their_internal_order(self):
        for source, expected in [
            ([".", "م", "لا", "س"], "سلام."),
            (".ةعاسلا 09:15:08 يف تأرق", "قرأت في 09:15:08 الساعة."),
            (".تناك ،%12.5 ةميقلا", "القيمة 12.5%، كانت."),
            (".ةحفصلا ]13[ رظنا", "انظر [13] الصفحة."),
            (".ةحفصلا [13] رظنا", "انظر [13] الصفحة."),
            (".)68%( 25 ךותמ 17 התייה האצותה", "התוצאה הייתה 17 מתוך 25 (68%)."),
            (".Smith et al. (2020) يف", "في Smith et al. (2020)."),
            (".اذه ]3 ،2 ،1[ صنلا", "النص [1، 2، 3] هذا."),
            ([*"AI يعانطص", "لا", *"ا ءاكذلا ةرابعل عئاش راصتخا وه."],
             "AI هو اختصار شائع لعبارة الذكاء الاصطناعي."),
            (".انه https://example.org/id/2?a=14 عجرا", "ارجع https://example.org/id/2?a=14 هنا."),
            ("Use «مكب ابحرم» now.", "Use «مرحبا بكم» now."),
            ("Use an English word.", "Use an English word."),
        ]:
            with self.subTest(source=source):
                self.assertEqual(text(_line(cells(source))), expected)

    def test_marks_and_spacing_signs_use_their_base(self):
        line = cells(["ق", "ु"])
        self.assertRaises(_Ambiguous, _cells, line)
        line = cells(["क", "ा", "म"])
        self.assertEqual(_cells(line)[0].width, 16)
        self.assertEqual(text(_line(_cells(line))), "काम")
        line = [_Glyph("ً", 12, 42, 0, 16, 0, False), _Glyph("ب", 12, 40, 7, 16, 0, False)]
        self.assertEqual(text(_line(_cells(line))), "بً")
        for dx, dy in [(70, 0), (0, 60)]:
            line[0] = _Glyph("ً", 12 + dx, 40 + dy, 0, 16, 0, False)
            self.assertRaises(_Ambiguous, _cells, line)

    def test_disjoint_columns_and_non_monotone_paint_order_are_ambiguous(self):
        a,b,c = cells("دجب")
        self.assertRaises(_Ambiguous, _line, [a,c,b])
        self.assertRaises(_Ambiguous, _line, [a,b,_Glyph("ت", 100, 40, 8, 16, 0, False)])


def document(*, clip=False, mode=0, rotation=0, cropped=False, gap=False):
    # The Unicode sequence «لا» belongs to one glyph. Its two letters must not
    # swap places just because the horizontal glyph cells run right to left.
    letters = [".", "2", "4", " ", "م", "لا", "س"]
    writer = PdfWriter()
    page = writer.add_blank_page(width=200, height=100)
    cmap = DecodedStreamObject()
    pairs = " ".join(f"<{i:02X}> <{s.encode('utf-16-be').hex()}>" for i,s in enumerate(letters, 65))
    cmap.set_data(("/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
                   "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
                   "/CMapName /U def /CMapType 2 def\n"
                   "1 begincodespacerange <00> <FF> endcodespacerange\n"
                   f"7 beginbfchar {pairs} endbfchar\n"
                   "endcmap CMapName currentdict /CMap defineresource pop end end").encode("ascii"))
    descriptor = DictionaryObject({NameObject("/Type"): NameObject("/FontDescriptor"),
                                   NameObject("/FontName"): NameObject("/TestCells"),
                                   NameObject("/FontBBox"): RectangleObject([0, -200, 600, 800]),
                                   NameObject("/Flags"): NumberObject(33)})
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                             NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/TestCells"),
                             NameObject("/FontDescriptor"): writer._add_object(descriptor),
                             NameObject("/FirstChar"): NumberObject(65),
                             NameObject("/LastChar"): NumberObject(71),
                             NameObject("/Widths"): ArrayObject([NumberObject(600) for _ in letters]),
                             NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
                             NameObject("/ToUnicode"): writer._add_object(cmap)})
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
    content = DecodedStreamObject()
    prefix = "0 0 65 100 re W n " if clip else ""
    positions = [20 + 9*i + (75 if gap and i >= 4 else 0) for i in range(len(letters))]
    stream = " ".join(f"1 0 0 1 {x} 50 Tm <{i:02X}> Tj" for i, x in enumerate(positions, 65))
    content.set_data((prefix + f"BT /F1 15 Tf {mode} Tr {stream} ET").encode("ascii"))
    page[NameObject("/Contents")] = writer._add_object(content)
    if cropped:
        page.cropbox = RectangleObject([0, 0, 64, 100])
    if rotation:
        page.rotate(rotation)
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


@unittest.skipUnless(hasattr(raw, "FPDFPageObj_GetIsActive"), "requires PDFium object visibility support")
class PlacedPDF(unittest.TestCase):
    def test_attachment_import_and_selection_share_verified_untagged_order(self):
        data = document()
        expected = "سلام 24."
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            file = root / "source.pdf"
            file.write_bytes(data)
            pdfwork.extract_text(file, root / "extract")
            self.assertEqual((root / "extract/page-001.txt").read_text("utf8"), expected)
            glyphs = json.loads(selectable_text.page_file(root, file, 1).read_text("utf8"))
            self.assertEqual("".join(row[0] for row in glyphs), expected)
            self.assertGreater(glyphs[1][1], glyphs[2][1])
            self.assertLess(glyphs[5][1], glyphs[6][1])
        self.assertEqual(documents._pdf_text(data), ("[1] " + expected + "\n", False))

    def test_untrusted_or_ambiguous_layout_leaves_the_native_path_unchanged(self):
        for opts in ({"clip": True}, {"mode": 3}, {"cropped": True}, {"rotation": 90}, {"gap": True}, {}):
            with self.subTest(opts=opts):
                data = document(**opts)
                with pdfwork.open_pdf(data) as doc, tagged_pages(doc, data) as tags:
                    with closing(doc[0]) as page, closing(page.get_textpage()) as tp:
                        limit = None if opts else 5
                        native = pdfwork.read_page_text(page, tp, limit=limit)
                        result = pdfwork.read_page_text(page, tp, tagged=tags, limit=limit)
                        self.assertEqual(result, native)
