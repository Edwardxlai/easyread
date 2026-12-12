"""检查新版本：问 GitHub 最新的 Release，比当前版本新就告诉页面（文献库顶栏显示“有新版本”）。

一天最多问一次，结果记在数据目录的 update.json；没网、GitHub 连不上就当没有新版本，不报错。
帮助里关掉“自动检查新版本”后，只有点“检查更新”时才联网。
"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.request
from http.client import HTTPException

from .. import __version__
from . import config
from ..server import http
from .log import log
from ..library.store import read_json, write_json_atomic

REPO = "Edwardxlai/easyread"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES = f"https://github.com/{REPO}/releases"
EVERY = 24 * 3600   # 成功问到后多久再问
RETRY = 3 * 3600    # 没问到（没网）多久后再试
_lock = threading.Lock()


def _path():
    return config.HOME / "update.json"


def parse(v: str) -> tuple[int, ...]:
    """'v1.2.10' → (1, 2, 10)；认不出的部分当 0。"""
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:3]) or (0,)


def newer(latest: str, current: str = __version__) -> bool:
    return parse(latest) > parse(current)


def _fetch() -> dict:
    headers = {"User-Agent": f"EasyRead/{__version__}"}
    req = urllib.request.Request(API, headers={**headers, "Accept": "application/vnd.github+json"})
    try:
        with http.urlopen(req, timeout=8) as r:
            rel = json.loads(r.read())
        if not isinstance(rel, dict) or not isinstance(rel.get("tag_name"), str) or not rel["tag_name"]:
            raise ValueError("missing release tag")
    except (OSError, HTTPException, ValueError) as exc:
        # GitHub API 限流或不可达时，官网仍可能可用。只认本仓库正式版的跳转地址，不解析网页。
        log.info("版本接口查询失败，改查发布页：%s", exc)
        req = urllib.request.Request(f"{RELEASES}/latest", headers=headers, method="HEAD")
        with http.urlopen(req, timeout=5) as r:
            url = r.geturl()
        match = re.fullmatch(re.escape(RELEASES) + r"/tag/v([0-9]+\.[0-9]+\.[0-9]+)", url)
        if not match:
            raise ValueError("unexpected release URL")
        return {"latest": match[1], "url": url, "notes": "", "published": ""}
    return {"latest": rel["tag_name"].lstrip("v"), "url": rel.get("html_url") or f"{RELEASES}/latest",
            "notes": (rel.get("body") or "")[:6000], "published": rel.get("published_at") or ""}


def check(force: bool = False) -> dict:
    """{"current", "latest", "newer", "url", "notes", "published", "enabled", "failed"}。force：手动点“检查更新”，关掉自动检查也照样问。

    failed：最近一次去问 GitHub 没问到（记在缓存里，没到重试时间也一直算失败）。latest 仍是上次问到的版本，页面不能据此说“已经是最新版”。
    """
    out = {"current": __version__, "latest": "", "newer": False, "enabled": bool(config.load().get("check_updates", True)), "failed": False}
    if not out["enabled"] and not force:
        return out
    with _lock:  # 两个页面同时打开只问一次
        cache = read_json(_path(), {}) or {}
        age = time.time() - cache.get("checked", 0)
        if force or age > (EVERY if cache.get("latest") and not cache.get("failed") else RETRY):  # 上次没问到：按没网的间隔再试
            try:
                cache = {**_fetch(), "checked": time.time()}
            except Exception as e:  # noqa: BLE001  没网、限流、GitHub 改了格式：都当没有新版本
                log.info("检查新版本没成功：%s", e)
                cache = {**cache, "checked": time.time(), "failed": True}
            try:
                write_json_atomic(_path(), cache)
            except OSError:
                pass
    out["failed"] = bool(cache.get("failed"))
    if cache.get("latest"):
        out.update(latest=cache["latest"], url=cache.get("url", ""), notes=cache.get("notes", ""),
                   published=cache.get("published", ""), newer=newer(cache["latest"]))
    return out
