"""Locate prose as matched glyph regions, preserving column and page breaks."""
from __future__ import annotations

import re
import unicodedata
from difflib import Match, SequenceMatcher
from functools import lru_cache
from statistics import median

from ..library.block_text import compact_text


def layout_lines(source: str, chars: list, figure_boxes=(), has_table=False):
    """Source-line offsets inside figure crops or confirmed columns.

    Wide gaps must align on physically adjacent rows; an isolated gap in
    justified prose is not enough. Match lines exactly in glyph order and leave
    unmatched text unclassified. Return evidence, without rewriting the source.
    """
    stream, indices = [], []
    for i, char in enumerate(chars):
        key = compact_text(char[0])
        stream.append(key)
        indices.extend([i] * len(key))
    stream = "".join(stream)
    rows, cursor, offset = [], 0, 0
    illustration = set()
    wrapped_rows = []
    for line in source.splitlines(keepends=True):
        gaps, top, height, left, width = [], 0, 0, 0, 0
        key = compact_text(line)
        at = stream.find(key, cursor) if key else -1
        if at >= 0:
            glyphs = [chars[indices[i]] for i in range(at, at + len(key))]
            cursor = at + len(key)
            if any(all(x0 <= (c[1] + c[3]) / 2 <= x1 and y0 <= (c[2] + c[4]) / 2 <= y1 for c in glyphs)
                   for x0, y0, x1, y1 in figure_boxes):
                illustration.add(offset)
            width = median(c[3] - c[1] for c in glyphs)
            top = min(c[2] for c in glyphs)
            height = median(c[4] - c[2] for c in glyphs)
            left = glyphs[0][1]
            if width > 0:
                gaps = [(a[3], b[1]) for a, b in zip(glyphs, glyphs[1:])
                        if b[1] - a[3] > 4 * width and
                        abs(b[2] - a[2]) < min(a[4] - a[2], b[4] - b[2]) / 2]
        if line.strip():
            rows.append((offset, gaps, top, height))
            if has_table:
                wrapped_rows.append((left, width))
        offset += len(line)
    boundaries = set()
    for i, ((a, gaps_a, top_a, height_a), (b, gaps_b, top_b, height_b)) in enumerate(zip(rows, rows[1:])):
        if (0 < top_b - top_a <= 2 * max(height_a, height_b) and
                any(min(right_a, right_b) > max(left_a, left_b)
                    for left_a, right_a in gaps_a for left_b, right_b in gaps_b)):
            boundaries.update((a, b))
        # A row label can sit beside a cell spanning several physical lines.
        # Require two adjacent continuations aligned with the cell, plus a table.
        if has_table and gaps_a and i + 2 < len(rows):
            c, _, top_c, height_c = rows[i + 2]
            x_b, w_b = wrapped_rows[i + 1]
            x_c, w_c = wrapped_rows[i + 2]
            if (0 < top_b - top_a <= 2 * max(height_a, height_b)
                    and 0 < top_c - top_b <= 2 * max(height_b, height_c)
                    and any(abs(x_b - right) <= w_b and abs(x_c - right) <= w_c for _, right in gaps_a)):
                boundaries.update((a, b, c))
    return illustration, boundaries


def column_boundaries(source: str, chars: list) -> set[int]:
    return layout_lines(source, chars)[1]


def _norm(text):
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKC", text).lower())


def _bounds(boxes):
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)]


def _matching_runs(target, text):
    start = text.find(target)
    if start >= 0:
        return (Match(0, start, len(target)),)
    return tuple(m for m in SequenceMatcher(None, target, text, autojunk=False).get_matching_blocks()
                 if m.size >= 24)


# A later translation batch locates earlier paragraphs again. Reuse offsets
# only when both normalized strings still agree. Always read current geometry.
_cached_runs = lru_cache(maxsize=512)(_matching_runs)


def _regions(chars, positions):
    """Join neighboring glyphs into lines, then vertically adjacent line runs.

    A column gutter or a figure-sized vertical gap must remain outside the box.
    Matching offsets, rather than a page-wide y sort, preserve reading order.
    """
    glyphs = [(chars[i][1:5], pos) for i, pos in positions.items()
              if chars[i][3] > chars[i][1] and chars[i][4] > chars[i][2]]
    if not glyphs:
        return []
    height = median(b[3] - b[1] for b, _ in glyphs)
    rows = []
    for box, pos in sorted(glyphs, key=lambda g: ((g[0][1] + g[0][3]) / 2, g[0][0])):
        center = (box[1] + box[3]) / 2
        row = next((r for r in reversed(rows[-3:]) if abs(r[0] - center) < height * .6), None)
        if row is None:
            row = [center, []]
            rows.append(row)
        row[1].append((box, pos))
    lines = []
    for _, glyphs in rows:
        fragments = []
        for box, pos in sorted(glyphs, key=lambda g: g[0][0]):
            if not fragments or box[0] - fragments[-1][0][2] > .018:
                fragments.append([list(box), pos])
            else:
                fragments[-1][0] = _bounds([fragments[-1][0], box])
                fragments[-1][1] = min(fragments[-1][1], pos)
        lines.extend(fragments)
    runs = []
    for box, pos in sorted(lines, key=lambda g: g[0][1]):
        candidates = [r for r in runs if box[1] <= r[0][3] + height * 1.4
                      and box[3] >= r[0][1] - .002
                      and min(box[2], r[0][2]) - max(box[0], r[0][0])
                      > min(box[2] - box[0], r[0][2] - r[0][0]) * .45]
        if candidates:
            run = max(candidates, key=lambda r: r[0][3])
            run[0] = _bounds([run[0], box])
            run[1] = min(run[1], pos)
        else:
            runs.append([list(box), pos])
    runs = [r for r in runs if r[0][2] - r[0][0] >= .012]
    return [box for box, _ in sorted(runs, key=lambda r: r[1])]


def locate_prose(english, page, stream):
    """Match actual text on successive pages; never estimate a missing tail.

    The primary page/box remains readable by older consumers. `regions` is the
    complete, ordered location, and can include multiple boxes on several pages.
    """
    target = _norm(re.sub(r"\$[^$]*\$", " ", english))
    if len(target) < 24:
        return None
    regions, covered, progress = [], set(), 0
    for pn in range(page, page + 8):
        data = stream(pn)
        if not data:
            break
        text, idx, chars = data
        # Avoid retaining unusually large page streams in the process cache.
        runs = _cached_runs if len(target) + len(text) <= 24_000 else _matching_runs
        matches = [m for m in runs(target, text) if m.a + m.size > progress]
        if not matches or (sum(m.size for m in matches) < 48 and
                           not any(m.a == 0 or m.a + m.size >= len(target) - 4 for m in matches)):
            if pn == page:
                continue  # The model can assign the preceding page number.
            break
        positions = {}
        for match in matches:
            start = max(match.a, progress)
            for pos in range(start, match.a + match.size):
                char = idx[match.b + pos - match.a]
                positions[char] = min(positions.get(char, pos), pos)
                covered.add(pos)
        boxes = _regions(chars, positions)
        regions.extend({"page": pn, "box": box} for box in boxes)
        progress = max(m.a + m.size for m in matches)
        if progress >= len(target) - 4:
            break
    if not regions or len(covered) < len(target) * .65:
        return None
    first_page = regions[0]["page"]
    boxes = [r["box"] for r in regions if r["page"] == first_page]
    loc = {"page": first_page, "box": _bounds(boxes), "src": "text", "regions": regions}
    if len(boxes) > 1:
        loc["boxes"] = boxes
    return loc
