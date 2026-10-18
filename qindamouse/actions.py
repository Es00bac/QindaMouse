"""The action vocabulary a mouse button can be bound to.

An action is a plain dict ``{"kind": <kind>, **params}`` so it round-trips
through JSON specs, exports and QML unchanged. Drivers translate actions to
and from their firmware records; specs list the kinds a firmware supports.
"""
from __future__ import annotations

from dataclasses import dataclass, field

MOUSE_BUTTONS = ("left", "right", "middle", "back", "forward")
DPI_OPS = ("up", "down", "cycle", "shift", "stage", "lock", "default")   # lock: stay at `dpi` until pressed again
PROFILE_OPS = ("up", "down", "cycle", "select")
SCROLL_DIRS = ("up", "down", "left", "right")
MACRO_MODES = ("once", "count", "hold", "toggle", "any-key")
FIRE_BUTTONS = ("left", "right", "middle", "key")   # what a rapid-fire press repeats
LIGHT_TOGGLES = ("all", "dpi", "logo", "strip")

MOD_CTRL, MOD_SHIFT, MOD_ALT, MOD_GUI = 0x01, 0x02, 0x04, 0x08
MOD_RCTRL, MOD_RSHIFT, MOD_RALT, MOD_RGUI = 0x10, 0x20, 0x40, 0x80


@dataclass(frozen=True)
class Param:
    name: str
    type: str                     # "int", "choice", "usage", "mods", "text", "argv"
    choices: tuple = ()
    minimum: int = 0
    maximum: int = 0xFFFF
    default: object = None
    # Only specs that list the parameter in ``params`` may use a value other
    # than the default (model.check_action), so drivers that predate it never
    # receive one they would ignore.
    opt_in: bool | tuple = False


@dataclass(frozen=True)
class ActionKind:
    kind: str
    label: str
    category: str                 # groups the action picker
    params: tuple[Param, ...] = field(default_factory=tuple)
    host: bool = False            # only the input service performs it; never firmware


ACTION_KINDS: dict[str, ActionKind] = {a.kind: a for a in (
    ActionKind("default", "Factory default", "Basic"),
    ActionKind("preserve", "Keep device binding", "Basic"),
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
    ActionKind("browser", "Browser key", "Keyboard", (   # the vendor's browser functions
        Param("op", "choice", ("home", "back", "forward", "stop", "refresh",
                               "search", "favorites"), default="home"),)),
    ActionKind("macro", "Macro", "Macro", (
        Param("slot", "int", maximum=255, default=0),
        Param("mode", "choice", MACRO_MODES, default="once", opt_in=("any-key",)),
        Param("count", "int", minimum=1, maximum=65535, default=1))),
    ActionKind("dpi", "DPI", "Performance", (
        Param("op", "choice", DPI_OPS, default="cycle", opt_in=("lock",)),
        Param("stage", "int", maximum=15, default=0),
        Param("dpi", "int", maximum=60000, default=400))),
    ActionKind("profile", "Profile", "Performance", (
        Param("op", "choice", PROFILE_OPS, default="cycle"),
        Param("profile", "int", maximum=15, default=0))),
    ActionKind("polling-cycle", "Cycle polling rate", "Performance"),
    ActionKind("lighting-toggle", "Toggle lighting", "Lighting", (
        Param("zone", "choice", LIGHT_TOGGLES, default="all", opt_in=("dpi", "logo", "strip")),)),
    ActionKind("lighting-cycle", "Cycle lighting effect", "Lighting"),
    ActionKind("layer-shift", "Shift layer", "Performance"),   # hold: the spec's layer
    ActionKind("chord", "Key chord", "Keyboard", (       # keys pressed together; usage2/3 0 = none
        Param("usage", "usage", maximum=0xFF, default=0x04),
        Param("usage2", "usage", maximum=0xFF, default=0),
        Param("usage3", "usage", maximum=0xFF, default=0),
        Param("mods", "mods", maximum=0xFF, default=0))),
    ActionKind("repeat", "Repeated press", "Mouse", (     # fire on any button or a key
        Param("button", "choice", MOUSE_BUTTONS + ("key",), default="right"),
        Param("usage", "usage", maximum=0xFF, default=0x04),
        Param("interval_ms", "int", minimum=1, maximum=255, default=40),
        Param("count", "int", minimum=0, maximum=255, default=3))),
    ActionKind("polling-step", "Step polling rate", "Performance", (
        Param("op", "choice", ("up", "down"), default="up"),)),
    ActionKind("polling-up", "Polling rate up", "Performance"),
    ActionKind("polling-down", "Polling rate down", "Performance"),
    ActionKind("recoil", "Recoil macro", "Macro", (      # a macro slot played as a gun file
        Param("slot", "int", maximum=255, default=0),
        Param("mode", "choice", MACRO_MODES, default="once", opt_in=("any-key",)),
        Param("count", "int", minimum=1, maximum=65535, default=1))),
    ActionKind("battery-check", "Show battery level", "Performance"),
)}

CATEGORIES = ("Basic", "Mouse", "Keyboard", "Macro", "Performance", "Lighting")

# Host ("software") bindings: what the input service (qindamouse.service) does
# on the computer for a button, as the vendors' Windows software does. The
# kinds marked ``host`` exist only there; model.check_action refuses them for
# firmware. HOST_KINDS are the kinds a software binding may use.
HOST_CATEGORY = "Run by QindaMouse"
HOST_MACRO_REPEATS = 10_000
HOST_MACRO_MODES = ("once", "count", "hold", "toggle")
ACTION_KINDS.update({a.kind: a for a in (
    ActionKind("host-macro", "Host macro", HOST_CATEGORY, (
        Param("macro", "int", maximum=0xFFFF, default=0),
        Param("mode", "choice", HOST_MACRO_MODES, default="once"),
        Param("count", "int", minimum=1, maximum=HOST_MACRO_REPEATS, default=1)), host=True),
    ActionKind("text", "Type text", HOST_CATEGORY, (
        Param("text", "text", maximum=4096, default=""),), host=True),
    ActionKind("command", "Run a program", HOST_CATEGORY, (
        Param("argv", "argv", maximum=64, default=()),), host=True),
)})
HOST_KINDS = ("key", "consumer", "mouse", "double-click", "scroll", "fire", "disabled",
              "host-macro", "text", "command")


def host_only(kind: str) -> bool:
    spec = ACTION_KINDS.get(kind)
    return spec is not None and spec.host


class ActionError(ValueError):
    pass


def opt_in(kind: str, param: str) -> tuple:
    """Choices of ``kind.param`` a spec must list in its ``params`` to offer."""
    spec = ACTION_KINDS.get(kind)
    p = next((q for q in spec.params if q.name == param), None) if spec else None
    if p is None or not p.opt_in:
        return ()
    return tuple(v for v in p.choices if v != p.default) if p.opt_in is True else p.opt_in


def make(kind: str, **params) -> dict:
    """Build a normalized action: known params filled with defaults."""
    try:
        spec = ACTION_KINDS[kind]
    except KeyError:
        raise ActionError(f"unknown action kind {kind!r}") from None
    action = {"kind": kind}
    for p in spec.params:
        action[p.name] = params.pop(p.name, p.default)
        if p.type == "argv":                # lists, so equal actions compare equal
            action[p.name] = list(action[p.name])
    if params:
        raise ActionError(f"{kind}: unknown parameters {sorted(params)}")
    return validate(action)


def validate(action: dict) -> dict:
    """Check an action dict against its kind; returns it unchanged."""
    if not isinstance(action, dict) or "kind" not in action:
        raise ActionError(f"not an action: {action!r}")
    if not isinstance(action["kind"], str):
        raise ActionError("action kind must be text")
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
        elif p.type == "text":
            if not isinstance(value, str) or len(value) > p.maximum:
                raise ActionError(f"{spec.kind}.{p.name}: text of at most {p.maximum} "
                                  "characters needed")
        elif p.type == "argv":
            if not isinstance(value, (list, tuple)) or len(value) > p.maximum or \
                    not all(isinstance(a, str) and "\0" not in a for a in value):
                raise ActionError(f"{spec.kind}.{p.name}: a list of at most {p.maximum} "
                                  "strings without NUL characters needed")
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
    if kind == "chord":
        mods = [n for bit, n in MOD_NAMES if action.get("mods", 0) & bit]
        usages = [action.get(p, 0) for p in ("usage", "usage2", "usage3")]
        names = [key_name(u) if key_name else f"0x{u:02X}" for u in usages if u]
        return "+".join(mods + names)
    if kind == "consumer":
        usage = action.get("usage", 0)
        return consumer_name(usage) if consumer_name else f"Media 0x{usage:03X}"
    if kind == "browser":
        return f"Browser {action.get('op', 'home')}"
    if kind == "macro":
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
        if op == "lock":
            return f"DPI lock {action.get('dpi', 400)}"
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
    if kind == "host-macro":
        mode = action.get("mode", "once")
        suffix = f" x{action.get('count', 1)}" if mode == "count" else \
            ("" if mode == "once" else f" ({mode})")
        return f"Host macro {action.get('macro', 0) + 1}{suffix}"
    if kind == "text":
        text = action.get("text", "").replace("\n", "⏎")
        return f"Type “{text[:24]}{'…' if len(text) > 24 else ''}”"
    if kind == "command":
        argv = action.get("argv") or []
        return f"Run {argv[0].rsplit('/', 1)[-1]}" if argv else "Run a program"
    if kind == "chord":
        mods = [n for bit, n in MOD_NAMES if action.get("mods", 0) & bit]
        usages = [u for u in (action.get(p, 0) for p in ("usage", "usage2", "usage3")) if u]
        return "+".join(mods + [key_name(u) if key_name else f"0x{u:02X}" for u in usages])
    if kind == "repeat":
        button = action.get("button", "right")
        usage = action.get("usage", 0)
        what = (key_name(usage) if key_name else f"0x{usage:02X}") if button == "key" \
            else f"{button.capitalize()} click"
        return f"{what} x{action.get('count', 3)}"
    if kind == "polling-step":
        return f"Polling rate {action.get('op', 'up')}"
    return spec.label
