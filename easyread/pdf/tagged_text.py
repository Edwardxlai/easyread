"""Reassemble tagged, horizontal PDF glyphs using their original advances.

Some exporters (notably Typst) draw several copies of an entire vowel cluster
at one location. A right-to-left viewer preference can also make PDFium swap
whole English words. Use the marked content sequence, not guessed word boxes,
only when both parsers agree on the visible character inventory.
"""
from __future__ import annotations

from collections import Counter
from ctypes import addressof, byref, c_int, c_uint
from dataclasses import dataclass, replace
from itertools import groupby
import logging
import math
import unicodedata as ud

from pdfminer.pdfdevice import PDFTextDevice
from pdfminer.pdffont import PDFUnicodeNotDefined
from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
from pdfminer.pdfpage import PDFPage
from pypdfium2 import raw

from .marked_text import _tags

_MAX_GLYPHS = 100_000
_MIRROR = str.maketrans({")": "(", "]": "[", "}": "{", "»": "«", "”": "“", "’": "‘"})


class _Ambiguous(Exception):
    """Use the normal PDFium path for unsupported pages."""


@dataclass(frozen=True)
class _Glyph:
    text: str
    x: float
    y: float
    width: float
    height: float
    mcid: int
    reverse: bool
    span: int = 0


class _Device(PDFTextDevice):
    def begin_page(self, page, ctm):
        self.tags = []
        self.glyphs = []
        self.serial = self.figure_depth = 0

    def begin_figure(self, *args):
        self.figure_depth += 1

    def end_figure(self, *args):
        self.figure_depth -= 1

    def begin_tag(self, tag, props=None):
        if len(self.tags) >= 32:
            raise _Ambiguous
        data = props if isinstance(props, dict) else {}
        value = data.get("ActualText")
        actual = ""
        if value is not None:
            if not isinstance(value, bytes) or not 4 <= len(value) <= 64:
                raise _Ambiguous
            actual = value.decode("utf-16")
        self.serial += 1
        self.tags.append((tag.name, data.get("MCID"), actual, self.serial))

    def end_tag(self):
        self.tags.pop()

    def _metrics(self, matrix, font, fontsize, scaling, rise, cid):
        xx, xy, yx, yy, x, y = matrix
        # Do not resurrect off-page text from a clipped or tiled form.
        if (self.figure_depth or len(self.glyphs) >= _MAX_GLYPHS or font.is_vertical() or abs(xy) + abs(yx) > 1e-5
                or min(xx, yy, fontsize, scaling) <= 0 or rise):
            raise _Ambiguous
        advance = font.char_width(cid) * fontsize * scaling
        if advance < 0 or not all(map(math.isfinite, (x, y, advance, xx, yy, fontsize))):
            raise _Ambiguous
        return x, y, advance * xx, fontsize * yy, advance

    def render_char(self, matrix, font, fontsize, scaling, rise, cid, ncs, graphicstate):
        x, y, width, height, advance = self._metrics(matrix, font, fontsize, scaling, rise, cid)
        mcid, span, reverse, text = None, 0, False, ""
        for tag, number, actual, serial in self.tags:
            reverse |= tag == "ReversedChars"
            if number is not None:
                mcid = number
            if actual:
                text, span = actual, serial
        if not isinstance(mcid, int) or mcid < 0:
            raise _Ambiguous
        if width:
            if not text:
                try:
                    text = font.to_unichr(cid)
                except PDFUnicodeNotDefined:
                    raise _Ambiguous from None
            if not text or len(text) > 32 or any(ud.category(c) == "Cc" for c in text):
                raise _Ambiguous
            self.glyphs.append(_Glyph(text, x, y, width, height, mcid, reverse, span))
        return advance


def _clusters(glyphs):
    # ActualText can describe several painted glyphs. A second overlaid copy
    # may also have a nonzero advance. Never collapse adjacent printed words.
    previous = None
    for g in glyphs:
        if previous:
            if previous.span and previous.span == g.span:
                previous = replace(previous, width=max(previous.width, g.x + g.width - previous.x))
                continue
            if (previous.text == g.text and previous.width < g.width and g.x <= previous.x
                    and previous.x + previous.width <= g.x + g.width and abs(previous.y - g.y) < g.height * .38
                    and any(ud.category(c).startswith("M") for c in g.text)):
                previous = g
                continue
            yield previous
        previous = g
    if previous:
        yield previous


def _lines(glyphs):
    line = []
    for g in glyphs:
        if line and abs(g.y - line[0].y) > g.height * .35:
            yield line
            line = []
        line.append(g)
    if line:
        yield line


def _runs(line):
    # The exporter emits directional runs in reading order, painting glyphs
    # from left to right *within* each one. Preserve numbers and embedded Latin.
    run, rtl = [], None
    for _, batch in groupby(line, key=lambda g: g.mcid):
        batch = list(batch)
        if any(abs(a.x + a.width - b.x) > a.height * .75 for a, b in zip(batch, batch[1:])):
            raise _Ambiguous
        directions = {ud.bidirectional(c) in ("R", "AL") for g in batch for c in g.text
                      if c.isalpha() or c.isdecimal()}
        if len(directions) > 1:
            raise _Ambiguous
        direction = next(iter(directions), None)
        if direction is None:
            if any(g.reverse for g in batch):
                direction = True
            elif run and any(not g.text.isspace() for g in batch):
                direction = False
        if run and ((rtl is not None and direction is not None and rtl != direction) or
                    abs(batch[0].x - run[-1].x - run[-1].width) > run[-1].height * .23):
            yield run[::-1] if rtl else run
            run, rtl = [], None
        run.extend(batch)
        if rtl is None:
            rtl = direction
    if run:
        yield run[::-1] if rtl else run


def _project(glyphs, width, height, *, runs=_runs):
    """Map a cluster to its printed cell; do not reverse the string inside it."""
    rows = []
    for line in _lines(_clusters(glyphs)):
        if rows:
            rows.extend([[c, 0, 0, 0, 0] for c in "\r\n"])
        previous = None
        for run in runs(line):
            left, right = min(g.x for g in run), max(g.x + g.width for g in run)
            # Independent columns can start on the very same baseline.
            if previous:
                gap = max(previous[0] - right, left - previous[1])
                if gap > run[0].height * 1.5:
                    rows.extend([[c, 0, 0, 0, 0] for c in "\r\n"])
                elif gap > run[0].height * .25 and not rows[-1][0].isspace() and not run[0].text[0].isspace():
                    rows.append([" ", 0, 0, 0, 0])
            previous = left, right
            for g in run:
                if not (0 <= g.x < g.x + g.width <= width + .01 and 0 < g.y < height):
                    raise _Ambiguous
                cell = g.width / len(g.text)
                rtl = any(ud.bidirectional(c) in ("AL", "R") for c in g.text)
                for i, c in enumerate(g.text):
                    x = g.x + cell * (len(g.text) - i - 1 if rtl else i)
                    box = (x / width, 1 - (g.y + g.height * .86) / height,
                           (x + cell) / width, 1 - (g.y - g.height * .24) / height)
                    rows.append([c, *(round(max(0, min(v, 1)), 4) for v in box)])
                    if len(rows) > _MAX_GLYPHS:
                        raise _Ambiguous
    return rows


def _visible_objects(page):
    for obj in page.get_objects(filter=[raw.FPDF_PAGEOBJ_TEXT], max_depth=1):
        active = c_int()
        r, g, b, a = c_uint(), c_uint(), c_uint(), c_uint()
        if (raw.FPDFTextObj_GetTextRenderMode(obj) != 0
                or not raw.FPDFPageObj_GetIsActive(obj, byref(active)) or not active.value
                or not raw.FPDFPageObj_GetFillColor(obj, byref(r), byref(g), byref(b), byref(a)) or not a.value
                or raw.FPDFClipPath_CountPaths(raw.FPDFPageObj_GetClipPath(obj)) > 0):
            raise _Ambiguous
        yield obj


def _visible_letters(page, tp, indices):
    # PDFium can suppress the second of two adjacent single-letter overrides.
    # Only permit such an omission for a painted, visible RTL letter for
    # which that particular object is missing from the text page.
    seen = set()
    for i in indices:
        obj = raw.FPDFText_GetTextObject(tp, i)
        if obj:
            seen.add(addressof(obj.contents))
    extra = Counter()
    for obj in _visible_objects(page):
        if addressof(obj.raw.contents) not in seen:
            _, _, actual = _tags(obj.raw)
            l, bottom, right, top = obj.get_bounds()
            if (len(actual) == 1 and actual.isalpha() and ud.bidirectional(actual) in ("R", "AL")
                    and 0 <= l < right <= page.get_width() and 0 <= bottom < top <= page.get_height()):
                extra[actual] += 1
    return extra


def _compatible(original, candidate, visible):
    def counts(text):
        return Counter("".join(ud.normalize("NFC", text).split()).translate(_MIRROR))
    before, after = counts(original), counts(candidate)
    missing = after - before
    if not after or missing - visible:
        return False
    # Surplus characters must be entire overprinted letter-and-vowel clusters.
    surplus = before - after
    marks = sum(n for c, n in surplus.items() if ud.category(c).startswith("M"))
    return (not surplus or (marks > 0 and not surplus - after and sum(surplus.values()) <= 2 * marks
                            and all(ud.category(c)[0] in "LM" for c in surplus)))


class TaggedPages:
    """Optional sequential reader owned by a single open PDF."""

    device_class = _Device

    def __init__(self, stream):
        manager = PDFResourceManager()
        self.device = self.device_class(manager)
        self.interpreter = PDFPageInterpreter(manager, self.device)
        self.pages = enumerate(PDFPage.get_pages(stream))

    def _reconstruct(self, page, tp, indices, chars, bounds):
        visible = _visible_letters(page, tp, indices)
        rows = _project(self.device.glyphs, *bounds[2:])
        before = "".join(c[0] for c in chars)
        after = "".join(c[0] for c in rows)
        if _compatible(before, after, visible):
            return rows

    def recover(self, index, page, tp, indices, chars):
        try:
            bounds = page.get_bbox()
            if (not chars or len(chars) > _MAX_GLYPHS or bounds[:2] != (0, 0)
                    or page.get_mediabox(fallback_ok=False) not in (None, bounds)
                    or page.get_cropbox(fallback_ok=False) not in (None, bounds)):
                return None
            for i, entry in self.pages:
                if i == index:
                    # PDFium's fallback media box is US Letter even for an
                    # inherited A4 box. Check the inherited values explicitly.
                    if entry.rotate or any(abs(a-b) > .005 for box in (entry.mediabox, entry.cropbox)
                                           for a, b in zip(box, bounds)):
                        return None
                    self.interpreter.process_page(entry)
                    return self._reconstruct(page, tp, indices, chars, bounds)
        except _Ambiguous:
            pass
        except Exception:
            logging.getLogger(__name__).debug("Optional PDF reading order unavailable", exc_info=True)
        return None
