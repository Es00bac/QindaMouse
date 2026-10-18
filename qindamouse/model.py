"""Device specs (what a mouse has) and configs (what it is set to).

Specs are loaded from ``qindamouse/devices/*.json`` (see docs/DESIGN.md).
Configs are what drivers read and write; they are plain dataclasses that
copy, compare and serialize cheaply, so staging is ``deepcopy`` + edit.
"""
from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field

from . import actions as act
from .verification import metadata_error

SUPPORT_LEVELS = ("verified", "read-verified", "decoded")
LIGHTING_MODES = ("off", "steady", "breathing", "cycle", "wave", "reactive",
                  "neon", "flash", "tail", "rave", "flicker", "random",
                  "reaction", "custom", "trail", "spectrum-breathing", "rainbow", "comet", "comet-random", "battery")
LIGHTING_DIRECTIONS = ("left", "right", "up", "down", "in", "out", "clockwise",
                       "counterclockwise")
SETTING_TYPES = ("bool", "choice", "range", "text")
SETTING_SCOPES = ("device", "profile")

# What a vendor's Windows software can do with a model (spec ``windows``), so
# parity.gaps() can say what QindaMouse still lacks. Prefixed entries name one
# item: "action:<kind>", "setting:<id>", "lighting:<mode>", "zone:<id>"; the
# item need not exist yet, which is how a gap is recorded.
WINDOWS_FEATURES = {
    "buttons": "Button remapping",
    "macros": "Onboard macros",
    "dpi": "DPI stages",
    "dpi-xy": "Separate X and Y DPI",
    "dpi-colors": "DPI stage colours",
    "dpi-calibration": "DPI calibration/tuning",
    "polling": "Polling rate",
    "lighting": "Lighting",
    "profiles": "Onboard profiles",
    "battery": "Battery level",
    "pairing": "Receiver pairing",
    "calibration": "Surface calibration",
    "reset": "Restore factory settings",
    "firmware-update": "Firmware update",
    "software-macros": "Macros run by the software",
    "app-profiles": "Per-application profiles",
    "host-mail": "Open mail from the vendor host software",
    "microphone-mute": "Microphone mute from the vendor host software",
    "layers": "Second button layer (shift)",
}
WINDOWS_PREFIXES = ("action", "setting", "lighting", "zone")


class SpecError(ValueError):
    pass


def _hex16(value, where: str) -> int:
    try:
        number = int(value, 16) if isinstance(value, str) else int(value)
    except (TypeError, ValueError):
        raise SpecError(f"{where}: not a hex id: {value!r}") from None
    if not 0 <= number <= 0xFFFF:
        raise SpecError(f"{where}: {value!r} out of range")
    return number


def _release(value, where: str) -> tuple[int, int]:
    """A bcdDevice range ["0100", "01ff"]: models sharing one PID differ by revision."""
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise SpecError(f"{where}: release must be [min, max]")
    low, high = (_hex16(v, where) for v in value)
    if low > high:
        raise SpecError(f"{where}: release range {value!r} is empty")
    return low, high


def _feature_report(value, where: str) -> tuple[int, int]:
    if not isinstance(value, (list, tuple)) or len(value) != 2 or \
            any(isinstance(v, bool) or not isinstance(v, int) for v in value):
        raise SpecError(f"{where}: feature_report must be [report ID, body bytes]")
    report_id, length = value
    if not 0 <= report_id <= 255 or not 1 <= length <= 4096:
        raise SpecError(f"{where}: invalid feature report ID or size")
    return report_id, length


@dataclass(frozen=True)
class UsbMatch:
    vid: int
    pid: int
    interface: int | None = None
    usage_page: int | None = None
    usage: int | None = None
    label: str = ""
    receiver: bool = False        # a receiver PID several models share: probed
    product: str = ""             # case-insensitive substring of the USB product string
    release: tuple[int, int] | None = None   # bcdDevice range (inclusive) of this model
    feature_report: tuple[int, int] | None = None   # (report ID, body bytes), from host caps
    preferred_interface: int | None = None         # host's default; capabilities still required

    def matches(self, node) -> bool:
        if (node.vid, node.pid) != (self.vid, self.pid):
            return False
        have = getattr(node, "interface", None)
        if self.interface is not None and self.interface != have:
            return False
        if self.product and self.product.casefold() not in \
                (getattr(node, "product", "") or "").casefold():
            return False
        bcd = getattr(node, "release", None)
        if self.release is not None and (bcd is None or
                not self.release[0] <= bcd <= self.release[1]):
            return False
        if self.feature_report is not None:
            from .hidraw import report_sizes
            try:
                reports = report_sizes(getattr(node, "report_descriptor", b""))["feature"]
            except ValueError:
                return False
            report_id, length = self.feature_report
            if reports.get(report_id) != length:
                return False
        if self.usage_page is None and self.usage is None:
            return True
        collections = getattr(node, "usages", ()) or (
            (getattr(node, "usage_page", None), getattr(node, "usage", None)),)
        return any((self.usage_page is None or page == self.usage_page) and
                   (self.usage is None or usage == self.usage)
                   for page, usage in collections)


@dataclass(frozen=True)
class ButtonSpec:
    id: str
    label: str
    view: str
    default: dict
    group: str = ""
    driver: dict = field(default_factory=dict)
    layer_defaults: dict = field(default_factory=dict)   # layer id -> default action


@dataclass(frozen=True)
class LayerSpec:
    """A second set of bindings, active while a ``layer-shift`` button is held
    (Logitech G-shift, Razer Hypershift). Its bindings are stored in
    ``ProfileConfig.buttons`` under "<button id>@<layer id>"."""
    id: str
    label: str


@dataclass(frozen=True)
class DpiSpec:
    min: int
    max: int
    step: int
    stages: int
    per_axis: bool = False
    stage_colors: bool = False


@dataclass(frozen=True)
class ZoneSpec:
    id: str
    label: str
    modes: tuple[str, ...]
    color: bool = True
    brightness: bool = True
    speed: bool = False
    colors: int = 1               # colours one effect can take (2: dual-colour breathing)
    directions: tuple[str, ...] = ()   # wave/flow directions the firmware stores
    # colours per mode where they differ from ``colors`` (0: the mode takes no
    # colour, e.g. a battery gauge; 12: a colour cycle through a custom palette)
    mode_colors: dict = field(default_factory=dict)


@dataclass(frozen=True)
class MacroSpec:
    slots: int
    max_events: int
    delays: bool = True
    name_length: int = 0
    moves: bool = False           # events can move the pointer (MacroEvent kind "move")
    scroll: bool = False          # macros can hold wheel steps (MacroEvent kind "scroll")


@dataclass(frozen=True)
class SettingSpec:
    """One stored setting outside buttons/DPI/lighting: lift-off distance,
    debounce, angle snapping, sleep timers, wheel mode, ...

    ``type`` bool takes True/False, choice one of ``choices`` ((value, label),
    ...), range a whole number ``min``..``max`` in ``step``, text a string of
    at most ``max`` characters (UTF-16 code units, for onboard names).
    ``scope`` device keeps one value (``MouseConfig.settings``), profile one
    per onboard profile (``ProfileConfig.settings``).
    """
    id: str
    label: str
    type: str
    default: object
    scope: str = "device"
    group: str = "Sensor"
    choices: tuple = ()
    min: int = 0
    max: int = 0
    step: int = 1
    unit: str = ""
    hint: str = ""
    driver: dict = field(default_factory=dict)

    def problem(self, value) -> str | None:
        """Why ``value`` cannot be stored (None if it can)."""
        if self.type == "bool":
            return None if isinstance(value, bool) else f"{self.label} is either on or off"
        if self.type == "choice":
            return None if any(v == value for v, _ in self.choices) else \
                f"{self.label} cannot be {value!r}"
        if self.type == "text":
            if not isinstance(value, str):
                return f"{self.label} needs text"
            units = len(value.encode("utf-16-le")) // 2
            limit = f" at most {self.max} characters" if self.max else ""
            return None if not self.max or units <= self.max else \
                f"{self.label} holds{limit}"
        if isinstance(value, bool) or not isinstance(value, int):
            return f"{self.label} needs a whole number"
        if not self.min <= value <= self.max or (value - self.min) % self.step:
            unit = f" {self.unit}" if self.unit else ""
            steps = f" in steps of {self.step}" if self.step > 1 else ""
            return f"{self.label} is {self.min}-{self.max}{unit}{steps}"
        return None

    def text(self, value) -> str:
        if self.type == "bool":
            return "on" if value else "off"
        if self.type == "choice":
            return next((label for v, label in self.choices if v == value), str(value))
        if self.type == "text":
            return str(value)
        return f"{value} {self.unit}".strip()


@dataclass(frozen=True)
class DeviceSpec:
    id: str
    name: str
    vendor: str
    family: str
    support: str
    usb: tuple[UsbMatch, ...]
    art: str
    buttons: tuple[ButtonSpec, ...]
    actions: tuple[str, ...]
    dpi: DpiSpec | None = None
    polling: tuple[int, ...] = ()
    profiles: int = 1
    zones: tuple[ZoneSpec, ...] = ()
    macros: MacroSpec | None = None
    driver: dict = field(default_factory=dict)
    sources: tuple[str, ...] = ()
    notes: str = ""
    params: dict = field(default_factory=dict)   # "<kind>.<param>" -> limit
    settings: tuple[SettingSpec, ...] = ()
    layers: tuple[LayerSpec, ...] = ()
    windows: tuple[str, ...] = ()     # features of the vendor's Windows software
    factory: dict = field(default_factory=dict)  # factory dpi/polling/lighting

    def limit(self, kind: str, param: str) -> dict:
        """The spec's limit on one action parameter ({} when unrestricted)."""
        return self.params.get(f"{kind}.{param}", {})

    def button(self, button_id: str) -> ButtonSpec:
        for b in self.buttons:
            if b.id == button_id:
                return b
        raise KeyError(button_id)

    def setting(self, setting_id: str) -> SettingSpec:
        for s in self.settings:
            if s.id == setting_id:
                return s
        raise KeyError(setting_id)

    def binding(self, key: str) -> tuple[ButtonSpec, LayerSpec | None]:
        """The button and layer a binding key ("side-1" or "side-1@shift") names."""
        button_id, _, layer_id = key.partition("@")
        button = self.button(button_id)
        if not layer_id:
            return button, None
        for layer in self.layers:
            if layer.id == layer_id:
                return button, layer
        raise KeyError(key)

    def binding_default(self, key: str) -> dict:
        button, layer = self.binding(key)
        if layer is None:
            return button.default
        return button.layer_defaults.get(layer.id, {"kind": "default"})

    def binding_label(self, key: str) -> str:
        """ "Side 1", or "Side 1 (G-shift)" for a layer binding."""
        try:
            button, layer = self.binding(key)
        except KeyError:
            return key
        return button.label if layer is None else f"{button.label} ({layer.label})"

    @property
    def writes_need_opt_in(self) -> bool:
        # Support labels describe evidence, not permission to configure a mouse.
        # Vendor-derived protocols do not require physical-device confirmation.
        return False


def spec_from_dict(data: dict) -> DeviceSpec:
    where = data.get("id", "<spec>")
    try:
        support = data["support"]
        if support not in SUPPORT_LEVELS:
            raise SpecError(f"{where}: support {support!r} not in {SUPPORT_LEVELS}")
        kinds = tuple(data["actions"])
        for kind in kinds:
            if kind not in act.ACTION_KINDS:
                raise SpecError(f"{where}: unknown action kind {kind!r}")
            if act.host_only(kind):
                raise SpecError(f"{where}: {kind!r} runs on the computer; firmware "
                                "cannot store it")
        usb = tuple(UsbMatch(
            vid=_hex16(u["vid"], where), pid=_hex16(u["pid"], where),
            interface=u.get("interface"),
            usage_page=_hex16(u["usage_page"], where) if "usage_page" in u else None,
            usage=_hex16(u["usage"], where) if "usage" in u else None,
            label=u.get("label", ""), receiver=bool(u.get("receiver", False)),
            product=u.get("product", ""),
            release=_release(u["release"], where) if "release" in u else None,
            feature_report=_feature_report(u["feature_report"], where)
                           if "feature_report" in u else None,
            preferred_interface=int(u['preferred_interface']) if 'preferred_interface' in u else None)
            for u in data["usb"])
        buttons = []
        seen = set()
        for b in data["buttons"]:
            if b["id"] in seen:
                raise SpecError(f"{where}: duplicate button {b['id']!r}")
            seen.add(b["id"])
            default = act.normalize(dict(b["default"]))
            if default["kind"] not in kinds and default["kind"] != "default":
                raise SpecError(f"{where}: {b['id']} default {default['kind']!r} "
                                "is not in the spec's actions")
            layer_defaults = {}
            for layer_id, action in b.get("layer_defaults", {}).items():
                action = act.validate(dict(action))
                if action["kind"] not in kinds and action["kind"] != "default":
                    raise SpecError(f"{where}: {b['id']} {layer_id} default "
                                    f"{action['kind']!r} is not in the spec's actions")
                layer_defaults[layer_id] = action
            buttons.append(ButtonSpec(b["id"], b["label"], b["view"], default,
                                      b.get("group", ""), dict(b.get("driver", {})),
                                      layer_defaults))
        dpi = DpiSpec(**data["dpi"]) if data.get("dpi") else None
        if dpi and not (0 < dpi.min <= dpi.max and dpi.step > 0 and dpi.stages > 0):
            raise SpecError(f"{where}: bad dpi range {dpi}")
        zones = []
        for z in data.get("lighting", {}).get("zones", ()):
            modes = tuple(z["modes"])
            bad = [m for m in modes if m not in LIGHTING_MODES]
            if bad:
                raise SpecError(f"{where}: zone {z['id']}: unknown modes {bad}")
            directions = tuple(z.get("directions", ()))
            bad = [d for d in directions if d not in LIGHTING_DIRECTIONS]
            if bad:
                raise SpecError(f"{where}: zone {z['id']}: unknown directions {bad}")
            mode_colors = {str(m): int(n) for m, n in z.get("mode_colors", {}).items()}
            bad = [m for m in mode_colors if m not in modes]
            if bad:
                raise SpecError(f"{where}: zone {z['id']}: mode_colors for modes it lacks {bad}")
            zones.append(ZoneSpec(z["id"], z["label"], modes, z.get("color", True),
                                  z.get("brightness", True), z.get("speed", False),
                                  max(1, int(z.get("colors", 1))), directions, mode_colors))
        macros = MacroSpec(**data["macros"]) if data.get("macros") else None
        params = _parse_params(where, data.get("params", {}), kinds)
        spec = DeviceSpec(
            id=data["id"], name=data["name"], vendor=data["vendor"],
            family=data["family"], support=support, usb=usb, art=data["art"],
            buttons=tuple(buttons), actions=kinds, dpi=dpi,
            polling=tuple(data.get("polling", ())),
            profiles=int(data.get("profiles", 1)), zones=tuple(zones),
            macros=macros, driver=dict(data.get("driver", {})),
            sources=tuple(data.get("sources", ())), notes=data.get("notes", ""),
            params=params, settings=_parse_settings(where, data.get("settings", ())),
            layers=_parse_layers(where, data.get("layers", ()), buttons),
            windows=_parse_windows(where, data.get("windows", ())),
            factory=dict(data.get("factory", {})))
        for b in spec.buttons:
            for layer_id, action in [("", b.default)] + list(b.layer_defaults.items()):
                problem = check_action(spec, action)
                if problem:
                    raise SpecError(f"{where}: {b.id}{'@' + layer_id if layer_id else ''} "
                                    f"default: {problem}")
        if spec.factory:
            _check_factory(spec)
        problem = metadata_error(spec)
        if problem:
            raise SpecError(f"{where}: {problem}")
        return spec
    except KeyError as exc:
        raise SpecError(f"{where}: missing field {exc}") from None
    except (TypeError, ValueError, IndexError) as exc:
        if isinstance(exc, SpecError):
            raise
        raise SpecError(f"{where}: {exc}") from None


def _parse_settings(where: str, raw) -> tuple[SettingSpec, ...]:
    out, seen = [], set()
    for s in raw:
        sid = s["id"]
        if sid in seen:
            raise SpecError(f"{where}: duplicate setting {sid!r}")
        seen.add(sid)
        if s["type"] not in SETTING_TYPES:
            raise SpecError(f"{where}: setting {sid}: type {s['type']!r} not in {SETTING_TYPES}")
        scope = s.get("scope", "device")
        if scope not in SETTING_SCOPES:
            raise SpecError(f"{where}: setting {sid}: scope {scope!r} not in {SETTING_SCOPES}")
        choices = tuple((c[0], str(c[1])) for c in s.get("choices", ()))
        if s["type"] == "choice" and not choices:
            raise SpecError(f"{where}: setting {sid}: a choice needs choices")
        setting = SettingSpec(sid, s["label"], s["type"], s["default"], scope,
                              s.get("group", "Sensor"), choices, int(s.get("min", 0)),
                              int(s.get("max", 0)), int(s.get("step", 1)), s.get("unit", ""),
                              s.get("hint", ""), dict(s.get("driver", {})))
        if setting.type == "range" and (setting.step <= 0 or setting.min > setting.max):
            raise SpecError(f"{where}: setting {sid}: bad range")
        problem = setting.problem(setting.default)
        if problem:
            raise SpecError(f"{where}: setting {sid} default: {problem}")
        out.append(setting)
    return tuple(out)


def _parse_layers(where: str, raw, buttons) -> tuple[LayerSpec, ...]:
    layers = tuple(LayerSpec(str(l["id"]), l["label"]) for l in raw)
    ids = [l.id for l in layers]
    if len(set(ids)) != len(ids) or any(not i or "@" in i for i in ids):
        raise SpecError(f"{where}: layer ids must be unique, non-empty and without '@'")
    for b in buttons:
        unknown = set(b.layer_defaults) - set(ids)
        if unknown:
            raise SpecError(f"{where}: {b.id} has defaults for unknown layers {sorted(unknown)}")
    return layers


def _parse_windows(where: str, raw) -> tuple[str, ...]:
    for feature in raw:
        head, sep, tail = str(feature).partition(":")
        known = (head in WINDOWS_PREFIXES and bool(tail)) if sep else head in WINDOWS_FEATURES
        if not known:
            raise SpecError(f"{where}: windows feature {feature!r} is unknown (see "
                            "model.WINDOWS_FEATURES)")
    return tuple(dict.fromkeys(str(f) for f in raw))


def _check_factory(spec: DeviceSpec) -> None:
    """``factory`` must describe values the spec itself allows."""
    where = spec.id
    unknown = set(spec.factory) - {"dpi", "polling", "lighting", "active_profile", "profiles"}
    if unknown:
        raise SpecError(f"{where}: factory has unknown fields {sorted(unknown)}")
    config = default_config(spec)
    for index, profile in enumerate(config.profiles):
        if profile.dpi is not None and spec.dpi is not None:
            for stage in profile.dpi.stages:
                for v in (stage.x, stage.x if stage.y is None else stage.y):
                    if not spec.dpi.min <= v <= spec.dpi.max:
                        raise SpecError(f"{where}: factory profile {index + 1}: {v} DPI is "
                                        "outside the spec's range")
        if profile.polling is not None and spec.polling and profile.polling not in spec.polling:
            raise SpecError(f"{where}: factory polling {profile.polling} is not in the spec")
        zones = {z.id: z for z in spec.zones}
        for zone_id, state in profile.lighting.items():
            if zone_id not in zones or state.mode not in zones[zone_id].modes:
                raise SpecError(f"{where}: factory lighting {zone_id}: {state.mode!r} is not "
                                "a mode of that zone")
    if not 0 <= config.active_profile < len(config.profiles):
        raise SpecError(f"{where}: factory active_profile is out of range")


def _parse_params(where: str, raw: dict, kinds: tuple[str, ...]) -> dict:
    """Validate ``params``: {"<kind>.<param>": {"choices"|"min"/"max"|"mask"}}."""
    out = {}
    for key, limit in raw.items():
        kind, _, name = key.partition(".")
        spec = act.ACTION_KINDS.get(kind)
        if spec is None or kind not in kinds:
            raise SpecError(f"{where}: params {key!r}: {kind!r} is not in the spec's actions")
        param = next((q for q in spec.params if q.name == name), None)
        if param is None:
            raise SpecError(f"{where}: params {key!r}: {kind} has no parameter {name!r}")
        if not isinstance(limit, dict) or not set(limit) <= {"choices", "min", "max", "mask"} \
                or not limit:
            raise SpecError(f"{where}: params {key!r}: use choices, min/max or mask")
        limit = dict(limit)
        if "choices" in limit:
            values = [int(v, 16) if isinstance(v, str) and param.type in ("int", "usage")
                      else v for v in limit["choices"]]
            for v in values:
                try:
                    act.validate({"kind": kind, name: v})
                except act.ActionError as exc:
                    raise SpecError(f"{where}: params {key!r}: {exc}") from None
            limit["choices"] = values
        out[key] = limit
    return out


def check_action(spec: "DeviceSpec", action: dict) -> str | None:
    """Why ``spec``'s firmware cannot store ``action`` (None if it can)."""
    kind = action.get("kind")
    if kind == "default":
        return None
    if act.host_only(kind):          # the input service runs these; firmware never does
        return f"{act.ACTION_KINDS[kind].label} is run by QindaMouse, not stored in the mouse"
    if kind not in spec.actions:
        return f"{spec.name} cannot bind {act.ACTION_KINDS[kind].label.lower()}"
    for p in act.ACTION_KINDS[kind].params:
        limit = spec.limit(kind, p.name)
        if not limit and p.opt_in is True and action.get(p.name, p.default) != p.default:
            return f"{spec.name} cannot set {kind} {p.name}"
        if isinstance(p.opt_in, tuple) and p.name in action and action[p.name] in p.opt_in and \
                action[p.name] not in limit.get("choices", ()):
            return f"{spec.name} cannot store {kind} {p.name} {action[p.name]!r}"
        if not limit or p.name not in action:
            continue
        value = action[p.name]
        if "choices" in limit and value not in limit["choices"]:
            return f"{spec.name} cannot store {kind} {p.name} {value!r}"
        if "min" in limit and value < limit["min"]:
            return f"{spec.name}: {kind} {p.name} must be at least {limit['min']}"
        if "max" in limit and value > limit["max"]:
            return f"{spec.name}: {kind} {p.name} must be at most {limit['max']}"
        if "mask" in limit and value & ~limit["mask"]:
            return f"{spec.name} cannot store {kind} {p.name} bits 0x{value & ~limit['mask']:x}"
    return None


# --- configs -------------------------------------------------------------

@dataclass
class DpiStage:
    x: int
    y: int | None = None          # None: same as x
    color: tuple[int, int, int] | None = None
    enabled: bool = True


@dataclass
class DpiConfig:
    stages: list[DpiStage] = field(default_factory=list)
    active: int = 0


@dataclass
class ZoneState:
    mode: str = "steady"
    color: tuple[int, int, int] = (0, 200, 255)
    brightness: int = 100         # percent
    speed: int = 50               # percent, 100 = fastest
    colors: tuple = ()            # further colours of a multi-colour effect
    direction: str = ""           # one of the zone's directions, "" for its default


@dataclass
class ProfileConfig:
    buttons: dict[str, dict] = field(default_factory=dict)
    dpi: DpiConfig | None = None
    polling: int | None = None
    lighting: dict[str, ZoneState] = field(default_factory=dict)
    settings: dict[str, object] = field(default_factory=dict)   # profile-scope settings


@dataclass
class MacroEvent:
    """One step: key, mouse, consumer, delay, relative move(dx/dy), or scroll(code)."""
    kind: str
    code: int = 0
    down: bool = True
    delay_ms: int = 0             # delay *after* this event (or the delay itself)
    dx: int = 0                   # move: pointer motion, positive right and down
    dy: int = 0


@dataclass
class Macro:
    name: str = ""
    events: list[MacroEvent] = field(default_factory=list)


@dataclass
class MouseConfig:
    profiles: list[ProfileConfig] = field(default_factory=list)
    active_profile: int = 0
    macros: dict[int, Macro] = field(default_factory=dict)
    info: dict = field(default_factory=dict)   # firmware version, battery, ...
    settings: dict[str, object] = field(default_factory=dict)   # device-scope settings

    def copy(self) -> "MouseConfig":
        return copy.deepcopy(self)

    def profile(self, index: int | None = None) -> ProfileConfig:
        return self.profiles[self.active_profile if index is None else index]

    def to_dict(self) -> dict:
        return asdict(self)


def _dpi_from_dict(dpi: dict) -> DpiConfig:
    return DpiConfig([DpiStage(s["x"], s.get("y"), tuple(s["color"]) if s.get("color") else None,
                               s.get("enabled", True)) for s in dpi["stages"]],
                     dpi.get("active", 0))


def _zone_from_dict(v: dict) -> ZoneState:
    return ZoneState(v["mode"], tuple(v.get("color", (0, 200, 255))), v.get("brightness", 100),
                     v.get("speed", 50), tuple(tuple(c) for c in v.get("colors", ())),
                     v.get("direction", ""))


def config_from_dict(data: dict) -> MouseConfig:
    profiles = []
    for p in data.get("profiles", ()):
        dpi = p.get("dpi")
        if dpi is not None:
            dpi = _dpi_from_dict(dpi)
        lighting = {k: _zone_from_dict(v) for k, v in p.get("lighting", {}).items()}
        profiles.append(ProfileConfig({k: act.validate(dict(v)) for k, v in
                                       p.get("buttons", {}).items()},
                                      dpi, p.get("polling"), lighting,
                                      dict(p.get("settings", {}))))
    macros = {int(k): Macro(m.get("name", ""), [MacroEvent(**e) for e in m.get("events", ())])
              for k, m in data.get("macros", {}).items()}
    return MouseConfig(profiles, data.get("active_profile", 0), macros, dict(data.get("info", {})),
                       dict(data.get("settings", {})))


def default_config(spec: DeviceSpec) -> MouseConfig:
    """The factory state a spec implies: its ``factory`` values where it has
    them, otherwise generic ones. Demo devices start from this, and
    "restore factory settings" stages it."""
    factory = spec.factory
    per_profile = factory.get("profiles", ())
    profiles = []
    for index in range(max(spec.profiles, 1)):
        values = {k: v for k, v in factory.items() if k in ("dpi", "polling", "lighting")}
        if index < len(per_profile):
            values.update(per_profile[index])
        dpi = None
        if spec.dpi and "dpi" in values:
            dpi = _dpi_from_dict(values["dpi"])
        elif spec.dpi:
            base = [400, 800, 1600, 3200, 6400, 12000, 16000, 20000]
            stages = [DpiStage(min(max(v, spec.dpi.min), spec.dpi.max))
                      for v in base[:spec.dpi.stages]]
            dpi = DpiConfig(stages, min(1, len(stages) - 1))
        lighting = {z.id: ZoneState(mode=z.modes[1] if len(z.modes) > 1 else z.modes[0])
                    for z in spec.zones}
        lighting.update({k: _zone_from_dict(v) for k, v in values.get("lighting", {}).items()})
        polling = values.get("polling", spec.polling[-1] if spec.polling else None)
        buttons = {b.id: dict(b.default) for b in spec.buttons}
        for layer in spec.layers:
            buttons.update({f"{b.id}@{layer.id}": dict(spec.binding_default(f"{b.id}@{layer.id}"))
                            for b in spec.buttons})
        profiles.append(ProfileConfig(
            buttons, dpi, polling, lighting,
            {s.id: s.default for s in spec.settings if s.scope == "profile"}))
    return MouseConfig(profiles, int(factory.get("active_profile", 0)), {}, {},
                       {s.id: s.default for s in spec.settings if s.scope == "device"})
