"""Button and tuning editors of the QindaMouse scene.

``ButtonEditor`` holds the selected button, the visible art view, the
binding map the callouts and the art read, and the key capture.
``TuningEditor`` presents DPI, polling and lighting for the profile being
edited. Both stage every change through ``MouseSession`` and then call
``backend.after_edit`` so the plan, undo and the other editors follow.
"""
from __future__ import annotations

import copy

from PyQt6 import QtCore, QtGui

import venus_keys                       # Qt key event -> HID name (numpad, right-hand mods)
import venus_protocol as vp             # HID name -> usage, US-layout text -> usage

from .. import actions as act
from .. import art
from ..model import DpiConfig, DpiStage, ZoneState
from . import present


def qt_key_usage(event: QtGui.QKeyEvent) -> int | None:
    """The HID usage a non-modifier key press binds to, or None."""
    if event.key() == QtCore.Qt.Key.Key_Backtab:
        return vp.HID_KEY_USAGE["Tab"]
    name = venus_keys.hid_name_for_event(event)
    if name in vp.HID_KEY_USAGE:
        return vp.HID_KEY_USAGE[name]
    text = event.text()               # Shift+1 arrives as Key_Exclam; its text is "!"
    if len(text) == 1 and text in vp.ASCII_TO_HID:
        return vp.ASCII_TO_HID[text][0]
    return None


def qt_mods(modifiers) -> int:
    flags = QtCore.Qt.KeyboardModifier
    bits = 0
    for flag, bit in ((flags.ControlModifier, act.MOD_CTRL), (flags.ShiftModifier, act.MOD_SHIFT),
                      (flags.AltModifier, act.MOD_ALT), (flags.MetaModifier, act.MOD_GUI)):
        if modifiers & flag:
            bits |= bit
    return bits


def _hex(rgb) -> str:
    return "" if rgb is None else "#%02x%02x%02x" % tuple(rgb)


def _rgb(color: QtGui.QColor) -> tuple[int, int, int]:
    return (color.red(), color.green(), color.blue())


def svg_bounds(art_id: str):
    """Element id -> [x, y, w, h] from QtSvg (exact for curves and arcs)."""
    from PyQt6 import QtSvg
    import xml.etree.ElementTree as ET
    from copy import deepcopy
    root=ET.parse(art.ART_DIR / f"{art_id}.svg").getroot()
    renderer = QtSvg.QSvgRenderer(ET.tostring(root))
    by_view={}

    def bounds(element_id: str,view: str | None=None):
        active=renderer
        if view is not None:
            if view not in by_view:
                fragment=ET.Element(root.tag,root.attrib)
                group=next(g for g in root.iter(art.SVG_NS+'g') if g.get('id')=='view-'+view)
                fragment.append(deepcopy(group))
                by_view[view]=QtSvg.QSvgRenderer(ET.tostring(fragment))
            active=by_view[view]
        if not active.elementExists(element_id):
            return None
        r = active.boundsOnElement(element_id)
        return [r.x(), r.y(), r.width(), r.height()]
    return bounds


class ButtonEditor(QtCore.QObject):
    changed = QtCore.pyqtSignal()
    captureChanged = QtCore.pyqtSignal()
    pulsed = QtCore.pyqtSignal(str)          # a button whose binding just changed

    def __init__(self, backend) -> None:
        super().__init__(backend)
        self._b = backend
        self._bindings: dict = {}
        self._selected = ""
        self._layer = ""                     # "" base bindings, else a spec layer id
        self._view = ""
        self._capturing = False
        self._capture_host = False         # the capture edits the software binding
        self._pending_mod: int | None = None

    def reset_for_device(self) -> None:
        spec = self._b.spec
        self.endCapture()
        first = spec.buttons[0] if spec and spec.buttons else None
        self._selected = first.id if first else ""
        self._layer = ""
        names = [v["name"] for v in self._b.views]
        self._view = first.view if first and first.view in names else (names[0] if names else "")

    def refresh(self, pulse: str = "") -> None:
        s, spec = self._b.session, self._b.spec
        self._bindings = (present.binding_map(spec, s.staged, s.device_config, self._b.edit_profile,
                                              self._layer, software=s.software,
                                              saved=s.software_saved, scope=self._b.software.scope)
                          if spec is not None and s.staged is not None else {})
        self.changed.emit()
        if pulse:
            self.pulsed.emit(pulse)

    def _key(self, button_id: str | None = None) -> str:
        """The binding key of a button in the layer being edited."""
        button_id = button_id or self._selected
        return f"{button_id}@{self._layer}" if self._layer else button_id

    def _action(self, button_id: str | None = None) -> dict:
        staged = self._b.session.staged
        action = staged.profile(self._b.edit_profile).buttons.get(self._key(button_id))
        return act.normalize(action or {"kind": "default"})

    # -- QML -----------------------------------------------------------------
    @QtCore.pyqtProperty("QVariantMap", notify=changed)
    def bindings(self):
        return self._bindings

    @QtCore.pyqtProperty(str, notify=changed)
    def selected(self):
        return self._selected

    @QtCore.pyqtProperty("QVariantMap", notify=changed)
    def selection(self):
        binding = self._bindings.get(self._selected)
        if not binding:
            return {"id": ""}
        return dict(binding, action=self._action())

    @QtCore.pyqtProperty(str, notify=changed)
    def view(self):
        return self._view

    @QtCore.pyqtProperty(str, notify=changed)
    def layer(self):
        return self._layer

    @QtCore.pyqtSlot(str)
    def setLayer(self, layer: str) -> None:  # noqa: N802
        spec = self._b.spec
        if layer == self._layer or spec is None or (
                layer and layer not in {l.id for l in spec.layers}):
            return
        self.endCapture()
        self._layer = layer
        self.refresh()

    @QtCore.pyqtProperty(bool, notify=captureChanged)
    def capturing(self):
        return self._capturing

    @QtCore.pyqtSlot(str)
    def select(self, button_id: str) -> None:
        if button_id not in self._bindings or button_id == self._selected:
            return
        self.endCapture()
        self._selected = button_id
        view = self._bindings[button_id]["view"]
        current=next((v for v in self._b.views if v['name']==self._view),None)
        if current and button_id in current['buttons']:
            pass
        elif any(v["name"] == view for v in self._b.views):
            self._view = view
        self.changed.emit()

    @QtCore.pyqtSlot(str)
    def setView(self, name: str) -> None:  # noqa: N802
        if name != self._view and any(v["name"] == name for v in self._b.views):
            self._view = name
            self.changed.emit()

    @QtCore.pyqtSlot(str)
    def setKind(self, kind: str) -> None:  # noqa: N802
        if not self._selected or self._action()["kind"] == kind:
            return
        default = self._b.spec.binding_default(self._key())
        if default["kind"] == kind:
            action = dict(default)
        elif kind == "macro":
            action = act.make("macro", slot=self._b.macros.slot)
        else:
            action = act.make(kind)
        self._stage(action)

    @QtCore.pyqtSlot(str, "QVariant")
    def setParam(self, name: str, value) -> None:  # noqa: N802
        if not self._selected:
            return
        action = dict(self._action())
        param = next((p for p in act.ACTION_KINDS[action["kind"]].params if p.name == name), None)
        if param is None:
            return
        action[name] = str(value) if param.type == "choice" else int(round(float(value)))
        self._stage(action)

    @QtCore.pyqtSlot(int)
    def toggleMod(self, bit: int) -> None:  # noqa: N802
        action = self._action()
        if action["kind"] in ("key", "chord"):
            self.setParam("mods", action["mods"] ^ bit)

    @QtCore.pyqtSlot()
    def reset(self) -> None:
        if self._selected:
            self._stage(dict(self._b.spec.binding_default(self._key())))

    @QtCore.pyqtSlot(str, int, str)
    def assignMacro(self, button_id: str, slot: int, mode: str) -> None:  # noqa: N802
        self._stage(act.make("macro", slot=slot, mode=mode or "once"), button_id)

    def _stage(self, action: dict, button_id: str | None = None) -> None:
        button_id = button_id or self._selected
        session = self._b.session
        try:
            new = act.normalize(action)
            if new == self._action(button_id):
                return
            session.set_binding(self._key(button_id), new, self._b.edit_profile)
        except Exception as exc:  # SessionError / ActionError: not encodable here
            self._b.report("Binding", exc)
            return
        self._b.after_edit(pulse=button_id)

    # -- key capture -----------------------------------------------------------
    @QtCore.pyqtSlot()
    def beginCapture(self) -> None:  # noqa: N802
        if self._selected and not self._capturing:
            self._capturing, self._pending_mod, self._capture_host = True, None, False
            self.captureChanged.emit()

    @QtCore.pyqtSlot()
    def beginHostCapture(self) -> None:  # noqa: N802
        """Capture a key combination for the software binding (any key, any modifier)."""
        self.beginCapture()
        self._capture_host = self._capturing

    @QtCore.pyqtSlot()
    def endCapture(self) -> None:  # noqa: N802
        if self._capturing:
            self._capturing, self._pending_mod, self._capture_host = False, None, False
            self.captureChanged.emit()

    def _stage_key(self, usage: int, mods: int) -> None:
        if self._capture_host:
            self._b.software.stage_key(usage, mods)
        else:
            self._stage(act.make("key", usage=usage, mods=mods))

    def capture_key(self, event: QtGui.QKeyEvent, down: bool) -> bool:
        """One key combination; a modifier pressed and released alone binds itself."""
        modifier = venus_keys.modifier_name_for_event(event)
        if modifier:
            usage = vp.HID_KEY_USAGE.get(modifier)
            if down:
                self._pending_mod = usage
            elif usage is not None and self._pending_mod == usage:
                self._stage_key(usage, 0)
                self.endCapture()
            return True
        if not down:
            return True
        usage = qt_key_usage(event)
        if usage is None:
            self._b.notified.emit("warning", "Key not available",
                                  "That key has no USB keyboard code a mouse can send.")
            return True
        self._stage_key(usage, qt_mods(event.modifiers()))
        self.endCapture()
        return True


class TuningEditor(QtCore.QObject):
    changed = QtCore.pyqtSignal()

    def __init__(self, backend) -> None:
        super().__init__(backend)
        self._b = backend
        self._dpi: dict = {"supported": False}
        self._polling: dict = {"supported": False}
        self._lighting: dict = {"zones": []}
        self._settings: list = []

    def _ready(self) -> bool:
        return self._b.spec is not None and self._b.session.staged is not None

    def _profiles(self):
        s = self._b.session
        p = self._b.edit_profile
        return s.staged.profile(p), s.device_config.profile(p)

    def refresh(self) -> None:
        spec = self._b.spec
        if not self._ready():
            self._dpi, self._polling, self._lighting = ({"supported": False},
                                                        {"supported": False}, {"zones": []})
            self._settings = []
            self.changed.emit()
            return
        now, old = self._profiles()
        d = spec.dpi
        if d is not None and now.dpi is not None:
            stages = [{"index": i, "x": st.x, "y": st.x if st.y is None else st.y,
                       "linked": st.y is None, "color": _hex(st.color), "enabled": st.enabled,
                       "active": i == now.dpi.active} for i, st in enumerate(now.dpi.stages)]
            self._dpi = {"supported": True, "min": d.min, "max": d.max, "step": d.step,
                         "maxStages": d.stages, "perAxis": d.per_axis,
                         "stageColors": d.stage_colors, "stages": stages,
                         "active": now.dpi.active, "changed": now.dpi != old.dpi,
                         "enabledCount": sum(1 for s in now.dpi.stages if s.enabled)}
        else:
            self._dpi = {"supported": False}
        self._polling = {"supported": bool(spec.polling), "rates": list(spec.polling),
                         "known": now.polling is not None, "current": now.polling or 0,
                         "changed": now.polling != old.polling}
        zones = []
        for z in spec.zones:
            state = now.lighting.get(z.id) or ZoneState(mode=z.modes[0])
            zones.append({
                "id": z.id, "label": z.label, "mode": state.mode, "color": _hex(state.color),
                "brightness": state.brightness, "speed": state.speed,
                "modes": [{"value": m, "text": present.MODE_LABELS.get(m, m.title()),
                           "iconName": present.MODE_ICONS.get(m, "sun")} for m in z.modes],
                "hasColor": z.color and z.mode_colors.get(state.mode) != 0,
                "hasBrightness": z.brightness, "hasSpeed": z.speed,
                "maxColors": max(1, z.mode_colors.get(state.mode, z.colors)),
                "colors": [_hex(c) for c in state.colors],
                "direction": state.direction or (z.directions[0] if z.directions else ""),
                "directions": [{"value": d, "text": present.DIRECTION_LABELS.get(d, d.title())}
                               for d in z.directions],
                "animated": state.mode in present.ANIMATED_MODES,
                "changed": state != old.lighting.get(z.id)})
        self._lighting = {"zones": zones}
        s = self._b.session
        self._settings = present.setting_rows(spec, s.staged.settings, s.device_config.settings,
                                              now.settings, old.settings)
        self.changed.emit()

    @QtCore.pyqtProperty("QVariantMap", notify=changed)
    def dpi(self):
        return self._dpi

    @QtCore.pyqtProperty("QVariantMap", notify=changed)
    def polling(self):
        return self._polling

    @QtCore.pyqtProperty("QVariantMap", notify=changed)
    def lighting(self):
        return self._lighting

    @QtCore.pyqtProperty("QVariantList", notify=changed)
    def settings(self):
        return self._settings

    @QtCore.pyqtSlot(str, "QVariant")
    def setSetting(self, setting_id: str, value) -> None:  # noqa: N802
        if not self._ready():
            return
        try:
            setting = self._b.spec.setting(setting_id)
        except KeyError:
            return
        if setting.type == "bool":
            value = bool(value)
        elif setting.type == "text":
            value = str(value)
        elif setting.type == "range" or (setting.type == "choice" and
                                         isinstance(setting.choices[0][0], int)):
            value = int(round(float(value)))
        if setting.scope == "profile":
            now = self._profiles()[0].settings
        else:
            now = self._b.session.staged.settings
        if now.get(setting_id, setting.default) == value and setting_id in now:
            return
        self._commit(setting.label, lambda: self._b.session.set_setting(
            setting_id, value, self._b.edit_profile))

    def _commit(self, what: str, call) -> None:
        try:
            call()
        except Exception as exc:  # SessionError: outside the spec's range
            self._b.report(what, exc)
            self.changed.emit()     # snap the editor back to the staged value
            return
        self._b.after_edit()

    # -- DPI -------------------------------------------------------------------
    def _snap(self, value: float) -> int:
        d = self._b.spec.dpi
        steps = int((float(value) - d.min) / d.step + 0.5)
        return int(min(max(d.min + steps * d.step, d.min), d.max - (d.max - d.min) % d.step))

    def _edit_dpi(self, change) -> None:
        if not self._ready():
            return
        now, _ = self._profiles()
        if now.dpi is None:
            return
        dpi: DpiConfig = copy.deepcopy(now.dpi)
        change(dpi)
        if dpi != now.dpi:
            self._commit("DPI", lambda: self._b.session.set_dpi(dpi, self._b.edit_profile))

    @QtCore.pyqtSlot(int, float)
    def setDpiValue(self, index: int, value: float) -> None:  # noqa: N802
        def change(dpi):
            if 0 <= index < len(dpi.stages):
                dpi.stages[index].x = self._snap(value)
        self._edit_dpi(change)

    @QtCore.pyqtSlot(int, float)
    def setDpiY(self, index: int, value: float) -> None:  # noqa: N802
        def change(dpi):
            if 0 <= index < len(dpi.stages):
                dpi.stages[index].y = self._snap(value)
        self._edit_dpi(change)

    @QtCore.pyqtSlot(int, bool)
    def setDpiLinked(self, index: int, linked: bool) -> None:  # noqa: N802
        def change(dpi):
            if 0 <= index < len(dpi.stages):
                stage = dpi.stages[index]
                stage.y = None if linked else stage.x
        self._edit_dpi(change)

    @QtCore.pyqtSlot(int, bool)
    def setDpiEnabled(self, index: int, enabled: bool) -> None:  # noqa: N802
        def change(dpi):
            if 0 <= index < len(dpi.stages):
                dpi.stages[index].enabled = enabled
                if not enabled and dpi.active == index:
                    dpi.active = next((i for i, s in enumerate(dpi.stages) if s.enabled), 0)
        self._edit_dpi(change)

    @QtCore.pyqtSlot(int)
    def setDpiCount(self, count: int) -> None:  # noqa: N802
        if not self._ready() or self._b.spec.dpi is None:
            return
        limit = self._b.spec.dpi.stages

        def change(dpi):
            n = max(1, min(count, limit))
            while len(dpi.stages) < n:
                last = dpi.stages[-1].x if dpi.stages else self._b.spec.dpi.min
                dpi.stages.append(DpiStage(self._snap(min(last * 2, self._b.spec.dpi.max))))
            for i, stage in enumerate(dpi.stages):
                stage.enabled = i < n
            if dpi.active >= n:
                dpi.active = n - 1
        self._edit_dpi(change)

    @QtCore.pyqtSlot(int)
    def setDpiActive(self, index: int) -> None:  # noqa: N802
        def change(dpi):
            if 0 <= index < len(dpi.stages):
                dpi.active = index
                dpi.stages[index].enabled = True
        self._edit_dpi(change)

    @QtCore.pyqtSlot(int, QtGui.QColor)
    def setDpiColor(self, index: int, color: QtGui.QColor) -> None:  # noqa: N802
        def change(dpi):
            if 0 <= index < len(dpi.stages):
                dpi.stages[index].color = _rgb(color)
        self._edit_dpi(change)

    # -- polling ---------------------------------------------------------------
    @QtCore.pyqtSlot(int)
    def setPolling(self, hz: int) -> None:  # noqa: N802
        if not self._ready():
            return
        now, _ = self._profiles()
        if hz != now.polling:
            self._commit("Polling rate",
                         lambda: self._b.session.set_polling(int(hz), self._b.edit_profile))

    # -- lighting --------------------------------------------------------------
    def _edit_zone(self, zone_id: str, **fields) -> None:
        if not self._ready():
            return
        now, _ = self._profiles()
        zone = next((z for z in self._b.spec.zones if z.id == zone_id), None)
        if zone is None:
            return
        state = copy.deepcopy(now.lighting.get(zone_id) or ZoneState(mode=zone.modes[0]))
        for name, value in fields.items():
            setattr(state, name, value)
        if state != now.lighting.get(zone_id):
            self._commit("Lighting", lambda: self._b.session.set_zone(zone_id, state,
                                                                      self._b.edit_profile))

    @QtCore.pyqtSlot(str, str)
    def setZoneMode(self, zone_id: str, mode: str) -> None:  # noqa: N802
        self._edit_zone(zone_id, mode=mode)

    @QtCore.pyqtSlot(str, QtGui.QColor)
    def setZoneColor(self, zone_id: str, color: QtGui.QColor) -> None:  # noqa: N802
        self._edit_zone(zone_id, color=_rgb(color))

    @QtCore.pyqtSlot(str, int)
    def setZoneBrightness(self, zone_id: str, value: int) -> None:  # noqa: N802
        self._edit_zone(zone_id, brightness=max(0, min(100, int(value))))

    @QtCore.pyqtSlot(str, int)
    def setZoneSpeed(self, zone_id: str, value: int) -> None:  # noqa: N802
        self._edit_zone(zone_id, speed=max(0, min(100, int(value))))

    @QtCore.pyqtSlot(str, str)
    def setZoneDirection(self, zone_id: str, direction: str) -> None:  # noqa: N802
        self._edit_zone(zone_id, direction=direction)

    @QtCore.pyqtSlot(str, int, QtGui.QColor)
    def setZoneExtraColor(self, zone_id: str, index: int, color: QtGui.QColor) -> None:  # noqa: N802
        """Colour ``index`` + 2 of a multi-colour effect (index 0 is the second)."""
        if not self._ready():
            return
        zone = next((z for z in self._b.spec.zones if z.id == zone_id), None)
        if zone is None:
            return
        now, _ = self._profiles()
        state = now.lighting.get(zone_id) or ZoneState(mode=zone.modes[0])
        if not 0 <= index < zone.mode_colors.get(state.mode, zone.colors) - 1:
            return
        colors = list(state.colors)
        while len(colors) <= index:
            colors.append(state.color)
        colors[index] = _rgb(color)
        self._edit_zone(zone_id, colors=tuple(colors))
