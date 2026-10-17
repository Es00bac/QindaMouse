"""Software ("Run by QindaMouse") bindings in the QindaMouse scene.

``SoftwareEditor`` edits the selected button's host binding for all
applications or one application profile (``scope``), manages the application
profiles, and reports the input service's state for the Device page. Every
edit is staged through ``MouseSession`` (one undo step each); Apply saves
the file, and writes to the mouse only when a firmware binding had to change.
"""
from __future__ import annotations

import shlex
import dataclasses

from PyQt6 import QtCore

from .. import actions as act
from .. import software as sw
from ..input import status
from ..model import MacroEvent
from venus_qml_models import DictListModel
from . import present

SERVICE_MS = 3000


class SoftwareEditor(QtCore.QObject):
    changed = QtCore.pyqtSignal()
    serviceChanged = QtCore.pyqtSignal()

    def __init__(self, backend) -> None:
        super().__init__(backend)
        self._b = backend
        self._scope = ""
        self._macro_id = -1
        # Host properties also depend on ButtonEditor selection and layer.
        # Forward its notification without staging an edit or rebuilding models.
        self._b.buttons.changed.connect(self.changed.emit)
        self.events_model = DictListModel(
            ["row", "kind", "code", "down", "delay", "label", "icon"], self)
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
        self._macro_id = -1
        self.refreshService()

    def refresh(self) -> None:
        if self._scope and (self._software is None or self._software.app(self._scope) is None):
            self._scope = ""
        self._refresh_macro()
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
        if software is None or spec is None or not button or self._b.buttons.layer:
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
        return present.host_groups(spec, True) if spec is not None else []

    @QtCore.pyqtProperty("QVariantList", notify=changed)
    def library(self):
        software = self._software
        if software is None:
            return []
        saved = self._session.software_saved
        return [{"id": mid, "text": f"{mid + 1} · {m.name}" if m.name else f"Macro {mid + 1}",
                 "name": m.name, "count": len(m.events),
                 "changed": saved is None or saved.macros.get(mid) != m}
                for mid, m in sorted(software.macros.items())]

    # -- QML: host macro library ------------------------------------------------------
    def _macro(self):
        return self._software.macros.get(self._macro_id) if self._software else None

    def _refresh_macro(self) -> None:
        library = self._software.macros if self._software else {}
        if self._macro_id not in library:
            self._macro_id = min(library, default=-1)
        macro = self._macro()
        rows = []
        for i, event in enumerate(macro.events if macro else ()):
            called = library.get(event.code) if event.kind == "macro" else None
            label = (f"Macro {event.code + 1}" + (f" · {called.name}" if called and called.name else "")) \
                if event.kind == "macro" else present.macro_event_label(event.kind, event.code)
            rows.append({"row": i, "kind": event.kind, "code": event.code, "down": event.down,
                         "delay": event.delay_ms, "label": label,
                         "icon": "layers" if event.kind == "macro" else
                                 present.macro_event_icon(event.kind, event.code)})
        if self.events_model.count == len(rows):
            for i, row in enumerate(rows):
                if self.events_model.rows[i] != row:
                    self.events_model.update_row(i, **{k: v for k, v in row.items() if k != "row"})
        else:
            self.events_model.set_rows(rows)

    @QtCore.pyqtProperty(QtCore.QObject, constant=True)
    def eventsModel(self):  # noqa: N802
        return self.events_model

    @QtCore.pyqtProperty("QVariantMap", notify=changed)
    def macroState(self):  # noqa: N802
        macro, software = self._macro(), self._software
        users = []
        if software:
            for button, action in self._session._all_software_actions():
                if action["kind"] == "host-macro" and action["macro"] == self._macro_id:
                    users.append(button)
            users += [f"Macro {mid + 1}" for mid, m in software.macros.items()
                      if any(e.kind == "macro" and e.code == self._macro_id for e in m.events)]
        saved = self._session.software_saved
        return {"id": self._macro_id, "exists": macro is not None,
                "name": macro.name if macro else "", "count": len(macro.events) if macro else 0,
                "totalMs": sum(e.delay_ms for e in macro.events) if macro else 0,
                "maxDelay": sw.MAX_DELAY_MS, "usedBy": users,
                "changed": macro is not None and (saved is None or
                             saved.macros.get(self._macro_id) != macro)}

    @QtCore.pyqtSlot(int)
    def selectMacro(self, macro_id: int) -> None:  # noqa: N802
        if self._software and macro_id in self._software.macros and macro_id != self._macro_id:
            self._macro_id = macro_id
            self.refresh()

    @QtCore.pyqtSlot()
    def newMacro(self) -> None:  # noqa: N802
        macro_id = self._session.new_host_macro_id()
        if self._stage(lambda: self._session.set_host_macro(macro_id, sw.HostMacro(f"Macro {macro_id + 1}"))):
            self._macro_id = macro_id
            self.refresh()

    @QtCore.pyqtSlot()
    def deleteMacro(self) -> None:  # noqa: N802
        if self._macro() is not None:
            self._stage(lambda: self._session.set_host_macro(self._macro_id, None))

    def _stage_macro(self, events, name=None) -> bool:
        macro = self._macro()
        if macro is None:
            return False
        candidate = sw.HostMacro(macro.name if name is None else name, events)
        return candidate != macro and self._stage(
            lambda: self._session.set_host_macro(self._macro_id, candidate))

    @QtCore.pyqtSlot(str)
    def setMacroName(self, name: str) -> None:  # noqa: N802
        macro = self._macro()
        if macro:
            self._stage_macro(list(macro.events), name)

    @QtCore.pyqtSlot(str, int, str, int, int, int)
    def addEvent(self, kind: str, code: int, action: str, hold: int, delay: int, at: int) -> None:  # noqa: N802
        macro = self._macro()
        if macro is None:
            return
        events = list(macro.events)
        at = len(events) if at < 0 else min(max(0, at), len(events))
        if kind == "delay":
            added = [MacroEvent("delay", 0, True, delay)]
        elif kind == "macro":
            added = [MacroEvent("macro", code, True, delay)]
        elif action == "tap":
            added = [MacroEvent(kind, code, True, hold), MacroEvent(kind, code, False, delay)]
        else:
            added = [MacroEvent(kind, code, action == "press", delay)]
        self._stage_macro(events[:at] + added + events[at:])

    @QtCore.pyqtSlot(int, result="QVariantMap")
    def eventAt(self, row: int):  # noqa: N802
        macro = self._macro()
        if macro is None or not 0 <= row < len(macro.events):
            return {}
        event = macro.events[row]
        return {"kind": event.kind, "code": event.code, "down": event.down, "delay": event.delay_ms}

    @QtCore.pyqtSlot(int, str, int, bool, int)
    def replaceEvent(self, row: int, kind: str, code: int, down: bool, delay: int) -> None:  # noqa: N802
        macro = self._macro()
        if macro and 0 <= row < len(macro.events):
            events = list(macro.events)
            events[row] = MacroEvent(kind, code, down, delay)
            self._stage_macro(events)

    @QtCore.pyqtSlot(int)
    def deleteEvent(self, row: int) -> None:  # noqa: N802
        macro = self._macro()
        if macro and 0 <= row < len(macro.events):
            events = list(macro.events)
            del events[row]
            self._stage_macro(events)

    @QtCore.pyqtSlot(int, int)
    def moveEvent(self, row: int, delta: int) -> None:  # noqa: N802
        macro = self._macro()
        if macro and 0 <= row < len(macro.events) and 0 <= row + delta < len(macro.events):
            events = list(macro.events)
            events.insert(row + delta, events.pop(row))
            self._stage_macro(events)

    @QtCore.pyqtSlot(int, int)
    def setDelay(self, row: int, delay: int) -> None:  # noqa: N802
        macro = self._macro()
        if macro and 0 <= row < len(macro.events):
            events = list(macro.events)
            events[row] = dataclasses.replace(events[row], delay_ms=delay)
            self._stage_macro(events)

    @QtCore.pyqtSlot()
    def clearMacro(self) -> None:  # noqa: N802
        if self._macro():
            self._stage_macro([])

    # -- QML: editing ---------------------------------------------------------------------
    def _set(self, action) -> bool:
        """Stage ``action`` for the selected button. It may be a callable that
        builds it, so a validation error (a program with too many arguments,
        a NUL) is reported by the staging error handling instead of escaping
        the Qt slot."""
        button = self._b.buttons.selected
        if self._b.buttons.layer:
            return False
        if not button:
            return False
        build = action if callable(action) else (lambda: action)
        return self._stage(lambda: self._session.set_software_binding(
            button, build(), self._scope or None))

    @QtCore.pyqtSlot(str)
    def setKind(self, kind: str) -> None:  # noqa: N802
        if self._b.buttons.layer:
            return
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
            action = lambda: act.make(kind)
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
        try:
            if param.type == "choice" or param.type == "text":
                action[name] = str(value)
            else:
                action[name] = int(round(float(value)))
        except (ValueError, TypeError, OverflowError) as exc:
            self._b.report("Software binding", exc)
            self.changed.emit()
            return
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
            self._set(lambda: act.make("command", argv=argv))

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

    @QtCore.pyqtProperty(str, notify=changed)
    def commandText(self):  # noqa: N802
        return self.commandLine()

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
        new_app = new_app.strip()
        if not new_app or new_app == app:
            return
        previous_scope = self._scope
        if self._scope == app:
            self._scope = new_app
        if not self._stage(lambda: self._session.update_app_profile(app, new_app=new_app)):
            self._scope = previous_scope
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
