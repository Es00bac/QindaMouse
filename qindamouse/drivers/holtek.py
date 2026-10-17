"""Holtek Venus MMO host readers and static record codecs.

Vendor setting wrappers establish profile, polling, DPI, lighting and wheel
writes without requiring hardware or native execution. Complete button Apply
and macro upload remain unresolved; the latter has an uninitialized final byte. See docs/protocols/holtek.md for the evidence and gaps.
"""
from __future__ import annotations

import holtek_protocol as hp

from .. import actions as act
from ..diff import diff
from ..driver import Driver, DriverError, NotSupported, WriteStep, register
from ..model import DpiConfig, DpiStage, Macro, MacroEvent, MouseConfig, ProfileConfig, ZoneState

SESSION_BEGIN = bytes.fromhex("02f500").ljust(16, b"\x00")
SESSION_END = bytes.fromhex("02f501").ljust(16, b"\x00")
SESSION_MS = 100               # hid.exe 0x410420
PROFILES = len(hp.PROFILE_BASE_ADDRS)
RID_LONG, RID_MACRO = 0x03, 0x04
LONG_LEN, MACRO_REPORT_LEN = 64, 0x400   # hid.exe 0x40f800 / 0x412ed5

# Settings bytes (docs/protocols/holtek.md, "Address map").
ADDR_ACTIVE = 0x002C           # [profile, 0]: hid.exe reads 0x40eef0, writes 0x410140 + F1 02 01
ADDR_LED_CLEAR = 0x0446        # hid.exe writes [00 00] here before the LED records (0x40fe30)
ADDR_WHEEL = 0x0020            # hid.exe 0x410070 writes five [wheel lines, 0] pairs here (Apply)
STAGES = 5                     # DPI entries the vendor reads and writes per profile
MACRO_BASE, MACRO_SIZE, MACRO_SLOTS = 0x0478, 200, 15   # hid.exe 0x412b50; ldcfg MACRO_LIST 0-14
MACRO_READ_SLOTS = 20          # hid.exe 0x412830 traversal; only 15 binding slots
MACRO_EVENTS = 63              # conservative serializer capacity, not a recorder boundary guarantee
MACRO_CHUNK = 50               # hid.exe 0x411f00 reads a slot as 4 x 50 bytes

# Button records [type, b1, b2, b3] (hid.exe function table 0x47d470).
MOUSE = {"left": 0x81, "right": 0x82, "middle": 0x83, "back": 0x84, "forward": 0x85}
DPI_OPS = {"cycle": 0x88, "down": 0x89, "up": 0x8A}
SCROLL = {"up": 0x8B, "down": 0x8C}
PROFILE_OPS = {"cycle": 0x8D, "up": 0x94, "down": 0x95}
POLLING_STEPS = {"up": 0x97, "down": 0x98}
CONSUMER, KEY_COMBO, KEY, MACRO, FIRE = 0x8E, 0x8F, 0x90, 0x91, 0x99
LIGHTING_CYCLE = bytes((0x9B, 0x04, 0x00, 0x00))
MEDIA = (0xCD, 0xB7, 0xB6, 0xB5, 0xE9, 0xEA, 0xE2)     # the table's 8e 01 lo hi records
# Browser functions: the function table's ui 0x1f-0x25 rows, [8e 01 ff N]. The
# order is the ADVANCED menu's (images/<locale>/strings/general.ini items 7-13,
# identical in the French/German/Spanish/Italian files); the sibling Redragon
# Holtek tool documents the same bytes for the same seven functions.
BROWSER = {"home": 0x1F, "back": 0x20, "forward": 0x21, "stop": 0x22,
           "refresh": 0x23, "search": 0x24, "favorites": 0x25}
BROWSER_CODES = {code: op for op, code in BROWSER.items()}
FIRE_TARGETS = {"left": 0x81, "right": 0x82, "middle": 0x84}   # hid.exe 0x412f10
MACRO_HOLD, MACRO_TOGGLE = 0x80, 0x40                    # LoopType 1 and 3 (0x412f10)

# DPI: ldcfg.exe offers indices 1-106 (0x4176ae labels); hid.exe stores
# (raw, range) per stage, raw from this table (0x47e4c8).
DPI_RAW = (4, 6, 9, 11, 13, 15, 18, 20, 22, 24, 27, 29, 31, 33, 36, 38, 40, 43, 45, 47, 49,
           52, 54, 56, 58, 61, 63, 65, 67, 70, 72, 74, 77, 79, 81, 83, 86, 88, 90, 92, 95,
           97, 99, 102, 104, 106, 108, 111, 113, 115, 117, 120, 122, 124, 127, 129, 131,
           133, 135, 138, 140)

# Lighting: ldcfg.exe's six effect buttons (0x40e030) and the (m1, m2) bytes
# hid.exe 0x40fe30 writes for them; LedState brightness steps and BreathState
# speed steps (0x40e030, 0x40f2e0).
LED_MODES = {"breathing": (2, 1), "steady": (1, 1), "off": (0, 0)}
LED_NAMES = {codes: name for name, codes in LED_MODES.items()}
ANIMATED = ("breathing",)
BRIGHTNESS = (0, 33, 67, 100)                # LedState 0 off, 1 low, 2 medium, 3 high
SPEEDS = ((8, 0), (5, 50), (2, 100))         # BreathState slow, medium, fast


def dpi_of_index(index: int) -> int:
    """The DPI ldcfg.exe shows for a slider index (0x4176ae)."""
    if index <= 61:
        return (index + 1) * 100
    if index <= 92:
        return (index - 30) * 200
    return 16400 if index == 106 else (index - 51) * 300


DPI_VALUES = {dpi_of_index(i): i for i in range(1, 107)}


def encode_stage(dpi: int) -> tuple[int, int]:
    """(raw, range) for a DPI value, as hid.exe 0x40fb00 encodes its index."""
    if dpi not in DPI_VALUES:
        raise NotSupported("the DPI value is outside the nonuniform vendor ladder")
    index = DPI_VALUES[dpi]
    if index < 0x3E:
        return DPI_RAW[index - 1], 0
    if index < 0x5D:
        return DPI_RAW[index - 32], 1
    return DPI_RAW[index - 53], 4


def decode_stage(raw: int, flag: int) -> int | None:
    """The DPI of a stored (raw, range) pair as hid.exe 0x40f800 reads it, or None."""
    if raw not in DPI_RAW or flag not in (0, 1, 4):
        return None
    k = DPI_RAW.index(raw)
    if flag == 4:
        index = 0x47 if raw == 0x5C else k + 53
    else:
        index = k + 32 if flag == 1 else k + 1
    return dpi_of_index(index) if 1 <= index <= 106 else None


def nearest_dpi(dpi: int) -> int:
    return min(DPI_VALUES, key=lambda value: (abs(value - dpi), value))


def _f3(address: int, data: bytes) -> bytes:
    """One short F3 write [02 F3 lo hi len 00 00 00 data], 16 bytes."""
    packet = bytearray(16)
    packet[0:5] = (hp.RID_SHORT, hp.CMD_WRITE_DATA, address & 0xFF, address >> 8 & 0xFF, len(data))
    packet[8:8 + len(data)] = data
    return bytes(packet)


def _record_address(profile: int, index: int) -> int:
    return hp.ADDR_BUTTONS_PROFILE[profile] + 2 + 4 * index


def active_profile_reports(profile: int, commit: bool = True) -> list[bytes]:
    """Isolated hid.exe 0x410140 output; not a complete session transaction."""
    if type(profile) is not int or not 0 <= profile < PROFILES:
        raise NotSupported("the Venus MMO has profiles 1-5")
    reports = [_f3(ADDR_ACTIVE, bytes((profile, 0)))]
    if commit:
        reports.append(bytes.fromhex("02f10201").ljust(16, b"\x00"))
    return reports


def _interval(ms: int) -> int:
    if ms % 10 or not 10 <= ms <= 250:
        raise NotSupported("the Venus MMO stores repeat intervals of 10-250 ms in 10 ms steps")
    return ms // 10


def encode_action(action: dict) -> bytes:
    """The four-byte record hid.exe writes for an action (0x412f10, table 0x47d470)."""
    action = act.normalize(action)
    kind = action["kind"]
    if kind == "disabled":
        return bytes(4)
    if kind == "mouse":
        return bytes((MOUSE[action["button"]], 0, 0, 0))
    if kind == "key":
        if action["mods"] & ~0x0F:
            raise NotSupported("Venus MMO key records take left Ctrl, Shift, Alt and Win only")
        if action["mods"]:
            return bytes((KEY_COMBO, action["mods"], action["usage"], 0))
        return bytes((KEY, 0, action["usage"], 0))
    if kind == "consumer":
        if action["usage"] not in MEDIA:
            raise NotSupported(f"the Venus MMO has no record for media key 0x{action['usage']:x}")
        return bytes((CONSUMER, 0x01, action["usage"] & 0xFF, action["usage"] >> 8))
    if kind == "browser":
        return bytes((CONSUMER, 0x01, 0xFF, BROWSER[action["op"]]))
    if kind == "macro":
        slot, mode, count = action["slot"], action["mode"], action["count"]
        if not 0 <= slot < MACRO_SLOTS:
            raise NotSupported(f"Venus MMO macros are 1-{MACRO_SLOTS}")
        if mode == "toggle":
            return bytes((MACRO, slot | MACRO_TOGGLE, 0xFF, 0xFF))
        return bytes((MACRO, slot | (MACRO_HOLD if mode == "hold" else 0),
                      1 if mode == "once" else count, 0))
    if kind == "fire":                      # the left button, repeated
        return bytes((FIRE, FIRE_TARGETS["left"], action["count"], _interval(action["interval_ms"])))
    if kind == "repeat":
        target = FIRE_TARGETS.get(action["button"])
        if action["button"] == "key":
            target = action["usage"]
            if target in (0, *FIRE_TARGETS.values()):
                raise NotSupported(f"the Venus MMO cannot repeat key 0x{target:02x}")
        if target is None:
            raise NotSupported(f"the Venus MMO repeats left, right, middle or a key, "
                               f"not {action['button']}")
        return bytes((FIRE, target, action["count"], _interval(action["interval_ms"])))
    if kind == "dpi" and action["op"] in DPI_OPS:
        return bytes((DPI_OPS[action["op"]], 0, 0, 0))
    if kind == "profile" and action["op"] in PROFILE_OPS:
        return bytes((PROFILE_OPS[action["op"]], 0, 0, 0))
    if kind == "scroll" and action["dir"] in SCROLL:
        return bytes((SCROLL[action["dir"]], 0, 0, 0))
    if kind == "polling-step":
        return bytes((POLLING_STEPS[action["op"]], 0, 0, 0))
    if kind == "lighting-cycle":
        return LIGHTING_CYCLE
    raise NotSupported(f"Venus MMO buttons cannot do {act.describe(action)}")


def _decode(record: bytes) -> dict | None:
    kind, b1, b2, b3 = record
    if record == bytes(4):
        return act.make("disabled")
    for table, make in ((MOUSE, lambda v: act.make("mouse", button=v)),
                        (DPI_OPS, lambda v: act.make("dpi", op=v)),
                        (SCROLL, lambda v: act.make("scroll", dir=v)),
                        (PROFILE_OPS, lambda v: act.make("profile", op=v)),
                        (POLLING_STEPS, lambda v: act.make("polling-step", op=v))):
        name = next((n for n, code in table.items() if code == kind), None)
        if name is not None:
            return make(name)
    if kind == KEY:
        return act.make("key", usage=b2)
    if kind == KEY_COMBO:
        return act.make("key", usage=b2, mods=b1)
    if kind == CONSUMER and b1 == 0x01:
        if b2 == 0xFF and b3 in BROWSER_CODES:
            return act.make("browser", op=BROWSER_CODES[b3])
        return act.make("consumer", usage=b2 | b3 << 8)
    if kind == MACRO:
        slot = b1 & 0x3F
        if b1 & MACRO_TOGGLE:
            return act.make("macro", slot=slot, mode="toggle")
        count = b2 | b3 << 8
        if not 1 <= count <= 255:
            return None
        if b1 & MACRO_HOLD:
            return act.make("macro", slot=slot, mode="hold", count=count)
        return act.make("macro", slot=slot, mode="once" if count == 1 else "count", count=count)
    if kind == FIRE and b3:
        if b1 == FIRE_TARGETS["left"]:
            return act.make("fire", interval_ms=b3 * 10, count=b2)
        button = next((n for n, code in FIRE_TARGETS.items() if code == b1), "key")
        return act.make("repeat", button=button, usage=b1 if button == "key" else 0x04,
                        interval_ms=b3 * 10, count=b2)
    if record == LIGHTING_CYCLE:
        return act.make("lighting-cycle")
    return None


def decode_record(record: bytes) -> dict | None:
    """The action a button record encodes, or None unless it is exactly what
    hid.exe would write for that action."""
    if len(record) != 4:
        return None
    try:
        action = _decode(bytes(record))
        return action if action is not None and encode_action(action) == bytes(record) else None
    except (act.ActionError, DriverError):
        return None


def encode_macro(macro: Macro) -> bytes:
    """A slot image: three-byte events (ldcfg.exe 0x424a30, 0x428790), zero padded.

    Key ``[84|04, usage, 00]`` (down|up), mouse ``[81|01, mask, 00]``, delay
    ``[06, units lo, units hi]`` in 10 ms units after the event before it."""
    events: list[bytes] = []

    def pause(ms: int) -> None:
        if not 0 <= ms <= 65535:
            raise NotSupported("Venus MMO macro delays are 0-65535 ms")
        units = ms // 10
        if units:
            events.append(bytes((0x06, units & 0xFF, units >> 8)))

    for e in macro.events:
        if e.kind == "key" and 0 < e.code <= 0xFF:
            events.append(bytes((0x84 if e.down else 0x04, e.code, 0)))
        elif e.kind == "mouse" and e.code in (0x01, 0x02, 0x04):
            events.append(bytes((0x81 if e.down else 0x01, e.code, 0)))
        elif e.kind != "delay":
            raise NotSupported(f"Venus MMO macros hold keys, left/right/middle clicks and "
                               f"delays, not {e.kind} 0x{e.code:x}")
        pause(e.delay_ms)
    if not events or len(events) > MACRO_EVENTS:
        raise DriverError(f"a Venus MMO macro holds 1-{MACRO_EVENTS} events, delays included")
    return b"".join(events).ljust(MACRO_SIZE, b"\x00")


def decode_macro(raw: bytes) -> Macro | None:
    """The events of a slot image up to its terminator; None for an empty slot."""
    events: list[MacroEvent] = []
    for at in range(0, min(len(raw), MACRO_EVENTS * 3), 3):
        status, b1, b2 = raw[at:at + 3]
        if (status, b1, b2) in ((0, 0, 0), (0xFF, 0xFF, 0xFF), (0xFF, 0xFF, 0)):
            break
        if status & 0x7F == 0x06:
            ms = (b1 | b2 << 8) * 10
            if events and events[-1].kind != "delay" and not events[-1].delay_ms:
                events[-1].delay_ms = ms
            else:
                events.append(MacroEvent("delay", delay_ms=ms))
        elif status & 0x7F == 0x04 and not b2:
            events.append(MacroEvent("key", b1, bool(status & 0x80)))
        elif status & 0x7F == 0x01 and b1 in (0x01, 0x02, 0x04) and not b2:
            events.append(MacroEvent("mouse", b1, bool(status & 0x80)))
        else:
            break                         # an event the vendor editor never writes
    return Macro("", events) if events else None


class _Memory:
    """F2 reads: report 2 for up to 8 bytes, report 3 for up to 56 (hid.exe 0x40f800)."""

    def __init__(self, transport):
        self.t = transport

    def read(self, address: int, length: int) -> bytes:
        data = bytearray()
        while len(data) < length:
            at, count = address + len(data), min(8, length - len(data))
            data += self._ask(hp.RID_SHORT, 16, at, count)
        return bytes(data)

    def read_long(self, address: int, length: int) -> bytes:
        return self._ask(RID_LONG, LONG_LEN, address, length)

    def _ask(self, report_id: int, size: int, address: int, count: int) -> bytes:
        request = bytearray(size)
        request[0:5] = (report_id, hp.CMD_READ, address & 0xFF, address >> 8 & 0xFF, count)
        self.t.send_feature(bytes(request))
        self.t.sleep(5)
        response = self.t.get_feature(report_id, size)
        if len(response) < 8 + count:
            raise DriverError(f"Venus MMO: short read at 0x{address:04x}")
        return bytes(response[8:8 + count])

    def session(self, end: bool) -> None:
        """hid.exe's F5 00 / F5 01 around a full read, and its 100 ms after each."""
        self.t.send_feature(SESSION_END if end else SESSION_BEGIN)
        self.t.sleep(SESSION_MS)


@register
class HoltekDriver(Driver):
    family = "holtek"
    unavailable_features = frozenset({
        "buttons", "macros", "reset", "setting:pointer-speed",
        "setting:double-click-speed", "setting:pointer-acceleration",
        "action:disabled", "action:mouse", "action:key", "action:consumer",
        "action:browser", "action:macro", "action:fire", "action:repeat", "action:dpi",
        "action:profile", "action:scroll", "action:polling-step", "action:lighting-cycle",
    })

    def __init__(self, spec, transport, gate=None, node=None):
        super().__init__(spec, transport, gate, node)
        self.unknown: dict[tuple[int, str], bytes] = {}
        self.led_records: dict[int, bytes] = {}       # [R G B m1 level m2 bright] as read
        self.dpi_records: dict[int, bytes] = {}       # stage records, including unknown fields
        self.polling_codes: list[int] | None = None   # raw codes at 0x32 + 2p, as read
        self._index = {b.id: int(b.driver["index"]) for b in spec.buttons}

    # Reading -------------------------------------------------------------------
    # The host reader's traversal (hid.exe 0x40f590 over 0x40efb0) requests
    # hardware records 0-17 and 22-23 only; hardware record 19 is never read.
    UNREAD_RECORDS = frozenset((19,))

    def read(self) -> MouseConfig:
        memory = _Memory(self.transport)
        zone = self.spec.zones[0].id if self.spec.zones else None
        self.unknown.clear()
        self.led_records.clear()
        self.dpi_records.clear()
        memory.session(False)
        try:
            active = self._read_active(memory)
            leds = [memory.read(0x449 + 8 * p, 7) for p in range(PROFILES)]
            first, second = memory.read(hp.ADDR_POLLING, 5), memory.read(hp.ADDR_POLLING + 6, 3)
            dpis = [memory.read_long(base + 2, 0x20) for base in hp.PROFILE_BASE_ADDRS]
            records = [{b.id: (None if self._index[b.id] in self.UNREAD_RECORDS else
                               memory.read(_record_address(p, self._index[b.id]), 4))
                        for b in self.spec.buttons} for p in range(PROFILES)]
            macros = {}
            for slot in range(MACRO_READ_SLOTS):
                address = MACRO_BASE + MACRO_SIZE * slot
                raw = b"".join(memory.read_long(address + MACRO_CHUNK * k, MACRO_CHUNK)
                               for k in range(MACRO_SIZE // MACRO_CHUNK))
                macro = decode_macro(raw)
                if macro is not None and slot < MACRO_SLOTS:
                    macros[slot] = macro
        finally:
            memory.session(True)
        self.polling_codes = [first[0], first[2], first[4], second[0], second[2]]
        profiles = []
        for p in range(PROFILES):
            self.dpi_records[p] = dpis[p]
            buttons = {}
            for b in self.spec.buttons:
                record = records[p][b.id]
                action = decode_record(record) if record is not None else None
                if action is None:
                    if record is not None:
                        self.unknown[(p, b.id)] = record
                    action = {"kind": "default"}
                buttons[b.id] = action
            lighting = {}
            if zone:
                self.led_records[p] = leds[p]
                lighting[zone] = self._decode_light(leds[p])
            settings = self._profile_settings(p, 0)
            profiles.append(ProfileConfig(buttons, self._decode_dpi(dpis[p]),
                                          hp.POLLING_CODE_TO_RATE.get(self.polling_codes[p]),
                                          lighting, settings))
        return MouseConfig(profiles, active, macros, {})

    def _profile_settings(self, profile: int, wheel_lines: int) -> dict:
        """Per-profile settings. The wheel-line count is the byte hid.exe's
        Apply step 0x410070 stores at 0x20+2p (the vendor tool keeps its copy
        in the host-side .pfd and never reads the byte back; a value outside
        the 1-10 lines its UI offers reads as the profile default 1); pointer
        speed, double-click speed and acceleration live in the vendor's
        host-side profile and are applied to Windows (SPI_SETMOUSESPEED
        0x4109d0, SetDoubleClickTime 0x40edd0), so they read back as the spec
        defaults until the host layer applies them."""
        settings = {}
        for setting in self.spec.settings:
            if setting.scope != "profile":
                continue
            if setting.id == "wheel-scroll-lines":
                settings[setting.id] = wheel_lines \
                    if setting.min <= wheel_lines <= setting.max else setting.default
            else:
                settings[setting.id] = setting.default
        return settings

    @staticmethod
    def _read_active(memory: _Memory) -> int:
        """Only the host reader's 0x2c value is established (hid.exe 0x40eef0)."""
        active = memory.read(ADDR_ACTIVE, 1)[0]
        if not 0 <= active < PROFILES:
            raise DriverError("Venus MMO: unknown active-profile value")
        return active

    @staticmethod
    def _decode_dpi(data: bytes) -> DpiConfig:
        """[current, 0] then five entries [enabled, raw, range, 0, 0, 0] (0x40f800)."""
        stages = []
        for s in range(STAGES):
            enabled, raw, flag = data[2 + 6 * s:5 + 6 * s]
            dpi = decode_stage(raw, flag)
            if dpi is None:
                raise DriverError(f"Venus MMO: unsupported DPI encoding {raw:02x}/{flag:02x}")
            stages.append(DpiStage(dpi, enabled=bool(enabled)))
        if not 0 <= data[0] < STAGES:
            raise DriverError("Venus MMO: unknown active DPI stage")
        return DpiConfig(stages, data[0])

    @staticmethod
    def _decode_light(record: bytes) -> ZoneState:
        r, g, b, m1, level, m2, bright = record
        mode = LED_NAMES.get((m1, m2), "custom")
        speed = next((pct for raw, pct in SPEEDS if raw == level), 50)
        if mode == "flash":
            mode = "custom"  # FlashState speed is separate and has not been decoded.
        if bright > 3 or mode in ANIMATED and level not in dict(SPEEDS):
            mode = "custom"
        return ZoneState(mode, (r, g, b), BRIGHTNESS[min(bright, 3)], speed)

    # Planning --------------------------------------------------------------------
    def _button_packets(self, profile: int, button_id: str, action: dict) -> list[bytes]:
        index = self._index[button_id]
        if index == 19:
            raise NotSupported("no vendor writer is established for hardware button record 19")
        if action["kind"] == "default":
            record = self.unknown.get((profile, button_id))
            if record is not None:
                raise NotSupported("opaque button records have no established vendor writer")
            action = act.normalize(self.spec.button(button_id).default)
        return [_f3(_record_address(profile, index), encode_action(action))]

    def _dpi_packets(self, profile: int, old: DpiConfig | None, new: DpiConfig) -> list[bytes]:
        """Changed entries [enabled, raw, range, 0, 0] at base+4+6s (0x40fb00) and
        the current stage [n, 0] at base+2 (0x40fc60)."""
        if len(new.stages) != STAGES:
            raise DriverError(f"the Venus MMO keeps {STAGES} DPI stages per profile")
        if not any(s.enabled for s in new.stages):
            raise DriverError("at least one DPI stage must stay enabled")
        if not 0 <= new.active < STAGES:
            raise DriverError("the current DPI stage is out of range")
        if not new.stages[new.active].enabled:
            raise DriverError("the current DPI stage must stay enabled")
        base = hp.PROFILE_BASE_ADDRS[profile]
        before = old.stages if old is not None and len(old.stages) == STAGES else [None] * STAGES
        packets = []
        if old is None or old.active != new.active:
            packets.append(_f3(base + 2, bytes((new.active, 0))))
        for s, stage in enumerate(new.stages):
            if stage != before[s]:
                if stage.y not in (None, stage.x):
                    raise NotSupported("the Venus MMO stores one DPI value per stage")
                raw, flag = encode_stage(stage.x)
                entry = bytes((int(stage.enabled), raw, flag, 0, 0))
                packets.append(_f3(base + 4 + 6 * s, entry))
        return packets

    def _led_packets(self, profile: int, state: ZoneState) -> list[bytes]:
        """hid.exe 0x40fe30: [R G B m1 level m2] at 0x449+8p, brightness at 0x44f+8p."""
        read = self.led_records.get(profile, bytes(7))
        if state.mode == "flash":
            raise NotSupported("flash uses a separate undecoded FlashState speed path")
        if state.mode == "custom":
            raise NotSupported("opaque lighting records have no established vendor writer")
        elif state.mode in LED_MODES:
            m1, m2 = LED_MODES[state.mode]
        else:
            raise NotSupported(f"the Venus MMO has no {state.mode!r} lighting")
        old = self._decode_light(read)
        if state.mode in ANIMATED or state.mode == "custom":
            level = read[4] if state.mode == old.mode and state.speed == old.speed \
                and read[4] in dict(SPEEDS) else \
                min(SPEEDS, key=lambda item: abs(item[1] - state.speed))[0]
        else:
            level = 0
        bright = read[6] if state.brightness == old.brightness and read[6] < 4 else \
            min(range(4), key=lambda b: abs(BRIGHTNESS[b] - state.brightness))
        return [_f3(0x449 + 8 * profile, bytes((*state.color, m1, level, m2))),
                _f3(0x44F + 8 * profile, bytes((bright,)))]

    def _polling_codes(self, rates: dict[int, int]) -> list[int]:
        """The five codes after ``rates`` (profile: Hz); the others stay as read."""
        if self.polling_codes is None:
            raise DriverError("Venus MMO: read the mouse before changing its polling rate")
        codes = list(self.polling_codes)
        for profile, rate in rates.items():
            if rate not in hp.POLLING_RATES:
                rates_hz = ", ".join(str(hz) for hz in sorted(hp.POLLING_RATES))
                raise NotSupported(f"the Venus MMO polls at {rates_hz} Hz, not {rate}")
            codes[profile] = hp.POLLING_RATES[rate]
        return codes

    def plan(self, old: MouseConfig, new: MouseConfig) -> list[WriteStep]:
        """Vendor's individual setting wrappers (hid.exe 0x410830..0x4109c0).

        Each wrapper writes all five profiles for its setting. This differs
        from complete Apply, which also reallocates macros and rewrites buttons.
        """
        if len(old.profiles) != PROFILES or len(new.profiles) != PROFILES:
            raise DriverError("the Venus MMO has five profiles")
        changes = diff(old, new)
        if not changes:
            return []
        packets = []
        kinds = {c.kind for c in changes}
        if kinds - {"active-profile", "dpi", "polling", "zone", "setting"}:
            raise NotSupported("Holtek button Apply and macro allocation/upload are not implemented")
        for c in changes:
            if c.kind == "zone" and c.key != self.spec.zones[0].id:
                raise NotSupported("unknown Holtek lighting zone")
            if c.kind == "setting" and (c.profile < 0 or c.key != "wheel-scroll-lines"):
                raise NotSupported(f"Holtek {c.key} requires a host pointer-settings implementation")

        def commit(mask):
            packets.append(bytes((2, 0xF1, 2, mask)).ljust(16, b"\0"))

        # 0x410830 -> 0x410230(...,1): two polling blocks and mask08.
        if "polling" in kinds:
            codes = self._polling_codes({c.profile: c.new for c in changes if c.kind == "polling"})
            if any(code not in hp.POLLING_CODE_TO_RATE for code in codes):
                raise NotSupported("cannot rewrite an unknown polling code in the five-profile block")
            pairs = b"".join(bytes((code, 0)) for code in codes)
            packets += [_f3(0x32, pairs[:6]), _f3(0x38, pairs[6:])]
            commit(8)
        # 0x410860 -> 0x410140(...,1); no F5 session in these wrappers.
        if "active-profile" in kinds:
            packets += active_profile_reports(new.active_profile)
        # 0x410890 -> 0x40fb00(stage,1): each changed stage across all profiles.
        dpi_changes = {c.profile: c for c in changes if c.kind == "dpi"}
        for c in dpi_changes.values():
            self._dpi_packets(c.profile, c.old, c.new)  # complete validation before I/O
        for slot in range(STAGES):
            if any(c.old is None or c.old.stages[slot] != c.new.stages[slot]
                   for c in dpi_changes.values()):
                for profile, cfg in enumerate(new.profiles):
                    if cfg.dpi is None or len(cfg.dpi.stages) != STAGES:
                        raise NotSupported("read all five DPI profiles before applying a stage")
                    stage = cfg.dpi.stages[slot]
                    raw, flag = encode_stage(stage.x)
                    packets.append(_f3(hp.PROFILE_BASE_ADDRS[profile] + 4 + 6 * slot,
                                       bytes((int(stage.enabled), raw, flag, 0, 0))))
                commit(2)
        # 0x4108c0 -> 0x40fc60(...,1): current stages plus masks02 and10.
        if any(c.old is None or c.old.active != c.new.active for c in dpi_changes.values()):
            for profile, cfg in enumerate(new.profiles):
                if cfg.dpi is None or not 0 <= cfg.dpi.active < STAGES:
                    raise NotSupported("read all five active DPI stages before applying")
                packets.append(_f3(hp.PROFILE_BASE_ADDRS[profile] + 2,
                                   bytes((cfg.dpi.active, 0))))
            commit(2)
            commit(0x10)
        # 0x410920 -> 0x410070: one long report, ten bytes, no F1.
        if "setting" in kinds:
            pairs = bytearray()
            for cfg in new.profiles:
                lines = cfg.settings.get("wheel-scroll-lines", 1)
                if type(lines) is not int or not 1 <= lines <= 10:
                    raise NotSupported("wheel scroll lines must be 1-10")
                pairs += bytes((lines, 0))
            packets.append(bytes((3, 0xF3, 0x20, 0, 10, 0, 0, 0)) + bytes(pairs) + bytes(46))
        # 0x410940 -> 0x40fe30: clear then all five LED records and mask04.
        if "zone" in kinds:
            packets.append(_f3(ADDR_LED_CLEAR, bytes(2)))
            for profile, cfg in enumerate(new.profiles):
                zone = self.spec.zones[0].id
                if zone not in cfg.lighting:
                    raise NotSupported("read all five lighting profiles before applying")
                packets += self._led_packets(profile, cfg.lighting[zone])
            commit(4)
        return [WriteStep("feature", packet, "Holtek vendor setting wrapper") for packet in packets]

    def factory_config(self) -> MouseConfig:
        raise NotSupported("Windows reset includes a zero-interval fire record and a full "
                           "Apply sequence that are not yet supported")

    # Backups and live status ---------------------------------------------------------
    def backup(self) -> dict | None:
        # No vendor reader sweeps a raw image, and restore is not implemented,
        # so there is nothing to back up into (Driver.backup returns None).
        return None

    def restore(self, image: dict) -> None:
        self.gate.check(self.spec)
        raise NotSupported("Holtek raw restore is unavailable: writable field ranges and "
                           "complete vendor transactions still need reference proof")

    def status(self) -> dict:
        memory = _Memory(self.transport)
        active = self._read_active(memory)
        # hid.exe 0x40f800 reads the whole DPI block (report 3, count 0x20) at
        # base+2 and takes the current stage from its first byte.
        stage = memory.read_long(hp.PROFILE_BASE_ADDRS[active] + 2, 0x20)[0]
        if stage >= STAGES:
            raise DriverError("Venus MMO: unknown active DPI stage")
        return {"active_profile": active, "dpi_stage": stage}
