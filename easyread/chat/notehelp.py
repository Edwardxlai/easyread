"""论文笔记的 AI 帮手：点评、帮我改、起草稿。

和“问 AI”对话分开：结果直接流回笔记面板，不进对话记录；由读者决定要不要替换或追加到笔记里。
输出格式和对话一样：一行一个 JSON，{"t": 片段} … 最后 {"done": true} 或 {"error": …}。
"""
from __future__ import annotations

import json
import threading

from ..translate import langs
from . import answer_styles, chat, chat_models, prompt_text
from ..app import config
from ..app import languages
from ..engines import engines
from ..app.i18n import tr
from ..app.log import log
from ..translate.prompts import _block_text
from ..library.store import Workspace

PAPER_BUDGET = 14000  # 不能自己读文件的引擎：随提示词附上的译文字数上限

ASK = {
    "review": ("请点评这份笔记：哪些理解是准确的；哪些地方和论文不符或理解有误（说清论文实际怎么说、在哪一节）；"  # i18n-ok 提示词
               "漏掉了哪些重要内容；还可以往哪想。直接、具体，分条写，不要客套，不要重写整份笔记。"),  # i18n-ok
    "revise": ("请帮读者修改这份笔记：保留他的观点、结构和口吻，修正和论文不符的地方，补上明显漏掉的要点，把表达理顺。"  # i18n-ok
               "只输出修改后的完整笔记（Markdown，公式写 $TeX$），不要解释改了什么。"),  # i18n-ok
    "draft": ("读者还没写笔记。请帮他起一个读书笔记草稿，留出他自己思考的空间：核心问题、方法要点、主要结论、"  # i18n-ok
              "局限或疑问（这一项只列问题，不替他下结论）。用 Markdown，简洁，公式写 $TeX$。只输出笔记本身。"),  # i18n-ok
}


_EN = {
    "review": "Review the reader's note. List accurate interpretations, errors with section references, important omissions "
              "and open questions. Be specific. Do not rewrite the whole note.",
    "revise": "Check every factual statement and number in the note against the reference. Replace conflicting "
              "claims in place with the reported facts. Preserve the reader's opinions, tone, structure and Markdown. "
              "Use $TeX$ for math. Keep roughly the same length. Return only the corrected note. "
              "Omit calculations, surrounding paragraphs, explanations and outer code fences.",
    "draft": "Draft a brief reading note covering the central question, method, findings and limitations. Present "
             "limitations as questions for the reader to consider. Return only Markdown with $TeX$ math.",
}
_AR = {
    "review": "راجع ملاحظة القارئ. اذكر في نقاط ما فهمه بدقة وما يحتاج إلى تصحيح مع ذكر القسم المعني، "
              "وما أغفله من مسائل مهمة وما يمكن بحثه لاحقًا. لا تعِد كتابة الملاحظة كلها.",
    "revise": "أنت مدقّق للملاحظات. صحّح أخطاء الملاحظة بمقارنتها بالنص المرجعي. عند التعارض اعتمد على المصدر، حتى في الأرقام. "
              "حافظ على أفكار القارئ والأسلوب والطول وتنسيق Markdown والمعادلات بصيغة $TeX$. "
              "أعد الملاحظة المصححة فقط بالعربية دون مقدمة أو شرح.",
    "draft": "اكتب مسودة موجزة لملاحظة قراءة تتناول السؤال الأساسي والمنهج والنتائج. اعرض القيود في صورة أسئلة ليفكر فيها القارئ. "
             "أخرج الملاحظة وحدها بصيغة Markdown والمعادلات بصيغة $TeX$.",
}


def _paper_text(ws: Workspace, omitted="……（后面的内容略）", *, original=False) -> str:  # i18n-ok
    out, used = [], 0
    for b in ws.load("paper").get("blocks", []):
        if b.get("type") == "references":
            break
        t = chat._source_text(b) if original else _block_text(b)
        if b.get("type") == "heading" and t:
            t = "\n## " + t
        if not t:
            continue
        if used + len(t) > PAPER_BUDGET:
            # A local model may have returned an entire page as one block.
            out.append(t[:max(0, PAPER_BUDGET - used)])
            out.append(omitted)
            break
        out.append(t)
        used += len(t)
    return "\n".join(out)


def prompt(ws: Workspace, mode: str, note: str, engine: str) -> str:
    meta = ws.load("paper").get("meta", {})
    title = meta.get("title_zh") or meta.get("title_en") or ""
    code = langs.reply_code(meta)
    if code != "zh":
        ar = code == "ar"
        task = (_AR if ar else _EN)[mode]
        if mode == "revise":
            title = meta.get("title_en") or title
        if engine == "claude":
            source = ("للتأكد من النص، اقرأ blocks في ملف paper.json الحالي باستخدام Read."
                      if ar else "To verify a passage, use Read on the blocks in the current paper.json.")
        else:
            source = ("مقتطفات من البحث:\n" if ar else "Research paper excerpts:\n") + _paper_text(
                ws, "… [حُذف الباقي]" if ar else "… [remainder omitted]", original=mode == "revise")
        book = "البحث" if ar else "Paper"
        sections = [f"{book}: {title}\n{source}"]
        # Give small local models a distinct reference and a final editable
        # span. The output cue keeps the source out of the replacement note.
        if mode == "revise":
            native, english, _ = languages.LANGUAGES[code]
            language = native if native == english else f"{native} ({english})"
            label = "الملاحظة المطلوب تصحيحها:" if ar else "Note to revise:"
            cue = "الملاحظة بعد التصحيح:" if ar else f"Revised note in {language}:"
            if equivalents := prompt_text.number_hint(source, code):
                sections.append(equivalents)
            sections.extend([task, label + "\n" + note, cue])
            return "\n\n".join(sections)
        label = "ملاحظة القارئ" if ar else "Reader's note"
        if note.strip():
            sections.append(f"{label}:\n<<<\n{note}\n>>>")
        sections.append(task)
        sections.append(answer_styles.reply_instruction(code))
        return "\n\n".join(sections)
    paper = ("论文全文在当前目录的 paper.json 里（blocks 里是译文和原文），需要核对时用 Read 工具去读。"  # i18n-ok 提示词
             if engine == "claude" else "论文译文（节选）：\n" + _paper_text(ws))  # i18n-ok
    return (f"你在帮读者整理读论文《{title}》的笔记。用{langs.reply_lang(meta)}。{ASK[mode]}\n\n{paper}\n\n"  # i18n-ok
            + (f"读者的笔记：\n<<<\n{note}\n>>>" if note.strip() else ""))  # i18n-ok


def handle(handler, ws: Workspace, body: dict) -> None:
    """server.py 里 POST /api/p/<id>/notehelp 调这里；handler 是那次请求的 BaseHTTPRequestHandler。"""
    mode = body.get("mode")
    note = str(body.get("note") or "")[:20000]
    if mode not in ASK:
        raise ValueError(tr("mode 只能是 review / revise / draft"))
    if mode != "draft" and not note.strip():
        raise ValueError(tr("笔记还是空的"))
    ecfg, m = chat_models.engine_cfg(config.load(), body.get("model"))
    text = prompt(ws, mode, note, ecfg["engine"])
    handler.send_response(200)
    handler.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Connection", "close")
    handler.end_headers()
    handler.close_connection = True
    cancel = threading.Event()

    def send(obj):
        handler.wfile.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
        handler.wfile.flush()
    try:
        send({"model": chat_models.label(m)})
        for piece in chat.stream(ecfg, text, ws.root, cancel):
            send({"t": piece})
        send({"done": True})
    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
        cancel.set()  # 读者点了停止或关了页面
    except engines.Cancelled:
        pass
    except Exception as e:  # noqa: BLE001
        log.exception("笔记帮手出错 %s", ws.id)
        try:
            send({"error": str(e)[:500]})
        except OSError:
            pass
