"""The input service's status file, and the permission checks the UI shows.

The service rewrites ``$XDG_RUNTIME_DIR/qindamouse/service.json`` (falling
back to ``$XDG_CACHE_HOME/qindamouse/``) every few seconds; the window reads it
to say whether the service runs and what it handles. Checks here only look at
permissions (``os.access``); they never open a device node.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from . import evdev, uinput

FILE = "service.json"
HEARTBEAT_S = 5.0
STALE_S = 15.0


def directory() -> Path:
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime:
        return Path(runtime) / "qindamouse"
    cache = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(cache) / "qindamouse"


def write(data: dict, where: Path | None = None) -> Path:
    where = where or directory()
    where.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = where / FILE
    tmp = where / f".{FILE}.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, target)
    return target


def read(where: Path | None = None) -> dict | None:
    try:
        data = json.loads(((where or directory()) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def remove(where: Path | None = None) -> None:
    try:
        ((where or directory()) / FILE).unlink()
    except OSError:
        pass


def alive(data: dict | None, now: float | None = None) -> bool:
    """A status written by a service that is still running."""
    if not data or data.get("state") != "running":
        return False
    now = time.time() if now is None else now
    if now - float(data.get("updated", 0)) > STALE_S:
        return False
    try:
        os.kill(int(data.get("pid", 0)), 0)
    except PermissionError:
        return True
    except (OSError, ValueError):
        return False
    return True


def uinput_access(path: str = uinput.PATH) -> str:
    """``ok``, ``denied`` or ``missing`` for creating virtual devices."""
    if not os.path.exists(path):
        return "missing"
    return "ok" if os.access(path, os.R_OK | os.W_OK) else "denied"


def event_access(node_path, sys_root: Path = Path("/sys"),
                 dev_root: Path = Path("/dev")) -> list[dict]:
    """The event nodes of the mouse behind hidraw ``node_path`` and whether the
    service may read them: [{path, name, ok}]."""
    out = []
    for info in evdev.find_inputs(node_path, sys_root, dev_root):
        out.append({"path": info.devnode, "name": info.name,
                    "ok": os.access(info.devnode, os.R_OK)})
    return out
