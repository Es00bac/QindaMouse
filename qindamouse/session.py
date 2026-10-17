"""MouseSession: the UI-independent workflow over one connected mouse.

discover -> connect -> read -> stage edits (undo/redo) -> plan -> commit.
Commit backs up non-verified devices once per session before writing.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path

from . import actions as act
from . import registry
from .diff import Change, diff
from .driver import Driver, HidNode, Operation, WriteGate, WriteStep, driver_class
from .model import (DeviceSpec, DpiConfig, Macro, MouseConfig, ZoneState, check_action,
                    config_from_dict)
from .transport import HidTransport


def _xdg(name: str, fallback: str) -> Path:
    return Path(os.environ.get(name) or Path.home() / fallback) / "qindamouse"


class SessionError(RuntimeError):
    pass


@dataclass(frozen=True)
class DeviceEntry:
    spec: DeviceSpec
    node: HidNode | None          # None: demo

    @property
    def demo(self) -> bool:
        return self.node is None

    @property
    def key(self) -> str:
        if self.node is None:
            return f"demo:{self.spec.id}"
        return f"{self.spec.id}:{self.node.path.decode(errors='replace')}"


class MouseSession:
    def __init__(self, config_dir: Path | None = None, data_dir: Path | None = None):
        self.config_dir = config_dir or _xdg("XDG_CONFIG_HOME", ".config")
        self.data_dir = data_dir or _xdg("XDG_DATA_HOME", ".local/share")
        self.gate = WriteGate(set(self._load_settings().get("experimental", [])))
        self.entry: DeviceEntry | None = None
        self.driver: Driver | None = None
        self.device_config: MouseConfig | None = None   # what the mouse holds
        self.staged: MouseConfig | None = None          # what the user edited
        self._undo: list[MouseConfig] = []
        self._redo: list[MouseConfig] = []
        self._backed_up: set[str] = set()

    # Settings --------------------------------------------------------------
    def _settings_path(self) -> Path:
        return self.config_dir / "settings.json"

    def _load_settings(self) -> dict:
        try:
            return json.loads(self._settings_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save_settings(self) -> None:
        data = self._load_settings()
        data["experimental"] = sorted(self.gate.experimental)
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self._settings_path().write_text(json.dumps(data, indent=2), encoding="utf-8")

    def set_experimental(self, device_id: str, enabled: bool) -> None:
        (self.gate.experimental.add if enabled else self.gate.experimental.discard)(device_id)
        self._save_settings()

    # Discovery -------------------------------------------------------------
    def discover(self, include_demo: bool = False) -> list[DeviceEntry]:
        entries = [DeviceEntry(s, n) for s, n in registry.match()]
        if include_demo:
            entries += [DeviceEntry(s, None) for s in registry.load_specs().values()]
        return entries

    def connect(self, entry: DeviceEntry) -> MouseConfig:
        self.disconnect()
        if entry.demo:
            driver = driver_class("demo")(entry.spec)
        else:
            driver = driver_class(entry.spec.family)(entry.spec, HidTransport(entry.node.path),
                                                     self.gate, node=entry.node)
        driver.open()
        try:
            config = driver.read()
        except Exception:
            driver.close()
            raise
        self.entry, self.driver = entry, driver
        self._set_device_config(config)
        return config

    def disconnect(self) -> None:
        if self.driver is not None:
            self.driver.close()
        self.entry = self.driver = self.device_config = self.staged = None
        self._undo.clear()
        self._redo.clear()

    def _set_device_config(self, config: MouseConfig) -> None:
        self.device_config = config
        self.staged = config.copy()
        self._undo.clear()
        self._redo.clear()

    @property
    def spec(self) -> DeviceSpec:
        if self.entry is None:
            raise SessionError("no mouse connected")
        return self.entry.spec

    # Staging -----------------------------------------------------------------
    def _edit(self) -> MouseConfig:
        if self.staged is None:
            raise SessionError("no mouse connected")
        self._undo.append(self.staged.copy())
        self._redo.clear()
        return self.staged

    def undo(self) -> bool:
        if not self._undo:
            return False
        self._redo.append(self.staged)
        self.staged = self._undo.pop()
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        self._undo.append(self.staged)
        self.staged = self._redo.pop()
        return True

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def set_binding(self, button_id: str, action: dict, profile: int | None = None) -> None:
        """``button_id`` is a button id, or "<button id>@<layer id>" for a layer."""
        self.spec.binding(button_id)           # KeyError for unknown buttons and layers
        action = act.normalize(action)
        problem = check_action(self.spec, action)
        if problem:
            raise SessionError(problem)
        self._edit().profile(profile).buttons[button_id] = action

    def set_dpi(self, dpi: DpiConfig, profile: int | None = None) -> None:
        d = self.spec.dpi
        if d is None:
            raise SessionError(f"{self.spec.name} has no DPI settings")
        enabled = [s for s in dpi.stages if s.enabled]
        if not 1 <= len(enabled) <= d.stages:
            raise SessionError(f"between 1 and {d.stages} DPI stages are needed")
        for s in dpi.stages:
            for v in (s.x, s.y if s.y is not None else s.x):
                if not d.min <= v <= d.max or (v - d.min) % d.step:
                    raise SessionError(f"{v} DPI is outside {d.min}-{d.max} in steps of {d.step}")
        self._edit().profile(profile).dpi = dpi

    def set_polling(self, hz: int, profile: int | None = None) -> None:
        if hz not in self.spec.polling:
            raise SessionError(f"{hz} Hz is not supported")
        self._edit().profile(profile).polling = hz

    def set_zone(self, zone_id: str, state: ZoneState, profile: int | None = None) -> None:
        zone = next((z for z in self.spec.zones if z.id == zone_id), None)
        if zone is None:
            raise SessionError(f"no lighting zone {zone_id!r}")
        if state.mode not in zone.modes:
            raise SessionError(f"{zone.label} has no {state.mode!r} mode")
        if state.direction and state.direction not in zone.directions:
            raise SessionError(f"{zone.label} cannot run {state.direction!r}")
        if len(state.colors) > zone.colors - 1:
            raise SessionError(f"{zone.label} takes at most {zone.colors} colours")
        self._edit().profile(profile).lighting[zone_id] = state

    def set_setting(self, setting_id: str, value, profile: int | None = None) -> None:
        try:
            setting = self.spec.setting(setting_id)
        except KeyError:
            raise SessionError(f"{self.spec.name} has no setting {setting_id!r}") from None
        problem = setting.problem(value)
        if problem:
            raise SessionError(problem)
        staged = self._edit()
        target = staged.profile(profile).settings if setting.scope == "profile" \
            else staged.settings
        target[setting_id] = value

    def stage_factory_defaults(self) -> None:
        """Stage what the vendor tool's "restore defaults" sets; Apply writes it.
        Stored macros are kept (the buttons that played them are reset)."""
        if self.driver is None:
            raise SessionError("no mouse connected")
        factory = self.driver.factory_config()
        staged = self._edit()
        factory.info = dict(staged.info)
        factory.macros = dict(staged.macros)
        self.staged = factory

    def set_macro(self, slot: int, macro: Macro | None) -> None:
        m = self.spec.macros
        if m is None or not 0 <= slot < m.slots:
            raise SessionError("no such macro slot")
        if macro is not None and len(macro.events) > m.max_events:
            raise SessionError(f"a macro holds at most {m.max_events} events")
        staged = self._edit()
        if macro is None:
            staged.macros.pop(slot, None)
        else:
            staged.macros[slot] = macro

    def select_profile(self, index: int) -> None:
        if not 0 <= index < len(self.staged.profiles):
            raise SessionError("no such profile")
        self._edit().active_profile = index

    # Commit --------------------------------------------------------------
    def changes(self) -> list[Change]:
        if self.staged is None:
            return []
        return diff(self.device_config, self.staged)

    def plan(self) -> list[WriteStep]:
        if self.driver is None:
            return []
        return self.driver.plan(self.device_config, self.staged)

    def warnings(self) -> list[str]:
        """What the driver says the owner should know before this write."""
        if self.driver is None or not self.changes():
            return []
        try:
            return list(self.driver.warnings(self.device_config, self.staged))
        except Exception:          # a warning must never block reviewing a change
            return []

    def discard(self) -> None:
        if self.device_config is not None:
            self._set_device_config(self.device_config)

    def commit(self, progress=None) -> list[WriteStep]:
        if self.driver is None:
            raise SessionError("no mouse connected")
        if not self.changes():
            return []
        if not self.entry.demo:
            self.gate.check(self.spec)
            if self.spec.support != "verified" and self.spec.id not in self._backed_up:
                self.save_backup()
        steps = self.driver.write(self.device_config, self.staged, progress)
        self.device_config = self.staged.copy()
        return steps

    # Operations ----------------------------------------------------------
    def operations(self) -> list[Operation]:
        return list(self.driver.operations()) if self.driver is not None else []

    def run_operation(self, op_id: str, progress=None) -> str:
        """Run a driver operation behind the gate (backup first, as for a write),
        then read the mouse again."""
        if self.driver is None:
            raise SessionError("no mouse connected")
        if self.changes():
            raise SessionError("Apply or discard the staged changes first")
        if not self.entry.demo:
            self.gate.check(self.spec)
            if self.spec.support != "verified" and self.spec.id not in self._backed_up:
                self.save_backup()
        result = self.driver.run_operation(op_id, progress)
        self._set_device_config(self.driver.read())
        return result

    # Backups and export ------------------------------------------------------
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"

    def save_backup(self) -> Path | None:
        image = self.driver.backup()
        if image is None:
            image = {"family": self.spec.family, "config": self.device_config.to_dict()}
        self.backups_dir().mkdir(parents=True, exist_ok=True)
        path = self.backups_dir() / f"{self.spec.id}-{time.strftime('%Y%m%d-%H%M%S')}.json"
        path.write_text(json.dumps({"device": self.spec.id, "image": image}, indent=1,
                                   default=_json_default), encoding="utf-8")
        self._backed_up.add(self.spec.id)
        return path

    def backups(self) -> list[Path]:
        return sorted(self.backups_dir().glob(f"{self.spec.id}-*.json"), reverse=True)

    def restore_backup(self, path: Path) -> None:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("device") != self.spec.id:
            raise SessionError(f"{path.name} is a backup of another mouse")
        if not self.entry.demo:
            self.gate.check(self.spec)
        image = data["image"]
        if set(image) == {"family", "config"}:
            self.staged = config_from_dict(image["config"])
            self.commit()
        else:
            self.driver.restore(image)
        self._set_device_config(self.driver.read())

    def export_config(self, path: Path) -> None:
        path.write_text(json.dumps({"device": self.spec.id, "config": self.staged.to_dict()},
                                   indent=1, default=_json_default), encoding="utf-8")

    def import_config(self, path: Path) -> None:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("device") != self.spec.id:
            raise SessionError(f"{path.name} was exported from another mouse")
        self._edit()
        self.staged = config_from_dict(data["config"])


def _json_default(value):
    if isinstance(value, (bytes, bytearray)):
        return value.hex()
    if isinstance(value, tuple):
        return list(value)
    raise TypeError(f"cannot serialize {type(value).__name__}")
