"""将论文译文、原文、插图、划线与笔记导出为标准 EPUB 3.0（.epub）电子书。

公式随书保存为独立的 SVG 图片，无需在阅读器中运行脚本。
"""
from __future__ import annotations

import html as htmllib
import mimetypes
import re
import uuid
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from ..app import languages
from ..app.i18n import tr
from ..library.block_text import source_texts
from ..translate.langs import already_translated
from ..library.store import Workspace
from .epub_math import render_equation

_XHTML_NS = "http://www.w3.org/1999/xhtml"
_EPUB_NS = "http://www.idpf.org/2007/ops"
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_VALID_ID_RE = re.compile(r"[^A-Za-z0-9_.-]+")

# Inline token pattern (code fences, inline code, math, links, footnotes)
_INLINE_TOKENS = re.compile(
    r"(?<!\\)(`{3,})([\s\S]*?)\1"
    r"|(?<!\\)(`+)([^\n`]+?)\3"
    r"|(?<!\\)\$\$([\s\S]+?)(?<!\\)\$\$"
    r"|(?<![\\$])\$(?!\$)((?![0-9])(?:\\\$|[^$\n])+?|[0-9](?:\\\$|[^$\n])*?(?<![\s，。；、：（(\u3400-\u9fff])(?=\$(?![0-9])))(?<!\\)\$(?!\$)"  # i18n-ok
    r"|(?<!\\)\\\[([\s\S]+?)(?<!\\)\\\]"
    r"|(?<!\\)\\\(([\s\S]+?)(?<!\\)\\\)"
    r"|(?<!\\)\[((?:\\.|[^\[\]\\\n])+)\]\(((?:[^\s()<>]|\([^\s()<>]*\))+)\)"
    r"|\[\^([0-9]+|[*†‡§¶∗])\]"
)

_BOLD_RE = re.compile(r"(?<!\\)\*\*(.+?)(?<!\\)\*\*", re.S)
_ITALIC_RE = re.compile(r"(?<!\\)\*(?!\s)(.+?)(?<!\s)(?<!\\)\*", re.S)
_TABLE_NOTE_RE = re.compile(r"^(?:\*{1,2})?(?:notes?|注[释釋]?|備註|备注)\s*[:：.]", re.I)  # i18n-ok
_INTERNAL_LINK_RE = re.compile(r"^#(fig|tab|eq|sec|alg|lst):(.+)$")
_URL_RE = re.compile(r"(https?://[^\s<]+[^\s<.,;)])")

_STYLE_CSS = """\
@charset "UTF-8";

body {
  font-family: "Noto Serif CJK SC", "Source Han Serif SC", "Songti SC", Georgia, serif;
  line-height: 1.75;
  margin: 1.2em 1.4em;
  color: #1f2328;
}

h1, h2, h3, h4 {
  font-family: "Noto Sans CJK SC", "PingFang SC", "Helvetica Neue", Arial, sans-serif;
  line-height: 1.35;
  page-break-after: avoid;
  break-after: avoid;
}

h1 {
  font-size: 1.5em;
  margin: 0 0 0.4em 0;
}

h2 {
  font-size: 1.25em;
  margin: 1.5em 0 0.6em 0;
  border-bottom: 1px solid #d0d7de;
  padding-bottom: 0.25em;
}

h3 {
  font-size: 1.08em;
  margin: 1.2em 0 0.45em 0;
}

.paper-head {
  margin-bottom: 1.6em;
  padding-bottom: 1em;
  border-bottom: 1px solid #d0d7de;
}

.kicker {
  font-size: 0.85em;
  color: #57606a;
  margin-bottom: 0.4em;
}

.title-en {
  font-size: 1.05em;
  color: #424a53;
  margin: 0.25em 0 0.5em 0;
  font-style: italic;
}

.byline {
  font-size: 0.92em;
  color: #57606a;
  margin: 0.3em 0;
}

.sec-num {
  margin-right: 0.45em;
  color: #57606a;
}

.en-title {
  display: block;
  font-size: 0.8em;
  font-weight: normal;
  color: #57606a;
  margin-top: 0.2em;
}

.blk {
  margin: 0.9em 0;
}

.blk-abstract {
  background-color: #f6f8fa;
  border-left: 3px solid #6e7781;
  padding: 0.7em 1em;
}

.blk-footnote {
  font-size: 0.88em;
  color: #424a53;
  border-left: 2px solid #d0d7de;
  padding-left: 0.75em;
}

.zh {
  margin: 0 0 0.35em 0;
}

.en {
  margin: 0.2em 0 0.5em 0;
  padding-left: 0.75em;
  border-left: 2px solid #d8dee4;
  font-size: 0.9em;
  line-height: 1.6;
  color: #4c5661;
}

.en-only {
  margin: 0 0 0.5em 0;
}

ul, ol {
  margin: 0.6em 0;
  padding-left: 1.6em;
}

li {
  margin: 0.45em 0;
}

code {
  font-family: "SFMono-Regular", Consolas, "Liberation Mono", Menlo, monospace;
  font-size: 0.88em;
  background-color: #f3f4f6;
  padding: 0.1em 0.25em;
  border-radius: 3px;
}

pre {
  background-color: #f6f8fa;
  border: 1px solid #d0d7de;
  border-radius: 4px;
  padding: 0.75em 0.9em;
  overflow-x: auto;
  white-space: pre-wrap;
  word-wrap: break-word;
  font-size: 0.85em;
  line-height: 1.5;
  page-break-inside: avoid;
  break-inside: avoid;
}

pre code {
  background-color: transparent;
  padding: 0;
}

img.equation {
  max-width: 100%;
  height: auto;
  background-color: white;
}

.math-display {
  display: block;
  text-align: center;
  margin: 0.5em 0;
}

.math-block {
  margin: 0.9em 0;
  padding: 0.65em 0.9em;
  background-color: #f6f8fa;
  border-radius: 4px;
  text-align: center;
  page-break-inside: avoid;
  break-inside: avoid;
}

.math-tex {
  background-color: transparent;
  font-size: 0.92em;
}

.math-tag {
  float: right;
  font-size: 0.88em;
  color: #57606a;
}

table.data-table {
  width: 100%;
  border-collapse: collapse;
  margin: 0.8em 0;
  font-size: 0.88em;
}

table.data-table th,
table.data-table td {
  border: 1px solid #d0d7de;
  padding: 0.4em 0.55em;
  vertical-align: top;
}

table.data-table th {
  background-color: #f6f8fa;
  font-weight: bold;
}

.sub {
  color: #57606a;
  font-size: 0.9em;
}

figure {
  margin: 1em 0;
  text-align: center;
  page-break-inside: avoid;
  break-inside: avoid;
}

figure img {
  max-width: 100%;
  height: auto;
}

figcaption, .table-caption, .table-note {
  font-size: 0.88em;
  color: #424a53;
  text-align: left;
  margin-top: 0.45em;
}

.figure-text {
  text-align: left;
  font-size: 0.86em;
  background-color: #f6f8fa;
  border-left: 2px solid #8c959f;
  padding: 0.45em 0.7em;
  margin: 0.5em 0;
}

.figure-missing {
  font-size: 0.88em;
  color: #57606a;
  font-style: italic;
  border: 1px dashed #d0d7de;
  padding: 0.6em;
}

mark.hl {
  padding: 0.05em 0.12em;
  border-radius: 2px;
  color: inherit;
}

mark.hl-yellow { background-color: #fff3a3; }
mark.hl-green  { background-color: #c8f5d2; }
mark.hl-blue   { background-color: #cce5ff; }
mark.hl-pink   { background-color: #ffd6e7; }

aside.block-notes {
  margin: 0.55em 0 0.9em 0;
  padding: 0.55em 0.8em;
  border-left: 3px solid #b5651d;
  background-color: #fdf8f2;
  font-size: 0.88em;
}

aside.ai-notes {
  border-left-color: #0969da;
  background-color: #f2f8ff;
}

.note-item {
  margin: 0.35em 0;
}

.note-label {
  font-weight: bold;
  margin-right: 0.35em;
}

.note-quote {
  color: #57606a;
  font-style: italic;
}

blockquote {
  margin: 0.6em 0;
  padding: 0.3em 0.85em;
  border-left: 3px solid #d0d7de;
  color: #424a53;
}

ol.refs {
  font-size: 0.86em;
  line-height: 1.55;
  padding-left: 1.5em;
}

ol.refs li.plain {
  list-style-type: none;
  margin-left: -1.2em;
}

.ref-label {
  font-weight: bold;
  margin-right: 0.4em;
}

.inline-note {
  background-color: #f6f8fa;
  border-left: 3px solid #0969da;
  padding: 0.55em 0.8em;
  font-size: 0.9em;
}

.paper-note-chapter p {
  margin: 0.7em 0;
}

[dir="rtl"] body, [dir="rtl"] .zh, .en[dir="rtl"], .en-only[dir="rtl"] {
  font-family: "Noto Naskh Arabic", "Noto Serif Hebrew", "Times New Roman", serif;
  line-height: 1.9;
  text-align: start;
}
.en[dir="rtl"] {
  border: none;
  padding-left: 0;
  padding-right: .75em;
  border-right: 2px solid #d8dee4;
}
[dir="rtl"] .en[dir="ltr"], [dir="rtl"] .title-en[dir="ltr"] { text-align: left; }
.en-title[dir="rtl"], .title-en[dir="rtl"] { text-align: right; font-style: normal; }
[dir="rtl"] ul, [dir="rtl"] ol { padding-right: 1.6em; padding-left: 0; }
[dir="rtl"] .sec-num, [dir="rtl"] .ref-label { margin-left: .4em; margin-right: 0; }
code, pre, .sec-num, .ref-label, .math-display, .math-tex, .math-block, .math-tag, table.data-table {
  direction: ltr;
  unicode-bidi: isolate;
}
"""


@dataclass
class _Asset:
    rel: str
    href: str
    media_type: str
    manifest_id: str
    data: bytes


@dataclass
class _TocEntry:
    title: str
    href: str
    level: int = 1
    children: list[_TocEntry] = field(default_factory=list)


@dataclass
class _Chapter:
    filename: str
    manifest_id: str
    title: str
    body_parts: list[str] = field(default_factory=list)


def _strip_ctrl(text: str) -> str:
    return _CTRL_RE.sub("", text)


def _esc(text: object) -> str:
    return htmllib.escape(_strip_ctrl(str(text if text is not None else "")), quote=True)


def _safe_xml_id(raw: str, prefix: str = "id") -> str:
    cleaned = _VALID_ID_RE.sub("-", _strip_ctrl(str(raw or ""))).strip("-")
    if not cleaned:
        return prefix
    if not cleaned[0].isalpha() and cleaned[0] != "_":
        return f"{prefix}-{cleaned}"
    return cleaned


def _plain_text(text: str) -> str:
    s = _strip_ctrl(str(text or ""))
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
    s = re.sub(r"\*([^*]+)\*", r"\1", s)
    s = s.replace("`", "")
    return re.sub(r"\s+", " ", s).strip()


def _source_lang(meta: dict, blocks: list[dict]) -> str:
    if explicit := languages.resolve(meta.get("source_lang")):
        return languages.html_tag(explicit)
    sample = [str(meta.get("title_en") or "")]
    sample.extend(str(part or "")[:250] for block in blocks[:15] for part in source_texts(block))
    return languages.html_tag(languages.script_hint(" ".join(sample)) or "und")


def _detect_lang(meta: dict, blocks: list[dict]) -> str:
    if not already_translated({"meta": meta, "blocks": blocks}):
        return _source_lang(meta, blocks)
    target = languages.resolve(meta.get("target")) or "zh"
    return "zh-TW" if target == "zh-Hant" else languages.html_tag(target)


def _load_annotations(ws: Workspace) -> tuple[dict, list[dict], str]:
    """返回 (edits, active_notes, paper_note_body)。"""
    reader = ws.load("reader") or {}
    edits = reader.get("edits") if isinstance(reader.get("edits"), dict) else {}
    raw_notes = reader.get("notes")
    notes: list[dict] = []
    if isinstance(raw_notes, dict):
        notes.extend(n for n in raw_notes.values() if isinstance(n, dict))
    elif isinstance(raw_notes, list):
        notes.extend(n for n in raw_notes if isinstance(n, dict))

    # 兼容独立 annotations.json（如果存在）
    ann_path = ws.root / "annotations.json"
    if ann_path.is_file():
        import json
        try:
            ann = json.loads(ann_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            ann = None
        if isinstance(ann, dict):
            extra = ann.get("notes") or ann.get("annotations") or ann.get("highlights")
            if isinstance(extra, dict):
                notes.extend(n for n in extra.values() if isinstance(n, dict))
            elif isinstance(extra, list):
                notes.extend(n for n in extra if isinstance(n, dict))
        elif isinstance(ann, list):
            notes.extend(n for n in ann if isinstance(n, dict))

    seen_ids: set[str] = set()
    active_notes: list[dict] = []
    for n in notes:
        if n.get("deleted"):
            continue
        nid = str(n.get("id") or "")
        if nid:
            if nid in seen_ids:
                continue
            seen_ids.add(nid)
        active_notes.append(n)

    paper_note_raw = reader.get("paper_note")
    if isinstance(paper_note_raw, dict):
        paper_note_body = str(paper_note_raw.get("body") or "")
    elif isinstance(paper_note_raw, str):
        paper_note_body = paper_note_raw
    else:
        paper_note_body = ""

    return edits, active_notes, paper_note_body.strip()


def _normalize_cite_key(key: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(key or "").lower())


class _EpubBuilder:
    def __init__(self, ws: Workspace, lang: str | None = None):
        self.ws = ws
        self.paper = ws.load("paper") or {}
        self.item = ws.load("item") or {}
        self.discussion = ws.load("discussion") or {}
        self.edits, self.notes, self.paper_note_body = _load_annotations(ws)
        self.meta = {**(self.paper.get("meta") or {}), **(self.item.get("meta_override") or {})}
        self.blocks: list[dict] = [b for b in (self.paper.get("blocks") or []) if isinstance(b, dict)]
        self.references: list[dict] = [r for r in (self.paper.get("references") or []) if isinstance(r, dict)]
        self.book_lang = languages.html_tag(languages.resolve(lang)) or _detect_lang(self.meta, self.blocks)
        self.direction = languages.direction(self.book_lang)
        original = _source_lang(self.meta, self.blocks)
        self.source_attrs = self._language_attrs(original)
        self.block_languages = {
            str(b.get("id")): self._language_attrs(languages.html_tag(code))
            for b in self.blocks if (code := languages.resolve(b.get("source_lang")))
        }

        self.assets: dict[str | tuple[str, bool], _Asset] = {}
        self.equations: dict[tuple[str, bool], str] = {}
        self._asset_seq = 0

        self.block_file: dict[str, str] = {}
        self.xindex: dict[str, dict[str, str]] = {k: {} for k in ("eq", "tab", "fig", "sec", "alg", "lst")}
        self.ref_index: dict[str, str] = {}
        self.ref_file: str = "ch-00.xhtml"

        self.notes_by_anchor: dict[str, list[dict]] = {}
        self.disc_by_anchor: dict[str, list[dict]] = {}
        self._index_notes_and_discussions()

    def _index_notes_and_discussions(self) -> None:
        for n in self.notes:
            anchor = str(n.get("anchor") or "").strip()
            if not anchor and n.get("key"):
                anchor = str(n["key"]).split("#", 1)[0]
            self.notes_by_anchor.setdefault(anchor or "head", []).append(n)
        for d in (self.discussion.get("entries") or []):
            if not isinstance(d, dict):
                continue
            anchor = str(d.get("anchor") or "").strip() or "head"
            self.disc_by_anchor.setdefault(anchor, []).append(d)

    def _register_image(self, rel: str) -> _Asset | None:
        if not rel:
            return None
        if rel in self.assets:
            return self.assets[rel]
        root = self.ws.root.resolve()
        src = (self.ws.root / rel).resolve()
        try:
            src.relative_to(root)
        except ValueError:
            return None
        if not src.is_file():
            return None
        self._asset_seq += 1
        ext = src.suffix.lower() or ".webp"
        if not re.fullmatch(r"\.[a-z0-9]{1,8}", ext):
            ext = ".bin"
        mime = mimetypes.guess_type(src.name)[0] or {
            ".webp": "image/webp",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".gif": "image/gif",
            ".svg": "image/svg+xml",
        }.get(ext, "application/octet-stream")
        asset = _Asset(
            rel=rel,
            href=f"images/img-{self._asset_seq:03d}{ext}",
            media_type=mime,
            manifest_id=f"img-{self._asset_seq:03d}",
            data=src.read_bytes(),
        )
        self.assets[rel] = asset
        return asset

    def _text_for(self, key: str, default_zh: str = "", default_en: str = "") -> tuple[str, bool]:
        """返回 (展示译文或原文, 是否仅有原文)。"""
        edit = self.edits.get(key)
        if isinstance(edit, dict) and edit.get("zh") is not None:
            return str(edit["zh"]), False
        if default_zh:
            return str(default_zh), False
        return str(default_en or ""), bool(default_en)

    def _has_translated_figure(self, b: dict) -> bool:
        t = b.get("translated_image")
        if not isinstance(t, dict) or not t.get("src"):
            return False
        if t.get("source") and b.get("src") and t.get("source") != b.get("src"):
            return False
        return (self.ws.root / str(t["src"])).is_file()

    def _resolve_href(self, link: str, current_file: str) -> str | None:
        if link.startswith("#cite:"):
            key = link[6:]
            ref_id = self.ref_index.get(key) or self.ref_index.get(_normalize_cite_key(key))
            if not ref_id:
                return None
            frag = f"#ref-{_safe_xml_id(ref_id, 'r')}"
            return frag if self.ref_file == current_file else f"{self.ref_file}{frag}"
        m = _INTERNAL_LINK_RE.match(link)
        if m:
            kind, num = m.group(1), m.group(2)
            bid = self.xindex.get(kind, {}).get(num)
            if not bid:
                return None
            target_file = self.block_file.get(bid, current_file)
            frag = f"#b-{_safe_xml_id(bid, 'b')}"
            return frag if target_file == current_file else f"{target_file}{frag}"
        return None

    def _math(self, tex: str, display: bool = False) -> str:
        tex = _strip_ctrl(tex).strip()
        key = (tex, display)
        if key not in self.equations:
            result = render_equation(tex, display)
            if result is None:
                html = f'<code class="math-tex">{_esc(tex)}</code>'
            else:
                data, style = result
                ident = f"eq-{len(self.equations) + 1}"
                href = f"math/{ident}.svg"
                self.assets[key] = _Asset(href, href, "image/svg+xml", ident, data)
                html = f'<img class="equation" src="{href}" alt="{_esc(tex)}" style="{style}"/>'
            self.equations[key] = html
        return self.equations[key]

    def _inline_md(self, text: str, current_file: str) -> str:
        raw = _strip_ctrl(str(text or ""))
        if not raw:
            return ""
        prefix = "\uE000"
        while prefix in raw:
            prefix += "\uE000"
        saved: list[str] = []

        def _stash(html_snippet: str) -> str:
            idx = len(saved)
            saved.append(html_snippet)
            return f"{prefix}{idx}\uE001"

        def _replace_token(m: re.Match[str]) -> str:
            if m.group(1):  # fenced code
                body = re.sub(r"^[\w+-]*\r?\n", "", m.group(2))
                return _stash(f"<pre><code>{_esc(body)}</code></pre>")
            if m.group(3):  # inline code
                return _stash(f"<code>{_esc(m.group(4))}</code>")
            if m.group(5) is not None or m.group(7) is not None:
                math = self._math(m.group(5) or m.group(7) or "", display=True)
                return _stash(f'<span class="math-display">{math}</span>')
            if m.group(6) is not None or m.group(8) is not None:
                return _stash(self._math(m.group(6) or m.group(8) or ""))
            if m.group(9) is not None:  # [label](url)
                label = re.sub(r"\\([\[\]\\])", r"\1", m.group(9))
                url = m.group(10)
                if url.startswith("#"):
                    href = self._resolve_href(url, current_file)
                    if href:
                        return _stash(f'<a href="{_esc(href)}">{_esc(label)}</a>')
                    return _stash(_esc(label))
                if re.match(r"^(https?://|mailto:)", url, re.I):
                    return _stash(f'<a href="{_esc(url)}">{_esc(label)}</a>')
                return _stash(_esc(m.group(0)))
            if m.group(11) is not None:  # [^n]
                return _stash(f'<sup class="fn-mark">[{_esc(m.group(11))}]</sup>')
            return _stash(_esc(m.group(0)))

        masked = _INLINE_TOKENS.sub(_replace_token, raw)
        escaped = _esc(masked)
        escaped = _BOLD_RE.sub(r"<strong>\1</strong>", escaped)
        escaped = _ITALIC_RE.sub(r"<em>\1</em>", escaped)
        escaped = escaped.replace("\\$", "$").replace("\\*", "*").replace("\\_", "_")
        escaped = escaped.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br/>")

        token_re = re.compile(re.escape(prefix) + r"(\d+)\uE001")
        return token_re.sub(lambda m: saved[int(m.group(1))], escaped)

    def _block_md(self, text: str, current_file: str) -> str:
        """将多段 Markdown（论文笔记、AI 讨论等）转为严格合法的 XHTML 块。"""
        raw = _strip_ctrl(str(text or "")).replace("\r\n", "\n").replace("\r", "\n")
        if not raw.strip():
            return ""
        lines = raw.split("\n")
        out: list[str] = []
        i, n = 0, len(lines)

        while i < n:
            line = lines[i]
            stripped = line.strip()
            if not stripped:
                i += 1
                continue

            # Fenced code block
            fence = re.match(r"^(`{3,})(.*)$", stripped)
            if fence:
                marker = fence.group(1)
                code_lines: list[str] = []
                i += 1
                while i < n and not lines[i].strip().startswith(marker):
                    code_lines.append(lines[i])
                    i += 1
                if i < n:
                    i += 1
                out.append(f"<pre><code>{_esc(chr(10).join(code_lines))}</code></pre>")
                continue

            # Display math block $$...$$
            if stripped.startswith("$$"):
                if stripped.endswith("$$") and len(stripped) > 4:
                    tex = stripped[2:-2].strip()
                    i += 1
                else:
                    math_lines = [stripped[2:]]
                    i += 1
                    while i < n and not lines[i].strip().endswith("$$"):
                        math_lines.append(lines[i])
                        i += 1
                    if i < n:
                        math_lines.append(lines[i].strip()[:-2])
                        i += 1
                    tex = "\n".join(math_lines).strip()
                out.append(f'<div class="math-block">{self._math(tex, display=True)}</div>')
                continue

            # Headings
            hm = re.match(r"^(#{1,4})\s+(.+)$", stripped)
            if hm:
                level = min(len(hm.group(1)) + 1, 4)
                out.append(f"<h{level}>{self._inline_md(hm.group(2).strip(), current_file)}</h{level}>")
                i += 1
                continue

            # Blockquote
            if stripped.startswith(">"):
                q_lines: list[str] = []
                while i < n and lines[i].strip().startswith(">"):
                    q_lines.append(re.sub(r"^\s*>\s?", "", lines[i]))
                    i += 1
                out.append(f"<blockquote><p>{self._inline_md(chr(10).join(q_lines), current_file)}</p></blockquote>")
                continue

            # Unordered list
            if re.match(r"^[-*+]\s+", stripped):
                items: list[str] = []
                while i < n and re.match(r"^\s*[-*+]\s+", lines[i]):
                    item_text = re.sub(r"^\s*[-*+]\s+", "", lines[i])
                    items.append(f"<li>{self._inline_md(item_text, current_file)}</li>")
                    i += 1
                out.append("<ul>" + "".join(items) + "</ul>")
                continue

            # Ordered list
            if re.match(r"^\d+\.\s+", stripped):
                items = []
                while i < n and re.match(r"^\s*\d+\.\s+", lines[i]):
                    item_text = re.sub(r"^\s*\d+\.\s+", "", lines[i])
                    items.append(f"<li>{self._inline_md(item_text, current_file)}</li>")
                    i += 1
                out.append("<ol>" + "".join(items) + "</ol>")
                continue

            # Regular paragraph
            para_lines = [line]
            i += 1
            while i < n:
                nxt = lines[i].strip()
                if not nxt or nxt.startswith(("```", "$$", ">", "#")) or re.match(r"^([-*+]|\d+\.)\s+", nxt):
                    break
                para_lines.append(lines[i])
                i += 1
            out.append(f"<p>{self._inline_md(chr(10).join(para_lines), current_file)}</p>")

        return "\n".join(out)

    @staticmethod
    def _apply_highlights(fragment: str, highlights: list[dict]) -> tuple[str, set[str]]:
        """在已生成的 XHTML 片段中安全插入 <mark class="hl hl-...">，保证严格 XML 合法。"""
        if not fragment or not highlights:
            return fragment, set()
        try:
            root = ET.fromstring(f'<root xmlns="{_XHTML_NS}">{fragment}</root>')
        except ET.ParseError:
            return fragment, set()

        # 收集所有文本节点（元素的 .text 与 .tail）及其在纯文本中的偏移
        slots: list[tuple[ET.Element, bool, str]] = []

        def _walk(elem: ET.Element) -> None:
            if elem.text:
                slots.append((elem, False, elem.text))
            for child in list(elem):
                _walk(child)
                if child.tail:
                    slots.append((child, True, child.tail))

        _walk(root)
        if not slots:
            return fragment, set()

        full_text = "".join(s[2] for s in slots)
        ranges: list[tuple[int, int, str, str]] = []  # (start, end, color, note_id)
        matched_ids: set[str] = set()

        for h in highlights:
            quote = _strip_ctrl(str(h.get("quote") or "")).strip()
            if not quote:
                continue
            color = str(h.get("color") or "yellow").lower()
            if color not in ("yellow", "green", "blue", "pink"):
                color = "yellow"
            nid = str(h.get("id") or "")
            pos = _find_quote(full_text, quote, str(h.get("prefix") or ""), str(h.get("suffix") or ""))
            if pos < 0:
                continue
            end = pos + len(quote)
            if any(not (end <= s or pos >= e) for s, e, _, _ in ranges):
                continue
            ranges.append((pos, end, color, nid))
            if nid:
                matched_ids.add(nid)

        if not ranges:
            return fragment, matched_ids

        ranges.sort(key=lambda r: r[0])

        # 按文本槽位切分并插入 <mark>
        offset = 0
        # 记录需要修改的操作，避免遍历中破坏父子索引
        # 用父节点映射支持精确插入
        parent_map = {child: parent for parent in root.iter() for child in parent}

        for elem, is_tail, text in slots:
            slot_start = offset
            slot_end = offset + len(text)
            offset = slot_end

            overlapping = [
                (max(rs, slot_start) - slot_start, min(re_, slot_end) - slot_start, color)
                for rs, re_, color, _ in ranges
                if re_ > slot_start and rs < slot_end
            ]
            if not overlapping:
                continue

            pieces: list[tuple[str | None, str]] = []  # (color_or_None, segment_text)
            cursor = 0
            for s_idx, e_idx, color in overlapping:
                if s_idx > cursor:
                    pieces.append((None, text[cursor:s_idx]))
                pieces.append((color, text[s_idx:e_idx]))
                cursor = e_idx
            if cursor < len(text):
                pieces.append((None, text[cursor:]))

            if not is_tail:
                # 修改 elem.text 并在 elem 最前面插入 mark 元素
                first_plain = pieces[0][1] if pieces[0][0] is None else ""
                elem.text = first_plain
                start_piece = 1 if pieces[0][0] is None else 0
                insert_idx = 0
                last_mark: ET.Element | None = None
                for color, seg in pieces[start_piece:]:
                    if color is None:
                        if last_mark is not None:
                            last_mark.tail = (last_mark.tail or "") + seg
                    else:
                        mark = ET.Element(f"{{{_XHTML_NS}}}mark", {"class": f"hl hl-{color}"})
                        mark.text = seg
                        elem.insert(insert_idx, mark)
                        insert_idx += 1
                        last_mark = mark
            else:
                parent = parent_map.get(elem)
                if parent is None:
                    continue
                idx = list(parent).index(elem)
                first_plain = pieces[0][1] if pieces[0][0] is None else ""
                elem.tail = first_plain
                start_piece = 1 if pieces[0][0] is None else 0
                insert_idx = idx + 1
                last_mark = None
                for color, seg in pieces[start_piece:]:
                    if color is None:
                        if last_mark is not None:
                            last_mark.tail = (last_mark.tail or "") + seg
                    else:
                        mark = ET.Element(f"{{{_XHTML_NS}}}mark", {"class": f"hl hl-{color}"})
                        mark.text = seg
                        parent.insert(insert_idx, mark)
                        insert_idx += 1
                        last_mark = mark

        ET.register_namespace("", _XHTML_NS)
        serialized = ET.tostring(root, encoding="unicode", method="xml")
        # 去掉外层 <root ...> 和 </root>
        inner = re.sub(r"^<root\b[^>]*>", "", serialized)
        inner = re.sub(r"</root>$", "", inner)
        return inner, matched_ids

    def _highlights_for(self, key: str, side: str) -> list[dict]:
        anchor = key.split("#", 1)[0]
        result: list[dict] = []
        for n in self.notes_by_anchor.get(anchor, []):
            n_key = str(n.get("key") or n.get("anchor") or "")
            if n_key != key:
                continue
            n_side = "en" if n.get("side") == "en" else "zh"
            if n_side != side:
                continue
            if str(n.get("quote") or "").strip():
                result.append(n)
        return result

    def _render_notes_aside(self, anchor: str, current_file: str, matched_hl_ids: set[str]) -> str:
        parts: list[str] = []
        mine = self.notes_by_anchor.get(anchor, [])
        mine_items: list[str] = []
        for n in mine:
            kind = str(n.get("kind") or "note")
            body = str(n.get("body") or "").strip()
            quote = str(n.get("quote") or "").strip()
            nid = str(n.get("id") or "")
            # 纯划线如果已经在正文里标黄，就不必重复列一条空批注；若未命中正文则仍保留在批注栏里
            if kind == "highlight" and not body and nid in matched_hl_ids:
                continue
            label = {
                "question": tr("我的问题"),
                "highlight": tr("划线"),
            }.get(kind, tr("我的笔记"))
            row = f'<div class="note-item"><span class="note-label">{_esc(label)}</span>'
            if quote:
                row += f'<span class="note-quote">「{self._inline_md(quote, current_file)}」</span>'
            if body:
                row += f'<div class="note-body">{self._block_md(body, current_file)}</div>'
            row += "</div>"
            mine_items.append(row)
        if mine_items:
            parts.append('<aside class="block-notes">' + "".join(mine_items) + "</aside>")

        ai_entries = self.disc_by_anchor.get(anchor, [])
        ai_items: list[str] = []
        for d in ai_entries:
            title = str(d.get("title") or "").strip()
            q = str(d.get("q") or "").strip()
            quote = str(d.get("quote") or "").strip()
            body = str(d.get("body") or "").strip()
            if not (title or q or body):
                continue
            label = tr("AI 回答") if d.get("kind") == "reply" else tr("AI 批注")
            if title:
                label = f"{label}：{_strip_ctrl(title)}"
            row = f'<div class="note-item"><span class="note-label">{_esc(label)}</span>'
            if quote:
                row += f'<span class="note-quote">「{self._inline_md(quote, current_file)}」</span>'
            if q:
                row += f'<div class="note-q">{self._inline_md(q, current_file)}</div>'
            if body:
                row += f'<div class="note-body">{self._block_md(body, current_file)}</div>'
            row += "</div>"
            ai_items.append(row)
        if ai_items:
            parts.append('<aside class="block-notes ai-notes">' + "".join(ai_items) + "</aside>")

        return "\n".join(parts)

    @staticmethod
    def _language_attrs(code: str) -> str:
        return f'xml:lang="{code}" lang="{code}" dir="{languages.direction(code)}"'

    def _bilingual_html(self, key: str, zh_raw: str, en_raw: str, current_file: str, matched_ids: set[str], *, wrap_p: bool = False) -> str:
        source_attrs = self.block_languages.get(key.split("#", 1)[0], self.source_attrs)
        zh_text, is_en_only = self._text_for(key, zh_raw, en_raw)
        if is_en_only:
            rendered = self._inline_md(zh_text, current_file)
            rendered, m_en = self._apply_highlights(rendered, self._highlights_for(key, "en") + self._highlights_for(key, "zh"))
            matched_ids.update(m_en)
            tag = "p" if wrap_p else "div"
            return f'<{tag} class="en-only" {source_attrs}>{rendered}</{tag}>'

        parts: list[str] = []
        if zh_text:
            zh_html = self._inline_md(zh_text, current_file)
            zh_html, m_zh = self._apply_highlights(zh_html, self._highlights_for(key, "zh"))
            matched_ids.update(m_zh)
            tag = "p" if wrap_p else "div"
            parts.append(f'<{tag} class="zh">{zh_html}</{tag}>')
        if en_raw and en_raw.strip() and en_raw.strip() != zh_text.strip():
            en_html = self._inline_md(en_raw, current_file)
            en_html, m_en = self._apply_highlights(en_html, self._highlights_for(key, "en"))
            matched_ids.update(m_en)
            tag = "p" if wrap_p else "div"
            parts.append(f'<{tag} class="en" {source_attrs}>{en_html}</{tag}>')
        return "\n".join(parts)

    def _render_table(self, b: dict, current_file: str, matched_ids: set[str]) -> str:
        def _norm_rows(val) -> list[list]:
            if not isinstance(val, list) or not val:
                return []
            if all(not isinstance(r, list) for r in val):
                return [val]
            return [r if isinstance(r, list) else [r] for r in val]

        head = _norm_rows(b.get("head"))
        rows = _norm_rows(b.get("rows"))
        notes: list[str] = []
        end = len(rows)
        if any(len(r) > 1 for r in head) or any(len(r) > 1 for r in rows):
            while end > 0:
                row = rows[end - 1]
                first = str(row[0] if row else "").strip()
                if not _TABLE_NOTE_RE.match(first) or any(str(c or "").strip() for c in row[1:]):
                    break
                notes.insert(0, first)
                end -= 1
        rows = rows[:end]

        aligns = str(b.get("align") or "")
        align_map = {"l": "left", "r": "right", "c": "center"}

        def _cell_style(col_idx: int) -> str:
            if col_idx < len(aligns) and aligns[col_idx] in align_map:
                return f' style="text-align:{align_map[aligns[col_idx]]}"'
            return ""

        def _render_cell(val, col_idx: int) -> str:
            s = str(val if val is not None else "")
            if col_idx == 0 and re.match(r"^ {2,}\S", s):
                s = re.sub(r"^ +", lambda m: "\u00a0" * len(m.group(0)), s)
            rendered = self._inline_md(s, current_file)
            rendered = re.sub(r"<br/>(\([^<]*\))", r'<br/><span class="sub">\1</span>', rendered)
            return rendered

        thead_html = ""
        if head:
            tr_list = [
                "<tr>" + "".join(f"<th dir=\"auto\"{_cell_style(ci)}>{_render_cell(c, ci)}</th>" for ci, c in enumerate(r)) + "</tr>"
                for r in head
            ]
            thead_html = "<thead>" + "".join(tr_list) + "</thead>"
        tbody_html = ""
        if rows:
            tr_list = [
                "<tr>" + "".join(f"<td dir=\"auto\"{_cell_style(ci)}>{_render_cell(c, ci)}</td>" for ci, c in enumerate(r)) + "</tr>"
                for r in rows
            ]
            tbody_html = "<tbody>" + "".join(tr_list) + "</tbody>"

        table_html = f'<table class="data-table">{thead_html}{tbody_html}</table>'
        cap_key = f"{b.get('id', '')}#caption"
        cap_inner = self._bilingual_html(cap_key, str(b.get("caption_zh") or ""), str(b.get("caption_en") or ""), current_file, matched_ids)
        cap_html = f'<div class="table-caption">{cap_inner}</div>' if cap_inner else ""
        notes_html = "".join(f'<div class="table-note">{self._inline_md(note, current_file)}</div>' for note in notes)
        if b.get("caption_pos") == "above":
            return cap_html + table_html + notes_html
        return table_html + cap_html + notes_html

    def _render_figure(self, b: dict, current_file: str, matched_ids: set[str]) -> str:
        bid = str(b.get("id") or "")
        media_parts: list[str] = []
        has_tr = self._has_translated_figure(b)
        if has_tr:
            tr_asset = self._register_image(str(b["translated_image"]["src"]))
            if tr_asset:
                media_parts.append(f'<div class="figure-img"><img src="{_esc(tr_asset.href)}" alt="{_esc(tr("译图"))}"/></div>')
        orig_asset = self._register_image(str(b.get("src") or ""))
        if orig_asset:
            alt = _plain_text(b.get("caption_zh") or b.get("caption_en") or f"Figure {b.get('num') or ''}")
            media_parts.append(f'<div class="figure-img"><img src="{_esc(orig_asset.href)}" alt="{_esc(alt)}"/></div>')
        if not media_parts:
            page_n = b.get("page") or "?"
            media_parts.append(f'<div class="figure-missing">{_esc(tr("图见原文第 {n} 页", n=page_n))}</div>')

        img_text_html = ""
        if not has_tr and (b.get("image_zh") or b.get("image_en")):
            img_inner = self._bilingual_html(f"{bid}#image", str(b.get("image_zh") or ""), str(b.get("image_en") or ""), current_file, matched_ids)
            if img_inner:
                img_text_html = f'<div class="figure-text"><strong>{_esc(tr("图内文字"))}</strong>{img_inner}</div>'

        cap_inner = self._bilingual_html(f"{bid}#caption", str(b.get("caption_zh") or ""), str(b.get("caption_en") or ""), current_file, matched_ids)
        cap_html = f"<figcaption>{cap_inner}</figcaption>" if cap_inner else ""
        return "<figure>" + "\n".join(media_parts) + img_text_html + cap_html + "</figure>"

    def _render_references(self, b: dict, current_file: str) -> str:
        zh = str(b.get("zh") or "").strip()
        en = str(b.get("en") or "").strip()
        if not zh and en:
            heading = f'<h2 {self.source_attrs}>{_esc(en)}</h2>'
        else:
            heading = f'<h2>{_esc(zh or tr("参考文献"))}' + (f'<span class="en-title" {self.source_attrs}>{_esc(en or "References")}</span>' if en or not zh else "") + "</h2>"
        items: list[str] = []
        for r in self.references:
            rid = _safe_xml_id(str(r.get("id") or ""), "r")
            label = str(r.get("cite_key") or r.get("id") or "")
            show_label = bool(label) and (label.isdigit() or (len(label) <= 10 and "+" in label))
            text = _esc(r.get("text") or "")
            text = _URL_RE.sub(r'<a href="\1">\1</a>', text)
            cls = "" if show_label else ' class="plain"'
            lbl = f'<span class="ref-label">[{_esc(label)}]</span>' if show_label else ""
            items.append(f'<li id="ref-{rid}"{cls} dir="auto">{lbl}{text}</li>')
        return heading + '<ol class="refs">' + "".join(items) + "</ol>"

    def _render_block(self, b: dict, current_file: str) -> str:
        btype = str(b.get("type") or "para")
        bid = str(b.get("id") or "")
        xml_id = f"b-{_safe_xml_id(bid, 'b')}" if bid else ""
        id_attr = f' id="{xml_id}"' if xml_id else ""
        classes = ["blk", f"blk-{_safe_xml_id(btype, 'blk')}"]
        role = str(b.get("role") or "")
        if role == "abstract":
            classes.append("blk-abstract")
        elif role == "footnote":
            classes.append("blk-footnote")

        matched_ids: set[str] = set()
        inner = ""

        if btype == "heading":
            level = 2 if int(b.get("level") or 1) <= 1 else 3
            zh_text, is_en_only = self._text_for(bid, str(b.get("zh") or ""), str(b.get("en") or ""))
            num_html = f'<span class="sec-num">{_esc(b["num"])}</span>' if b.get("num") else ""
            zh_html = self._inline_md(zh_text, current_file)
            en_raw = str(b.get("en") or "").strip()
            attrs = self.block_languages.get(bid, self.source_attrs)
            en_sub = f'<span class="en-title" {attrs}>{self._inline_md(en_raw, current_file)}</span>' if (not is_en_only and en_raw and en_raw != zh_text.strip()) else ""
            lang_attr = f' {attrs}' if is_en_only else ""
            inner = f"<h{level}{lang_attr}>{num_html}{zh_html}{en_sub}</h{level}>"

        elif btype == "para":
            fn_prefix = f'<sup class="fn-mark">{_esc(b["num"])}</sup> ' if role == "footnote" and b.get("num") else ""
            if role in ("listing", "algorithm") and not ("```" in str(b.get("zh") or "") or "```" in str(b.get("en") or "")):
                zh_text, is_en_only = self._text_for(bid, str(b.get("zh") or ""), str(b.get("en") or ""))
                parts = []
                if zh_text:
                    parts.append(f"<pre><code>{_esc(zh_text)}</code></pre>")
                en_raw = str(b.get("en") or "")
                if not is_en_only and en_raw and en_raw.strip() != zh_text.strip():
                    parts.append(f'<pre class="en" {self.source_attrs}><code>{_esc(en_raw)}</code></pre>')
                inner = "\n".join(parts)
            else:
                body = self._bilingual_html(bid, str(b.get("zh") or ""), str(b.get("en") or ""), current_file, matched_ids, wrap_p=True)
                if fn_prefix and body:
                    body = re.sub(r"^(<p\b[^>]*>)", rf"\1{fn_prefix}", body, count=1)
                inner = body

        elif btype == "list":
            tag = "ol" if b.get("ordered") else "ul"
            items = b.get("items") if isinstance(b.get("items"), list) else []
            li_parts: list[str] = []
            for idx, it in enumerate(items):
                if isinstance(it, dict):
                    li_inner = self._bilingual_html(f"{bid}#{idx}", str(it.get("zh") or ""), str(it.get("en") or ""), current_file, matched_ids)
                else:
                    li_inner = self._bilingual_html(f"{bid}#{idx}", str(it or ""), "", current_file, matched_ids)
                li_parts.append(f"<li>{li_inner}</li>")
            inner = f"<{tag}>" + "".join(li_parts) + f"</{tag}>"

        elif btype == "math":
            tex = str(b.get("tex") or "").strip()
            tag_html = f'<span class="math-tag">({_esc(b["tag"])})</span>' if b.get("tag") else ""
            inner = f'<div class="math-block">{tag_html}{self._math(tex, display=True)}</div>'

        elif btype == "code":
            code_text = str(b.get("code") or b.get("en") or b.get("zh") or "")
            inner = f"<pre><code>{_esc(code_text)}</code></pre>"

        elif btype == "table":
            inner = self._render_table(b, current_file, matched_ids)

        elif btype == "figure":
            inner = self._render_figure(b, current_file, matched_ids)

        elif btype == "note":
            inner = f'<div class="inline-note"><strong>{_esc(tr("阅读批注（非原文）"))}</strong>{self._block_md(str(b.get("zh") or ""), current_file)}</div>'

        elif btype == "references":
            inner = self._render_references(b, current_file)

        else:
            inner = self._bilingual_html(bid, str(b.get("zh") or ""), str(b.get("en") or ""), current_file, matched_ids, wrap_p=True)

        notes_aside = self._render_notes_aside(bid, current_file, matched_ids) if bid else ""
        return f'<section class="{" ".join(classes)}"{id_attr}>\n{inner}\n{notes_aside}\n</section>'

    def _render_header(self, current_file: str) -> str:
        m = self.meta
        title_zh = str(m.get("title_zh") or "").strip()
        title_en = str(m.get("title_en") or "").strip()
        main_title = title_zh or title_en or tr("论文")
        kicker_parts = [str(m.get(k) or "").strip() for k in ("arxiv", "venue", "date") if m.get(k)]
        by_parts = [str(m.get(k) or "").strip() for k in ("authors", "affiliation") if m.get(k)]

        parts = ['<header class="paper-head" id="b-head">']
        if kicker_parts:
            parts.append(f'<div class="kicker" dir="auto">{_esc(" · ".join(kicker_parts))}</div>')
        title_attrs = f" {self.source_attrs}" if title_en and not title_zh else ""
        parts.append(f"<h1{title_attrs}>{self._inline_md(main_title, current_file)}</h1>")
        if title_zh and title_en and title_zh != title_en:
            parts.append(f'<p class="title-en" {self.source_attrs}>{self._inline_md(title_en, current_file)}</p>')
        if by_parts:
            parts.append(f'<p class="byline" dir="auto">{_esc(" · ".join(by_parts))}</p>')
        parts.append("</header>")

        head_notes = self._render_notes_aside("head", current_file, set())
        if head_notes:
            parts.append(head_notes)
        return "\n".join(parts)

    def _plan_chapters(self) -> tuple[list[tuple[_Chapter, list[dict]]], list[_TocEntry]]:
        """把 blocks 按一级标题拆分为章节，同时建立跨章节链接索引与目录树。"""
        blocks = list(self.blocks)
        if self.references and not any(b.get("type") == "references" for b in blocks):
            blocks.append({"id": "__references", "type": "references", "level": 1, "zh": tr("参考文献"), "en": "References"})

        title_main = _plain_text(self.meta.get("title_zh") or self.meta.get("title_en") or tr("论文"))
        planned: list[tuple[_Chapter, list[dict]]] = []
        current_chap = _Chapter(filename="ch-00.xhtml", manifest_id="ch-00", title=title_main)
        current_blocks: list[dict] = []
        planned.append((current_chap, current_blocks))
        chap_idx = 0

        toc: list[_TocEntry] = [_TocEntry(title=title_main, href="ch-00.xhtml#b-head", level=1)]

        for r in self.references:
            rid = str(r.get("id") or "")
            if not rid:
                continue
            self.ref_index[rid] = rid
            self.ref_index[_normalize_cite_key(rid)] = rid
            if r.get("cite_key"):
                ck = str(r["cite_key"])
                self.ref_index[ck] = rid
                self.ref_index[_normalize_cite_key(ck)] = rid

        for b in blocks:
            btype = str(b.get("type") or "para")
            bid = str(b.get("id") or "")
            is_chapter_break = (
                (btype == "heading" and int(b.get("level") or 1) <= 1)
                or btype == "references"
            )
            if is_chapter_break and (current_blocks or chap_idx > 0):
                chap_idx += 1
                if btype == "references":
                    chap_title = _plain_text(b.get("zh") or b.get("en") or tr("参考文献"))
                else:
                    ht, _ = self._text_for(bid, str(b.get("zh") or ""), str(b.get("en") or ""))
                    num = f"{b['num']} " if b.get("num") else ""
                    chap_title = _plain_text(num + ht) or title_main
                current_chap = _Chapter(filename=f"ch-{chap_idx:02d}.xhtml", manifest_id=f"ch-{chap_idx:02d}", title=chap_title)
                current_blocks = []
                planned.append((current_chap, current_blocks))

            current_blocks.append(b)
            if bid:
                self.block_file[bid] = current_chap.filename
            if btype == "references":
                self.ref_file = current_chap.filename

            # 索引跨引用目标
            if btype == "math" and b.get("tag") and bid:
                self.xindex["eq"][str(b["tag"])] = bid
            elif btype == "table" and b.get("num") and bid:
                self.xindex["tab"][str(b["num"])] = bid
            elif btype == "figure" and b.get("num") and bid:
                self.xindex["fig"][str(b["num"])] = bid
            elif btype == "para" and b.get("num") and b.get("role") in ("listing", "algorithm") and bid:
                self.xindex["lst" if b["role"] == "listing" else "alg"][str(b["num"])] = bid
            elif btype in ("heading", "references") and bid:
                if b.get("num"):
                    self.xindex["sec"][str(b["num"])] = bid
                lvl = 1 if (btype == "references" or int(b.get("level") or 1) <= 1) else 2
                if btype == "references":
                    label = _plain_text(b.get("zh") or b.get("en") or tr("参考文献"))
                else:
                    ht, _ = self._text_for(bid, str(b.get("zh") or ""), str(b.get("en") or ""))
                    num = f"{b['num']} " if b.get("num") else ""
                    label = _plain_text(num + ht) or bid
                entry = _TocEntry(title=label, href=f"{current_chap.filename}#b-{_safe_xml_id(bid, 'b')}", level=lvl)
                if lvl == 1 or not toc:
                    toc.append(entry)
                else:
                    toc[-1].children.append(entry)

        return planned, toc

    def _wrap_xhtml(self, title: str, body_html: str) -> bytes:
        doc = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!DOCTYPE html>\n'
            f'<html xmlns="{_XHTML_NS}" xmlns:epub="{_EPUB_NS}" xml:lang="{_esc(self.book_lang)}" lang="{_esc(self.book_lang)}" dir="{self.direction}">\n'
            "<head>\n"
            '  <meta charset="UTF-8"/>\n'
            f"  <title>{_esc(title)}</title>\n"
            '  <link rel="stylesheet" type="text/css" href="style.css"/>\n'
            "</head>\n"
            "<body>\n"
            f"{body_html}\n"
            "</body>\n"
            "</html>\n"
        )
        return doc.encode("utf-8")

    def _render_nav(self, toc: list[_TocEntry]) -> bytes:
        def _render_list(entries: list[_TocEntry]) -> str:
            if not entries:
                return ""
            items = []
            for e in entries:
                sub = _render_list(e.children)
                items.append(f'<li><a href="{_esc(e.href)}">{_esc(e.title)}</a>{sub}</li>')
            return "<ol>" + "".join(items) + "</ol>"

        nav_title = tr("目录")
        body = (
            f'<nav epub:type="toc" id="toc">\n'
            f"  <h1>{_esc(nav_title)}</h1>\n"
            f"  {_render_list(toc)}\n"
            "</nav>"
        )
        return self._wrap_xhtml(nav_title, body)

    def _render_ncx(self, book_id: str, title: str, toc: list[_TocEntry]) -> bytes:
        play_order = [0]

        def _render_points(entries: list[_TocEntry]) -> str:
            parts = []
            for e in entries:
                play_order[0] += 1
                pid = f"navPoint-{play_order[0]}"
                children = _render_points(e.children)
                parts.append(
                    f'<navPoint id="{pid}" playOrder="{play_order[0]}">'
                    f"<navLabel><text>{_esc(e.title)}</text></navLabel>"
                    f'<content src="{_esc(e.href)}"/>'
                    f"{children}</navPoint>"
                )
            return "".join(parts)

        depth = 2 if any(e.children for e in toc) else 1
        ncx = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">\n'
            "  <head>\n"
            f'    <meta name="dtb:uid" content="{_esc(book_id)}"/>\n'
            f'    <meta name="dtb:depth" content="{depth}"/>\n'
            '    <meta name="dtb:totalPageCount" content="0"/>\n'
            '    <meta name="dtb:maxPageNumber" content="0"/>\n'
            "  </head>\n"
            f"  <docTitle><text>{_esc(title)}</text></docTitle>\n"
            f"  <navMap>{_render_points(toc)}</navMap>\n"
            "</ncx>\n"
        )
        return ncx.encode("utf-8")

    def _render_opf(self, book_id: str, title: str, chapters: list[_Chapter]) -> bytes:
        modified = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        meta_lines = [
            f'    <dc:identifier id="bookid">{_esc(book_id)}</dc:identifier>',
            f"    <dc:title>{_esc(title)}</dc:title>",
            f"    <dc:language>{_esc(self.book_lang)}</dc:language>",
            f'    <meta property="dcterms:modified">{modified}</meta>',
        ]
        authors = str(self.meta.get("authors") or "").strip()
        if authors:
            meta_lines.append(f"    <dc:creator>{_esc(authors)}</dc:creator>")
        date_val = str(self.meta.get("date") or self.meta.get("year") or "").strip()
        if date_val:
            meta_lines.append(f"    <dc:date>{_esc(date_val)}</dc:date>")
        venue = str(self.meta.get("venue") or self.meta.get("arxiv") or "").strip()
        if venue:
            meta_lines.append(f"    <dc:publisher>{_esc(venue)}</dc:publisher>")
        title_en = str(self.meta.get("title_en") or "").strip()
        if title_en and title_en != title:
            meta_lines.append(f"    <dc:description>{_esc(title_en)}</dc:description>")

        manifest_lines = [
            '    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
            '    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
            '    <item id="css" href="style.css" media-type="text/css"/>',
        ]
        for ch in chapters:
            manifest_lines.append(
                f'    <item id="{_esc(ch.manifest_id)}" href="{_esc(ch.filename)}" media-type="application/xhtml+xml"/>'
            )
        for asset in self.assets.values():
            manifest_lines.append(
                f'    <item id="{_esc(asset.manifest_id)}" href="{_esc(asset.href)}" media-type="{_esc(asset.media_type)}"/>'
            )

        spine_lines = [f'    <itemref idref="{_esc(ch.manifest_id)}"/>' for ch in chapters]

        progression = ' page-progression-direction="rtl"' if self.direction == "rtl" else ""
        opf = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">\n'
            '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
            + "\n".join(meta_lines) + "\n"
            "  </metadata>\n"
            "  <manifest>\n"
            + "\n".join(manifest_lines) + "\n"
            "  </manifest>\n"
            f'  <spine toc="ncx"{progression}>\n'
            + "\n".join(spine_lines) + "\n"
            "  </spine>\n"
            "</package>\n"
        )
        return opf.encode("utf-8")

    def build(self, out: Path) -> Path:
        planned, toc = self._plan_chapters()
        chapters: list[_Chapter] = []

        for idx, (chap, chap_blocks) in enumerate(planned):
            if idx == 0:
                chap.body_parts.append(self._render_header(chap.filename))
            for b in chap_blocks:
                chap.body_parts.append(self._render_block(b, chap.filename))
            chapters.append(chap)

        if self.paper_note_body:
            note_title = tr("论文笔记")
            note_chap = _Chapter(
                filename="paper-note.xhtml",
                manifest_id="paper-note",
                title=note_title,
                body_parts=[
                    f'<section class="paper-note-chapter" id="b-paper-note">\n'
                    f"<h2>{_esc(note_title)}</h2>\n"
                    f"{self._block_md(self.paper_note_body, 'paper-note.xhtml')}\n"
                    "</section>"
                ],
            )
            chapters.append(note_chap)
            toc.append(_TocEntry(title=note_title, href="paper-note.xhtml#b-paper-note", level=1))

        title = _plain_text(self.meta.get("title_zh") or self.meta.get("title_en") or tr("论文"))
        book_id = f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, f'easyread:{self.ws.id}')}"

        container_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
            "  <rootfiles>\n"
            '    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>\n'
            "  </rootfiles>\n"
            "</container>\n"
        ).encode("utf-8")

        out.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(out, "w") as zf:
            # EPUB 3.0 规范要求 mimetype 必须是首个条目且不压缩（ZIP_STORED）
            mi = zipfile.ZipInfo("mimetype")
            mi.compress_type = zipfile.ZIP_STORED
            zf.writestr(mi, b"application/epub+zip")

            zf.writestr("META-INF/container.xml", container_xml, compress_type=zipfile.ZIP_DEFLATED)
            zf.writestr("OEBPS/style.css", _STYLE_CSS.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
            zf.writestr("OEBPS/nav.xhtml", self._render_nav(toc), compress_type=zipfile.ZIP_DEFLATED)
            zf.writestr("OEBPS/toc.ncx", self._render_ncx(book_id, title, toc), compress_type=zipfile.ZIP_DEFLATED)
            zf.writestr("OEBPS/content.opf", self._render_opf(book_id, title, chapters), compress_type=zipfile.ZIP_DEFLATED)

            for ch in chapters:
                xhtml = self._wrap_xhtml(ch.title, "\n".join(ch.body_parts))
                zf.writestr(f"OEBPS/{ch.filename}", xhtml, compress_type=zipfile.ZIP_DEFLATED)

            for asset in self.assets.values():
                zf.writestr(f"OEBPS/{asset.href}", asset.data, compress_type=zipfile.ZIP_DEFLATED)

        return out


def _find_quote(haystack: str, quote: str, prefix: str = "", suffix: str = "") -> int:
    """在纯文本中定位划线 quote，必要时用 prefix / suffix 消歧。"""
    if not quote:
        return -1
    positions: list[int] = []
    start = 0
    while True:
        idx = haystack.find(quote, start)
        if idx < 0:
            break
        positions.append(idx)
        start = idx + 1
    if not positions:
        return -1
    if len(positions) == 1 or not (prefix or suffix):
        return positions[0]
    best_pos, best_score = positions[0], -1
    for pos in positions:
        score = 0
        if prefix and haystack[max(0, pos - len(prefix)):pos].endswith(prefix):
            score += len(prefix)
        if suffix and haystack[pos + len(quote):pos + len(quote) + len(suffix)].startswith(suffix):
            score += len(suffix)
        if score > best_score:
            best_pos, best_score = pos, score
    return best_pos


def build_epub(ws: Workspace, out: Path | None = None, lang: str | None = None) -> Path:
    """将工作区中的论文导出为 EPUB 3.0 文件并返回输出路径。"""
    builder = _EpubBuilder(ws, lang=lang)
    stem = re.sub(
        r'[\\/:*?"<>|]',
        "",
        str(builder.meta.get("short_zh") or builder.meta.get("title_zh") or builder.meta.get("title_en") or ws.id),
    ).strip() or ws.id
    target = out or (ws.root / f"{stem}.epub")
    return builder.build(target)
