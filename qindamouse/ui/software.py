"""Software ("Run by QindaMouse") bindings in the QindaMouse scene.

``SoftwareEditor`` edits the selected button's host binding for all
applications or one application profile (``scope``), manages the application
profiles, and reports the input service's state for the Device page. Every
edit is staged through ``MouseSession`` (one undo step each); Apply saves
the file, and writes to the mouse only when a firmware binding had to change.
"""
from __future__ import annotations

import shlex

from PyQt6 import QtCore

from .. import actions as act
from .. import software as sw
from ..input import status
from . import present

SERVICE_MS = 3000


class SoftwareEditor(QtCore.QObject):
    changed = QtCore.pyqtSignal()
    serviceChanged = QtCore.pyqtSignal()

    def __init__(self, backend) -> None:
        super().__init__(backend)
        self._b = backend
        self._scope = ""
        self._service: dict = {}
        self._timer = QtCore.QTimer(self, interval=SERVICE_MS)
        self._timer.timeout.connect(self.refreshService)
        self._timer.start()

    @property
    def _session(self):
        return self._b.session

    @property
    def _software(self):
        return self._session.software

    def reset_for_device(self) -> None:
        self._scope = ""
        self.refreshService()

    def refresh(self) -> None:
        if self._scope and (self._software is None or self._software.app(self._scope) is None):
            self._scope = ""
        self.changed.emit()

    def _stage(self, call) -> bool:
        try:
            call()
        except Exception as exc:  # SessionError: not something the service can do
            self._b.report("Software binding", exc)
            self.changed.emit()
            return False
        self._b.after_edit(pulse=self._b.buttons.selected)
        return True

    # -- QML: the selected button ------------------------------------------------------
    @QtCore.pyqtProperty(str, notify=changed)
    def scope(self):
        return self._scope

    @QtCore.pyqtSlot(str)
    def setScope(self, app: str) -> None:  # noqa: N802
        if app != self._scope and (not app or (self._software and self._software.app(app))):
            self._scope = app
            self._b.buttons.endCapture()
            self._b.after_edit()

    def _current(self) -> dict | None:
        software, button = self._software, self._b.buttons.selected
        if software is None or not button:
            return None
        if self._scope:
            app = software.app(self._scope)
            return app.bindings.get(button) if app else None
        return software.bindings.get(button)

    @QtCore.pyqtProperty("QVariantMap", notify=changed)
    def selection(self):
        software, spec, button = self._software, self._b.spec, self._b.buttons.selected
        if software is None or spec is None or not button:
            return {"bound": False, "action": {"kind": ""}}
        action = self._current()
        inherited = software.bindings.get(button) if self._scope else None
        gaps = self._session.software_gaps()
        assigned = software.assigned.get(button)
        return {
            "bound": action is not None, "action": action or {"kind": ""},
            "text": present.action_text(action) if action else "",
            "inherited": present.action_text(inherited) if inherited else "",
            "gap": button in gaps,
            "assigned": present.action_text(assigned) if assigned else "",
            "hostMode": self._session.host_mode,
        }

    @QtCore.pyqtProperty("QVariantList", notify=changed)
    def groups(self):
        spec = self._b.spec
        return present.host_groups(spec, bool(self._scope)) if spec is not None else []

    @QtCore.pyqtProperty("QVariantList", notify=changed)
    def library(self):
        software = self._software
        if software is None:
            return []
        return [{"id": mid, "text": f"{mid + 1} · {m.name}" if m.name else f"Macro {mid + 1}",
                 "count": len(m.events)} for mid, m in sorted(software.macros.items())]

    # -- QML: editing ---------------------------------------------------------------------
    def _set(self, action: dict | None) -> bool:
        button = self._b.buttons.selected
        return bool(button) and self._stage(lambda: self._session.set_software_binding(
            button, action, self._scope or None))

    @QtCore.pyqtSlot(str)
    def setKind(self, kind: str) -> None:  # noqa: N802
        current = self._current()
        if current is not None and current["kind"] == kind:
            return
        if kind == "host-macro":
            if not self._software.macros:
                mid = self._session.new_host_macro_id()
                if not self._stage(lambda: self._session.set_host_macro(
                        mid, sw.HostMacro(f"Macro {mid + 1}"))):
                    return
            action = act.make("host-macro", macro=min(self._software.macros))
        else:
            action = act.make(kind)
        self._set(action)

    @QtCore.pyqtSlot(str, "QVariant")
    def setParam(self, name: str, value) -> None:  # noqa: N802
        current = self._current()
        if current is None:
            return
        param = next((p for p in act.ACTION_KINDS[current["kind"]].params if p.name == name),
                     None)
        if param is None:
            return
        action = dict(current)
        if param.type == "choice" or param.type == "text":
            action[name] = str(value)
        else:
            action[name] = int(round(float(value)))
        if action != current:
            self._set(action)

    @QtCore.pyqtSlot(int)
    def toggleMod(self, bit: int) -> None:  # noqa: N802
        current = self._current()
        if current is not None and current["kind"] == "key":
            self.setParam("mods", current["mods"] ^ bit)

    @QtCore.pyqtSlot(str)
    def setText(self, text: str) -> None:  # noqa: N802
        self.setParam("text", text)

    @QtCore.pyqtSlot(str)
    def setCommand(self, line: str) -> None:  # noqa: N802
        """``line`` is split like a shell would split words; it is never run by one."""
        current = self._current()
        try:
            argv = shlex.split(line)
        except ValueError as exc:
            self._b.report("Program", f"{exc}: check the quotes")
            self.changed.emit()
            return
        if current is not None and current["kind"] == "command" and argv != current["argv"]:
            self._set(act.make("command", argv=argv))

    def stage_key(self, usage: int, mods: int) -> None:
        self._set(act.make("key", usage=usage, mods=mods))

    @QtCore.pyqtSlot()
    def clear(self) -> None:
        if self._current() is not None:
            self._set(None)

    @QtCore.pyqtSlot(result=str)
    def commandLine(self) -> str:  # noqa: N802
        current = self._current()
        return shlex.join(current["argv"]) if current and current["kind"] == "command" else ""

    # -- QML: application profiles ----------------------------------------------------------
    @QtCore.pyqtProperty("QVariantList", notify=changed)
    def apps(self):
        software = self._software
        if software is None:
            return []
        saved = {a.app: a for a in (self._session.software_saved.apps
                                    if self._session.software_saved else ())}
        return [{"app": a.app, "name": a.name or a.app, "label": a.name,
                 "profile": -1 if a.profile is None else a.profile,
                 "count": len(a.bindings), "changed": saved.get(a.app) != a}
                for a in software.apps]

    @QtCore.pyqtProperty("QVariantList", notify=changed)
    def scopes(self):
        return [{"text": "All applications", "value": ""}] + \
            [{"text": a["name"], "value": a["app"]} for a in self.apps]

    @QtCore.pyqtProperty("QVariantList", notify=changed)
    def profileChoices(self):  # noqa: N802
        staged = self._session.staged
        count = len(staged.profiles) if staged is not None else 0
        return [{"text": "Leave it", "value": -1}] + \
            [{"text": f"Profile {i + 1}", "value": i} for i in range(count)]

    @QtCore.pyqtProperty(bool, notify=changed)
    def canSelectProfile(self):  # noqa: N802
        return bool(self._b.profiles.get("canSetActive"))

    @QtCore.pyqtSlot(str, str)
    def addApp(self, app: str, name: str) -> None:  # noqa: N802
        app = app.strip()
        if self._stage(lambda: self._session.add_app_profile(app, name)):
            self.setScope(app)

    @QtCore.pyqtSlot(str)
    def removeApp(self, app: str) -> None:  # noqa: N802
        if self._scope == app:
            self._scope = ""
        self._stage(lambda: self._session.remove_app_profile(app))

    @QtCore.pyqtSlot(str, str)
    def renameApp(self, app: str, new_app: str) -> None:  # noqa: N802
        if new_app.strip() and new_app.strip() != app and self._stage(
                lambda: self._session.update_app_profile(app, new_app=new_app)):
            if self._scope == app:
                self._scope = new_app.strip()
                self.changed.emit()

    @QtCore.pyqtSlot(str, str)
    def setAppName(self, app: str, name: str) -> None:  # noqa: N802
        entry = self._software.app(app) if self._software else None
        if entry is not None and entry.name != name.strip():
            self._stage(lambda: self._session.update_app_profile(app, name=name))

    @QtCore.pyqtSlot(str, int)
    def setAppProfile(self, app: str, index: int) -> None:  # noqa: N802
        entry = self._software.app(app) if self._software else None
        value = None if index < 0 else index
        if entry is not None and entry.profile != value:
            self._stage(lambda: self._session.update_app_profile(app, profile=value))

    # -- QML: the input service -----------------------------------------------------------------
    @QtCore.pyqtSlot()
    def refreshService(self) -> None:  # noqa: N802
        session = self._session
        entry = session.entry
        data = status.read()
        running = status.alive(data)
        events = []
        if entry is not None and not entry.demo:
            try:
                events = status.event_access(entry.node.path)
            except OSError:
                events = []
        software = session.software
        service = present.service_map(
            data, running, entry, status.uinput_access(), events,
            bool(software and software.bound()), session.software_gaps() if software else {},
            list(session.software_warnings), entry.spec if entry else None)
        if service != self._service:
            self._service = service
            self.serviceChanged.emit()

    @QtCore.pyqtProperty("QVariantMap", notify=serviceChanged)
    def service(self):
        return self._service
