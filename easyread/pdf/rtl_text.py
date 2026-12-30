"""Recover local visual-order runs in a horizontal PDF, keeping glyph boxes attached."""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

# A Latin subscript like t_1 can be returned as 1_t in a right-to-left line.
# Never reverse a number simply because the surrounding language is RTL.
_SUBSCRIPT = re.compile(r"[0-9]+_[A-Za-z]+\b", re.ASCII)
_NUMBER_AFTER_COMMA = re.compile(r"،\d+(?:[:.]\d+)*")


@lru_cache(maxsize=4096)
def _kind(c: str) -> int:
    if unicodedata.bidirectional(c) in ("R", "AL") and c.isalpha():
        return 1
    if unicodedata.category(c).startswith("M"):
        return 2
    return 0


def _center(glyph):
    return (glyph[1] + glyph[3]) / 2


def _compact(glyphs: list, *, marked=False) -> bool:
    """Keep separate lines and columns independent. Coordinates increase down the page."""
    tallest = max(g[4] - g[2] for g in glyphs)
    if tallest <= 0:
        return False
    if max(g[2] for g in glyphs) >= min(g[4] for g in glyphs):
        # The base and shadda can share a tiny box above the baseline. Permit
        # disjoint ink only within a single line containing combining marks.
        if not marked or max(g[4] for g in glyphs) - min(g[2] for g in glyphs) > 1.45 * tallest:
            return False
    return all(a[1] - b[3] <= tallest * 2 for a, b in zip(glyphs, glyphs[1:]))


def _repair_word(word: list) -> list:
    # A PDF can store only part of a word in visual order. Stable ties keep
    # superimposed marks in their encoded order. Never start with a vowel sign.
    letters = [g for g in word if _kind(g[0]) == 1]
    if len(letters) < 2 or all(_center(a) >= _center(b) for a, b in zip(letters, letters[1:])):
        return word
    ordered = sorted(word, key=_center, reverse=True)
    if _kind(ordered[0][0]) != 1 or not _compact(ordered, marked=len(word) > len(letters)):
        return word
    return ordered


def _mark_gap(chars, i):
    """An empty spacer at a raised/lowered mark origin inside a joined word."""
    if not i or i + 2 >= len(chars):
        return False
    prev, gap, letter, mark = chars[i-1:i+3]
    if _kind(prev[0]) != 1 or _kind(letter[0]) != 1 or _kind(mark[0]) != 2:
        return False
    return (gap[1] == gap[3] and gap[2] == gap[4] and gap[1] > 0
            and not prev[2] <= gap[2] <= prev[4]
            and gap[1] <= mark[1] <= letter[1] < prev[1]
            and 0 <= prev[1] - letter[3] < (prev[3] - prev[1]) / 2
            and abs(gap[2] - prev[4]) < prev[4] - prev[2])


def _runs(raw: str, chars: list):
    start = 0
    while start < len(chars):
        c = raw[start]
        end = start + 1
        if _kind(c) == 1:
            while end < len(chars) and _kind(raw[end]):
                end += 1
            # PDFium can emit a final vowel sign after the full stop. Its
            # physical position must be between the last base and punctuation.
            if end + 1 < len(chars) and raw[end] in ".،؛؟!" and _kind(raw[end+1]) == 2:
                position = _center(chars[end+1])
                word = _repair_word(chars[start:end])
                if _center(chars[end]) < position <= _center(word[-1]) and _compact(
                        [word[-1], chars[end+1], chars[end]], marked=True):
                    yield start, end+2, word + [chars[end+1], chars[end]]
                    start = end + 2
                    continue
            yield start, end, _repair_word(chars[start:end])
        elif c == " " and _mark_gap(chars, start):
            yield start, end, []
        elif c.isdecimal() and (not start or not raw[start-1].isascii() or raw[start-1].isspace()):
            if match := _SUBSCRIPT.match(raw, start):
                end = match.end()
                token = chars[start:end]
                if all(_center(a) > _center(b) for a,b in zip(token,token[1:])) and _compact(token):
                    yield start, end, token[::-1]
        elif c == "،" and (not start or raw[start-1].isspace()):
            if match := _NUMBER_AFTER_COMMA.match(raw, start):
                end = match.end()
                token = chars[start:end]
                if all(_center(a) < _center(b) for a,b in zip(token,token[1:])) and _compact(token[::-1]):
                    yield start, end, token[1:] + token[:1]
        start = end


def restore_rtl(text: str | None, chars: list, rotation: int = 0) -> str | None:
    """Keep the original PDF untouched. Repair the derived glyph and text streams.

    Bounded text may omit clipped glyphs. Unless both streams match exactly, only
    splice runs found verbatim in order, never by an index in the glyph array.
    """
    if rotation or not any(_kind(g[0]) == 1 for g in chars):
        return text
    raw = "".join(g[0] for g in chars)
    exact = raw == text
    parts, rows = [], []
    previous = cursor = 0
    for start, end, ordered in _runs(raw, chars):
        if text and not exact and ordered:
            before = raw[start:end]
            at = text.find(before, cursor, cursor + len(before) + 1024)
            if at >= 0:
                parts.extend((text[cursor:at], "".join(g[0] for g in ordered)))
                cursor = at + len(before)
        rows.extend(chars[previous:start])
        rows.extend(ordered)
        previous = end
    rows.extend(chars[previous:])
    chars[:] = rows
    if exact:
        return "".join(g[0] for g in rows)
    return "".join(parts) + text[cursor:] if text else text
