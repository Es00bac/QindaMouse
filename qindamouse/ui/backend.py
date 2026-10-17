"""The QObject the QindaMouse scene binds to, over one ``MouseSession``.

``MouseBackend`` owns the device list (connected mice first, then demo
mice), the connection, the staging summary (changes and the write plan),
Apply with progress, the write gate, profiles, backups, export/import and
the live status poll. Three editors hang off it as constant properties:
``buttons`` (selection, bindings, key capture), ``tuning`` (DPI, polling,
lighting) and ``macros``. Every edit goes through the session, so undo,
redo and the plan cover all of them.

AGENT-GUARD: nothing here writes to a mouse except ``session.commit`` and
``session.restore_backup``; both run the core ``WriteGate``. A
``WriteBlocked`` from either is shown as the opt-in prompt, never retried
around the gate.
"""
from __future__ import annotations

import time
from pathlib import Path

from PyQt6 import QtCore

from venus_qml_models import DictListModel  # the single-mouse UI's list model

from .. import registry
from ..driver import WriteBlocked
from ..session import DeviceEntry, MouseSession
from . import present
from .editors import ButtonEditor, TuningEditor
from .macros import MacroEditor

LOG_LIMIT = 1500
STATUS_MS = 2000
HOTPLUG_MS = 3000


class MouseBackend(QtCore.QObject):
    devicesChanged = QtCore.pyqtSignal()
    deviceChanged = QtCore.pyqtSignal()
    stagingChanged = QtCore.pyqtSignal()
    busyChanged = QtCore.pyqtSignal()
    statusChanged = QtCore.pyqtSignal()
    backupsChanged = QtCore.pyqtSignal()
    gateRequested = QtCore.pyqtSignal()
    message = QtCore.pyqtSignal(str, str, str)      # kind, title, text
    notified = QtCore.pyqtSignal(str, str, str)     # variant, title, text (toast)

    def __init__(self, session: MouseSession, *, demo_specs=None, demo_only: bool = False,
                 theme_preset: str = "", density: str = "",
                 parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self.session = session
        self._demo_specs = (list(registry.load_specs().values()) if demo_specs is None
                            else list(demo_specs))
        self._demo_only = demo_only
        self._theme_preset, self._density = theme_preset, density
        self._entries: dict[str, DeviceEntry] = {}
        self._devices: list[dict] = []
        self._errors: dict[str, str] = {}
        self._nodes_signature: tuple = ()
        self._demo_opt_in: set[str] = set()
        self._backed_up: set[str] = set()      # mirrors the session: one backup per model
        self._spec_map: dict = {}
        self._views: list = []
        self._staging: dict = {}
        self._busy = {"active": False, "text": "", "value": 0, "total": 0}
        self._status: dict = {}
        self._backups: list = []
        self.edit_profile = 0
        self.log_model = DictListModel(["text", "kind"], self)
        self.buttons = ButtonEditor(self)
        self.tuning = TuningEditor(self)
        self.macros = MacroEditor(self)
        self._options = present.options()

        self._status_timer = QtCore.QTimer(self, interval=STATUS_MS)
        self._status_timer.timeout.connect(self._poll_status)
        self._hotplug_timer = QtCore.QTimer(self, interval=HOTPLUG_MS)
        self._hotplug_timer.timeout.connect(self._hotplug)
        if not demo_only:
            self._hotplug_timer.start()
        app = QtCore.QCoreApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        self.scan()

    # -- helpers for the editors ----------------------------------------------
    @property
    def spec(self):
        return self.session.entry.spec if self.session.entry else None

    def log(self, text: str, kind: str = "info") -> None:
        stamp = time.strftime("%H:%M:%S")
        for line in str(text).splitlines() or [""]:
            self.log_model.insert_row(self.log_model.count, {"text": f"{stamp}  {line}",
                                                             "kind": kind})
        while self.log_model.count > LOG_LIMIT:
            self.log_model.remove_row(0)

    def report(self, title: str, exc: Exception | str) -> None:
        text = str(exc)
        self.log(f"{title}: {text}", "error")
        self.message.emit("error", title, text)

    def after_edit(self, pulse: str = "") -> None:
        """Every staged change ends here: summary, editors, pulse."""
        self._rebuild_staging()
        self.buttons.refresh(pulse)
        self.tuning.refresh()
        self.macros.refresh()

    # -- constant parts --------------------------------------------------------
    @QtCore.pyqtProperty(QtCore.QObject, constant=True)
    def logModel(self):  # noqa: N802 - QML-facing
        return self.log_model

    @QtCore.pyqtProperty(QtCore.QObject, constant=True)
    def buttonEditor(self):  # noqa: N802
        return self.buttons

    @QtCore.pyqtProperty(QtCore.QObject, constant=True)
    def tuningEditor(self):  # noqa: N802
        return self.tuning

    @QtCore.pyqtProperty(QtCore.QObject, constant=True)
    def macroEditor(self):  # noqa: N802
        return self.macros

    @QtCore.pyqtProperty("QVariantMap", constant=True)
    def options(self):
        return self._options

    @QtCore.pyqtProperty(str, constant=True)
    def themePreset(self):  # noqa: N802
        return self._theme_preset

    @QtCore.pyqtProperty(str, constant=True)
    def densityMode(self):  # noqa: N802
        return self._density

    @QtCore.pyqtProperty(bool, constant=True)
    def demoOnly(self):  # noqa: N802
        return self._demo_only

    # -- devices ---------------------------------------------------------------
    @QtCore.pyqtProperty("QVariantList", notify=devicesChanged)
    def devices(self):
        return self._devices

    @QtCore.pyqtSlot()
    def scan(self) -> None:
        """Rebuild the device list: connected mice first, then demo mice."""
        found: list[DeviceEntry] = []
        if not self._demo_only:
            try:
                found = self.session.discover(include_demo=False)
            except Exception as exc:  # sysfs or a driver's probe failed
                self.log(f"Device scan failed: {exc}", "error")
        found += [DeviceEntry(s, None) for s in self._demo_specs]
        self._entries = {e.key: e for e in found}
        self._rebuild_rows()

    def _rebuild_rows(self) -> None:
        current = self.session.entry.key if self.session.entry else ""
        rows = []
        for e in self._entries.values():
            info = present.support_info(e.spec.support)
            state = ("error" if e.key in self._errors else
                     ("demo" if e.demo else "connected" if e.key == current else "available"))
            rows.append({
                "key": e.key, "id": e.spec.id, "name": e.spec.name, "vendor": e.spec.vendor,
                "support": e.spec.support, "supportLabel": info["label"],
                "supportVariant": info["variant"], "demo": e.demo, "current": e.key == current,
                "state": state, "error": self._errors.get(e.key, ""),
                "detail": "Demo, nothing is written to hardware" if e.demo else
                          (e.node.path.decode(errors="replace") +
                           (f" · {e.node.product}" if e.node.product else "")),
            })
        self._devices = rows
        self.devicesChanged.emit()

    def _hotplug(self) -> None:
        if self._busy["active"]:
            return
        try:
            nodes = registry.enumerate_nodes()
        except OSError:
            return
        signature = tuple(sorted((n.path, n.vid, n.pid) for n in nodes))
        if signature == self._nodes_signature:
            return
        self._nodes_signature = signature
        entry = self.session.entry
        self.scan()
        if entry is not None and not entry.demo and entry.key not in self._entries:
            self.session.disconnect()
            self.notified.emit("warning", "Mouse disconnected",
                               f"{entry.spec.name} was unplugged; staged changes were dropped.")
            self.log(f"{entry.spec.name} disconnected")
            self._connected()

    @QtCore.pyqtProperty(str, notify=deviceChanged)
    def currentKey(self):  # noqa: N802
        return self.session.entry.key if self.session.entry else ""

    @QtCore.pyqtSlot(str, result=bool)
    def connectDevice(self, key: str) -> bool:  # noqa: N802
        entry = self._entries.get(key)
        if entry is None:
            return False
        self.buttons.endCapture()
        self.macros.stopRecording()
        self._errors.pop(key, None)
        try:
            self.session.connect(entry)
        except Exception as exc:  # driver missing, permission, read failure
            self._errors[key] = str(exc)
            self.report(f"Cannot open {entry.spec.name}", exc)
            self.session.disconnect()
            self._connected()
            return False
        self.log(f"Connected {entry.spec.vendor} {entry.spec.name}"
                 + (" (demo)" if entry.demo else f" at {entry.node.path.decode()}"))
        self._connected()
        return True

    def _connected(self) -> None:
        spec = self.spec
        self._spec_map = present.spec_map(spec) if spec else {}
        self._views = []
        if spec is not None:
            try:
                self._views = present.art_views(spec, _svg_bounds(spec.art))
            except Exception as exc:  # art.ArtError, unreadable file
                self.log(f"Illustration {spec.art}: {exc}", "error")
        staged = self.session.staged
        self.edit_profile = staged.active_profile if staged else 0
        self._status = {}
        self.buttons.reset_for_device()
        self.macros.reset_for_device()
        self._rebuild_backups()
        self._rebuild_rows()
        self.deviceChanged.emit()
        self.after_edit()
        self._poll_status()
        if self.session.driver is not None:
            self._status_timer.start()
        else:
            self._status_timer.stop()

    @QtCore.pyqtProperty("QVariantMap", notify=deviceChanged)
    def device(self):
        entry = self.session.entry
        if entry is None:
            return {"connected": False, "name": "", "vendor": "", "support": "",
                    "demo": False, "writable": False, "needsOptIn": False,
                    "experimental": False, "info": [], "supportInfo": {}}
        spec = entry.spec
        info = present.support_info(spec.support)
        config = self.session.device_config
        rows = [{"key": "Vendor", "value": spec.vendor}, {"key": "Model", "value": spec.name},
                {"key": "Driver family", "value": spec.family}]
        if not entry.demo:
            node = entry.node
            rows += [{"key": "USB id", "value": f"{node.vid:04x}:{node.pid:04x}"},
                     {"key": "Node", "value": node.path.decode(errors="replace")}]
            if node.product:
                rows.append({"key": "Product", "value": node.product})
        for name, value in sorted((config.info if config else {}).items()):
            if name == "demo":
                continue
            rows.append({"key": str(name).replace("_", " ").capitalize(), "value": str(value)})
        return {
            "connected": True, "key": entry.key, "id": spec.id, "name": spec.name,
            "vendor": spec.vendor, "family": spec.family, "support": spec.support,
            "supportInfo": info, "demo": entry.demo, "needsOptIn": spec.writes_need_opt_in,
            "experimental": self._opted_in(), "writable": self._gate_allows(),
            "notes": spec.notes, "sources": list(spec.sources), "info": rows,
            "path": "" if entry.demo else entry.node.path.decode(errors="replace"),
        }

    @QtCore.pyqtProperty("QVariantMap", notify=deviceChanged)
    def deviceSpec(self):  # noqa: N802
        return self._spec_map

    @QtCore.pyqtProperty("QVariantList", notify=deviceChanged)
    def views(self):
        return self._views

    @QtCore.pyqtProperty(str, notify=deviceChanged)
    def windowTitle(self):  # noqa: N802
        entry = self.session.entry
        if entry is None:
            return "QindaMouse"
        return f"QindaMouse — {entry.spec.name}" + (" (demo)" if entry.demo else "")

    # -- write gate ------------------------------------------------------------
    def _opted_in(self) -> bool:
        entry = self.session.entry
        if entry is None:
            return False
        if entry.demo:
            return entry.spec.id in self._demo_opt_in
        return entry.spec.id in self.session.gate.experimental

    def _gate_allows(self) -> bool:
        spec = self.spec
        return spec is not None and (not spec.writes_need_opt_in or self._opted_in())

    @QtCore.pyqtSlot(bool)
    def setExperimental(self, enabled: bool) -> None:  # noqa: N802
        entry = self.session.entry
        if entry is None or not entry.spec.writes_need_opt_in:
            return
        if entry.demo:   # a demo opt-in lasts for this session only
            (self._demo_opt_in.add if enabled else self._demo_opt_in.discard)(entry.spec.id)
        else:
            self.session.set_experimental(entry.spec.id, enabled)
        self.log(f"Experimental writes {'enabled' if enabled else 'disabled'} for "
                 f"{entry.spec.name}")
        self.deviceChanged.emit()
        self._rebuild_staging()

    # -- profiles --------------------------------------------------------------
    @QtCore.pyqtProperty("QVariantMap", notify=stagingChanged)
    def profiles(self):
        staged, device = self.session.staged, self.session.device_config
        if staged is None:
            return {"count": 0, "edit": 0, "active": 0, "deviceActive": 0}
        return {"count": len(staged.profiles), "edit": self.edit_profile,
                "active": staged.active_profile, "deviceActive": device.active_profile}

    @QtCore.pyqtSlot(int)
    def setEditProfile(self, index: int) -> None:  # noqa: N802
        staged = self.session.staged
        if staged is None or not 0 <= index < len(staged.profiles) or index == self.edit_profile:
            return
        self.edit_profile = index
        self.after_edit()

    @QtCore.pyqtSlot(int)
    def setActiveProfile(self, index: int) -> None:  # noqa: N802
        try:
            self.session.select_profile(index)
        except Exception as exc:
            self.report("Profile", exc)
            return
        self.after_edit()

    # -- staging, plan, apply -------------------------------------------------
    def _rebuild_staging(self) -> None:
        s = self.session
        spec = self.spec
        changes = [present.change_row(c, spec) for c in s.changes()] if spec else []
        plan, plan_error = [], ""
        if changes:
            try:
                plan = [step.describe() for step in s.plan()]
            except Exception as exc:  # a driver that cannot encode a change
                plan_error = str(exc)
        entry = s.entry
        first_write = bool(entry and not entry.demo and spec.support != "verified"
                           and spec.id not in self._backed_up)
        self._staging = {
            "count": len(changes), "hasChanges": bool(changes), "changes": changes,
            "plan": plan, "planError": plan_error, "canUndo": s.can_undo(),
            "canRedo": s.can_redo(), "backupFirst": first_write,
            "writable": self._gate_allows(), "demo": bool(entry and entry.demo),
        }
        self.stagingChanged.emit()

    @QtCore.pyqtProperty("QVariantMap", notify=stagingChanged)
    def staging(self):
        return self._staging

    @QtCore.pyqtSlot()
    def undo(self) -> None:
        if self.session.undo():
            self.after_edit()

    @QtCore.pyqtSlot()
    def redo(self) -> None:
        if self.session.redo():
            self.after_edit()

    @QtCore.pyqtSlot()
    def discard(self) -> None:
        self.macros.stopRecording()
        self.session.discard()
        self.after_edit()

    @QtCore.pyqtSlot()
    def apply(self) -> None:
        """Write the staged changes, or ask for the opt-in the gate needs."""
        if self.session.driver is None or not self.session.changes() or self._busy["active"]:
            return
        if not self._gate_allows():
            self.gateRequested.emit()
            return
        self.macros.stopRecording()
        entry = self.session.entry
        before = set(self.session.backups()) if not entry.demo else set()
        count = len(self.session.changes())
        self._set_busy(True, "Writing to the mouse…")
        try:
            steps = self.session.commit(self._progress)
        except WriteBlocked:
            self._set_busy(False)
            self.gateRequested.emit()
            return
        except Exception as exc:  # transport or driver failure mid-write
            self._set_busy(False)
            self.report("Writing failed", exc)
            self.after_edit()
            return
        self._set_busy(False)
        saved = sorted(set(self.session.backups()) - before)
        if not entry.demo and entry.spec.support != "verified":
            self._backed_up.add(entry.spec.id)
        for step in steps:
            self.log(f"  {step.describe()}", "plan")
        text = f"{count} change{'s' if count != 1 else ''} written to {entry.spec.name}."
        if saved:
            text += f" Backup saved first: {saved[0].name}."
            self._rebuild_backups()
        self.log(text)
        self.notified.emit("success", "Applied", text)
        self.after_edit()

    @QtCore.pyqtSlot()
    def enableExperimentalAndApply(self) -> None:  # noqa: N802
        self.setExperimental(True)
        self.apply()

    def _progress(self, index: int, total: int, label: str) -> None:
        self._busy = {"active": True, "text": label or "Writing…", "value": index + 1,
                      "total": total}
        self.busyChanged.emit()
        QtCore.QCoreApplication.processEvents(
            QtCore.QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)

    def _set_busy(self, active: bool, text: str = "") -> None:
        self._busy = {"active": active, "text": text, "value": 0, "total": 0}
        self.busyChanged.emit()
        QtCore.QCoreApplication.processEvents(
            QtCore.QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)

    @QtCore.pyqtProperty("QVariantMap", notify=busyChanged)
    def busy(self):
        return self._busy

    # -- backups, export, import ------------------------------------------------
    def _rebuild_backups(self) -> None:
        entry = self.session.entry
        rows = []
        if entry is not None and not entry.demo:
            for path in self.session.backups():
                try:
                    stamp = time.strftime("%Y-%m-%d %H:%M",
                                          time.localtime(path.stat().st_mtime))
                except OSError:
                    continue
                rows.append({"path": str(path), "name": path.name, "date": stamp})
        self._backups = rows
        self.backupsChanged.emit()

    @QtCore.pyqtProperty("QVariantList", notify=backupsChanged)
    def backups(self):
        return self._backups

    @QtCore.pyqtSlot()
    def backupNow(self) -> None:  # noqa: N802
        entry = self.session.entry
        if entry is None or entry.demo:
            return
        try:
            path = self.session.save_backup()
        except Exception as exc:
            self.report("Backup failed", exc)
            return
        self._backed_up.add(entry.spec.id)
        self.log(f"Backup saved: {path}")
        self.notified.emit("success", "Backup saved", path.name)
        self._rebuild_backups()
        self._rebuild_staging()

    @QtCore.pyqtSlot(str)
    def restoreBackup(self, path: str) -> None:  # noqa: N802
        if not self._gate_allows():
            self.gateRequested.emit()
            return
        self._set_busy(True, "Restoring backup…")
        try:
            self.session.restore_backup(Path(path))
        except WriteBlocked:
            self._set_busy(False)
            self.gateRequested.emit()
            return
        except Exception as exc:
            self._set_busy(False)
            self.report("Restore failed", exc)
            return
        self._set_busy(False)
        self.log(f"Restored {Path(path).name}")
        self.notified.emit("success", "Backup restored", Path(path).name)
        self.after_edit()

    @QtCore.pyqtSlot(QtCore.QUrl)
    def exportConfig(self, url: QtCore.QUrl) -> None:  # noqa: N802
        path = Path(url.toLocalFile())
        try:
            self.session.export_config(path)
        except Exception as exc:
            self.report("Export failed", exc)
            return
        self.notified.emit("success", "Exported", path.name)
        self.log(f"Exported staged settings to {path}")

    @QtCore.pyqtSlot(QtCore.QUrl)
    def importConfig(self, url: QtCore.QUrl) -> None:  # noqa: N802
        path = Path(url.toLocalFile())
        try:
            self.session.import_config(path)
        except Exception as exc:
            self.report("Import failed", exc)
            return
        self.log(f"Imported {path}; review and Apply to write it")
        self.after_edit()

    # -- live status -----------------------------------------------------------
    def _poll_status(self) -> None:
        driver = self.session.driver
        if driver is None or self._busy["active"]:
            return
        try:
            raw = driver.status() or {}
        except Exception as exc:  # a status read failed; stop polling this mouse
            self._status_timer.stop()
            self.log(f"Status poll stopped: {exc}", "error")
            return
        status = {"battery": raw.get("battery") if raw.get("battery") is not None else -1,
                  "charging": bool(raw.get("charging")),
                  "activeProfile": raw.get("active_profile", -1),
                  "dpi": raw.get("dpi", -1), "dpiStage": raw.get("dpi_stage", -1)}
        if status != self._status:
            self._status = status
            self.statusChanged.emit()

    @QtCore.pyqtProperty("QVariantMap", notify=statusChanged)
    def status(self):
        return self._status

    @QtCore.pyqtSlot()
    def clearLog(self) -> None:  # noqa: N802
        self.log_model.clear()

    # -- key capture and recording --------------------------------------------
    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt API
        if not (self.buttons.capturing or self.macros.recording):
            return False
        kind = event.type()
        if kind == QtCore.QEvent.Type.ShortcutOverride:
            event.accept()       # keep Ctrl+Z, F5... from firing while capturing
            return True
        if kind not in (QtCore.QEvent.Type.KeyPress, QtCore.QEvent.Type.KeyRelease):
            return False
        if event.isAutoRepeat():
            return True
        down = kind == QtCore.QEvent.Type.KeyPress
        if self.buttons.capturing:
            return self.buttons.capture_key(event, down)
        return self.macros.record_key(event, down)

    @QtCore.pyqtSlot()
    def shutdown(self) -> None:
        self._status_timer.stop()
        self._hotplug_timer.stop()
        app = QtCore.QCoreApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        self.session.disconnect()


def _svg_bounds(art_id: str):
    """Element id -> [x, y, w, h] from QtSvg (exact for curves and arcs)."""
    from PyQt6 import QtSvg
    from .. import art
    renderer = QtSvg.QSvgRenderer(str(art.ART_DIR / f"{art_id}.svg"))

    def bounds(element_id: str):
        if not renderer.elementExists(element_id):
            return None
        r = renderer.boundsOnElement(element_id)
        return [r.x(), r.y(), r.width(), r.height()]
    return bounds
