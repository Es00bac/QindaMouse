"""Macro slots and the event timeline editor of the QindaMouse scene.

Each edit stages the whole slot through ``MouseSession.set_macro`` (one undo
step per edit); a recording is staged once, when it stops. Events follow the
core ``MacroEvent``: ``key`` (HID keyboard usage), ``mouse`` (HID button bit:
1 left, 2 right, 4 middle, 8 back, 16 forward), ``consumer`` (HID consumer
usage), ``scroll`` (wheel steps, positive up; mice whose spec allows it) and
``delay``; ``delay_ms`` is the pause after an event, or the pause itself for a
``delay`` event.
"""
from __future__ import annotations

import dataclasses
import time

from PyQt6 import QtCore

import venus_keys
import venus_protocol as vp
from venus_qml_models import DictListModel

from ..model import Macro, MacroEvent
from . import present
from .editors import qt_key_usage

ROLES = ["row", "kind", "code", "down", "delay", "label", "icon", "start", "hold", "lane", "stray"]
LANES = 3


class MacroEditor(QtCore.QObject):
    changed = QtCore.pyqtSignal()

    def __init__(self, backend) -> None:
        super().__init__(backend)
        self._b = backend
        self.slot = 0
        self._recording = False
        self._buffer: list[MacroEvent] = []
        self._last_ms = 0.0
        self._slots: list[dict] = []
        self._total = 0
        self.events_model = DictListModel(ROLES, self)

    @property
    def _spec(self):
        spec = self._b.spec
        return spec.macros if spec is not None else None

    def reset_for_device(self) -> None:
        self.stopRecording()
        self.slot = 0

    def _staged(self) -> Macro | None:
        staged = self._b.session.staged
        return staged.macros.get(self.slot) if staged is not None else None

    def _events(self) -> list[MacroEvent]:
        macro = self._staged()
        return (list(macro.events) if macro else []) + self._buffer

    # -- presentation ------------------------------------------------------------
    def refresh(self) -> None:
        m, s = self._spec, self._b.session
        self._slots = []
        if m is not None and s.staged is not None:
            for slot in range(m.slots):
                macro = s.staged.macros.get(slot)
                name = macro.name if macro and macro.name else ""
                self._slots.append({
                    "slot": slot, "number": slot + 1, "name": name,
                    "count": len(macro.events) if macro else 0, "used": macro is not None,
                    "changed": macro != s.device_config.macros.get(slot),
                    "text": f"{slot + 1}" + (f" · {name}" if name else "")})
        self._sync_events()
        self.changed.emit()

    def _sync_events(self) -> None:
        rows, t = [], 0
        events = self._events()
        for i, e in enumerate(events):
            label = f"Move {e.dx:+d}, {e.dy:+d}" if e.kind == "move" else \
                present.macro_event_label(e.kind, e.code)
            rows.append({"row": i, "kind": e.kind, "code": e.code, "down": e.down,
                         "delay": e.delay_ms, "label": label,
                         "icon": present.macro_event_icon(e.kind, e.code), "start": t, "hold": -1,
                         "lane": 0, "stray": False})
            t += e.delay_ms
        ends: list[int] = []                   # timeline lanes: a press takes the first free one
        held: dict[tuple, int] = {}
        for i, row in enumerate(rows):
            if row["kind"] == "delay":
                continue
            key = (row["kind"], row["code"])
            if not row["down"]:
                row["stray"] = held.get(key, 0) == 0
                held[key] = max(0, held.get(key, 0) - 1)
                continue
            held[key] = held.get(key, 0) + 1
            up = next((r for r in rows[i + 1:] if (r["kind"], r["code"]) == key and not r["down"]),
                      None)
            if up is not None:
                row["hold"] = up["start"] - row["start"]
            lane = next((n for n, end in enumerate(ends) if end <= row["start"]), len(ends))
            end = row["start"] + max(row["hold"], 1)
            ends[lane:lane + 1] = [end]
            row["lane"] = min(lane, LANES - 1)
        self._total = t
        model = self.events_model
        if model.count == len(rows):
            for i, row in enumerate(rows):     # in place keeps a focused delay field
                if model.rows[i] != row:
                    model.update_row(i, **{k: v for k, v in row.items() if k != "row"})
        else:
            model.set_rows(rows)

    @QtCore.pyqtProperty(QtCore.QObject, constant=True)
    def eventsModel(self):  # noqa: N802
        return self.events_model

    @QtCore.pyqtProperty("QVariantMap", notify=changed)
    def state(self):
        m = self._spec
        if m is None:
            return {"supported": False, "slots": [], "slot": 0}
        macro = self._staged()
        staged = self._b.session.staged
        bound = []
        if staged is not None:
            profile = staged.profile(self._b.edit_profile)
            for b in self._b.spec.buttons:
                a = profile.buttons.get(b.id) or {}
                if a.get("kind") == "macro" and a.get("slot") == self.slot:
                    bound.append(b.label)
        return {
            "supported": True, "slots": self._slots, "slot": self.slot,
            "name": macro.name if macro else "", "count": self.events_model.count,
            "capacity": m.max_events, "delays": m.delays, "nameLength": m.name_length,
            "moves": m.moves,
            "scroll": m.scroll,
            "recording": self._recording, "totalMs": self._total, "used": macro is not None,
            "changed": bool(self._slots) and self._slots[self.slot]["changed"],
            "boundTo": bound,
        }

    @QtCore.pyqtProperty(bool, notify=changed)
    def recording(self):
        return self._recording

    # -- editing -----------------------------------------------------------------
    def _stage(self, events: list[MacroEvent], name: str | None = None) -> None:
        macro = self._staged()
        name = (macro.name if macro else "") if name is None else name
        try:
            self._b.session.set_macro(self.slot, Macro(name, events) if events or name else None)
        except Exception as exc:  # SessionError: too many events for the slot
            self._b.report("Macro", exc)
            self.refresh()
            return
        self._b.after_edit()

    @QtCore.pyqtSlot(int)
    def selectSlot(self, slot: int) -> None:  # noqa: N802
        m = self._spec
        if m is not None and 0 <= slot < m.slots and slot != self.slot:
            self.stopRecording()
            self.slot = slot
            self.refresh()

    @QtCore.pyqtSlot(str)
    def setName(self, name: str) -> None:  # noqa: N802
        m, macro = self._spec, self._staged()
        name = name[:m.name_length] if m and m.name_length else ""
        if name != (macro.name if macro else ""):
            self._stage(self._events(), name)

    @QtCore.pyqtSlot(str, int, str, int, int, int)
    def addEvent(self, kind: str, code: int, action: str, hold: int, delay: int,  # noqa: N802
                 at: int) -> None:
        """``action``: tap (press + release), press or release; insert before ``at``."""
        events = self._events()
        at = len(events) if at < 0 else min(at, len(events))
        if kind == "delay":
            new = [MacroEvent("delay", 0, True, max(0, delay))]
        elif kind == "scroll":                 # one wheel step, nothing to release
            new = [MacroEvent("scroll", code, True, max(0, delay))]
        elif action == "tap":
            new = [MacroEvent(kind, code, True, max(0, hold)),
                   MacroEvent(kind, code, False, max(0, delay))]
        else:
            new = [MacroEvent(kind, code, action == "press", max(0, delay))]
        self._stage(events[:at] + new + events[at:])

    @QtCore.pyqtSlot(int, int, int, int)
    def addMove(self, dx: int, dy: int, delay: int, at: int) -> None:  # noqa: N802
        """A relative pointer move, inserted before ``at`` (-1: at the end)."""
        events = self._events()
        at = len(events) if at < 0 else min(at, len(events))
        move = MacroEvent("move", 0, True, max(0, delay), int(dx), int(dy))
        self._stage(events[:at] + [move] + events[at:])

    @QtCore.pyqtSlot(int)
    def deleteEvent(self, row: int) -> None:  # noqa: N802
        events = self._events()
        if 0 <= row < len(events):
            del events[row]
            self._stage(events)

    @QtCore.pyqtSlot(int, int)
    def moveEvent(self, row: int, delta: int) -> None:  # noqa: N802
        events = self._events()
        target = row + delta
        if 0 <= row < len(events) and 0 <= target < len(events):
            events.insert(target, events.pop(row))
            self._stage(events)

    @QtCore.pyqtSlot(int, int)
    def setDelay(self, row: int, delay: int) -> None:  # noqa: N802
        events = self._events()
        if 0 <= row < len(events) and events[row].delay_ms != delay:
            events[row] = dataclasses.replace(events[row], delay_ms=max(0, int(delay)))
            self._stage(events)

    @QtCore.pyqtSlot()
    def clear(self) -> None:
        self.stopRecording()
        if self._staged() is not None:
            self._stage([], "")

    # -- recording ---------------------------------------------------------------
    @QtCore.pyqtSlot()
    def toggleRecording(self) -> None:  # noqa: N802
        if self._recording:
            self.stopRecording()
            return
        if self._spec is None:
            return
        self._b.buttons.endCapture()
        self._recording, self._buffer, self._last_ms = True, [], 0.0
        self._b.log(f"Recording macro {self.slot + 1}: press keys, then Stop")
        self.refresh()

    @QtCore.pyqtSlot()
    def stopRecording(self) -> None:  # noqa: N802
        if not self._recording:
            return
        self._recording = False
        recorded, self._buffer = self._buffer, []
        if recorded:
            macro = self._staged()
            self._stage((list(macro.events) if macro else []) + recorded)
            self._b.log(f"Recorded {len(recorded)} events into macro {self.slot + 1}")
        else:
            self.refresh()

    def record_key(self, event, down: bool) -> bool:
        modifier = venus_keys.modifier_name_for_event(event)
        usage = vp.HID_KEY_USAGE.get(modifier) if modifier else qt_key_usage(event)
        if usage is None:
            return True
        m = self._spec
        events = self._events()
        if len(events) >= m.max_events:
            self.stopRecording()
            self._b.notified.emit("info", "Macro is full",
                                  f"A macro holds at most {m.max_events} events.")
            return True
        now = time.monotonic() * 1000
        if self._buffer and m.delays:
            last = self._buffer[-1]
            self._buffer[-1] = MacroEvent(last.kind, last.code, last.down,
                                          int(min(0xFFFF, max(1, now - self._last_ms))))
        self._buffer.append(MacroEvent("key", usage, down, 0))
        self._last_ms = now
        self.refresh()
        return True
