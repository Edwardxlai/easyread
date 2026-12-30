"""Catch a whole batch returned in the wrong writing system before committing it."""
from __future__ import annotations

import re
import unicodedata
from collections import Counter

from ..app import languages
from ..app.i18n import tr
from ..engines import engines

# Code, URLs and math routinely use Latin characters even inside translated prose.
_NON_PROSE = re.compile(r"\x60\x60\x60.*?\x60\x60\x60|\x60[^\x60\n]*\x60|\$[^$\n]*\$|https?://[^\s)]+", re.S)


def _script(letter: str) -> str:
    return unicodedata.name(letter, "").partition(" ")[0]


def _expected(code: str) -> set[str]:
    # Catalog endonyms use the requested script, including pa-Arab and sr-Latn.
    native = languages.LANGUAGES[code][0]
    scripts = {_script(c) for c in native if c.isalpha()} - {"MODIFIER", ""}
    if code == "ja":
        scripts.update(("HIRAGANA", "KATAKANA"))
    if code == "ko":
        scripts.add("CJK")
    return scripts


def check(target, values) -> None:
    """Conservative script check, not language detection or a quality score.

    Check a batch as a whole. Allow short labels, mixed writing, quotations,
    terms retained in the original and languages that share a script.
    """
    code = languages.resolve(target)
    if not code:
        return
    expected = _expected(code)
    counts = Counter()
    for value in values:
        if not isinstance(value, str):
            continue
        clean = unicodedata.normalize("NFKC", _NON_PROSE.sub("", value))
        counts.update(_script(c) for c in clean if c.isalpha())
    total = sum(counts.values())
    if total < 48 or sum(counts[s] for s in expected) * 25 >= total:
        return
    if max(counts.values()) >= total * 0.85:
        raise engines.EngineError(tr("模型返回的正文与目标语言 {language} 不符。请重试或更换模型。",
                                     language=languages.LANGUAGES[code][0]))


def blocks(target, rows, filled=None) -> None:
    prose = (b for b in rows if b.get("type") == "para" and b.get("role") not in ("listing", "algorithm"))
    check(target, (b.get("zh") if filled is None else filled.get(b["id"]) for b in prose))
