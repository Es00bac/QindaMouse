"""ASUS ROG mice (USB vendor 0b05): two protocols behind one family.

``rog64``   Armoury II's protocol for the Gladius II generation (2017-2019):
            64-byte output reports on the vendor collection (usage page 0xFF01,
            0xFF13 on some wireless links). Report IDs are selected from the
            collection's descriptor, as the host does with HidP caps. Every request is
            answered by a 64-byte input report that echoes its first two bytes.
            The mouse holds a few profiles; every get and set applies to the
            active one, so other profiles are reached by selecting them first
            (as the vendor tool does when a profile tab is clicked).
``spatha``  the ROG Spatha (2015): feature report 0x0C carries 8-byte commands
            that read or write a byte-addressed memory holding six 256-byte
            profiles at 0x0100-0x06ff and per-button macros above 0x0800;
            reads come back through feature report 0x10, and the first byte of
            a reply is its status (0xB0 = done).

``spec.driver["protocol"]`` picks the protocol; the rest of the spec's driver
data holds the per-model tables (button codes and reply slots, DPI and polling
encodings, lighting areas and effect codes, key-state layout, calibration and
power layouts). Settings carry their own storage in ``SettingSpec.driver``.
docs/protocols/asus-rog.md describes both protocols and where each fact
comes from.

Unknown firmware records. A button code (rog64) or record (spatha) that does
not encode an action exactly reads as ``{"kind": "default"}`` and is kept in
``self.unknown[(profile, button_id)]``; plan writes only buttons whose action
changed, and a ``default`` written over such a button puts the read value back.
Lighting the driver cannot express reads as mode ``custom`` and is kept the
same way.
"""
from __future__ import annotations

import time

from .. import actions as act
from ..diff import diff
from ..driver import Driver, DriverError, NotSupported, Operation, WriteStep, register
from ..model import (DpiConfig, DpiStage, Macro, MacroEvent, MouseConfig, ProfileConfig,
                     ZoneState)


def _int(value) -> int:
    return int(value, 16) if isinstance(value, str) else int(value)


def _level(percent: int) -> int:
    """Brightness percent as the firmware's 0-4 scale (0, 25, 50, 75, 100 %)."""
    return max(0, min(4, round(percent / 25)))


def setting_raw(setting, value) -> int:
    """The stored number for a setting value (``SettingSpec.driver`` says how:
    ``raw`` [[value, raw], ...], or ``scale``/``offset`` for a range)."""
    d = setting.driver
    if "raw" in d:
        for v, raw in d["raw"]:
            if v == value:
                return int(raw)
        raise NotSupported(f"{setting.label} cannot be {value!r}")
    if setting.type == "bool":
        return 1 if value else 0
    if setting.type == "range":
        raw, rest = divmod(int(value) - int(d.get("offset", 0)), int(d.get("scale", 1)))
        if rest:
            raise NotSupported(f"{setting.label} cannot be {value!r}")
        return raw
    return int(value)


def setting_value(setting, raw: int):
    """The setting value of a stored number (inverse of ``setting_raw``); a
    number no table names is returned as it is."""
    d = setting.driver
    if d.get("signed") and raw & 0x8000:
        raw -= 0x10000
    if "raw" in d:
        for v, r in d["raw"]:
            if r == raw:
                return v
        return raw
    if setting.type == "bool":
        return bool(raw)
    if setting.type == "range":
        return raw * int(d.get("scale", 1)) + int(d.get("offset", 0))
    return raw


# Keyboard usages the vendor's key tables offer (Define.KeyTable.KEY_CODE, the same
# 16 x 8 table in every Armoury II mouse module): 0x04-0x65 and the modifiers but
# Right GUI.
ROG_KEY_USAGES = frozenset(range(0x04, 0x66)) | frozenset(range(0xE0, 0xE7))
# Consumer usages the key tables offer, with their rog64 codes (KeyTable.MULTIMEDIA;
# SPATHALib Functions.GetButtonFWKeyCode turns the same codes into these usages).
ROG_MEDIA = {0xE9: 0xF6, 0xEA: 0xF5, 0xE2: 0xF4, 0xCD: 0xF0, 0xB6: 0xF2, 0xB5: 0xF3, 0xB7: 0xF1}
DIRECTIONS = ("clockwise", "counterclockwise")      # Define.DIRECTION_CLOCKWISE = 0


@register
class AsusRogDriver(Driver):
    """Family entry point; ``spec.driver["protocol"]`` selects the implementation."""

    family = "asus-rog"
    features = frozenset({"battery", "calibration"})

    def __new__(cls, spec, *args, **kwargs):
        if cls is AsusRogDriver:
            protocol = spec.driver.get("protocol", "rog64")
            try:
                cls = PROTOCOLS[protocol]
            except KeyError:
                raise NotSupported(f"{spec.name}: unknown ROG protocol {protocol!r}") from None
        return super().__new__(cls)

    def __init__(self, spec, transport, gate=None, node=None):
        super().__init__(spec, transport, gate, node)
        self.unknown: dict[tuple[int, str], object] = {}
        self.unknown_zones: dict[tuple[int, str], object] = {}
        self.settings = {s.id: s for s in spec.settings}

    def write(self, old, new, progress=None):
        steps = super().write(old, new, progress)
        for c in diff(old, new):
            if c.kind == "button" and c.new.get("kind") != "default":
                self.unknown.pop((c.profile, c.key), None)
        return steps

    def _profiles(self) -> int:
        return max(1, self.spec.profiles)

    def _check_settings(self, old: MouseConfig, new: MouseConfig) -> None:
        """Settings the plan would write must be ones the spec can store."""
        for a, b in zip(old.profiles, new.profiles):
            for key, value in b.settings.items():
                if a.settings.get(key) == value:
                    continue
                s = self.settings.get(key)
                problem = s.problem(value) if s else f"{self.spec.name} has no setting {key!r}"
                if problem:
                    raise NotSupported(problem)
        if any(old.settings.get(k) != v for k, v in new.settings.items()):
            raise NotSupported(f"{self.spec.name} keeps every setting per profile")


# --- rog64 -----------------------------------------------------------------

REPORT_LEN = 64
GET, PROFILE, SET = 0x12, 0x50, 0x51
GET_DEVICE, GET_KEYSTATE, GET_EFFECT, GET_PERFORMANCE, GET_KEYS = 0x00, 0x01, 0x03, 0x04, 0x05
GET_CALIBRATION, GET_POWER = 0x06, 0x07
PROFILE_SELECT, PROFILE_SAVE = 0x02, 0x03
SET_KEY, SET_EFFECT, SET_PERFORMANCE = 0x21, 0x28, 0x31
SET_CALIBRATION, SET_KEYLOG, SET_POWER = 0x35, 0x36, 0x37
CAL_PRESET, CAL_MANUAL, CAL_OFF = 0x00, 0x01, 0xFF   # Define.Calibration
# Never sent (docs/protocols/asus-rog.md): 51 00 enters the bootloader,
# 50 00 / 50 01 restore factory profiles.


def rog_packet(*head: int, payload: bytes = b"") -> bytes:
    return (bytes(head).ljust(4, b"\x00") + payload).ljust(REPORT_LEN, b"\x00")


def rog_report_ids(descriptor: bytes) -> tuple[int, int]:
    """Report IDs of the 64-byte command/reply capabilities. ASUS's native
    GetHidHandle reads the output ID from HidP caps rather than hardcoding 0.
    Linux exposes that same capability data in the HID report descriptor.
    Different input/output IDs are legal; ambiguous formats are refused.
    """
    from ..hidraw import report_sizes
    try:
        reports = report_sizes(descriptor)
    except ValueError as exc:
        raise NotSupported(str(exc)) from None
    ids = []
    for kind in ("output", "input"):
        candidates = [rid for rid, size in reports[kind].items() if size == REPORT_LEN]
        if len(candidates) != 1:
            raise NotSupported("ROG requires one unambiguous 64-byte output and input report")
        ids.append(candidates[0])
    return tuple(ids)


class Rog64Driver(AsusRogDriver):
    timeout_ms = 3000          # the vendor waits 3 s for every reply (TIME_OUT)
    calibration_ms = 20000     # ... and 20 s for 51 35 (Protocol.SetCalibration)

    def __init__(self, spec, transport, gate=None, node=None):
        super().__init__(spec, transport, gate, node)
        d = spec.driver
        self._framing_error = ""
        descriptor = getattr(node, "report_descriptor", b"")
        ids = tuple(getattr(node, "report_ids", ()) or ())
        if descriptor:
            self.report_id, self.input_report_id = rog_report_ids(descriptor)
        else:
            self.report_id = ids[0] if len(ids) == 1 else int(d.get("report_id", 0))
            self.input_report_id = self.report_id
            if node is not None:
                self._framing_error = ("ROG configuration requires the collection report descriptor "
                                       "to select its 64-byte input/output reports")
        retry = d.get("read_retry", {})
        self.resend_ms = int(retry.get("interval_ms", 0)) if node and \
            node.pid in {_int(pid) for pid in retry.get("pids", [])} else 0
        self.codes = {name: _int(v) for name, v in d.get("codes", {}).items()}
        self.notices = bool(d.get("battery_notices"))
        self.dpi = d.get("dpi", {})
        self.polling = d.get("polling", {})
        self.light = d.get("lighting", {})
        self.effects = {mode: _int(v) for mode, v in self.light.get("effects", {}).items()}
        self.group = set(self.light.get("group", ()))     # modes that light every zone
        self.speeds = [_int(v) for v in self.light.get("speeds", ())]   # slow ... fast
        self.keystate = d.get("keystate", {})
        self.calib = d.get("calibration", {})
        self.power = d.get("power", {})
        self.button_ids = {b.id: b for b in spec.buttons}
        self.perf_settings = [s for s in spec.settings if "item" in s.driver]
        self.cal_settings = [s for s in spec.settings if "calibration" in s.driver]
        self.power_settings = [s for s in spec.settings if "power" in s.driver]
        self.zone_effects: dict[tuple[int, str], str] = {}   # modes as read/written

    # Transport ---------------------------------------------------------------
    def open(self) -> None:
        self._check_framing()
        super().open()

    def _check_framing(self) -> None:
        if self._framing_error:
            raise NotSupported(self._framing_error)

    def _frame(self, packet: bytes) -> bytes:
        self._check_framing()
        return bytes([self.report_id]) + packet

    def _request(self, packet: bytes, page: int | None = None,
                 timeout_ms: int | None = None) -> bytes:
        """Send one request; return the input report that answers it."""
        self._check_framing()
        t = self.transport
        t.drain()
        t.write(self._frame(packet))
        start = time.monotonic()
        last_send = start
        limit = (timeout_ms or self.timeout_ms) / 1000
        while True:
            now = time.monotonic()
            left = limit - (now - start)
            if left <= 0:
                raise DriverError(f"{self.spec.name}: no answer to "
                                  f"{packet[0]:02x} {packet[1]:02x}")
            reply = t.read(REPORT_LEN + 1, max(1, min(50, int(left * 1000))))
            if self.input_report_id:
                if reply[:1] != bytes([self.input_report_id]):
                    continue
                reply = reply[1:]
            if len(reply) == REPORT_LEN and reply[0] == packet[0] and reply[1] == packet[1] \
                    and (page is None or reply[2] == page) \
                    and not (self.notices and reply[:3] == bytes((GET, GET_DEVICE, 0x04))):
                return reply   # wireless models send 12 00 04 xx as a battery warning
            if self.resend_ms and packet[0] == GET and \
                    time.monotonic() - last_send >= self.resend_ms / 1000:
                t.write(self._frame(packet))          # reads are idempotent
                last_send = time.monotonic()

    # Reading -------------------------------------------------------------------
    def device_info(self) -> dict:
        r = self._request(rog_packet(GET, GET_DEVICE))
        version = r[4:8]
        return {"firmware": version.decode("ascii", "replace").strip("\x00") if
                all(0x20 <= b < 0x7F or b == 0 for b in version) else version.hex(),
                "profiles": r[8], "effects": r[9], "active_profile": r[10],
                "dpi_stage": r[11]}

    def read(self) -> MouseConfig:
        info = self.device_info()
        count = self._profiles()
        active = min(info["active_profile"], count - 1)
        self.unknown.clear()
        self.unknown_zones.clear()
        profiles: list[ProfileConfig | None] = [None] * count
        current = active
        try:
            for profile in [active] + [p for p in range(count) if p != active]:
                if profile != current:
                    self._request(rog_packet(PROFILE, PROFILE_SELECT, profile))
                    current = profile
                profiles[profile] = self._read_profile(
                    profile, info["dpi_stage"] if profile == active else 0)
        finally:
            if current != active:
                self._request(rog_packet(PROFILE, PROFILE_SELECT, active))
        return MouseConfig(profiles, active, {}, {"firmware": info["firmware"]})

    def _read_profile(self, profile: int, dpi_stage: int) -> ProfileConfig:
        pages = sorted({b.driver.get("page", 0) for b in self.spec.buttons})
        keys = {page: self._request(rog_packet(GET, GET_KEYS, page),
                                    page=page if len(pages) > 1 else None) for page in pages}
        buttons = {}
        for b in self.spec.buttons:
            reply = keys[b.driver.get("page", 0)]
            slot = 4 + 2 * int(b.driver["slot"])
            code = reply[slot] | reply[slot + 1] << 8
            action = self._decode(b, code)
            if action is None:
                self.unknown[(profile, b.id)] = code
                action = {"kind": "default"}
            buttons[b.id] = action
        settings = {}
        dpi = polling = None
        if self.dpi or self.polling or self.perf_settings:
            perf = self._request(rog_packet(GET, GET_PERFORMANCE))

            def value(kind: int) -> int:
                return perf[4 + 2 * kind] | perf[5 + 2 * kind] << 8
            if self.dpi:
                stages = [DpiStage(self._dpi_value(value(k))) for k in self.dpi["types"]]
                dpi = DpiConfig(stages, dpi_stage if dpi_stage < len(stages) else 0)
            if self.polling:
                raw = value(self.polling["type"])
                rates = self.polling["rates"]
                polling = rates[raw] if raw < len(rates) else None
            for s in self.perf_settings:
                settings[s.id] = setting_value(s, value(int(s.driver["item"])))
        if dpi is not None and len(dpi.stages) > 1:
            for button_id, action in buttons.items():   # DPI shift holds preset 2
                if action.get("kind") == "dpi" and action.get("op") == "shift":
                    buttons[button_id] = dict(action, dpi=dpi.stages[1].x)
        if self.cal_settings:
            settings.update(self._decode_calibration(
                self._request(rog_packet(GET, GET_CALIBRATION))))
        if self.power_settings:
            reply = self._request(rog_packet(GET, GET_POWER))
            for s in self.power_settings:
                settings[s.id] = setting_value(s, reply[int(self.power["get"][s.driver["power"]])])
        lighting = {}
        if self.spec.zones:
            effect = self._request(rog_packet(GET, GET_EFFECT))
            for zone in self.spec.zones:
                lighting[zone.id] = self._decode_zone(profile, zone, effect)
        return ProfileConfig(buttons, dpi, polling, lighting, settings)

    def _dpi_value(self, raw: int) -> int:
        """DPI for a stored value: a table (TUF M3) or value x scale + offset."""
        table = self.dpi.get("values")
        if table:
            return table[raw] if raw < len(table) else 0
        return raw * self.dpi["scale"] + self.dpi["offset"]

    def _dpi_raw(self, dpi: int) -> int:
        table = self.dpi.get("values")
        if table:
            if dpi in table:
                return table.index(dpi)
        else:
            raw, rest = divmod(dpi - self.dpi["offset"], self.dpi["scale"])
            if not rest and 0 <= raw <= self.dpi["max_raw"]:
                return raw
        raise DriverError(f"{self.spec.name} cannot store {dpi} DPI")

    # Buttons ---------------------------------------------------------------------
    def _encode(self, button, action: dict, profile: int = 0) -> int:
        action = act.normalize(action)
        kind = action["kind"]
        factory = _int(button.driver["code"])
        if kind == "default":
            if (profile, button.id) in self.unknown:
                return int(self.unknown[(profile, button.id)])
            return factory
        if action == act.normalize(button.default):
            return factory                 # the button's own code (e.g. Pugio right side)
        name = None
        if kind == "mouse":
            name = action["button"]
        elif kind in ("double-click", "disabled"):
            name = kind
        elif kind == "scroll" and action["dir"] in ("up", "down"):
            name = f"scroll-{action['dir']}"
        elif kind == "dpi":
            name = f"dpi-{action['op']}"
        elif kind == "key":
            if action["mods"]:
                raise NotSupported(f"{self.spec.name} buttons send one key without modifiers")
            if action["usage"] not in ROG_KEY_USAGES:
                raise NotSupported(f"{self.spec.name} cannot send key 0x{action['usage']:02x}")
            return action["usage"]
        elif kind == "consumer" and action["usage"] in ROG_MEDIA:
            return ROG_MEDIA[action["usage"]]
        if name in self.codes:
            return self.codes[name]
        raise NotSupported(f"{self.spec.name} buttons cannot do {act.describe(action)}")

    def _decode(self, button, code: int) -> dict | None:
        if code == _int(button.driver["code"]):
            return act.normalize(button.default)
        candidate = None
        for name, value in self.codes.items():
            if value != code:
                continue
            if name in act.MOUSE_BUTTONS:
                candidate = act.make("mouse", button=name)
            elif name in ("double-click", "disabled"):
                candidate = act.make(name)
            elif name.startswith("scroll-"):
                candidate = act.make("scroll", dir=name[7:])
            elif name.startswith("dpi-"):
                candidate = act.make("dpi", op=name[4:])
            break
        if candidate is None:
            media = {c: u for u, c in ROG_MEDIA.items()}
            if code in media:
                candidate = act.make("consumer", usage=media[code])
            elif code in ROG_KEY_USAGES:
                candidate = act.make("key", usage=code)
        if candidate is None:
            return None
        try:
            return candidate if self._encode(button, candidate) == code else None
        except DriverError:
            return None

    # Settings --------------------------------------------------------------------
    def _decode_calibration(self, r: bytes) -> dict:
        """12 06: 4 enabled, 5 type, 6 surface, 7 distance (GetCalibrationInfo_CBFunc);
        the distance-only form (Pugio II) answers the distance in byte 4."""
        out = {}
        for s in self.cal_settings:
            field = s.driver["calibration"]
            if self.calib.get("form") == "distance":
                out[s.id] = setting_value(s, r[4])
            elif field == "distance":
                out[s.id] = setting_value(s, r[7])
            elif not r[4]:
                out[s.id] = "off"
            elif r[5] == CAL_MANUAL:
                out[s.id] = "manual"
            else:
                out[s.id] = setting_value(s, r[6])
        return out

    def _calibration_packet(self, profile: int, new: dict) -> tuple[bytes, str]:
        """51 35 for the profile's surface and lift-off distance, as
        Calibration.SaveChanged builds it."""
        where = f"profile {profile + 1}"
        lod = next((s for s in self.cal_settings if s.driver["calibration"] == "distance"), None)
        surface = next((s for s in self.cal_settings if s.driver["calibration"] == "surface"),
                       None)
        distance = setting_raw(lod, new[lod.id]) if lod else 0
        if self.calib.get("form") == "distance":
            return (rog_packet(SET, SET_CALIBRATION, payload=bytes((distance,))),
                    f"{where} lift-off distance: {lod.text(new[lod.id])}")
        value = new.get(surface.id, "off") if surface else "off"
        if value == "manual":
            raise NotSupported(f"{self.spec.name}: manual calibration runs from the Surface "
                               "calibration operation (Device page), not as a setting")
        if value == "off":
            off = int(self.calib.get("off_distance", 0))
            if lod is not None and distance != off:
                raise NotSupported(f"{self.spec.name}: the lift-off distance applies with a "
                                   "calibration surface; choose a surface first (with surface "
                                   f"calibration off the mouse uses "
                                   f"{lod.text(setting_value(lod, off))})")
            return (rog_packet(SET, SET_CALIBRATION, CAL_OFF, payload=bytes((0xFF, off))),
                    f"{where} surface calibration off")
        return (rog_packet(SET, SET_CALIBRATION, CAL_PRESET,
                           payload=bytes((setting_raw(surface, value), distance))),
                f"{where} surface {surface.text(value)}, lift-off "
                f"{lod.text(new[lod.id]) if lod else '-'}")

    def _power_packet(self, profile: int, new: dict) -> tuple[bytes, str]:
        """51 37 with the profile's power settings in the model's byte layout
        (Protocol.SetPower); unnamed bytes are the vendor's constants."""
        by_field = {s.driver["power"]: s for s in self.power_settings}
        payload = []
        for item in self.power["set"]:
            if isinstance(item, str):
                s = by_field[item]
                payload.append(setting_raw(s, new[s.id]))
            else:
                payload.append(int(item))
        return (rog_packet(SET, SET_POWER, payload=bytes(payload)),
                f"profile {profile + 1} power settings")

    def _setting_packets(self, profile: int, old: dict, new: dict) -> list[tuple[bytes, str]]:
        changed = {k for k, v in new.items() if old.get(k) != v}
        out = []
        for s in self.perf_settings:
            if s.id in changed:
                raw = setting_raw(s, new[s.id]) & 0xFFFF
                out.append((rog_packet(SET, SET_PERFORMANCE, int(s.driver["item"]),
                                       payload=raw.to_bytes(2, "little")),
                            f"profile {profile + 1} {s.label}: {s.text(new[s.id])}"))
        if any(s.id in changed for s in self.cal_settings):
            out.append(self._calibration_packet(profile, new))
        if any(s.id in changed for s in self.power_settings):
            out.append(self._power_packet(profile, new))
        return out

    # Lighting -------------------------------------------------------------------
    def _wide(self) -> bool:
        """The PNK LTD layout: 9-byte areas with a second breathing colour."""
        return self.light.get("format") == "pnk"

    def _speeds(self, mode: str) -> list[int]:
        return [_int(v) for v in self.light.get("speed_tables", {}).get(mode, self.speeds)]

    def _decode_zone(self, profile: int, zone, r: bytes) -> ZoneState:
        area = int(self.light["zones"][zone.id])
        wide = self._wide()
        at = 4 + (9 if wide else 5) * area
        tail = 0x20 if wide else 0x14
        effect, brightness = r[at], r[at + 1]
        color = tuple(r[at + 3:at + 6] if wide else r[at + 2:at + 5])
        colors = ()
        if wide and r[at + 2]:
            colors = (tuple(r[at + 6:at + 9]),)
        direction, random, speed = r[tail], r[tail + 1], r[tail + 2]
        modes = [m for m, code in self.effects.items() if code == effect]
        mode = None
        if modes:
            mode = modes[0]
            if "comet-random" in modes and "comet" in modes:
                mode = "comet-random" if random == 1 else "comet"
        raw_defaults = self.light.get("factory_packets", [])
        defaults = self.spec.factory.get("profiles", [])
        reset_only = False
        if profile < min(len(raw_defaults), len(defaults)) and \
                defaults[profile].get("lighting", {}).get(zone.id, {}).get("mode") == "custom":
            raw = bytes.fromhex(raw_defaults[profile])
            size = 9 if wide else 5
            reset_only = r[at:at + size] == raw[4:4 + size] and \
                r[tail:tail + 3] == raw[4 + size:7 + size]
        speeds = self._speeds(mode)
        unsupported_speed = mode in self.light.get("speed_modes", ["wave"]) and \
            speeds and speed not in speeds
        if mode is None or mode not in zone.modes or brightness > 4 or reset_only or unsupported_speed:
            self.unknown_zones[(profile, zone.id)] = bytes(r[at:at + (9 if wide else 5)])
            self.zone_effects[(profile, zone.id)] = mode or "custom"
            return ZoneState("custom", color, min(brightness, 4) * 25, 50)
        self.zone_effects[(profile, zone.id)] = mode
        if mode == "steady" and brightness == 0:
            mode = "off"
        state = ZoneState(mode, color, brightness * 25, 50, colors)
        if mode in self.light.get("speed_modes", ["wave"]) and \
                len(speeds) > 1 and speed in speeds:
            state.speed = round(100 * speeds.index(speed) / (len(speeds) - 1))
        if mode in ("wave", "comet", "comet-random") and zone.directions:
            state.direction = DIRECTIONS[1] if direction == 1 else DIRECTIONS[0]
        return state

    def _area_packet(self, profile: int, area: int, state: ZoneState) -> bytes:
        """51 28 for one area (Protocol.SetEffct): effect, brightness, colour(s),
        then direction, random and speed."""
        mode = "steady" if state.mode == "off" else state.mode
        if mode not in self.effects or not any(mode in z.modes for z in self.spec.zones):
            raise NotSupported(f"{self.spec.name} has no {state.mode!r} lighting")
        brightness = 0 if state.mode == "off" else _level(state.brightness)
        color = tuple(state.color)
        fixed = self.light.get("fixed_colors", {}).get(mode)
        if fixed:                                  # cycle and wave use per-profile constants
            color = tuple(fixed[profile % len(fixed)])
        direction = random = speed = 0
        if mode in ("wave", "comet", "comet-random"):
            direction = DIRECTIONS.index(state.direction) if state.direction in DIRECTIONS \
                else 0
        if mode == "comet-random":
            random = 1
        speeds = self._speeds(mode)
        if mode in self.light.get("speed_modes", ["wave"]) and speeds:
            step = 100 / max(1, len(speeds) - 1)
            speed = speeds[min(len(speeds) - 1, max(0, round(state.speed / step)))]
        if self._wide():
            double = mode == "breathing" and bool(state.colors) and \
                tuple(state.colors[0]) != color
            second = tuple(state.colors[0]) if double else (0, 0, 0)
            body = (self.effects[mode], brightness, int(double), *color, *second,
                    direction, random, speed)
        else:
            body = (self.effects[mode], brightness, *color, direction, random, speed)
        return rog_packet(SET, SET_EFFECT, area, payload=bytes(body))

    def _light_packets(self, profile: int, old: dict, new: dict) -> list[tuple[bytes, str]]:
        """Effect packets for one profile's lighting changes.

        Effects in the spec's ``group`` (wave, comet) light every area at once:
        the vendor offers them only with its sync box ticked and sends area 3.
        Leaving one, it first sets every area to static at brightness 0
        (Lighting.SetEffect), then the chosen effect per area.
        """
        changed = [z for z in self.spec.zones if old.get(z.id) != new.get(z.id)]
        if not changed:
            return []
        where = f"profile {profile + 1}"
        every = self.light.get("all_area")
        first = new[self.spec.zones[0].id]
        packets = []
        # Pugio's exposed reset invokes LoadDefault directly. The other pages
        # use LoadDefaultUI -> SetEffect, including its darkening preamble.
        raw = self.light.get("factory_packets", [])
        factory = profile < len(raw) and \
            new == self.factory_config().profiles[profile].lighting
        if factory and self.light.get("factory_method") == "direct":
            return [(bytes.fromhex(raw[profile]).ljust(REPORT_LEN, b"\x00"),
                               f"{where} restore vendor lighting defaults")]
        # SetEffect darkens the old whole-mouse effect even when the next
        # effect is another whole-mouse effect.
        if every is not None and any(self.zone_effects.get((profile, z.id)) in self.group
                                     for z in self.spec.zones):
            dark = ZoneState("steady", first.color, 0)
            packets.append((self._area_packet(profile, int(every), dark),
                            f"{where} lighting: every zone dark before changing the "
                            "whole-mouse effect"))
            changed = list(self.spec.zones)
        if factory:
            return packets + [(bytes.fromhex(raw[profile]).ljust(REPORT_LEN, b"\x00"),
                               f"{where} restore vendor lighting defaults")]
        for z in changed:
            if new[z.id].mode == "custom":
                raise NotSupported(f"{self.spec.name}: {z.label} uses an effect QindaMouse "
                                   "cannot write; pick another effect")
        whole = [new[z.id].mode for z in self.spec.zones if new[z.id].mode in self.group]
        if whole:
            if any(new[z.id] != first for z in self.spec.zones):
                raise NotSupported(f"{self.spec.name}: {whole[0]} lights every zone together; "
                                   "set them all the same")
            area = int(every) if every is not None else \
                int(self.light["zones"][self.spec.zones[0].id])
            return packets + [(self._area_packet(profile, area, first),
                               f"{where} lighting: {first.mode} on every zone")]
        return packets + [(self._area_packet(profile, int(self.light["zones"][z.id]), new[z.id]),
                           f"{where} {z.label}: {new[z.id].mode}") for z in changed]

    # Planning --------------------------------------------------------------------
    def _dpi_packets(self, profile: int, old: DpiConfig | None,
                     new: DpiConfig) -> list[tuple[bytes, str]]:
        types = self.dpi.get("types", ())
        if len(new.stages) != len(types) or not all(s.enabled for s in new.stages):
            raise NotSupported(f"{self.spec.name} always uses its {len(types)} DPI presets")
        out = []
        for index, (kind, stage) in enumerate(zip(types, new.stages)):
            if stage.y not in (None, stage.x):
                raise NotSupported(f"{self.spec.name} has one DPI value per preset")
            raw = self._dpi_raw(stage.x)
            if old is not None and index < len(old.stages) and old.stages[index].x == stage.x:
                continue
            out.append((rog_packet(SET, SET_PERFORMANCE, kind, payload=raw.to_bytes(2, "little")),
                        f"profile {profile + 1} DPI {index + 1}: {stage.x}"))
        return out

    def plan(self, old: MouseConfig, new: MouseConfig) -> list[WriteStep]:
        self._check_settings(old, new)
        per_profile: dict[int, list[tuple[bytes, str]]] = {}
        for c in diff(old, new):
            if c.kind == "macro":
                raise NotSupported(f"{self.spec.name} macros run in the vendor software; the "
                                   "mouse cannot store them")
            if c.kind in ("active-profile", "zone", "setting"):
                continue
            packets = per_profile.setdefault(c.profile, [])
            if c.kind == "button":
                action = act.normalize(c.new)
                button = self.button_ids[c.key]
                presets = new.profiles[c.profile].dpi
                if action["kind"] == "dpi" and action["op"] == "shift" and presets and \
                        len(presets.stages) > 1 and action["dpi"] != presets.stages[1].x:
                    raise NotSupported(f"{self.spec.name}: DPI shift uses DPI preset 2 "
                                       f"({presets.stages[1].x} DPI); change preset 2 instead")
                code = self._encode(button, action, c.profile)
                packets.append((rog_packet(SET, SET_KEY, payload=_int(button.driver["code"])
                                           .to_bytes(2, "little") + code.to_bytes(2, "little")),
                                f"profile {c.profile + 1} {button.label}: "
                                f"{act.describe(action)}"))
            elif c.kind == "dpi":
                packets += self._dpi_packets(c.profile, c.old, c.new)
            elif c.kind == "polling":
                rates = self.polling.get("rates", ())
                if c.new not in rates:
                    raise NotSupported(f"{self.spec.name} cannot poll at {c.new} Hz")
                packets.append((rog_packet(SET, SET_PERFORMANCE, self.polling["type"],
                                           payload=rates.index(c.new).to_bytes(2, "little")),
                                f"profile {c.profile + 1} polling {c.new} Hz"))
        for index, (a, b) in enumerate(zip(old.profiles, new.profiles)):
            extra = self._setting_packets(index, a.settings, b.settings) + \
                self._light_packets(index, a.lighting, b.lighting)
            if extra:
                per_profile.setdefault(index, []).extend(extra)
        steps: list[WriteStep] = []
        current = old.active_profile
        for profile in sorted(per_profile):
            packets = per_profile[profile]
            if not packets:
                continue
            if profile != current:
                steps.append(WriteStep("output", self._frame(rog_packet(PROFILE, PROFILE_SELECT,
                                                                         profile)),
                                       f"select profile {profile + 1}"))
                current = profile
            steps += [WriteStep("output", self._frame(p), label) for p, label in packets]
            steps.append(WriteStep("output", self._frame(rog_packet(PROFILE, PROFILE_SAVE)),
                                   f"save profile {profile + 1}"))
        if current != new.active_profile:
            steps.append(WriteStep("output", self._frame(rog_packet(PROFILE, PROFILE_SELECT,
                                                                     new.active_profile)),
                                   f"select profile {new.active_profile + 1}"))
        return steps

    # Writing ---------------------------------------------------------------------
    def execute(self, steps, progress=None) -> None:
        self.gate.check(self.spec)
        steps = list(steps)
        for index, step in enumerate(steps):
            if progress:
                progress(index, len(steps), step.label)
            if step.op != "output":
                self._send(step)
                continue
            packet = step.data[1:]
            slow = packet[0] == SET and packet[1] == SET_CALIBRATION
            try:
                self._request(packet, timeout_ms=self.calibration_ms if slow else None)
            except DriverError as exc:
                if index:
                    raise DriverError(f"{exc}. Earlier changes are applied but the profile may "
                                      "not be saved; read the mouse again before retrying."
                                      ) from None
                raise

    def write(self, old, new, progress=None):
        steps = super().write(old, new, progress)
        for index, profile in enumerate(new.profiles):
            for zone_id, state in profile.lighting.items():
                mode = "steady" if state.mode == "off" else state.mode
                raw = self.light.get("factory_packets", [])
                if mode == "custom" and index < len(raw) and \
                        profile.lighting == self.factory_config().profiles[index].lighting:
                    code = bytes.fromhex(raw[index])[4]
                    mode = next((m for m, e in self.effects.items() if e == code), mode)
                if mode in self.effects:
                    self.zone_effects[(index, zone_id)] = mode
        return steps

    # Operations --------------------------------------------------------------------
    def operations(self) -> list[Operation]:
        if not self.calib.get("manual"):
            return []
        return [Operation(
            "calibrate", "Surface calibration",
            "Tunes the sensor to the surface it is on (Armoury's manual calibration) and "
            "keeps the result in the active profile.",
            "Put the mouse on your mouse pad and keep moving it in circles until the "
            "calibration finishes (up to 20 seconds). The active profile switches to the "
            "manual calibration and keeps its lift-off distance.", "crosshair")]

    def run_operation(self, op_id: str, progress=None) -> str:
        """Calibration.SetCalibrationThreadProc: 51 35 01 00 ff <distance>, then
        save; the mouse answers when calibration is done (up to 20 s)."""
        if op_id != "calibrate" or not self.calib.get("manual"):
            raise NotSupported(f"{self.spec.name} has no operation {op_id!r}")
        self.gate.check(self.spec)
        if progress:
            progress(0, 2, "Surface calibration")
        current = self._request(rog_packet(GET, GET_CALIBRATION))
        distance = current[7] if current[4] else int(self.calib.get("off_distance", 0))
        self._request(rog_packet(SET, SET_CALIBRATION, CAL_MANUAL, payload=bytes((0xFF,
                                                                                  distance))),
                      timeout_ms=self.calibration_ms)
        if progress:
            progress(1, 2, "save profile")
        self._request(rog_packet(PROFILE, PROFILE_SAVE))
        return "Surface calibration: done"

    # Host mode (the input service) ----------------------------------------------------
    def software_steps(self, enable: bool) -> list[WriteStep]:
        """51 36 00 00 01 00 turns the key-state reports (12 01) on, as
        Protocol.LoadMacroSetting does through SetKeyLog(0, 1) when Armoury
        starts. Armoury never turns them off again, so leaving host mode sends
        nothing. Buttons whose actions the host plays are bound to 0x01ff
        (disabled), as Buttons.SaveChanged does for macros and shortcuts."""
        if not self.keystate:
            raise NotSupported(f"{self.spec.name}: no key-state reports")
        if not enable:
            return []
        return [WriteStep("output", self._frame(rog_packet(SET, SET_KEYLOG,
                                                           payload=bytes((1, 0)))),
                          "key-state reports on")]

    def parse_input(self, report: bytes) -> dict[str, bool] | None:
        """A 12 01 key-state report (Protocol.InterruptTransfer_Read_CBFunc): one
        byte per button (1 = held) in the spec's ``keystate`` layout, and the
        wheel byte (1 = up, 2 = down)."""
        data = bytes(report)
        if self.input_report_id:
            if data[:1] != bytes([self.input_report_id]):
                return None
            data = data[1:]
        if len(data) < 8 or data[0] != GET or data[1] != GET_KEYSTATE or not self.keystate:
            return None
        out = {}
        for button_id, at in self.keystate.items():
            if button_id == "wheel":
                continue
            out[button_id] = int(at) < len(data) and data[int(at)] == 1
        if "wheel" in self.keystate:
            wheel = data[int(self.keystate["wheel"])]
            out["wheel-up"], out["wheel-down"] = wheel == 1, wheel == 2
        return out

    def status(self) -> dict:
        info = self.device_info()
        out = {"active_profile": info["active_profile"], "dpi_stage": info["dpi_stage"]}
        if "battery" in self.power:
            try:
                r = self._request(rog_packet(GET, GET_POWER))
            except DriverError:
                return out
            level = r[int(self.power["battery"])]
            if self.power.get("battery_mod"):
                level %= int(self.power["battery_mod"])
            if level <= 4:
                out["battery"] = level * 25
        return out


# --- spatha ------------------------------------------------------------------

SP_CMD, SP_DATA = 0x0C, 0x10            # feature reports: 1 + 8 and 1 + 32 bytes
SP_CMD_LEN, SP_DATA_LEN = 9, 33
SP_DONE = 0xB0
SP_CONTROL, SP_READ, SP_WRITE, SP_REGISTER = 0xC4, 0xDB, 0xDE, 0xDF
SP_PROFILE_REGISTER = 0x0019            # high nibble: profile count, low: active profile
SP_BASE, SP_SIZE, SP_PROFILES, SP_CHUNK = 0x0100, 0x0100, 6, 20
SP_IMAGE_END = SP_BASE + SP_SIZE * SP_PROFILES
SP_BOOTLOADER_RELEASE = 0xD000          # bcdDevice of a Spatha in its bootloader
# Profile record offsets (SPATHALib.Functions.GetbyteXxxInfo, Lib.WriteData).
SP_POLL_WIRED, SP_ANGLE, SP_LOD, SP_DPI_STAGE, SP_DPI = 0x00, 0x01, 0x02, 0x03, 0x04
SP_ACCEL, SP_KEYS, SP_RESPONSE, SP_SLEEP, SP_ALERT = 0x0C, 0x83, 0xC9, 0xCA, 0xCB
SP_POLL_WIRELESS, SP_SURFACE = 0xCC, 0xD0
SP_ZONE_LEN = 38                        # effect, brightness, 36 colour bytes
SP_ZONES = {"side": 0x11, "wheel": 0x37, "logo": 0x5D}
SP_WIRED_RATES = {0x08: 125, 0x04: 250, 0x02: 500, 0x01: 1000, 0x10: 1500, 0x00: 2000}
SP_WIRELESS_RATES = {0x08: 125, 0x04: 250, 0x02: 500, 0x01: 1000}
SP_EFFECTS = {"steady": 0x01, "breathing": 0x0A, "cycle": 0x05, "random": 0x06,
              "reactive": 0x0C, "battery": 0x0B}
SP_COLORS = {"steady": 1, "breathing": 2, "cycle": 12, "reactive": 1}
SP_NIBBLES = (0, 3, 7, 10, 14)          # brightness 0-4 as stored (level x 3.5)
SP_MOUSE = {"left": 0x01, "right": 0x02, "middle": 0x04, "back": 0x08, "forward": 0x10}
# Keys Functions.GetButtonFWKeyCode stores in a keyboard record (modifiers as bits).
SP_KEY_USAGES = frozenset(range(0x04, 0x66)) | {0x67}
SP_MEDIA = {0xCD, 0xB7, 0xB6, 0xB5, 0xE2, 0xEA, 0xE9}
# The vendor's colour-cycle palette (Spatha.Lighting.ColorCycleDefaultSetting).
SP_CYCLE = bytes.fromhex("ff0000ff009fe100ff4c00ff0022ff00caff00ffc500ff2f3dff00dbff00"
                         "ffaa00ff0600")
# Lift-off level n as stored: 0x89 + 3n, except 8 (Lib.WriteData case 0x50).
SP_LOD_STEPS = (0, 3, 6, 9, 12, 15, 18, 21, 22)
# Macros (Lib.setMacro, Functions.loadmacrofile): one 0x200-byte area per button
# record, a 40-byte header (count, length, the name "Macro") and one byte per
# key event (usage, | 0x80 released), 01 lo hi per delay.
SP_MACRO_BASE, SP_MACRO_PROFILE, SP_MACRO_RECORD = 0x0800, 0x1800, 0x200
SP_MACRO_HEADER, SP_MACRO_NAME = 40, "Macro"
SP_MACRO_SPACE = SP_MACRO_RECORD - SP_MACRO_HEADER
SP_MACRO_MOUSE = {0x01: 0x78, 0x02: 0x79, 0x04: 0x7A, 0x08: 0x7B, 0x10: 0x7C}
SP_MACRO_TOGGLE = 0xFF  # file sentinel; playback semantics unproved
SP_MACRO_KEYS = frozenset(range(0x04, 0x66)) - {0x32}


def sp_command(*body: int) -> bytes:
    return bytes((SP_CMD, *body)).ljust(SP_CMD_LEN, b"\x00")


def sp_level(nibble: int) -> int:
    """A stored brightness nibble as 0-4, the way GetbyteLightingInfo rounds it."""
    return 0 if nibble == 0 else 1 if nibble <= 4 else 2 if nibble <= 7 else \
        3 if nibble <= 11 else 4


def sp_macro_address(profile: int, record: int) -> int:
    return SP_MACRO_BASE + SP_MACRO_PROFILE * profile + SP_MACRO_RECORD * record


def sp_macro_image(macro: Macro, repeat: int) -> bytes:
    """The bytes Lib.setMacro writes for a macro: header and events."""
    body = bytearray()
    for e in macro.events:
        if e.kind == "delay":
            pass
        elif e.kind == "key" and 0xE0 <= e.code <= 0xE7:
            body.append((0x70 + e.code - 0xE0) | (0 if e.down else 0x80))
        elif e.kind == "key" and e.code in SP_MACRO_KEYS:
            body.append(e.code | (0 if e.down else 0x80))
        elif e.kind == "mouse" and e.code in SP_MACRO_MOUSE:
            body.append(SP_MACRO_MOUSE[e.code] | (0 if e.down else 0x80))
        else:
            raise NotSupported(f"Spatha macros cannot hold {e.kind} 0x{e.code:x}")
        if e.delay_ms:
            if e.delay_ms > 0xFFFF:
                raise NotSupported("Spatha macro delays are at most 65535 ms")
            body += bytes((0x01, e.delay_ms & 0xFF, e.delay_ms >> 8))
    if len(body) > SP_MACRO_SPACE:
        raise NotSupported(f"a Spatha macro holds at most {SP_MACRO_SPACE} bytes of events")
    name = SP_MACRO_NAME.encode("utf-16-le")
    header = bytes((0, repeat, 0)) + len(body).to_bytes(2, "little") + bytes((len(name),)) + \
        name.ljust(0x22, b"\x00")
    return header + bytes(body)


def sp_decode_macro(data: bytes) -> tuple[Macro, int] | None:
    """(macro, repeat byte) from a macro area, or None if it holds anything the
    macro editor cannot show (wheel events, broken lengths)."""
    if len(data) < SP_MACRO_HEADER or data[0] != 0 or data[2] != 0:
        return None
    length = data[3] | data[4] << 8
    if length > SP_MACRO_SPACE or len(data) < SP_MACRO_HEADER + length:
        return None
    body = data[SP_MACRO_HEADER:SP_MACRO_HEADER + length]
    mouse = {v: k for k, v in SP_MACRO_MOUSE.items()}
    events: list[MacroEvent] = []
    i = 0
    while i < len(body):
        b = body[i]
        if b == 0x01:
            if i + 2 >= len(body):
                return None
            delay = body[i + 1] | body[i + 2] << 8
            if events:
                last = events[-1]
                events[-1] = MacroEvent(last.kind, last.code, last.down, last.delay_ms + delay)
            else:
                events.append(MacroEvent("delay", 0, True, delay))
            i += 3
            continue
        code, down = b & 0x7F, not b & 0x80
        if code in SP_MACRO_KEYS:
            events.append(MacroEvent("key", code, down))
        elif 0x70 <= code <= 0x77:
            events.append(MacroEvent("key", 0xE0 + code - 0x70, down))
        elif code in mouse:
            events.append(MacroEvent("mouse", mouse[code], down))
        else:
            return None                          # 7e/fe: wheel events
        i += 1
    return Macro("", events), data[1]


class SpathaDriver(AsusRogDriver):
    attempts = 10
    poll_ms = 30               # SPATHALib waits 30 ms between a command and its status
    calibration_ms = 7000      # Lib.Cal_Tick ends manual calibration after 7 s

    def __init__(self, spec, transport, gate=None, node=None):
        super().__init__(spec, transport, gate, node)
        self.wireless = spec.driver.get("connection") == "wireless"
        self.records = {b.id: int(b.driver["record"]) for b in spec.buttons}
        self.control_length = SP_CMD_LEN
        self._framing_error = ""
        descriptor = getattr(node, "report_descriptor", b"")
        self._check_mode()
        if node is not None and not descriptor:
            self._framing_error = ("Spatha configuration requires its collection report descriptor "
                                   "to size control feature reports")
        if descriptor:
            from ..hidraw import report_sizes
            try:
                features = report_sizes(descriptor)["feature"]
            except ValueError as exc:
                raise NotSupported(str(exc)) from None
            if SP_CMD not in features or SP_DATA not in features:
                raise NotSupported("Spatha configuration needs feature reports 0x0c and 0x10")
            self.control_length = features[SP_CMD] + 1
            if not SP_CMD_LEN <= self.control_length <= 0x3FFF:
                raise NotSupported("Spatha's control report cannot hold its command safely")
        self.image = b""
        self.macro_data: dict[int, bytes] = {}   # physical address -> area bytes

    # Transport ---------------------------------------------------------------
    def _check_mode(self) -> None:
        if self.node is not None and self.node.release == SP_BOOTLOADER_RELEASE:
            raise NotSupported(f"{self.spec.name} is in its bootloader (firmware update mode); "
                               "QindaMouse does not talk to it")

    def open(self) -> None:
        self._check_mode()
        self._check_framing()
        super().open()

    def _check_framing(self) -> None:
        if self._framing_error:
            raise NotSupported(self._framing_error)

    def _control_command(self, *body: int) -> bytes:
        # Bare SetFeature helpers pass 0x805 despite allocating only 5-7 bytes.
        # Preserve their defined operands; pad to the descriptor's actual
        # feature size, never read/copy beyond a short managed source array.
        self._check_framing()
        return sp_command(SP_CONTROL, *body).ljust(self.control_length, b"\x00")

    def _command(self, packet: bytes, reply_id: int = SP_CMD, length: int = SP_DATA_LEN,
                 accept=lambda r: True, poll_ms: int | None = None) -> bytes:
        """Send a command and poll its status report until it reads done."""
        self._check_framing()
        t = self.transport
        for _ in range(self.attempts):
            t.send_feature(packet)
            t.sleep(self.poll_ms if poll_ms is None else poll_ms)
            reply = t.get_feature(reply_id, length)
            if reply[:1] == bytes([SP_DONE]) and accept(reply):
                return reply
        raise DriverError(f"{self.spec.name}: command {packet[1]:02x} {packet[2]:02x} "
                          f"{packet[3]:02x} was not completed")

    def _register(self, address: int) -> int:
        reply = self._command(sp_command(SP_REGISTER, address & 0xFF, address >> 8),
                              accept=lambda r: len(r) >= 5 and r[1] == 0xC0 and
                              r[2] == address & 0xFF)
        return reply[4]

    def _read(self, address: int, length: int) -> bytes:
        data = bytearray()
        while len(data) < length:
            at = address + len(data)
            reply = self._command(sp_command(SP_READ, at & 0xFF, at >> 8), SP_DATA, SP_DATA_LEN,
                                  accept=lambda r, a=at: len(r) >= 4 + SP_CHUNK and
                                  r[1] == a & 0xFF and r[2] == a >> 8)
            data += reply[4:4 + SP_CHUNK]
        return bytes(data[:length])

    def _session(self, mode: int, flag: int) -> None:
        """C4 14: 02 00 before the vendor loads profiles, 01 01 after (no status)."""
        self.transport.send_feature(self._control_command(0x14, 0x00, mode, flag))
        self.transport.sleep(300)

    def _load(self) -> bytes:
        """Read the profile region with the vendor's DB commands.

        DB is the source-established address-based read primitive. Keep
        the session pair but preserve device state: omit Armoury's host-policy
        initialization constants and profile-DPI clamping from observation.
        """
        self._check_mode()
        self._session(0x02, 0x00)
        try:
            image = self._read(SP_BASE, SP_IMAGE_END - SP_BASE)
        finally:
            self._session(0x01, 0x01)
        self.active = self._register(SP_PROFILE_REGISTER) & 0x0F
        self.image = image
        return image

    def _read_macro(self, profile: int, record: int) -> bytes:
        """A button's macro area: the header, then as many event bytes as it says."""
        address = sp_macro_address(profile, record)
        head = self._read(address, SP_MACRO_HEADER)
        length = min(head[3] | head[4] << 8, SP_MACRO_SPACE)
        return head + (self._read(address + SP_MACRO_HEADER, length) if length else b"")

    # Reading -------------------------------------------------------------------
    def read(self) -> MouseConfig:
        image = self._load()
        self.unknown.clear()
        self.unknown_zones.clear()
        self.macro_data.clear()
        macros: dict[int, Macro] = {}
        slots: dict[tuple, int] = {}
        profiles = []
        for p in range(self._profiles()):
            block = image[p * SP_SIZE:(p + 1) * SP_SIZE]
            profiles.append(self._decode_profile(p, block, macros, slots))
        active = self.active if self.active < len(profiles) else 0
        return MouseConfig(profiles, active, macros, {})

    def _decode_profile(self, profile: int, block: bytes, macros: dict,
                        slots: dict) -> ProfileConfig:
        buttons = {}
        for b in self.spec.buttons:
            at = SP_KEYS + 5 * self.records[b.id]
            record = block[at:at + 5]
            action = self._decode_record(record)
            if action is None and record[0] == 0x06 and self.spec.macros:
                action = self._decode_macro_button(profile, self.records[b.id], macros, slots)
            if action is None:
                self.unknown[(profile, b.id)] = record
                action = {"kind": "default"}
            buttons[b.id] = action
        x1, y1, x2, y2 = block[SP_DPI:SP_DPI + 4]
        stage = block[SP_DPI_STAGE]
        dpi = DpiConfig([DpiStage(x1 * 50, None if y1 == x1 else y1 * 50),
                         DpiStage(x2 * 50, None if y2 == x2 else y2 * 50)],
                        stage & 0x0F if stage in (0x20, 0x21) else 0)
        polling = SP_WIRELESS_RATES.get(block[SP_POLL_WIRELESS] & 0x0F) if self.wireless else \
            SP_WIRED_RATES.get(block[SP_POLL_WIRED] & 0x1F)
        lighting = {}
        for zone in self.spec.zones:
            at = SP_ZONES[zone.id]
            lighting[zone.id] = self._decode_zone(profile, zone.id,
                                                  block[at:at + SP_ZONE_LEN])
        return ProfileConfig(buttons, dpi, polling, lighting, self._decode_settings(block))

    def _decode_macro_button(self, profile: int, record: int, macros: dict,
                             slots: dict) -> dict | None:
        data = self._read_macro(profile, record)
        self.macro_data[sp_macro_address(profile, record)] = data
        decoded = sp_decode_macro(data)
        if decoded is None or decoded[1] == SP_MACRO_TOGGLE:
            return None
        macro, repeat = decoded
        key = tuple((e.kind, e.code, e.down, e.delay_ms) for e in macro.events)
        if key not in slots:
            if len(slots) >= self.spec.macros.slots:
                return None
            slots[key] = len(slots)
            macros[slots[key]] = Macro(f"Macro {slots[key] + 1}", macro.events)
        if repeat == 0:
            return act.make("macro", slot=slots[key], mode="once")
        return act.make("macro", slot=slots[key], mode="count", count=repeat + 1)

    def _decode_settings(self, block: bytes) -> dict:
        out = {}
        for s in self.spec.settings:
            field = s.driver.get("field")
            if field == "angle-snapping":
                out[s.id] = block[SP_ANGLE] & 0x0F
            elif field == "lod":
                step = (block[SP_LOD] - 0x89) & 0xFF
                out[s.id] = SP_LOD_STEPS.index(step) if step in SP_LOD_STEPS else \
                    min(8, -(-step // 3))           # the vendor rounds up (GetbyteCalibrationInfo)
            elif field == "surface":
                raw = block[SP_SURFACE]
                out[s.id] = "off" if raw == 0xFF else "manual" if raw == 0 else \
                    setting_value(s, raw - 2)
            elif field == "debounce":
                out[s.id] = block[SP_RESPONSE] // 2
            elif field == "acceleration":
                out[s.id] = block[SP_ACCEL] & 0x0F
            elif field == "deceleration":
                out[s.id] = block[SP_ACCEL] >> 4
            elif field == "sleep":
                out[s.id] = setting_value(s, block[SP_SLEEP])
            elif field == "alert":                  # GetbytePowerInfo rounds up to 10-30 %
                raw = block[SP_ALERT]
                out[s.id] = next((v for v in (10, 15, 20, 25, 30) if raw <= v), raw)
        return out

    @staticmethod
    def _decode_record(record: bytes) -> dict | None:
        """The action a button record encodes, or None. Bytes a record kind does
        not use are ignored: Lib.WriteData leaves them as they were (the factory
        wheel-down record is 00 01 27 00 00)."""
        kind, a, b = record[0], record[1], record[2]
        used = 5
        candidate = None
        if kind == 0x01:
            name = next((n for n, m in SP_MOUSE.items() if m == a), None)
            candidate = name and act.make("mouse", button=name)
            used = 2
        elif kind == 0x02:
            keys = [k for k in record[2:5] if k]
            if len(keys) > 1:
                candidate = act.make("chord", usage=record[2], usage2=record[3],
                                     usage3=record[4], mods=a)
            elif b:
                candidate = act.make("key", usage=b, mods=a)
            elif a and not keys:
                low = (a & -a).bit_length() - 1
                candidate = act.make("key", usage=0xE0 + low, mods=a & ~(1 << low))
        elif kind == 0x03:
            candidate = act.make("consumer", usage=a)
            used = 2
        elif kind == 0x04:
            candidate = act.make("double-click")
        elif kind == 0x0B:
            candidate = act.make("dpi", op="cycle")
            used = 1
        elif kind == 0x00:
            candidate = act.make("scroll", dir="down" if a else "up")
            used = 2
        elif kind in (0x07, 0x08):
            candidate = act.make("scroll", dir="left" if kind == 0x07 else "right")
            used = 1
        elif kind == 0xFF:
            candidate = act.make("disabled")
            used = 1
        if not candidate:
            return None
        try:
            encoded = SpathaDriver._encode_record(candidate)
        except DriverError:
            return None
        return candidate if encoded[:used] == bytes(record[:used]) else None

    @staticmethod
    def _encode_record(action: dict) -> bytes:
        """Canonical record fields; _patch_record preserves branch-specific tails."""
        action = act.normalize(action)
        kind = action["kind"]
        record = None
        if kind == "mouse":
            record = (0x01, SP_MOUSE[action["button"]])
        elif kind == "key":
            usage, mods = action["usage"], action["mods"]
            if 0xE0 <= usage <= 0xE7:
                record = (0x02, mods | 1 << (usage - 0xE0))
            elif usage in SP_KEY_USAGES:
                record = (0x02, mods, usage)
        elif kind == "chord":
            keys = [action["usage"], action["usage2"], action["usage3"]]
            if all(k in SP_KEY_USAGES or k == 0 for k in keys) and keys[0]:
                record = (0x02, action["mods"], *keys)
        elif kind == "consumer" and action["usage"] in SP_MEDIA:
            record = (0x03, action["usage"])
        elif kind == "double-click":
            record = (0x04, 1, 2, 10, 10)       # left button, twice, 10 ms
        elif kind == "dpi" and action["op"] == "cycle":
            record = (0x0B,)
        elif kind == "scroll":
            record = {"up": (0x00, 0), "down": (0x00, 1), "left": (0x07,),
                      "right": (0x08,)}[action["dir"]]
        elif kind == "disabled":
            record = (0xFF,)
        if record is not None and kind in ("key", "chord"):
            # Buttons.SaveChanged supplies three input codes total, including
            # modifiers; the stored bitmask does not expand that UI domain.
            if int(record[1]).bit_count() + sum(bool(k) for k in record[2:]) > 3:
                raise NotSupported("Spatha key bindings hold at most three inputs including modifiers")
        if record is None:
            raise NotSupported(f"Spatha buttons cannot do {act.describe(action)}")
        return bytes(record).ljust(5, b"\x00")

    @staticmethod
    def _patch_record(action: dict, previous: bytes) -> bytes:
        """Lib.WriteData case43 with modifiers first, then ordinary key inputs.

        A nonzero first modifier/mouse/media operand leaves the final slot
        untouched; two modifiers leave the final two slots untouched. The
        double-click special branch and three-modifier branch replace all five.
        """
        encoded = SpathaDriver._encode_record(action)
        count = encoded[1].bit_count() if encoded[0] == 2 else int(bool(encoded[1]))
        keep = 1 if count == 1 else 2 if count == 2 else 0
        if encoded[0] == 4:
            keep = 0
        return encoded[:-keep] + previous[-keep:] if keep else encoded

    def _decode_zone(self, profile: int, zone_id: str, raw: bytes) -> ZoneState:
        effect, brightness = raw[0], raw[1]
        nibble = brightness >> 4 if self.wireless else brightness & 0x0F
        mode = next((m for m, code in SP_EFFECTS.items() if code == effect), None)
        if mode is None:
            self.unknown_zones[(profile, zone_id)] = raw
            mode = "custom"
        percent = sp_level(nibble) * 25
        if mode == "steady" and not nibble:
            mode = "off"
        count = SP_COLORS.get(mode, 1)
        colors = tuple(tuple(raw[2 + 3 * i:5 + 3 * i]) for i in range(1, count))
        return ZoneState(mode, (raw[2], raw[3], raw[4]), percent, 50, colors)

    def _encode_zone(self, state: ZoneState, raw: bytes) -> bytes:
        block = bytearray(raw)
        mode = "steady" if state.mode == "off" else state.mode
        if mode not in SP_EFFECTS:
            raise NotSupported(f"{self.spec.name} cannot write {state.mode!r} lighting")
        nibble = 0 if state.mode == "off" else SP_NIBBLES[_level(state.brightness)]
        block[0] = SP_EFFECTS[mode]
        block[1] = (block[1] & 0x0F) | nibble << 4 if self.wireless else \
            (block[1] & 0xF0) | nibble
        count = SP_COLORS.get(mode, 0)
        if count:
            colors = [tuple(state.color)] + [tuple(c) for c in state.colors[:count - 1]]
            if mode == "cycle" and raw[0] != SP_EFFECTS["cycle"] and not state.colors:
                block[2:38] = SP_CYCLE          # entering colour cycle: the vendor palette
            else:
                while len(colors) < count:      # breathing with one colour: both the same
                    colors.append(colors[-1])
                block[2:2 + 3 * count] = bytes(v for c in colors for v in c)
        return bytes(block)

    # Planning --------------------------------------------------------------------
    def _settings_bytes(self, profile: int, block: bytearray, old: dict, new: dict) -> None:
        changed = {k for k, v in new.items() if old.get(k) != v}
        if not changed:
            return
        fields = {s.driver.get("field"): s for s in self.spec.settings}
        for field, s in fields.items():
            if s.id not in changed:
                continue
            value = new[s.id]
            if field == "angle-snapping":
                block[SP_ANGLE] = 0x80 + int(value)
            elif field == "debounce":
                block[SP_RESPONSE] = 2 * int(value)
            elif field == "acceleration":
                block[SP_ACCEL] = (block[SP_ACCEL] & 0xF0) | int(value)
            elif field == "deceleration":
                block[SP_ACCEL] = (block[SP_ACCEL] & 0x0F) | int(value) << 4
            elif field == "sleep":
                block[SP_SLEEP] = setting_raw(s, value)
            elif field == "alert":
                block[SP_ALERT] = int(value)
        surface, lod = fields.get("surface"), fields.get("lod")
        if (surface and surface.id in changed) or (lod and lod.id in changed):
            # Lib.WriteData case 0x50: the surface and the lift-off byte together
            value = new.get(surface.id, "off") if surface else "off"
            level = int(new.get(lod.id, 0)) if lod else 0
            if value == "manual":
                raise NotSupported(f"{self.spec.name}: manual calibration runs from the "
                                   "Surface calibration operation (Device page), not as a "
                                   "setting")
            if value == "off":
                if level:
                    raise NotSupported(f"{self.spec.name}: the lift-off distance applies with "
                                       "a calibration surface; choose a surface first")
                block[SP_SURFACE] = 0xFF
            else:
                block[SP_SURFACE] = setting_raw(surface, value) + 2
            block[SP_LOD] = 0x89 + SP_LOD_STEPS[level]

    def _profile_bytes(self, profile: int, old_block: bytes, changes, old_p, new_p) -> bytearray:
        block = bytearray(old_block)
        for c in changes:
            if c.kind == "button":
                at = SP_KEYS + 5 * self.records[c.key]
                action = act.normalize(c.new)
                if action["kind"] == "default":
                    record = self.unknown.get((profile, c.key)) or \
                        self._patch_record(self.spec.button(c.key).default, bytes(block[at:at + 5]))
                elif action["kind"] == "macro":
                    record = bytes((0x06, 0, 0, 0, block[at + 4]))      # Lib.setMacro
                else:
                    record = self._patch_record(action, bytes(block[at:at + 5]))
                block[at:at + 5] = record
            elif c.kind == "dpi":
                stages = c.new.stages
                if len(stages) != 2 or not all(s.enabled for s in stages):
                    raise NotSupported(f"{self.spec.name} always has two DPI settings")
                raw = []
                for s in stages:
                    for value in (s.x, s.x if s.y is None else s.y):
                        if value % 50 or not 50 <= value <= 8200:
                            raise DriverError(f"{self.spec.name} cannot store {value} DPI")
                        raw.append(value // 50)
                block[SP_DPI:SP_DPI + 4] = bytes(raw)
            elif c.kind == "polling":
                rates = SP_WIRELESS_RATES if self.wireless else SP_WIRED_RATES
                code = next((k for k, v in rates.items() if v == c.new), None)
                if code is None:
                    raise NotSupported(f"{self.spec.name} cannot poll at {c.new} Hz")
                block[SP_POLL_WIRELESS if self.wireless else SP_POLL_WIRED] = code
            elif c.kind == "zone":
                if c.new.mode == "custom":
                    raise NotSupported(f"{self.spec.name}: {c.key} uses an effect QindaMouse "
                                       "cannot write; pick another effect")
                at = SP_ZONES[c.key]
                block[at:at + SP_ZONE_LEN] = self._encode_zone(c.new,
                                                               bytes(block[at:at + SP_ZONE_LEN]))
        self._settings_bytes(profile, block, old_p.settings, new_p.settings)
        return block

    def _macro_steps(self, old: MouseConfig, new: MouseConfig) -> list[WriteStep]:
        """Macro areas of the buttons that play a macro whose binding or events
        changed (Lib.setMacro writes them byte by byte, before the records)."""
        areas = {}
        for p, (a, b) in enumerate(zip(old.profiles, new.profiles)):
            for button_id, action in b.buttons.items():
                action = act.normalize(action)
                start = sp_macro_address(p, self.records[button_id])
                label = f"profile {p + 1} {button_id}"
                if action["kind"] == "default" and \
                        bytes(self.unknown.get((p, button_id), b""))[:1] == b"\x06":
                    # A preserved raw macro still owns its physical area.
                    image, changed = self.macro_data[start], False
                elif action["kind"] == "macro":
                    slot = action["slot"]
                    macro = new.macros.get(slot)
                    if macro is None or not macro.events:
                        raise NotSupported(f"{self.spec.name}: macro {slot + 1} is empty")
                    if action["mode"] == "once":
                        repeat = 0
                    elif action["mode"] == "count" and 1 <= action["count"] <= 255:
                        repeat = action["count"] - 1
                    else:
                        raise NotSupported("Spatha macros play once or 1-255 times; "
                                           "toggle and hold playback remain unverified")
                    image = sp_macro_image(macro, repeat)
                    before = act.normalize(a.buttons.get(button_id, {"kind": "default"}))
                    changed = before != action or old.macros.get(slot) != macro
                else:
                    continue
                if start in areas:
                    previous, prior_label, prior_changed = areas[start]
                    if previous != image:
                        raise NotSupported(f"Spatha macro storage overlaps: {prior_label} and "
                                           f"{label} share 0x{start:04x}; choose matching macros")
                    changed |= prior_changed
                areas[start] = (image, label, changed)
        steps = []
        for start, (image, label, changed) in sorted(areas.items()):
            if not changed:
                continue
            known = self.macro_data.get(start, b"")
            for i, value in enumerate(image):
                if i < len(known) and known[i] == value:
                    continue
                at = start + i
                steps.append(WriteStep("feature", sp_command(SP_WRITE, at & 0xFF, at >> 8,
                                                             value),
                                       f"{label} macro byte {i}"))
        return steps

    def plan(self, old: MouseConfig, new: MouseConfig) -> list[WriteStep]:
        if not self.image:
            raise DriverError(f"{self.spec.name}: read the mouse before planning a write")
        self._check_settings(old, new)
        changes = diff(old, new)
        steps: list[WriteStep] = []
        if any(c.kind == "macro" for c in changes) or any(
                act.normalize(c.new).get("kind") == "macro" for c in changes
                if c.kind == "button"):
            if not self.spec.macros:
                raise NotSupported(f"{self.spec.name} cannot store macros")
            steps += self._macro_steps(old, new)
        macro_profiles = {p for p, profile in enumerate(new.profiles)
                          if any(a.get("kind") == "macro" and
                                 (old.macros.get(a["slot"]) != new.macros.get(a["slot"]) or
                                  old.profiles[p].buttons.get(button) != a)
                                 for button, a in profile.buttons.items())}
        current = getattr(self, "active", old.active_profile)
        for profile in range(self._profiles()):
            mine = [c for c in changes if c.profile == profile]
            if not mine and profile not in macro_profiles:
                continue
            start = profile * SP_SIZE
            before = self.image[start:start + SP_SIZE]
            after = self._profile_bytes(profile, before, mine, old.profiles[profile],
                                        new.profiles[profile])
            profile_steps = []
            for offset in range(SP_SIZE):
                if after[offset] != before[offset]:
                    at = SP_BASE + start + offset
                    profile_steps.append(WriteStep("feature", sp_command(
                        SP_WRITE, at & 0xFF, at >> 8, after[offset]),
                        f"profile {profile + 1} byte 0x{offset:02x}"))
            if profile_steps or profile in macro_profiles:
                if current != profile:
                    steps += self._profile_steps(profile)
                steps += profile_steps + self._apply_steps()
                current = profile
        if current != new.active_profile:
            steps += self._profile_steps(new.active_profile)
        return steps

    def _profile_steps(self, profile: int) -> list[WriteStep]:
        """Functions.ChangeProfile: register, acknowledgement and two waits."""
        return [WriteStep("feature", sp_command(SP_WRITE, SP_PROFILE_REGISTER & 0xFF,
                                                SP_PROFILE_REGISTER >> 8,
                                                SP_PROFILES << 4 | profile),
                          f"profile register: profile {profile + 1}"),
                WriteStep("delay", ms=50),
                WriteStep("feature", self._control_command(0x07, profile),
                          f"select profile {profile + 1}"),
                WriteStep("delay", ms=50)]

    def _apply_steps(self) -> list[WriteStep]:
        """ENSPATHASetting: C4 00 twice, 300 ms apart (no status)."""
        return [WriteStep("feature", self._control_command(), "apply settings"),
                WriteStep("delay", ms=300),
                WriteStep("feature", self._control_command(), "apply settings"),
                WriteStep("delay", ms=300)]

    # Writing ---------------------------------------------------------------------
    def execute(self, steps, progress=None) -> None:
        self.gate.check(self.spec)
        self._check_mode()
        steps = list(steps)
        image = bytearray(self.image)
        for index, step in enumerate(steps):
            if progress:
                progress(index, len(steps), step.label)
            if step.op == "feature" and step.data[1] == SP_WRITE:
                try:
                    address = step.data[2] | step.data[3] << 8
                    self._command(step.data, poll_ms=50 if address == SP_PROFILE_REGISTER
                                  else None)
                except DriverError as exc:
                    raise DriverError(f"{exc}. Bytes written before it are stored but not "
                                      "applied; read the mouse again before retrying."
                                      ) from None
                at = step.data[2] | step.data[3] << 8
                if SP_BASE <= at < SP_IMAGE_END:
                    image[at - SP_BASE] = step.data[4]
                if at == SP_PROFILE_REGISTER:
                    self.active = step.data[4] & 0x0F
            else:
                self._send(step)
        self.image = bytes(image)

    def write(self, old, new, progress=None):
        # Lib.WriteData starts with LoadProfileNum. A front-panel/external
        # profile change must not make us commit a different staged profile.
        self.active = self._register(SP_PROFILE_REGISTER) & 0x0F
        if self.active >= self._profiles():
            raise DriverError(f"{self.spec.name}: invalid active profile {self.active}")
        steps = super().write(old, new, progress)
        for p, profile in enumerate(new.profiles):        # macro areas as written
            for button_id, action in profile.buttons.items():
                action = act.normalize(action)
                if action["kind"] == "macro" and action["slot"] in new.macros:
                    repeat = 0 if action["mode"] == "once" else action["count"] - 1
                    self.macro_data[sp_macro_address(p, self.records[button_id])] = sp_macro_image(
                        new.macros[action["slot"]], repeat)
        return steps

    # Operations ----------------------------------------------------------------------
    def operations(self) -> list[Operation]:
        return [Operation(
            "calibrate", "Surface calibration",
            "Tunes the sensor to the surface it is on (Armoury's manual calibration) for "
            "the active profile.",
            "Put the mouse on your mouse pad and keep moving it in circles for about seven "
            "seconds until the calibration ends. The active profile switches to the manual "
            "calibration with the lowest lift-off distance, as in Armoury.", "crosshair")]

    def run_operation(self, op_id: str, progress=None) -> str:
        self.gate.check(self.spec)
        if op_id != "calibrate":
            return super().run_operation(op_id, progress)
        self._check_mode()
        self.active = self._register(SP_PROFILE_REGISTER) & 0x0F
        if self.active >= self._profiles():
            raise DriverError(f"{self.spec.name}: invalid active profile {self.active}")
        return super().run_operation(op_id, progress)

    def operation_steps(self, op_id: str) -> list[WriteStep]:
        """Calibration.SaveChanged with manual calibration (Lib.WriteData case 0x50,
        then 0x72): C4 04 00 starts calibrating, the profile's surface byte becomes
        00 and its lift-off byte 0x89, the settings are applied, and Lib.Cal_Tick
        sends C4 04 01 seven seconds later."""
        if op_id != "calibrate":
            raise NotSupported(f"{self.spec.name} has no operation {op_id!r}")
        if not self.image:
            raise DriverError(f"{self.spec.name}: read the mouse before calibrating")
        p = getattr(self, "active", 0)
        steps = [WriteStep("feature", self._control_command(0x04, 0x00, 0x00, 0x00),
                           "start manual calibration")]
        for offset, value in ((SP_SURFACE, 0x00), (SP_LOD, 0x89)):
            at = SP_BASE + p * SP_SIZE + offset
            if self.image[at - SP_BASE] != value:
                steps.append(WriteStep("feature", sp_command(SP_WRITE, at & 0xFF, at >> 8,
                                                             value),
                                       f"profile {p + 1} byte 0x{offset:02x}"))
        return steps + self._apply_steps() + [
            WriteStep("delay", ms=self.calibration_ms - 600),
            WriteStep("feature", self._control_command(0x04, 0x01, 0x00, 0x00),
                      "end manual calibration")]

    # Backups and live status ---------------------------------------------------------
    def backup(self) -> dict:
        image = self._load()
        # A macro edit writes outside the profile image. Keep that storage too,
        # including undecoded and currently unbound records, before writing.
        # The vendor's setMacro address expression also
        # overlaps the last two records with the following profile's area, so
        # preserve the contiguous address range rather than individual slots.
        macro_end = sp_macro_address(self._profiles() - 1, max(self.records.values())) + \
            SP_MACRO_RECORD
        return {"family": self.family, "protocol": "spatha", "start": SP_BASE,
                "data": image.hex(),
                "macro_start": SP_MACRO_BASE,
                "macro_data": self._read(SP_MACRO_BASE, macro_end - SP_MACRO_BASE).hex()}

    def restore(self, image: dict) -> None:
        self.gate.check(self.spec)
        data = image.get("data", "")
        data = bytes.fromhex(data) if isinstance(data, str) else bytes(data)
        if image.get("family") != self.family or image.get("start") != SP_BASE or \
                len(data) != SP_IMAGE_END - SP_BASE:
            raise DriverError(f"not a {self.spec.name} backup image")
        macro_data = bytes.fromhex(image.get("macro_data", ""))
        macro_end = sp_macro_address(self._profiles() - 1, max(self.records.values())) + \
            SP_MACRO_RECORD
        if macro_data and (image.get("macro_start") != SP_MACRO_BASE or
                           len(macro_data) != macro_end - SP_MACRO_BASE):
            raise DriverError(f"not a {self.spec.name} macro backup image")
        current = self._load()
        selected = desired = self.active
        macro_steps = []
        if macro_data:
            current_macros = self._read(SP_MACRO_BASE, len(macro_data))
            macro_steps = [WriteStep("feature", sp_command(SP_WRITE, (SP_MACRO_BASE + i) & 0xFF,
                                                           (SP_MACRO_BASE + i) >> 8, value),
                                    f"restore macro byte 0x{SP_MACRO_BASE + i:04x}")
                           for i, value in enumerate(macro_data) if value != current_macros[i]]
        steps = list(macro_steps)
        for profile in range(self._profiles()):
            profile_steps = []
            for i in range(profile * SP_SIZE, (profile + 1) * SP_SIZE):
                if data[i] != current[i]:
                    at = SP_BASE + i
                    profile_steps.append(WriteStep("feature", sp_command(
                        SP_WRITE, at & 0xFF, at >> 8, data[i]), f"restore 0x{at:04x}"))
            if profile_steps or macro_steps:
                if selected != profile:
                    steps += self._profile_steps(profile)
                steps += profile_steps + self._apply_steps()
                selected = profile
        if selected != desired:
            steps += self._profile_steps(desired)
        if steps:
            self.execute(steps)

    def status(self) -> dict:
        self._check_mode()
        out = {"active_profile": self._register(SP_PROFILE_REGISTER) & 0x0F}
        if self.wireless:
            try:
                reply = self._command(self._control_command(0x11),
                                      length=9, poll_ms=50,
                                      accept=lambda r: len(r) >= 5 and r[4] <= 100 and
                                      r[4] % 5 == 0)
                out["battery"] = reply[4]
            except DriverError:
                pass
        return out


PROTOCOLS = {"rog64": Rog64Driver, "spatha": SpathaDriver}
