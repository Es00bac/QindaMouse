"""Host-side ("software") bindings: what the input service does for one mouse.

The vendors' Windows software runs some features on the computer instead of
in the mouse: macros of any length, typing text, starting programs, switching
bindings when another application is focused. QindaMouse keeps those per
device in ``$XDG_CONFIG_HOME/qindamouse/software/<device-id>.json``; the input
service (``python3 -m qindamouse.service``) performs them. ``MouseSession``
stages edits to them like any other edit; Apply saves the file, and only
writes to the mouse when a firmware binding must change (below).

How a bound button reaches the service (``plan_triggers``/``assign_trigger``):
the service intercepts evdev key codes. A button whose firmware binding
already sends a code no other button of the mouse sends (a plain key, a mouse
button, a media key) is recognised by that code, in each onboard profile. A
button that sends nothing unique (a DPI function, a key with modifiers, an
undecoded record) gets a firmware binding to a key no binding of the mouse
uses, F13-F24 first (``TRIGGER_USAGES``), staged like any edit so the plan
shows it. ``triggers`` (button -> codes) is saved for the service;
``assigned`` remembers which firmware bindings QindaMouse chose, so removing
the last software binding of a button gives it its default back. Mice whose
driver has a host mode (``Driver.software_steps``) report buttons through
``Driver.parse_input`` instead and need no triggers.
"""
from __future__ import annotations

import copy
import fnmatch
import json
import os
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from . import actions as act
from .diff import Change
from .input import codes
from .model import DeviceSpec, MacroEvent, MouseConfig, check_action as firmware_problem

FORMAT = 1
MACRO_EVENT_KINDS = ("key", "mouse", "consumer", "delay", "macro")
MAX_DELAY_MS = 3_600_000
# HID usages a firmware binding may be moved to so the service can see the
# button: F13-F19, F24, then F20-F23 (desktops map F20 to microphone mute and
# F21-F23 to touchpad switches, which only matter while the service is not
# running), then International1-5 and LANG3-5, which only Japanese input
# methods use.
TRIGGER_USAGES = (0x68, 0x69, 0x6A, 0x6B, 0x6C, 0x6D, 0x6E, 0x73, 0x6F, 0x70, 0x71, 0x72,
                  0x87, 0x88, 0x89, 0x8A, 0x8B, 0x92, 0x93, 0x94)
TRIGGER_BUTTONS = ("forward", "back", "middle")     # for firmware without key bindings


class SoftwareError(ValueError):
    pass


@dataclass
class HostMacro:
    """A host macro: no limit on its events. Event kinds as ``model.MacroEvent``
    plus ``macro`` (code: the id of another host macro to play there)."""
    name: str = ""
    events: list[MacroEvent] = field(default_factory=list)


@dataclass
class AppProfile:
    """Bindings for one application. ``app`` is matched (case-insensitively, ``*``
    and ``?`` allowed) against the focused window's ids: its Wayland app_id or
    desktop file, or both parts of its X11 WM_CLASS. ``profile`` is the onboard
    profile to select while it is focused (None: leave the mouse alone)."""
    app: str
    name: str = ""
    bindings: dict[str, dict] = field(default_factory=dict)
    profile: int | None = None


@dataclass
class SoftwareConfig:
    bindings: dict[str, dict] = field(default_factory=dict)     # button id -> action
    apps: list[AppProfile] = field(default_factory=list)
    macros: dict[int, HostMacro] = field(default_factory=dict)
    triggers: dict[str, list[int]] = field(default_factory=dict)  # button -> evdev key codes
    assigned: dict[str, dict] = field(default_factory=dict)   # button -> firmware action we set

    def copy(self) -> "SoftwareConfig":
        return copy.deepcopy(self)

    def bound(self) -> set[str]:
        """Buttons with a software binding anywhere (all apps or one app)."""
        out = set(self.bindings)
        for app in self.apps:
            out |= set(app.bindings)
        return out

    def app(self, app_id: str) -> AppProfile | None:
        return next((a for a in self.apps if a.app == app_id), None)

    def empty(self) -> bool:
        return not (self.bound() or self.macros or self.apps)


# --- validation -------------------------------------------------------------------

def check_action(action: dict) -> str | None:
    """Why the service cannot perform ``action`` (None if it can)."""
    try:
        act.validate(action)
    except act.ActionError as exc:
        return str(exc)
    kind = action["kind"]
    if kind not in act.HOST_KINDS:
        return f"{act.ACTION_KINDS[kind].label} cannot run on the computer"
    if kind == "key" and action.get("usage", 0x04) not in codes.HID_KEYS:
        return f"key 0x{action['usage']:02X} has no Linux key code"
    if kind == "consumer" and action.get("usage", 0xCD) not in codes.CONSUMER_KEYS:
        return f"media key 0x{action['usage']:03X} has no Linux key code"
    if kind == "text":
        missing = codes.untypable(action.get("text", ""))
        if missing:
            return f"cannot type {missing!r} (US keyboard layout characters only)"
    if kind == "command":
        argv = action.get("argv") or []          # empty: does nothing until it is named
        if argv and not argv[0].strip():
            return "name the program to run"
    return None


def check_macro(macro: HostMacro) -> str | None:
    for e in macro.events:
        if e.kind not in MACRO_EVENT_KINDS:
            return f"unknown event kind {e.kind!r}"
        if type(e.code) is not int or e.code < 0 or type(e.delay_ms) is not int or \
                not 0 <= e.delay_ms <= MAX_DELAY_MS or type(e.down) is not bool:
            return "event code or delay out of range"
    return None


def check_library(macros: dict[int, HostMacro]) -> str | None:
    """Unknown macros called, or calls that loop back (A plays B plays A)."""
    for mid, macro in macros.items():
        problem = check_macro(macro)
        if problem:
            return f"host macro {mid + 1}: {problem}"
        for e in macro.events:
            if e.kind == "macro" and e.code not in macros:
                return f"host macro {mid + 1} plays host macro {e.code + 1}, which does not exist"
    state: dict[int, int] = {}

    def visit(mid: int) -> str | None:
        state[mid] = 1
        for e in macros[mid].events:
            if e.kind != "macro":
                continue
            if state.get(e.code) == 1:
                return f"host macro {mid + 1} plays host macro {e.code + 1}, which plays it again"
            if e.code not in state:
                problem = visit(e.code)
                if problem:
                    return problem
        state[mid] = 2
        return None

    for mid in macros:
        if mid not in state:
            problem = visit(mid)
            if problem:
                return problem
    return None


def app_ids_match(pattern: str, ids) -> bool:
    def norm(text: str) -> str:
        text = text.strip().casefold()
        return text[:-8] if text.endswith(".desktop") else text
    pat = norm(pattern)
    return bool(pat) and any(fnmatch.fnmatchcase(norm(i), pat) for i in ids if i)


def app_for(config: SoftwareConfig, ids) -> AppProfile | None:
    """The first application profile matching the focused window's ids."""
    return next((a for a in config.apps if app_ids_match(a.app, ids)), None)


def bindings_for(config: SoftwareConfig, app: AppProfile | None) -> dict[str, dict]:
    merged = dict(config.bindings)
    if app is not None:
        merged.update(app.bindings)
    return merged


# --- the file -------------------------------------------------------------------

def path(config_dir: Path, device_id: str) -> Path:
    return Path(config_dir) / "software" / f"{device_id}.json"


def _actions(raw, where: str, warnings: list[str]) -> dict[str, dict]:
    out = {}
    for button, action in _mapping(raw, f"{where}bindings", warnings).items():
        problem = check_action(action) if isinstance(action, dict) else "not an action"
        if problem:
            warnings.append(f"{where}{button}: {problem}")
            continue
        out[str(button)] = act.normalize(dict(action))
    return out


def _mapping(raw, where: str, warnings: list[str]) -> dict:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        warnings.append(f"{where}: an object is needed")
        return {}
    return raw


def from_dict(data: dict, warnings: list[str] | None = None) -> SoftwareConfig:
    """Lenient: entries that do not validate are dropped and named in ``warnings``."""
    warnings = [] if warnings is None else warnings
    data = _mapping(data, "software configuration", warnings)
    cfg = SoftwareConfig(bindings=_actions(data.get("bindings"), "", warnings))
    apps = data.get("apps", [])
    if not isinstance(apps, list):
        warnings.append("apps: a list is needed")
        apps = []
    for raw in apps:
        app = str(raw.get("app", "")).strip() if isinstance(raw, dict) else ""
        if not app:
            warnings.append("an application profile without an application id")
            continue
        profile = raw.get("profile")
        if not (isinstance(profile, int) and not isinstance(profile, bool) and profile >= 0):
            if profile is not None:
                warnings.append(f"{app}: onboard profile must be a nonnegative integer")
            profile = None
        cfg.apps.append(AppProfile(app, str(raw.get("name", "")),
                                   _actions(raw.get("bindings"), f"{app}: ", warnings), profile))
    for key, raw in _mapping(data.get("macros"), "macros", warnings).items():
        try:
            macro = HostMacro(str(raw.get("name", "")), [
                MacroEvent(e["kind"], e.get("code", 0), e.get("down", True),
                           e.get("delay_ms", 0)) for e in raw.get("events", ())])
            mid = int(key)
        except (TypeError, ValueError, KeyError, AttributeError, OverflowError):
            warnings.append(f"host macro {key}: unreadable")
            continue
        problem = check_macro(macro)
        if problem or mid < 0:
            warnings.append(f"host macro {key}: {problem or 'bad id'}")
            continue
        cfg.macros[mid] = macro
    problem = check_library(cfg.macros)
    if problem:
        warnings.append(problem)
    for button, found in _mapping(data.get("triggers"), "triggers", warnings).items():
        try:
            if not isinstance(found, list) or any(type(code) is not int or not 0 <= code <=
                                                  codes.KEY_MAX for code in found):
                raise ValueError("invalid key codes")
            cfg.triggers[str(button)] = sorted({int(code) for code in found})
        except (TypeError, ValueError):
            warnings.append(f"{button}: unreadable trigger")
    for button, action in _mapping(data.get("assigned"), "assigned", warnings).items():
        try:
            cfg.assigned[str(button)] = act.normalize(dict(action))
        except (act.ActionError, TypeError, ValueError):
            warnings.append(f"{button}: unreadable assigned action")
    for button in cfg.assigned.keys() & cfg.bound() - cfg.bindings.keys():
        warnings.append(f"{button}: a replacement onboard trigger needs an all-applications "
                        "binding to preserve behavior outside an application")
    return cfg


def to_dict(config: SoftwareConfig, device_id: str = "") -> dict:
    return {
        "format": FORMAT, "device": device_id,
        "bindings": config.bindings,
        "apps": [{"app": a.app, "name": a.name, "profile": a.profile, "bindings": a.bindings}
                 for a in config.apps],
        "macros": {str(mid): {"name": m.name, "events": [vars(e) for e in m.events]}
                   for mid, m in sorted(config.macros.items())},
        "triggers": config.triggers,
        "assigned": config.assigned,
    }


def load(config_dir: Path, device_id: str) -> tuple[SoftwareConfig, list[str]]:
    """The saved bindings (empty when there is no file) and what was dropped."""
    warnings: list[str] = []
    try:
        data = json.loads(path(config_dir, device_id).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return SoftwareConfig(), warnings
    except (OSError, ValueError) as exc:
        return SoftwareConfig(), [f"{path(config_dir, device_id).name}: {exc}"]
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        return SoftwareConfig(), [f"{path(config_dir, device_id).name}: unknown format"]
    return from_dict(data, warnings), warnings


def save(config_dir: Path, device_id: str, config: SoftwareConfig) -> Path:
    target = path(config_dir, device_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(to_dict(config, device_id), indent=1), encoding="utf-8")
    os.replace(tmp, target)                  # the service never sees half a file
    return target


# --- how bound buttons reach the service ---------------------------------------

def firmware_code(action: dict | None) -> int | None:
    """The one key code a firmware binding sends, if it sends exactly one."""
    action = action or {}
    kind = action.get("kind")
    if kind == "mouse":
        return codes.MOUSE_BUTTONS.get(action.get("button", "left"))
    if kind == "key" and not action.get("mods"):
        return codes.HID_KEYS.get(action.get("usage", 0))
    if kind == "consumer":
        return codes.CONSUMER_KEYS.get(action.get("usage", 0))
    return None


def _sent(action: dict, config: MouseConfig) -> set[int]:
    """Every key code a firmware binding may send (macros included)."""
    kind = action.get("kind")
    if kind in ("double-click", "fire"):
        return {codes.BTN_LEFT}
    if kind == "macro":
        macro = config.macros.get(action.get("slot", 0))
        out = set()
        for e in macro.events if macro else ():
            table = {"key": codes.HID_KEYS, "consumer": codes.CONSUMER_KEYS,
                     "mouse": codes.MOUSE_BITS}.get(e.kind, {})
            if e.code in table:
                out.add(table[e.code])
        return out
    from .input.engine import action_keys
    return set(action_keys(action)) if kind in ("key", "consumer", "mouse") else set()


def _owners(spec: DeviceSpec, config: MouseConfig) -> dict[int, set[str]]:
    owners: dict[int, set[str]] = defaultdict(set)
    for profile in config.profiles:
        keys = [b.id for b in spec.buttons] + [f"{b.id}@{layer.id}"
                for layer in spec.layers for b in spec.buttons]
        for key in keys:
            b, _ = spec.binding(key)
            action = profile.buttons.get(key) or {"kind": "default"}
            if action.get("kind") == "default":
                action = spec.binding_default(key)
            for code in _sent(action, config):
                owners[code].add(key)
    return owners


def plan_triggers(spec: DeviceSpec, config: MouseConfig, software: SoftwareConfig,
                  emit_ok=None) -> tuple[dict[str, list[int]], dict[str, list[int]]]:
    """(button -> the codes that mean it was pressed, button -> onboard profiles
    where it sends nothing the service can recognise), for software-bound buttons."""
    owners = _owners(spec, config)
    triggers: dict[str, list[int]] = {}
    gaps: dict[str, list[int]] = {}
    bound = software.bound()
    for b in spec.buttons:
        if b.id not in bound:
            continue
        found = set()
        for index, profile in enumerate(config.profiles):
            code = firmware_code(profile.buttons.get(b.id))
            if code is not None and owners.get(code) == {b.id} and \
                    (emit_ok is None or emit_ok(code)):
                found.add(code)
            else:
                gaps.setdefault(b.id, []).append(index)
        if found:
            triggers[b.id] = sorted(found)
    return triggers, gaps


def assign_trigger(spec: DeviceSpec, config: MouseConfig, software: SoftwareConfig,
                   button: str, emit_ok=None) -> dict | None:
    """Make ``button`` send a code only it sends, in every onboard profile: stages a
    firmware binding to the first free ``TRIGGER_USAGES`` key (or mouse button)
    the firmware can store and the mouse can send. Edits ``config`` and
    ``software`` in place; returns the firmware action, or None when the
    button's own bindings already serve."""
    _, gaps = plan_triggers(spec, config, software, emit_ok)
    if button not in gaps:
        return None
    if button not in software.bindings:
        raise SoftwareError("this button needs a replacement onboard trigger; choose an "
                            "all-applications host binding first so its behavior outside "
                            "this application is defined")
    used = set(_owners(spec, config))
    candidates = [act.make("key", usage=u, mods=0) for u in TRIGGER_USAGES] + \
        [act.make("mouse", button=name) for name in TRIGGER_BUTTONS]
    for action in candidates:
        code = firmware_code(action)
        if code in used or firmware_problem(spec, action) is not None or \
                (emit_ok is not None and not emit_ok(code)):
            continue
        for index in gaps[button]:
            config.profiles[index].buttons[button] = action
        software.assigned[button] = action
        return action
    raise SoftwareError(f"{spec.name} has no free key or button code left that QindaMouse "
                        f"could give {spec.button(button).label}")


def release_assignment(spec: DeviceSpec, config: MouseConfig, software: SoftwareConfig,
                       button: str) -> None:
    """``button`` lost its last software binding: where its firmware binding is the
    one QindaMouse chose, give it the spec's default again."""
    assigned = software.assigned.pop(button, None)
    if assigned is None:
        return
    default = spec.button(button).default
    for profile in config.profiles:
        if act.normalize(profile.buttons.get(button) or {"kind": "default"}) == assigned:
            profile.buttons[button] = dict(default)


def tidy(spec: DeviceSpec, config: MouseConfig, software: SoftwareConfig, emit_ok=None) -> None:
    """Drop ``assigned`` entries the firmware no longer holds and recompute
    ``triggers`` (after any edit of buttons or software bindings)."""
    for button, action in list(software.assigned.items()):
        if not any(act.normalize(p.buttons.get(button) or {"kind": "default"}) == action
                   for p in config.profiles):
            del software.assigned[button]
    if software.assigned.keys() & software.bound() - software.bindings.keys():
        raise SoftwareError("application-only bindings cannot keep a replacement onboard "
                            "trigger: keep an all-applications binding or remove the "
                            "application bindings first")
    software.triggers, _ = plan_triggers(spec, config, software, emit_ok)


def host_mode(spec: DeviceSpec) -> bool:
    """Whether the family driver hands buttons to the host (``software_steps``)."""
    from .driver import NotSupported, driver_class
    from .transport import RecordingTransport
    try:
        driver_class(spec.family)(spec, RecordingTransport()).software_steps(True)
    except NotSupported:
        return False
    except Exception:      # a driver that cannot even plan its host mode has none
        return False
    return True


def emit_check(node, sys_root: Path = Path("/sys")):
    """``code -> bool``: whether the mouse behind hidraw ``node`` can send a key
    code at all (its input devices' sysfs capabilities); None when unknown."""
    if node is None:
        return None
    from .input import evdev
    infos = evdev.find_inputs(node.path, sys_root)
    if not infos:
        return None
    keys = set().union(*(i.key_bits for i in infos))
    return keys.__contains__


# --- what changed (the apply bar) ------------------------------------------------

def changes(old: SoftwareConfig | None, new: SoftwareConfig | None) -> list[Change]:
    old = old or SoftwareConfig()
    new = new or SoftwareConfig()
    out: list[Change] = []
    for button in sorted(set(old.bindings) | set(new.bindings)):
        if old.bindings.get(button) != new.bindings.get(button):
            out.append(Change("host-binding", -1, button, old.bindings.get(button),
                              new.bindings.get(button)))
    before = {a.app: a for a in old.apps}
    after = {a.app: a for a in new.apps}
    for app_id in list(dict.fromkeys([*before, *after])):
        a, b = before.get(app_id), after.get(app_id)
        if a is None or b is None or (a.name, a.profile) != (b.name, b.profile):
            out.append(Change("app-profile", -1, app_id, a, b))
        old_b, new_b = (a.bindings if a else {}), (b.bindings if b else {})
        for button in sorted(set(old_b) | set(new_b)):
            if old_b.get(button) != new_b.get(button) and b is not None:
                out.append(Change("app-binding", -1, f"{app_id}/{button}", old_b.get(button),
                                  new_b.get(button)))
    for mid in sorted(set(old.macros) | set(new.macros)):
        if old.macros.get(mid) != new.macros.get(mid):
            out.append(Change("host-macro", -1, str(mid), old.macros.get(mid),
                              new.macros.get(mid)))
    return out
