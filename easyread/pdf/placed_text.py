"""Read simple, untagged text printed one positioned glyph at a time.

Some exporters paint a horizontal baseline from left to right after shaping.
The PDF text page may report a new line between *every* two letters, drop
printed spaces or reverse the contents of a ligature. Only use this route
for tightly aligned text objects with an independently verified inventory.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import replace
import unicodedata as ud

from pdfminer.pdffont import PDFUnicodeNotDefined

from .tagged_text import (_Ambiguous, _Device, _Glyph, _MIRROR, _project,
                          _visible_objects, TaggedPages)

_JOINERS = ("\u200c", "\u200d")


def _direction(g):
    for c in g.text:
        if c.isdecimal():
            return "n"
        if c.isalpha():
            return "r" if ud.bidirectional(c) in ("R", "AL") else "l"
    return ""


def _marks(s):
    return all(ud.category(c).startswith("M") for c in s)


class _PlacedDevice(_Device):
    def begin_page(self, page, ctm):
        super().begin_page(page, ctm)
        self.unmapped = Counter()
        self.objects = 0
        self.needs_mark = False
        self.last_font = None

    def begin_tag(self, tag, props=None):
        # Do not guess at a reading order if the content has explicit tags.
        raise _Ambiguous

    def render_char(self, matrix, font, fontsize, scaling, rise, cid, ncs, graphicstate):
        x, y, w, h, advance = self._metrics(matrix, font, fontsize, scaling, rise, cid)
        self.objects += 1
        try:
            text = font.to_unichr(cid)
        except PDFUnicodeNotDefined:
            # A shaped cluster may assign its entire Unicode sequence to the
            # first glyph, with no mapping for its second (painted) half.
            prev = self.glyphs[-1] if self.glyphs else None
            if (not prev or not w or self.needs_mark or self.last_font is not font
                    or abs(prev.y - y) > h * .45
                    or abs(x - prev.x - prev.width) > h * .35):
                raise _Ambiguous from None
            if not (any(_marks(c) for c in prev.text) and len(prev.text) > 1 or prev.text in ("ำ", "ຳ")):
                # An Indic split vowel can also follow the unmapped half.
                # Do not accept a bare, unmapped letter in any other context.
                if not (len(prev.text) == 1 and "\u0900" <= prev.text <= "\u09ff" and prev.text.isalpha()):
                    raise _Ambiguous from None
                self.needs_mark = True
            self.unmapped[chr(cid)] += 1
            self.last_font = None  # Never consume two consecutive unmapped glyphs.
            start = prev.x if prev.width else x
            self.glyphs[-1] = replace(prev, x=start, y=y, width=x+w-start)
            return advance
        if (not text or len(text) > 12 or (self.needs_mark and not _marks(text)) or
                any(ud.category(c).startswith("C") and c not in _JOINERS for c in text)):
            raise _Ambiguous
        self.needs_mark = False
        self.last_font = font
        self.glyphs.append(_Glyph(text, x, y, w, h, 0, False))
        return advance


def _cells(glyphs):
    cells, pending = [], ""
    for i, g in enumerate(glyphs):
        if _marks(g.text) or g.text in _JOINERS:
            # In visual order RTL marks precede their base. LTR marks come
            # after it. Some shapers give an overprinted mark a nominal width.
            right = next((p for p in glyphs[i+1:i+8] if not _marks(p.text) and p.text not in _JOINERS), None)
            left = cells[-1] if cells else None
            following = right and _direction(right) == "r"
            base = right if following else left
            if g.text in _JOINERS and (not following or not left or _direction(left) != "r"):
                raise _Ambiguous
            if (not base or not _direction(base) or (not following and _direction(base) != "l")
                    or len(base.text) + len(g.text) + len(pending) > 32
                    or abs(g.y - base.y) > base.height * .6
                    or not base.x - base.height * .5 <= g.x <= base.x + base.width + base.height * .5):
                raise _Ambiguous
            if following:
                pending += g.text
            else:
                # Spacing vowel signs (e.g. Devanagari aa) have their own advance.
                cells[-1] = replace(left, text=left.text + g.text,
                                    width=max(left.width, g.x + g.width - left.x))
            continue
        if not g.width:
            raise _Ambiguous
        if pending:
            g = replace(g, text=g.text + pending)
            pending = ""
        cells.append(g)
    if pending:
        raise _Ambiguous
    return cells


def _line(line):
    """Keep URLs, Latin runs, equations and numbers in their printed order."""
    for a, b in zip(line, line[1:]):
        if (abs(a.y - b.y) > a.height * .1 or abs(a.x + a.width - b.x) > a.height * .16
                or not a.x < b.x):
            raise _Ambiguous
    classes = [_direction(g) for g in line]
    strong = [t for t in classes if t in ("l", "r")]
    if "r" not in strong:
        return line
    rtl = strong[0] == "r"
    if strong[0] != strong[-1]:
        # A line may open with an acronym or finish with a foreign quote.
        # The position of its full stop is stronger evidence than word length.
        terminal = (".", "!", "?", "؟", "۔")
        if (line[0].text in terminal) != (line[-1].text in terminal):
            rtl = line[0].text in terminal
        else:
            rtl = strong.count("r") > strong.count("l")
    # Isolated Latin phrases in an RTL sentence can contain numbers and
    # punctuation. Conversely an RTL quotation in English may contain spaces.
    other = ("l", "n") if rtl else ("r",)
    result = []
    start = None
    last = -1
    for i, kind in enumerate([*classes, "end"]):
        # A list separated by Arabic commas contains distinct numbers. A
        # parenthesized percentage can also follow a separate sample size.
        split = (rtl and start is not None and kind == classes[last] == "n"
                 and any(g.text in ("،", "؛", "(", "[") for g in line[last+1:i]))
        if kind and start is not None and (kind not in other or split):
            end = last + 1
            if rtl and classes[last] == "n" and end < i and line[end].text in ("%", "٪"):
                end += 1
            # Keep a pair that was already painted in its usual LTR order.
            if rtl and end < i and line[end].text in (")", "]", "}"):
                close = line[end].text
                opening = {")": "(", "]": "[", "}": "{"}[close]
                if start and line[start-1].text == opening:
                    start -= 1
                    end += 1
                elif sum((g.text == opening) - (g.text == close) for g in line[start:end]) > 0:
                    end += 1
            result.extend(line[len(result):start])
            result.extend(reversed(line[start:end]))
            start = None
        if kind in other:
            if start is None:
                start = i
            last = i
    result.extend(line[len(result):])
    return result[::-1] if rtl else result


def _counts(value):
    return Counter(c for c in ud.normalize("NFD", value).translate(_MIRROR)
                   if not c.isspace() and c not in _JOINERS)


class PlacedPages(TaggedPages):
    device_class = _PlacedDevice

    def _reconstruct(self, page, tp, indices, chars, bounds):
        device = self.device
        n = sum(1 for _ in _visible_objects(page))
        if device.needs_mark or n < 6 or n * 10 < device.objects * 9:
            return None
        rows = _project(_cells(device.glyphs), *bounds[2:], runs=lambda line: [_line(line)])
        before = _counts("".join(c[0] for c in chars))
        after = _counts("".join(c[0] for c in rows))
        if after and not after - before and not (before - after) - device.unmapped:
            return rows
