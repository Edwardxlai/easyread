"""Check the source text at a page break before the second batch is committed."""
from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
import re
import unicodedata

from ..app.i18n import tr
from ..engines.engines import EngineError
from ..pdf.pdfwork import block_english
from . import sentences


class BoundaryMismatch(EngineError):
    def __init__(self, page: int, instructions: list[str]):
        super().__init__(tr("第 {page} 页页首的原文有遗漏或重复", page=page))
        self.correction = "\n".join(instructions)


def _compact(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def _after_heading(source: str, blocks: list[dict]) -> str:
    """Separate a leading heading only when its full printed text matches.

    Numbers live outside `en`; matching whole source lines also handles wrapped
    titles without guessing from numbering that could belong to a list instead.
    """
    for block in blocks:
        if block.get("type") != "heading" or not block.get("en"):
            continue
        title = _compact(f"{block.get('num') or ''} {block_english(block)}")
        prefix, end = "", 0
        for line in source.splitlines(keepends=True):
            prefix += _compact(line)
            end += len(line)
            if prefix == title:
                source = source[end:].lstrip()
                break
            if not title.startswith(prefix):
                break
    return source


def _opening(source: str):
    """Use complete prose sentences. Stop before a heading, caption, equation or list."""
    lines = []
    length = 0
    for raw in source.splitlines():
        line = raw.strip()
        if not line:
            continue
        if lines and lines[-1].rstrip('"”’)]').endswith((".", "!", "?")):
            break
        if not line[0].isalpha() or re.match(r"(?:Fig(?:ure)?\.?|Table|Algorithm)\s+\d", line, re.I):
            break
        if len(line.split()) < 5 and not line.endswith((".", "!", "?", ":", ",", "-")):
            break
        lines.append(line)
        length += len(line)
        if length > 1600:
            break
    text = " ".join(lines)
    start = 0
    for end in [*sentences.split_en(text), len(text)]:
        phrase = text[start:end].strip()
        start = end
        if (phrase.rstrip('"”’)]').endswith((".", "!", "?")) and len(phrase.split()) >= 5
                and len(phrase) <= 600 and not re.search(r"[\[\]{}=$\\|]", phrase)):
            yield phrase


def _before_heading(source: str):
    # Preserve the independent paragraph between a continuation and a numbered
    # heading, even when the model starts its output directly at that heading.
    heading = re.search(r"^(?:[IVXLCDM]+\s*[-–—]\s*|\d+(?:\.\d+)*\.?\s+)[A-Z]", source[:2000], re.M)
    if not heading:
        return
    paragraphs = re.split(r"(?<=[.!?])\s*\n\s*(?=[A-Z])", source[:heading.start()].strip())
    for paragraph in paragraphs[1:]:
        yield from _opening(paragraph)


def check(ws, batch: list[int], blocks: list[dict]) -> None:
    neighbors = {p + d for p in batch for d in (-1, 1)} - set(batch)
    by_page = defaultdict(list)
    for block in ws.load("paper").get("blocks", []):
        if block.get("page") in neighbors:
            by_page[block["page"]].append(block)
    for block in blocks:
        if block.get("page") in batch:
            by_page[block["page"]].append(block)

    @lru_cache(maxsize=None)
    def source(page):
        try:
            raw = (ws.root / "extract" / f"page-{page:03d}.txt").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        lines = raw.strip().splitlines()
        if lines and lines[-1].strip() == str(page):
            lines.pop()
        return "\n".join(lines).strip()

    for page in sorted(set(batch) | {p + 1 for p in batch}):
        if page <= 1:
            continue
        if page not in by_page:
            continue
        left_src, right_src = source(page - 1), source(page)
        if not left_src or not right_src:
            continue
        previous = by_page.get(page - 1, [])
        left = _compact(" ".join(block_english(b) for b in previous))
        right = _compact(" ".join(block_english(b) for b in by_page[page]))
        printed_left, printed_right = _compact(left_src), _compact(right_src)
        opening_src = _after_heading(right_src, by_page[page])
        after_heading = opening_src != right_src
        # Verify the preceding text is actual body prose. Running headers and
        # pages ending in bibliography entries, figures or tables are ambiguous.
        last = next((b for b in reversed(previous) if not b.get("role")), {})
        tail = printed_left[-24:]
        standalone = after_heading or (left_src.endswith((".", "!", "?")) and right_src[0].isupper())
        if not after_heading:
            if previous:
                if last.get("type") != "para" or len(tail) < 12 or tail not in _compact(block_english(last)):
                    continue
            elif not (page in batch and right and right[:24] in printed_right):
                continue
        instructions = []
        phrases = dict.fromkeys(_opening(opening_src), standalone)
        phrases.update(dict.fromkeys(_before_heading(right_src), True))
        for phrase, new_paragraph in phrases.items():
            if not previous and not new_paragraph:
                continue  # A continuation can still be supplied by the other worker.
            key = _compact(phrase)
            if printed_right.count(key) != 1 or key in printed_left:
                continue
            copies = (left + right).count(key)
            if copies == 1:
                continue
            # A complete new paragraph beginning on the next page belongs there.
            # Never ask a retry of the previous page to invent a new block for it.
            if not copies and page not in batch and new_paragraph:
                continue
            saved = (left if page - 1 not in batch else "") + (right if page not in batch else "")
            if key in saved and key not in (right if page in batch else left):
                continue  # Both duplicates are in stored data outside this batch.
            action = "相邻已保存的页面已包含这段，本批略过" if key in saved else "本批在原文和译文中完整保留一次"
            instructions.append(f"第 {page} 页页首「{phrase}」：{action}。其他正文照常保留。")
        if instructions:
            raise BoundaryMismatch(page, instructions)
