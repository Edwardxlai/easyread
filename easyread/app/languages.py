"""Shared BCP 47 catalog. No config imports: the settings loader also uses it."""
from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from pathlib import Path

_WEB = Path(__file__).resolve().parents[1] / "web"
CATALOG = json.loads((_WEB / "languages.json").read_text(encoding="utf-8"))
# The short, independently selectable guide is also available in offline readers.
CATALOG["readingHelp"] = json.loads((_WEB / "reading-help.json").read_text(encoding="utf-8"))
# id -> [endonym, English name, Chinese prompt name]
LANGUAGES = CATALOG["languages"]
UI = tuple(CATALOG["ui"])
RTL = frozenset(CATALOG["rtl"])
_IDS = {code.lower(): code for code in LANGUAGES}
_ALIASES = CATALOG["aliases"]


def resolve(tag, allowed=LANGUAGES) -> str:
    """Normalize OS locale suffixes, regional variants and legacy identifiers."""
    if not isinstance(tag, str) or len(tag) > 255:
        return ""
    raw = re.split(r"[.:@]", tag.lower().strip(), maxsplit=1)[0].replace("_", "-")
    parts = raw.split("-")
    base = _ALIASES.get(parts[0], parts[0])
    if base == "zh":
        hant = "hant" in parts or "traditional" in raw or (
            "hans" not in parts and any(p in parts for p in ("tw", "hk", "mo")))
        base = "zh-Hant" if hant else "zh"
    elif base == "pa" and ("arab" in parts or ("pk" in parts and "guru" not in parts)):
        base = "pa-Arab"
    else:
        for i in range(len(parts), 1, -1):
            code = _IDS.get("-".join(parts[:i]))
            if code in allowed:
                return code
    return base if base in allowed else ""


def html_tag(code: str) -> str:
    return "zh-CN" if code == "zh" else code


def direction(code: str) -> str:
    return "rtl" if resolve(code) in RTL else "ltr"


def english(code: str) -> str:
    return LANGUAGES[code][1]


# Older workspaces may have no source_lang. Prefer explicit metadata, and
# infer only a script fallback for a legacy book, never for a user's settings.
_SCRIPT_DEFAULTS = {
    "ARABIC": "ar", "HEBREW": "he", "THAANA": "dv", "THAI": "th", "LAO": "lo",
    "TAMIL": "ta", "TELUGU": "te", "BENGALI": "bn", "DEVANAGARI": "hi",
    "KANNADA": "kn", "GURMUKHI": "pa", "GUJARATI": "gu", "MALAYALAM": "ml",
    "KHMER": "km", "ORIYA": "or", "MYANMAR": "my", "SINHALA": "si",
    "HANGUL": "ko", "CJK": "zh", "HIRAGANA": "ja", "KATAKANA": "ja",
    "GREEK": "el", "CYRILLIC": "ru", "ARMENIAN": "hy", "GEORGIAN": "ka",
    "ETHIOPIC": "am", "TIBETAN": "bo",
}


def _shared_script(code: str, sample: str) -> str:
    """Refine an untagged passage only. Explicit document and block tags win."""
    rules = CATALOG.get("hints", {}).get(code)
    if not rules:
        return code
    lower = unicodedata.normalize("NFC", sample).lower()
    frequency = Counter(lower)
    words = None
    for rule in rules:
        minimum = rule.get("min", 1)
        if "chars" in rule and sum(frequency[c] for c in rule["chars"]) < minimum:
            continue
        if "with" in rule and not any(c in frequency for c in rule["with"]):
            continue
        if "snippets" in rule and sum(s in lower for s in rule["snippets"]) < minimum:
            continue
        if "words" in rule:
            if words is None:
                # Include combining marks in words, just as in the reader.
                words = set("".join(c if unicodedata.category(c)[0] in "LM" else " "
                                    for c in lower).split())
            if len(words.intersection(rule["words"])) < rule.get("wordMin", minimum):
                continue
        return rule["code"]
    return code


def script_hint(text: str) -> str:
    sample = text[:2000]
    counts = Counter(_SCRIPT_DEFAULTS.get(unicodedata.name(c, "").split(" ", 1)[0], "")
                     for c in sample if c.isalpha())
    if counts["ja"]:
        counts["ja"] += counts.pop("zh", 0)
    if not counts:
        return ""
    code = counts.most_common(1)[0][0]
    return _shared_script(code, sample)
