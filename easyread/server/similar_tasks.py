"""Durable searches. A single worker scans each library in batches while readers navigate."""
from concurrent.futures import CancelledError, ThreadPoolExecutor
from threading import Event, RLock
from uuid import uuid4

from ..app import config
from ..app.i18n import tr
from ..app.log import log
from ..chat import chat_models, similar_papers
from ..chat.category_suggestions import category_name
from ..library.store import now_iso, read_json, write_json_atomic


def _folder_choices(body):
    names = body.get("folders")
    if not isinstance(names, list):
        return []
    return list(dict.fromkeys(name for value in names if (name := category_name(value))))[:100]


class SimilarTasks:
    def __init__(self, lib):
        self.lib = lib
        self.folder = lib.root / ".similar-papers"
        self.lock = RLock()
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="similar-papers")
        self.tasks = {}
        self.cancels = {}
        for path in self.folder.glob("*.json"):
            try:
                task = read_json(path)
                if (not isinstance(task, dict) or task.get("id") != path.stem or
                        not {"focus", "state", "matches", "note", "at"} <= task.keys()):
                    raise ValueError("Invalid search record")
            except (ValueError, OSError):
                log.exception("Could not load similar paper search %s", path.name)
                continue
            if task["state"] in ("queued", "running"):
                task.update(state="error", error=tr("查找已中断，可以继续"))
            self.tasks[task["id"]] = task

    def _save(self, task, **changes):
        record = {**task, **changes}
        self.folder.mkdir(exist_ok=True)
        write_json_atomic(self.folder / (record["id"] + ".json"), record)
        self.tasks[record["id"]] = record
        return record

    def listing(self):
        with self.lock:
            return [{k: v for k, v in t.items() if k not in ("scan", "folders")} for t in
                    sorted(self.tasks.values(), key=lambda t: t["at"], reverse=True) if t["state"] != "filed"]

    def busy(self):
        with self.lock:
            return any(t["state"] in ("running", "queued") for t in self.tasks.values())

    def start(self, body):
        focus, note = body.get("focus"), body.get("note", "")
        if not isinstance(focus, str) or not isinstance(note, str) or len(note) > 2000:
            raise ValueError(tr("论文选择无效"))
        ws = self.lib.ws(focus)
        if ws is None or (ws.load("item") or {}).get("ai_indexed") is False:
            raise ValueError(tr("这篇论文已不在 AI 目录中"))
        note = note.strip()
        with self.lock:
            for task in self.tasks.values():
                if (task["focus"], task["note"]) == (focus, note) and task["state"] in ("queued", "running"):
                    return {"id": task["id"]}
            retry = body.get("retry")
            if retry:
                if not isinstance(retry, str):
                    raise ValueError(tr("论文选择无效"))
                task = self.tasks.get(retry)
                if not task or (task["focus"], task["note"], task["state"]) != (focus, note, "error"):
                    raise ValueError(tr("这条建议已处理，请刷新"))
            else:
                task = dict(id=uuid4().hex, focus=focus, note=note, at=now_iso(), done=0, matches=[], scan=None,
                            folders=_folder_choices(body))
            task = self._save(task, state="queued", error="")
            cancel = self.cancels[task["id"]] = Event()
            self.worker.submit(self._run, task, cancel)
            return {"id": task["id"]}

    def delete(self, body):
        key = body.get("id")
        if not isinstance(key, str) or not key:
            raise ValueError(tr("论文选择无效"))
        with self.lock:
            if key in self.tasks:
                (self.folder / (key + ".json")).unlink(missing_ok=True)
                if cancel := self.cancels.pop(key, None):
                    cancel.set()
                del self.tasks[key]
        return {"ok": True}

    def _run(self, task, cancel):
        def checkpoint(**changes):
            nonlocal task
            with self.lock:
                if cancel.is_set():
                    raise CancelledError
                task = self._save(task, **changes)

        try:
            if cancel.is_set():
                return
            scan = task["scan"]
            if scan is None:
                scan = [ws.id for ws in self.lib.all() if ws.id != task["focus"]]
            checkpoint(state="running", scan=scan, total=len(scan))
            cfg, _ = chat_models.engine_cfg(config.load(), None)
            for offset in range(task["done"], max(1, len(scan)), 24):
                seed = similar_papers.catalog_card(self.lib, task["focus"])
                if not seed:
                    raise ValueError(tr("这篇论文已不在 AI 目录中"))
                batch = scan[offset:offset + 24]
                cards = {pid: card for pid in batch if (card := similar_papers.catalog_card(self.lib, pid))}
                if cancel.is_set():
                    return
                suggested = task.get("suggested_folder", "")
                if cards or not suggested:
                    matches, name = similar_papers.find_matches(cfg, seed, task["note"], cards, cancel,
                                                               task.get("folders", []), suggest=not suggested)
                else:
                    matches, name = [], ""
                checkpoint(done=offset + len(batch), matches=task["matches"] + matches, suggested_folder=suggested or name)
            checkpoint(state="ready", scan=None)
        except CancelledError:
            return
        except Exception as exc:
            with self.lock:
                if not cancel.is_set():
                    log.exception("Similar paper search failed")
                    self._save(task, state="error", error=str(exc)[:500])
        finally:
            with self.lock:
                if self.cancels.get(task["id"]) is cancel:
                    del self.cancels[task["id"]]

    def recommend(self, body):
        if not isinstance(body.get("id"), str):
            raise ValueError(tr("论文选择无效"))
        with self.lock:
            task = self.tasks.get(body.get("id"))
            if not task or task["state"] != "ready":
                raise ValueError(tr("这条建议已处理，请刷新"))
            if task.get("suggested_folder"):
                return {"folder": task["suggested_folder"]}
        seed = similar_papers.catalog_card(self.lib, task["focus"])
        if not seed:
            raise ValueError(tr("这篇论文已不在 AI 目录中"))
        cards = {pid: card for pid in task["matches"][:12] if (card := similar_papers.catalog_card(self.lib, pid))}
        cfg, _ = chat_models.engine_cfg(config.load(), None)
        _, name = similar_papers.find_matches(cfg, seed, task["note"], cards, folders=_folder_choices(body), suggest=True)
        if not name:
            raise ValueError(tr("模型没有返回可用的分类建议"))
        with self.lock:
            latest = self.tasks.get(task["id"])
            if latest and latest["state"] == "ready":
                self._save(latest, suggested_folder=name)
        return {"folder": name}

    def file(self, body, folder_watch=None):
        key, name, picked = body.get("id"), category_name(body.get("folder")), body.get("papers")
        if not name or not isinstance(key, str) or not isinstance(picked, list):
            raise ValueError(tr("分类名称无效"))
        with self.lock:
            task = self.tasks.get(key)
            if not task or task["state"] not in ("ready", "filing", "filed"):
                raise ValueError(tr("这条建议已处理，请刷新"))
            if any(not isinstance(pid, str) or pid not in task["matches"] for pid in picked):
                raise ValueError(tr("论文选择无效"))
            members = list(dict.fromkeys([task["focus"], *picked]))
            if task["state"] == "ready":
                task = self._save(task, state="filing", folder=name, members=members)
            elif (task["folder"], task["members"]) != (name, members):
                raise ValueError(tr("这条建议已处理，请刷新"))
            if task["state"] == "filed":
                return {"ok": True}
            # Serialize filing and deletion, including retries after a partial write.
            for pid in members:
                ws = self.lib.ws(pid)
                if ws is not None:
                    before = set((ws.load("item") or {}).get("tags") or [])
                    ws.patch_item({"add_category": name})
                    if name not in before and folder_watch is not None:
                        folder_watch.maybe_translate_joined(ws, {name})
            self._save(task, state="filed")
        return {"ok": True}
