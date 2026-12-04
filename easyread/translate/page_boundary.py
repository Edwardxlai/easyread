"""Check the source text at a page break before the second batch is committed."""
from __future__ import annotations

from collections import defaultdict
import html
import re

from ..app.i18n import tr
from ..engines.engines import EngineError
from ..library.block_text import MARKDOWN_LINK, source_texts, compact_text as _compact
from ..pdf.figures import figure_box
from ..pdf.text_regions import layout_lines
from . import codeblocks, page_furniture, sentences


class BoundaryMismatch(EngineError):
    def __init__(self, page: int, instructions: list[str]):
        super().__init__(tr("第 {page} 页页首的原文有遗漏或重复", page=page))
        self.correction = "\n".join(instructions)


_GREEK = dict(zip(
    "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi pi rho sigma tau upsilon phi chi psi omega".split(),
    "αβγδϵζηθικλμνξπρστυϕχψω"))
_GREEK.update(zip("Gamma Delta Theta Lambda Xi Pi Sigma Upsilon Phi Psi Omega".split(), "ΓΔΘΛΞΠΣΥΦΨΩ"))
_GREEK.update(varepsilon="ε", vartheta="ϑ", varpi="ϖ", varrho="ϱ", varsigma="ς", varphi="φ")
_FONT = re.compile(r"\\(?:mathrm|mathit|mathbf|mathsf|mathtt|mathnormal|boldsymbol)\s*\{(.*)\}", re.S)
_ENTITY = re.compile(r"&(?:#[0-9]+|#x[0-9a-fA-F]+|[A-Za-z][A-Za-z0-9]+);")


def _symbol(match):
    """Only a single symbol has an unambiguous PDF spelling; retain other TeX."""
    tex = next(group for group in match.groups() if group is not None).strip()
    while wrapper := _FONT.fullmatch(tex):
        tex = wrapper[1].strip()
    if tex.startswith("\\") and tex[1:] in _GREEK:
        return _GREEK[tex[1:]]
    return tex if re.fullmatch(r"[A-Za-z]", tex) else match[0]


def _comparison_text(block: dict) -> str:
    """Normalize known display spellings for comparison, preserving other TeX."""
    # Like the reader, recognize code, math and links before decoding prose.
    # Link labels are printed literally; their targets never appear on paper.
    fragments = []
    for text in source_texts(block):
        spans = sorted((m.start(), kind, m) for kind, pattern in (
            ("code", codeblocks.CODE), ("math", sentences.MATH_SPANS), ("link", MARKDOWN_LINK))
            for m in pattern.finditer(text))
        out, start = [], 0
        for at, kind, match in spans:
            if at < start:
                continue
            if kind == "math":
                printed = _symbol(match)
            elif kind == "link":
                printed = match[1]
            else:
                printed = match[0]
            out.extend((_ENTITY.sub(lambda m: html.unescape(m[0]), text[start:at]), printed))
            start = match.end()
        fragments.append("".join(out) + _ENTITY.sub(lambda m: html.unescape(m[0]), text[start:]))
    return " ".join(fragments)


def _after_printed_text(source, printed, inline):
    title = _compact(printed)
    prefix = ""
    for word in re.finditer(r"(\S+)[^\S\n]*(\n?)", source):
        prefix += _compact(word[1])
        if not title.startswith(prefix):
            break
        if prefix == title and (inline or word[2] or word.end() == len(source)):
            return source[word.end():]
    return source


def _after_printed_blocks(source: str, blocks: list[dict], captions=False):
    """Separate a leading heading only when its full printed text matches.

    PDF extraction can put a numbered heading and the first sentence on one
    line. An unnumbered heading still needs a line ending to distinguish it
    from an ordinary sentence starting with the same words.
    """
    last_kind = None
    for block in blocks:
        number = block.get("num") or ""
        kind = block.get("type")
        if kind == "heading" and block.get("en"):
            printed = f"{number} {_comparison_text(block)}"
            if block.get("appendix") and re.match(r"Appendix\b", source, re.I) and not printed.strip().lower().startswith("appendix"):
                printed = "Appendix " + printed
        elif captions and kind in ("figure", "table") and block.get("caption_en"):
            printed = _comparison_text(block)
            if not printed.rstrip().endswith((".", "!", "?", "。")):
                continue  # A clipped caption can match a line in the middle of a sentence.
            label = r"(?:Fig(?:ure)?\.?)" if kind == "figure" else "Table"
            marker = rf"^{label}\s+{re.escape(str(number))}(?:[.:](?!\w)|\s)+"
            prefix = re.match(marker, source, re.I) if number else None
            if prefix:
                printed = prefix[0] + re.sub(marker, "", printed, count=1, flags=re.I)
            elif not re.match(rf"{label}\s", printed, re.I):
                continue
        else:
            continue
        rest = _after_printed_text(source, printed, inline=bool(number))
        if rest != source:
            source, last_kind = rest, kind
    return source, last_kind


def _after_heading(source, blocks):
    return _after_printed_blocks(source, blocks)[0]


def _opening(source: str, start=0, end=None, boundaries=frozenset(), listed=False):
    """Use complete prose sentences. Stop before a heading, caption, equation or list."""
    lines = []
    length = 0
    offset = start
    for raw in source[start:end].splitlines(keepends=True):
        if source.rfind("\n", 0, offset) + 1 in boundaries:
            break
        offset += len(raw)
        line = raw.strip()
        if not line:
            continue
        if listed:
            line = re.sub(r"^(?:[A-Za-z]|\d{1,3}|[IVXLCDM]+)[.)]\s+(?=\S)", "", line)
        if lines and lines[-1].rstrip('"”’)]').endswith((".", "!", "?")):
            break
        if not line[0].isalpha() or re.match(r"(?:Fig(?:ure)?\.?|Table|Algorithm)\s+(?:\d|[IVXLCDM]+\b)", line, re.I):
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


def _before_heading(source: str, blocks: list[dict], boundaries=frozenset(), listed=False):
    # Preserve the independent paragraph between a continuation and a numbered
    # heading, even when the model starts its output directly at that heading.
    heading = next((m for m in re.finditer(
        r"^(?:(?P<section_number>[IVXLCDM]+\s*[-–—]\s*|\d+(?:\.\d+)*\.?\s+)|(?:[A-Z]|[IVXLCDM]+)\.\s+)[A-Z]",
        source[:2000], re.M)
        if m["section_number"] or _after_heading(source[m.start():], blocks) != source[m.start():]), None)
    if not heading:
        return
    for paragraph in re.finditer(r"(?<=[.!?])\s*\n\s*(?=[A-Z])", source[:heading.start()]):
        yield from _opening(source, paragraph.end(), heading.start(), boundaries, listed)


def check(ws, batch: list[int], blocks: list[dict], references=()) -> None:
    neighbors = {p + d for p in batch for d in (-1, 1)} - set(batch)
    by_page = defaultdict(list)
    paper = ws.load("paper")
    for block in paper.get("blocks", []):
        if block.get("page") in neighbors:
            by_page[block["page"]].append(block)
    for block in blocks:
        if block.get("page") in batch:
            by_page[block["page"]].append(block)
    reference_start = min((b["page"] for b in (*paper.get("blocks", []), *blocks)
                           if b.get("type") == "references" and isinstance(b.get("page"), int)),
                          default=float("inf"))

    source, glyphs = page_furniture.source_reader(ws.root / "extract")

    for page in sorted(set(batch) | {p + 1 for p in batch}):
        if page <= 1:
            continue
        if page not in by_page:
            continue
        left_src, right_src = source(page - 1), source(page)
        if not left_src or not right_src:
            continue
        previous = by_page.get(page - 1, [])
        left = _compact(" ".join(_comparison_text(b) for b in previous))
        right = _compact(" ".join(_comparison_text(b) for b in by_page[page]))
        printed_left, printed_right = _compact(left_src), _compact(right_src)
        boxes = [box for b in by_page[page] if b.get("type") == "figure"
                 if (box := figure_box(b.get("abox") or b.get("box")))]
        has_table = any(b.get("type") == "table" and b.get("caption_en") for b in by_page[page])
        illustration, columns = layout_lines(right_src, glyphs(page), boxes, has_table)
        boundaries = illustration | columns
        right_src = page_furniture.separate_note_calls(right_src, by_page[page])
        start = 0
        for line in right_src.splitlines(keepends=True):
            if line.strip() and start not in illustration:
                break
            start += len(line)
        opening_src, prefix_kind = _after_printed_blocks(right_src[start:], by_page[page], captions=True)
        if page >= reference_start:
            # Author-year entries need not start with a number. Only an entire
            # printed entry returned through the references field may be skipped.
            refs = references if page in batch else paper.get("references") or ()
            for ref in refs:
                if isinstance(ref, dict) and isinstance(ref.get("text"), str) and ref["text"].strip():
                    rest = _after_printed_text(opening_src, ref["text"], inline=False)
                    if rest != opening_src:
                        opening_src, prefix_kind = rest, "references"
        after_heading = prefix_kind == "heading"
        # Verify the preceding text is actual body prose. Running headers and
        # pages ending in bibliography entries, figures or tables are ambiguous.
        last = next((b for b in reversed(previous) if not b.get("role")), {})
        tail = printed_left[-24:]
        standalone = after_heading or (left_src.endswith((".", "!", "?")) and opening_src[:1].isupper())
        if not after_heading:
            if previous:
                if last.get("type") != "para" or len(tail) < 12 or tail not in _compact(_comparison_text(last)):
                    continue
            elif not (page in batch and right and right[:24] in printed_right):
                continue
        instructions = []
        listed = any(b.get("type") == "list" for b in by_page[page])
        phrases = dict.fromkeys(_opening(right_src, len(right_src) - len(opening_src),
                                         boundaries=boundaries, listed=listed), standalone)
        phrases.update(dict.fromkeys(_before_heading(right_src, by_page[page], boundaries, listed), True))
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
