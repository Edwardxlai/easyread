"""译文语言：论文翻成哪种语言。初始值参考系统语言；设置里可以改，每篇论文第一次翻译时记下当时的语言。

数据格式不变：译文仍然存在 zh / caption_zh / title_zh 这些字段里，字段名只是历史叫法。
"""
from __future__ import annotations

from ..app import languages


def _prompt(code, native, chinese):
    if code == "zh":
        return "中文"  # i18n-ok
    if code == "zh-Hant":
        return "繁体中文（正體中文）"  # i18n-ok
    return f"{chinese}（{native}）"  # i18n-ok


TARGETS = {code: (native, _prompt(code, native, chinese), english)
           for code, (native, english, chinese) in languages.LANGUAGES.items()}
DEFAULT = "zh"
RTL = languages.RTL


def valid(code: str | None) -> str:
    return languages.resolve(code) or DEFAULT


def import_source(value) -> str:
    """Blank keeps automatic detection. Reject invalid tags before creating an item."""
    if value is None or value == "":
        return ""
    source = languages.resolve(value)
    if not source:
        raise ValueError("Invalid source_lang")
    return source


def source_code(ws, meta: dict, block: dict | None = None) -> str:
    """A multilingual block can override the document's manually corrected default."""
    if explicit := languages.resolve((block or {}).get("source_lang")):
        return explicit
    override = (ws.load("item") or {}).get("meta_override") or {}
    return languages.resolve(override.get("source_lang")) or languages.resolve(meta.get("source_lang"))


def source_hint(ws, meta: dict) -> str:
    """A bounded language name from the catalog, never free-form metadata."""
    code = source_code(ws, meta)
    if not code:
        return ""
    return f"The main source language is {languages.english(code)} ({code}). Preserve other languages where present. "


def of_paper(meta: dict | None, cfg: dict | None = None) -> str:
    """这篇论文的译文语言：翻过的用当时记下的，没翻过的用设置里的。"""
    meta = meta or {}
    if code := languages.resolve(meta.get("target")):
        return code
    if meta.get("title_zh"):  # 1.3 以前译的论文没记语言，都是中文
        return DEFAULT
    if cfg is None:
        from ..app import config
        cfg = config.load()
    return valid(cfg.get("target"))


def already_translated(paper: dict) -> bool:
    """Also recognize older list-only, web and illustrated papers."""
    if (paper.get("meta") or {}).get("title_zh"):
        return True
    return any(b.get("zh") or b.get("caption_zh") or b.get("image_zh") or
               any(isinstance(item, dict) and item.get("zh")
                   for field in ("items", "web_runs") for item in (b.get(field) or []))
               for b in paper.get("blocks", []) if isinstance(b, dict))


def remember(ws, code: str | None) -> None:
    """导入时选了译文语言：记到这篇论文上。已经有译文的论文不改，免得一篇里混两种语言。"""
    code = languages.resolve(code)
    if not code:
        return

    def apply(paper):
        meta = paper.setdefault("meta", {})
        if not meta.get("target") and not already_translated(paper):
            meta["target"] = code
    ws.update("paper", apply)


def translation_target(ws, cfg: dict) -> str:
    """Pin the first target within the paper write lock, including concurrent web requests."""
    def apply(paper):
        meta = paper.setdefault("meta", {})
        if not languages.resolve(meta.get("target")):
            meta["target"] = DEFAULT if already_translated(paper) else valid(cfg.get("target"))
        return of_paper(meta, cfg)

    meta = ws.load("paper").get("meta") or {}
    return languages.resolve(meta.get("target")) or ws.update("paper", apply)


def chinese(code: str | None) -> bool:
    """简体、繁体都按中文写提示词（中文标点、短标题按字数），繁体再加一条用字要求。"""
    return valid(code) in ("zh", "zh-Hant")


def prompt_name(code: str) -> str:
    return TARGETS[valid(code)][1]


def listing() -> list[dict]:
    return [{"id": k, "name": v[0]} for k, v in TARGETS.items()]


def reply_code(meta: dict | None) -> str:
    """问 AI、整理笔记用什么语言回答：论文翻过就用译文语言，没翻过跟界面语言。提示词里的称呼。"""
    meta = meta or {}
    if code := languages.resolve(meta.get("target")):
        return code
    if meta.get("title_zh"):  # 1.3 以前译的论文没记语言，都是中文
        return DEFAULT
    from ..app import i18n
    return i18n.lang()


def reply_lang(meta: dict | None) -> str:
    return prompt_name(reply_code(meta))
