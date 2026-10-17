"""Which application has the focus, for per-application profiles.

``open_tracker`` picks the source the session offers:

- the QindaQt desktop (``qindaqt``): see ``qindaqt.py``;
- an X11 session (``x11``): the ``_NET_ACTIVE_WINDOW`` root property and the
  window's ``WM_CLASS``, through ``x11.X11Client``;
- anything else: no tracker, and the reason ("focus tracking unavailable")
  goes into the service status.

A tracker has ``fileno()`` (a descriptor to poll, or None), ``dispatch()``
(read what arrived; True when the focus may have changed), ``focused()``
(the focused application's ids, () when unknown) and ``close()``.
"""
from __future__ import annotations

import os

from . import x11


class X11Tracker:
    source = "x11"
    label = "X11"

    def __init__(self, client: x11.X11Client):
        self.client = client

    def fileno(self) -> int | None:
        return self.client.fileno()

    def dispatch(self) -> bool:
        return self.client.pending()

    def focused(self) -> tuple[str, ...]:
        return self.client.focused_ids()

    def close(self) -> None:
        self.client.close()


def _session_kind(env) -> str:
    kind = (env.get("XDG_SESSION_TYPE") or "").lower()
    if kind in ("x11", "wayland"):
        return kind
    return "wayland" if env.get("WAYLAND_DISPLAY") else ("x11" if env.get("DISPLAY") else "")


def open_tracker(env=os.environ):
    """(tracker, "") or (None, why focus tracking is unavailable)."""
    from . import qindaqt
    if qindaqt.detected(env):
        try:
            return qindaqt.open_tracker(env), ""
        except OSError as exc:
            return None, f"focus tracking unavailable: QindaQt did not answer ({exc})"
    kind = _session_kind(env)
    if kind == "x11":
        try:
            return X11Tracker(x11.X11Client.from_environment(env)), ""
        except OSError as exc:
            return None, f"focus tracking unavailable: {exc}"
    desktop = env.get("XDG_CURRENT_DESKTOP") or "this desktop"
    if kind == "wayland":
        return None, (f"focus tracking unavailable: {desktop} (Wayland) does not tell other "
                      "programs which window is focused")
    return None, "focus tracking unavailable: no graphical session"
