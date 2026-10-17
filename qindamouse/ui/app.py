"""QindaMouse, QindaTK interface.

    python3 -m qindamouse                          the application
    python3 -m qindamouse --demo                   every spec as a demo mouse, no hardware
    python3 -m qindamouse --demo utechsmart-venus-mmo --page lighting --grab shot.png
    python3 -m qindamouse --demo --dump            item tree, like qtk-preview --dump

``--grab``/``--dump`` render headlessly (offscreen platform, software
renderer), which is how the screenshots and the UI tests run.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

QML_DIR = Path(__file__).resolve().parent / "qml"
APP_ID = "io.github.qindamouse"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="qindamouse", description="QindaMouse (QindaTK interface)")
    p.add_argument("--demo", nargs="?", const="", metavar="DEVICE-ID",
                   help="demo mice only, no hardware; without an id every spec is offered")
    p.add_argument("--grab", metavar="PNG", help="render headlessly to PNG and exit")
    p.add_argument("--dump", action="store_true", help="print the item tree headlessly and exit")
    p.add_argument("--size", default="1280x820", help="window size for --grab/--dump")
    p.add_argument("--page", default="", help="page to show: index or id (buttons, performance, "
                                              "lighting, macros, device)")
    p.add_argument("--select", metavar="BUTTON", help="select a button id (e.g. side-3)")
    p.add_argument("--view", metavar="VIEW", help="art view to show (top, left, right)")
    p.add_argument("--theme", default="", help="QindaTK preset (sloom-dark, graphite, ...)")
    p.add_argument("--density", default="", help="compact, comfortable or touch")
    p.add_argument("--menu-in-window", action="store_true",
                   help="keep the menu bar in the window even when the panel hosts it")
    p.add_argument("--import-path", action="append", default=[],
                   help="extra QML import path (a QindaTK build tree)")
    return p.parse_args(argv)


def dump_tree(item, depth: int = 0, out=sys.stdout) -> None:
    """``Type#objectName x,y WxH "text"`` per item, like qtk-preview --dump."""
    name = item.metaObject().className().split("_QMLTYPE")[0]
    label = f"{name}#{item.objectName()}" if item.objectName() else name
    text = item.property("text")
    text_part = f' "{text}"' if isinstance(text, str) and text else ""
    hidden = "" if item.isVisible() else " hidden"
    out.write(f"{'  ' * depth}{label}  {item.x():.0f},{item.y():.0f} "
              f"{item.width():.0f}x{item.height():.0f}{text_part}{hidden}\n")
    for child in item.childItems():
        dump_tree(child, depth + 1, out)


def settle(app, rounds: int = 8, pause: float = 0.02) -> None:
    """Let polish, layout and the first frames run (headless rendering)."""
    for _ in range(rounds):
        app.processEvents()
        time.sleep(pause)
    app.processEvents()


def build(args: argparse.Namespace, session=None, demo_specs=None, global_menu: bool | None = None):
    """Create the application, backend and window; returns (app, engine, window, backend).

    ``global_menu`` (default: not headless) watches the QindaQt panel's
    global-menu registrar over D-Bus; tests and headless renders skip it.
    """
    from PyQt6 import QtCore, QtGui, QtQml, QtQuick  # noqa: F401 - QQuickWindow downcast
    try:
        from PyQt6.QtWidgets import QApplication
    except ImportError:  # pragma: no cover - PyQt6 without widgets
        QApplication = QtGui.QGuiApplication
    from venus_qml_globalmenu import GlobalMenuHostMonitor

    from .. import registry
    from ..session import MouseSession
    from .backend import MouseBackend

    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("qindamouse")
    app.setApplicationDisplayName("QindaMouse")
    app.setDesktopFileName(APP_ID)

    headless = bool(args.grab or args.dump)
    if demo_specs is None:
        demo_specs = ([registry.spec(args.demo)] if args.demo else
                      list(registry.load_specs().values()))
    backend = MouseBackend(session or MouseSession(), demo_specs=demo_specs,
                           demo_only=args.demo is not None,
                           theme_preset=args.theme, density=args.density)
    devices = backend.devices
    first = next((d for d in devices if not d["demo"]), None)
    if first is None and args.demo is not None and devices:
        first = devices[0]
    if first is not None:
        backend.connectDevice(first["key"])

    engine = QtQml.QQmlApplicationEngine()
    for path in args.import_path:
        engine.addImportPath(path)
    engine.rootContext().setContextProperty("backend", backend)
    menu_host = GlobalMenuHostMonitor(enabled=not headless if global_menu is None else global_menu)
    engine.rootContext().setContextProperty("globalMenuHost", menu_host)
    engine.load(QtCore.QUrl.fromLocalFile(str(QML_DIR / "Main.qml")))
    roots = engine.rootObjects()
    if not roots:
        raise RuntimeError("qindamouse: failed to load qml/Main.qml")
    window = roots[0]
    window.setProperty("menuInWindow", bool(args.menu_in_window))
    engine._keep = (backend, menu_host)          # owned by the engine's lifetime
    return app, engine, window, backend


def show_state(window, backend, args) -> None:
    """Apply --page/--select/--view to a built window."""
    if args.select:
        backend.buttons.select(args.select)
    if args.view:
        backend.buttons.setView(args.view)
    if args.page:
        pages = [p["id"] for p in backend.deviceSpec.get("pages", [])]
        page = pages[int(args.page)] if args.page.isdigit() and int(args.page) < len(pages) \
            else args.page
        window.setProperty("currentPage", page)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    headless = bool(args.grab or args.dump)
    if headless:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        os.environ.setdefault("QT_QUICK_BACKEND", "software")
    os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")
    from .. import registry
    if args.demo and args.demo not in registry.load_specs():
        print(f"qindamouse: unknown device {args.demo!r}; known: "
              + ", ".join(sorted(registry.load_specs())), file=sys.stderr)
        return 2
    try:
        app, engine, window, backend = build(args)
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 1
    if headless:
        width, _, height = args.size.partition("x")
        window.setWidth(int(width or 1280))
        window.setHeight(int(height or 820))
        show_state(window, backend, args)
        settle(app)
        if args.dump:
            dump_tree(window.contentItem())
        if args.grab:
            if not window.grabWindow().save(args.grab, "PNG"):
                print(f"qindamouse: could not save {args.grab}", file=sys.stderr)
                return 1
            print(args.grab)
        backend.shutdown()
        del engine
        return 0
    show_state(window, backend, args)
    app.aboutToQuit.connect(backend.shutdown)
    code = app.exec()
    del engine
    return code
