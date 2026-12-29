"""整篇翻译入口：继续确认中的任务、重试失败页、给已整理的原文补译文。"""
from __future__ import annotations

from ..app.i18n import tr
from ..library import paperdata
from . import translate, instructions


def _confirm_agent_plan(jobs, ws, last: dict, body: dict) -> dict:
    # Confirmation may narrow the frozen pages, never turn them into a manual retranslation.
    if body.get("failed") or body.get("boundaries") or body.get("en"):
        raise ValueError(tr("论文选择无效"))
    pages = last.get("pages") or []
    if body.get("pages") is not None:
        selected = set(paperdata.parse_pages(body["pages"]))
        pages = [n for n in pages if n in selected]
    scope = body.get("scope") or "all"
    if scope != "all":
        if not isinstance(scope, str) or not scope.startswith(("range:", "first:")):
            raise ValueError(tr("论文选择无效"))
        selected = set(translate.scope_pages(ws, scope) or [])
        pages = [n for n in pages if n in selected]
    jobs.enqueue(ws, pages=pages, scope=scope, cap_check=True, target=last.get("target"),
                 confirmed=body.get("confirmed") is True, confirm_job=last)
    return {"ok": True}


def enqueue(jobs, ws, body: dict) -> dict:
    last = ws.load("job") or {}
    pending = last.get("state") == "confirm"
    if "confirm_updated" in body and (not pending or body["confirm_updated"] != last.get("updated")):
        raise ValueError(tr("论文选择无效"))
    if pending and last.get("agent_plan") is True:
        return _confirm_agent_plan(jobs, ws, last, body)
    extra = instructions.validate(body.get("translation_extra", last.get("translation_extra", "")
                                            if pending or body.get("failed") or body.get("boundaries") else ""))
    explicit = body.get("pages") is not None
    pages = paperdata.parse_pages(body["pages"]) if explicit else None
    cap_check = False
    scope = body.get("scope") or (last.get("scope") if pending else None)
    read = bool(last.get("read")) if pending else bool(body.get("read"))
    model = (last.get("model") or "") if pending else str(body.get("model") or "")
    target = (last.get("target") or "") if pending else ""
    if pending and not explicit:
        # 确认的是等待时已算好的页，不能因为后来又整理了原文而扩大范围。
        pages = last.get("pages")
        cap_check = last.get("cap_check") is True
        if pages is not None and body.get("scope") and scope != last.get("scope"):
            selected = translate.scope_pages(ws, scope)
            if selected is not None:
                pages = [n for n in pages if n in selected]
                cap_check = False  # 用户已选择更小的明确范围。
    sentence_pages = []
    if body.get("boundaries"):
        pages = sentence_pages = sorted((ws.load("paper").get("translation") or {}).get("boundary_pending", []))
        read, model, target = bool(last.get("read")), last.get("model") or "", last.get("target") or ""
    elif body.get("failed"):
        pages = sorted(int(k) for k in (last.get("failed") or {}))
        sentence_pages = last.get("boundary_failed") or []
        read, model, target = bool(last.get("read")), last.get("model") or "", last.get("target") or ""
    elif body.get("en"):
        read = False
        if not explicit and not pending:
            pages = sorted(set((ws.load("paper").get("translation") or {}).get("en_pages", [])))
            cap_check = True  # 系统生成的页计划仍需确认；用户亲自填 pages 才豁免。
    jobs.enqueue(ws, pages=pages, translate_after=True, scope=scope, read=read, model=model,
                 confirmed=body.get("confirmed") is True, target=target, cap_check=cap_check, translation_extra=extra,
                 **({"confirm_job": last} if "confirm_updated" in body else {}),
                 **({"sentence_pages": sentence_pages} if sentence_pages else {}))
    return {"ok": True}
