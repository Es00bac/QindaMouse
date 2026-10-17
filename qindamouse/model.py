"""Device specs (what a mouse has) and configs (what it is set to).

Specs are loaded from ``qindamouse/devices/*.json`` (see docs/DESIGN.md).
Configs are what drivers read and write; they are plain dataclasses that
copy, compare and serialize cheaply, so staging is ``deepcopy`` + edit.
"""
from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field

from . import actions as act

SUPPORT_LEVELS = ("verified", "read-verified", "decoded")
LIGHTING_MODES = ("off", "steady", "breathing", "cycle", "wave", "reactive",
                  "neon", "flash", "custom")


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

    def matches(self, node) -> bool:
        if (node.vid, node.pid) != (self.vid, self.pid):
            return False
        have = getattr(node, "interface", None)
        if self.interface is not None and have is not None and self.interface != have:
            return False
        if self.product and self.product.casefold() not in \
                (getattr(node, "product", "") or "").casefold():
            return False
        bcd = getattr(node, "release", None)
        if self.release is not None and bcd is not None and \
                not self.release[0] <= bcd <= self.release[1]:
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


@dataclass(frozen=True)
class MacroSpec:
    slots: int
    max_events: int
    delays: bool = True
    name_length: int = 0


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

    def limit(self, kind: str, param: str) -> dict:
        """The spec's limit on one action parameter ({} when unrestricted)."""
        return self.params.get(f"{kind}.{param}", {})

    def button(self, button_id: str) -> ButtonSpec:
        for b in self.buttons:
            if b.id == button_id:
                return b
        raise KeyError(button_id)

    @property
    def writes_need_opt_in(self) -> bool:
        return self.support in ("read-verified", "decoded")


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
        usb = tuple(UsbMatch(
            vid=_hex16(u["vid"], where), pid=_hex16(u["pid"], where),
            interface=u.get("interface"),
            usage_page=_hex16(u["usage_page"], where) if "usage_page" in u else None,
            usage=_hex16(u["usage"], where) if "usage" in u else None,
            label=u.get("label", ""), receiver=bool(u.get("receiver", False)),
            product=u.get("product", ""),
            release=_release(u["release"], where) if "release" in u else None)
            for u in data["usb"])
        buttons = []
        seen = set()
        for b in data["buttons"]:
            if b["id"] in seen:
                raise SpecError(f"{where}: duplicate button {b['id']!r}")
            seen.add(b["id"])
            default = act.validate(dict(b["default"]))
            if default["kind"] not in kinds and default["kind"] != "default":
                raise SpecError(f"{where}: {b['id']} default {default['kind']!r} "
                                "is not in the spec's actions")
            buttons.append(ButtonSpec(b["id"], b["label"], b["view"], default,
                                      b.get("group", ""), dict(b.get("driver", {}))))
        dpi = DpiSpec(**data["dpi"]) if data.get("dpi") else None
        if dpi and not (0 < dpi.min <= dpi.max and dpi.step > 0 and dpi.stages > 0):
            raise SpecError(f"{where}: bad dpi range {dpi}")
        zones = []
        for z in data.get("lighting", {}).get("zones", ()):
            modes = tuple(z["modes"])
            bad = [m for m in modes if m not in LIGHTING_MODES]
            if bad:
                raise SpecError(f"{where}: zone {z['id']}: unknown modes {bad}")
            zones.append(ZoneSpec(z["id"], z["label"], modes, z.get("color", True),
                                  z.get("brightness", True), z.get("speed", False)))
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
            params=params)
        for b in spec.buttons:
            problem = check_action(spec, b.default)
            if problem:
                raise SpecError(f"{where}: {b.id} default: {problem}")
        return spec
    except KeyError as exc:
        raise SpecError(f"{where}: missing field {exc}") from None
    except TypeError as exc:
        raise SpecError(f"{where}: {exc}") from None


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
    if kind not in spec.actions:
        return f"{spec.name} cannot bind {act.ACTION_KINDS[kind].label.lower()}"
    for p in act.ACTION_KINDS[kind].params:
        limit = spec.limit(kind, p.name)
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


@dataclass
class ProfileConfig:
    buttons: dict[str, dict] = field(default_factory=dict)
    dpi: DpiConfig | None = None
    polling: int | None = None
    lighting: dict[str, ZoneState] = field(default_factory=dict)


@dataclass
class MacroEvent:
    """One macro step. ``kind``: key, mouse, consumer, delay."""
    kind: str
    code: int = 0
    down: bool = True
    delay_ms: int = 0             # delay *after* this event (or the delay itself)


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

    def copy(self) -> "MouseConfig":
        return copy.deepcopy(self)

    def profile(self, index: int | None = None) -> ProfileConfig:
        return self.profiles[self.active_profile if index is None else index]

    def to_dict(self) -> dict:
        return asdict(self)


def config_from_dict(data: dict) -> MouseConfig:
    profiles = []
    for p in data.get("profiles", ()):
        dpi = p.get("dpi")
        if dpi is not None:
            dpi = DpiConfig([DpiStage(s["x"], s.get("y"),
                                      tuple(s["color"]) if s.get("color") else None,
                                      s.get("enabled", True)) for s in dpi["stages"]],
                            dpi.get("active", 0))
        lighting = {k: ZoneState(v["mode"], tuple(v["color"]), v.get("brightness", 100),
                                 v.get("speed", 50)) for k, v in p.get("lighting", {}).items()}
        profiles.append(ProfileConfig({k: act.validate(dict(v)) for k, v in
                                       p.get("buttons", {}).items()},
                                      dpi, p.get("polling"), lighting))
    macros = {int(k): Macro(m.get("name", ""), [MacroEvent(**e) for e in m.get("events", ())])
              for k, m in data.get("macros", {}).items()}
    return MouseConfig(profiles, data.get("active_profile", 0), macros, dict(data.get("info", {})))


def default_config(spec: DeviceSpec) -> MouseConfig:
    """The factory state a spec implies; demo devices start from this."""
    profiles = []
    for index in range(max(spec.profiles, 1)):
        dpi = None
        if spec.dpi:
            base = [400, 800, 1600, 3200, 6400, 12000, 16000, 20000]
            stages = [DpiStage(min(max(v, spec.dpi.min), spec.dpi.max))
                      for v in base[:spec.dpi.stages]]
            dpi = DpiConfig(stages, min(1, len(stages) - 1))
        lighting = {z.id: ZoneState(mode=z.modes[1] if len(z.modes) > 1 else z.modes[0])
                    for z in spec.zones}
        profiles.append(ProfileConfig(
            {b.id: dict(b.default) for b in spec.buttons}, dpi,
            spec.polling[-1] if spec.polling else None, lighting))
    return MouseConfig(profiles, 0, {}, {})
