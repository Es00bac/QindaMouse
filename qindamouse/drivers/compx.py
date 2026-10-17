"""CompX driver: ATK/VXE, Delux and Pulsar mice on CompX, Nordic and WCH controllers.

The protocol is docs/protocols/compx.md. ATK and the Qt-based Delux/Pulsar
tools share framing but differ in name encoding, packet tails, reset and
some receiver commands. Every write reproduces a record form the vendor's
own code builds (ATK HUB's Wt controller and record classes; the Delux/Pulsar
HIDUsb exports), so ``write_verification.pending`` keeps only the
receiver-light effect vocabulary, whose mode bytes no vendor source shows.
Readback, live status and backup stay unavailable on registered specs
pending controller-level proof of profile selection, complete replies and
macro scope. Demo, pure plans and explicitly synthetic tests remain usable.

Every request is a 17-byte output report 08: ``08 cmd 00 addr_hi addr_lo len
data[10] check`` with ``check = 0x55 - sum(bytes 0..15)``. The mouse (or the
receiver it is paired with) answers on input report 08 with the same command;
an EEPROM write (07) is acknowledged by an exact echo of the request, an
EEPROM read (08) returns the bytes in the data field. The settings live in a
flat EEPROM image per onboard profile: polling and DPI records from 0x0000,
button records at 0x0060, sensor settings from 0x00a9, keyboard/media
"shortcut" blocks at 0x0100, macros at 0x0300. Most fields carry their own
check byte (``0x55 - value``), so a field whose check fails is read as unknown
and never rewritten. The offline model visits onboard profiles and restores
the original selector in finally, but controller behavior and macro scope
remain unverified. No full-memory restore is available on registered specs.

Models differ only in data (spec ``driver``): the record index of each button,
the sensor whose DPI encoding the firmware expects, the CID/MID pairs that
identify the model through a shared receiver or wired PID (with each model's
firmware gates), and the records the model's vendor tool uses for "disabled"
and "profile cycle". ``probe`` asks a receiver for the paired mouse's CID/MID
(command 01, as every vendor tool does at startup) and keeps the specs that
list it. Settings are spec data too: each names the EEPROM field(s) or the
command that stores it (``SettingSpec.driver``, see ``_SettingCodec``).

Unknown firmware records. A button record (with its shortcut block, for class
05) that the driver would not write back byte for byte reads as
``{"kind": "default"}``; its raw bytes stay in ``self.unknown`` and are written
back unchanged when ``default`` is planned for that button. ``plan`` writes only
records whose value changed.

Do not send: 0D (USB firmware upgrade mode), 11 (Delux/Pulsar "MTK mode"), 13
(DongleExitPair, which no vendor tool sends), the Pulsar calibration and
serial-number commands, and anything to a receiver in boot mode (usage page
ff02, ids in ``registry.BOOTLOADERS``). Pairing (05/06) and the factory reset
(09) are operations, run behind the gate like ATK HUB's own buttons.
"""
from __future__ import annotations

import secrets
import time

from .. import actions as act
from ..diff import diff
from ..driver import Driver, DriverError, NotSupported, Operation, WriteStep, register
from ..model import (DpiConfig, DpiStage, Macro, MacroEvent, MouseConfig, ProfileConfig,
                     ZoneState)

REPORT_ID = 0x08
FRAME_LEN = 17
DATA_LEN = 10

# Commands (ATK HUB enum Me; Delux/Pulsar HIDUsb exports in docs/protocols/compx.md)
IDENTIFY, ONLINE, BATTERY, PAIR, PAIR_STATUS = 0x01, 0x03, 0x04, 0x05, 0x06
WRITE, READ, RESET = 0x07, 0x08, 0x09
GET_PROFILE, SET_PROFILE, VERSION = 0x0E, 0x0F, 0x12
SET_RX_SIMPLE, GET_RX_SIMPLE = 0x14, 0x15        # 4K/"single RGB" receiver LED mode
SET_RX_LIGHT, GET_RX_LIGHT = 0x18, 0x19          # receiver RGB light
PAIRED, PAIR_FAILED = 3, 2                      # 06 status (Delux PairingUsbDataReceived)

POLLING = 0x0000          # [code, check]
STAGE_COUNT = 0x0002      # [count, check]
STAGE = 0x0004            # [current stage, check]
DPI = 0x000C              # 8 x [x, y, ex, check]
DPI_COLORS = 0x002C       # 8 x [r, g, b, check]
DPI_LED = 0x004C          # [mode, chk, brightness, chk, speed, chk, enable, chk]
LIGHT = 0x00A0            # decoration light: [mode, r, g, b, speed, brightness, check of 6]
LIGHT_ENABLE = 0x00A7     # [enable, chk]
BUTTONS = 0x0060          # 16 x [class, v1, v2, check]
SHORTCUTS = 0x0100        # 16 x 0x20: count, count x [state|type, v1, v2], check
MACROS = 0x0300           # 16 x 0x180: name (31), count, count x 5 bytes, check
MACRO_SIZE = 0x0180
MACRO_SLOTS = 16          # what ATK HUB's _resetMacro clears
CONFIG_END = 0x00C8       # 0x0000-0x00c7: every field the settings use (angle at 0x00bd)
IMAGE_END = 0x1B00        # backups: everything up to the PAW3955 DPI records

SETTLE_MS = 8             # HIDUsb waits 8 ms before each request
TIMEOUT_MS = 1000         # HIDUsb resends after 1 s
RESET_TIMEOUT_MS = 5000   # HIDUsb waits 5 s for the 09 reply
ATTEMPTS = 3              # total attempts; ATK retry controller is not yet exported
PROFILE_SETTLE_MS = 500   # offline choice; ATK controller timing remains unverified
PAIR_SECONDS = 30         # offline choice; complete pairing timing remains unverified

POLL_CODES = {1000: 0x01, 500: 0x02, 250: 0x04, 125: 0x08, 2000: 0x10, 4000: 0x20, 8000: 0x40}
POLL_RATES = {code: rate for rate, code in POLL_CODES.items()}
# The link byte of the 01 reply, and the rates ATK HUB offers on each link.
LINKS = {0: "1K receiver", 1: "4K receiver", 2: "cable (1K)", 3: "cable (8K)",
         4: "2K receiver", 5: "8K receiver", 6: "cable (2K)", 7: "cable (4K)", 8: "NearLink"}
RECEIVER_LINKS = (0, 1, 4, 5, 8)
LINK_RATES = {1: (2000, 4000), 3: (2000, 4000, 8000), 4: (2000,), 5: (2000, 4000, 8000),
              8: (2000, 4000, 8000)}
# Receivers whose light ATK HUB handles differently from its default (an RGB light
# on 8K and NearLink links): CompxDongleFilters flags singleRgb (four LED modes,
# command 14) and noDongleRGB (no light).
RECEIVER_LIGHTS = {0x11CD: "single", 0x11D8: "single", 0x11D9: "single", 0x1278: "single",
                   0x11FD: "single", 0x1279: "single", 0x12CC: "single", 0x12E9: "single",
                   0x1303: "single", 0x111A: "none", 0x111B: "none", 0x11A9: "none",
                   0x1040: "none", 0x11FE: "none", 0x127A: "none"}

MOUSE_MASKS = {"left": 0x01, "right": 0x02, "middle": 0x04, "back": 0x08, "forward": 0x10}
DPI_OPS = {"cycle": 1, "up": 2, "down": 3}
SCROLLS = {"up": (0x0B, 1), "down": (0x0B, 2), "left": (0x03, 1), "right": (0x03, 2)}
MACRO_HOLD, MACRO_TOGGLE, MACRO_ANY = 0xFE, 0xFD, 0xFF   # ATK: stop on release; until
MACRO_MODES = {"hold": MACRO_HOLD, "toggle": MACRO_TOGGLE,  # pressed again; any key
               "any-key": MACRO_ANY}
PROFILE_SELECT = 0xA1                      # profile n is 0xa1 + n (ATK HUB, 1-4)
DOWN, UP = 0x80, 0x40                      # event state bits; type in the low nibble
T_MODIFIER, T_KEY, T_MEDIA, T_MOUSE, T_SCROLL = 0, 1, 2, 4, 6
LED_MODES = {"steady": 1, "breathing": 2}           # the record at 0x004c
LED_BRIGHTNESS = (16, 128, 255)            # ATK HUB low / medium / high
LED_SPEED = (1, 3, 5)                      # ATK HUB slow / medium / fast
LIGHT_TOGGLES = {"all": 0, "dpi": 1, "logo": 3, "strip": 4}   # class 08 v1 (Delux/Pulsar)
DPI_LOCK = 0x0A                            # class 0a: v1 = the sensor's DPI register value
MACRO_HEADER = bytes([8]) + bytes([2] * 8) + bytes([0xFF] * 22)   # ATK HUB's name field
# ATK HUB writes its EEPROM settings as complete vendor records, not single
# fields: class "at" (Wt.setMouseFunction) covers 0xa9-0xb2 and class "st"
# (Wt.setMousePerformance) 0xb5-0xba, each field followed by its 0x55-value
# check byte. The Delux/Pulsar tools instead update one field at a time
# (ProtocolDataUpdate), so the two write shapes stay vendor-specific.
SETTING_BANDS = {0xA9: ("debounce", "motion-sync", "sleep", "angle-snapping",
                        "ripple-control"),
                 0xB5: ("sensor-sleep-enabled", "sensor-sleep", "performance-mode")}
# Receiver RGB light (commands 18/19): mode bytes are ATK HUB's light enum.
RX_MODES = {0: "off", 1: "cycle", 2: "breathing", 3: "steady", 4: "neon",
            5: "spectrum-breathing", 6: "rainbow"}
RX_LEVELS = (0, 5, 9)                      # brightness and speed: low / medium / high


def check(data) -> int:
    return (0x55 - sum(data)) & 0xFF


def frame(command: int, address: int = 0, data: bytes = b"", length: int | None = None) -> bytes:
    """One request: report 08, command, status 0, big-endian address, length, data."""
    if len(data) > DATA_LEN:
        raise ValueError("at most 10 data bytes")
    f = bytearray(FRAME_LEN)
    f[0:6] = (REPORT_ID, command, 0, address >> 8 & 0xFF, address & 0xFF,
              len(data) if length is None else length)
    f[6:6 + len(data)] = data
    f[16] = check(f[:16])
    return bytes(f)


def field(value: int) -> bytes:
    """A one-byte setting with its check byte, as most config fields are stored."""
    return bytes((value, check((value,))))


def record(*values: int) -> bytes:
    """A 3-byte record (button, DPI stage, colour) with its check byte."""
    return bytes(values) + bytes((check(values),))


def valid(data: bytes) -> bool:
    return check(data[:-1]) == data[-1]


def _int(value) -> int:
    return int(value, 16) if isinstance(value, str) else int(value)


def _writes(address: int, data: bytes, limit: int | None = None) -> list[bytes]:
    """10-byte EEPROM writes; the last one is padded with zeros up to ``limit``."""
    out = []
    for start in range(0, len(data), DATA_LEN):
        chunk = data[start:start + DATA_LEN]
        if limit is not None:
            chunk = chunk.ljust(min(DATA_LEN, limit - start), b"\0")
        out.append(frame(WRITE, address + start, chunk))
    return out


def _level(percent: int, levels) -> int:
    """The stored level nearest ``percent`` (0-100) on a vendor's level scale."""
    return levels[min(len(levels) - 1, max(0, round(percent * (len(levels) - 1) / 100)))]


def _percent(value: int, levels) -> int:
    """The percentage a stored level shows as (the nearest level for odd values)."""
    index = min(range(len(levels)), key=lambda i: abs(levels[i] - value))
    return round(index * 100 / (len(levels) - 1)) if len(levels) > 1 else 100


def _version(text) -> float | None:
    """ATK HUB compares firmware versions as numbers: "3.00" >= "1.77"."""
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


# --- DPI encodings (ATK HUB "de"/"ue" per sensor; Delux and Pulsar DPIRange) -------------

# PAW3395SE/PAW3311 table: register value for 50..10000 DPI in 50s. Values from
# 5050 on may be doubled with the ex bit (0x02 x, 0x20 y), reaching 18000.
_TABLE_SE = bytes.fromhex(
    "01020304050608090a0b0c0e0f1011121315161718191b1c1d1e1f20222324252627292a2b2c2d2f"
    "3031323334363738393a3b3d3e3f40414344454647484a4b4c4d4e4f51525354555758595a5b5c5e"
    "5f6061626365666768696b6c6d6e6f70727374757677797a7b7c7d7f8081828384868788898a8b8d"
    "8e8f90919394959697989a9b9c9d9e9fa1a2a3a4a5a7a8a9aaabacaeafb0b1b2b3b5b6b7b8b9bbbc"
    "bdbebfc0c2c3c4c5c6c7c9cacbcccdcfd0d1d2d3d4d6d7d8d9dadbdddedfe0e1e3e4e5e6e7e8eaeb")
# PAW3315 (ATK HUB table "ge"), the same layout with its own register values.
_TABLE_3315 = bytes.fromhex(
    "01020304050608090a0b0c0e0f10111314151617191a1b1c1d1e2021222324262728292a2c2d2e2f"
    "30323334353637393a3b3c3d3f4041424345464748494b4c4d4e4f50525354555658595a5b5c5e5f"
    "6061626465666768696b6c6d6e6f71727374757778797a7b7d7e7f80818384858687888a8b8c8d8e"
    "9091929394969798999a9c9d9e9fa0a1a3a4a5a6a7a9aaabacadafb0b1b2b3b5b6b7b8b9babcbdbe"
    "bfc0c2c3c4c5c6c8c9cacbcccecfd0d1d2d3d5d6d7d8d9dbdcdddedfe1e2e3e4e5e7e8e9eaebedee")
_TABLES = {"table": _TABLE_SE, "table3315": _TABLE_3315}


def _x50(value: int, double_above: int) -> tuple[int, int]:
    """PAW3395/3950: 50-DPI units, 10 bits; 100s with the double flag above ``double_above``."""
    double = value > double_above
    unit = 100 if double else 50
    raw = value // unit - 1
    if value % unit or not 0 <= raw <= 0x3FF:
        raise DriverError(f"{value} DPI cannot be stored")
    return raw & 0xFF, (raw >> 8) << 2 | (1 if double else 0)


def _core(value: int, double_above: int) -> tuple[int, int]:
    """CORE26K: 50-DPI units, 10 bits, never doubled (ATK HUB "de")."""
    raw = value // 50 - 1
    if value % 50 or not 0 <= raw <= 0x3FF:
        raise DriverError(f"{value} DPI cannot be stored")
    return raw & 0xFF, (raw >> 8) << 2


def _ultra(value: int, double_above: int) -> tuple[int, int]:
    """PAW3950 Ultra: 10s up to 10000, then 50s from 10050 (coarse flag), doubled above."""
    if value <= 10000:
        if value % 10 or value < 10:
            raise DriverError(f"{value} DPI cannot be stored")
        raw, flags = value // 10 - 1, 0
    else:
        double = value > double_above
        base = value // 2 if double else value
        if (double and value % 2) or base < 10050 or (base - 10050) % 50:
            raise DriverError(f"{value} DPI cannot be stored")
        raw, flags = (base - 10050) // 50, 2 | (1 if double else 0)
    if raw > 0x3FF:
        raise DriverError(f"{value} DPI cannot be stored")
    return raw & 0xFF, (raw >> 8) << 2 | flags


def _table_codec(table: bytes):
    def encode(value: int, double_above: int) -> tuple[int, int]:
        """Table sensors: up to 10000 in 50s; 10100-18000 as a doubled 5050-9000 entry."""
        double = value > 10000
        base = value // 2 if double else value
        if (double and (value % 2 or not 5050 <= base <= 9000)) or base % 50 \
                or not 50 <= base <= 10000:
            raise DriverError(f"{value} DPI cannot be stored")
        return table[base // 50 - 1], 2 if double else 0
    return encode


def _decode_axis(codec: str, raw: int, nibble: int) -> int | None:
    base = raw | (nibble >> 2 & 3) << 8
    if codec == "x50":
        return 50 * (base + 1) * (2 if nibble & 1 else 1)
    if codec == "core":
        return 50 * (base + 1) * (2 if nibble & 2 else 1) * (2 if nibble & 1 else 1)
    if codec == "ultra":
        value = 50 * base + 10050 if nibble & 2 else 10 * (base + 1)
        return value * (2 if nibble & 1 else 1)
    table = _TABLES.get(codec)
    if table is not None and raw in table:
        value = 50 * (table.index(raw) + 1)
        if not nibble & 2:
            return value
        return 2 * value if 5050 <= value <= 9000 else None
    return None


CODECS = {"x50": _x50, "core": _core, "ultra": _ultra,
          **{name: _table_codec(t) for name, t in _TABLES.items()}}
SENSOR_CODECS = {"PAW3395": "x50", "PAW3395Ultra": "x50", "PAW3950": "x50", "PAW3950DM": "x50",
                 "PAW3950Ultra": "ultra", "PULSAR XS1": "ultra", "PAW3395SE": "table",
                 "PAW3311": "table", "PAW3315": "table3315", "CORE26K": "core"}


def encode_stage(codec: str, x: int, y: int, double_above: int = 30000) -> bytes:
    """A DPI record [x, y, ex, check]: ex holds x's high bits and flags, y's in the top nibble."""
    (lx, nx), (ly, ny) = CODECS[codec](x, double_above), CODECS[codec](y, double_above)
    return record(lx, ly, nx | ny << 4)


def decode_stage(codec: str, rec: bytes) -> tuple[int, int] | None:
    if len(rec) < 4 or not valid(rec[:4]):
        return None
    vx = _decode_axis(codec, rec[0], rec[2] & 0x0F)
    vy = _decode_axis(codec, rec[1], rec[2] >> 4)
    return None if vx is None or vy is None else (vx, vy)


# --- shortcut blocks: keyboard keys and media keys (ATK HUB setShortcutAction) ---------

def _event(state: int, kind: int, v1: int, v2: int = 0) -> bytes:
    return bytes((state | kind, v1, v2))


def shortcut_events(action: dict) -> list[bytes]:
    """The events ATK HUB stores for a key (modifiers first) or a media key."""
    if action["kind"] == "consumer":
        usage = action["usage"]
        return [_event(DOWN, T_MEDIA, usage & 0xFF, usage >> 8),
                _event(UP, T_MEDIA, usage & 0xFF, usage >> 8)]
    usage, mods = action["usage"], action["mods"]
    if 0xE0 <= usage <= 0xE7:
        if mods:
            raise NotSupported("a modifier key cannot carry more modifiers here")
        bit = 1 << (usage - 0xE0)
        return [_event(DOWN, T_MODIFIER, bit), _event(UP, T_MODIFIER, bit)]
    bits = [1 << n for n in range(8) if mods >> n & 1]
    if len(bits) > 2:
        raise NotSupported("the firmware stores at most two modifiers with a key")
    return ([_event(DOWN, T_MODIFIER, b) for b in bits] + [_event(DOWN, T_KEY, usage)]
            + [_event(UP, T_MODIFIER, b) for b in bits] + [_event(UP, T_KEY, usage)])


def shortcut_block(events: list[bytes], *, qt_tool: bool = False) -> bytes:
    """[count, events..., check], zero-padded to the 10 or 20 bytes ATK HUB writes."""
    body = bytes([len(events)]) + b"".join(events)
    body += bytes((check(body),))
    return body if qt_tool else body.ljust(10 if len(body) <= 10 else 20, b"\0")


def decode_shortcut(block: bytes) -> dict | None:
    count = block[0]
    if not 1 <= count <= 6 or len(block) < 2 + 3 * count or not valid(block[:2 + 3 * count]):
        return None
    events = [block[1 + 3 * i:4 + 3 * i] for i in range(count)]
    if count == 2 and all(e[0] & 0x0F == T_MEDIA for e in events) \
            and events[0][1:] == events[1][1:] and (events[0][0], events[1][0]) == (0x82, 0x42):
        return act.make("consumer", usage=events[0][1] | events[0][2] << 8)
    half = count // 2
    downs, ups = events[:half], events[half:]
    if count % 2 or any(e[0] & 0xC0 != DOWN for e in downs) \
            or any(e[0] & 0xC0 != UP for e in ups) \
            or [e[0] & 0x3F for e in downs] != [e[0] & 0x3F for e in ups] \
            or [e[1:] for e in downs] != [e[1:] for e in ups] or any(e[2] for e in downs):
        return None
    kinds = [e[0] & 0x0F for e in downs]
    if kinds == [T_MODIFIER] and downs[0][1] in (1, 2, 4, 8, 16, 32, 64, 128):
        return act.make("key", usage=0xE0 + downs[0][1].bit_length() - 1, mods=0)
    if kinds[-1] != T_KEY or any(k != T_MODIFIER for k in kinds[:-1]):
        return None
    mods = 0
    for e in downs[:-1]:
        if e[1] not in (1, 2, 4, 8, 16, 32, 64, 128) or mods & e[1]:
            return None
        mods |= e[1]
    return act.make("key", usage=downs[-1][1], mods=mods)


# --- macros (ATK HUB setMacro/getMacro; Delux MacroKeyToBuffer) ---------------------------

def macro_image(macro: Macro, *, qt_tool: bool = False) -> bytes:
    """Name field, count, events [state|type, v1, v2, delay hi, delay lo], check.

    A wheel step is ATK HUB's pair of scroll events (type 6, no state bits):
    the step (1 up, 0xff down) and a zero, both carrying the delay.

    Qt tools store the name as single bytes in the host's local code page
    (MacroKeyToBuffer copies them; the UI reads QString::fromLocal8Bit), so
    QindaMouse maps them through latin-1: every byte round-trips exactly and
    any vendor-written name stays editable. ATK HUB's setMacro always writes
    its constant 31-byte name field; its macro names never reach the mouse."""
    events: list[list[int]] = []
    for e in macro.events:
        if e.kind == "delay":
            if not events:
                raise DriverError("a macro cannot start with a delay")
            events[-1][3] += e.delay_ms
            continue
        state = DOWN if e.down else UP
        if e.kind == "key" and 0xE0 <= e.code <= 0xE7:
            ev = [state | T_MODIFIER, 1 << (e.code - 0xE0), 0]
        elif e.kind == "key" and 0 < e.code <= 0xFF:
            ev = [state | T_KEY, e.code, 0]
        elif e.kind == "mouse" and e.code in MOUSE_MASKS.values():
            ev = [state | T_MOUSE, e.code, 0]
        elif e.kind == "consumer" and 0 < e.code <= 0xFFFF:
            ev = [state | T_MEDIA, e.code & 0xFF, e.code >> 8]
        elif e.kind == "scroll" and e.code in (1, -1):
            events.append([T_SCROLL, e.code & 0xFF, 0, e.delay_ms])
            ev = [T_SCROLL, 0, 0]
        else:
            raise NotSupported(f"CompX macros cannot hold {e.kind} event {e.code}")
        events.append(ev + [e.delay_ms])
    minimum = 2 if qt_tool else 1
    if not minimum <= len(events) <= 70:
        raise DriverError(f"a macro holds {minimum} to 70 encoded events")
    body = bytearray([len(events)])
    for kind, v1, v2, delay in events:
        delay = max(0 if qt_tool else 1, min(0xFFFF, delay))
        body += bytes((kind, v1, v2, delay >> 8, delay & 0xFF))
    body.append(check(body))
    if qt_tool:
        try:
            name = macro.name.encode("latin-1")
        except UnicodeEncodeError:
            raise NotSupported("Qt-tool macro names are single bytes in the host code page; "
                               "characters beyond U+00FF cannot be stored") from None
        if len(name) > 30:
            raise DriverError("the macro name exceeds its 30-byte field")
        header = (bytes([len(name)]) + name).ljust(31, b"\xff")
    else:
        header = MACRO_HEADER
    return header + bytes(body)


def decode_macro(raw: bytes, *, qt_tool: bool = False) -> Macro | None:
    if len(raw) < 0x21:
        return None
    count = raw[0x1F]
    if not (2 if qt_tool else 1) <= count <= 70 or len(raw) < 0x21 + 5 * count \
            or not valid(raw[0x1F:0x21 + 5 * count]):
        return None
    name = ""
    if qt_tool:
        if raw[0] > 30:
            return None
        name = raw[1:1 + raw[0]].decode("latin-1")   # byte-faithful: re-encoding is exact
    elif raw[:31] != MACRO_HEADER:
        return None        # ATK HUB writes no names; anything else is not vendor form
    events: list[MacroEvent] = []
    pending_scroll = None
    for i in range(count):
        status, v1, v2, hi, lo = raw[0x20 + 5 * i:0x25 + 5 * i]
        delay = hi << 8 | lo
        down, kind = status & 0xC0, status & 0x0F
        if pending_scroll is not None:            # the zero step that ends a wheel step
            if (status, v1, v2) != (T_SCROLL, 0, 0) or delay != pending_scroll[1]:
                return None
            events.append(MacroEvent("scroll", pending_scroll[0], True, delay))
            pending_scroll = None
            continue
        if status == T_SCROLL and v1 in (1, 0xFF) and v2 == 0:
            pending_scroll = (1 if v1 == 1 else -1, delay)
            continue
        if down not in (DOWN, UP):
            return None
        if kind == T_MODIFIER and v1 in (1, 2, 4, 8, 16, 32, 64, 128):
            code, name_kind = 0xE0 + v1.bit_length() - 1, "key"
        elif kind == T_KEY and not v2:
            code, name_kind = v1, "key"
        elif kind == T_MOUSE and not v2 and v1 in MOUSE_MASKS.values():
            code, name_kind = v1, "mouse"
        elif kind == T_MEDIA:
            code, name_kind = v1 | v2 << 8, "consumer"
        else:
            return None
        events.append(MacroEvent(name_kind, code, down == DOWN, delay))
    if pending_scroll is not None:
        return None
    macro = Macro(name, events)
    try:
        encoded = macro_image(macro, qt_tool=qt_tool)
    except (DriverError, NotSupported):
        return None
    return macro if encoded == raw[:len(encoded)] else None


# --- settings stored in EEPROM fields or by command ---------------------------------------

class _SettingCodec:
    """How one spec setting is stored, from its ``driver`` data:

    - ``field``: EEPROM address of a ``[value, 0x55 - value]`` field; ``fields``
      several, written together (``const`` entries always store that byte).
    - ``scale``: the field holds value / scale (sleep times in 10 s units);
      ``signed``: the byte is a signed angle; ``map``: value -> byte.
    - ``command`` / ``read``: a set and a get command carrying the byte in
      data[0] (``receiver``: only through that kind of receiver).
    - ``rx_sleep``: the light-off time inside the receiver light record (18/19).
    - ``gate`` (model gate, default ``gate_default``) and ``value_gates``
      (value -> gate): firmware features per model (spec ``driver.models``).
    """

    def __init__(self, setting):
        self.setting = setting
        d = setting.driver
        raw = d.get("fields") or ([{"field": d["field"]}] if "field" in d else [])
        self.fields = []
        for f in raw:
            f = dict(f)
            f["field"] = _int(f["field"])
            if "const" not in f:
                for key in ("scale", "signed", "map", "on", "off"):
                    if key in d and key not in f:
                        f[key] = d[key]
            self.fields.append(f)
        self.command = _int(d["command"]) if "command" in d else None
        self.read_command = _int(d["read"]) if "read" in d else None
        self.receiver = d.get("receiver")
        self.rx_sleep = bool(d.get("rx_sleep"))
        self.gate, self.gate_default = d.get("gate"), bool(d.get("gate_default", False))
        self.value_gates = {str(k): v for k, v in d.get("value_gates", {}).items()}

    @property
    def primary(self) -> dict | None:
        return next((f for f in self.fields if "const" not in f), None)

    def store(self, f: dict, value) -> int:
        s = self.setting
        if "const" in f:
            return int(f["const"])
        if s.type == "bool":
            byte = int(f.get("on", 1)) if value else int(f.get("off", 0))
        elif "map" in f:
            byte = f["map"].get(str(value))
            if byte is None:
                raise NotSupported(f"{s.label} cannot be {value!r}")
            byte = _int(byte)
        else:
            byte = int(value) // int(f.get("scale", 1))
            if f.get("signed"):
                byte &= 0xFF
        if not 0 <= byte <= 0xFF:
            raise DriverError(f"{s.label} {value!r} does not fit its field")
        return byte

    def load(self, f: dict | None, byte: int):
        """The setting's value for a stored byte, or None if it is not one the spec allows."""
        s = self.setting
        if f is None:
            f = {}
        if s.type == "bool":
            if byte == int(f.get("on", 1)):
                return True
            return False if byte == int(f.get("off", 0)) else None
        if "map" in f:
            value = next((k for k, b in f["map"].items() if _int(b) == byte), None)
            if value is None:
                return None
            value = int(value) if s.type == "range" or isinstance(s.default, int) else value
        else:
            value = byte - 0x100 if f.get("signed") and byte & 0x80 else byte
            value *= int(f.get("scale", 1))
        return value if s.problem(value) is None else None


@register
class CompxDriver(Driver):
    family = "compx"
    features = frozenset({"battery", "pairing", "reset"})
    timeout_ms = TIMEOUT_MS

    def __init__(self, spec, transport, gate=None, node=None):
        super().__init__(spec, transport, gate, node)
        self.unknown: dict[tuple[int, str], tuple[bytes, bytes]] = {}
        self._index = {b.id: int(b.driver["index"]) for b in spec.buttons}
        self._codecs = {s.id: _SettingCodec(s) for s in spec.settings}
        self.model: dict = {}
        self.cid_mid: tuple[int, int] | None = None
        self.link: int | None = None
        self.firmware: str | None = None
        self.qt_tool = spec.driver.get("protocol_variant") == "qt"
        self.active: int = 0                       # onboard profile active on the mouse
        self._rx: bytes | None = None              # receiver light record (18/19 data)
        self._images: dict[int, bytes] = {}        # EEPROM images read per profile
        # The ATK composite record a setting lives in (None: written as its own field).
        self._band: dict[str, int] = {}
        if not self.qt_tool:
            for start, members in SETTING_BANDS.items():
                for index, setting_id in enumerate(members):
                    codec = self._codecs.get(setting_id)
                    if codec is not None and codec.primary \
                            and codec.primary["field"] == start + 2 * index:
                        self._band[setting_id] = start

    # Transport ---------------------------------------------------------------
    @classmethod
    def _ask(cls, transport, request: bytes, attempts: int = ATTEMPTS) -> bytes:
        """Send one request and return its reply (input report 08, same command).

        HIDUsb paces requests 8 ms apart and resends a write whose reply is not an
        exact echo; reads must come back for the same address.
        """
        command, address = request[1], request[3:5]
        timeout = RESET_TIMEOUT_MS if command == RESET else cls.timeout_ms
        for _ in range(attempts):
            transport.drain()
            transport.sleep(SETTLE_MS)
            transport.write(request)
            deadline = time.monotonic() + timeout / 1000
            while (left := deadline - time.monotonic()) > 0:
                reply = bytes(transport.read(64, max(1, min(50, int(left * 1000)))))[:FRAME_LEN]
                if len(reply) < FRAME_LEN or reply[0] != REPORT_ID or reply[1] != command \
                        or sum(reply) & 0xFF != 0x55:
                    continue                 # status reports (0a), other replies
                if command in (READ, WRITE) and reply[3:5] != address:
                    continue
                if command == WRITE and reply != request:
                    break                    # not acknowledged: send it again
                return reply
        what = f"write at 0x{request[3] << 8 | request[4]:04x}" if command == WRITE \
            else f"command 0x{command:02x}"
        raise DriverError(f"{what} got no reply")

    def _exchange(self, request: bytes) -> bytes:
        try:
            return self._ask(self.transport, request)
        except DriverError as exc:
            raise DriverError(f"{self.spec.name}: {exc}") from None

    def _read(self, address: int, length: int) -> bytes:
        data = bytearray()
        while len(data) < length:
            at, count = address + len(data), min(DATA_LEN, length - len(data))
            reply = self._exchange(frame(READ, at, length=count))
            if reply[5] != count:
                raise DriverError(f"{self.spec.name}: read at 0x{at:04x} returned "
                                  f"{reply[5]} bytes")
            data += reply[6:6 + count]
        return bytes(data)

    @classmethod
    def identify(cls, transport, attempts: int = ATTEMPTS) -> tuple[int, int, int]:
        """Command 01 with four random bytes, as ATK HUB, Delux and Pulsar start."""
        reply = cls._ask(transport, frame(IDENTIFY, data=secrets.token_bytes(4), length=8),
                         attempts)
        if reply[5] != 8:
            raise DriverError("identify reply has an unverified payload length or flag")
        return reply[10], reply[11], reply[12]

    @classmethod
    def probe(cls, node, transport, candidates):
        if any(c.driver.get("read_verification", {}).get("status") == "pending"
               and c.driver.get("protocol_variant") != "qt" for c in candidates):
            # Missing ATK filter/decoder proof cannot choose a model or justify
            # speculative discovery traffic. Preserve the unresolved candidates.
            return list(candidates)
        cid, mid, _ = cls.identify(transport, attempts=1)   # discovery must stay quick
        key = f"{cid},{mid}"
        known = [s for s in candidates if key in s.driver.get("models", {})]
        if not known and (cid, mid) in ((0, 0), (0xFF, 0xFF)):
            raise DriverError("no mouse answered through the receiver")
        return known

    def _switch(self, profile: int) -> None:
        """Make ``profile`` the active onboard profile (read path; writes plan it)."""
        self._exchange(frame(SET_PROFILE, data=bytes([profile])))
        self.transport.sleep(PROFILE_SETTLE_MS)

    @staticmethod
    def _switch_steps(profile: int) -> list[WriteStep]:
        return [WriteStep("output", frame(SET_PROFILE, data=bytes([profile])),
                          f"onboard profile {profile + 1}"),
                WriteStep("delay", ms=PROFILE_SETTLE_MS)]

    # Model data ------------------------------------------------------------------
    def _codec(self) -> tuple[str, int]:
        if self.spec.driver.get("models") and not self.model:
            raise NotSupported(f"{self.spec.name}: this CID/MID is not in the spec, so its "
                               "sensor's DPI encoding is unknown")
        sensor = self.model.get("sensor") or self.spec.driver.get("sensor", "")
        codec = SENSOR_CODECS.get(sensor)
        if codec is None:
            raise NotSupported(f"{self.spec.name}: no DPI encoding for sensor {sensor!r}")
        return codec, int(self.spec.driver.get("double_above", 30000))

    def _gate(self, name: str | None, default: bool) -> tuple[bool, str]:
        """Whether this model's firmware has gate ``name``, and why not."""
        if name is None:
            return True, ""
        gates = self.model.get("gates", {})
        if name not in gates:
            return default, f"{self.model.get('name', self.spec.name)} has no such setting"
        want = gates[name]
        if isinstance(want, bool):
            return want, f"{self.model.get('name', self.spec.name)} has no such setting"
        have, need = _version(self.firmware), _version(want)
        if have is None or need is None or have < need:
            return False, (f"needs firmware {want} or later (the mouse has "
                           f"{self.firmware or 'an unknown version'})")
        return True, ""

    def _check_setting(self, codec: _SettingCodec, value) -> None:
        s = codec.setting
        problem = s.problem(value)
        if problem:
            raise DriverError(problem)
        ok, why = self._gate(codec.gate, codec.gate_default)
        if ok and str(value) in codec.value_gates:
            ok, why = self._gate(codec.value_gates[str(value)], False)
        if not ok:
            raise NotSupported(f"{s.label} {s.text(value)}: {why}")

    def _receiver_kind(self) -> str | None:
        """The receiver light the vendor tool offers on this connection: rgb, single or None."""
        if self.link not in RECEIVER_LINKS:
            return None
        if "receiver_light" in self.spec.driver:    # Delux/Pulsar: one status LED (command 14)
            kind = self.spec.driver["receiver_light"]
            return None if kind == "none" else kind
        kind = RECEIVER_LIGHTS.get(self.node.pid) if self.node is not None else None
        if kind is not None:
            return None if kind == "none" else kind
        return "rgb" if self.link in (5, 8) else None

    # Reading -------------------------------------------------------------------
    def _require_read_reference(self) -> None:
        if "read_verification" in self.spec.driver:
            proof = self.spec.driver["read_verification"]
            if not isinstance(proof, dict) or proof.get("status") != "verified":
                raise NotSupported(f"{self.spec.name}: readback is unavailable pending "
                                   "independent controller traces for profile selection, "
                                   "macro scope and complete reply decoding")

    def read(self) -> MouseConfig:
        self._require_read_reference()
        cid, mid, self.link = self.identify(self.transport)
        self.cid_mid = (cid, mid)
        self.model = dict(self.spec.driver.get("models", {}).get(f"{cid},{mid}", {}))
        info = {"model": self.model.get("name", f"unknown CID/MID {cid},{mid}"),
                "cid_mid": f"{cid},{mid}", "link": LINKS.get(self.link, f"0x{self.link:02x}")}
        try:                                         # ATK HUB getVersion
            reply = self._exchange(frame(VERSION))
            major = str(reply[6]) if self.qt_tool else f"{reply[6]:x}"
            self.firmware = info["firmware"] = f"{major}.{reply[7]:02x}"
        except DriverError:
            self.firmware = None
        count = max(1, self.spec.profiles)
        self.active = self._active_profile(count)
        info["onboard_profile"] = self.active + 1
        self.unknown.clear()
        self._images.clear()
        profiles: list[ProfileConfig | None] = [None] * count
        macros: dict[int, Macro] = {}
        current = self.active
        try:
            for profile in [self.active] + [p for p in range(count) if p != self.active]:
                if profile != current:
                    current = profile
                    self._switch(profile)
                profiles[profile] = self._read_profile(profile)
                if profile == self.active:
                    macros = self._read_macros()
        finally:
            if current != self.active:
                self._switch(self.active)
        settings = self._read_device_settings(profiles)
        try:
            info.update(self._status())
        except DriverError:
            pass
        return MouseConfig(profiles, self.active, macros, info, settings)

    def _active_profile(self, count: int) -> int:
        # Never visit profiles unless the selector to restore is known.
        reply = self._exchange(frame(GET_PROFILE))
        if reply[5] != 1:
            raise DriverError(f"{self.spec.name}: active-profile reply must contain one byte")
        profile = reply[6]
        if not 0 <= profile < count:
            raise DriverError(f"{self.spec.name}: invalid active-profile reply {profile}")
        return profile

    def _read_profile(self, profile: int) -> ProfileConfig:
        image = self._read(0, CONFIG_END)
        self._images[profile] = bytes(image)    # ATK header record preserves bhop/mode bytes
        buttons = {}
        for b in self.spec.buttons:
            index = self._index[b.id]
            rec = image[BUTTONS + 4 * index:BUTTONS + 4 * index + 4]
            block = b""
            if rec[0] == 0x05 and valid(rec):
                block = self._read(SHORTCUTS + 0x20 * index, 20)
            action = self._decode_button(rec, block)
            if action is None:
                self.unknown[(profile, b.id)] = (rec, block)
                action = {"kind": "default"}
            buttons[b.id] = action
        settings = {}
        for s in self.spec.settings:
            codec = self._codecs[s.id]
            f = codec.primary
            if s.scope != "profile" or f is None:
                continue
            at = f["field"]
            raw = image[at:at + 2] if at + 2 <= CONFIG_END else self._read(at, 2)
            value = codec.load(f, raw[0]) if valid(raw) else None
            if value is not None:
                settings[s.id] = value
        return ProfileConfig(buttons, self._decode_dpi(image),
                             POLL_RATES.get(image[0]) if valid(image[0:2]) else None,
                             self._decode_led(image), settings)

    def _read_device_settings(self, profiles: list[ProfileConfig]) -> dict:
        settings: dict[str, object] = {}
        kind = self._receiver_kind()
        self._rx = None
        if kind == "rgb":
            try:
                self._rx = self._exchange(frame(GET_RX_LIGHT))[6:13]
            except DriverError:
                self._rx = None
        zone = self.spec.driver.get("receiver_zone")
        if self._rx is not None and zone:
            for p in profiles:                      # one receiver light, shown in each profile
                p.lighting[zone] = self._rx_state(self._rx)
        for s in self.spec.settings:
            codec = self._codecs[s.id]
            if s.scope != "device":
                continue
            if codec.rx_sleep:
                if self._rx is not None:
                    value = codec.load(codec.primary, self._rx[6])
                    if value is not None:
                        settings[s.id] = value
                continue
            if codec.read_command is None or (codec.receiver and codec.receiver != kind):
                continue
            try:
                reply = self._exchange(frame(codec.read_command))
            except DriverError:
                continue
            value = codec.load(codec.primary, reply[6])
            if value is not None:
                settings[s.id] = value
        return settings

    def _decode_button(self, rec: bytes, block: bytes) -> dict | None:
        """The action a record encodes, or None unless the driver writes it back the same."""
        if not valid(rec):
            return None
        kind, v1, v2 = rec[0], rec[1], rec[2]
        if (kind, v1, v2) in ((0, 0, 0), (1, 0, 0)):      # Delux/Pulsar and ATK HUB "disable"
            return act.make("disabled")
        if kind == 0x09 and v2 == 0 and v1 in (0, 0xFF):  # Delux/Pulsar and ATK HUB cycle
            return act.make("profile", op="cycle")
        if kind == 0x05:
            action = decode_shortcut(block) if (v1, v2) == (0, 0) and block else None
            try:
                encoded = shortcut_block(shortcut_events(action), qt_tool=self.qt_tool) if action else b""
                return action if encoded and block[:len(encoded)] == encoded else None
            except NotSupported:
                return None
        action = self._decode_simple(kind, v1, v2)
        try:
            return action if action and record(*self._record(action)) == bytes(rec) else None
        except (DriverError, NotSupported):
            return None

    def _decode_simple(self, kind: int, v1: int, v2: int) -> dict | None:
        if kind == 0x01 and v2 == 0:
            button = next((n for n, m in MOUSE_MASKS.items() if m == v1), None)
            return button and act.make("mouse", button=button)
        if kind == 0x02 and v2 == 0:
            op = next((n for n, f in DPI_OPS.items() if f == v1), None)
            return op and act.make("dpi", op=op)
        if kind in (0x03, 0x0B) and v2 == 0:
            direction = next((d for d, k in SCROLLS.items() if k == (kind, v1)), None)
            return direction and act.make("scroll", dir=direction)
        if kind == 0x04 and v1:
            return act.make("fire", interval_ms=v1, count=v2)
        if kind == 0x06:
            mode = next((m for m, code in MACRO_MODES.items() if code == v2), None)
            if mode is not None:
                return act.make("macro", slot=v1, mode=mode)
            if 1 <= v2 < MACRO_TOGGLE:
                return act.make("macro", slot=v1, mode="once" if v2 == 1 else "count", count=v2)
            return None
        if kind == 0x07 and (v1, v2) == (0, 0):
            return act.make("polling-cycle")
        if kind == 0x08 and v2 == 0:
            zone = next((z for z, code in LIGHT_TOGGLES.items() if code == v1), None)
            return zone and act.make("lighting-toggle", zone=zone)
        if kind == DPI_LOCK and v2 == 0:
            return act.make("dpi", op="lock", dpi=50 * (v1 + 1))
        if kind == 0x09 and v2 == 0 and PROFILE_SELECT <= v1 < PROFILE_SELECT + 4:
            return act.make("profile", op="select", profile=v1 - PROFILE_SELECT)
        return None

    def _decode_dpi(self, image: bytes) -> DpiConfig | None:
        if self.spec.dpi is None:
            return None
        codec = SENSOR_CODECS.get(self.model.get("sensor") or self.spec.driver.get("sensor", ""))
        slots = self.spec.dpi.stages
        count = image[STAGE_COUNT]
        if not valid(image[STAGE_COUNT:STAGE_COUNT + 2]) or not 1 <= count <= slots or not codec:
            return None
        stages = []
        for slot in range(slots):
            rec = image[DPI + 4 * slot:DPI + 4 * slot + 4]
            value = decode_stage(codec, rec)
            if value is None:
                if slot < count:
                    return None              # an active stage the driver cannot show
                value = (self.spec.dpi.min, self.spec.dpi.min)
            colour = image[DPI_COLORS + 4 * slot:DPI_COLORS + 4 * slot + 4]
            stages.append(DpiStage(value[0], None if value[1] == value[0] else value[1],
                                   tuple(colour[:3]) if self.spec.dpi.stage_colors
                                   and valid(colour) else None, slot < count))
        current = image[STAGE]
        active = current if valid(image[STAGE:STAGE + 2]) and current < count else 0
        return DpiConfig(stages, active)

    def _led_levels(self) -> tuple[tuple, tuple]:
        """The DPI indicator's brightness and speed scales (ATK HUB: 3 each; Delux: 10 and 5)."""
        drv = self.spec.driver
        return tuple(drv.get("led_brightness", LED_BRIGHTNESS)), tuple(drv.get("led_speed", LED_SPEED))

    def _decode_led(self, image: bytes) -> dict[str, ZoneState]:
        lighting: dict[str, ZoneState] = {}
        zone = next((z for z in self.spec.zones if z.id == self.spec.driver.get("dpi_led")), None)
        if zone is not None:
            brightness_levels, speed_levels = self._led_levels()
            led = image[DPI_LED:DPI_LED + 8]
            mode, brightness, speed, enable = led[0] if valid(led[0:2]) else 2, led[2], led[4], led[6]
            name = next((n for n, m in LED_MODES.items() if m == mode), "steady")
            if valid(led[6:8]) and enable == 0:
                name = "off"
            lighting[zone.id] = ZoneState(
                name, (255, 255, 255),
                _percent(brightness, brightness_levels) if valid(led[2:4]) else 50,
                _percent(speed, speed_levels) if valid(led[4:6]) else 50)
        light = self.spec.driver.get("light_zone")
        if light:
            rec, enable = image[LIGHT:LIGHT + 7], image[LIGHT_ENABLE:LIGHT_ENABLE + 2]
            levels = tuple(self.spec.driver.get("light_levels", RX_LEVELS))
            if check(rec[:6]) == rec[6] and rec[0] in RX_MODES:
                name = RX_MODES[rec[0]]
                if valid(enable) and enable[0] == 0:
                    name = "off"
                lighting[light] = ZoneState(name, tuple(rec[1:4]), _percent(rec[5], levels),
                                            _percent(rec[4], levels))
        return lighting

    @staticmethod
    def _rx_state(rx: bytes) -> ZoneState:
        """ATK HUB's receiver light: mode, r, g, b, speed, brightness (0/5/9 each)."""
        def percent(byte):
            return {0: 10, 5: 50, 9: 100}.get(byte, 50)
        return ZoneState(RX_MODES.get(rx[0], "cycle"), tuple(rx[1:4]), percent(rx[5]),
                         {0: 0, 5: 50, 9: 100}.get(rx[4], 50))

    def _read_macros(self) -> dict[int, Macro]:
        if self.spec.macros is None:
            return {}
        macros = {}
        for slot in range(self.spec.macros.slots):
            base = MACROS + MACRO_SIZE * slot
            count = self._read(base + 0x1F, 1)[0]
            if not 1 <= count <= 70:
                continue
            raw = self._read(base, 0x21 + 5 * count)
            macro = decode_macro(raw, qt_tool=self.qt_tool)
            if macro is not None:
                macros[slot] = macro
        return macros

    def _status(self) -> dict:
        reply = self._exchange(frame(BATTERY))
        level, charging = reply[6], reply[7]
        if level > 100:
            raise DriverError(f"{self.spec.name}: invalid battery reply")
        return {"battery": level, "charging": bool(charging)}

    # Planning --------------------------------------------------------------------
    def _record(self, action: dict) -> tuple[int, int, int]:
        """[class, value 1, value 2] of a button record (not for keys and media keys)."""
        kind, drv = action["kind"], self.spec.driver
        if kind == "disabled":
            return tuple(drv.get("disabled", (1, 0, 0)))
        if kind == "mouse":
            return 0x01, MOUSE_MASKS[action["button"]], 0
        if kind == "dpi" and action["op"] in DPI_OPS:
            return 0x02, DPI_OPS[action["op"]], 0
        if kind == "scroll":
            return (*SCROLLS[action["dir"]], 0)
        if kind == "fire" and action["interval_ms"]:
            return 0x04, action["interval_ms"], action["count"]
        if kind == "macro":
            mode = MACRO_MODES.get(action["mode"], 1 if action["mode"] == "once" else None)
            if mode is None and not 1 <= action["count"] < MACRO_TOGGLE:
                raise DriverError("a macro repeat count must be 1-252")
            return 0x06, action["slot"], action["count"] if mode is None else mode
        if kind == "polling-cycle":
            return 0x07, 0, 0
        if kind == "lighting-toggle":
            return 0x08, LIGHT_TOGGLES[action["zone"]], 0
        if kind == "dpi" and action["op"] == "lock":   # Delux DPIChange: dpi / 50 - 1
            codec, _ = self._codec()
            raw = action["dpi"] // 50 - 1
            if codec not in ("x50", "ultra") or action["dpi"] % 50 or not 0 <= raw <= 0xFF:
                raise NotSupported(f"{self.spec.name} cannot lock at {action['dpi']} DPI")
            return DPI_LOCK, raw, 0
        if kind == "profile" and action["op"] == "cycle":
            return 0x09, int(drv.get("profile_cycle", 0xFF)), 0
        if kind == "profile" and action["op"] == "select" and 0 <= action["profile"] < 4:
            return 0x09, PROFILE_SELECT + action["profile"], 0
        raise NotSupported(f"{self.spec.name} buttons cannot do {act.describe(action)}")

    def _binding(self, action: dict, index: int) -> list[bytes]:
        """The writes for one button: a key's shortcut block first, then its record.

        ATK HUB's setShortcutAction pads its [count, events, check] block into
        one or two 10-byte EEPROM writes (it.create at keyShortcuts + 10*n);
        the Qt tools send the actual 3n+2 bytes in a single final frame."""
        at = BUTTONS + 4 * index
        if action["kind"] in ("key", "consumer"):
            block = shortcut_block(shortcut_events(action), qt_tool=self.qt_tool)
            return [*_writes(SHORTCUTS + 0x20 * index, block),
                    frame(WRITE, at, record(0x05, 0, 0))]
        return [frame(WRITE, at, record(*self._record(action)))]

    def _button_writes(self, profile: int, button_id: str, action: dict) -> list[bytes]:
        index = self._index[button_id]
        if action["kind"] != "default":
            return self._binding(act.normalize(action), index)
        if (profile, button_id) in self.unknown:   # restore exactly what was read
            rec, block = self.unknown[(profile, button_id)]
            writes = _writes(SHORTCUTS + 0x20 * index, block) if block else []
            return writes + [frame(WRITE, BUTTONS + 4 * index, rec)]
        return self._binding(act.normalize(self.spec.button(button_id).default), index)

    def _stage_records(self, dpi: DpiConfig, codec: str, double_above: int) -> list[bytes]:
        return [encode_stage(codec, s.x, s.x if s.y is None else s.y, double_above)
                for s in dpi.stages if s.enabled]

    def _pair_writes(self, base: int, new: list[bytes] | None, old: list[bytes] | None,
                     label: str) -> list[tuple[bytes, str]]:
        """ATK HUB Je/et: two four-byte records per eight-byte EEPROM write
        (addresses dpi1/dpi3/dpi5/dpi7 and their colour equivalents); a stage
        the vendor's dpiList no longer holds is written as zeros, as the vendor
        class leaves an unset record's bytes zero."""
        writes = []
        for pair in range((self.spec.dpi.stages if self.spec.dpi else 8) // 2):
            halves, changed = [], old is None
            for index in (2 * pair, 2 * pair + 1):
                now = new[index] if new is not None and index < len(new) else None
                was = old[index] if old is not None and index < len(old) else None
                changed |= now != was
                halves.append(now if now is not None else b"\0\0\0\0")
            if changed:
                writes.append((frame(WRITE, base + 8 * pair, halves[0] + halves[1]),
                               label.format(first=2 * pair + 1, second=2 * pair + 2)))
        return writes

    def _dpi_selector(self, old: DpiConfig | None, new: DpiConfig) -> tuple[int, int] | None:
        """(stage count, current stage) after the edit, when either changed; else None."""
        count = sum(1 for s in new.stages if s.enabled)
        current = sum(1 for s in new.stages[:new.active] if s.enabled) \
            if 0 <= new.active < len(new.stages) and new.stages[new.active].enabled else 0
        if old is None:
            return count, current
        old_count = sum(1 for s in old.stages if s.enabled)
        old_current = sum(1 for s in old.stages[:old.active] if s.enabled) \
            if 0 <= old.active < len(old.stages) and old.stages[old.active].enabled else 0
        return None if (count, current) == (old_count, old_current) else (count, current)

    def _dpi_writes(self, old: DpiConfig | None, new: DpiConfig) -> list[tuple[bytes, str]]:
        codec, double_above = self._codec()
        enabled = [s for s in new.stages if s.enabled]
        limit = self.spec.dpi.stages if self.spec.dpi else 8
        if not 1 <= len(enabled) <= limit:
            raise DriverError(f"{self.spec.name} takes 1-{limit} DPI stages")
        records = [encode_stage(codec, s.x, s.x if s.y is None else s.y, double_above)
                   for s in enabled]
        before = self._stage_records(old, codec, double_above) if old else None
        before_stages = [s for s in old.stages if s.enabled] if old else []
        writes = []
        if self.qt_tool:
            # Delux/Pulsar ProtocolDataUpdate: one changed four-byte record at a time.
            for slot, stage in enumerate(enabled):
                rec = records[slot]
                prev_rec = before[slot] if before and slot < len(before) else None
                if prev_rec is None or prev_rec != rec:
                    y = stage.x if stage.y is None else stage.y
                    size = f"{stage.x}" + (f"x{y}" if y != stage.x else "")
                    writes.append((frame(WRITE, DPI + 4 * slot, rec), f"DPI stage {slot + 1}: {size}"))
                prev = before_stages[slot] if slot < len(before_stages) else None
                if self.spec.dpi and self.spec.dpi.stage_colors and stage.color is not None \
                        and (prev is None or prev.color != stage.color):
                    writes.append((frame(WRITE, DPI_COLORS + 4 * slot, record(*stage.color)),
                                   f"DPI stage {slot + 1} colour"))
            if len(enabled) != len(before_stages):
                writes.append((frame(WRITE, STAGE_COUNT, field(len(enabled))),
                               f"DPI: {len(enabled)} stages"))
            current = 0
            if 0 <= new.active < len(new.stages) and new.stages[new.active].enabled:
                current = sum(1 for s in new.stages[:new.active] if s.enabled)
            old_current = None
            if old and 0 <= old.active < len(old.stages) and old.stages[old.active].enabled:
                old_current = sum(1 for s in old.stages[:old.active] if s.enabled)
            if current != old_current:
                writes.append((frame(WRITE, STAGE, field(current)), f"DPI: stage {current + 1}"))
            return writes
        writes += self._pair_writes(DPI, records, before, "DPI stages {first} and {second}")
        if self.spec.dpi and self.spec.dpi.stage_colors:
            oldc = None
            if old is not None:
                oldc = [record(*s.color) if s.color is not None else None
                        for s in old.stages if s.enabled]
            colors = []
            for slot, stage in enumerate(enabled):
                rec = record(*stage.color) if stage.color is not None else None
                if rec is None and oldc and slot < len(oldc):
                    rec = oldc[slot]        # no new colour: leave the stored one alone
                colors.append(rec)
            writes += self._pair_writes(DPI_COLORS, colors, oldc,
                                        "DPI stage colours {first} and {second}")
        return writes

    def _header_write(self, profile: int, old: MouseConfig,
                      new: MouseConfig) -> tuple[bytes, str]:
        """ATK HUB je record at 0x0000: polling, stage count, current stage and
        the bhop/button-mode bytes, which the vendor carries through its own
        device state and QindaMouse preserves from the last read."""
        new_conf = new.profiles[profile] if 0 <= profile < len(new.profiles) else old.profile()
        old_conf = old.profiles[profile] if 0 <= profile < len(old.profiles) else old.profile()
        rate = new_conf.polling if new_conf.polling is not None else old_conf.polling
        if rate is None or rate not in POLL_CODES:
            raise NotSupported(f"{self.spec.name}: the current polling rate is unknown")
        dpi = new_conf.dpi or old_conf.dpi
        if dpi is None:
            raise NotSupported(f"{self.spec.name}: the DPI layout is unknown")
        count = sum(1 for s in dpi.stages if s.enabled)
        current = sum(1 for s in dpi.stages[:dpi.active] if s.enabled) \
            if 0 <= dpi.active < len(dpi.stages) and dpi.stages[dpi.active].enabled else 0
        image = self._images.get(profile)
        if image is None:
            raise NotSupported(f"{self.spec.name}: the ATK polling/stage record also carries "
                               "bhop and button-mode bytes the driver cannot predict; read "
                               "the mouse before changing polling or DPI stages")
        data = field(POLL_CODES[rate]) + field(count) + field(current) + image[6:10]
        return frame(WRITE, POLLING, data), f"polling {rate} Hz"

    def _polling_write(self, rate: int) -> tuple[bytes, str]:
        """The Qt tools' two-byte polling field write (ProtocolDataUpdate)."""
        self._check_polling(rate)
        return frame(WRITE, POLLING, field(POLL_CODES[rate])), f"polling {rate} Hz"

    def _check_polling(self, rate: int) -> None:
        if rate not in POLL_CODES or rate not in self.spec.polling:
            raise NotSupported(f"{self.spec.name} cannot poll at {rate} Hz")
        if rate > 1000 and self.link is not None and rate not in LINK_RATES.get(self.link, ()):
            raise NotSupported(f"{rate} Hz needs a faster link than the "
                               f"{LINKS.get(self.link, 'current one')}")

    def _led_record(self, state: ZoneState) -> bytes:
        """ATK HUB's DPI light record: mode, brightness, speed, enable (mode 00 00 when off)."""
        if state.mode not in ("off", *LED_MODES):
            raise NotSupported(f"the DPI indicator has no {state.mode!r} mode")
        brightness_levels, speed_levels = self._led_levels()
        mode = b"\0\0" if state.mode == "off" else field(LED_MODES[state.mode])
        return (mode + field(_level(state.brightness, brightness_levels))
                + field(_level(state.speed, speed_levels)) + field(0 if state.mode == "off" else 1))

    def _led_writes(self, old: ZoneState | None, new: ZoneState) -> list[tuple[bytes, str]]:
        rec = self._led_record(new)
        known = old is not None and old.mode in ("off", *LED_MODES)
        if known and self._led_record(old) == rec:
            return []
        label = f"DPI indicator: {new.mode}"
        if self.spec.driver.get("led_style") != "fields":
            return [(frame(WRITE, DPI_LED, rec), label)]
        # Delux/Pulsar ProtocolDataUpdate: each changed field on its own; "off" only clears
        # the enable field and keeps the mode the indicator returns to.
        before = self._led_record(old) if known else b"\xff" * 8
        return [(frame(WRITE, DPI_LED + at, rec[at:at + 2]), label)
                for at in range(0, 8, 2)
                if rec[at:at + 2] != before[at:at + 2] and not (at == 0 and new.mode == "off")]

    def _light_writes(self, old: ZoneState | None, new: ZoneState) -> list[tuple[bytes, str]]:
        """The decoration light (Delux LedBar): 7-byte record at 0x00a0, enable at 0x00a7."""
        mode = next((m for m, name in RX_MODES.items() if name == new.mode), None)
        if mode is None:
            raise NotSupported(f"{self.spec.name}: the light has no {new.mode!r} effect")
        levels = tuple(self.spec.driver.get("light_levels", RX_LEVELS))

        def body(state, mode_byte):
            data = bytes((mode_byte, *state.color, _level(state.speed, levels),
                          _level(state.brightness, levels)))
            return data + bytes((check(data),))
        writes = []
        label = f"light: {new.mode}"
        old_mode = next((m for m, name in RX_MODES.items() if old and name == old.mode), None)
        if new.mode != "off":
            rec = body(new, mode)
            if old is None or old.mode == "off" or body(old, old_mode) != rec:
                writes.append((frame(WRITE, LIGHT, rec), label))
        if old is None or (old.mode == "off") != (new.mode == "off"):
            writes.append((frame(WRITE, LIGHT_ENABLE, field(0 if new.mode == "off" else 1)),
                           label))
        return writes

    def _setting_writes(self, setting_id: str, value, old_settings=None, new_settings=None,
                        profile: int | None = None) -> list[tuple[bytes, str]]:
        codec = self._codecs.get(setting_id)
        if codec is None:
            raise NotSupported(f"{self.spec.name} has no setting {setting_id!r}")
        s = codec.setting
        self._check_setting(codec, value)
        label = f"{s.label}: {s.text(value)}"
        if any(f.get("field") in (0xbd, 0xbf) for f in codec.fields):
            raise NotSupported("sensor rotation needs a verified combined four-byte record")
        band = self._band.get(setting_id)
        if band is not None:
            # ATK HUB writes the whole at/st record: the edited value plus every
            # neighbouring value as last read or staged, each with its check byte.
            # A neighbour the config does not carry keeps its read bytes verbatim.
            image = self._images.get(profile) if profile is not None else None
            data = bytearray()
            for index, member in enumerate(SETTING_BANDS[band]):
                member_codec = self._codecs.get(member)
                current = (new_settings or {}).get(member)
                if current is not None and member_codec is not None:
                    # A staged neighbour rides along in the record: check it too,
                    # since its own change may be deduplicated into this one.
                    self._check_setting(member_codec, current)
                if current is None:
                    current = (old_settings or {}).get(member)
                if member_codec is None or member_codec.primary is None or current is None:
                    if image is not None:
                        data += image[band + 2 * index:band + 2 * index + 2]
                        continue
                    other = self._codecs.get(member)
                    what = other.setting.label if other else member
                    raise NotSupported(f"{self.spec.name}: {what} is unknown, so the {s.label} "
                                       "record cannot be rebuilt; read the mouse first")
                data += field(member_codec.store(member_codec.primary, current))
            return [(frame(WRITE, band, bytes(data)), label)]
        if codec.command is not None:
            if codec.receiver and codec.receiver != self._receiver_kind():
                raise NotSupported(f"{s.label} is set through the mouse's receiver; "
                                   "connect the mouse through it")
            byte = codec.store(codec.primary or {}, value)
            return [(frame(codec.command, data=bytes([byte]).ljust(DATA_LEN, b"\0")), label)]
        if not codec.fields:
            raise NotSupported(f"{self.spec.name}: {s.label} has no stored field")
        return [(frame(WRITE, f["field"], field(codec.store(f, value))), label)
                for f in codec.fields]

    @staticmethod
    def _rx_record(state: ZoneState, sleep: int) -> bytes:
        """Receiver light data for command 18: mode, r, g, b, speed, brightness, sleep."""
        mode = next((m for m, name in RX_MODES.items() if name == state.mode), None)
        if mode is None:
            raise NotSupported(f"the receiver light has no {state.mode!r} mode")

        def level(percent):
            return RX_LEVELS[min(2, max(0, round(percent / 50)))]
        return bytes((mode, *state.color, level(state.speed), level(state.brightness), sleep))

    def _rx_writes(self, changes, new: MouseConfig) -> list[tuple[bytes, str]]:
        zone = self.spec.driver.get("receiver_zone")
        sleep_id = next((s.id for s in self.spec.settings if self._codecs[s.id].rx_sleep), None)
        state = None
        sleep_changed = False
        for c in changes:
            if c.kind == "zone" and c.key == zone and zone:
                state = c.new                       # the profile edited last wins
            if c.kind == "setting" and c.key == sleep_id and c.profile < 0:
                sleep_changed = True
        if state is None and not sleep_changed:
            return []
        if self._receiver_kind() != "rgb" or self._rx is None:
            raise NotSupported(f"{self.spec.name}: the receiver light is set through an 8K or "
                               "NearLink receiver; connect the mouse through it")
        if state is None:
            state = self._rx_state(self._rx)
        sleep = self._rx[6]
        if sleep_id is not None and sleep_id in new.settings:
            codec = self._codecs[sleep_id]
            self._check_setting(codec, new.settings[sleep_id])
            sleep = codec.store(codec.primary or {}, new.settings[sleep_id])
        data = self._rx_record(state, sleep)
        return [(frame(SET_RX_LIGHT, data=data.ljust(DATA_LEN, b"\0")),
                 f"receiver light: {state.mode}")]

    def _macro_writes(self, slot: int, macro: Macro | None) -> list[tuple[bytes, str]]:
        if self.spec.macros is None or not 0 <= slot < self.spec.macros.slots:
            raise DriverError(f"{self.spec.name} has no macro slot {slot + 1}")
        base = MACROS + MACRO_SIZE * slot
        if macro is None or not macro.events:          # ATK HUB's _resetMacro image
            if self.qt_tool:
                raise NotSupported("Qt-tool macro clear has no independent reference sequence")
            return [(w, f"macro {slot + 1}: clear")
                    for w in _writes(base, MACRO_HEADER + b"\0", MACRO_SIZE)]
        image = macro_image(macro, qt_tool=self.qt_tool)
        padded = None if self.qt_tool else min(MACRO_SIZE, -(-len(image) // DATA_LEN) * DATA_LEN)
        return [(w, f"macro {slot + 1}") for w in _writes(base, image, padded)]

    def plan(self, old: MouseConfig, new: MouseConfig) -> list[WriteStep]:
        if len(new.profiles) != self.spec.profiles or not 0 <= new.active_profile < len(new.profiles):
            raise DriverError(f"{self.spec.name} has {self.spec.profiles} onboard profiles")
        changes = diff(old, new)
        device: list[tuple[bytes, str]] = []
        per_profile: dict[int, list[tuple[bytes, str]]] = {}
        headers: dict[int, bool] = {}    # ATK: profiles needing the je record at 0x0000
        bands: set[tuple[int, int]] = set()   # ATK composite records already planned
        rx_zone = self.spec.driver.get("receiver_zone")
        for c in changes:              # macros before the buttons that may play them
            if c.kind == "macro":
                device += self._macro_writes(int(c.key), c.new)
        for c in changes:
            writes = per_profile.setdefault(c.profile, []) if c.profile >= 0 else None
            if c.kind == "button":
                action = act.normalize(c.new)
                writes += [(w, f"{c.key}: {act.describe(action)}")
                           for w in self._button_writes(c.profile, c.key, action)]
            elif c.kind == "dpi":
                writes += self._dpi_writes(c.old, c.new)
                if not self.qt_tool and self._dpi_selector(c.old, c.new) is not None:
                    headers[c.profile] = True
            elif c.kind == "polling":
                if self.qt_tool:
                    writes.append(self._polling_write(c.new))
                else:                  # ATK HUB sends polling inside the je record
                    self._check_polling(c.new)
                    headers[c.profile] = True
            elif c.kind == "zone":
                if c.key == rx_zone and rx_zone:
                    continue                         # one receiver light: _rx_writes
                if c.key == self.spec.driver.get("light_zone"):
                    writes += self._light_writes(c.old, c.new)
                    continue
                if c.key != self.spec.driver.get("dpi_led"):
                    raise NotSupported(f"{self.spec.name} has no lighting zone {c.key!r}")
                writes += self._led_writes(c.old, c.new)
            elif c.kind == "setting":
                codec = self._codecs.get(c.key)
                if codec is not None and codec.rx_sleep:
                    continue
                band = self._band.get(c.key)
                if band is not None and (c.profile, band) in bands:
                    continue      # one complete record, however many of its settings changed
                if band is not None:
                    bands.add((c.profile, band))
                old_settings = old.profiles[c.profile].settings \
                    if 0 <= c.profile < len(old.profiles) else {}
                new_settings = new.profiles[c.profile].settings \
                    if 0 <= c.profile < len(new.profiles) else {}
                (writes if writes is not None else device).extend(
                    self._setting_writes(c.key, c.new, old_settings, new_settings, c.profile))
        device += self._rx_writes(changes, new)
        steps = [WriteStep("output", data, label) for data, label in device]
        current = old.active_profile
        for profile in sorted(p for p, w in per_profile.items() if w or headers.get(p)):
            if profile != current:
                steps += self._switch_steps(profile)
                current = profile
            if headers.get(profile):
                data, label = self._header_write(profile, old, new)
                steps.append(WriteStep("output", data, f"profile {profile + 1} {label}"
                                       if len(new.profiles) > 1 else label))
            steps += [WriteStep("output", data, f"profile {profile + 1} {label}"
                                if len(new.profiles) > 1 else label)
                      for data, label in per_profile[profile]]
        if current != new.active_profile:
            steps += self._switch_steps(new.active_profile)
        return steps

    # Writing -----------------------------------------------------------------------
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
                self._exchange(step.data)
            except DriverError as exc:
                if index:
                    raise DriverError(f"{exc}. Writes acknowledged before it are stored; "
                                      "read the mouse again before retrying.") from None
                raise
            if step.data[1] == SET_PROFILE:
                self.active = step.data[6]

    def write(self, old, new, progress=None):
        steps = super().write(old, new, progress)
        for c in diff(old, new):
            if c.kind == "button" and c.new.get("kind") != "default":
                self.unknown.pop((c.profile, c.key), None)
        if self._rx is not None:
            zone = self.spec.driver.get("receiver_zone")
            state = new.profile().lighting.get(zone) if zone else None
            if state is not None:
                sleep = self._rx[6]
                for s in self.spec.settings:
                    if self._codecs[s.id].rx_sleep and s.id in new.settings:
                        sleep = self._codecs[s.id].store(self._codecs[s.id].primary or {},
                                                         new.settings[s.id])
                self._rx = self._rx_record(state, sleep)
        return steps

    # Operations ----------------------------------------------------------------------
    def operations(self) -> list[Operation]:
        clears = self.spec.driver.get("reset_macros", True)
        ops = [Operation(
            "factory-reset", "Restore factory settings",
            "Sends the firmware's factory reset (command 09)" +
            (" and clears the macro slots, as ATK HUB's Restore does." if clears else
             ", as the vendor software's Restore does."),
            "The host reset request and empty-slot sequence are decoded; complete device "
            "effects and profile scope remain unverified. Hardware execution is unavailable "
            "pending protocol proof.", "rotate-ccw")]
        if self.link in RECEIVER_LINKS:
            ops.insert(0, Operation(
                "pair", "Pair a mouse with this receiver",
                "Candidate receiver pairing request; complete timing remains unverified.",
                "Pairing is unavailable while its complete request sequence, timing and "
                "mouse gesture are being verified.",
                "link"))
        return ops

    def operation_steps(self, op_id: str) -> list[WriteStep]:
        if op_id == "factory-reset":
            steps = [WriteStep("output", frame(RESET), "factory reset")]
            for slot in range(MACRO_SLOTS if self.spec.driver.get("reset_macros", True) else 0):
                # ATK HUB resetDevice: _resetMacro; Qt tools send only command 09.
                steps += [WriteStep("output", w, f"macro {slot + 1}: clear")
                          for w in _writes(MACROS + MACRO_SIZE * slot, MACRO_HEADER + b"\0",
                                           MACRO_SIZE)]
            return steps
        raise NotSupported(f"{self.spec.name}: no operation {op_id!r}")

    def run_operation(self, op_id: str, progress=None) -> str:
        if op_id != "pair":
            return super().run_operation(op_id, progress)
        if op_id not in {op.id for op in self.operations()}:
            raise NotSupported(f"{self.spec.name}: pairing needs the mouse's receiver")
        self.gate.check(self.spec)
        drv = self.spec.driver
        if "pair_cid" in drv:          # Delux/Pulsar EnterDonglePairOnlyCid: 00 00 cid, length 2
            request = frame(PAIR, data=bytes((0, 0, int(drv["pair_cid"]))), length=2)
        else:                          # ATK HUB startPairing: cid, mid (0, 0 for any)
            cid, mid = self.cid_mid if self.cid_mid and self.model else (0, 0)
            request = frame(PAIR, data=bytes((cid, mid)))
        self._exchange(request)
        for second in range(PAIR_SECONDS):                       # getPairingStatus
            if progress:
                progress(second, PAIR_SECONDS, "waiting for the mouse")
            self.transport.sleep(1000)
            status = self._exchange(frame(PAIR_STATUS))[6]
            if status == PAIRED:
                return "Pair a mouse with this receiver: paired"
            if status == PAIR_FAILED:
                raise DriverError(f"{self.spec.name}: the receiver reports that pairing failed")
        raise DriverError(f"{self.spec.name}: no mouse paired within {PAIR_SECONDS} seconds")

    # Backups and live status ---------------------------------------------------------
    def backup(self) -> dict:
        """Every onboard profile's EEPROM image (0x0000-0x1aff), back on the active one."""
        self._require_read_reference()
        self.identify(self.transport)
        count = max(1, self.spec.profiles)
        active = self._active_profile(count) if count > 1 else 0
        images = []
        current = active
        try:
            for profile in range(count):
                if profile != current:
                    current = profile
                    self._switch(profile)
                images.append(self._read(0, IMAGE_END).hex())
        finally:
            if current != active:
                self._switch(active)
        return {"family": self.family, "start": 0, "active": active, "profiles": images}

    def restore(self, image: dict) -> None:
        """Write back every 10-byte chunk that differs from the image, profile by profile."""
        self.gate.check(self.spec)
        if self.spec.driver.get("raw_restore") == "unverified":
            raise NotSupported("raw CompX restore is unavailable: vendor tools write only decoded records")
        if image.get("family") != self.family or image.get("start", 0) != 0:
            raise DriverError("not a CompX backup image")
        current = self.backup()
        now = active = current["active"]
        live = [bytes.fromhex(p) for p in current["profiles"]]
        if "profiles" in image:
            saved = dict(enumerate(bytes.fromhex(p) for p in image["profiles"]))
            active = int(image.get("active", 0))
        else:                          # an older one-profile backup: the profile it came from
            saved = {now: bytes.fromhex(image.get("data", ""))}
        if not 0 <= active < len(live):
            raise DriverError(f"backup selects a profile outside {self.spec.name}'s range")
        if any(len(p) != IMAGE_END for p in saved.values()) or not set(saved) <= set(range(len(live))):
            raise DriverError(f"backup image does not hold {IMAGE_END}-byte profiles of "
                              f"{self.spec.name}")
        steps: list[WriteStep] = []
        for profile, data in sorted(saved.items()):
            chunks = [WriteStep("output", frame(WRITE, at, data[at:at + DATA_LEN]),
                                f"restore profile {profile + 1} 0x{at:04x}")
                      for at in range(0, IMAGE_END, DATA_LEN)
                      if data[at:at + DATA_LEN] != live[profile][at:at + DATA_LEN]]
            if chunks and profile != now:
                steps += self._switch_steps(profile)
                now = profile
            steps += chunks
        if now != active:
            steps += self._switch_steps(active)
        if steps:
            self.execute(steps)

    def status(self) -> dict:
        self._require_read_reference()
        count = max(1, self.spec.profiles)
        return {"active_profile": self._active_profile(count) if count > 1 else 0,
                **self._status()}
