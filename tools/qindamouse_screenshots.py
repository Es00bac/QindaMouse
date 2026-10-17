#!/usr/bin/env python3
"""Render the QindaMouse window's screenshots for docs/screenshots/.

Demo mice only (no hardware), offscreen with the software renderer and
reduced motion, so glows and lighting effects are drawn at a fixed phase.

    python3 tools/qindamouse_screenshots.py [OUTPUT_DIR]
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from PyQt6 import QtCore, QtGui, QtQml  # noqa: E402

from qindamouse import actions as act  # noqa: E402
from qindamouse.session import MouseSession  # noqa: E402
from qindamouse.ui import app as ui_app  # noqa: E402

PRO, MMO = "demo:utechsmart-venus-pro", "demo:utechsmart-venus-mmo"


def main() -> int:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else REPO / "docs" / "screenshots")
    out.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.TemporaryDirectory()
    session = MouseSession(Path(tmp.name) / "config", Path(tmp.name) / "data")
    app, engine, window, backend = ui_app.build(ui_app.parse_args(["--demo"]), session=session,
                                                global_menu=False)
    still = QtQml.QQmlComponent(engine)
    still.setData(b"import QtQuick\nimport QindaTK as Tk\n"
                  b"QtObject { Component.onCompleted: Tk.Theme.reducedMotion = true }",
                  QtCore.QUrl())
    keep = still.create()
    window.setWidth(1280)
    window.setHeight(820)
    buttons, tuning, macros = backend.buttons, backend.tuning, backend.macros

    def grab(name: str) -> None:
        for _ in range(12):
            app.processEvents()
            time.sleep(0.02)
        path = out / f"{name}.png"
        if not window.grabWindow().save(str(path), "PNG"):
            raise RuntimeError(f"could not save {path}")
        print(path)

    def show(key: str, page: str, view: str = "top") -> None:
        if backend.currentKey != key:
            backend.connectDevice(key)
        backend.discard()
        window.setProperty("currentPage", page)
        buttons.setView(view)

    show(PRO, "buttons")
    buttons.select("fire")
    buttons.setParam("interval_ms", 25)
    buttons.select("side-1")
    buttons.setKind("key")
    buttons.setParam("usage", 0x3A)
    buttons.setParam("mods", act.MOD_CTRL)
    buttons.select("middle")
    buttons.setKind("consumer")
    grab("buttons-venus-pro")
    window.findChild(QtCore.QObject, "reviewPopover").open()
    grab("review")
    window.findChild(QtCore.QObject, "reviewPopover").close()

    show(MMO, "buttons", "left")
    buttons.select("side-2")
    buttons.setParam("usage", 0x14)
    buttons.select("side-6")
    grab("buttons-side-panel-venus-mmo")
    buttons.select("side-3")
    buttons.setKind("disabled")
    backend.apply()                        # read-verified: the write gate explains first
    grab("write-gate")
    window.findChild(QtCore.QObject, "gateDialog").close()

    show(MMO, "performance")
    tuning.setDpiActive(3)
    grab("performance-venus-mmo")

    show(PRO, "lighting")
    tuning.setZoneMode("logo", "breathing")
    tuning.setZoneColor("logo", QtGui.QColor("#ff2fd0"))
    grab("lighting-venus-pro")

    show(PRO, "macros", "left")
    macros.addEvent("key", 0xE1, "press", 0, 30, -1)
    for usage, hold, gap in ((0x0B, 60, 70), (0x08, 55, 65), (0x0F, 50, 80), (0x12, 70, 90)):
        macros.addEvent("key", usage, "tap", hold, gap, -1)
    macros.addEvent("key", 0xE1, "release", 0, 120, -1)
    macros.addEvent("delay", 0, "", 0, 250, -1)
    macros.addEvent("mouse", 1, "tap", 40, 60, -1)
    macros.setName("Hello")
    buttons.assignMacro("side-12", 0, "once")
    grab("macros-venus-pro")

    show(MMO, "device")
    grab("device-venus-mmo")

    backend.shutdown()
    del keep, engine
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
