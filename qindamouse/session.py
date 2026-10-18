"""MouseSession: the UI-independent workflow over one connected mouse.

discover -> connect -> read -> stage edits (undo/redo) -> plan -> commit.
Commit backs up non-verified devices once per session before writing.

Host-side ("software") bindings (``software.py``) are staged alongside the
firmware config: each undo step holds both, commit writes the firmware part
through the driver (behind the gate) and saves the software part to its file.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path

from . import actions as act
from . import registry
from . import software as sw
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
        self.gate = WriteGate()
        self.refresh_gate()
        self._host_exit_gate: WriteGate | None = None
        self.entry: DeviceEntry | None = None
        self.driver: Driver | None = None
        self.device_config: MouseConfig | None = None   # what the mouse holds
        self.staged: MouseConfig | None = None          # what the user edited
        self.software: sw.SoftwareConfig | None = None        # staged host bindings
        self.software_saved: sw.SoftwareConfig | None = None  # what the file holds
        self.software_warnings: list[str] = []
        self._host_mode = False          # the driver reports buttons itself (parse_input)
        self._emit_ok = None             # code -> whether the mouse can send it
        self._undo: list[tuple] = []     # (MouseConfig, SoftwareConfig) per step
        self._redo: list[tuple] = []
        self._backed_up: set[str] = set()

    # Settings --------------------------------------------------------------
    def _settings_path(self) -> Path:
        return self.config_dir / "settings.json"

    def _load_settings(self) -> dict:
        try:
            data = json.loads(self._settings_path().read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def refresh_gate(self) -> None:
        """Refresh an existing service session without replacing its driver's gate."""
        ids = self._load_settings().get("experimental", [])
        self.gate.experimental = {i for i in ids if isinstance(i, str)} \
            if isinstance(ids, list) else set()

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
        try:
            driver.open()
            config = driver.read()
        except Exception:
            driver.close()
            raise
        self.entry, self.driver = entry, driver
        self._load_software(entry)
        self._set_device_config(config)
        return config

    def disconnect(self) -> None:
        if self.driver is not None:
            self.driver.close()
        self.entry = self.driver = self.device_config = self.staged = None
        self.software = self.software_saved = None
        self._host_exit_gate = None
        self.software_warnings = []
        self._undo.clear()
        self._redo.clear()

    def _load_software(self, entry: DeviceEntry) -> None:
        """A demo mouse starts with no software bindings and keeps them in memory."""
        if entry.demo:
            self.software_saved, self.software_warnings = sw.SoftwareConfig(), []
        else:
            self.software_saved, self.software_warnings = sw.load(self.config_dir,
                                                                  entry.spec.id)
        self._host_mode = sw.host_mode(entry.spec)
        self._emit_ok = None if entry.demo else sw.emit_check(entry.node)

    def _set_device_config(self, config: MouseConfig) -> None:
        self.device_config = config
        self.staged = config.copy()
        if self.software_saved is not None:
            self.software = self.software_saved.copy()
            self._tidy(self.staged, self.software)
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
        self._undo.append((self.staged.copy(), self.software.copy() if self.software else None))
        self._redo.clear()
        return self.staged

    def undo(self) -> bool:
        if not self._undo:
            return False
        self._redo.append((self.staged, self.software))
        self.staged, self.software = self._undo.pop()
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        self._undo.append((self.staged, self.software))
        self.staged, self.software = self._redo.pop()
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
        staged = self._edit()
        staged.profile(profile).buttons[button_id] = action
        if self.software is not None and button_id in self.software.bindings:
            # A firmware action chosen for the button: QindaMouse no longer runs it.
            del self.software.bindings[button_id]
            if button_id not in self.software.bound():
                sw.release_assignment(self.spec, staged, self.software, button_id)
        self._tidy(staged, self.software)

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
        self._reassign()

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
        self._tidy(staged, self.software)

    def select_profile(self, index: int) -> None:
        if not 0 <= index < len(self.staged.profiles):
            raise SessionError("no such profile")
        self._edit().active_profile = index

    # Host-side ("software") bindings ------------------------------------------
    def _tidy(self, staged: MouseConfig, software: sw.SoftwareConfig | None) -> None:
        if software is None:
            return
        if self._host_mode:
            software.triggers, software.assigned = {}, {}
        else:
            sw.tidy(self.spec, staged, software, self._emit_ok)

    def _reassign(self) -> None:
        """Firmware bindings were replaced wholesale (factory values, import): give
        every software-bound button a code the service recognises again."""
        if self.software is None:
            return
        if not self._host_mode:
            for button in sorted(self.software.bound()):
                try:
                    sw.assign_trigger(self.spec, self.staged, self.software, button,
                                      self._emit_ok)
                except sw.SoftwareError:
                    pass              # shown as unreachable (software_gaps)
        self._tidy(self.staged, self.software)

    def _change_software(self, edit) -> None:
        """``edit(staged, software)`` on copies, kept as one undo step only if it
        succeeds; SoftwareError/SessionError leave everything as it was."""
        if self.staged is None or self.software is None:
            raise SessionError("no mouse connected")
        staged, software = self.staged.copy(), self.software.copy()
        try:
            edit(staged, software)
            self._tidy(staged, software)
        except sw.SoftwareError as exc:
            raise SessionError(str(exc)) from None
        self._undo.append((self.staged, self.software))
        self._redo.clear()
        self.staged, self.software = staged, software

    def _scope(self, software: sw.SoftwareConfig, app: str | None) -> dict:
        if app is None:
            return software.bindings
        profile = software.app(app)
        if profile is None:
            raise SessionError(f"no application profile {app!r}")
        return profile.bindings

    def set_software_binding(self, button_id: str, action: dict | None,
                             app: str | None = None) -> None:
        """Bind a button on the computer (``app``: only while that application is
        focused); None removes the binding. A button whose firmware sends
        nothing the service can recognise gets a firmware binding to a free key
        (staged; the plan shows it)."""
        spec = self.spec
        spec.button(button_id)                 # KeyError for unknown buttons
        if action is not None:
            action = act.normalize(action)
            problem = sw.check_action(action)
            if problem:
                raise SessionError(problem)
            if action["kind"] == "host-macro" and action["macro"] not in self.software.macros:
                raise SessionError(f"host macro {action['macro'] + 1} does not exist")

        def edit(staged, software):
            scope = self._scope(software, app)
            if action is None:
                scope.pop(button_id, None)
                if button_id not in software.bound():
                    sw.release_assignment(spec, staged, software, button_id)
                return
            scope[button_id] = action
            if not self._host_mode:
                sw.assign_trigger(spec, staged, software, button_id, self._emit_ok)
        self._change_software(edit)

    def add_app_profile(self, app: str, name: str = "") -> None:
        app = app.strip()
        if not app:
            raise SessionError("name the application (its app id or window class)")
        if self.software is not None and self.software.app(app) is not None:
            raise SessionError(f"{app} already has a profile")
        self._change_software(lambda staged, software: software.apps.append(
            sw.AppProfile(app, name.strip())))

    def update_app_profile(self, app: str, *, new_app: str | None = None,
                           name: str | None = None, profile=...) -> None:
        """Rename, relabel, or choose the onboard profile (None: none) of one app."""
        if profile is not ... and profile is not None and \
                not 0 <= int(profile) < len(self.staged.profiles):
            raise SessionError("no such onboard profile")

        def edit(staged, software):
            entry = software.app(app)
            if entry is None:
                raise SessionError(f"no application profile {app!r}")
            if new_app is not None and new_app.strip() != app:
                if not new_app.strip() or software.app(new_app.strip()) is not None:
                    raise SessionError("that application name is empty or taken")
                entry.app = new_app.strip()
            if name is not None:
                entry.name = name.strip()
            if profile is not ...:
                entry.profile = None if profile is None else int(profile)
        self._change_software(edit)

    def remove_app_profile(self, app: str) -> None:
        spec = self.spec

        def edit(staged, software):
            entry = software.app(app)
            if entry is None:
                raise SessionError(f"no application profile {app!r}")
            software.apps.remove(entry)
            for button in entry.bindings:
                if button not in software.bound():
                    sw.release_assignment(spec, staged, software, button)
        self._change_software(edit)

    def set_host_macro(self, macro_id: int, macro: sw.HostMacro | None) -> None:
        """Add, replace or (None) delete a host macro of the library."""
        if self.software is None:
            raise SessionError("no mouse connected")
        if macro_id < 0:
            raise SessionError("no such host macro")
        if macro is None:
            users = [b for b, a in self._all_software_actions()
                     if a["kind"] == "host-macro" and a["macro"] == macro_id]
            callers = [mid for mid, m in self.software.macros.items() if mid != macro_id
                       and any(e.kind == "macro" and e.code == macro_id for e in m.events)]
            if users or callers:
                raise SessionError(f"host macro {macro_id + 1} is still played by "
                                   + ", ".join(users + [f"host macro {m + 1}" for m in callers]))
        else:
            library = dict(self.software.macros)
            library[macro_id] = macro
            problem = sw.check_library(library)
            if problem:
                raise SessionError(problem)

        def edit(staged, software):
            if macro is None:
                software.macros.pop(macro_id, None)
            else:
                software.macros[macro_id] = macro
        self._change_software(edit)

    def new_host_macro_id(self) -> int:
        return max(self.software.macros, default=-1) + 1 if self.software else 0

    def _all_software_actions(self):
        for button, action in self.software.bindings.items():
            yield button, action
        for app in self.software.apps:
            for button, action in app.bindings.items():
                yield f"{app.app}: {button}", action

    def software_gaps(self) -> dict[str, list[int]]:
        """Software-bound buttons the service cannot recognise, with the onboard
        profiles concerned (choose their action again to fix it)."""
        if self.software is None or self._host_mode:
            return {}
        return sw.plan_triggers(self.spec, self.staged, self.software, self._emit_ok)[1]

    @property
    def host_mode(self) -> bool:
        return self._host_mode

    def software_changes(self) -> list[Change]:
        return sw.changes(self.software_saved, self.software) if self.software else []

    def _save_software(self) -> None:
        if self.software is None:
            return
        if not self.entry.demo:
            target = sw.path(self.config_dir, self.spec.id)
            if self.software.empty() and not target.exists():
                self.software_saved = self.software.copy()
                return
            try:
                sw.save(self.config_dir, self.spec.id, self.software)
            except OSError as exc:
                raise SessionError(f"cannot save the software bindings: {exc}") from None
        self.software_saved = self.software.copy()

    # Commit --------------------------------------------------------------
    def changes(self) -> list[Change]:
        if self.staged is None:
            return []
        return diff(self.device_config, self.staged) + self.software_changes()

    def firmware_changes(self) -> list[Change]:
        return diff(self.device_config, self.staged) if self.staged is not None else []

    def plan(self) -> list[WriteStep]:
        if self.driver is None or not self.firmware_changes():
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

    def commit(self, progress=None, *, save_software: bool = True) -> list[WriteStep]:
        """Write the firmware changes (gate, backup), then save the software
        bindings. Software-only changes never touch the mouse. The input
        service passes ``save_software=False``: only the window saves the file."""
        if self.driver is None:
            raise SessionError("no mouse connected")
        if save_software:
            try:
                self._tidy(self.staged, self.software)
            except sw.SoftwareError as exc:
                raise SessionError(str(exc)) from None
            if self.software_gaps():
                raise SessionError("a host binding no longer has a unique onboard trigger; "
                                   "choose that binding again before applying")
        firmware = self.firmware_changes()
        software = self.software_changes() if save_software else []
        if not firmware and not software:
            return []
        steps: list[WriteStep] = []
        if firmware:
            if not self.entry.demo:
                from .verification import changed_features
                with self.gate.for_features(self.spec, changed_features(self.device_config,
                                                                      self.staged)):
                    if self.spec.support != "verified" and self.spec.id not in self._backed_up:
                        self.save_backup()
                    steps = self.driver.write(self.device_config, self.staged, progress)
            else:
                steps = self.driver.write(self.device_config, self.staged, progress)
            self.device_config = self.staged.copy()
        if save_software:
            self._save_software()
        return steps

    def run_software_steps(self, enable: bool, progress=None) -> list[WriteStep]:
        """Hand the buttons to the host (or back) on a mouse whose driver has a
        host mode: behind the gate, with a backup first for an unverified mouse."""
        if self.driver is None:
            raise SessionError("no mouse connected")
        steps = self.driver.software_steps(enable)
        # Leaving an entered mode is cleanup authorized by that successful entry.
        # The captured gate is used only for its matching exit, never a new write.
        exit_gate = self._host_exit_gate if not enable else None
        gate = exit_gate or self.gate
        if not self.entry.demo and steps:
            gate.check(self.spec, ("software-macros", "setting:onboard-mode"))
            if enable and self.spec.support != "verified" and \
                    self.spec.id not in self._backed_up:
                self.save_backup()
        original_gate = self.driver.gate
        try:
            self.driver.gate = gate
            with gate.for_features(self.spec, ("software-macros", "setting:onboard-mode")):
                self.driver.execute(steps, progress)
        finally:
            self.driver.gate = original_gate
        self._host_exit_gate = WriteGate(set(gate.experimental)) if enable else None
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
            from .verification import operation_features
            with self.gate.for_features(self.spec, operation_features(op_id)):
                if self.spec.support != "verified" and self.spec.id not in self._backed_up:
                    self.save_backup()
                result = self.driver.run_operation(op_id, progress)
        else:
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
        image = data["image"]
        if image.get("restore_supported") is False:
            raise SessionError("This readable-field snapshot cannot be restored; "
                               "unread fields and restore transactions are not available.")
        if not self.entry.demo:
            self.gate.check(self.spec)
        if set(image) == {"family", "config"}:
            self.staged = config_from_dict(image["config"])
            self.commit()
        else:
            self.driver.restore(image)
        self._set_device_config(self.driver.read())

    def export_config(self, path: Path) -> None:
        data = {"device": self.spec.id, "config": self.staged.to_dict()}
        if self.software is not None and not self.software.empty():
            data["software"] = sw.to_dict(self.software, self.spec.id)
        path.write_text(json.dumps(data, indent=1, default=_json_default), encoding="utf-8")

    def import_config(self, path: Path) -> None:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("device") != self.spec.id:
            raise SessionError(f"{path.name} was exported from another mouse")
        self._edit()
        self.staged = config_from_dict(data["config"])
        if isinstance(data.get("software"), dict) and self.software is not None:
            self.software = sw.from_dict(data["software"])
        self._reassign()


def _json_default(value):
    if isinstance(value, (bytes, bytearray)):
        return value.hex()
    if isinstance(value, tuple):
        return list(value)
    raise TypeError(f"cannot serialize {type(value).__name__}")
