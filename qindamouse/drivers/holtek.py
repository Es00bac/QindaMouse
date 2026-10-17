"""Holtek driver: UtechSmart Venus MMO wired, 04d9:fc55 interface 2.

The protocol is docs/protocols/holtek.md, decoded from UtechSmart's Windows
software 1.3.4 (hid.exe talks to the mouse, ldcfg.exe is the window): 16-,
64- and 1024-byte feature reports (ids 2, 3, 4) with no acknowledgement and
no checksum. Reads are F2 requests answered by get-feature. Writes are F3
records. The candidate retains the old Venus app's transaction
(holtek_protocol.py): F5 00, enter (F1 02 01), each
category's records and its commit, exit (F1 02 10), F5 01, then a reset
(F1 00 00) that makes the firmware reload flash and the mouse re-enumerate.
``plan`` keeps venus_session's timing (10 ms after control reports, 8 ms after
records, 2 s for the reconnect); ``execute`` releases the node at the reset
and reopens the configuration interface afterwards. Macros go up the way
hid.exe sends them (0x4142b0): one 1024-byte F3 per slot inside its own F5
bracket, before the session.

That complete legacy transaction has not been established by a vendor
reference trace; its commit masks differ from individual vendor builders.
The spec's write-verification gate therefore keeps writes unavailable. See
the outstanding transaction work in docs/protocols/holtek.md.

Record formats follow hid.exe's function table (0x47d470), its record decoder
(0x40efb0) and encoder (0x412f10); DPI follows its encoder 0x40fb00, decoder
0x40f800 and ldcfg.exe's value labels (0x4176ae); lighting follows 0x40fe30 /
0x40f5c0 and ldcfg.exe's light page (0x40e030, 0x40f2e0); macros follow
ldcfg.exe's macro editor (0x424a30, 0x428790) and hid.exe 0x412b50/0x411f00.

Unknown firmware records. A button record the encoder would not reproduce
byte for byte (for example the factory fire key ``92 03 01 00``, which the
vendor table does not know, or ``8e 01 ff nn`` records whose function hid.exe
runs on the host) reads as ``{"kind": "default"}``; its four bytes are kept in
``self.unknown[(profile, button_id)]``. ``plan`` writes only what changed, so
an untouched record is never rewritten; a ``default`` written over such a
button writes the stashed bytes back, and a successful ``write`` drops the
stash of every button it rebound. A lighting record whose mode bytes are not
one of the six vendor effects reads as ``custom`` and is written back as read;
level and brightness bytes outside the vendor's steps are kept while the
owner does not move them.
"""
from __future__ import annotations

import holtek_protocol as hp

from .. import actions as act
from ..diff import diff
from ..driver import Driver, DriverError, NotSupported, WriteStep, register
from ..model import DpiConfig, DpiStage, Macro, MacroEvent, MouseConfig, ProfileConfig, ZoneState
from ..transport import TransportError
from .areson import _image_data

ENTER, COMMIT_BUTTONS, COMMIT_DPI, COMMIT_LED, COMMIT_POLLING, EXIT, RESET = (
    report.ljust(16, b"\x00") for report in (
        hp.CTRL_ENTER_WRITE, hp.CTRL_COMMIT_BTN, hp.CTRL_COMMIT_DPI, hp.CTRL_COMMIT_LED,
        hp.CTRL_COMMIT_POLLING, hp.CTRL_EXIT_WRITE, hp.CTRL_RESET))
COMMIT_PROFILE = bytes((hp.RID_SHORT, hp.CMD_WRITE_CTRL, 0x02, 0x01)).ljust(16, b"\x00")
SESSION_BEGIN, SESSION_END = (r.ljust(16, b"\x00") for r in (hp.SESSION_BEGIN, hp.SESSION_END))
SESSION_MS = 100               # hid.exe sleeps 100 ms after each F5 (0x41046f)
COMMITS = (("buttons", COMMIT_BUTTONS, "commit buttons"), ("dpi", COMMIT_DPI, "commit DPI"),
           ("lighting", COMMIT_LED, "commit lighting"),
           ("polling", COMMIT_POLLING, "commit polling"),
           ("profile", COMMIT_PROFILE, "commit active profile"))
PROFILES = len(hp.PROFILE_BASE_ADDRS)
RID_LONG, RID_MACRO = 0x03, 0x04
LONG_LEN, MACRO_REPORT_LEN = 64, 0x400   # hid.exe 0x40f800 / 0x412ed5

# Settings bytes (docs/protocols/holtek.md, "Address map").
ADDR_ACTIVE = 0x002C           # [profile, 0]: hid.exe reads 0x40eef0, writes 0x410140 + F1 02 01
ADDR_LIVE_PROFILE = 0x003D     # the old app's live profile byte (bit 7 set), a fallback only
ADDR_LED_CLEAR = 0x0446        # hid.exe writes [00 00] here before the LED records (0x40fe30)
STAGES = 5                     # DPI entries the vendor reads and writes per profile
MACRO_BASE, MACRO_SIZE, MACRO_SLOTS = 0x0478, 200, 15   # hid.exe 0x412b50; ldcfg MACRO_LIST 0-14
MACRO_EVENTS = 63              # ldcfg 0x424a30 stops recording at 63 events
MACRO_CHUNK = 50               # hid.exe 0x411f00 reads a slot as 4 x 50 bytes
IMAGE_END = MACRO_BASE + MACRO_SLOTS * MACRO_SIZE   # 0x1030

# Button records [type, b1, b2, b3] (hid.exe function table 0x47d470).
MOUSE = {"left": 0x81, "right": 0x82, "middle": 0x83, "back": 0x84, "forward": 0x85}
DPI_OPS = {"cycle": 0x88, "down": 0x89, "up": 0x8A}
SCROLL = {"up": 0x8B, "down": 0x8C}
PROFILE_OPS = {"cycle": 0x8D, "up": 0x94, "down": 0x95}
POLLING_STEPS = {"up": 0x97, "down": 0x98}
CONSUMER, KEY_COMBO, KEY, MACRO, FIRE = 0x8E, 0x8F, 0x90, 0x91, 0x99
LIGHTING_CYCLE = bytes((0x9B, 0x04, 0x00, 0x00))
MEDIA = (0xCD, 0xB7, 0xB6, 0xB5, 0xE9, 0xEA, 0xE2)     # the table's 8e 01 lo hi records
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
LED_MODES = {"breathing": (2, 1), "steady": (1, 1), "cycle": (2, 3), "wave": (3, 1),
             "flash": (4, 1), "off": (0, 0)}
LED_NAMES = {codes: name for name, codes in LED_MODES.items()}
ANIMATED = ("breathing", "cycle", "wave", "flash")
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
    index = DPI_VALUES[nearest_dpi(dpi)]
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
        units = max(1, ms // 10)
        while units:
            step = min(units, 0xFFFF)
            events.append(bytes((0x06, step & 0xFF, step >> 8)))
            units -= step

    for e in macro.events:
        if e.kind == "key" and 0 < e.code <= 0xFF:
            events.append(bytes((0x84 if e.down else 0x04, e.code, 0)))
        elif e.kind == "mouse" and e.code in (0x01, 0x02, 0x04):
            events.append(bytes((0x81 if e.down else 0x01, e.code, 0)))
        elif e.kind != "delay":
            raise NotSupported(f"Venus MMO macros hold keys, left/right/middle clicks and "
                               f"delays, not {e.kind} 0x{e.code:x}")
        if e.delay_ms > 0:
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


def macro_report(slot: int, image: bytes) -> bytes:
    """hid.exe 0x412b50: [04 F3 lo hi C8 00 00 00, 200 bytes], a 1024-byte feature report."""
    address = MACRO_BASE + MACRO_SIZE * slot
    head = bytes((RID_MACRO, hp.CMD_WRITE_DATA, address & 0xFF, address >> 8, MACRO_SIZE, 0, 0, 0))
    return (head + bytes(image)).ljust(MACRO_REPORT_LEN, b"\x00")


def _macro_upload(slot: int, image: bytes, label: str) -> list[WriteStep]:
    """hid.exe 0x4142b0: F5 00, the slot, F5 01 (each F5 followed by 100 ms)."""
    return [WriteStep("feature", SESSION_BEGIN, "start session"), WriteStep("delay", ms=SESSION_MS),
            WriteStep("feature", macro_report(slot, image), label),
            WriteStep("feature", SESSION_END, "end session"), WriteStep("delay", ms=SESSION_MS)]


def _groups() -> dict[str, list[tuple[bytes, str]]]:
    return {category: [] for category, _, _ in COMMITS}


def _session(groups: dict[str, list[tuple[bytes, str]]]) -> list[WriteStep]:
    """F5 00, write mode, each category's records and commit, exit, F5 01, reset, wait."""
    if not any(groups.values()):
        return []
    steps = [WriteStep("feature", SESSION_BEGIN, "start session"),
             WriteStep("delay", ms=SESSION_MS),
             WriteStep("feature", ENTER, "enter write mode"), WriteStep("delay", ms=10)]
    for category, commit, label in COMMITS:
        if groups[category]:
            for packet, text in groups[category]:
                steps += [WriteStep("feature", packet, text), WriteStep("delay", ms=8)]
            steps += [WriteStep("feature", commit, label), WriteStep("delay", ms=10)]
    return steps + [WriteStep("feature", EXIT, "exit write mode"), WriteStep("delay", ms=10),
                    WriteStep("feature", SESSION_END, "end session"),
                    WriteStep("delay", ms=SESSION_MS),
                    WriteStep("feature", RESET, "reset: the mouse reloads its settings"),
                    WriteStep("delay", ms=2000, label="wait for the mouse to reconnect")]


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

    def __init__(self, spec, transport, gate=None, node=None):
        super().__init__(spec, transport, gate, node)
        self.unknown: dict[tuple[int, str], bytes] = {}
        self.led_records: dict[int, bytes] = {}       # [R G B m1 level m2 bright] as read
        self.dpi_records: dict[int, bytes] = {}       # stage records, including unknown fields
        self.polling_codes: list[int] | None = None   # raw codes at 0x32 + 2p, as read
        self._index = {b.id: int(b.driver["index"]) for b in spec.buttons}

    # Reading -------------------------------------------------------------------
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
            records = [{b.id: memory.read(_record_address(p, self._index[b.id]), 4)
                        for b in self.spec.buttons} for p in range(PROFILES)]
            macros = {}
            for slot in range(MACRO_SLOTS):
                address = MACRO_BASE + MACRO_SIZE * slot
                raw = b"".join(memory.read_long(address + MACRO_CHUNK * k, MACRO_CHUNK)
                               for k in range(MACRO_SIZE // MACRO_CHUNK))
                macro = decode_macro(raw)
                if macro is not None:
                    macros[slot] = macro
        finally:
            memory.session(True)
        self.polling_codes = [first[0], first[2], first[4], second[0], second[2]]
        profiles = []
        for p in range(PROFILES):
            self.dpi_records[p] = dpis[p]
            buttons = {}
            for b in self.spec.buttons:
                action = decode_record(records[p][b.id])
                if action is None:
                    self.unknown[(p, b.id)] = records[p][b.id]
                    action = {"kind": "default"}
                buttons[b.id] = action
            lighting = {}
            if zone:
                self.led_records[p] = leds[p]
                lighting[zone] = self._decode_light(leds[p])
            profiles.append(ProfileConfig(buttons, self._decode_dpi(dpis[p]),
                                          hp.POLLING_CODE_TO_RATE.get(self.polling_codes[p]),
                                          lighting))
        return MouseConfig(profiles, active, macros, {})

    @staticmethod
    def _read_active(memory: _Memory) -> int:
        """hid.exe reads the active profile at 0x2c (0x40eef0); the old app's
        live byte 0x3d (bit 7 set) stands in when 0x2c holds no profile."""
        active = memory.read(ADDR_ACTIVE, 1)[0]
        if active >= PROFILES:
            active = memory.read(ADDR_LIVE_PROFILE, 1)[0] & 0x7F
        return min(active, PROFILES - 1)

    @staticmethod
    def _decode_dpi(data: bytes) -> DpiConfig:
        """[current, 0] then five entries [enabled, raw, range, 0, 0, 0] (0x40f800)."""
        stages = []
        for s in range(STAGES):
            enabled, raw, flag = data[2 + 6 * s:5 + 6 * s]
            dpi = decode_stage(raw, flag)
            if dpi is None:              # not a vendor value: the nearest table DPI, kept as read
                dpi = nearest_dpi(raw * 44 * {0: 1, 1: 2, 4: 3}.get(flag, 1))
            stages.append(DpiStage(dpi, enabled=bool(enabled)))
        return DpiConfig(stages, data[0] if data[0] < STAGES else 0)

    @staticmethod
    def _decode_light(record: bytes) -> ZoneState:
        r, g, b, m1, level, m2, bright = record
        mode = LED_NAMES.get((m1, m2), "custom")
        speed = next((pct for raw, pct in SPEEDS if raw == level),
                     max(0, min(100, round((8 - level) * 100 / 6))))
        return ZoneState(mode, (r, g, b), BRIGHTNESS[min(bright, 3)], speed)

    # Planning --------------------------------------------------------------------
    def _button_packets(self, profile: int, button_id: str, action: dict) -> list[bytes]:
        index = self._index[button_id]
        if action["kind"] == "default":
            record = self.unknown.get((profile, button_id))
            if record is not None:             # restore exactly what was read
                return [_f3(_record_address(profile, index), record)]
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
                saved = self.dpi_records.get(profile, b"")[2 + 6 * s:7 + 6 * s]
                entry = bytearray(saved if len(saved) == 5 else bytes(5))
                entry[0] = int(stage.enabled)
                if before[s] is None or stage.x != before[s].x or len(saved) != 5:
                    entry[1:3] = encode_stage(stage.x)
                packets.append(_f3(base + 4 + 6 * s, bytes(entry)))
        return packets

    def _led_packets(self, profile: int, state: ZoneState) -> list[bytes]:
        """hid.exe 0x40fe30: [R G B m1 level m2] at 0x449+8p, brightness at 0x44f+8p."""
        read = self.led_records.get(profile, bytes(7))
        if state.mode == "custom":
            m1, m2 = read[3], read[5]
        elif state.mode in LED_MODES:
            m1, m2 = LED_MODES[state.mode]
        else:
            raise NotSupported(f"the Venus MMO has no {state.mode!r} lighting")
        old = self._decode_light(read)
        if state.mode in ANIMATED or state.mode == "custom":
            level = read[4] if state.speed == old.speed else \
                min(SPEEDS, key=lambda item: abs(item[1] - state.speed))[0]
        else:
            level = 0
        bright = read[6] if state.brightness == old.brightness else \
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
        groups = _groups()
        rates: dict[int, int] = {}
        steps: list[WriteStep] = []
        for c in diff(old, new):
            where = f"profile {c.profile + 1}"
            if c.kind == "button":
                action = act.normalize(c.new)
                groups["buttons"] += [(p, f"{where} {c.key}: {act.describe(action)}")
                                      for p in self._button_packets(c.profile, c.key, action)]
            elif c.kind == "dpi":
                groups["dpi"] += [(p, f"{where} DPI")
                                  for p in self._dpi_packets(c.profile, c.old, c.new)]
            elif c.kind == "zone":
                if not groups["lighting"]:
                    groups["lighting"].append((_f3(ADDR_LED_CLEAR, bytes(2)), "lighting"))
                groups["lighting"] += [(p, f"{where} lighting: {c.new.mode}")
                                       for p in self._led_packets(c.profile, c.new)]
            elif c.kind == "polling":
                rates[c.profile] = c.new
            elif c.kind == "active-profile":
                if not 0 <= c.new < PROFILES:
                    raise DriverError("the Venus MMO has profiles 1-5")
                groups["profile"].append((_f3(ADDR_ACTIVE, bytes((c.new, 0))),
                                          f"active profile {c.new + 1}"))
            elif c.kind == "macro":
                slot = int(c.key)
                if not 0 <= slot < MACRO_SLOTS:
                    raise NotSupported(f"Venus MMO macros are 1-{MACRO_SLOTS}")
                image = bytes(MACRO_SIZE) if c.new is None else encode_macro(c.new)
                steps += _macro_upload(slot, image, f"macro {slot + 1}"
                                       + (" cleared" if c.new is None else ""))
        if rates:
            first, second = hp.build_polling_packets(self._polling_codes(rates))
            groups["polling"] = [(first, "polling, profiles 1-3"),
                                 (second, "polling, profiles 4-5")]
        return steps + _session(groups)

    # Writing -----------------------------------------------------------------------
    def execute(self, steps, progress=None) -> None:
        self.gate.check(self.spec)
        steps = list(steps)
        reset = False
        for index, step in enumerate(steps):
            if progress:
                progress(index, len(steps), step.label)
            self._send(step)
            if step.op == "feature" and step.data == RESET:
                # The mouse leaves the bus now. Releasing the node at once lets the
                # kernel give the re-enumerated interface its hidraw number again.
                self.transport.close()
                reset = True
        if reset:
            self._reconnect()

    def _reconnect(self) -> None:
        """Reopen the config interface; venus_session polled for it for 8 s."""
        for _ in range(27):
            try:
                if hasattr(self.transport, "path"):
                    self.transport.path = self._node_path()
                self.transport.open()
                return
            except (DriverError, TransportError):
                self.transport.sleep(300)

    def _node_path(self) -> bytes:
        from ..registry import match
        paths = [node.path for _, node in match(specs={self.spec.id: self.spec})]
        if not paths:
            raise DriverError("the Venus MMO has not reconnected yet")
        return self.transport.path if self.transport.path in paths else paths[0]

    def write(self, old, new, progress=None):
        steps = super().write(old, new, progress)
        rates = {}
        for c in diff(old, new):
            if c.kind == "button" and c.new.get("kind") != "default":
                self.unknown.pop((c.profile, c.key), None)
            elif c.kind == "polling":
                rates[c.profile] = c.new
            elif c.kind == "dpi":
                raw = bytearray(self.dpi_records.get(c.profile, bytes(32)))
                for packet in self._dpi_packets(c.profile, c.old, c.new):
                    at = (packet[2] | packet[3] << 8) - hp.PROFILE_BASE_ADDRS[c.profile] - 2
                    raw[at:at + packet[4]] = packet[8:8 + packet[4]]
                self.dpi_records[c.profile] = bytes(raw)
            elif c.kind == "zone" and self.spec.zones:
                record = b"".join(p[8:8 + p[4]] for p in self._led_packets(c.profile, c.new))
                self.led_records[c.profile] = record
        if rates:
            self.polling_codes = self._polling_codes(rates)
        return steps

    # Backups and live status ---------------------------------------------------------
    def backup(self) -> dict:
        memory = _Memory(self.transport)
        memory.session(False)
        try:
            data = memory.read(0, MACRO_BASE) + b"".join(
                memory.read_long(at, MACRO_CHUNK)
                for at in range(MACRO_BASE, IMAGE_END, MACRO_CHUNK))
        finally:
            memory.session(True)
        return {"family": self.family, "start": 0, "data": data.hex()}

    def restore(self, image: dict) -> None:
        """Write back the macro slots and the 8-byte chunks of the writable records that differ."""
        self.gate.check(self.spec)
        data = _image_data(image, self.family, IMAGE_END)
        current = bytes.fromhex(self.backup()["data"])
        groups = _groups()

        def chunks(category: str, start: int, end: int, size: int = 8) -> None:
            for at in range(start, end, size):
                piece = data[at:min(at + size, end)]
                if piece != current[at:at + len(piece)]:
                    groups[category].append((_f3(at, piece), f"restore 0x{at:04x}"))

        steps = []
        for slot in range(MACRO_SLOTS):
            at = MACRO_BASE + MACRO_SIZE * slot
            if data[at:at + MACRO_SIZE] != current[at:at + MACRO_SIZE]:
                steps += _macro_upload(slot, data[at:at + MACRO_SIZE], f"restore macro {slot + 1}")
        for base in hp.PROFILE_BASE_ADDRS:
            chunks("dpi", base, base + 0x40)                   # DPI header and entries
            chunks("buttons", base + 0x40, base + 0x40 + 98)   # count and 24 records
        chunks("lighting", ADDR_LED_CLEAR, hp.ADDR_LED_PROFILE[-1] + 8)
        chunks("polling", hp.ADDR_POLLING, hp.ADDR_POLLING + 10, size=6)   # hid.exe's 6 + 4
        chunks("profile", ADDR_ACTIVE, ADDR_ACTIVE + 2)
        self.execute(steps + _session(groups))
        self.polling_codes = [data[at] for at in hp.ADDR_POLLING_PROFILE]

    def status(self) -> dict:
        memory = _Memory(self.transport)
        active = self._read_active(memory)
        base = hp.PROFILE_BASE_ADDRS[active]
        return {"active_profile": active, "dpi_stage": memory.read(base + 2, 1)[0]}
