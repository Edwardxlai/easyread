"""Synthetic PDF tags exercise the repairs without platform-dependent fonts."""
import unittest

from easyread.pdf.marked_text import _boundaries, _clusters, _reorder, _space_units, restore_marked


def row(letter, pos):
    return [letter, pos*10, 0, pos*10+8, 16]


def text_of(units):
    return "".join(g[0] for cluster, _, _ in units for g in cluster)


class MarkedText(unittest.TestCase):
    def test_actualtext_cluster_removes_only_the_duplicate_in_the_same_mark(self):
        # The shaper drew the letter and the vowel as two objects. PDFium
        # expanded the same two-character ActualText value for each of them.
        chars = [row(c, i) for i, c in enumerate("بَ بَ بَ")]
        tags = ([(1, 2, 3, "بَ")]*2 + [(0, 0, 0, "")] + [(4, 2, 3, "بَ")]*2
                + [(5, 2, 0, "")] + [(6, 2, 7, "بَ")]*2)
        units = _clusters(chars, tags)
        self.assertEqual(text_of(units), "بَ بَ")
        self.assertEqual(units[0][0], chars[:2])
        self.assertEqual(units[-1][0], chars[-2:])

    def test_actualtext_cannot_inject_hidden_content_or_replace_clipped_text(self):
        for raw, described in (("ب", "بَ"), ("بَ", "تَ"), ("بَ", "secret"), ("بَبَ", "بَ")):
            with self.subTest(raw=raw, described=described):
                chars = [row(c, i) for i, c in enumerate(raw)]
                units = _clusters(chars, [(1, 2, 3, described)]*len(chars))
                self.assertEqual(text_of(units), raw)
                self.assertEqual([g for group, _, _ in units for g in group], chars)
        chars = [row(c, i) for i, c in enumerate("بَ")]
        self.assertEqual(restore_marked("clipped", chars, None, [], 0), "clipped")
        self.assertEqual(restore_marked("بَ", chars, None, [], 90), "بَ")

    def test_reversed_chars_keep_number_and_latin_runs_and_move_marks_with_letters(self):
        for text in ("١٢٣", "12.5", "PDF", "س9"):
            units = [([row(c, i)], 7, 9) for i, c in enumerate(text)]
            self.assertEqual(text_of(_reorder(units)), text)
        units = [([row("ت", 0)], 1, 2), ([row("ب", 1), row("َ", 1)], 2, 2)]
        self.assertEqual(text_of(_reorder(units)), "بَت")
        self.assertEqual(text_of(_reorder([units[0], (units[1][0], 2, 3)])), "تبَ")

    def test_indic_spaces_and_persian_joiners_require_explicit_neighboring_objects(self):
        cache = {1:(0, 5, "مت"), 2:(0, 7, "تن")}
        units = [([row("ی", 0)], 1, 0), ([row(" ", 1)], 0, 0), ([row("خ", 2)], 2, 0)]
        self.assertEqual(text_of(_space_units(units, {}, cache)), "ی خ")
        self.assertEqual(text_of(_space_units(units, {(5, 7):"\u200c"}, cache)), "ی\u200cخ")
        self.assertEqual(text_of(_space_units(units, {(7, 5):"\u200c"}, cache)), "ی خ")
        units = [([row("क", 0)], 1, 0), ([row("थ", 2)], 2, 0)]
        self.assertEqual(text_of(_space_units(units, {(5, 7):" "}, cache)), "क थ")

    def test_mirrored_brackets_only_at_a_marked_rtl_boundary(self):
        for source, expected in ((")PDF(", "(PDF)"), ("]13[", "[13]"), (")2.0)", "(2.0)")):
            units = [([row(c, i if 0 < i < len(source)-1 else len(source)-1-i)], 1, 8 if i in (0, len(source)-1) else 0)
                     for i,c in enumerate(source)]
            self.assertEqual("".join(g[0] for g in _boundaries(units)), expected)
            self.assertEqual("".join(g[0] for g in _boundaries([(group,obj,0) for group,obj,_ in units])), source)
            units[0][0][0][2:] = [100, 105, 120]
            self.assertEqual("".join(g[0] for g in _boundaries(units)), source)

    def test_punctuation_keeps_decimal_points_and_times(self):
        for source, expected in (("،09:15:08","09:15:08،"), ("%،12.5","12.5%،")):
            units = [([row(c,i)], 1 if c in "%،" else 2, 7 if c in "%،" else 0)
                     for i,c in enumerate(source)]
            self.assertEqual("".join(g[0] for g in _boundaries(units)), expected)
            self.assertEqual("".join(g[0] for g in _boundaries([(group,1,rev) for group,_,rev in units])), source)
