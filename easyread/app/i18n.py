"""Localized server messages and synchronous, self-contained browser dictionaries."""
from __future__ import annotations

import json
import locale
import os
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

from . import languages

EN_PATH = Path(__file__).resolve().parent.parent / "web" / "i18n" / "en.json"
CHOICES = ("auto", *languages.UI)
LOCALES = tuple(code for code in languages.UI if code not in ("zh", "en"))
EN_FALLBACK = frozenset(LOCALES) - {"zh-Hant"}


@lru_cache(maxsize=1)
def _dict_cached(path: Path, mtime: int) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def en_dict() -> dict:
    try:
        return _dict_cached(EN_PATH, EN_PATH.stat().st_mtime_ns)
    except (OSError, ValueError):
        return {}


@lru_cache(maxsize=8)
def _locale_dict_cached(path: Path, mtime: int, en_mtime: int) -> dict:
    own = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(own, dict):
        raise ValueError("Expected a locale dictionary")
    own = {k: v for k, v in own.items() if isinstance(v, str) and v.strip()}
    return {**en_dict(), **own} if path.stem in EN_FALLBACK else own


def ui_dict(language: str) -> dict:
    if language == "en":
        return en_dict()
    if language not in LOCALES:
        return {}
    try:
        path = EN_PATH.parent / f"{language}.json"
        return _locale_dict_cached(path, path.stat().st_mtime_ns, EN_PATH.stat().st_mtime_ns)
    except (OSError, ValueError):
        return en_dict() if language in EN_FALLBACK else {}


def _tag_lang(tag: str) -> str:
    return languages.resolve(tag, languages.UI) or "en"


def system_locale() -> str:
    tag = os.environ.get("EASYREAD_SYSTEM_LANG")
    if tag:
        return tag
    for var in ("LC_ALL", "LC_MESSAGES", "LANG", "LANGUAGE"):
        value = os.environ.get(var)
        if value and value not in ("C", "POSIX", "C.UTF-8", "C.utf8"):
            return value
    if sys.platform == "win32":
        try:
            import ctypes
            code = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            return locale.windows_locale.get(code, "en")
        except (AttributeError, OSError):
            pass
    if sys.platform == "darwin":
        try:
            out = subprocess.run(["defaults", "read", "-g", "AppleLanguages"],
                                 capture_output=True, text=True, timeout=3).stdout
            return next((line.strip(' ",()') for line in out.splitlines() if line.strip(' ",()')), "en")
        except (OSError, subprocess.SubprocessError):
            pass
    return "en"


@lru_cache(maxsize=1)
def system_lang() -> str:
    return _tag_lang(system_locale())


def choice() -> str:
    forced = languages.resolve(os.environ.get("EASYREAD_LANG"), languages.UI)
    if forced:
        return forced
    from . import prefs
    value = (prefs.load().get("ui") or {}).get("lang")
    return languages.resolve(value, languages.UI) or "auto"


def lang() -> str:
    value = choice()
    return value if value in languages.UI else system_lang()


def tr(text: str, **kw) -> str:
    """中文原文 → 当前语言；{name} 占位符用 kw 填。"""
    text = ui_dict(lang()).get(text) or text
    return text.format(**kw) if kw else text


def _data(tag: str, data: dict) -> str:
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return f'<script id="{tag}" type="application/json">{payload}</script>'


def inject(page: str, language: str | None = None, *, live: bool = False) -> str:
    """Embed the catalog and only the active UI dictionary, including in offline files."""
    from . import config
    from ..translate import langs
    picked = choice() if language is None else _tag_lang(language)
    language = lang() if language is None else picked
    target = langs.valid(config.load().get("target"))
    attrs = (f'lang="{languages.html_tag(language)}" dir="{languages.direction(language)}" '
             f'data-lang-choice="{picked}" data-target="{target}"')
    if live and picked == "auto":
        # A reader may have a supported help language even when the desktop
        # UI falls back. Do not embed the host's locale in files they share.
        guide = languages.resolve(system_locale())
        if guide and guide != language:
            attrs += f' data-guide-lang="{guide}"'
    page = page.replace('<html lang="zh-CN">', f'<html {attrs}>', 1)
    scripts = _data("pr-languages", languages.CATALOG)
    if language != "zh":
        scripts += "\n" + _data("pr-i18n", ui_dict(language))
    return page.replace("</title>", "</title>\n" + scripts, 1)
