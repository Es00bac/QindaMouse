"""Qt-free presentation of specs, art and configs for the QindaTK scene.

Everything here turns core objects into plain dicts and lists (what QML
receives through ``QVariantMap`` properties): labels, icons, the action
picker groups a spec allows, the art views as path data, and the wording
for support levels. Binding labels use ``qindamouse.keys`` so the window and
the CLI describe a binding the same way.
"""
from __future__ import annotations

from .. import actions as act
from .. import art, keys, parity
from ..diff import Change
from ..model import DeviceSpec, MouseConfig
from ..input import codes
from ..verification import metadata_error, write_block_reason

STATE_LABELS = {"error": "Cannot open", "demo": "Demo", "connected": "Open now",
                "available": "Plugged in"}

PAGES = (
    ("buttons", "Buttons", "mouse-pointer-2"),
    ("performance", "Performance", "gauge"),
    ("lighting", "Lighting", "palette"),
    ("macros", "Macros", "list-ordered"),
    ("device", "Device", "cpu"),
)

KIND_ICONS = {
    "default": "rotate-ccw", "disabled": "circle-off", "mouse": "mouse-pointer-2",
    "double-click": "mouse-pointer", "scroll": "move-vertical", "fire": "crosshair",
    "key": "keyboard", "consumer": "music", "browser": "globe", "macro": "list-ordered",
    "dpi": "gauge",
    "profile": "layers", "polling-cycle": "activity", "lighting-toggle": "sun",
    "lighting-cycle": "palette", "layer-shift": "arrow-big-up",
    "host-macro": "wand-sparkles", "text": "type",
    "command": "terminal",
    "chord": "keyboard",
    "repeat": "repeat", "polling-step": "arrow-up-down",
    "polling-up": "chevrons-up", "polling-down": "chevrons-down", "recoil": "target",
    "battery-check": "battery",
}
KIND_HINTS = {
    "default": "Whatever the firmware does with this button out of the box.",
    "disabled": "The button does nothing.",
    "double-click": "One press sends two left clicks.",
    "polling-cycle": "Each press steps to the next polling rate.",
    "lighting-toggle": "Each press turns the lighting on or off.",
    "lighting-cycle": "Each press steps to the next lighting effect.",
    "host-macro": "Plays a macro from QindaMouse's own library: no length limit.",
    "text": "Types the text (US keyboard layout).",
    "command": "Starts a program with its arguments, without a shell.",
    "layer-shift": "While held, the other buttons use their shift-layer bindings.",
    "chord": "Several keys pressed together, with modifiers.",
    "repeat": "One press repeats a mouse button or a key several times.",
    "polling-step": "Each press raises or lowers the polling rate one step.",
    "browser": "The mouse reports the function and the input service runs it "
               "on the desktop (home, back, forward, search, ...).",
    "polling-up": "Each press steps to the next higher polling rate.",
    "polling-down": "Each press steps to the next lower polling rate.",
    "recoil": "Plays a macro slot through the firmware's gun-file (recoil control) function.",
    "battery-check": "Each press shows the battery level on the mouse's lights.",
}
HOST_NOTE = ("Run by QindaMouse: these work while the QindaMouse input service runs "
             "(Device page).")
CHOICE_LABELS = {
    "left": "Left", "right": "Right", "middle": "Middle", "back": "Back",
    "forward": "Forward", "up": "Up", "down": "Down", "cycle": "Cycle",
    "shift": "Sniper", "stage": "Stage", "select": "Select", "once": "Once",
    "count": "Repeat", "hold": "While held", "toggle": "Toggle",
    "lock": "Lock",
    "key": "Key",
    "default": "Default",
    "any-key": "Until any key", "all": "All lights", "logo": "Logo",
    "strip": "Light strip",
}
MODE_LABELS = {
    "off": "Off", "steady": "Steady", "breathing": "Breathing", "cycle": "Spectrum",
    "wave": "Wave", "reactive": "Reactive", "neon": "Neon", "flash": "Flash",
    "tail": "Tail", "rave": "Rave", "flicker": "Flicker", "random": "Random",
    "reaction": "Reaction", "custom": "Custom",
    "trail": "Trail", "spectrum-breathing": "Spectrum breathing",
    "rainbow": "Rainbow",
    "comet": "Comet", "comet-random": "Comet, random colours", "battery": "Battery level",
}
MODE_ICONS = {
    "off": "circle-off", "steady": "sun", "breathing": "wind", "cycle": "palette",
    "wave": "waypoints", "reactive": "zap", "neon": "sparkles", "flash": "zap",
    "tail": "wind", "rave": "palette", "flicker": "zap", "random": "sparkles",
    "reaction": "zap", "custom": "paintbrush", "trail": "orbit",
    "spectrum-breathing": "blend", "rainbow": "rainbow",
    "comet": "orbit", "comet-random": "orbit", "battery": "battery-medium",
}
ANIMATED_MODES = ("breathing", "cycle", "wave", "reactive", "neon", "flash",
                  "tail", "rave", "flicker", "random", "reaction", "trail", "spectrum-breathing", "comet", "comet-random")
VIEW_ORDER = ("top", "left", "right", "front", "bottom")
VIEW_LABELS = {"top": "Overview", "left": "Thumb controls", "right": "Right controls",
               "front": "Front", "bottom": "Underside", "m900":"M900 overview",
               "m900-thumb":"M900 thumb controls"}
CHANGE_ICONS = {"button": "mouse-pointer-2", "dpi": "gauge", "polling": "activity",
                "zone": "palette", "setting": "sliders-horizontal", "macro": "list-ordered",
                "active-profile": "layers", "host-binding": "monitor", "app-binding": "focus",
                "app-profile": "focus", "host-macro": "wand-sparkles"}
DIRECTION_LABELS = {"left": "Left", "right": "Right", "up": "Up", "down": "Down",
                    "in": "Inward", "out": "Outward", "clockwise": "Clockwise",
                    "counterclockwise": "Anticlockwise"}
MOUSE_CODES = ((0x01, "Left button"), (0x02, "Right button"), (0x04, "Middle button"),
               (0x08, "Back button"), (0x10, "Forward button"))

# Support labels describe the evidence behind the implementation. Hardware
# ownership/testing is not a condition for using vendor-derived configuration.
SUPPORT = {
    "verified": {
        "label": "Verified", "variant": "success", "icon": "circle-check",
        "summary": "Configuration protocol verified",
        "detail": "Configuration behavior is verified against vendor software, "
                  "reference traffic or device checks. Changes apply directly.",
    },
    "read-verified": {
        "label": "Read-verified", "variant": "info", "icon": "eye",
        "summary": "Read path verified; vendor-derived writes",
        "detail": "The read path is verified. Configuration writes use the vendor-derived "
                  "protocol; physical-device testing is optional.",
    },
    "decoded": {
        "label": "Decoded", "variant": "info", "icon": "search",
        "summary": "Decoded from the vendor's software",
        "detail": "Configuration behavior is decoded from the vendor's utilities and "
                  "drivers. Available operations use those protocol definitions; "
                  "physical-device testing is optional.",
    },
}
EXPERIMENTAL_TEXT = (
    "Configuration uses the vendor-derived protocol. QindaMouse saves a backup "
    "before the first write to a non-verified device. Restore availability depends "
    "on the operations its driver implements.")


def action_text(action: dict | None) -> str:
    if not action:
        return "Unknown"
    return act.describe(action, keys.key_name, keys.consumer_name)


def action_keys(action: dict | None) -> list[str]:
    """The keys of a keyboard binding, one entry per key cap."""
    if not action or action.get("kind") not in ("key", "chord"):
        return []
    mods = [name for bit, name in act.MOD_NAMES if action.get("mods", 0) & bit]
    if action["kind"] == "chord":
        return mods + [keys.key_name(action.get(p, 0)) for p in ("usage", "usage2", "usage3")
                       if action.get(p, 0)]
    return mods + [keys.key_name(action.get("usage", 0))]


def kind_info(kind: str) -> dict:
    spec = act.ACTION_KINDS[kind]
    return {"kind": kind, "label": spec.label, "icon": KIND_ICONS.get(kind, "circle"),
            "category": spec.category, "hint": KIND_HINTS.get(kind, "")}


def action_groups(spec: DeviceSpec) -> list[dict]:
    """The action picker: ``actions.CATEGORIES`` limited to the spec's kinds."""
    allowed = set(spec.actions) | {"default"}
    groups = []
    for category in act.CATEGORIES:
        kinds = [kind_info(k) for k, a in act.ACTION_KINDS.items()
                 if a.category == category and k in allowed]
        if kinds:
            groups.append({"category": category, "kinds": kinds})
    return groups


def host_groups(spec: DeviceSpec, app_scope: bool = False) -> list[dict]:
    """The picker's "Run by QindaMouse" group: the host-only kinds, plus the host
    versions of kinds this firmware lacks (every host kind for one application)."""
    kinds = [k for k in act.HOST_KINDS if act.host_only(k)] + \
        [k for k in act.HOST_KINDS if not act.host_only(k)
         and (app_scope or k not in spec.actions)]
    return [{"category": act.HOST_CATEGORY, "host": True, "hint": HOST_NOTE,
             "kinds": [kind_info(k) for k in kinds]}]


def choices(param: str, values) -> list[dict]:
    return [{"value": v, "text": CHOICE_LABELS.get(v, str(v).title()),
             "tooltip": f"{param}: {v}"} for v in values]


def pages(spec: DeviceSpec | None) -> list[dict]:
    shown = []
    for page, label, icon in PAGES:
        if spec is not None:
            if page == "performance" and not (spec.dpi or spec.polling or spec.settings):
                continue
            if page == "lighting" and not spec.zones:
                continue
            # the Macros page also holds the host macro library, for every mouse
        elif page not in ("buttons", "device"):
            continue
        shown.append({"id": page, "label": label, "icon": icon})
    return shown


def support_info(level: str) -> dict:
    info = dict(SUPPORT.get(level, SUPPORT["decoded"]))
    info["level"] = level
    info["needsOptIn"] = False
    return info


def setting_rows(spec: DeviceSpec, now: dict, before: dict, profile_now: dict,
                 profile_before: dict) -> list[dict]:
    """The spec's settings grouped for the Performance page: [{group, items}]."""
    groups: dict[str, list] = {}
    for s in spec.settings:
        values, old = (profile_now, profile_before) if s.scope == "profile" else (now, before)
        value = values.get(s.id, s.default)
        groups.setdefault(s.group, []).append({
            "id": s.id, "label": s.label, "type": s.type, "hint": s.hint, "scope": s.scope,
            "value": value, "known": s.id in values, "text": s.text(value),
            "changed": s.id in values and values.get(s.id) != old.get(s.id),
            "choices": [{"value": v, "text": t} for v, t in s.choices],
            "min": s.min, "max": s.max, "step": s.step, "unit": s.unit})
    return [{"group": g, "items": items} for g, items in groups.items()]


def parity_map(spec: DeviceSpec) -> dict:
    """What the vendor's Windows software offers that QindaMouse still lacks."""
    missing = parity.gaps(spec)
    return {"audited": missing is not None, "complete": missing == [],
            "missing": [parity.label(spec, f) for f in missing or ()],
            "count": len(spec.windows)}


def spec_map(spec: DeviceSpec) -> dict:
    d, m = spec.dpi, spec.macros
    return {
        "id": spec.id, "name": spec.name, "vendor": spec.vendor, "family": spec.family,
        "support": spec.support, "notes": spec.notes, "sources": list(spec.sources),
        "buttons": [{"id": b.id, "label": b.label, "view": b.view, "group": b.group}
                    for b in spec.buttons],
        "actions": list(spec.actions), "actionGroups": action_groups(spec),
        "remappable": bool(spec.actions),
        "dpi": None if d is None else {
            "min": d.min, "max": d.max, "step": d.step, "stages": d.stages,
            "perAxis": d.per_axis, "stageColors": d.stage_colors},
        "polling": list(spec.polling), "profiles": spec.profiles,
        "layers": [{"id": l.id, "label": l.label} for l in spec.layers],
        "zones": [{"id": z.id, "label": z.label} for z in spec.zones],
        "settings": [{"id": s.id, "label": s.label, "type": s.type, "group": s.group}
                     for s in spec.settings],
        "parity": parity_map(spec),
        "macros": None if m is None else {
            "slots": m.slots, "maxEvents": m.max_events, "delays": m.delays,
            "nameLength": m.name_length},
        "pages": pages(spec),
    }


def art_views(spec: DeviceSpec, bounds) -> list[dict]:
    """The spec's art as path data, in view order.

    ``bounds(element_id, view_name)`` returns ``[x, y, w, h]`` in SVG user
    units. QtSvg isolates the view, so repeated controls anchor correctly.
    """
    views = art.load_art(spec.art)
    order = sorted(views, key=lambda n: (VIEW_ORDER.index(n) if n in VIEW_ORDER
                                         else len(VIEW_ORDER), n))
    known = {b.id for b in spec.buttons}
    zones = {z.id for z in spec.zones}
    out = []
    for name in order:
        view = views[name]
        elements = []
        for e in view.elements:
            if e.role == "button" and e.ref not in known:
                role = "shell"           # art for a button this model does not have
            elif e.role == "zone" and e.ref not in zones:
                role = "shell"
            else:
                role = e.role
            elements.append({"id": e.id, "role": role, "ref": e.ref, "d": e.d,
                             "tone": e.tone, "stroke": e.stroke,
                             "overlay": e.overlay,
                             "bounds": bounds(e.id,name) if e.id else None})
        out.append({
            "name": name, "kind":view.kind, "label": VIEW_LABELS.get(name, name.title()), "box": list(view.box),
            "elements": elements,
            "buttons": [e["ref"] for e in elements if e["role"] == "button"],
            "zones": [e["ref"] for e in elements if e["role"] == "zone"],
        })
    return out


def binding_map(spec: DeviceSpec, staged: MouseConfig, device: MouseConfig,
                profile: int, layer: str = "", *, software=None, saved=None,
                scope: str = "") -> dict:
    """Button id -> what the callouts, the art and the inspector show. A software
    binding (``software``, for the application ``scope`` or all applications)
    is shown instead of the firmware binding it rides on."""
    now = staged.profile(profile).buttons
    before = device.profile(profile).buttons if profile < len(device.profiles) else {}
    host_now = _host_bindings(software, scope) if not layer else {}
    host_before = _host_bindings(saved, scope) if not layer else {}
    out = {}
    for b in spec.buttons:
        key = f"{b.id}@{layer}" if layer else b.id
        default = spec.binding_default(key)
        action = now.get(key) or {"kind": "default"}
        old = before.get(key) or {"kind": "default"}
        info = kind_info(action["kind"])
        out[b.id] = {
            "id": b.id, "label": b.label, "view": b.view, "group": b.group,
            "text": action_text(action), "kind": action["kind"], "kindLabel": info["label"],
            "icon": info["icon"], "category": info["category"],
            "keys": action_keys(action),
            "changed": act.normalize(action) != act.normalize(old),
            "isDefault": act.normalize(action) == act.normalize(default)
                         or action["kind"] == "default",
            "defaultText": action_text(default),
            "host": False,
        }
        host = host_now.get(b.id)
        if host is not None:
            info = kind_info(host["kind"])
            out[b.id].update({
                "host": True, "firmwareText": out[b.id]["text"], "text": action_text(host),
                "kind": host["kind"], "kindLabel": info["label"], "icon": info["icon"],
                "category": info["category"], "keys": action_keys(host), "isDefault": False,
                "changed": out[b.id]["changed"] or host != host_before.get(b.id)})
        elif b.id in host_before:
            out[b.id]["changed"] = True
    return out


def _host_bindings(software, scope: str) -> dict:
    if software is None:
        return {}
    merged = dict(software.bindings)
    app = software.app(scope) if scope else None
    if app is not None:
        merged.update(app.bindings)
    return merged


def change_row(change: Change, spec: DeviceSpec) -> dict:
    if change.kind == "button":
        where = f"Profile {change.profile + 1}: " if spec.profiles > 1 else ""
        text = f"{where}{spec.binding_label(change.key)} → {action_text(change.new)}"
    elif change.kind == "zone":
        where = f"Profile {change.profile + 1}: " if spec.profiles > 1 else ""
        label = next((z.label for z in spec.zones if z.id == change.key), change.key)
        state = change.new
        text = f"{where}{label}: {MODE_LABELS.get(state.mode, state.mode)}, " \
               f"#{state.color[0]:02x}{state.color[1]:02x}{state.color[2]:02x}, " \
               f"{state.brightness}%"
    elif change.kind == "macro":
        macro = change.new
        name = f" '{macro.name}'" if macro is not None and macro.name else ""
        text = (f"Macro {int(change.key) + 1} cleared" if macro is None else
                f"Macro {int(change.key) + 1}{name}: {len(macro.events)} events")
    elif change.kind in ("host-binding", "app-binding"):
        app, _, button = change.key.rpartition("/")
        try:
            label = spec.button(button).label
        except KeyError:
            label = button
        what = action_text(change.new) if change.new else "no longer run by QindaMouse"
        text = f"{app + ': ' if app else ''}{label} → {what}"
    elif change.kind == "host-macro":
        macro = change.new
        name = f" '{macro.name}'" if macro is not None and macro.name else ""
        text = (f"Host macro {int(change.key) + 1} deleted" if macro is None else
                f"Host macro {int(change.key) + 1}{name}: {len(macro.events)} events")
    else:
        text = change.describe(spec).replace("->", "→")
        text = text[:1].upper() + text[1:]
    return {"kind": change.kind, "icon": CHANGE_ICONS.get(change.kind, "circle-dot"),
            "text": text}


def macro_event_label(kind: str, code: int) -> str:
    if kind == "key":
        return keys.key_name(code)
    if kind == "consumer":
        return keys.consumer_name(code)
    if kind == "mouse":
        return dict(MOUSE_CODES).get(code, f"Mouse 0x{code:02X}")
    if kind == "move":
        return "Move"
    if kind == "scroll":
        steps = f" x{abs(code)}" if abs(code) > 1 else ""
        return ("Wheel up" if code > 0 else "Wheel down") + steps
    return "Delay"


def macro_event_icon(kind: str, code: int) -> str:
    if kind == "key":
        return "command" if code in keys.MODIFIER_USAGES else "keyboard"
    return {"mouse": "mouse-pointer", "consumer": "music", "move": "move", "scroll": "move-vertical"}.get(kind, "timer")


def key_choices() -> list[dict]:
    return [{"usage": u, "text": n} for u, n in sorted(keys.KEY_NAMES.items())]


def media_choices() -> list[dict]:
    icons = {0xB5: "skip-forward", 0xB6: "skip-back", 0xB7: "square", 0xCD: "play",
             0xE2: "volume-x", 0xE9: "volume-2", 0xEA: "volume-2", 0x183: "music",
             0x18A: "mail", 0x192: "calculator", 0x194: "folder-open", 0x221: "search",
             0x223: "house", 0x224: "arrow-left", 0x225: "arrow-right",
             0x226: "circle-x", 0x227: "refresh-cw", 0x22A: "star", 0x6F: "sun",
             0x70: "moon"}
    return [{"usage": u, "text": n, "icon": icons.get(u, "music")}
            for u, n in keys.CONSUMER_NAMES.items()]


def browser_choices() -> list[dict]:
    """The browser functions vendors bind as host-dispatched consumer codes."""
    icons = {0x223: "house", 0x224: "arrow-left", 0x225: "arrow-right",
             0x226: "circle-x", 0x227: "refresh-cw", 0x221: "search", 0x22A: "star"}
    return [{"usage": u, "op": op, "text": keys.CONSUMER_NAMES.get(u, f"Browser 0x{u:03X}"),
             "icon": icons.get(u, "globe")}
            for op, u in zip(("home", "back", "forward", "stop", "refresh", "search", "favorites"),
                             (0x223, 0x224, 0x225, 0x226, 0x227, 0x221, 0x22A))]


def _allowed(spec: DeviceSpec | None, kind: str, param: str, values) -> list:
    """``values`` limited by the spec's ``params`` (order kept)."""
    if spec is None:
        return list(values)
    limit = spec.limit(kind, param)
    out = [v for v in values if v not in act.opt_in(kind, param) or
           v in limit.get("choices", ())]
    if "choices" in limit:
        out = [v for v in out if v in limit["choices"]]
    if "min" in limit:
        out = [v for v in out if v >= limit["min"]]
    if "max" in limit:
        out = [v for v in out if v <= limit["max"]]
    if "mask" in limit:
        out = [v for v in out if not v & ~limit["mask"]]
    return out


def _dpi_lock_values(spec: DeviceSpec | None) -> list[int]:
    """The DPI values a "dpi" lock binding may hold: the spec's choices, else its range."""
    if spec is None or spec.dpi is None or \
            "lock" not in spec.limit("dpi", "op").get("choices", ()):
        return []
    limit = spec.limit("dpi", "dpi")
    if "choices" in limit:
        return list(limit["choices"])
    return list(range(spec.dpi.min, spec.dpi.max + 1, spec.dpi.step))


def options(spec: DeviceSpec | None = None) -> dict:
    """The tables the scene needs, limited to what ``spec``'s firmware can store."""
    mod_bits = [bit for bit, _ in act.MOD_NAMES]
    allowed_bits = set(_allowed(spec, "key", "mods", mod_bits))
    keys_allowed = set(_allowed(spec, "key", "usage", list(keys.KEY_NAMES)))
    media_allowed = set(_allowed(spec, "consumer", "usage", list(keys.CONSUMER_NAMES)))
    browser_allowed = set(_allowed(spec, "browser", "op",
                                   [c["op"] for c in browser_choices()]))
    return {
        "kinds": {k: kind_info(k) for k in act.ACTION_KINDS},
        "mouseButtons": choices("button", _allowed(spec, "mouse", "button", act.MOUSE_BUTTONS)),
        "scrollDirs": choices("dir", _allowed(spec, "scroll", "dir", act.SCROLL_DIRS)),
        "dpiOps": choices("op", _allowed(spec, "dpi", "op", act.DPI_OPS)),
        "profileOps": choices("op", _allowed(spec, "profile", "op", act.PROFILE_OPS)),
        "macroModes": choices("mode", _allowed(spec, "macro", "mode", act.MACRO_MODES)),
        "repeatButtons": choices("button", _allowed(spec, "repeat", "button",
                                                     act.MOUSE_BUTTONS + ("key",))),
        "pollingOps": choices("op", _allowed(spec, "polling-step", "op", ("up", "down"))),
        "chordModifiers": [{"bit": bit, "text": name} for bit, name in act.MOD_NAMES
                           if bit in set(_allowed(spec, "chord", "mods", mod_bits))],
        "dpiLockValues": [{"value": v, "text": f"{v} DPI"} for v in _dpi_lock_values(spec)],
        "fireButtons": choices("button", _allowed(spec, "fire", "button", act.FIRE_BUTTONS)),
        "lightToggles": [dict(c, text="DPI indicator" if c["value"] == "dpi" else c["text"])
                         for c in choices("zone", _allowed(spec, "lighting-toggle", "zone",
                                                           act.LIGHT_TOGGLES))],
        "modifiers": [{"bit": bit, "text": name} for bit, name in act.MOD_NAMES
                      if bit in allowed_bits],
        "keys": [k for k in key_choices() if k["usage"] in keys_allowed],
        "media": [m for m in media_choices() if m["usage"] in media_allowed],
        "browser": [b for b in browser_choices() if b["op"] in browser_allowed],
        "limits": dict(spec.params) if spec is not None else {},
        "modeLabels": MODE_LABELS, "modeIcons": MODE_ICONS,
        "directionLabels": DIRECTION_LABELS,
        "animatedModes": list(ANIMATED_MODES),
        "mouseCodes": [{"code": c, "text": t} for c, t in MOUSE_CODES],
        "experimentalText": EXPERIMENTAL_TEXT,
        "support": {level: support_info(level) for level in SUPPORT},
        # software bindings: whatever the computer can send, firmware limits aside
        "host": {"modifiers": [{"bit": bit, "text": name} for bit, name in act.MOD_NAMES],
                 "keys": [k for k in key_choices() if k["usage"] in codes.HID_KEYS],
                 "media": [m for m in media_choices() if m["usage"] in codes.CONSUMER_KEYS],
                 "mouseButtons": choices("button", act.MOUSE_BUTTONS),
                 "scrollDirs": choices("dir", act.SCROLL_DIRS),
                 "macroModes": choices("mode", act.HOST_MACRO_MODES), "note": HOST_NOTE},
    }


def device_row(entry, current: str, error: str = "") -> dict:
    """One line of the device switcher; ``current`` is the open entry's key."""
    info = support_info(entry.spec.support)
    state = ("error" if error else "demo" if entry.demo else
             "connected" if entry.key == current else "available")
    label = STATE_LABELS[state]
    detail = "Demo, nothing is written to hardware"
    if not entry.demo:
        detail = f"{label} · {entry.node.path.decode(errors='replace')}" + \
                 (f" · {entry.node.product}" if entry.node.product else "")
    return {"key": entry.key, "id": entry.spec.id, "name": entry.spec.name,
            "vendor": entry.spec.vendor, "support": entry.spec.support,
            "supportLabel": info["label"], "supportVariant": info["variant"],
            "demo": entry.demo, "current": entry.key == current, "state": state,
            "stateLabel": label, "error": error, "detail": detail}


def device_map(entry, config: MouseConfig | None, experimental: bool, writable: bool) -> dict:
    """The open mouse: identity, support level, write state and what it reports."""
    if entry is None:
        return {"connected": False, "name": "", "vendor": "", "support": "", "demo": False,
                "writable": False, "needsOptIn": False, "experimental": False, "info": [],
                "supportInfo": {}, "parity": {}}
    spec = entry.spec
    verification_reason = "" if entry.demo else write_block_reason(spec)
    support = support_info(spec.support)
    if verification_reason:
        if metadata_error(spec):
            support.update(summary="Protocol metadata needs repair", detail=verification_reason)
        else:
            verification_reason = "Some operations are unavailable. " + \
                spec.driver["write_verification"]["reason"].strip()
            support.update(summary="Some operations unavailable", detail=verification_reason)
    rows = [{"key": "Vendor", "value": spec.vendor}, {"key": "Model", "value": spec.name},
            {"key": "Driver family", "value": spec.family}]
    if not entry.demo:
        node = entry.node
        rows += [{"key": "USB id", "value": f"{node.vid:04x}:{node.pid:04x}"},
                 {"key": "Node", "value": node.path.decode(errors="replace")}]
        if node.product:
            rows.append({"key": "Product", "value": node.product})
    for name, value in sorted((config.info if config else {}).items()):
        if name != "demo" and not str(name).startswith('_'):
            rows.append({"key": str(name).replace("_", " ").capitalize(), "value": str(value)})
    return {"connected": True, "key": entry.key, "id": spec.id, "name": spec.name,
            "vendor": spec.vendor, "family": spec.family, "support": spec.support,
            "supportInfo": support, "demo": entry.demo,
            "needsOptIn": spec.writes_need_opt_in, "experimental": experimental,
            "verificationPending": bool(verification_reason),
            "verificationReason": verification_reason,
            "writable": writable, "notes": spec.notes, "sources": list(spec.sources),
            "info": rows, "parity": parity_map(spec), "hasFactory": bool(spec.factory), "path": "" if entry.demo else entry.node.path.decode(errors="replace")}


def live_status(raw: dict, config: MouseConfig | None) -> dict:
    """``Driver.status()`` for the HUD; -1 marks what the mouse did not report."""
    active = raw.get("active_profile")
    stage = raw.get("dpi_stage")
    dpi = raw.get("dpi")
    if dpi is None and stage is not None and stage >= 0 and config is not None:
        profile = config.profiles[active] if active is not None and \
            0 <= active < len(config.profiles) else config.profile()
        if profile.dpi is not None and stage < len(profile.dpi.stages):
            dpi = profile.dpi.stages[stage].x
    battery = raw.get("battery")
    return {"battery": -1 if battery is None else battery, "charging": bool(raw.get("charging")),
            "activeProfile": -1 if active is None else active,
            "dpi": -1 if dpi is None else dpi, "dpiStage": -1 if stage is None else stage}


def can_switch_profile(driver, config: MouseConfig | None) -> bool:
    """Whether the driver can make another profile active (a pure trial plan)."""
    if driver is None or config is None or len(config.profiles) < 2:
        return False
    trial = config.copy()
    trial.active_profile = (config.active_profile + 1) % len(config.profiles)
    try:
        driver.plan(config, trial)
    except Exception:  # NotSupported: the profile follows the mouse's own button
        return False
    return True


# --- the input service (Device page) -----------------------------------------------

SERVICE_START = "systemctl --user enable --now qindamouse-service.service"
UDEV_FIX = ("Install app-misc/qindamouse through Portage with USE=input-service, then "
            "start the user input service. The package refreshes attached-device "
            "access and loads uinput for the running kernel.")


def service_map(data: dict | None, running: bool, entry, uinput_state: str,
                events: list[dict], bound: bool, gaps: dict, warnings: list[str],
                spec: DeviceSpec | None = None) -> dict:
    """The input service as the Device page explains it: running or not, what it
    does with this mouse, focus tracking, and what to fix."""
    device = None
    if running and entry is not None and not entry.demo:
        path = entry.node.path.decode(errors="replace")
        device = next((d for d in data.get("devices", ()) if d.get("id") == entry.spec.id
                       and d.get("node") == path), None)
    problems = []
    if uinput_state in ("denied", "missing"):
        problems.append({"text": "QindaMouse may not create virtual input devices "
                                 f"(/dev/uinput {uinput_state}).", "fix": UDEV_FIX})
    denied = [e["path"] for e in events if not e["ok"]]
    if denied:
        problems.append({"text": "No permission to read " + ", ".join(denied) + ".",
                         "fix": UDEV_FIX})
    if device is not None and device.get("state") in ("denied", "blocked", "error"):
        problems.append({"text": device.get("detail", ""), "fix": ""})
    if device is not None and device.get("note"):
        problems.append({"text": device["note"], "fix": ""})
    for button, profiles in sorted(gaps.items()):
        label = button
        if spec is not None:
            try:
                label = spec.button(button).label
            except KeyError:
                pass
        where = "" if spec is None or spec.profiles <= 1 else \
            " in onboard profile " + ", ".join(str(p + 1) for p in profiles)
        problems.append({"text": f"{label} sends nothing QindaMouse can recognise{where}.",
                         "fix": "Choose its action again so QindaMouse can give it a free key."})
    problems += [{"text": w, "fix": ""} for w in warnings]
    if running:
        title, variant, icon = "Input service running", "success", "circle-check"
        if entry is not None and entry.demo:
            text = "A demo mouse is not handled; software bindings stay in this window."
        elif device is not None:
            text = device.get("detail", "")
        else:
            text = "This mouse has no software bindings yet." if not bound else \
                "It has not picked up this mouse yet."
    else:
        title = "Input service not running"
        variant, icon = ("warning", "triangle-alert") if bound else ("info", "info")
        text = ("Software bindings (Run by QindaMouse) work while the input service "
                "runs. Start it once and it starts with every login:")
    focus = (data or {}).get("focus", {}) if running else {}
    if not running:
        focus_text = ""
    elif focus.get("available"):
        app = ", ".join(focus.get("app") or ()) or "nothing"
        focus_text = f"Follows the focused application through {focus.get('label')}: {app}."
    else:
        focus_text = (focus.get("detail") or "focus tracking unavailable").capitalize() + \
            "; per-application profiles do not switch."
    return {"running": running, "title": title, "variant": variant, "icon": icon,
            "text": text, "start": "" if running else SERVICE_START, "focus": focus_text,
            "problems": problems, "recent": list(focus.get("recent", ()))}
