"""Per-run structured progress tracker and job.json snapshot helpers for background PDF translation."""
from __future__ import annotations

import math
import threading
import time
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from uuid import uuid4

from ..app.log import log
from ..library.store import DataReadError, Workspace

SCHEMA_VERSION = 1
LIFECYCLE_PHASES = ("queued", "confirm", "done", "partial", "error", "cancelled")
RUNNING_PHASES = (
    "preparing",
    "translating",
    "repairing",
    "checking_boundaries",
    "checking_terms",
    "translating_figures",
    "finalizing",
    "unknown",
)
BATCH_PHASES = ("translating", "repairing")
SNAPSHOT_KEYS = frozenset({
    "v",
    "run_id",
    "seq",
    "phase",
    "active_pages",
    "batches",
    "waiting_for_model",
    "started_at",
    "last_progress_at",
    "elapsed_seconds",
    "seconds_since_progress",
})


class _SkipProgressWrite(Exception):
    """Abort Workspace.update without rewriting job.json."""


def utc_iso(ts: float) -> str | None:
    if type(ts) is bool or not isinstance(ts, (int, float)) or not math.isfinite(ts) or ts < 0:
        return None
    try:
        return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="milliseconds")
    except (OSError, OverflowError, ValueError):
        return None


def parse_utc_iso(value) -> float | None:
    if not isinstance(value, str) or not value:
        return None
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    ts = dt.timestamp()
    return ts if math.isfinite(ts) and ts >= 0 else None


def _clean_pages(pages) -> list[int]:
    return sorted({p for p in (pages or ()) if type(p) is int and p > 0})


def _paper_pages(paper: dict | None) -> set[int]:
    if not isinstance(paper, dict):
        return set()
    meta = paper.get("meta")
    if not isinstance(meta, dict):
        return set()
    pages = meta.get("pages")
    if not isinstance(pages, list):
        return set()
    return {p.get("n") for p in pages if isinstance(p, dict) and type(p.get("n")) is int and p.get("n") > 0}


def _elapsed_int(start: float | None, now: float) -> int | None:
    if start is None or type(start) is bool or type(now) is bool:
        return None
    if not (isinstance(start, (int, float)) and isinstance(now, (int, float))):
        return None
    if not (math.isfinite(start) and math.isfinite(now)) or now < start:
        return None
    return int(now - start)


def _copy_snapshot(snap: dict) -> dict:
    return {
        **snap,
        "active_pages": list(snap["active_pages"]),
        "batches": [{"pages": list(b["pages"]), "phase": b["phase"], "waiting_for_model": b["waiting_for_model"]}
                    for b in snap["batches"]],
    }


def _semantic_key(snap: dict) -> tuple:
    return (
        snap.get("phase"),
        tuple(snap.get("active_pages") or ()),
        tuple((tuple(b.get("pages") or ()), b.get("phase"), b.get("waiting_for_model"))
              for b in (snap.get("batches") or ())),
        snap.get("waiting_for_model"),
        snap.get("started_at"),
        snap.get("last_progress_at"),
        snap.get("elapsed_seconds"),
        snap.get("seconds_since_progress"),
    )


def queued_snapshot() -> dict:
    return {
        "v": SCHEMA_VERSION,
        "run_id": None,
        "seq": 0,
        "phase": "queued",
        "active_pages": [],
        "batches": [],
        "waiting_for_model": False,
        "started_at": None,
        "last_progress_at": None,
        "elapsed_seconds": None,
        "seconds_since_progress": None,
    }


def is_pdf_paper(ws: Workspace) -> bool:
    try:
        paper = ws.load("paper") or {}
    except (DataReadError, OSError):
        return False
    return isinstance(paper, dict) and (paper.get("meta") or {}).get("source_type", "pdf") == "pdf"


def clear_progress(job: dict) -> None:
    job.pop("translation_progress", None)


def reset_for_queue(job: dict, is_pdf: bool) -> None:
    job.pop("translation_progress", None)
    if job.get("type") == "translate" and is_pdf:
        job["translation_progress"] = queued_snapshot()


def _valid_frozen_int(value) -> int | None:
    return value if type(value) is int and value >= 0 else None


def transition_non_running(job: dict, new_state: str) -> None:
    if job.get("type") != "translate":
        job.pop("translation_progress", None)
        return
    tp = job.get("translation_progress")
    if not isinstance(tp, dict) or type(tp.get("v")) is not int or tp["v"] != SCHEMA_VERSION:
        return
    seq = tp.get("seq")
    next_seq = seq + 1 if type(seq) is int and seq >= 0 else 1
    prev_phase = tp.get("phase")
    if new_state == "done" and prev_phase == "confirm":
        elapsed = _valid_frozen_int(tp.get("elapsed_seconds"))
        since = _valid_frozen_int(tp.get("seconds_since_progress"))
        if elapsed is None or (since is not None and since > elapsed):
            elapsed = since = None
        job["translation_progress"] = {
            "v": SCHEMA_VERSION,
            "run_id": tp.get("run_id") if isinstance(tp.get("run_id"), str) and tp.get("run_id") else None,
            "seq": next_seq,
            "phase": "done",
            "active_pages": [],
            "batches": [],
            "waiting_for_model": False,
            "started_at": tp.get("started_at") if parse_utc_iso(tp.get("started_at")) is not None else None,
            "last_progress_at": tp.get("last_progress_at") if parse_utc_iso(tp.get("last_progress_at")) is not None else None,
            "elapsed_seconds": elapsed,
            "seconds_since_progress": since,
        }
        return
    job["translation_progress"] = {
        "v": SCHEMA_VERSION,
        "run_id": None if new_state == "cancelled" and prev_phase == "queued" else (
            tp.get("run_id") if isinstance(tp.get("run_id"), str) and tp.get("run_id") else None),
        "seq": next_seq,
        "phase": new_state,
        "active_pages": [],
        "batches": [],
        "waiting_for_model": False,
        "started_at": None,
        "last_progress_at": None,
        "elapsed_seconds": None,
        "seconds_since_progress": None,
    }


def of(meter) -> Tracker | None:
    tracker = getattr(meter, "progress", None)
    return tracker if isinstance(tracker, Tracker) else None


def phase_scope(meter, phase: str, active_pages=(), *, restore: str = "finalizing"):
    tracker = of(meter)
    return tracker.phase_scope(phase, active_pages, restore=restore) if tracker is not None else nullcontext()


def batch_phase(meter, phase: str):
    tracker = of(meter)
    return tracker.current_batch_phase(phase) if tracker is not None else nullcontext()


def unobserved_call(meter):
    tracker = of(meter)
    return tracker.unobserved_call() if tracker is not None else nullcontext()


def record(meter) -> None:
    tracker = of(meter)
    if tracker is not None:
        tracker.record_progress()


class Tracker:
    """Thread-safe per-run translation progress state for one workspace."""

    def __init__(self, ws: Workspace, *, wall=None, monotonic=None, on_publish=None):
        self.ws = ws
        self._wall = wall
        self._monotonic = monotonic
        self._on_publish = on_publish
        self._lock = threading.Lock()
        self._local = threading.local()
        self.run_id = uuid4().hex
        self._seq = 0
        self._flushed_seq = 0
        self._closed = False
        self._started_mono: float | None = None
        self._started_at: str | None = None
        self._last_progress_mono: float | None = None
        self._last_progress_at: str | None = None
        self._base_phase = "preparing"
        self._base_pages: list[int] = []
        self._batches: dict[int, dict] = {}
        self._next_batch_id = 0
        self._in_flight = 0
        self._unobserved = 0
        self._last_key: tuple | None = None
        self._last_snapshot: dict | None = None
        self._valid_pages: set[int] = set()
        self.refresh_pages()

    def refresh_pages(self, paper: dict | None = None) -> None:
        if paper is None:
            try:
                paper = self.ws.load("paper")
            except (DataReadError, OSError):
                paper = None
        pages = _paper_pages(paper)
        with self._lock:
            self._valid_pages = pages

    def _filter_pages_locked(self, pages) -> list[int]:
        clean = _clean_pages(pages)
        return [p for p in clean if p in self._valid_pages]

    def _now_wall(self) -> float:
        return self._wall() if self._wall is not None else time.time()

    def _now_mono(self) -> float:
        return self._monotonic() if self._monotonic is not None else time.monotonic()

    def _build_locked(self) -> tuple[dict | None, bool]:
        ordered = sorted(self._batches.values(), key=lambda b: (b["pages"][0], tuple(b["pages"])))
        batches = [
            {"pages": list(b["pages"]), "phase": b["phase"], "waiting_for_model": b["in_flight"] > 0}
            for b in ordered
        ]
        if batches:
            phase = "translating" if any(b["phase"] == "translating" for b in batches) else "repairing"
            active_pages = sorted({p for b in batches for p in b["pages"]})
        else:
            phase = self._base_phase
            active_pages = list(self._base_pages)
        if self._in_flight > 0:
            waiting = True
        elif self._unobserved > 0:
            waiting = None
        else:
            waiting = False
        snap = {
            "v": SCHEMA_VERSION,
            "run_id": self.run_id,
            "seq": self._seq + 1,
            "phase": phase,
            "active_pages": active_pages,
            "batches": batches,
            "waiting_for_model": waiting,
            "started_at": self._started_at,
            "last_progress_at": self._last_progress_at,
            "elapsed_seconds": None,
            "seconds_since_progress": None,
        }
        key = _semantic_key(snap)
        if key == self._last_key and self._last_snapshot is not None:
            return None, False
        self._seq += 1
        snap["seq"] = self._seq
        self._last_key = key
        self._last_snapshot = snap
        return _copy_snapshot(snap), True

    def start(self) -> dict:
        with self._lock:
            self._closed = False
            self._started_mono = self._now_mono()
            self._started_at = utc_iso(self._now_wall())
            self._base_phase = "preparing"
            self._base_pages = []
            snap, _ = self._build_locked()
            self._flushed_seq = snap["seq"]
            return snap

    def finish(self, state: str) -> dict:
        if state not in ("confirm", "done", "partial", "error", "cancelled"):
            raise ValueError(f"Unsupported finish state: {state}")
        with self._lock:
            self._closed = True
            now_mono = self._now_mono()
            elapsed = _elapsed_int(self._started_mono, now_mono)
            progress_base = self._last_progress_mono if self._last_progress_mono is not None else self._started_mono
            since = _elapsed_int(progress_base, now_mono)
            if elapsed is None:
                since = None
            elif since is not None and since > elapsed:
                since = elapsed
            self._batches.clear()
            self._base_pages = []
            self._in_flight = 0
            self._unobserved = 0
            self._seq += 1
            snap = {
                "v": SCHEMA_VERSION,
                "run_id": self.run_id,
                "seq": self._seq,
                "phase": state,
                "active_pages": [],
                "batches": [],
                "waiting_for_model": False,
                "started_at": self._started_at,
                "last_progress_at": self._last_progress_at,
                "elapsed_seconds": elapsed,
                "seconds_since_progress": since,
            }
            self._last_key = _semantic_key(snap)
            self._last_snapshot = snap
            self._flushed_seq = snap["seq"]
            return _copy_snapshot(snap)

    def close(self) -> None:
        with self._lock:
            self._closed = True

    def merge_into(self, job: dict) -> None:
        with self._lock:
            if self._closed or self._last_snapshot is None:
                return
            snap = _copy_snapshot(self._last_snapshot)
        if job.get("type") != "translate" or job.get("state") != "running":
            return
        cur = job.get("translation_progress")
        if not isinstance(cur, dict) or cur.get("run_id") != self.run_id:
            return
        cur_seq = cur.get("seq")
        if type(cur_seq) is not int or snap["seq"] <= cur_seq:
            return
        job["translation_progress"] = snap
        with self._lock:
            if snap["seq"] > self._flushed_seq:
                self._flushed_seq = snap["seq"]

    def _publish(self, snap: dict | None) -> None:
        if snap is None:
            return
        if self._on_publish is not None:
            try:
                self._on_publish(snap)
            except Exception:  # noqa: BLE001
                log.debug("Optional translation progress callback skipped for %s", self.ws.id, exc_info=True)
            return
        try:
            if not self.ws.root.exists():
                return

            def apply(job):
                if job.get("type") != "translate" or job.get("state") != "running":
                    raise _SkipProgressWrite()
                cur = job.get("translation_progress")
                if not isinstance(cur, dict) or cur.get("run_id") != self.run_id:
                    raise _SkipProgressWrite()
                cur_seq = cur.get("seq")
                if type(cur_seq) is not int or snap["seq"] <= cur_seq:
                    raise _SkipProgressWrite()
                if _semantic_key(cur) == _semantic_key(snap):
                    raise _SkipProgressWrite()
                job["translation_progress"] = snap

            self.ws.update("job", apply)
            with self._lock:
                if snap["seq"] > self._flushed_seq:
                    self._flushed_seq = snap["seq"]
        except _SkipProgressWrite:
            return
        except Exception:  # noqa: BLE001
            log.debug("Optional translation progress write skipped for %s", self.ws.id, exc_info=True)

    def flush(self) -> None:
        with self._lock:
            if self._closed or self._last_snapshot is None or self._last_snapshot["seq"] <= self._flushed_seq:
                return
            snap = _copy_snapshot(self._last_snapshot)
        self._publish(snap)

    def set_phase(self, phase: str, active_pages=(), *, publish: bool = True) -> None:
        if phase not in RUNNING_PHASES:
            return
        with self._lock:
            if self._closed:
                return
            self._base_phase = phase
            self._base_pages = self._filter_pages_locked(active_pages)
            snap, changed = self._build_locked()
        if publish and changed:
            self._publish(snap)

    @contextmanager
    def phase_scope(self, phase: str, active_pages=(), *, restore: str = "finalizing"):
        self.set_phase(phase, active_pages)
        try:
            yield
        finally:
            self.set_phase(restore, ())

    @contextmanager
    def batch(self, pages, phase: str = "translating", *, publish: bool = True):
        if phase not in BATCH_PHASES:
            yield None
            return
        snap, changed = None, False
        with self._lock:
            clean = self._filter_pages_locked(pages)
            if self._closed or not clean:
                handle = None
            else:
                handle = self._next_batch_id
                self._next_batch_id += 1
                self._batches[handle] = {"pages": clean, "phase": phase, "in_flight": 0}
                snap, changed = self._build_locked()
        if handle is None:
            yield None
            return
        prev = getattr(self._local, "batch_id", None)
        self._local.batch_id = handle
        if publish and changed:
            self._publish(snap)
        exited_with_error = False
        try:
            yield handle
        except BaseException:
            exited_with_error = True
            raise
        finally:
            self._local.batch_id = prev
            exit_snap, exit_changed = None, False
            with self._lock:
                if handle in self._batches:
                    removed = self._batches.pop(handle)
                    if removed["in_flight"]:
                        self._in_flight = max(0, self._in_flight - removed["in_flight"])
                    if not self._closed:
                        exit_snap, exit_changed = self._build_locked()
            if (publish or exited_with_error) and exit_changed:
                self._publish(exit_snap)

    def update_batch(self, handle, *, pages=None, phase: str | None = None, publish: bool = True) -> None:
        if handle is None:
            return
        with self._lock:
            if self._closed or handle not in self._batches:
                return
            entry = self._batches[handle]
            if pages is not None:
                clean = self._filter_pages_locked(pages)
                if clean:
                    entry["pages"] = clean
                else:
                    removed = self._batches.pop(handle)
                    if removed["in_flight"]:
                        self._in_flight = max(0, self._in_flight - removed["in_flight"])
            if phase is not None and phase in BATCH_PHASES and handle in self._batches:
                entry["phase"] = phase
            snap, changed = self._build_locked()
        if publish and changed:
            self._publish(snap)

    @contextmanager
    def current_batch_phase(self, phase: str):
        if phase not in BATCH_PHASES:
            yield
            return
        bid = getattr(self._local, "batch_id", None)
        prev_phase = None
        snap, changed = None, False
        with self._lock:
            if not self._closed and bid is not None and bid in self._batches:
                prev_phase = self._batches[bid]["phase"]
                self._batches[bid]["phase"] = phase
                snap, changed = self._build_locked()
        if changed:
            self._publish(snap)
        try:
            yield
        finally:
            exit_snap, exit_changed = None, False
            with self._lock:
                if prev_phase is not None and not self._closed and bid in self._batches:
                    self._batches[bid]["phase"] = prev_phase
                    exit_snap, exit_changed = self._build_locked()
            if exit_changed:
                self._publish(exit_snap)

    @contextmanager
    def model_wait(self):
        bid = getattr(self._local, "batch_id", None)
        counted = False
        tracked_bid = None
        snap, changed = None, False
        with self._lock:
            if not self._closed:
                counted = True
                self._in_flight += 1
                if bid is not None and bid in self._batches:
                    tracked_bid = bid
                    self._batches[tracked_bid]["in_flight"] += 1
                snap, changed = self._build_locked()
        if changed:
            self._publish(snap)
        try:
            yield
        finally:
            if counted:
                exit_snap, exit_changed = None, False
                with self._lock:
                    self._in_flight = max(0, self._in_flight - 1)
                    if tracked_bid is not None and tracked_bid in self._batches:
                        self._batches[tracked_bid]["in_flight"] = max(0, self._batches[tracked_bid]["in_flight"] - 1)
                    if not self._closed:
                        exit_snap, exit_changed = self._build_locked()
                if exit_changed:
                    self._publish(exit_snap)

    @contextmanager
    def unobserved_call(self):
        counted = False
        snap, changed = None, False
        with self._lock:
            if not self._closed:
                counted = True
                self._unobserved += 1
                snap, changed = self._build_locked()
        if changed:
            self._publish(snap)
        try:
            yield
        finally:
            if counted:
                exit_snap, exit_changed = None, False
                with self._lock:
                    self._unobserved = max(0, self._unobserved - 1)
                    if not self._closed:
                        exit_snap, exit_changed = self._build_locked()
                if exit_changed:
                    self._publish(exit_snap)

    def record_progress(self, *, publish: bool = True) -> None:
        snap, changed = None, False
        with self._lock:
            if self._closed:
                return
            self._last_progress_mono = self._now_mono()
            self._last_progress_at = utc_iso(self._now_wall())
            snap, changed = self._build_locked()
        if publish and changed:
            self._publish(snap)
