"""阅读页右侧的“问 AI”：提示词和流式输出（回答一个字一个字流出来）。

- 用哪个模型：chat_models.py（设置里的一张短名单）。
- 对话记录：chat_store.py（每篇论文可以有多个对话）。
- 上下文：论文标题、摘要、读者指着的段落和前后几段、读者引用的几处原文、术语表。
  读者的标记（按颜色分好的划线、笔记、问题）只在问题提到“标红的”“划线”“笔记”时才带上，
  提到具体颜色就只带那种颜色，所以可以问“我标红的那些公式之间有什么联系”。
  所有回答方式都附带已整理正文（超长论文按段节选）；Claude Code / Codex 还可读取本地文件。
"""
from __future__ import annotations

import json
import base64
import io
import re
import threading
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

from . import answer_styles, documents, prompt_text
from .mark_requests import COLOR_NAMES, wants_marks
from ..engines import engines, netcheck, openai_api, usage
from ..engines import chat_tools
from ..app.i18n import tr
from ..app.log import log
from ..translate import langs
from ..translate.prompts import _block_text, _glossary_items
from ..library.store import Workspace

HISTORY = 12  # 带上最近几轮对话
MARKS_BUDGET = 9000  # 标记部分最多带多少字
PAPER_BUDGET = 30000  # 各种问答方式都带上正文，长论文各段取节选，保留后面的结果和结论


# ---------- 提示词 ----------
def _source_text(block: dict) -> str:
    if block.get("type") == "list":
        return "\n".join("- " + (item.get("en") or item.get("zh", "")) for item in block.get("items", []))
    text = block.get("en") or block.get("caption_en") or _block_text(block)
    if block.get("type") == "table":
        rows = block.get("head", []) + block.get("rows", [])
        text += "\n" + "\n".join(" | ".join(str(cell) for cell in row) for row in rows)
    return text


def _context(ws: Workspace, anchor: str | None, quote: str, refs: list[dict] | None = None,
             *, paper: dict | None = None) -> str:
    if paper is None:
        paper = ws.load("paper")
    meta = paper.get("meta") or {}
    labels = prompt_text.for_reply(langs.reply_code(meta))
    blocks = paper.get("blocks", [])
    lines = [labels.paper.format(meta.get("title_zh") or "", meta.get("title_en") or "", meta.get("authors", "")[:200])]
    abstract = next((_block_text(b) for b in blocks if b.get("role") == "abstract"), "")
    if abstract:
        lines.append(labels.abstract + abstract[:1500])
    idx = next((i for i, b in enumerate(blocks) if b.get("id") == anchor), None)
    if idx is not None:
        h = next((b for b in reversed(blocks[:idx + 1]) if b.get("type") == "heading"), None)
        if h:
            lines.append(labels.section + f"{h.get('num', '')} {h.get('zh') or h.get('en', '')}")
        selected = {anchor, *(r.get("anchor") for r in refs or [])}
        near = [b for b in blocks[max(0, idx - 3): idx + 3] if b.get("id") not in selected]
        if near:
            lines.append(labels.near + "\n" + "\n\n".join(f"[{b['id']}] {_block_text(b)[:1200]}" for b in near))
        focus = blocks[idx]
        source, translation = _source_text(focus), _block_text(focus)
        lines.append(labels.focus.format(focus["id"]) + "\n" + source)
        if translation and translation != source:
            lines.append(labels.translation + translation)
    if quote:
        lines.append(labels.selection.format(quote))
    extra = [r for r in (refs or []) if r.get("anchor") != anchor or (r.get("quote") or "") != quote]
    if extra:
        by_id = {b.get("id"): b for b in blocks}
        parts = []
        for r in extra[:12]:
            b = by_id.get(r.get("anchor")) or {}
            q = (r.get("quote") or "").strip()
            prefix = labels.quote.format(q[:800]) + "\n  " + labels.passage if q else ""
            parts.append(f"[{r.get('anchor')}] " + prefix + _source_text(b)[:1200])
        lines.append(labels.refs + "\n" + "\n".join(parts))
    gl = _glossary_items(paper)
    if gl:
        lines.append(labels.glossary + labels.term_separator.join(gl[:80]))
    return "\n\n".join(lines)


def _paper_context(ws: Workspace, paper: dict | None = None) -> str:
    """Keep both ends of each long passage and label incomplete evidence."""
    if paper is None:
        paper = ws.load("paper")
    labels = prompt_text.for_reply(langs.reply_code(paper.get("meta")))
    parts = []
    for b in paper.get("blocks", []):
        text = _source_text(b)
        if text:
            page = labels.page.format(b["page"]) if b.get("page") else ""
            parts.append(f"[{b.get('id', '')}] {page}\n{text}")
    if not parts:
        return labels.empty
    complete = sum(map(len, parts)) + 2 * (len(parts) - 1) <= PAPER_BUDGET
    if not complete:
        limit = max(0, PAPER_BUDGET // len(parts) - 2)
        marker = "\n" + labels.omitted + "\n"
        clipped = []
        for part in parts:
            if len(part) > limit:
                room = max(0, limit - len(marker))
                head = (room + 1) // 2
                tail = room - head
                part = (part[:head] + marker + (part[-tail:] if tail else "")) if room else part[:limit]
            if part:
                clipped.append(part)
        parts = clipped
    label = labels.complete if complete else labels.partial
    total = paper.get("meta", {}).get("page_count")
    done = paper.get("translation", {}).get("done_pages")
    if total and done is not None and len(set(done)) < total:
        label += labels.prepared.format(len(set(done)), total)
    return label + labels.missing + "\n\n" + "\n\n".join(parts)


def _pen_index(note: dict) -> int:
    if not note.get("quote"):
        return 4
    return {"pink": 0, "yellow": 1, "green": 2, "blue": 3}.get(note.get("color"), 1)


def _marks(ws: Workspace, paper: dict, labels, requested: bool, colors: set[str] | None) -> str:
    """Use pen IDs to filter before attaching any quote or note body."""
    notes = [n for n in (ws.load("reader").get("notes") or {}).values() if not n.get("deleted")]
    if not notes:
        return ""
    if not requested:
        counts: dict[str, int] = {}
        for n in notes:
            pen = labels.pens[_pen_index(n)]
            counts[pen] = counts.get(pen, 0) + 1
        return labels.count.format(len(notes), ", ".join(f"{k} {v}" for k, v in counts.items()))
    if colors:
        notes = [n for n in notes if n.get("quote") and COLOR_NAMES.get(n.get("color") or "yellow") in colors]
    if not notes:
        return ""
    blocks = {b.get("id"): b for b in paper.get("blocks", [])}
    order = {k: i for i, k in enumerate(blocks)}
    notes.sort(key=lambda n: (_pen_index(n), order.get(n.get("anchor"), len(order))))
    kinds = {"highlight": labels.highlight, "note": labels.note, "question": labels.question}
    parts = [labels.marks]
    shown: set[str] = set()
    last_pen = None
    used = 0
    for n in notes:
        pen = labels.pens[_pen_index(n)]
        b = blocks.get(n.get("anchor")) or {}
        line = f"- [{n.get('anchor')}] {kinds.get(n.get('kind'), labels.note)}"
        if n.get("quote"):
            line += ": " + n["quote"] + (labels.source if n.get("side") == "en" else "")
        if n.get("body"):
            line += " " + labels.comment + n["body"][:300]
        if b and b.get("id") not in shown:
            shown.add(b["id"])
            line += "\n  " + labels.passage + _block_text(b)[:600]
        if pen != last_pen:
            parts.append(f"【{pen}】")
            last_pen = pen
        parts.append(line[:MARKS_BUDGET - used])
        used += len(line)
        if used > MARKS_BUDGET:
            parts.append(labels.marks_cut)
            break
    return "\n".join(parts)


def prompt(ws: Workspace, messages: list[dict], anchor: str | None, quote: str, engine: str, refs: list[dict] | None = None,
           answer_style: str = answer_styles.DEFAULT, context_scope: str = "paper", evidence: str | None = None,
           custom_prompt: str = "") -> str:
    answer_style = answer_styles.parse(answer_style)
    paper = ws.load("paper")
    meta = paper.get("meta")
    code = langs.reply_code(meta)
    labels = prompt_text.for_reply(code)
    history = messages[-HISTORY:]
    convo = "\n\n".join((labels.reader if m["role"] == "user" else labels.assistant) + ": " + m["content"]
                        for m in history[:-1])
    ask = history[-1]["content"] if history else ""
    if custom_prompt:
        style = labels.custom + "\n" + custom_prompt
    else:
        # Match the template preview for every built-in, even across UI switches.
        style = answer_styles.builtin_prompt(answer_style, meta)
    parts = [labels.intro, style, labels.evidence]
    sources = []
    if evidence is not None:
        # An explicit library scope only gets the retrieved passages. Do not
        # append the current paper or the reader's private annotations.
        sources.append(evidence)
        if anchor or refs or quote:
            sources.append(_context(ws, anchor, quote, refs, paper=paper))
    else:
        if context_scope not in ("paper", "selection"):
            raise ValueError("Invalid paper context scope")
        focused = context_scope == "selection" and (anchor or refs or quote)
        parts.extend([labels.selected if focused else labels.scope, labels.format, labels.links])
        if not focused and engine in engines.CLI_ENGINES:
            parts.append(labels.read)
        sources.append(_context(ws, anchor, quote, refs, paper=paper))
        if not focused:
            sources.append(_paper_context(ws, paper))
        want, colors = wants_marks(ask, code)
        sources.append(_marks(ws, paper, labels, want, colors))
    parts.extend(sources)
    if convo:
        parts.append(labels.previous + "\n" + convo)
    attachments = documents.context(history, language=code)
    parts.append(attachments)
    if not custom_prompt:
        parts.append(prompt_text.number_hint("\n".join([*sources, attachments]), code))
    parts.append(labels.now + ask)
    if not custom_prompt:
        parts.append(labels.once + " " + answer_styles.reply_instruction(code))
    return "\n\n".join(filter(None, parts))



# ---------- 流式输出 ----------
def receive_images(ws: Workspace, images, ecfg: dict) -> list[str]:
    """Validate clipboard images before persisting PNGs under this paper only."""
    if images is None:
        return []
    if not isinstance(images, list) or len(images) > 4:
        raise ValueError(tr("每次最多粘贴 4 张图片"))
    if images and ecfg.get("engine") != "openai" and engines.image_mode(ecfg) == "text":
        raise ValueError(tr("当前模型未启用看图，请选择支持图片的模型"))
    from PIL import Image
    prepared, total = [], 0
    for data in images:
        if not isinstance(data, str) or len(data) > 12 * 1024 * 1024:
            raise ValueError(tr("图片过大，单张最多 8 MB"))
        match = re.fullmatch(r"data:image/(?:png|jpeg|webp);base64,([A-Za-z0-9+/=]+)", data)
        if not match:
            raise ValueError(tr("仅支持 PNG、JPEG 或 WebP 图片"))
        raw = base64.b64decode(match[1], validate=True)
        total += len(raw)
        if len(raw) > 8 * 1024 * 1024 or total > 20 * 1024 * 1024:
            raise ValueError(tr("单张图片最多 8 MB，合计最多 20 MB"))
        try:
            with Image.open(io.BytesIO(raw)) as image:
                if image.format not in ("PNG", "JPEG", "WEBP") or image.width * image.height > 16000000:
                    raise ValueError(tr("图片格式不支持或尺寸过大"))
                image.load()
                out = io.BytesIO()
                image.convert("RGBA" if "A" in image.getbands() else "RGB").save(out, "PNG")
                if out.tell() > 8 * 1024 * 1024 or sum(map(len, prepared)) + out.tell() > 20 * 1024 * 1024:
                    raise ValueError(tr("图片转存后过大，请缩小图片后重新粘贴"))
                prepared.append(out.getvalue())
        except (OSError, Image.DecompressionBombError) as error:
            raise ValueError(tr("图片无法读取，请重新复制后粘贴")) from error
    names = []
    if prepared:
        folder = ws.root / "chat-media"
        folder.mkdir(exist_ok=True)
        if not folder.resolve().is_relative_to(ws.root.resolve()):
            raise ValueError(tr("图片目录无效"))
        for raw in prepared:
            name = "chat-media/" + uuid4().hex + ".png"
            with (ws.root / name).open("xb") as file:
                file.write(raw)
            names.append(name)
    return names


def image_paths(ws: Workspace, messages: list[dict]) -> list[Path]:
    paths = []
    for message in messages[-HISTORY:]:
        for name in message.get("images", []) if isinstance(message.get("images", []), list) else []:
            if isinstance(name, str) and re.fullmatch(r"chat-media/[0-9a-f]{32}\.png", name):
                path = (ws.root / name).resolve()
                if path.is_relative_to(ws.root.resolve()) and path.is_file() and path not in paths:
                    paths.append(path)
    return paths[-4:]


def stream(ecfg: dict, text: str, cwd: Path, cancel: threading.Event, on_model=None, meter=None, images: list[Path] | None = None, *, library_scope=False) -> Iterator[str]:
    """on_model(实际模型名)：Claude Code 开头会报它实际用的模型。meter：传了就记下这次回答的 token 用量。"""
    e = ecfg.get("engine")
    bad = netcheck.problem(ecfg)
    if bad:
        raise engines.EngineError(bad)
    images = images or []
    if images and e == "openai":
        ecfg["openai"]["vision"] = True  # Explicit attachments enable multimodal payloads for this request only.
    if images and engines.image_mode(ecfg) == "text":
        raise engines.EngineError(tr("当前模型未启用看图，请选择支持图片的模型"))
    if images and engines.image_mode(ecfg) == "claude":
        text += "\n\n读者附上的图片，请用读图工具查看这些本地文件：\n" + "\n".join(str(path) for path in images)  # i18n-ok
    try:
        if library_scope and e != "openai":
            ecfg[e]["lean"] = True
            yield engines.run(ecfg, text, cwd, images, cancel, meter)
            return
        if e in engines.CLI_ENGINES:
            text += chat_tools.CODEX_RESEARCH_PROMPT if e == "codex" else chat_tools.RESEARCH_PROMPT
        if e == "claude":
            yield from _stream_claude(ecfg["claude"], text, cwd, cancel, on_model, meter)
        elif e == "openai":
            yield from openai_api.stream(ecfg["openai"], text, cancel, meter, images=images)
        else:  # codex 没有逐字输出，整段给；不拉起用户的 MCP 和用不到的功能（见 codex_lean）
            options = chat_tools.for_chat(ecfg)
            if e in engines.agent_cli.ENGINES and on_model:
                options[e]["_report_model"] = on_model
            yield engines.run(options, text, cwd, images, cancel, meter)
    except engines.EngineError as err:
        raise engines.EngineError(netcheck.explain(ecfg, str(err))) from None


def _stream_claude(c: dict, text: str, cwd: Path, cancel, on_model=None, meter=None) -> Iterator[str]:
    """问答可读取、搜索论文和网页；保持无写入、无命令执行的工具范围。"""
    exe = engines.claude_path(c)
    if not exe:
        raise engines.EngineError(tr("找不到 Claude Code 命令（先装好并登录 Claude Code）"))
    args = [exe, "-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
            "--allowedTools", chat_tools.READ_TOOLS, "--disallowedTools", chat_tools.DENIED_TOOLS,
            "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence"]
    if c.get("model"):
        args += ["--model", c["model"]]
    if c.get("reasoning_effort"):
        args += ["--effort", c["reasoning_effort"]]
    said = []
    try:
        for piece in _stream_once(args + ["--tools", chat_tools.READ_TOOLS], text, cwd, cancel, on_model, meter):
            said.append(piece)
            yield piece
    except engines.EngineError as e:
        if said or not engines.option_unknown(e):
            raise
        log.warning("Claude Code 不认 --tools，照旧调用：%s", str(e)[-300:])
        yield from _stream_once(args, text, cwd, cancel, on_model, meter)


def _stream_once(args: list[str], text: str, cwd: Path, cancel, on_model=None, meter=None) -> Iterator[str]:
    proc = engines._popen(args, cwd)
    proc.stdin.write(text)
    proc.stdin.close()
    done = threading.Event()

    def kill_on_cancel():
        while not done.wait(0.2):
            if cancel.is_set():
                if proc.poll() is None:
                    proc.kill()
                return

    threading.Thread(target=kill_on_cancel, daemon=True).start()
    got = False
    rate = None
    try:
        for line in proc.stdout:
            if cancel.is_set():
                raise engines.Cancelled()
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if ev.get("type") == "system" and ev.get("subtype") == "init" and ev.get("model") and on_model:
                on_model(ev["model"])
            if ev.get("type") == "stream_event":
                d = (ev.get("event") or {}).get("delta") or {}
                if d.get("type") == "text_delta" and d.get("text"):
                    got = True
                    yield d["text"]
            elif ev.get("type") == "rate_limit_event":
                rate = ev
            elif ev.get("type") == "result":
                if meter is not None:
                    meter.add(**usage.from_claude(ev, rate))
                if ev.get("is_error"):
                    raise engines.EngineError(tr("Claude Code 出错：{detail}", detail=str(ev.get("result") or ev.get("subtype"))))
                if not got and ev.get("result"):
                    yield ev["result"]
                return
        err = proc.stderr.read()[-400:]
        if not got:
            raise engines.EngineError(err or tr("Claude Code 没有输出"))
    finally:
        if proc.poll() is None:
            proc.kill()
        done.set()  # 让 kill_on_cancel 线程退出
