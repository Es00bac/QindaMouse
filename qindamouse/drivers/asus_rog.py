"""ASUS ROG mice (USB vendor 0b05): two protocols behind one family.

``rog64``   Armoury II's protocol for the Gladius II generation (2017-2019):
            64-byte output reports on the vendor collection (usage page 0xFF01,
            0xFF13 on some wireless links), no report ID. Every request is
            answered by a 64-byte input report that echoes its first two bytes.
            The mouse holds a few profiles; every get and set applies to the
            active one, so other profiles are reached by selecting them first
            (as the vendor tool does when a profile tab is clicked).
``spatha``  the ROG Spatha (2015): feature report 0x0C carries 8-byte commands
            that read or write a byte-addressed memory holding six 256-byte
            profiles at 0x0100-0x06ff; reads come back through feature report
            0x10, and the first byte of a reply is its status (0xB0 = done).

``spec.driver["protocol"]`` picks the protocol; the rest of the spec's driver
data holds the per-model tables (button codes and reply slots, DPI and polling
encodings, lighting areas and effect codes). docs/protocols/asus-rog.md
describes both protocols and where each fact comes from.

Unknown firmware records. A button code (rog64) or record (spatha) that does
not encode an action exactly reads as ``{"kind": "default"}`` and is kept in
``self.unknown[(profile, button_id)]``; plan writes only buttons whose action
changed, and a ``default`` written over such a button puts the read value back.
Lighting the driver cannot express reads as mode ``custom`` and is kept the
same way. Settings QindaMouse does not model (button response, angle snapping,
acceleration, lift-off, sleep timers) are never written.
"""
from __future__ import annotations

import time

from .. import actions as act
from ..diff import diff
from ..driver import Driver, DriverError, NotSupported, WriteStep, register
from ..model import DpiConfig, DpiStage, MouseConfig, ProfileConfig, ZoneState


def _int(value) -> int:
    return int(value, 16) if isinstance(value, str) else int(value)


def _level(percent: int) -> int:
    """Brightness percent as the firmware's 0-4 scale (0, 25, 50, 75, 100 %)."""
    return max(0, min(4, round(percent / 25)))


# Keyboard usages the vendor's key tables offer (Define.KeyTable.KEY_CODE, the same
# 16 x 8 table in every Armoury II mouse module): 0x04-0x65 and the modifiers but
# Right GUI.
ROG_KEY_USAGES = frozenset(range(0x04, 0x66)) | frozenset(range(0xE0, 0xE7))
# Consumer usages the key tables offer, with their rog64 codes (KeyTable.MULTIMEDIA;
# SPATHALib Functions.GetButtonFWKeyCode turns the same codes into these usages).
ROG_MEDIA = {0xE9: 0xF6, 0xEA: 0xF5, 0xE2: 0xF4, 0xCD: 0xF0, 0xB6: 0xF2, 0xB5: 0xF3, 0xB7: 0xF1}


@register
class AsusRogDriver(Driver):
    """Family entry point; ``spec.driver["protocol"]`` selects the implementation."""

    family = "asus-rog"
    features = frozenset({"battery"})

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

    def write(self, old, new, progress=None):
        steps = super().write(old, new, progress)
        for c in diff(old, new):
            if c.kind == "button" and c.new.get("kind") != "default":
                self.unknown.pop((c.profile, c.key), None)
        return steps

    def _profiles(self) -> int:
        return max(1, self.spec.profiles)


# --- rog64 -----------------------------------------------------------------

REPORT_LEN = 64
GET, PROFILE, SET = 0x12, 0x50, 0x51
GET_DEVICE, GET_EFFECT, GET_PERFORMANCE, GET_KEYS = 0x00, 0x03, 0x04, 0x05
PROFILE_SELECT, PROFILE_SAVE = 0x02, 0x03
SET_KEY, SET_EFFECT, SET_PERFORMANCE = 0x21, 0x28, 0x31
# Never sent (docs/protocols/asus-rog.md): 51 00 enters the bootloader,
# 50 00 / 50 01 restore factory profiles, 51 35 calibrates the sensor.


def rog_packet(*head: int, payload: bytes = b"") -> bytes:
    return (bytes(head).ljust(4, b"\x00") + payload).ljust(REPORT_LEN, b"\x00")


class Rog64Driver(AsusRogDriver):
    timeout_ms = 3000          # the vendor waits 3 s for every reply (TIME_OUT)
    resend_ms = 250            # wireless links drop requests; the vendor resends

    def __init__(self, spec, transport, gate=None, node=None):
        super().__init__(spec, transport, gate, node)
        d = spec.driver
        self.report_id = int(d.get("report_id", 0))
        self.codes = {name: _int(v) for name, v in d.get("codes", {}).items()}
        self.notices = bool(d.get("battery_notices"))
        self.dpi = d.get("dpi", {})
        self.polling = d.get("polling", {})
        self.light = d.get("lighting", {})
        self.effects = {mode: _int(v) for mode, v in self.light.get("effects", {}).items()}
        # Wave speed bytes for slow, normal, fast (each Lighting page's radio buttons).
        self.wave_speeds = dict(zip((_int(v) for v in self.light.get("wave_speeds", ())),
                                    (0, 50, 100)))
        self.button_ids = {b.id: b for b in spec.buttons}
        self.effect_tail: dict[int, bytes] = {}     # profile -> effect info bytes 0x13-0x16
        self.zone_effects: dict[tuple[int, str], int] = {}   # effect codes as read/written

    # Transport ---------------------------------------------------------------
    def _frame(self, packet: bytes) -> bytes:
        return bytes([self.report_id]) + packet

    def _request(self, packet: bytes, page: int | None = None) -> bytes:
        """Send one request; return the input report that answers it."""
        t = self.transport
        t.drain()
        t.write(self._frame(packet))
        start = time.monotonic()
        last_send = start
        while True:
            now = time.monotonic()
            left = self.timeout_ms / 1000 - (now - start)
            if left <= 0:
                raise DriverError(f"{self.spec.name}: no answer to "
                                  f"{packet[0]:02x} {packet[1]:02x}")
            reply = t.read(REPORT_LEN + 1, max(1, min(50, int(left * 1000))))
            if self.report_id and reply[:1] == bytes([self.report_id]):
                reply = reply[1:]
            if len(reply) >= 8 and reply[0] == packet[0] and reply[1] == packet[1] \
                    and (page is None or reply[2] == page) \
                    and not (self.notices and reply[:3] == bytes((GET, GET_DEVICE, 0x04))):
                return reply   # wireless models send 12 00 04 xx as a battery warning
            if packet[0] == GET and time.monotonic() - last_send > self.resend_ms / 1000:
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
        dpi = polling = None
        if self.dpi or self.polling:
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
        if dpi is not None and len(dpi.stages) > 1:
            for button_id, action in buttons.items():   # DPI shift holds preset 2
                if action.get("kind") == "dpi" and action.get("op") == "shift":
                    buttons[button_id] = dict(action, dpi=dpi.stages[1].x)
        lighting = {}
        if self.spec.zones:
            effect = self._request(rog_packet(GET, GET_EFFECT))
            self.effect_tail[profile] = bytes(effect[0x13:0x17])
            for zone in self.spec.zones:
                area = int(self.light["zones"][zone.id])
                raw = bytes(effect[4 + 5 * area:9 + 5 * area])
                self.zone_effects[(profile, zone.id)] = raw[0]
                state = self._decode_zone(raw, effect[0x16])
                if state is None:
                    self.unknown_zones[(profile, zone.id)] = raw
                    state = ZoneState("custom", (raw[2], raw[3], raw[4]), raw[1] * 25, 50)
                lighting[zone.id] = state
        return ProfileConfig(buttons, dpi, polling, lighting)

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

    # Lighting -------------------------------------------------------------------
    def _decode_zone(self, raw: bytes, speed: int) -> ZoneState | None:
        effect, brightness = raw[0], raw[1]
        mode = next((m for m, code in self.effects.items() if code == effect), None)
        if mode is None or brightness > 4:
            return None
        if mode == "steady" and brightness == 0:
            mode = "off"
        return ZoneState(mode, (raw[2], raw[3], raw[4]), brightness * 25,
                         self.wave_speeds.get(speed, 50) if mode == "wave" else 50)

    def _zone_packet(self, profile: int, area: int, state: ZoneState) -> bytes:
        mode = "steady" if state.mode == "off" else state.mode
        if mode not in self.effects:
            raise NotSupported(f"{self.spec.name} has no {state.mode!r} lighting")
        brightness = 0 if state.mode == "off" else _level(state.brightness)
        tail = b""
        if self.light.get("tail"):
            direction = self.effect_tail.get(profile, b"\x00" * 4)[1]
            speed = 0
            if mode == "wave" and self.wave_speeds:
                speed = min(self.wave_speeds,
                            key=lambda raw: abs(self.wave_speeds[raw] - state.speed))
            tail = bytes((direction if mode == "wave" else 0, 0, speed))
        return rog_packet(SET, SET_EFFECT, area, payload=bytes((self.effects[mode], brightness,
                                                                 *state.color)) + tail)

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
        for z in changed:
            if new[z.id].mode == "custom":
                raise NotSupported(f"{self.spec.name}: {z.label} uses an effect QindaMouse "
                                   "cannot write; pick another effect")
        group = {_int(code) for code in self.light.get("group", ())}
        every = int(self.light["all_area"])
        where = f"profile {profile + 1}"

        def effect(state: ZoneState) -> int:
            mode = "steady" if state.mode == "off" else state.mode
            if mode not in self.effects:
                raise NotSupported(f"{self.spec.name} has no {state.mode!r} lighting")
            return self.effects[mode]

        first = new[self.spec.zones[0].id]
        whole = [new[z.id].mode for z in self.spec.zones if effect(new[z.id]) in group]
        if whole:
            if any(new[z.id] != first for z in self.spec.zones):
                raise NotSupported(f"{self.spec.name}: {whole[0]} lights every zone together; "
                                   "set them all the same")
            return [(self._zone_packet(profile, every, first),
                     f"{where} lighting: {first.mode} on every zone")]
        packets = []
        if any(self.zone_effects.get((profile, z.id)) in group for z in self.spec.zones):
            packets.append((rog_packet(SET, SET_EFFECT, every, payload=bytes(
                (self.effects["steady"], 0, *first.color))),
                f"{where} lighting: every zone dark before leaving the whole-mouse effect"))
            changed = list(self.spec.zones)
        return packets + [(self._zone_packet(profile, int(self.light["zones"][z.id]), new[z.id]),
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
        per_profile: dict[int, list[tuple[bytes, str]]] = {}
        for c in diff(old, new):
            if c.kind == "macro":
                raise NotSupported(f"{self.spec.name} macros run in the vendor software; the "
                                   "mouse cannot store them")
            if c.kind in ("active-profile", "zone"):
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
            light = self._light_packets(index, a.lighting, b.lighting)
            if light:
                per_profile.setdefault(index, []).extend(light)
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
            try:
                self._request(step.data[1:])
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
                if mode in self.effects:
                    self.zone_effects[(index, zone_id)] = self.effects[mode]
        return steps

    def status(self) -> dict:
        info = self.device_info()
        return {"active_profile": info["active_profile"], "dpi_stage": info["dpi_stage"]}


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
SP_POLL_WIRED, SP_DPI_STAGE, SP_DPI, SP_LOGO, SP_KEYS, SP_POLL_WIRELESS = \
    0x00, 0x03, 0x04, 0x5D, 0x83, 0xCC
SP_ZONE_LEN = 38                        # effect, brightness, 36 colour bytes
SP_WIRED_RATES = {0x08: 125, 0x04: 250, 0x02: 500, 0x01: 1000, 0x10: 1500, 0x00: 2000}
SP_WIRELESS_RATES = {0x08: 125, 0x04: 250, 0x02: 500, 0x01: 1000}
SP_EFFECTS = {"steady": 0x01, "breathing": 0x0A, "cycle": 0x05, "reactive": 0x0C}
SP_NIBBLES = (0, 3, 7, 10, 14)          # brightness 0-4 as stored (level x 3.5)
SP_MOUSE = {"left": 0x01, "right": 0x02, "middle": 0x04, "back": 0x08, "forward": 0x10}
# Keys Functions.GetButtonFWKeyCode stores in a keyboard record (modifiers as bits).
SP_KEY_USAGES = frozenset(range(0x04, 0x66)) | {0x67}
SP_MEDIA = {0xCD, 0xB7, 0xB6, 0xB5, 0xE2, 0xEA, 0xE9}
# The vendor's colour-cycle palette (Spatha.Lighting.ColorCycleDefaultSetting).
SP_CYCLE = bytes.fromhex("ff0000ff009fe100ff4c00ff0022ff00caff00ffc500ff2f3dff00dbff00"
                         "ffaa00ff0600")


def sp_command(*body: int) -> bytes:
    return bytes((SP_CMD, *body)).ljust(SP_CMD_LEN, b"\x00")


def sp_level(nibble: int) -> int:
    """A stored brightness nibble as 0-4, the way GetbyteLightingInfo rounds it."""
    return 0 if nibble == 0 else 1 if nibble <= 4 else 2 if nibble <= 7 else \
        3 if nibble <= 11 else 4


class SpathaDriver(AsusRogDriver):
    attempts = 10
    poll_ms = 30               # SPATHALib waits 30 ms between a command and its status

    def __init__(self, spec, transport, gate=None, node=None):
        super().__init__(spec, transport, gate, node)
        self.wireless = spec.driver.get("connection") == "wireless"
        self.records = {b.id: int(b.driver["record"]) for b in spec.buttons}
        self.image = b""

    # Transport ---------------------------------------------------------------
    def _check_mode(self) -> None:
        if self.node is not None and self.node.release == SP_BOOTLOADER_RELEASE:
            raise NotSupported(f"{self.spec.name} is in its bootloader (firmware update mode); "
                               "QindaMouse does not talk to it")

    def _command(self, packet: bytes, reply_id: int = SP_CMD, length: int = SP_CMD_LEN,
                 accept=lambda r: True) -> bytes:
        """Send a command and poll its status report until it reads done."""
        t = self.transport
        for _ in range(self.attempts):
            t.send_feature(packet)
            t.sleep(self.poll_ms)
            reply = t.get_feature(reply_id, length)
            if reply[:1] == bytes([SP_DONE]) and accept(reply):
                return reply
        raise DriverError(f"{self.spec.name}: command {packet[1]:02x} {packet[2]:02x} "
                          f"{packet[3]:02x} was not completed")

    def _register(self, address: int) -> int:
        reply = self._command(sp_command(SP_REGISTER, address & 0xFF, address >> 8),
                              accept=lambda r: r[1] == 0xC0 and r[2] == address & 0xFF)
        return reply[4]

    def _read(self, address: int, length: int) -> bytes:
        data = bytearray()
        while len(data) < length:
            at = address + len(data)
            reply = self._command(sp_command(SP_READ, at & 0xFF, at >> 8), SP_DATA, SP_DATA_LEN,
                                  accept=lambda r, a=at: r[1] == a & 0xFF and r[2] == a >> 8)
            data += reply[4:4 + SP_CHUNK]
        return bytes(data[:length])

    def _session(self, mode: int, flag: int) -> None:
        """C4 14: 02 00 before the vendor loads profiles, 01 01 after (no status)."""
        self.transport.send_feature(sp_command(SP_CONTROL, 0x14, 0x00, mode, flag))
        self.transport.sleep(300)

    def _load(self) -> bytes:
        """The vendor's load (Lib.LoadDataProgress): session, 77 reads, session end,
        then the profile register (LoadProfileNum)."""
        self._check_mode()
        self._session(0x02, 0x00)
        try:
            image = self._read(SP_BASE, SP_IMAGE_END - SP_BASE)
        finally:
            self._session(0x01, 0x01)
        self.active = self._register(SP_PROFILE_REGISTER) & 0x0F
        self.image = image
        return image

    # Reading -------------------------------------------------------------------
    def read(self) -> MouseConfig:
        image = self._load()
        self.unknown.clear()
        self.unknown_zones.clear()
        profiles = [self._decode_profile(p, image[p * SP_SIZE:(p + 1) * SP_SIZE])
                    for p in range(self._profiles())]
        active = self.active if self.active < len(profiles) else 0
        return MouseConfig(profiles, active, {}, {})

    def _decode_profile(self, profile: int, block: bytes) -> ProfileConfig:
        buttons = {}
        for b in self.spec.buttons:
            at = SP_KEYS + 5 * self.records[b.id]
            record = block[at:at + 5]
            action = self._decode_record(record)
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
            raw = block[SP_LOGO:SP_LOGO + SP_ZONE_LEN]
            lighting[zone.id] = self._decode_zone(profile, zone.id, raw)
        return ProfileConfig(buttons, dpi, polling, lighting)

    @staticmethod
    def _decode_record(record: bytes) -> dict | None:
        kind, a, b = record[0], record[1], record[2]
        candidate = None
        if kind == 0x01:
            name = next((n for n, m in SP_MOUSE.items() if m == a), None)
            candidate = name and act.make("mouse", button=name)
        elif kind == 0x02:
            if b:
                candidate = act.make("key", usage=b, mods=a)
            elif a:
                low = (a & -a).bit_length() - 1
                candidate = act.make("key", usage=0xE0 + low, mods=a & ~(1 << low))
        elif kind == 0x03:
            candidate = act.make("consumer", usage=a)
        elif kind == 0x04:
            candidate = act.make("double-click")
        elif kind == 0x0B:
            candidate = act.make("dpi", op="cycle")
        elif kind == 0x00:
            candidate = act.make("scroll", dir="down" if a else "up")
        elif kind in (0x07, 0x08):
            candidate = act.make("scroll", dir="left" if kind == 0x07 else "right")
        elif kind == 0xFF:
            candidate = act.make("disabled")
        if not candidate:
            return None
        try:
            return candidate if SpathaDriver._encode_record(candidate) == bytes(record) else None
        except DriverError:
            return None

    @staticmethod
    def _encode_record(action: dict) -> bytes:
        """The 5-byte record the vendor writes for ``action`` (Functions.
        GetButtonFWKeyCode, applied by Lib.WriteData command 0x43)."""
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
        if record is None:
            raise NotSupported(f"Spatha buttons cannot do {act.describe(action)}")
        return bytes(record).ljust(5, b"\x00")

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
        return ZoneState(mode, (raw[2], raw[3], raw[4]), percent, 50)

    def _encode_zone(self, state: ZoneState, raw: bytes) -> bytes:
        block = bytearray(raw)
        mode = "steady" if state.mode == "off" else state.mode
        if mode not in SP_EFFECTS:
            raise NotSupported(f"{self.spec.name} cannot write {state.mode!r} lighting")
        nibble = 0 if state.mode == "off" else SP_NIBBLES[_level(state.brightness)]
        block[0] = SP_EFFECTS[mode]
        block[1] = (block[1] & 0x0F) | nibble << 4 if self.wireless else \
            (block[1] & 0xF0) | nibble
        if mode == "cycle":
            if raw[0] != SP_EFFECTS["cycle"]:
                block[2:38] = SP_CYCLE
        elif mode == "breathing":
            block[2:8] = bytes(state.color) * 2       # one colour: both breathing colours
        else:
            block[2:5] = bytes(state.color)
        return bytes(block)

    # Planning --------------------------------------------------------------------
    def _profile_bytes(self, profile: int, old_block: bytes, changes) -> bytearray:
        block = bytearray(old_block)
        for c in changes:
            if c.kind == "button":
                at = SP_KEYS + 5 * self.records[c.key]
                action = act.normalize(c.new)
                if action["kind"] == "default":
                    record = self.unknown.get((profile, c.key)) or \
                        self._encode_record(self.spec.button(c.key).default)
                else:
                    record = self._encode_record(action)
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
                    raise NotSupported(f"{self.spec.name}: the logo uses an effect QindaMouse "
                                       "cannot write; pick another effect")
                block[SP_LOGO:SP_LOGO + SP_ZONE_LEN] = self._encode_zone(
                    c.new, bytes(block[SP_LOGO:SP_LOGO + SP_ZONE_LEN]))
        return block

    def plan(self, old: MouseConfig, new: MouseConfig) -> list[WriteStep]:
        if not self.image:
            raise DriverError(f"{self.spec.name}: read the mouse before planning a write")
        changes = diff(old, new)
        steps: list[WriteStep] = []
        for profile in range(self._profiles()):
            mine = [c for c in changes if c.profile == profile]
            if not mine:
                continue
            start = profile * SP_SIZE
            before = self.image[start:start + SP_SIZE]
            after = self._profile_bytes(profile, before, mine)
            for offset in range(SP_SIZE):
                if after[offset] != before[offset]:
                    at = SP_BASE + start + offset
                    steps.append(WriteStep("feature", sp_command(SP_WRITE, at & 0xFF, at >> 8,
                                                                 after[offset]),
                                           f"profile {profile + 1} byte 0x{offset:02x}"))
        for c in changes:
            if c.kind == "macro":
                raise NotSupported(f"{self.spec.name} macros are not decoded yet")
        if steps:
            steps += self._apply_steps()
        if old.active_profile != new.active_profile:
            p = new.active_profile
            steps += [WriteStep("feature", sp_command(SP_WRITE, SP_PROFILE_REGISTER & 0xFF,
                                                      SP_PROFILE_REGISTER >> 8,
                                                      SP_PROFILES << 4 | p),
                                f"profile register: profile {p + 1}"),
                      WriteStep("feature", sp_command(SP_CONTROL, 0x07, p),
                                f"select profile {p + 1}"),
                      WriteStep("delay", ms=50)]
        return steps

    @staticmethod
    def _apply_steps() -> list[WriteStep]:
        """ENSPATHASetting: C4 00 twice, 300 ms apart (no status)."""
        return [WriteStep("feature", sp_command(SP_CONTROL), "apply settings"),
                WriteStep("delay", ms=300),
                WriteStep("feature", sp_command(SP_CONTROL), "apply settings"),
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
                    self._command(step.data)
                except DriverError as exc:
                    raise DriverError(f"{exc}. Bytes written before it are stored but not "
                                      "applied; read the mouse again before retrying."
                                      ) from None
                at = step.data[2] | step.data[3] << 8
                if SP_BASE <= at < SP_IMAGE_END:
                    image[at - SP_BASE] = step.data[4]
            else:
                self._send(step)
        self.image = bytes(image)

    # Backups and live status ---------------------------------------------------------
    def backup(self) -> dict:
        return {"family": self.family, "protocol": "spatha", "start": SP_BASE,
                "data": self._load().hex()}

    def restore(self, image: dict) -> None:
        self.gate.check(self.spec)
        data = image.get("data", "")
        data = bytes.fromhex(data) if isinstance(data, str) else bytes(data)
        if image.get("family") != self.family or image.get("start") != SP_BASE or \
                len(data) != SP_IMAGE_END - SP_BASE:
            raise DriverError(f"not a {self.spec.name} backup image")
        current = self._load()
        steps = [WriteStep("feature", sp_command(SP_WRITE, (SP_BASE + i) & 0xFF,
                                                 (SP_BASE + i) >> 8, data[i]),
                           f"restore 0x{SP_BASE + i:04x}")
                 for i in range(len(data)) if data[i] != current[i]]
        if steps:
            self.execute(steps + self._apply_steps())

    def status(self) -> dict:
        self._check_mode()
        out = {"active_profile": self._register(SP_PROFILE_REGISTER) & 0x0F}
        if self.wireless:
            try:
                reply = self._command(sp_command(SP_CONTROL, 0x11),
                                      accept=lambda r: r[4] <= 100 and r[4] % 5 == 0)
                out["battery"] = reply[4]
            except DriverError:
                pass
        return out


PROTOCOLS = {"rog64": Rog64Driver, "spatha": SpathaDriver}
