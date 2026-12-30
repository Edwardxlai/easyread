"""Name the translated side by language on the wire, keep legacy paper keys on disk.

Some small models interpret the field name "zh" as a request for Chinese,
even with explicit translation instructions. Only adapt our schema / model
response fields. Never regex-rewrite source text, run IDs, or user preferences.
"""
from __future__ import annotations

import re

from ..app import languages

_FIELD = re.compile(r"(?<![A-Za-z0-9_])((?:title|short|caption|image)_)?zh(?![A-Za-z0-9_-])")


def key(target: str | None) -> str:
    code = languages.resolve(target)
    # "en" is already the source field. Keep the established English and
    # Chinese contracts for backwards compatibility.
    # Indonesian "id" would collide with block identifiers.
    return "zh" if code in ("", "zh", "zh-Hant", "en") else "id-ID" if code == "id" else code


def contract(template: str, target: str) -> str:
    field = key(target)
    if field == "zh":
        return template
    return _FIELD.sub(lambda match: (match[1] or "") + field, template)


def decode(data, target):
    """Normalize just the known keys in a direct, fill or retranslation result."""
    field = key(target)
    if field == "zh" or not isinstance(data, (dict, list)):
        return data

    def restore(obj, *prefixes):
        if isinstance(obj, dict):
            for prefix in prefixes:
                if prefix + field in obj:
                    obj[prefix + "zh"] = obj.pop(prefix + field)

    if isinstance(data, dict):
        restore(data, "")
        restore(data.get("meta"), "title_", "short_")
        for term in data.get("glossary") or ():
            restore(term, "")
        blocks = data.get("blocks") or ()
    else:
        blocks = data
    for block in blocks:
        if isinstance(block, dict):
            restore(block, "", "caption_", "image_")
            for item in block.get("items") or ():
                restore(item, "")
    return data
