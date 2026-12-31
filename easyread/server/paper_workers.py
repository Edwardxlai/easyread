"""Bound paper concurrency and resolve each worker's saved page plan.

Each paper still uses its own segment concurrency. This is not a global cap
on model requests. The worker count is fixed at server startup.
"""
from __future__ import annotations

from ..app import config
from ..app.i18n import tr
from ..library.store import Workspace, now_iso
from ..translate import progress, translate, translation_plan


def worker_count(cfg: dict) -> int:
    value = cfg.get("paper_concurrency", config.DEFAULTS["paper_concurrency"])
    if type(value) is not int:
        return config.DEFAULTS["paper_concurrency"]
    return max(1, min(4, value))


def _completed(tl: dict, read: bool) -> set[int]:
    done = set(tl.get("done_pages", []))
    if not read:
        done.difference_update(tl.get("en_pages", []))
    return done


def clear_agent_plan(job: dict) -> None:
    job.pop("agent_plan", None)
    job.pop("agent_settings_revision", None)
    job.pop("agent_plan_invalidated", None)


def agent_settings_changed(job: dict, cfg: dict | None = None) -> bool:
    if job.get("agent_plan") is not True:
        return False
    try:
        current = translation_plan.settings_revision(config.load() if cfg is None else cfg, job.get("target"))
    except ValueError:
        return True
    return job.get("agent_settings_revision") != current


def invalidate_agent_plan(job: dict, tracker: progress.Tracker | None = None) -> str:
    message = tr("无法核实原选页计划的翻译设置，任务已停止。请核对已译页和用量，重新预检并确认选页计划。")
    job.update(state="error", agent_plan_invalidated=True, message=message, updated=now_iso())
    if tracker is None:
        progress.transition_non_running(job, "error")
    else:
        job["translation_progress"] = tracker.finish("error")
    return message


def reset_page_plan(ws: Workspace, job: dict, agent_plan: bool, sentence_pages) -> None:
    job.pop("retranslate_revisions", None)
    if agent_plan:
        job["agent_plan"] = True
        job.pop("agent_plan_invalidated", None)
        job.pop("sentence_pages", None)
        return
    clear_agent_plan(job)
    job["sentence_pages"] = list(sentence_pages)
    # Only manual requests may retranslate a completed page at its original revision.
    if job["pages"] is not None and not job["cap_check"]:
        tl = (ws.load("paper") or {}).get("translation", {})
        done = _completed(tl, job["read"])
        revisions = tl.get("page_revisions", {})
        job["retranslate_revisions"] = {str(n): revisions.get(str(n), 0) for n in job["pages"] if n in done}


def work_pages(ws: Workspace, job: dict, paper: dict) -> tuple[list[int], list[int], bool]:
    """Return remaining pages, saved boundaries to repair and whether the page cap applies."""
    all_pages = [p["n"] for p in paper["meta"]["pages"]]
    tl = paper.get("translation", {})
    skip = _completed(tl, bool(job.get("read")))
    planned = job.get("pages") is not None
    agent_plan = job.get("agent_plan") is True
    if agent_plan:
        frozen = job.get("pages")
        if (not isinstance(frozen, list) or not frozen or any(type(n) is not int or n < 1 for n in frozen)
                or frozen != sorted(set(frozen)) or not set(frozen).issubset(all_pages)):
            raise ValueError(tr("论文选择无效"))
    wanted = job["pages"] if planned else translate.scope_pages(ws, job.get("scope")) or all_pages
    baseline = job.get("retranslate_revisions")
    if agent_plan:
        pages = [n for n in wanted if n not in skip]
    elif planned and baseline is not None:
        revisions = tl.get("page_revisions", {})
        pages = [n for n in wanted if n not in skip or
                 (str(n) in baseline and baseline[str(n)] == revisions.get(str(n), 0))]
    else:
        # Legacy queued explicit requests may not have started yet.
        pages = wanted if planned and not job.get("cap_check") else [n for n in wanted if n not in skip]
    pending = set(tl.get("boundary_pending", []))
    sentence_only = set() if agent_plan else set(job.get("sentence_pages", []))
    pages = [n for n in pages if n not in sentence_only]
    scope = set(wanted)
    repair = sorted(n for n in pending if n in sentence_only or
                    (n in scope or n - 1 in scope) and n not in pages and n - 1 not in pages)
    check_cap = agent_plan or job.get("cap_check") or (not planned and (job.get("scope") or "all") in ("all", "body"))
    return pages, repair, check_cap
