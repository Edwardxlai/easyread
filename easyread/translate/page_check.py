"""一批几页里模型漏掉了某一页：别的页有内容，这一页一个块都没有，原文却有正文（#55）。

以前整批只要有块就整批记“已译”，漏掉的那页在文献库里也算译完，用户看不出来。
现在逐页核对：原页正文在这批任何块的英文里都找不到，才算漏了。
跨页续文（上一页那段接着写到这页）、模型把页码标错的块，原文都能在别的块里找到，不算漏。
旧版本已经误记成“已译”的页，repair_done 在文献库列表里每篇查一次，把它们改回没译。
"""
from __future__ import annotations

import re
import unicodedata

from ..library.store import Workspace
from .page_scope import REFERENCE_HEADING

MIN_LETTERS = 80   # 原页字母少于这个数（空白页、只有页码或一张图）不核对
PROBE = 30         # 每个探针取多少个字母


def _letters(text: str) -> str:
    # Missing-page probes should still work on a page without a single Latin
    # word. Compare normalized letters only, never rewrite the saved source.
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalpha())


def _source(ws: Workspace, n: int) -> str:
    try:
        return (ws.root / "extract" / f"page-{n:03d}.txt").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _found(page: str, have: str) -> bool:
    """原页正文取前、中、后三段字母，有一段出现在块里就算这页译到了（公式、断词可能让个别探针对不上）。"""
    spots = [len(page) // 4, len(page) // 2, len(page) * 3 // 4]
    return any(page[i:i + PROBE] in have for i in spots)


def _original_letters(blocks: list[dict]) -> str:
    # JSON escaping turns every line break into the letter n. Probe actual
    # source text, without keys, translations, and serialized control codes.
    text = []
    for block in blocks:
        for key in ("en", "caption_en", "image_en"):
            if isinstance(block.get(key), str):
                text.append(block[key])
        for item in block.get("items") or []:
            if isinstance(item, dict) and isinstance(item.get("en"), str):
                text.append(item["en"])
    return _letters("".join(text))


def _remove_page_echoes(ws: Workspace, batch: list[int], rows: list[dict], checks) -> None:
    """Small models sometimes return a whole page and then repeat its tail.

    Require exact text in the PDF, and both versions in the preceding paragraph.
    A genuine repeated passage, a note, a code block or an ambiguous crop stays.
    """
    def compact(text):
        return "".join(text.split()) if isinstance(text, str) else ""

    pages = {}

    def source(n):
        if n not in pages:
            pages[n] = compact(_source(ws, n))
        return pages[n]

    anchored = {c.get("anchor") for c in checks if isinstance(c, dict) and isinstance(c.get("anchor"), str)}
    def translated_twice(whole, part):
        if part in whole:
            return True
        # One term may be rendered differently on the second pass. Only
        # accept a long match with both ends present and similar length.
        if len(part) < 2 * PROBE:
            return False
        edge = 20
        start = whole.find(part[:edge])
        if start < 0:
            return False
        end, margin = start + len(part), len(part) // 10
        return part[-edge:] in whole[end-edge-margin:end+margin]

    kept, full_pages = [], {}
    for row in rows:
        n = row.get("page")
        original = compact(row.get("en"))
        if (row.get("type") == "para" and not row.get("role") and len(original) >= MIN_LETTERS
                and row.get("id") not in anchored):
            if n in (batch[0] - 1, batch[-1] + 1) and original in source(n):
                # Neighboring text was supplied only to resolve a continuation.
                if all(source(p) and original not in source(p) for p in batch):
                    continue
            if n in full_pages:
                full, translated = full_pages[n]
                if full.count(original) == 1 and translated_twice(translated, compact(row.get("zh"))):
                    continue
                # Even with a bad page number, a second copy of the supplied
                # preview must not become part of an already-complete page.
                if (n == batch[-1] and original not in full and original in source(n + 1)
                        and all(original not in source(p) for p in batch)):
                    continue
            if n in batch and original == source(n):
                full_pages[n] = original, compact(row.get("zh"))
        kept.append(row)
    rows[:] = kept


def anchor_source(ws: Workspace, batch: list[int], data: dict) -> None:
    """Use an unambiguous PDF match over a model's page number or translated title."""
    rows = data.get("blocks") or []
    meta = data.get("meta") or {}
    if 1 in batch and meta.get("title_en"):
        original = ws.load("paper").get("meta", {}).get("title_en") or ""
        known, candidate = _letters(original), _letters(meta["title_en"])
        if len(known) >= 6 and known != candidate:
            first = _letters(_source(ws, 1))
            if known in first and candidate not in first:
                meta["title_en"] = original
    if len(rows) > 1:
        _remove_page_echoes(ws, batch, rows, data.get("checks") or [])
    if len(batch) < 2:
        return
    # A small model may put the entire next page in one paragraph on the
    # preceding page. Require a full exact match, not a page-spanning excerpt.
    occupied = {b.get("page") for b in rows}
    if all(n in occupied for n in batch):
        return
    pages = {n: _letters(_source(ws, n)) for n in batch}
    for block in rows:
        if block.get("type") != "para":
            continue
        text = _letters(block.get("en") or "")
        if len(text) < MIN_LETTERS:
            continue
        matches = [n for n, page in pages.items() if text in page]
        if len(matches) == 1 and matches[0] not in occupied and pages[matches[0]] == text:
            block["page"] = matches[0]
            occupied.add(matches[0])


def _bibliography(ws: Workspace, n: int) -> bool:
    """这页有参考文献条目（References 标题之后、或整页都是）：只有一个落在页底的标题不算。"""
    src = _source(ws, n)
    head = REFERENCE_HEADING.search(src)
    return len(_letters(src[head.end():] if head else src)) >= MIN_LETTERS


def missing_continuation(ws: Workspace, batch: list[int], blocks: list[dict]) -> int | None:
    """Catch a cut-off prose paragraph when the next rendered page starts at a later heading."""
    neighbors = {batch[0] - 1, batch[-1] + 1}
    saved = ws.load("paper").get("blocks", [])
    by_page = {}
    for b in saved:
        if b.get("page") in neighbors:
            by_page.setdefault(b["page"], []).append(b)
    for b in blocks:
        if b.get("page") in batch:
            by_page.setdefault(b["page"], []).append(b)

    for n in sorted(by_page):
        if n - 1 not in by_page:
            continue
        last, first = by_page[n - 1][-1], by_page[n][0]
        if last.get("type") != "para" or last.get("role") or first.get("type") != "heading":
            continue
        end = (last.get("en") or "").rstrip()
        # Both the PDF and the reading text stop mid-sentence at this same word.
        if not re.search(r"\b(?:because|although|that|which|whose|whereas|and|or|the)$", end):
            continue
        tail = _letters(end)[-48:]
        if len(tail) < 20 or not _letters(_source(ws, n - 1)).endswith(tail):
            continue
        source = _source(ws, n).lstrip()
        opening = re.match(r"[a-z][a-z']*(?:\s+[A-Za-z]+){5}\b", source)
        heading = _letters(first.get("en") or "")
        if not opening or not heading or heading not in _letters(source[opening.end():]):
            continue
        probe = _letters(opening[0])
        if all(probe not in _letters(str(b)) for b in by_page[n - 1] + by_page[n]):
            return n
    return None


def displaced_heading(ws: Workspace, batch: list[int], blocks: list[dict], *, opening=None) -> int | None:
    """A section ends a page, followed by a prose introduction and two separate items."""
    for n in ([opening] if opening is not None else sorted(set(batch) | {p + 1 for p in batch})):
        if n < 2:
            continue
        previous = _source(ws, n - 1).strip()
        section = re.search(r"(?:^|\n)[IVXLCDM]{1,7}\s+[-–—]\s+([A-Z][^\n]{8,150}(?:\n[^\n]{1,80})?)\Z", previous)
        if not section:
            continue
        paragraphs = re.split(r"\n[ \t]*\n+", _source(ws, n).strip(), maxsplit=3)
        if len(paragraphs) < 3 or not paragraphs[0].rstrip().endswith(":"):
            continue
        opening = [_letters(part) for part in paragraphs[:3]]
        if any(len(part) < 20 for part in opening):
            continue
        if n - 1 in batch:
            title = _letters(section[1])
            preceding = [b for b in blocks if b.get("page") == n - 1]
            if not any(b.get("type") == "heading" and title in _letters(str(b.get("en") or "")) for b in preceding):
                return n - 1
            # A short standalone sentence immediately above the heading is easy
            # to drop with it, e.g. “Let's begin.” in the reported original.
            before = previous[:section.start()].rstrip().splitlines()
            if before and re.fullmatch(r"[A-Z][\w'’ -]{4,70}[.!?]", before[-1]):
                line = _letters(before[-1])
                if not any(b.get("type") == "para" and line in _letters(str(b.get("en") or "")) for b in preceding):
                    return n - 1
        first = next((b for b in blocks if b.get("page") == n), {})
        if first.get("type") == "heading" and "".join(opening) in _letters(first.get("en") or ""):
            return n
    return None


def missing_pages(ws: Workspace, batch: list[int], data: dict) -> list[int]:
    """这批里漏译的页。整批为空另有处理（continuation），这里只管“有的页有、有的页没有”，
    以及给了参考文献标题块、却一条条目都没给的参考文献页（条目丢了，正文链不过去）。"""
    blocks = data.get("blocks") or []
    refs = [b.get("page") or batch[0] for b in blocks if b.get("type") == "references"]
    if refs and not data.get("references"):
        lost = [n for n in batch if n >= min(refs) and _bibliography(ws, n)]
        if lost:
            return lost
    if len(batch) < 2 or not blocks:
        return []
    if data.get("references") and not refs:
        return []  # 参考文献续页只给 references，没有块，也没法逐页对
    have = _original_letters(blocks)
    out = []
    for n in batch:
        if any(b.get("page") == n for b in blocks) or (refs and n >= min(refs)):
            continue
        page = _letters(_source(ws, n))
        if len(page) >= MIN_LETTERS and not _found(page, have):
            out.append(n)
    return out


def stale_done(ws: Workspace, paper: dict) -> list[int]:
    """记成已译、却一个块都没有、原文又有正文且在全文哪个块里都找不到的页（旧版本按批记完成留下的）。"""
    blocks = paper.get("blocks") or []
    on = {b.get("page") for b in blocks}
    refs = [b.get("page") or 0 for b in blocks if b.get("type") == "references"]
    have, out = None, []
    for n in sorted((paper.get("translation") or {}).get("done_pages", [])):
        if n in on or (refs and n >= min(refs)):
            continue
        page = _letters(_source(ws, n))
        if len(page) < MIN_LETTERS:
            continue
        if have is None:
            have = _original_letters(blocks)
        if not _found(page, have):
            out.append(n)
    return out


def repair_done(ws: Workspace) -> list[int]:
    """每篇只查一次（记 translation.gaps_checked）；新的翻译已经逐页核对，不会再留下这种页。返回改回没译的页。"""
    def apply(paper):
        tr = paper.setdefault("translation", {})
        if tr.get("gaps_checked"):
            return []
        bad = stale_done(ws, paper)
        if bad:
            tr["done_pages"] = [n for n in tr.get("done_pages", []) if n not in bad]
        tr["gaps_checked"] = 1
        return bad
    return ws.update("paper", apply)


class MissingPages(Exception):
    """这批其余的页已经并进去了，只有 pages 这几页漏了，单独再译一次。"""

    def __init__(self, pages: list[int]):
        super().__init__(pages)
        self.pages = pages
