"""Differences between two configs, shared by drivers' ``plan`` and the UI."""
from __future__ import annotations

from dataclasses import dataclass

from . import actions as act
from .model import MouseConfig


@dataclass(frozen=True)
class Change:
    kind: str          # button, dpi, polling, zone, setting, macro, active-profile
    profile: int       # -1 for device-wide changes
    key: str           # button id, zone id, setting id, macro slot ("" otherwise)
    old: object
    new: object

    def describe(self, spec=None) -> str:
        where = f"profile {self.profile + 1}: " if self.profile >= 0 and spec \
            and spec.profiles > 1 else ""
        if self.kind == "button":
            label = self.key
            if spec is not None:
                try:
                    label = spec.button(self.key).label
                except KeyError:
                    pass
            return f"{where}{label} -> {act.describe(self.new)}"
        if self.kind == "dpi":
            stages = "/".join(str(s.x) for s in self.new.stages if s.enabled)
            return f"{where}DPI stages {stages}"
        if self.kind == "polling":
            return f"{where}polling {self.new} Hz"
        if self.kind == "zone":
            return f"{where}lighting {self.key}: {self.new.mode}"
        if self.kind == "setting":
            label, value = self.key, str(self.new)
            if spec is not None:
                try:
                    setting = spec.setting(self.key)
                    label, value = setting.label, setting.text(self.new)
                except KeyError:
                    pass
            return f"{where}{label}: {value}"
        if self.kind == "macro":
            name = getattr(self.new, "name", "") if self.new else ""
            return f"macro {int(self.key) + 1}" + (f" '{name}'" if name else " cleared")
        if self.kind == "active-profile":
            return f"active profile {self.new + 1}"
        if self.kind in ("host-binding", "app-binding"):     # software.changes
            app, _, button = self.key.rpartition("/")
            label = button
            if spec is not None:
                try:
                    label = spec.button(button).label
                except KeyError:
                    pass
            where = f"{app}: " if app else ""
            what = act.describe(self.new) if self.new else "not run by QindaMouse"
            return f"{where}{label} -> {what}" + (" (QindaMouse)" if self.new else "")
        if self.kind == "app-profile":
            if self.new is None:
                return f"application profile {self.key} removed"
            onboard = f", onboard profile {self.new.profile + 1}" \
                if self.new.profile is not None else ""
            return f"application profile {self.key}{onboard}"
        if self.kind == "host-macro":
            name = getattr(self.new, "name", "") if self.new else ""
            return f"host macro {int(self.key) + 1}" + (f" '{name}'" if name else
                                                        "" if self.new else " deleted")
        return f"{self.kind} {self.key}"


def diff(old: MouseConfig, new: MouseConfig) -> list[Change]:
    changes: list[Change] = []
    for index, (a, b) in enumerate(zip(old.profiles, new.profiles)):
        for key in b.buttons:
            if act.normalize(a.buttons.get(key, {"kind": "default"})) != \
                    act.normalize(b.buttons[key]):
                changes.append(Change("button", index, key, a.buttons.get(key), b.buttons[key]))
        if a.dpi != b.dpi and b.dpi is not None:
            changes.append(Change("dpi", index, "", a.dpi, b.dpi))
        if a.polling != b.polling and b.polling is not None:
            changes.append(Change("polling", index, "", a.polling, b.polling))
        for zone, state in b.lighting.items():
            if a.lighting.get(zone) != state:
                changes.append(Change("zone", index, zone, a.lighting.get(zone), state))
        for key, value in b.settings.items():
            if a.settings.get(key) != value:
                changes.append(Change("setting", index, key, a.settings.get(key), value))
    for key, value in new.settings.items():
        if old.settings.get(key) != value:
            changes.append(Change("setting", -1, key, old.settings.get(key), value))
    for slot in sorted(set(old.macros) | set(new.macros)):
        if old.macros.get(slot) != new.macros.get(slot):
            changes.append(Change("macro", -1, str(slot), old.macros.get(slot),
                                  new.macros.get(slot)))
    if old.active_profile != new.active_profile:
        changes.append(Change("active-profile", -1, "", old.active_profile,
                              new.active_profile))
    return changes
