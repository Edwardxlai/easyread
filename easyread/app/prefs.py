"""界面偏好（字号、版心、主题、快捷键……）存在数据目录的 prefs.json。

以前放在浏览器 localStorage 里，换个浏览器或清一下缓存就没了；现在以这份文件为准，浏览器里只留一份缓存。
"""
from __future__ import annotations

import hashlib
import json
import threading

from . import config
from ..library.store import VersionConflict, read_json, write_json_atomic

lock = threading.RLock()
SIDE_FIELDS = ("cats", "hidden", "pinned", "collapsed", "expanded")

ALLOWED = {"reader", "keys", "ui", "library", "import"}  # ui：功能开关 features、快捷键总开关 keys_on


def path():
    # 测试用的临时文献库各自带一份，不碰真实偏好
    return config.library_dir() / ".prefs.json" if config.temp_library() else config.HOME / "prefs.json"


def load() -> dict:
    data = read_json(path(), {}, strict=True)
    if not isinstance(data, dict) or not isinstance(data.get("library", {}), dict):
        raise ValueError("Invalid preferences")
    return data


def save(patch: dict, *, web=False) -> dict:
    with lock:
        data = load()
        if web and "library" in patch:
            check_library_revision(patch, data)
            side = patch["library"]
            if not isinstance(side, dict) or not (side.keys() <= set(SIDE_FIELDS)):
                raise ValueError("Invalid sidebar preferences")
            for key in SIDE_FIELDS:
                values = side.get(key, [])
                if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
                    raise ValueError("Invalid sidebar preferences")
        for k, v in (patch or {}).items():
            if k in ALLOWED and isinstance(v, dict):
                data[k] = {**(data.get(k) or {}), **v}
        write_json_atomic(path(), data)
        return data


def library_state(data: dict) -> dict:
    library = data.get("library", {})
    side = {k: library.get(k, []) for k in (*SIDE_FIELDS, "category_moves")}
    revision = hashlib.sha256(json.dumps(side, sort_keys=True).encode()).hexdigest()
    # Tag writes depend on category paths and moves, independently of each window's sidebar layout.
    paths = [side["cats"], side["category_moves"]]
    category_revision = hashlib.sha256(json.dumps(paths, sort_keys=True).encode()).hexdigest()
    return {"library": side, "library_revision": revision, "category_revision": category_revision}


def web_prefs(data: dict) -> dict:
    state = library_state(data)
    return {**data, "library_revision": state["library_revision"], "category_revision": state["category_revision"]}


def check_library_revision(body: dict, data: dict, *, tags: bool = False) -> None:
    state = library_state(data)
    if tags and "if_category_revision" in body:
        if body["if_category_revision"] != state["category_revision"]:
            raise VersionConflict()
        if "if_library_revision" not in body:
            return
    if body.get("if_library_revision") != state["library_revision"]:
        raise VersionConflict()


def save_web(patch: dict) -> dict:
    if not isinstance(patch, dict):
        raise ValueError("Invalid preferences")
    return web_prefs(save(patch, web=True))
