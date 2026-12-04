"""Identify printed material that is separate from a page's running prose."""
from __future__ import annotations

import json
import re
from functools import lru_cache

from . import footnotes
from ..library.block_text import compact_text


def source_reader(directory):
    @lru_cache(maxsize=None)
    def glyphs(page):
        try:
            data = json.loads((directory / f"page-{page:03d}.chars.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if not isinstance(data, list) or not all(
            isinstance(c, list) and len(c) == 5 and isinstance(c[0], str)
            and all(isinstance(v, (int, float)) for v in c[1:]) for c in data
        ):
            return []
        return data

    @lru_cache(maxsize=None)
    def lines(page):
        if page < 1:
            return []
        try:
            raw = (directory / f"page-{page:03d}.txt").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return []
        rows = raw.strip().splitlines()
        # A bare folio can appear above a running title or below the body.
        return [row for i, row in enumerate(rows)
                if not (i in (0, len(rows) - 1) and row.strip() == str(page))]

    def edge_key(row, page):
        # Only the physical folio may vary. Other numbers can be scientific data.
        s = " ".join(row.split()).casefold()
        return re.sub(rf"^(?:{page}[ |–—-]+)|(?:[ |–—-]+{page})$", "", s)

    @lru_cache(maxsize=None)
    def source(page):
        rows = list(lines(page))
        if not rows:
            return ""
        peers = [(p, lines(p)) for d in (-4, -2, -1, 1, 2, 4) if (p := page + d) > 0]
        # Compare physical edges only, including odd/even running titles.
        # Never discard a lone line or a repeated opening sentence as a header.
        for edge in (0, -1):
            while rows and not rows[edge].strip():
                rows.pop(edge)
            content = [row for row in rows if row.strip()]
            if len(content) < 2:
                break
            key = edge_key(content[edge], page)
            if not key or len(key) > 180 or key.endswith((".", "!", "?")):
                continue
            matches = 0
            for p, other in peers:
                nonblank = [row for row in other if row.strip()]
                if len(nonblank) > 1 and edge_key(nonblank[edge], p) == key:
                    matches += 1
            if matches < 2:
                continue
            chars = glyphs(page)
            if chars:
                band = "".join(c[0] for c in chars if (c[4] <= .10 if edge == 0 else c[2] >= .90))
                if compact_text(content[edge]) not in compact_text(band):
                    continue
            elif key == " ".join(content[edge].split()).casefold() and not re.match(
                r"(?:published in\b|proceedings of\b|arxiv:|doi:|ieee transactions\b)", key
            ):
                continue
            rows.pop(edge)
        return "\n".join(rows).strip()

    return source, glyphs


def separate_note_calls(source, blocks):
    """A printed sentence stop followed by its footnote number is still a stop."""
    numbers = {str(b.get("num")) for b in blocks if b.get("role") == "footnote"}
    # Older stored papers may carry the number directly on the note's first word.
    numbers.update(re.findall(r"^[ \t]*(\d{1,3})(?=[A-Z][a-z]|www\.|https?://)", source, re.M))
    return footnotes.separate_sentence_calls(source, numbers)
