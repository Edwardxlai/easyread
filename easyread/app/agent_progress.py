"""Read-only validation and whitelist projection for optional translation progress."""
from __future__ import annotations

import math
import time

from . import agent_projection as view
from .agent_protocol import Failure
from ..library.store import DataReadError, file_version
from ..translate.progress import (
    BATCH_PHASES,
    LIFECYCLE_PHASES,
    RUNNING_PHASES,
    SCHEMA_VERSION,
    SNAPSHOT_KEYS,
    parse_utc_iso,
)

REQUIRED_KEYS = frozenset({"v", "seq", "phase", "active_pages", "batches", "waiting_for_model"})
BATCH_KEYS = frozenset({"pages", "phase", "waiting_for_model"})
GLOBAL_EMPTY_PAGE_PHASES = frozenset({"preparing", "translating", "repairing", "checking_terms", "finalizing"})


def _valid_page_list(value, paper_pages: set[int], *, non_empty: bool = False) -> list[int] | None:
    if not isinstance(value, list) or (non_empty and not value):
        return None
    seen = set()
    for item in value:
        if type(item) is not int or item <= 0 or item in seen or item not in paper_pages:
            return None
        seen.add(item)
    return sorted(seen)


def _valid_optional_int(value) -> tuple[bool, int | None]:
    if value is None:
        return True, None
    if type(value) is int and value >= 0:
        return True, value
    return False, None


def _valid_optional_timestamp(value) -> tuple[bool, float | None]:
    if value is None:
        return True, None
    ts = parse_utc_iso(value)
    return (ts is not None), ts


def _project(paper: dict, job: dict, warnings: list[dict], *, now: float) -> dict | None:
    if not job or job.get("type") != "translate":
        return None
    if "translation_progress" not in job:
        return None

    def unavailable():
        warnings.append({"code": "PROGRESS_UNAVAILABLE"})
        return None

    raw = job["translation_progress"]
    if not isinstance(raw, dict) or not (REQUIRED_KEYS <= raw.keys() <= SNAPSHOT_KEYS):
        return unavailable()
    if type(raw["v"]) is not int or raw["v"] != SCHEMA_VERSION:
        return unavailable()
    if type(raw["seq"]) is not int or raw["seq"] < 0:
        return unavailable()
    run_id = raw.get("run_id")
    if run_id is not None:
        if not isinstance(run_id, str) or not run_id.strip():
            return unavailable()
        try:
            run_id.encode("utf-8")
        except UnicodeError:
            return unavailable()

    raw_phase = raw["phase"]
    if not isinstance(raw_phase, str) or raw_phase not in (*LIFECYCLE_PHASES, *RUNNING_PHASES):
        return unavailable()

    raw_waiting = raw["waiting_for_model"]
    if raw_waiting is not None and type(raw_waiting) is not bool:
        return unavailable()

    ok_started, started_ts = _valid_optional_timestamp(raw.get("started_at"))
    ok_last, last_progress_ts = _valid_optional_timestamp(raw.get("last_progress_at"))
    ok_elapsed, frozen_elapsed = _valid_optional_int(raw.get("elapsed_seconds"))
    ok_since, frozen_since = _valid_optional_int(raw.get("seconds_since_progress"))
    if not (ok_started and ok_last and ok_elapsed and ok_since):
        return unavailable()

    tr_info = view.translation_info(paper)
    paper_pages = set(tr_info["pages"])
    if paper_pages:
        total_pages = len(paper_pages)
        translated_pages = len((set(tr_info["done_pages"]) - set(tr_info["en_pages"])) & paper_pages)
    else:
        total_pages = None
        translated_pages = None

    active_pages = _valid_page_list(raw["active_pages"], paper_pages)
    if active_pages is None:
        return unavailable()

    raw_batches = raw["batches"]
    if not isinstance(raw_batches, list):
        return unavailable()
    batches = []
    for entry in raw_batches:
        if not isinstance(entry, dict) or entry.keys() != BATCH_KEYS:
            return unavailable()
        b_pages = _valid_page_list(entry["pages"], paper_pages, non_empty=True)
        b_phase = entry["phase"]
        b_waiting = entry["waiting_for_model"]
        if b_pages is None or not isinstance(b_phase, str) or b_phase not in BATCH_PHASES or type(b_waiting) is not bool:
            return unavailable()
        batches.append({"pages": b_pages, "phase": b_phase, "waiting_for_model": b_waiting})
    batches.sort(key=lambda b: (b["pages"][0], tuple(b["pages"])))

    job_state = job["state"]
    if job_state in LIFECYCLE_PHASES:
        if job_state == "queued" or raw_phase != job_state:
            elapsed_seconds = None
            seconds_since_progress = None
        else:
            elapsed_seconds = frozen_elapsed
            seconds_since_progress = frozen_since
            if elapsed_seconds is None:
                seconds_since_progress = None
            elif seconds_since_progress is not None and seconds_since_progress > elapsed_seconds:
                elapsed_seconds = None
                seconds_since_progress = None
        return {
            "phase": job_state,
            "total_pages": total_pages,
            "translated_pages": translated_pages,
            "active_pages": [],
            "active_batches": 0,
            "batches": [],
            "waiting_for_model": False,
            "elapsed_seconds": elapsed_seconds,
            "seconds_since_progress": seconds_since_progress,
        }

    # job_state == "running"
    if raw_phase not in RUNNING_PHASES:
        return unavailable()
    if batches:
        if raw_phase not in BATCH_PHASES:
            return unavailable()
        union_pages = sorted({p for b in batches for p in b["pages"]})
        if active_pages != union_pages:
            return unavailable()
        if any(b["waiting_for_model"] for b in batches) and raw_waiting is not True:
            return unavailable()
        phase = "translating" if any(b["phase"] == "translating" for b in batches) else "repairing"
        waiting_for_model = True if any(b["waiting_for_model"] for b in batches) else raw_waiting
    else:
        if raw_phase in GLOBAL_EMPTY_PAGE_PHASES and active_pages:
            return unavailable()
        phase = raw_phase
        waiting_for_model = raw_waiting

    if started_ts is None or not math.isfinite(now) or now < started_ts:
        elapsed_seconds = None
        seconds_since_progress = None
    elif last_progress_ts is not None:
        if last_progress_ts < started_ts or now < last_progress_ts:
            elapsed_seconds = None
            seconds_since_progress = None
        else:
            elapsed_seconds = int(now - started_ts)
            seconds_since_progress = int(now - last_progress_ts)
    else:
        elapsed_seconds = int(now - started_ts)
        seconds_since_progress = elapsed_seconds

    return {
        "phase": phase,
        "total_pages": total_pages,
        "translated_pages": translated_pages,
        "active_pages": active_pages,
        "active_batches": len(batches),
        "batches": batches,
        "waiting_for_model": waiting_for_model,
        "elapsed_seconds": elapsed_seconds,
        "seconds_since_progress": seconds_since_progress,
    }


def status_with_progress(ws, summary, warnings) -> dict:
    job_path = ws.root / "job.json"
    for attempt in range(2):
        before = (file_version(ws.paper_path), file_version(job_path))
        try:
            paper = view.paper_for(ws)
            job = view.obj(ws.load("job"))
            attempt_warnings: list[dict] = []
            result = view.status(ws, paper, summary, job=job)
            result["progress"] = _project(paper, job, attempt_warnings, now=time.time())
        except (DataReadError, view.Unsupported):
            if attempt == 0 and before != (file_version(ws.paper_path), file_version(job_path)):
                continue
            raise
        after = (file_version(ws.paper_path), file_version(job_path))
        if before == after:
            warnings.extend(attempt_warnings)
            return result
    raise Failure("INTERNAL", retryable=True)
