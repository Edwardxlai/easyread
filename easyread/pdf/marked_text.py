"""Keep PDF ActualText clusters intact and use the PDF's own direction marks.

Some producers assign one ActualText span to several painted glyph objects.
PDFium can then emit the whole span once per object, with generated spaces
between the copies. Identity of a native mark is valid only for this page.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from contextlib import contextmanager, ExitStack
from ctypes import addressof, byref, create_string_buffer, c_ubyte, c_ulong, c_ushort, sizeof
from io import BytesIO
from itertools import groupby
import logging
from pathlib import Path
import re
import unicodedata

from pypdfium2 import raw

from .rtl_text import _center, _compact

_COMPLEX = re.compile(r"[\u0590-\u109f\u1780-\u17ff\u1a00-\u1aaf\ua980-\ua9ff\ufb1d-\ufdff\ufe70-\ufeff]")


def _open(source):
    return BytesIO(source) if isinstance(source, bytes) else Path(source).open("rb")


class _Placed:
    """Avoid opening a second stream for ordinary, untagged papers."""

    def __init__(self, stack, source):
        self.stack = stack
        self.source = source
        self.pages = None

    def recover(self, index, page, tp, indices, chars):
        if (not 6 <= len(chars) <= 100_000 or raw.FPDFPage_CountObjects(page) * 3 < len(chars)
                or not any(_COMPLEX.search(g[0]) for g in chars)):
            return None
        if self.pages is None:
            try:
                from .placed_text import PlacedPages
                self.pages = PlacedPages(self.stack.enter_context(_open(self.source)))
            except Exception:
                logging.getLogger(__name__).debug("Optional PDF stream unavailable", exc_info=True)
                return None
        return self.pages.recover(index, page, tp, indices, chars)


@contextmanager
def tagged_pages(doc, source):
    """Keep the optional view of text operators local to the PDFium lock."""
    with ExitStack() as stack:
        pages = None
        if not hasattr(raw, "FPDFPageObj_GetIsActive"):
            yield None
            return
        try:
            if not raw.FPDFCatalog_IsTagged(doc):
                pages = _Placed(stack, source)
            else:
                direction = create_string_buffer(8)
                raw.FPDF_VIEWERREF_GetName(doc, b"Direction", direction, sizeof(direction))
                creator = doc.get_metadata_dict().get("Creator") or ""
                if direction.value == b"R2L" or creator.split(" ", 1)[0].casefold() == "typst":
                    from .tagged_text import TaggedPages
                    pages = TaggedPages(stack.enter_context(_open(source)))
        except Exception:
            # Optional metadata or parser failures must not block native reading.
            logging.getLogger(__name__).debug("Tagged PDF metadata unavailable", exc_info=True)
        yield pages


def _tags(obj):
    """Read short, explicit tags only. Never add invisible or unattested text."""
    reverse = span = 0
    actual = ""
    length = c_ulong()
    for i in range(min(raw.FPDFPageObj_CountMarks(obj), 32)):
        mark = raw.FPDFPageObj_GetMark(obj, i)
        if not mark:
            continue
        name = (c_ushort * 16)()
        if (raw.FPDFPageObjMark_GetName(mark, name, sizeof(name), byref(length))
                and bytes(name).startswith("ReversedChars\0".encode("utf-16-le"))):
            reverse = addressof(mark.contents)
        payload = (c_ubyte * 64)()
        if (raw.FPDFPageObjMark_GetParamBlobValue(mark, b"ActualText", payload, sizeof(payload), byref(length))
                and 4 <= length.value <= sizeof(payload) and bytes(payload[:2]) in (b"\xfe\xff", b"\xff\xfe")):
            try:
                actual = bytes(payload[:length.value]).decode("utf-16")
            except UnicodeError:
                continue
            span = addressof(mark.contents)
    return reverse, span, actual


def _clusters(chars, tags):
    """Group the base letter and marks without merging two identical printed words."""
    indices = defaultdict(list)
    for i, (_, _, span, _) in enumerate(tags):
        if span:
            indices[span].append(i)
    replacements, skip, duplicates = {}, set(), set()
    for group in indices.values():
        if len(group) < 2:
            continue
        start = group[0]
        actual = tags[start][3]
        if not actual or not _COMPLEX.search(actual) or len(group) % len(actual):
            continue
        copies = len(group) // len(actual)
        if copies > len({tags[i][0] for i in group}) or copies > 10:
            continue
        # A native text override is useful only if the visible characters
        # corroborate it. Reject partial, clipped or unrelated replacements.
        if Counter(chars[i][0] for i in group) != Counter(actual * copies):
            continue
        positions = defaultdict(list)
        for i in reversed(group):
            positions[chars[i][0]].append(i)
        replacements[start] = [chars[positions[c].pop()] for c in actual]
        if copies > 1:
            duplicates.update(i for rest in positions.values() for i in rest)
        skip.update(group[1:])
    # A detached copy can introduce a spurious line break before and after it.
    # Preserve spaces at all other marks (especially Indic word boundaries).
    for index in duplicates:
        for step in (-1, 1):
            i = index + step
            while 0 <= i < len(chars) and not tags[i][0] and chars[i][0].isspace():
                skip.add(i)
                i += step
    out = []
    for i, glyph in enumerate(chars):
        if i in skip:
            continue
        obj, rev, _, _ = tags[i]
        out.append((replacements.get(i, [glyph]), obj, rev))
    return out


def _word_breaks(page, cache):
    """Zero-ink text objects between ActualText spans can be genuine PDF spaces.

    Chromium often emits each space as a separate object, while PDFium also
    guesses at spaces *inside* a single shaped word. Use the painted neighbors
    only when they belong to one line and a short marked span is involved.
    """
    previous = None
    spacer = ""
    breaks = {}
    for obj in page.get_objects(filter=[raw.FPDF_PAGEOBJ_TEXT], max_depth=1):
        key = addressof(obj.raw.contents)
        try:
            box = obj.get_bounds()
        except Exception:  # Some invisible text objects have no bounds.
            previous = None
            spacer = ""
            continue
        if key not in cache:
            cache[key] = _tags(obj.raw)
        _, span, actual = cache[key]
        if box[0] == box[2] and box[1] == box[3]:
            # Some shapers put ZWNJ in its own empty object. Only restore an
            # explicit joining character between visible neighbors, never a
            # direction override or arbitrary invisible text.
            spacer = actual if actual in ("\u200c", "\u200d") else " "
            continue
        ref = span or key
        if previous:
            before, marked, (l, b, r, t) = previous
            if before == ref:
                box = min(l, box[0]), min(b, box[1]), max(r, box[2]), max(t, box[3])
            elif (marked or span) and max(b, box[1]) < min(t, box[3]):
                gap, height = box[0] - r, max(t - b, box[3] - box[1])
                if spacer in ("\u200c", "\u200d") and abs(gap) < height:
                    breaks[before, ref] = spacer
                elif spacer and 0 < gap < height:
                    breaks[before, ref] = " "
                elif not spacer and -height / 2 < gap < height * 0.25:
                    breaks[before, ref] = ""
        previous = ref, span, box
        spacer = ""
    return breaks


def _space_units(units, breaks, cache):
    """Change only gaps between directly neighboring, visible text objects."""
    out, prior, prior_rev = [], None, 0
    for row, obj, rev in units:
        if obj:
            ref = cache[obj][1] or obj
            gap = breaks.get((ref, prior) if rev else (prior, ref))
            if rev and (rev != prior_rev or gap == " "):
                gap = None
            if gap is not None and out:
                before, owner, _ = out[-1]
                if gap != " " and not owner and before[0][0] == " ":
                    out.pop()
                if gap and out and not out[-1][0][-1][0].isspace() and not row[0][0].isspace():
                    out.append(([[gap, 0, 0, 0, 0]], 0, 0))
            prior, prior_rev = ref, rev
        out.append((row, obj, rev))
    return out


def _line_fragments(units):
    """Raised vowel signs can cause PDFium to split one /ReversedChars run
    into several phantom lines. Only rejoin fragments on the same baseline.
    """
    i = 0
    while i < len(units):
        _, _, rev = units[i]
        j = i + 1
        if rev:
            while j < len(units) and (units[j][2] == rev or not units[j][1]):
                j += 1
            while j > i+1 and not units[j-1][1]:
                j -= 1
        part = units[i:j]
        i = j
        if rev and any(u[0][0][0] in "\r\n" for u in part) and any(len(u[0]) > 1 for u in part):
            boxes = sorted((g for row, obj, _ in part if obj for g in row), key=_center, reverse=True)
            if boxes and _compact(boxes, marked=True):
                runs = [list(items) for br, items in groupby(part, lambda u: u[0][0][0] in "\r\n") if not br]
                for segment in sorted(runs, key=lambda s: _center(s[0][0][0]), reverse=True):
                    yield from segment
                continue
        yield from part


def _reorder(units):
    """Sort only within one declared direction run on one horizontal line."""
    def grouping(unit):
        _, obj, rev = unit
        return ("rtl", rev) if rev else ("other", obj)

    for (kind, handle), part in groupby(units, grouping):
        run = list(part)
        if not handle or len(run) < 2:
            yield from run
            continue
        rtl = kind == "rtl"
        string = "".join(g[0] for row, _, _ in run for g in row)
        if rtl:
            # Numbers have their own embedding level. Retain their native order.
            if any(c.isdecimal() or unicodedata.bidirectional(c) == "L" for c in string):
                yield from run
                continue
        elif not all(c.isascii() or c in "«»" for c in string) or not any(c.isalpha() for c in string):
            yield from run
            continue
        ordered = sorted(run, key=lambda item: _center(item[0][0]), reverse=rtl)
        boxes = [row[0] for row, _, _ in ordered]
        if _compact(boxes if rtl else boxes[::-1], marked=rtl and any(len(row) > 1 for row, _, _ in run)):
            yield from ordered
        else:
            yield from run


_PAIRS = re.compile(r"([)\]])[A-Za-z0-9][A-Za-z0-9._-]{0,39}( ?)([()[\]])")
_SUFFIX = re.compile(r"(?<!\S)(%?[،,]|\.(?=\d{2,}(?:$|\r|\n)))(\d+(?:[.:]\d+)*%?)(?=\s|$)")


def _boundaries(units):
    """Repair mirrored delimiters at an explicit RTL/LTR boundary, leaving
    punctuation inside the LTR text (including decimal points) untouched.
    """
    rows, reverse, owners = [], [], []
    for group, obj, rev in units:
        rows.extend(group)
        reverse.extend([rev] * len(group))
        owners.extend([obj] * len(group))
    text = "".join(row[0] for row in rows)
    for m in _PAIRS.finditer(text):
        a, b = m.start(), m.end()-1
        opening = {")": "(", "]": "["}[m[1]]
        if m[3] not in (opening, m[1]) or not (reverse[a] and reverse[b]) or any(reverse[a+1:b]):
            continue
        body = rows[a+1:m.start(2)]
        if _center(rows[a]) > _center(body[-1]) and _center(body[0]) > _center(rows[b]):
            if _compact([rows[a], *reversed(body), rows[b]]):
                rows[a] = [opening, *rows[a][1:]]
                rows[a+1:b+1] = body + [[m[1], *rows[b][1:]]] + rows[m.start(2):b]
    for m in _SUFFIX.finditer(text):
        a, k, b = m.start(), m.start(2), m.end()
        if owners[a] == owners[k] or not (reverse[a] or (a and reverse[a-1])) or any(reverse[k:b]):
            continue
        if max(_center(g) for g in rows[a:k]) < _center(rows[k]) and _compact(rows[a:b][::-1]):
            rows[a:b] = rows[k:b] + rows[a:k]
    for m in re.finditer(r"«[^«»\r\n]{1,200}«", text):
        a, b = m.start(), m.end()-1
        if not reverse[a] and not reverse[b] and all(reverse[a+1:b]) and _center(rows[a]) < _center(rows[b]):
            rows[b] = ["»", *rows[b][1:]]
    return rows


def restore_marked(text, chars, text_page, indices, rotation):
    """Return unchanged on older PDFium builds or if the two text views disagree."""
    if rotation or not hasattr(raw, "FPDFText_GetTextObject"):
        return text
    emitted = "".join(g[0] for g in chars)
    if not _COMPLEX.search(emitted) or (text is not None and "".join(emitted.split()) != "".join(text.split())):
        return text
    cache = {0: (0, 0, "")}
    tags = []
    for index in indices:
        obj = raw.FPDFText_GetTextObject(text_page, index)
        key = addressof(obj.contents) if obj else 0
        if key not in cache:
            cache[key] = _tags(obj)
        tags.append((key, *cache[key]))
    if not any(tag[1] or tag[2] for tag in tags):
        return text
    units = _clusters(chars, tags)
    if any(tag[1] for tag in tags):
        units = list(_reorder(units))
        if "\n" in emitted:
            units = list(_line_fragments(units))
        if any(tag[2] for tag in tags):
            units = _space_units(units, _word_breaks(text_page.page, cache), cache)
        rows = _boundaries(units)
    else:
        if re.search(r"[\u0900-\u109f\u1780-\u17ff]", emitted):
            units = _space_units(units, _word_breaks(text_page.page, cache), cache)
        rows = [glyph for row, _, _ in units for glyph in row]
    if rows == chars:
        return text
    chars[:] = rows
    return "".join(g[0] for g in rows) if text is not None else None
