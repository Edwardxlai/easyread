"""Import new PDFs from explicitly selected folders into ordinary library categories."""
from __future__ import annotations

import os
import re
import threading
from pathlib import Path

from ..app import config
from ..app.i18n import tr
from ..app.log import log
from ..library.library import sha256_bytes
from ..library.paperdata import translation_state
from ..library.store import read_json, write_json_atomic
from . import folder_files
from .runner import cat_path

INTERVAL = 3


def _project_category(category: str | None, root: Path, source: Path) -> str | None:
    if not category:
        return None
    if "/" in category:
        return category
    rel = source.parent.relative_to(root).parts
    return cat_path(category, rel[0]) if rel else category


def _project_subcategories(category: str | None, folders: list[str]) -> list[str]:
    if not category or "/" in category:
        return []
    return list(dict.fromkeys(
        cat_path(category, Path(f).parts[0])
        for f in folders if f and Path(f).parts
    ))


class FolderWatch:
    def __init__(self, app):
        self.app = app
        library = os.path.normcase(str(app.lib.root.resolve()))
        self.path = config.HOME / "folder-watch" / (sha256_bytes(os.fsencode(library)) + ".json")
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.previous = {}
        self.project_scans = {}
        self.thread = None
        self.roots = None

    def _roots(self):
        if self.roots is None:
            self.roots = read_json(self.path, {}) or {}
        return self.roots

    def _save(self, roots):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        write_json_atomic(self.path, roots)
        self.roots = roots

    def projects(self):
        with self.lock:
            out = []
            for key, entry in self._roots().items():
                if "project" not in entry:
                    continue
                raw_path = entry.get("path") or ""
                out.append({
                    "id": entry["project"],
                    "path": raw_path,
                    "name": (Path(raw_path).name or raw_path) if raw_path else (entry.get("category") or ""),
                    "workspace": entry.get("workspace"),
                    "category": entry.get("category"),
                    "subcategories": list(entry.get("subcategories") or []),
                    "auto_translate": entry.get("auto_translate", False),
                    "papers": sorted(set(entry.get("members", {}).values())),
                    "scan": self.project_scans.get(key, {"state": "scanning"}) if raw_path else {"state": "ready"},
                })
            return out

    def should_auto_translate(self, categories) -> bool:
        cats = set()
        for c in (categories or []):
            if isinstance(c, str) and c.strip():
                clean = c.strip()
                cats.add(clean)
                if "/" in clean:
                    cats.add(clean.split("/", 1)[0])
        if not cats:
            return False
        with self.lock:
            return any(
                entry.get("category") in cats and entry.get("auto_translate", False)
                for entry in self._roots().values()
            )

    def maybe_translate_joined(self, ws, categories) -> bool:
        if not self.should_auto_translate(categories) or config.load().get("engine") == "none":
            return False
        paper = ws.load("paper") or {}
        job = ws.load("job") or {}
        if translation_state(paper, job) != "queued":
            return False
        scope = "all" if (paper.get("meta") or {}).get("source_type") == "web" else None
        self.app.jobs.enqueue(ws, translate_after=True, scope=scope)
        return True

    def apply_import_category(self, ws, category: str) -> bool:
        cat = str(category or "").strip()[:120]
        if not cat:
            return False
        before = set((ws.load("item") or {}).get("tags") or [])
        ws.patch_item({"add_category": cat})
        return cat not in before

    def configure_project(self, path, enabled, workspace=None, auto_translate=None, category=None):
        if workspace is not None and (not isinstance(workspace, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", workspace)):
            raise ValueError("Invalid workspace id")
        if auto_translate is not None and type(auto_translate) is not bool:
            raise ValueError("auto_translate must be a boolean")
        if category is not None and (not isinstance(category, str) or not category.strip() or workspace):
            raise ValueError("Invalid category")
        raw_path = str(path or "").strip()
        if category and (not enabled or not raw_path):
            if enabled and not raw_path and auto_translate is None:
                raise ValueError(tr("找不到这个文件夹：{path}", path=path))
            key = "project:category:" + category
            ident = sha256_bytes(os.fsencode(key))[:24]
            with self.lock:
                roots = self._roots().copy()
                old = roots.get(key)
                if old:
                    ident = old["project"]
                keep_auto = auto_translate if auto_translate is not None else False
                self.previous.pop(key, None)
                self.project_scans.pop(key, None)
                if keep_auto:
                    roots[key] = {"project": ident, "path": "", "category": category, "auto_translate": True,
                                  "done": {}, "members": {}, "link": False, "keep_filename": False}
                else:
                    roots.pop(key, None)
                if roots != self._roots():
                    self._save(roots)
            return ident
        root = Path(path).expanduser()
        if not root.is_absolute():
            raise ValueError(tr("找不到这个文件夹：{path}", path=path))
        root = root.resolve()
        library = self.app.lib.root.resolve()
        key = "project:workspace:" + workspace if workspace else "project:" + os.path.normcase(str(root))
        if category:
            key = "project:category:" + category
        ident = sha256_bytes(os.fsencode(key))[:24]
        with self.lock:
            roots = self._roots().copy()
            old = roots.get(key)
            if old:
                ident = old["project"]
            same = old is not None and bool(old.get("path")) and Path(old["path"]) == root
            if enabled:
                if not root.is_dir() and not (same and auto_translate is False):
                    raise ValueError(tr("找不到这个文件夹：{path}", path=path))
                if root.is_relative_to(library) or library.is_relative_to(root):
                    raise ValueError(tr("项目文件夹与文献库目录不能互相包含"))
                entry = dict(old) if same else {"project": ident, "path": str(root), "done": {}, "members": {},
                                                "link": False, "keep_filename": False}
                if workspace:
                    entry["workspace"] = workspace
                if category:
                    entry["category"] = category
                    if root.is_dir():
                        entry["subcategories"] = _project_subcategories(category, folder_files.first_level_dirs(root))
                if auto_translate is not None and auto_translate != entry.get("auto_translate", False):
                    entry["auto_translate"] = auto_translate
                    # Snapshot the files already present when the user turns the switch on.
                    entry["translate_baseline"] = folder_files.walk(root)[1] if auto_translate and root.is_dir() else {}
                if entry != old:
                    roots[key] = entry
                    self._save(roots)
                    if not same:
                        self.previous.pop(key, None)
                        self.project_scans.pop(key, None)
            elif same:
                roots.pop(key)
                self.previous.pop(key, None)
                self.project_scans.pop(key, None)
                self._save(roots)
        return ident

    def move_categories(self, source, target):
        if not isinstance(source, str) or not source or not (target is None or isinstance(target, str) and target):
            raise ValueError("Invalid category")
        with self.lock:
            roots = self._roots().copy()
            changed = {}
            for key, entry in self._roots().items():
                name = entry.get("category", "")
                if not (name == source or name.startswith(source + "/")):
                    continue
                roots.pop(key)
                if target:
                    new_name = target if name == source else target + name[len(source):]
                    updated = {**entry, "category": new_name}
                    if "/" in new_name:
                        updated.pop("subcategories", None)
                    elif entry.get("subcategories"):
                        updated["subcategories"] = [
                            new_name + sc[len(name):] if sc.startswith(name + "/") else sc
                            for sc in entry["subcategories"]
                        ]
                    changed["project:category:" + new_name] = updated
            if roots != self._roots():
                if changed.keys() & roots.keys():
                    raise ValueError(tr("已经有叫“{name}”的分类", name=target))
                removed = self._roots().keys() - roots.keys()
                self._save({**roots, **changed})
                for key in removed:
                    self.previous.pop(key, None)
                    self.project_scans.pop(key, None)

    def options(self, path):
        with self.lock:
            watch = self._roots().get(os.path.normcase(str(Path(path).resolve())))
            return {k: watch[k] for k in ("link", "keep_filename")} if watch else None

    def configure(self, path, enabled, link, keep_filename):
        root = Path(path).expanduser()
        if not root.is_absolute():
            raise ValueError(tr("找不到这个文件夹：{path}", path=path))
        root = root.resolve()
        key = os.path.normcase(str(root))
        with self.lock:
            roots = self._roots().copy()
            if enabled:
                if not root.is_dir():
                    raise ValueError(tr("找不到这个文件夹：{path}", path=path))
                excluded = [self.app.lib.root.resolve(), *(Path(k) for k in roots if k != key and not k.startswith("project:"))]
                if any(root.is_relative_to(p) or p.is_relative_to(root) for p in excluded):
                    raise ValueError(tr("请选择与文献库及其他自动导入目录互不包含的文件夹"))
                roots[key] = {**roots.get(key, {"done": {}}), "path": str(root),
                              "link": link, "keep_filename": keep_filename}
            else:
                roots.pop(key, None)
                self.previous.pop(key, None)
            self._save(roots)

    def start(self):
        self.thread = threading.Thread(target=self._loop, name="folder-watch", daemon=True)
        self.thread.start()

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=3)

    def _loop(self):
        while not self.stop.is_set():
            try:
                with self.lock:
                    keys = list(self._roots())
                for key in keys:
                    if self.stop.is_set():
                        break
                    try:
                        self.app.location.begin()
                        try:
                            self._scan(key)
                        finally:
                            self.app.location.end()
                    except (FileNotFoundError, PermissionError):
                        continue  # Offline drives can return at the same location.
                    except (OSError, ValueError):
                        log.debug("Cannot scan watched folder %s", key, exc_info=True)
            except Exception:
                log.exception("Could not read automatic import state")
            self.stop.wait(INTERVAL)

    def _scan(self, key):
        with self.lock:
            watch = self._roots().get(key)
        if not watch or not watch.get("path"):
            return
        root = Path(watch["path"])
        try:
            folders, found = folder_files.walk(root)
        except (OSError, ValueError) as exc:
            with self.lock:
                if "project" in watch and self._roots().get(key) is watch:
                    self.project_scans[key] = {"state": "error", "message": str(exc)}
            raise
        with self.lock:
            if self._roots().get(key) is not watch:
                return
            previous = self.previous.get(key, {})
            self.previous[key] = found
            done = {p: stamp for p, stamp in watch["done"].items() if p in found}
        project = "project" in watch
        subcats = _project_subcategories(watch.get("category"), folders) if project else []
        members = {name: pid for name, pid in watch.get("members", {}).items() if name in found}
        baseline = {name: stamp for name, stamp in watch.get("translate_baseline", {}).items() if name in found}
        scan = {"state": "ready"}
        for name, stamp in found.items():
            if self.stop.is_set():
                break
            if done.get(name) == stamp:
                continue
            if previous.get(name) != stamp:
                if scan["state"] != "error":
                    scan = {"state": "scanning"}
                continue
            with self.lock:
                if self._roots().get(key) is not watch:
                    return
                try:
                    source = folder_files.checked_path(root, root / name)
                    data = folder_files.read_stable(source, stamp)
                    translate = watch.get("auto_translate", False) and baseline.get(name) != stamp
                    pid, settled = self._import(root, source, data, watch, translate)
                    if project:
                        members[name] = pid
                    if not settled:
                        if scan["state"] != "error":
                            scan = {"state": "scanning"}
                        continue
                except (OSError, ValueError) as exc:
                    if scan["state"] != "error":
                        scan = {"state": "error", "message": f"{name} — {exc}"}
                    continue  # Incomplete or inaccessible PDFs are retried.
                done[name] = stamp
        with self.lock:
            if self._roots().get(key) is not watch:
                return
            if project:
                self.project_scans[key] = scan
            if done != watch["done"] or (project and (members != watch["members"] or baseline != watch.get("translate_baseline", {}) or subcats != watch.get("subcategories", []))):
                updated = {**watch, "done": done}
                if project:
                    updated["members"] = members
                    updated["translate_baseline"] = baseline
                    updated["subcategories"] = subcats
                self._save({**self._roots(), key: updated})

    def _import(self, root, source, data, watch, translate=False):
        lib = self.app.lib
        if watch["link"]:
            ws, _ = lib.import_pdf_path(source, link=True, keep_filename=watch["keep_filename"])
        else:
            ws, _ = lib.create_from_pdf(data, source.name, keep_filename=watch["keep_filename"])
        category = watch.get("category")
        if "project" not in watch:
            category = cat_path(root.name or str(root.anchor).rstrip("/\\\\:"), *source.parent.relative_to(root).parts)
        else:
            category = _project_category(category, root, source)
        if category:

            def add_category(item):
                item["tags"] = list(dict.fromkeys([*(item.get("tags") or []), category]))
                return item

            ws.update("item", add_category)
        paper = ws.load("paper") or {}
        job = ws.load("job") or {}
        if translate:
            state = translation_state(paper, job)
            if state == "busy" and job.get("state") != "confirm":
                return ws.id, False
            if state == "queued":
                self.app.jobs.enqueue(ws, translate_after=True)
        elif not paper.get("meta", {}).get("pages") and job.get("state") not in ("queued", "running", "confirm"):
            self.app.jobs.enqueue(ws, translate_after=False)
        return ws.id, True
