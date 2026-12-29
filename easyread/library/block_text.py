"""Read source markup from paper blocks without changing their stored content."""
from __future__ import annotations

import re
import unicodedata


MARKDOWN_LINK = re.compile(r"\[((?:\\.|[^\]\\\n])*)\]\([^)\s]*\)")


def source_texts(block: dict) -> list[str]:
    """Independent source-markup fragments; table cell translations are excluded."""
    if block.get("type") == "list":
        return [item.get("en", "") for item in block.get("items", [])]
    field = "caption_en" if block.get("type") in ("table", "figure") else "en"
    return [block.get(field) or ""]


def list_depths(items: list) -> list[int]:
    """Nesting depth of each list item, from 1. `level` comes from a model: a bad value counts as 1, a jump as one step."""
    depths, open_levels = [], []
    for item in items:
        level = item.get("level") if isinstance(item, dict) else None
        level = max(1, level) if isinstance(level, int) else 1
        open_levels = [above for above in open_levels if above < level] + [level]
        depths.append(len(open_levels))
    return depths


def compact_text(text: str) -> str:
    """Fold typography, case and spacing for source-to-glyph/text matching."""
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())
