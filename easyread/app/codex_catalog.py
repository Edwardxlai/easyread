"""Read the selected Codex CLI's model catalog without starting a conversation."""
import json
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from ..engines import engines, netcheck

_lock = threading.Lock()
_last = {}


def models(home: Path, options=None, force=False):
    exe = engines.codex_path(options) if options is not None else None
    if exe:
        key = (exe, home)
        with _lock:
            when, previous = _last.get(key, (float("-inf"), None))
            if force or time.monotonic() - when >= 300:
                try:
                    result = subprocess.run([exe, "debug", "models"], cwd=tempfile.gettempdir(),
                                            stdin=subprocess.DEVNULL, capture_output=True, timeout=10,
                                            encoding="utf-8", errors="replace", check=True, env=netcheck.proxy_env(),
                                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    rows = json.loads(result.stdout)["models"]
                    if isinstance(rows, list) and any(isinstance(m, dict) and m.get("visibility") == "list" for m in rows):
                        previous = rows
                except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError):
                    pass
                _last[key] = (time.monotonic(), previous)
            if previous is not None:
                return previous
    try:
        return json.loads((home / "models_cache.json").read_text(encoding="utf-8-sig")).get("models") or []
    except (OSError, ValueError, AttributeError):
        return []
