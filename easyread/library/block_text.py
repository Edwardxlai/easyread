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


def compact_text(text: str) -> str:
    """Fold typography, case and spacing for source-to-glyph/text matching."""
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum() and c != "\u0640")
