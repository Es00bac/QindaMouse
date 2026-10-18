"""The QObject the QindaMouse scene binds to, over one ``MouseSession``.

``MouseBackend`` owns the device list (connected mice first, then demos), the
connection, the staging summary with the write plan, Apply with progress, the
write gate, profiles, backups, export/import and the live status poll. Its
editors ``buttons``, ``tuning``, ``macros`` and ``software`` (host bindings,
application profiles, the input service) stage every edit through the
session, so undo, redo and the plan cover all of them.

AGENT-GUARD: only ``session.commit`` and ``session.restore_backup`` write to a
mouse; both run the core ``WriteGate``. Pending protocol proof is explained
without an opt-in prompt; hardware-confirmation opt-in never bypasses it.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from PyQt6 import QtCore

from venus_qml_models import DictListModel  # the single-mouse UI's list model

from .. import registry
from ..driver import NotSupported, WriteBlocked
from ..session import DeviceEntry, MouseSession
from ..verification import changed_features, write_block_reason
from . import present
from .editors import ButtonEditor, TuningEditor, svg_bounds
from .macros import MacroEditor
from .software import SoftwareEditor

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
    warningsRequested = QtCore.pyqtSignal()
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
        self._discovery_due = 0.0
        self._connect_retry: dict[str,tuple[float,float]] = {}
        self._connection_errors: dict[str,str] = {}
        self._demo_opt_in: set[str] = set()
        self._backed_up: set[str] = set()      # mirrors the session: one backup per model
        self._can_set_active = False
        self._spec_map: dict = {}
        self._views: list = []
        self._staging: dict = {}
        self._warnings_ack: tuple = ()
        self._busy = {"active": False, "text": "", "value": 0, "total": 0}
        self._status: dict = {}
        self._status_retry = 0.0
        self._status_failures = 0
        self._configuration_notice = False
        self._backups: list = []
        self.edit_profile = 0
        self.log_model = DictListModel(["text", "kind"], self)
        self.buttons = ButtonEditor(self)
        self.tuning = TuningEditor(self)
        self.macros = MacroEditor(self)
        self.software = SoftwareEditor(self)
        self._options = present.options()

        self._status_timer = QtCore.QTimer(self, interval=STATUS_MS)
        self._status_timer.timeout.connect(self._poll_status)
        self._hotplug_timer = QtCore.QTimer(self, interval=HOTPLUG_MS)
        self._hotplug_timer.timeout.connect(self._hotplug)
        self._started = False
        if not demo_only:
            try:self._nodes_signature = self._signature()
            except OSError:self._nodes_signature = ()
            self._hotplug_timer.start()
        app = QtCore.QCoreApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        self.scan()
        self._started = True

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
        self.software.refresh()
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

    @QtCore.pyqtProperty(QtCore.QObject, constant=True)
    def softwareEditor(self):  # noqa: N802
        return self.software

    @QtCore.pyqtProperty("QVariantMap", notify=deviceChanged)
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
        """Rebuild the device list: connected mice first, then demo mice.

        A mouse that vanished is closed; one that appears while no mouse is
        open is opened, and announced while a demo is open.
        """
        found: list[DeviceEntry] = []
        if not self._demo_only:
            try:
                found = self.session.discover(include_demo=False)
            except Exception as exc:  # sysfs or a driver's probe failed
                self.log(f"Device scan failed: {exc}", "error")
                return             # a transient scan is not an unplug
        self._discovery_due=time.monotonic()+registry.PROBE_TTL_S
        new = [e for e in found if e.key not in self._entries]
        self._entries = {e.key: e for e in found + [DeviceEntry(s, None) for s in self._demo_specs]}
        entry = self.session.entry
        if entry is not None and not entry.demo and (entry.key not in self._entries or
                entry.node.connection_key != self._entries[entry.key].node.connection_key):
            self.session.disconnect()
            self.log(f"{entry.spec.name} disconnected")
            self.notified.emit("warning", "Mouse disconnected",
                               f"{entry.spec.name} was unplugged; staged changes were dropped.")
            self._connected()
            entry = None
        self._rebuild_rows()
        present_keys={e.key for e in found}
        self._connect_retry={k:v for k,v in self._connect_retry.items() if k in present_keys}
        if self._started:
            if entry is None or (entry.demo and new and not self.session.changes()):
                now=time.monotonic()
                for candidate in found:
                    if now>=self._connect_retry.get(candidate.key,(0,0))[0]:
                        if self._connect_device(candidate.key,automatic=True):break
            elif entry.demo and new:
                self.notified.emit("info", "Mouse plugged in",
                                   f"{new[0].spec.name} is ready; pick it in the device menu.")

    def _rebuild_rows(self) -> None:
        current = self.session.entry.key if self.session.entry else ""
        self._devices = [present.device_row(e, current, self._errors.get(e.key, ""))
                         for e in self._entries.values()]
        self.devicesChanged.emit()

    @staticmethod
    def _signature() -> tuple:
        return registry.connection_signature()

    def _hotplug(self) -> None:
        """Rescan when the set of hidraw nodes changes (plug, unplug, receiver pairing)."""
        if self._busy["active"]:
            return
        try:
            signature = self._signature()
        except OSError as exc:
            self.log(f"Device topology scan failed: {exc}","error")
            return
        if signature != self._nodes_signature or time.monotonic()>=self._discovery_due:
            if signature != self._nodes_signature:self._connect_retry.clear()
            self._nodes_signature = signature
            self.scan()

    @QtCore.pyqtProperty(str, notify=deviceChanged)
    def currentKey(self):  # noqa: N802
        return self.session.entry.key if self.session.entry else ""

    @QtCore.pyqtSlot(str, result=bool)
    def connectDevice(self, key: str) -> bool:  # noqa: N802
        return self._connect_device(key)

    def _connect_device(self,key: str,automatic: bool=False) -> bool:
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
            delay=min(30.0,max(3.0,self._connect_retry.get(key,(0,1.5))[1]*2))
            self._connect_retry[key]=(time.monotonic()+delay,delay)
            if not automatic or self._connection_errors.get(key)!=str(exc):
                self.report(f"Cannot open {entry.spec.name}", exc)
            self._connection_errors[key]=str(exc)
            self.session.disconnect()
            self._connected()
            return False
        self.log(f"Connected {entry.spec.vendor} {entry.spec.name}"
                 + (" (demo)" if entry.demo else f" at {entry.node.path.decode()}"))
        self._connect_retry.pop(key,None)
        self._connection_errors.pop(key,None)
        self._connected()
        return True

    def _connected(self) -> None:
        spec = self.spec
        self._options = present.options(spec)
        self._spec_map = present.spec_map(spec) if spec else {}
        self._views = []
        if spec is not None:
            try:
                self._views = present.art_views(spec, svg_bounds(spec.art))
            except Exception as exc:  # art.ArtError, unreadable file
                self.log(f"Illustration {spec.art}: {exc}", "error")
        staged = self.session.staged
        self.edit_profile = staged.active_profile if staged else 0
        self._can_set_active = present.can_switch_profile(self.session.driver,
                                                          self.session.device_config)
        self._status = {}
        self._status_retry = 0.0
        self._status_failures = 0
        self._configuration_notice = False
        self.buttons.reset_for_device()
        self.macros.reset_for_device()
        self.software.reset_for_device()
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
        return present.device_map(self.session.entry, self.session.device_config,
                                  self._opted_in(), self._gate_allows())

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
        entry = self.session.entry
        if spec is None or entry is None:
            return False
        if entry.demo:
            return not spec.writes_need_opt_in or self._opted_in()
        features = changed_features(self.session.device_config, self.session.staged)
        return self.session.gate.allowed(spec, features)

    def _proof_blocks(self) -> bool:
        entry = self.session.entry
        if entry is None or entry.demo:
            return False
        reason = write_block_reason(entry.spec, changed_features(self.session.device_config,
                                                                self.session.staged))
        if reason:
            self.message.emit("warning", "Protocol verification pending", reason)
        return bool(reason)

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
            return {"count": 0, "edit": 0, "active": 0, "deviceActive": 0, "canSetActive": False}
        return {"count": len(staged.profiles), "edit": self.edit_profile,
                "active": staged.active_profile, "deviceActive": device.active_profile,
                "canSetActive": self._can_set_active}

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
        firmware = len(s.firmware_changes()) if spec else 0
        plan, plan_error = [], ""
        if firmware:
            try:
                plan = [step.describe() for step in s.plan()]
            except Exception as exc:  # a driver that cannot encode a change
                plan_error = str(exc)
        entry = s.entry
        first_write = bool(entry and not entry.demo and spec.support != "verified"
                           and spec.id not in self._backed_up)
        warnings = s.warnings() if firmware else []
        self._staging = {
            "warnings": warnings, "firmware": firmware, "software": len(changes) - firmware,
            "count": len(changes), "hasChanges": bool(changes), "changes": changes,
            "plan": plan, "planError": plan_error, "canUndo": s.can_undo(),
            "canRedo": s.can_redo(), "backupFirst": first_write and bool(firmware),
            "writable": self._gate_allows() or not firmware, "demo": bool(entry and entry.demo),
            "blocked": bool(plan_error),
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
        if self._staging.get("blocked"):
            self.message.emit("warning", f"{self.spec.name} cannot write this",
                              self._staging["planError"])
            return
        firmware = bool(self.session.firmware_changes())
        if firmware and not self._gate_allows():      # software-only changes never write
            if not self._proof_blocks():
                self.gateRequested.emit()
            return
        warnings = self._staging.get("warnings") or []
        if warnings and self._warnings_ack != self._staging_key():
            self.warningsRequested.emit()
            return
        self.macros.stopRecording()
        entry = self.session.entry
        before = set(self.session.backups()) if not entry.demo else set()
        count = len(self.session.changes())
        ok, steps = self._write("Writing to the mouse…", "Writing failed", self.session.commit)
        if not ok:
            return
        saved = sorted(set(self.session.backups()) - before)
        if not entry.demo and entry.spec.support != "verified":
            self._backed_up.add(entry.spec.id)
        for step in steps:
            self.log(f"  {step.describe()}", "plan")
        text = f"{count} change{'s' if count != 1 else ''} written to {entry.spec.name}." \
            if firmware else f"{count} software binding change{'s' if count != 1 else ''} " \
            "saved; the QindaMouse input service picks them up."
        if saved:
            text += f" Backup saved first: {saved[0].name}."
            self._rebuild_backups()
        self.log(text)
        self.notified.emit("success", "Applied", text)
        self.after_edit()
        self.software.refreshService()

    def _write(self, busy_text: str, failure: str, call):
        """Run a write behind the busy state: (True, result), or (False, None) once
        the gate prompt or an error message has been shown."""
        self._set_busy(True, busy_text)
        try:
            result = call(self._progress)
        except WriteBlocked:
            if not self._proof_blocks():
                self.gateRequested.emit()
        except NotSupported as exc:  # planned before any byte is sent
            self.report(f"{self.spec.name} cannot write this", exc)
        except Exception as exc:  # transport or driver failure mid-write
            self.report(failure, exc)
        else:
            self._set_busy(False)
            return True, result
        self._set_busy(False)
        self.after_edit()
        return False, None

    def _staging_key(self) -> tuple:
        return tuple(c.describe() for c in self.session.changes())

    @QtCore.pyqtSlot()
    def confirmWarningsAndApply(self) -> None:  # noqa: N802
        """The owner read the driver's warnings for exactly these changes."""
        self._warnings_ack = self._staging_key()
        self.apply()

    @QtCore.pyqtSlot()
    def enableExperimentalAndApply(self) -> None:  # noqa: N802
        self.setExperimental(True)
        self.apply()

    def _progress(self, index: int, total: int, label: str) -> None:
        self._set_busy(True, label or "Writing…", index + 1, total)

    def _set_busy(self, active: bool, text: str = "", value: int = 0, total: int = 0) -> None:
        self._busy = {"active": active, "text": text, "value": value, "total": total}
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
                    image = json.loads(path.read_text(encoding="utf-8"))["image"]
                    restorable = image.get("restore_supported") is not False
                    partial = bool(image.get("partial"))
                    reason = "" if restorable else "Readable fields only; restoration is unavailable."
                except OSError:
                    continue
                except (ValueError, KeyError, TypeError, AttributeError):
                    restorable, partial = False, False
                    reason = "The backup file cannot be read."
                rows.append({"path": str(path), "name": path.name, "date": stamp,
                             "restoreSupported": restorable, "partial": partial,
                             "restoreReason": reason})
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
            if not self._proof_blocks():
                self.gateRequested.emit()
            return
        ok, _ = self._write("Restoring backup…", "Restore failed",
                            lambda progress: self.session.restore_backup(Path(path)))
        if not ok:
            return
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

    # -- factory settings and operations -------------------------------------------
    @QtCore.pyqtProperty("QVariantList", notify=deviceChanged)
    def operations(self):
        return [{"id": op.id, "label": op.label, "description": op.description,
                 "confirm": op.confirm, "icon": op.icon} for op in self.session.operations()]

    @QtCore.pyqtSlot()
    def stageFactoryDefaults(self) -> None:  # noqa: N802
        try:
            self.session.stage_factory_defaults()
        except Exception as exc:
            self.report("Factory settings", exc)
            return
        self.log("Factory settings staged; review and Apply to write them")
        self.after_edit()

    @QtCore.pyqtSlot(str)
    def runOperation(self, op_id: str) -> None:  # noqa: N802
        entry = self.session.entry
        if entry is None or self._busy["active"]:
            return
        label = next((op.label for op in self.session.operations() if op.id == op_id), op_id)
        if not self._gate_allows():
            if not self._proof_blocks():
                self.message.emit("warning", label, "Allow experimental writes for this mouse "
                                  "first (Writes, above).")
            return
        before = set(self.session.backups()) if not entry.demo else set()
        ok, result = self._write(f"{label}…", f"{label} failed",
                                 lambda progress: self.session.run_operation(op_id, progress))
        if not ok:
            return
        if not entry.demo and entry.spec.support != "verified":
            self._backed_up.add(entry.spec.id)
        if set(self.session.backups()) - before:
            self._rebuild_backups()
        self.log(result)
        self.notified.emit("success", label, result)
        self.deviceChanged.emit()
        self.after_edit()

    # -- live status -----------------------------------------------------------
    def _poll_status(self) -> None:
        driver = self.session.driver
        if driver is None or self._busy["active"] or time.monotonic()<self._status_retry:
            return
        try:
            raw = driver.status() or {}
        except Exception as exc:
            self._status_failures+=1
            self._status_retry=time.monotonic()+min(30,2**min(self._status_failures,5))
            if self._status_failures==1:self.log(f"Status temporarily unavailable; retrying: {exc}","error")
            return
        if self._status_failures:self.log("Live status connection recovered")
        self._status_failures=0
        self._status_retry=0.0
        if raw.get('configuration_changed'):
            if not self.session.changes():
                key=self.currentKey
                if time.monotonic()>=self._connect_retry.get(key,(0,0))[0]:
                    self._connect_device(key,automatic=True)
                return
            if not self._configuration_notice:
                self._configuration_notice=True
                self.log('Onboard profile changed. Staged edits are retained; '
                         'discard them to load the new profile.')
        status = present.live_status(raw, self.session.device_config)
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
        self.software._timer.stop()
        app = QtCore.QCoreApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        self.session.disconnect()

