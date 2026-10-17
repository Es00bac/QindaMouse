"""The action vocabulary a mouse button can be bound to.

An action is a plain dict ``{"kind": <kind>, **params}`` so it round-trips
through JSON specs, exports and QML unchanged. Drivers translate actions to
and from their firmware records; specs list the kinds a firmware supports.
"""
from __future__ import annotations

from dataclasses import dataclass, field

MOUSE_BUTTONS = ("left", "right", "middle", "back", "forward")
DPI_OPS = ("up", "down", "cycle", "shift", "stage")
PROFILE_OPS = ("up", "down", "cycle", "select")
SCROLL_DIRS = ("up", "down", "left", "right")
MACRO_MODES = ("once", "count", "hold", "toggle")
FIRE_BUTTONS = ("left", "right", "middle", "key")   # what a rapid-fire press repeats

MOD_CTRL, MOD_SHIFT, MOD_ALT, MOD_GUI = 0x01, 0x02, 0x04, 0x08
MOD_RCTRL, MOD_RSHIFT, MOD_RALT, MOD_RGUI = 0x10, 0x20, 0x40, 0x80


@dataclass(frozen=True)
class Param:
    name: str
    type: str                     # "int", "choice", "usage", "mods"
    choices: tuple = ()
    minimum: int = 0
    maximum: int = 0xFFFF
    default: object = None
    # Only specs that list the parameter in ``params`` may use a value other
    # than the default (model.check_action), so drivers that predate it never
    # receive one they would ignore.
    opt_in: bool = False


@dataclass(frozen=True)
class ActionKind:
    kind: str
    label: str
    category: str                 # groups the action picker
    params: tuple[Param, ...] = field(default_factory=tuple)


ACTION_KINDS: dict[str, ActionKind] = {a.kind: a for a in (
    ActionKind("default", "Factory default", "Basic"),
    ActionKind("disabled", "Disabled", "Basic"),
    ActionKind("mouse", "Mouse button", "Mouse", (
        Param("button", "choice", MOUSE_BUTTONS, default="left"),)),
    ActionKind("double-click", "Double click", "Mouse"),
    ActionKind("scroll", "Scroll", "Mouse", (
        Param("dir", "choice", SCROLL_DIRS, default="up"),)),
    ActionKind("fire", "Rapid fire", "Mouse", (
        Param("interval_ms", "int", minimum=1, maximum=255, default=40),
        Param("count", "int", minimum=0, maximum=255, default=3),
        Param("button", "choice", FIRE_BUTTONS, default="left", opt_in=True),
        Param("usage", "usage", maximum=0xFF, default=0x04, opt_in=True))),   # button "key"
    ActionKind("key", "Keyboard key", "Keyboard", (
        Param("usage", "usage", maximum=0xFF, default=0x04),
        Param("mods", "mods", maximum=0xFF, default=0))),
    ActionKind("consumer", "Media key", "Keyboard", (
        Param("usage", "usage", maximum=0xFFFF, default=0xCD),)),
    ActionKind("browser", "Browser key", "Keyboard", (
        Param("usage", "usage", maximum=0xFFFF, default=0x223),)),
    ActionKind("macro", "Macro", "Macro", (
        Param("slot", "int", maximum=255, default=0),
        Param("mode", "choice", MACRO_MODES, default="once"),
        Param("count", "int", minimum=1, maximum=65535, default=1))),
    ActionKind("dpi", "DPI", "Performance", (
        Param("op", "choice", DPI_OPS, default="cycle"),
        Param("stage", "int", maximum=15, default=0),
        Param("dpi", "int", maximum=60000, default=400))),
    ActionKind("profile", "Profile", "Performance", (
        Param("op", "choice", PROFILE_OPS, default="cycle"),
        Param("profile", "int", maximum=15, default=0))),
    ActionKind("polling-cycle", "Cycle polling rate", "Performance"),
    ActionKind("lighting-toggle", "Toggle lighting", "Lighting"),
    ActionKind("lighting-cycle", "Cycle lighting effect", "Lighting"),
    ActionKind("layer-shift", "Shift layer", "Performance"),   # hold: the spec's layer
    ActionKind("polling-up", "Polling rate up", "Performance"),
    ActionKind("polling-down", "Polling rate down", "Performance"),
    ActionKind("recoil", "Recoil macro", "Macro", (      # a macro slot played as a gun file
        Param("slot", "int", maximum=255, default=0),
        Param("mode", "choice", MACRO_MODES, default="once"),
        Param("count", "int", minimum=1, maximum=65535, default=1))),
)}

CATEGORIES = ("Basic", "Mouse", "Keyboard", "Macro", "Performance", "Lighting")


class ActionError(ValueError):
    pass


def make(kind: str, **params) -> dict:
    """Build a normalized action: known params filled with defaults."""
    try:
        spec = ACTION_KINDS[kind]
    except KeyError:
        raise ActionError(f"unknown action kind {kind!r}") from None
    action = {"kind": kind}
    for p in spec.params:
        action[p.name] = params.pop(p.name, p.default)
    if params:
        raise ActionError(f"{kind}: unknown parameters {sorted(params)}")
    return validate(action)


def validate(action: dict) -> dict:
    """Check an action dict against its kind; returns it unchanged."""
    if not isinstance(action, dict) or "kind" not in action:
        raise ActionError(f"not an action: {action!r}")
    spec = ACTION_KINDS.get(action["kind"])
    if spec is None:
        raise ActionError(f"unknown action kind {action['kind']!r}")
    names = {p.name for p in spec.params}
    extra = set(action) - names - {"kind"}
    if extra:
        raise ActionError(f"{spec.kind}: unknown parameters {sorted(extra)}")
    for p in spec.params:
        if p.name not in action:
            continue
        value = action[p.name]
        if p.type == "choice":
            if value not in p.choices:
                raise ActionError(f"{spec.kind}.{p.name}: {value!r} not in {p.choices}")
        elif not isinstance(value, int) or isinstance(value, bool) \
                or not p.minimum <= value <= p.maximum:
            raise ActionError(f"{spec.kind}.{p.name}: {value!r} outside "
                              f"{p.minimum}..{p.maximum}")
    return action


def normalize(action: dict) -> dict:
    """Fill missing params with defaults so equal actions compare equal."""
    validate(action)
    return make(action["kind"], **{k: v for k, v in action.items() if k != "kind"})


MOD_NAMES = ((MOD_CTRL, "Ctrl"), (MOD_SHIFT, "Shift"), (MOD_ALT, "Alt"),
             (MOD_GUI, "Super"), (MOD_RCTRL, "RCtrl"), (MOD_RSHIFT, "RShift"),
             (MOD_RALT, "AltGr"), (MOD_RGUI, "RSuper"))


def describe(action: dict, key_name=None, consumer_name=None) -> str:
    """Short human label, e.g. ``Ctrl+Shift+A`` or ``DPI up``."""
    kind = action.get("kind")
    spec = ACTION_KINDS.get(kind)
    if spec is None:
        return f"Unknown ({kind})"
    if kind == "mouse":
        return f"{action.get('button', 'left').capitalize()} click"
    if kind == "key":
        mods = [n for bit, n in MOD_NAMES if action.get("mods", 0) & bit]
        usage = action.get("usage", 0)
        name = key_name(usage) if key_name else f"0x{usage:02X}"
        return "+".join(mods + [name])
    if kind == "consumer":
        usage = action.get("usage", 0)
        return consumer_name(usage) if consumer_name else f"Media 0x{usage:03X}"
    if kind == "browser":
        usage = action.get("usage", 0x223)
        return consumer_name(usage) if consumer_name else f"Browser 0x{usage:03X}"
    if kind in ("macro", "recoil"):
        mode = action.get("mode", "once")
        suffix = f" x{action.get('count', 1)}" if mode == "count" else \
            ("" if mode == "once" else f" ({mode})")
        name = "Macro" if kind == "macro" else "Recoil macro"
        return f"{name} {action.get('slot', 0) + 1}{suffix}"
    if kind == "dpi":
        op = action.get("op", "cycle")
        if op == "stage":
            return f"DPI stage {action.get('stage', 0) + 1}"
        if op == "shift":
            return f"DPI shift {action.get('dpi', 400)}"
        return f"DPI {op}"
    if kind == "profile":
        op = action.get("op", "cycle")
        return f"Profile {action.get('profile', 0) + 1}" if op == "select" else f"Profile {op}"
    if kind == "scroll":
        return f"Scroll {action.get('dir', 'up')}"
    if kind == "fire":
        button = action.get("button", "left")
        target = "" if button == "left" else \
            f" {key_name(action.get('usage', 4)) if key_name else 'key'}" if button == "key" \
            else f" {button}"
        return f"Rapid fire{target} {action.get('interval_ms', 40)} ms"
    return spec.label
