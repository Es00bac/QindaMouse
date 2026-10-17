"""CompX driver: ATK/VXE, Delux and Pulsar mice on CompX, Nordic and WCH controllers.

The protocol is docs/protocols/compx.md, decoded from three vendor tools that
agree on it: ATK HUB 3.2.28 (Electron JavaScript, the CompX mouse controller),
the Delux Gaming Driver 1.0.1.2 and Pulsar Hub 1.32r2 (both on the Jiangmeng
HIDUsb.dll; Delux ships its object files and PDB, so names are known).

Every request is a 17-byte output report 08: ``08 cmd 00 addr_hi addr_lo len
data[10] check`` with ``check = 0x55 - sum(bytes 0..15)``. The mouse (or the
receiver it is paired with) answers on input report 08 with the same command;
an EEPROM write (07) is acknowledged by an exact echo of the request, an
EEPROM read (08) returns the bytes in the data field. The settings live in a
flat EEPROM image: polling and DPI records from 0x0000, button records at
0x0060, keyboard/media "shortcut" blocks at 0x0100, macros at 0x0300. Most
fields carry their own check byte (``0x55 - value``), so a field whose check
fails is read as unknown and never rewritten.

Models differ only in data (spec ``driver``): the record index of each button,
the sensor whose DPI encoding the firmware expects, the CID/MID pairs that
identify the model through a shared receiver or wired PID, and the records the
model's vendor tool uses for "disabled" and "profile cycle". ``probe`` asks a
receiver for the paired mouse's CID/MID (command 01, as every vendor tool does
at startup) and keeps the specs that list it.

Unknown firmware records. A button record (with its shortcut block, for class
05) that the driver would not write back byte for byte reads as
``{"kind": "default"}``; its raw bytes stay in ``self.unknown`` and are written
back unchanged when ``default`` is planned for that button. ``plan`` writes only
records whose value changed.

Do not send: 05/06/13 (receiver pairing), 09 (factory reset), 0D (USB firmware
upgrade mode), 11 (Delux/Pulsar "MTK mode"), the Pulsar calibration and
serial-number commands, and anything to a receiver in boot mode (usage page
ff02, ids in ``registry.BOOTLOADERS``).
"""
from __future__ import annotations

import secrets
import time

from .. import actions as act
from ..diff import diff
from ..driver import Driver, DriverError, NotSupported, WriteStep, register
from ..model import (DpiConfig, DpiStage, Macro, MacroEvent, MouseConfig, ProfileConfig,
                     ZoneState)

REPORT_ID = 0x08
FRAME_LEN = 17
DATA_LEN = 10

IDENTIFY, BATTERY, WRITE, READ, GET_PROFILE, VERSION = 0x01, 0x04, 0x07, 0x08, 0x0E, 0x12

POLLING = 0x0000          # [code, check]
STAGE_COUNT = 0x0002      # [count, check]
STAGE = 0x0004            # [current stage, check]
DPI = 0x000C              # 8 x [x, y, ex, check]
DPI_COLORS = 0x002C       # 8 x [r, g, b, check]
DPI_LED = 0x004C          # [mode, chk, brightness, chk, speed, chk, enable, chk]
BUTTONS = 0x0060          # 16 x [class, v1, v2, check]
SHORTCUTS = 0x0100        # 16 x 0x20: count, count x [state|type, v1, v2], check
MACROS = 0x0300           # 16 x 0x180: name (31), count, count x 5 bytes, check
MACRO_SIZE = 0x0180
CONFIG_END = 0x00C0       # what Delux's UsbServer_ReadAllFlashData reads
IMAGE_END = 0x1B00        # backups: everything up to the PAW3955 DPI records

SETTLE_MS = 8             # HIDUsb waits 8 ms before each request
TIMEOUT_MS = 1000         # HIDUsb resends after 1 s
ATTEMPTS = 3              # ATK HUB gives up after three retries

POLL_CODES = {1000: 0x01, 500: 0x02, 250: 0x04, 125: 0x08, 2000: 0x10, 4000: 0x20, 8000: 0x40}
POLL_RATES = {code: rate for rate, code in POLL_CODES.items()}
# The link byte of the 01 reply, and the rates ATK HUB offers on each link.
LINKS = {0: "1K receiver", 1: "4K receiver", 2: "cable (1K)", 3: "cable (8K)",
         4: "2K receiver", 5: "8K receiver", 6: "cable (2K)", 7: "cable (4K)", 8: "NearLink"}
LINK_RATES = {1: (2000, 4000), 3: (2000, 4000, 8000), 4: (2000,), 5: (2000, 4000, 8000),
              8: (2000, 4000, 8000)}

MOUSE_MASKS = {"left": 0x01, "right": 0x02, "middle": 0x04, "back": 0x08, "forward": 0x10}
DPI_OPS = {"cycle": 1, "up": 2, "down": 3}
SCROLLS = {"up": (0x0B, 1), "down": (0x0B, 2), "left": (0x03, 1), "right": (0x03, 2)}
MACRO_HOLD, MACRO_TOGGLE = 0xFE, 0xFD      # ATK: stop on release; until pressed again
PROFILE_SELECT = 0xA1                      # profile n is 0xa1 + n (ATK HUB, 1-4)
DOWN, UP = 0x80, 0x40                      # event state bits; type in the low nibble
T_MODIFIER, T_KEY, T_MEDIA, T_MOUSE = 0, 1, 2, 4
LED_MODES = {"steady": 1, "breathing": 2}           # the record at 0x004c
LED_BRIGHTNESS = (16, 128, 255)            # ATK HUB low / medium / high
LED_SPEED = (1, 3, 5)                      # ATK HUB slow / medium / fast
MACRO_HEADER = bytes([8]) + bytes([2] * 8) + bytes([0xFF] * 22)   # ATK HUB's name field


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


def _writes(address: int, data: bytes, limit: int | None = None) -> list[bytes]:
    """10-byte EEPROM writes; the last one is padded with zeros up to ``limit``."""
    out = []
    for start in range(0, len(data), DATA_LEN):
        chunk = data[start:start + DATA_LEN]
        if limit is not None:
            chunk = chunk.ljust(min(DATA_LEN, limit - start), b"\0")
        out.append(frame(WRITE, address + start, chunk))
    return out


# --- DPI encodings (ATK HUB "de"/"ue" per sensor; Delux and Pulsar DPIRange) -------------

# PAW3395SE/PAW3311 table: register value for 50..10000 DPI in 50s. Values from
# 5050 on may be doubled with the ex bit (0x02 x, 0x20 y), reaching 18000.
_TABLE_SE = bytes.fromhex(
    "01020304050608090a0b0c0e0f1011121315161718191b1c1d1e1f20222324252627292a2b2c2d2f"
    "3031323334363738393a3b3d3e3f40414344454647484a4b4c4d4e4f51525354555758595a5b5c5e"
    "5f6061626365666768696b6c6d6e6f70727374757677797a7b7c7d7f8081828384868788898a8b8d"
    "8e8f90919394959697989a9b9c9d9e9fa1a2a3a4a5a7a8a9aaabacaeafb0b1b2b3b5b6b7b8b9bbbc"
    "bdbebfc0c2c3c4c5c6c7c9cacbcccdcfd0d1d2d3d4d6d7d8d9dadbdddedfe0e1e3e4e5e6e7e8eaeb")


def _x50(value: int, double_above: int) -> tuple[int, int]:
    """PAW3395/3950: 50-DPI units, 10 bits; 100s with the double flag above ``double_above``."""
    double = value > double_above
    unit = 100 if double else 50
    raw = value // unit - 1
    if value % unit or not 0 <= raw <= 0x3FF:
        raise DriverError(f"{value} DPI cannot be stored")
    return raw & 0xFF, (raw >> 8) << 2 | (1 if double else 0)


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


def _table(value: int, double_above: int) -> tuple[int, int]:
    """PAW3395SE/PAW3311: table to 10000; 10100-18000 as a doubled 5050-9000 entry."""
    double = value > 10000
    base = value // 2 if double else value
    if (double and (value % 2 or not 5050 <= base <= 9000)) or base % 50 \
            or not 50 <= base <= 10000:
        raise DriverError(f"{value} DPI cannot be stored")
    return _TABLE_SE[base // 50 - 1], 2 if double else 0


def _decode_axis(codec: str, raw: int, nibble: int) -> int | None:
    base = raw | (nibble >> 2 & 3) << 8
    if codec == "x50":
        return 50 * (base + 1) * (2 if nibble & 1 else 1)
    if codec == "ultra":
        value = 50 * base + 10050 if nibble & 2 else 10 * (base + 1)
        return value * (2 if nibble & 1 else 1)
    if codec == "table" and raw in _TABLE_SE:
        value = 50 * (_TABLE_SE.index(raw) + 1)
        if not nibble & 2:
            return value
        return 2 * value if 5050 <= value <= 9000 else None
    return None


CODECS = {"x50": _x50, "ultra": _ultra, "table": _table}
SENSOR_CODECS = {"PAW3395": "x50", "PAW3395Ultra": "x50", "PAW3950": "x50", "PAW3950DM": "x50",
                 "PAW3950Ultra": "ultra", "PULSAR XS1": "ultra", "PAW3395SE": "table",
                 "PAW3311": "table"}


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


def shortcut_block(events: list[bytes]) -> bytes:
    """[count, events..., check], zero-padded to the 10 or 20 bytes ATK HUB writes."""
    body = bytes([len(events)]) + b"".join(events)
    body += bytes((check(body),))
    return body.ljust(10 if len(body) <= 10 else 20, b"\0")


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

def macro_image(macro: Macro) -> bytes:
    """Name field, count, events [state|type, v1, v2, delay hi, delay lo], check."""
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
        else:
            raise NotSupported(f"CompX macros cannot hold {e.kind} event {e.code}")
        events.append(ev + [e.delay_ms])
    if not 1 <= len(events) <= 70:
        raise DriverError("a macro holds 1 to 70 events")
    body = bytearray([len(events)])
    for kind, v1, v2, delay in events:
        delay = max(1, min(0xFFFF, delay))          # ATK HUB stores at least 1 ms
        body += bytes((kind, v1, v2, delay >> 8, delay & 0xFF))
    body.append(check(body))
    name = macro.name.encode("utf-16-le")[:30]
    header = (bytes([len(name)]) + name).ljust(31, b"\xff") if name else MACRO_HEADER
    return header + bytes(body)


def decode_macro(raw: bytes) -> Macro | None:
    count = raw[0x1F]
    if not 1 <= count <= 70 or len(raw) < 0x21 + 5 * count \
            or not valid(raw[0x1F:0x21 + 5 * count]):
        return None
    name = ""
    if 0 < raw[0] <= 30 and raw[0] % 2 == 0 and raw[:31] != MACRO_HEADER:
        try:
            name = raw[1:1 + raw[0]].decode("utf-16-le")
        except UnicodeDecodeError:
            name = ""
        if not name.isprintable():
            name = ""
    events = []
    for i in range(count):
        status, v1, v2, hi, lo = raw[0x20 + 5 * i:0x25 + 5 * i]
        down, kind = status & 0xC0, status & 0x0F
        if down not in (DOWN, UP):
            return None
        if kind == T_MODIFIER and v1 in (1, 2, 4, 8, 16, 32, 64, 128):
            code, name_kind = 0xE0 + v1.bit_length() - 1, "key"
        elif kind == T_KEY:
            code, name_kind = v1, "key"
        elif kind == T_MOUSE and v1 in MOUSE_MASKS.values():
            code, name_kind = v1, "mouse"
        elif kind == T_MEDIA:
            code, name_kind = v1 | v2 << 8, "consumer"
        else:
            return None
        events.append(MacroEvent(name_kind, code, down == DOWN, hi << 8 | lo))
    return Macro(name, events)


@register
class CompxDriver(Driver):
    family = "compx"
    features = frozenset({"battery"})
    timeout_ms = TIMEOUT_MS

    def __init__(self, spec, transport, gate=None, node=None):
        super().__init__(spec, transport, gate, node)
        self.unknown: dict[str, tuple[bytes, bytes]] = {}
        self._index = {b.id: int(b.driver["index"]) for b in spec.buttons}
        self.model: dict = {}
        self.link: int | None = None

    # Transport ---------------------------------------------------------------
    @classmethod
    def _ask(cls, transport, request: bytes, attempts: int = ATTEMPTS) -> bytes:
        """Send one request and return its reply (input report 08, same command).

        HIDUsb paces requests 8 ms apart and resends a write whose reply is not an
        exact echo; reads must come back for the same address.
        """
        command, address = request[1], request[3:5]
        for _ in range(attempts):
            transport.drain()
            transport.sleep(SETTLE_MS)
            transport.write(request)
            deadline = time.monotonic() + cls.timeout_ms / 1000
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
        return reply[10], reply[11], reply[12]

    @classmethod
    def probe(cls, node, transport, candidates):
        cid, mid, _ = cls.identify(transport, attempts=1)   # discovery must stay quick
        key = f"{cid},{mid}"
        known = [s for s in candidates if key in s.driver.get("models", {})]
        if not known and (cid, mid) in ((0, 0), (0xFF, 0xFF)):
            raise DriverError("no mouse answered through the receiver")
        return known

    # Reading -------------------------------------------------------------------
    def _codec(self) -> tuple[str, int]:
        if self.spec.driver.get("models") and not self.model:
            raise NotSupported(f"{self.spec.name}: this CID/MID is not in the spec, so its "
                               "sensor's DPI encoding is unknown")
        sensor = self.model.get("sensor") or self.spec.driver.get("sensor", "")
        codec = SENSOR_CODECS.get(sensor)
        if codec is None:
            raise NotSupported(f"{self.spec.name}: no DPI encoding for sensor {sensor!r}")
        return codec, int(self.spec.driver.get("double_above", 30000))

    def read(self) -> MouseConfig:
        cid, mid, self.link = self.identify(self.transport)
        self.model = dict(self.spec.driver.get("models", {}).get(f"{cid},{mid}", {}))
        image = self._read(0, CONFIG_END)
        self.unknown.clear()
        buttons = {}
        for b in self.spec.buttons:
            index = self._index[b.id]
            rec = image[BUTTONS + 4 * index:BUTTONS + 4 * index + 4]
            block = b""
            if rec[0] == 0x05 and valid(rec):
                block = self._read(SHORTCUTS + 0x20 * index, 20)
            action = self._decode_button(rec, block)
            if action is None:
                self.unknown[b.id] = (rec, block)
                action = {"kind": "default"}
            buttons[b.id] = action
        profile = ProfileConfig(buttons, self._decode_dpi(image),
                                POLL_RATES.get(image[0]) if valid(image[0:2]) else None,
                                self._decode_led(image))
        info = {"model": self.model.get("name", f"unknown CID/MID {cid},{mid}"),
                "cid_mid": f"{cid},{mid}", "link": LINKS.get(self.link, f"0x{self.link:02x}")}
        for key, command, value in (                # ATK HUB getVersion, getProfile, battery
                ("firmware", VERSION, lambda r: f"{r[6]:x}.{r[7]:02x}"),
                ("onboard_profile", GET_PROFILE, lambda r: r[6] + 1)):
            try:
                info[key] = value(self._exchange(frame(command)))
            except DriverError:
                pass
        try:
            info.update(self._status())
        except DriverError:
            pass
        return MouseConfig([profile], 0, self._read_macros(), info)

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
            try:            # decode_shortcut checked the event pattern; any modifier order
                return action if action and len(shortcut_events(action)) == block[0] else None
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
            if v2 == MACRO_HOLD:
                return act.make("macro", slot=v1, mode="hold")
            if v2 == MACRO_TOGGLE:
                return act.make("macro", slot=v1, mode="toggle")
            if 1 <= v2 < MACRO_TOGGLE:
                return act.make("macro", slot=v1, mode="once" if v2 == 1 else "count", count=v2)
            return None
        if kind == 0x07 and (v1, v2) == (0, 0):
            return act.make("polling-cycle")
        if kind == 0x08 and (v1, v2) == (0, 0):
            return act.make("lighting-toggle")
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

    def _decode_led(self, image: bytes) -> dict[str, ZoneState]:
        zone = next((z for z in self.spec.zones if z.id == self.spec.driver.get("dpi_led")), None)
        if zone is None:
            return {}
        led = image[DPI_LED:DPI_LED + 8]
        mode, brightness, speed, enable = led[0], led[2], led[4], led[6]
        name = next((n for n, m in LED_MODES.items() if m == mode), "steady")
        if valid(led[6:8]) and enable == 0:
            name = "off"
        level = brightness if valid(led[2:4]) else 128
        return {zone.id: ZoneState(name, (255, 255, 255), round(level * 100 / 255),
                                   max(0, min(100, (speed - 1) * 25)) if valid(led[4:6]) else 50)}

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
            macro = decode_macro(raw)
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
            mode = {"hold": MACRO_HOLD, "toggle": MACRO_TOGGLE, "once": 1}.get(action["mode"])
            if mode is None and not 1 <= action["count"] < MACRO_TOGGLE:
                raise DriverError("a macro repeat count must be 1-252")
            return 0x06, action["slot"], action["count"] if mode is None else mode
        if kind == "polling-cycle":
            return 0x07, 0, 0
        if kind == "lighting-toggle":
            return 0x08, 0, 0
        if kind == "profile" and action["op"] == "cycle":
            return 0x09, int(drv.get("profile_cycle", 0xFF)), 0
        if kind == "profile" and action["op"] == "select" and 0 <= action["profile"] < 4:
            return 0x09, PROFILE_SELECT + action["profile"], 0
        raise NotSupported(f"{self.spec.name} buttons cannot do {act.describe(action)}")

    def _binding(self, action: dict, index: int) -> list[bytes]:
        """The writes for one button: a key's shortcut block first, then its record."""
        at = BUTTONS + 4 * index
        if action["kind"] in ("key", "consumer"):
            block = shortcut_block(shortcut_events(action))
            return [*_writes(SHORTCUTS + 0x20 * index, block),
                    frame(WRITE, at, record(0x05, 0, 0))]
        return [frame(WRITE, at, record(*self._record(action)))]

    def _button_writes(self, button_id: str, action: dict) -> list[bytes]:
        index = self._index[button_id]
        if action["kind"] != "default":
            return self._binding(act.normalize(action), index)
        if button_id in self.unknown:             # restore exactly what was read
            rec, block = self.unknown[button_id]
            writes = _writes(SHORTCUTS + 0x20 * index, block) if block else []
            return writes + [frame(WRITE, BUTTONS + 4 * index, rec)]
        return self._binding(act.normalize(self.spec.button(button_id).default), index)

    def _dpi_writes(self, old: DpiConfig | None, new: DpiConfig) -> list[tuple[bytes, str]]:
        codec, double_above = self._codec()
        enabled = [s for s in new.stages if s.enabled]
        limit = self.spec.dpi.stages if self.spec.dpi else 8
        if not 1 <= len(enabled) <= limit:
            raise DriverError(f"{self.spec.name} takes 1-{limit} DPI stages")
        before = [s for s in old.stages if s.enabled] if old else []
        writes = []
        for slot, stage in enumerate(enabled):
            y = stage.x if stage.y is None else stage.y
            rec = encode_stage(codec, stage.x, y, double_above)
            prev = before[slot] if slot < len(before) else None
            if prev is None or (prev.x, prev.x if prev.y is None else prev.y) != (stage.x, y):
                size = f"{stage.x}" + (f"x{y}" if y != stage.x else "")
                writes.append((frame(WRITE, DPI + 4 * slot, rec), f"DPI stage {slot + 1}: {size}"))
            if self.spec.dpi and self.spec.dpi.stage_colors and stage.color is not None \
                    and (prev is None or prev.color != stage.color):
                writes.append((frame(WRITE, DPI_COLORS + 4 * slot, record(*stage.color)),
                               f"DPI stage {slot + 1} colour"))
        if len(enabled) != len(before):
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

    def _polling_write(self, rate: int) -> tuple[bytes, str]:
        if rate not in POLL_CODES or rate not in self.spec.polling:
            raise NotSupported(f"{self.spec.name} cannot poll at {rate} Hz")
        if rate > 1000 and self.link is not None and rate not in LINK_RATES.get(self.link, ()):
            raise NotSupported(f"{rate} Hz needs a faster link than the "
                               f"{LINKS.get(self.link, 'current one')}")
        return frame(WRITE, POLLING, field(POLL_CODES[rate])), f"polling {rate} Hz"

    @staticmethod
    def _led_record(state: ZoneState) -> bytes:
        """ATK HUB's DPI light record: mode, brightness, speed, enable (mode 00 00 when off)."""
        if state.mode not in ("off", *LED_MODES):
            raise NotSupported(f"the DPI indicator has no {state.mode!r} mode")

        def level(percent, levels):              # ATK HUB offers three levels of each
            return levels[min(2, max(0, round(percent / 50)))]

        mode = b"\0\0" if state.mode == "off" else field(LED_MODES[state.mode])
        return (mode + field(level(state.brightness, LED_BRIGHTNESS))
                + field(level(state.speed, LED_SPEED)) + field(0 if state.mode == "off" else 1))

    def _led_writes(self, old: ZoneState | None, new: ZoneState) -> list[tuple[bytes, str]]:
        rec = self._led_record(new)
        if old is not None and old.mode in ("off", *LED_MODES) and self._led_record(old) == rec:
            return []
        return [(frame(WRITE, DPI_LED, rec), f"DPI indicator: {new.mode}")]

    def _macro_writes(self, slot: int, macro: Macro | None) -> list[tuple[bytes, str]]:
        if self.spec.macros is None or not 0 <= slot < self.spec.macros.slots:
            raise DriverError(f"{self.spec.name} has no macro slot {slot + 1}")
        base = MACROS + MACRO_SIZE * slot
        if macro is None or not macro.events:          # ATK HUB's _resetMacro image
            return [(w, f"macro {slot + 1}: clear")
                    for w in _writes(base, MACRO_HEADER + b"\0", MACRO_SIZE)]
        image = macro_image(macro)
        padded = min(MACRO_SIZE, -(-len(image) // DATA_LEN) * DATA_LEN)
        return [(w, f"macro {slot + 1}") for w in _writes(base, image, padded)]

    def plan(self, old: MouseConfig, new: MouseConfig) -> list[WriteStep]:
        writes: list[tuple[bytes, str]] = []
        changes = diff(old, new)
        for c in changes:              # macros before the buttons that may play them
            if c.kind == "macro":
                writes += self._macro_writes(int(c.key), c.new)
        for c in changes:
            if c.kind == "button":
                action = act.normalize(c.new)
                writes += [(w, f"{c.key}: {act.describe(action)}")
                           for w in self._button_writes(c.key, action)]
            elif c.kind == "dpi":
                writes += self._dpi_writes(c.old, c.new)
            elif c.kind == "polling":
                writes.append(self._polling_write(c.new))
            elif c.kind == "zone":
                if c.key != self.spec.driver.get("dpi_led"):
                    raise NotSupported(f"{self.spec.name} has no lighting zone {c.key!r}")
                writes += self._led_writes(c.old, c.new)
            elif c.kind == "active-profile":
                raise NotSupported(f"{self.spec.name}: switch onboard profiles with a button")
        return [WriteStep("output", data, label) for data, label in writes]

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

    def write(self, old, new, progress=None):
        steps = super().write(old, new, progress)
        for c in diff(old, new):
            if c.kind == "button" and c.new.get("kind") != "default":
                self.unknown.pop(c.key, None)
        return steps

    # Backups and live status ---------------------------------------------------------
    def backup(self) -> dict:
        self.identify(self.transport)
        return {"family": self.family, "start": 0, "data": self._read(0, IMAGE_END).hex()}

    def restore(self, image: dict) -> None:
        """Write back every 10-byte chunk that differs from the image."""
        self.gate.check(self.spec)
        if image.get("family") != self.family or image.get("start", 0) != 0:
            raise DriverError("not a CompX backup image")
        data = bytes.fromhex(image.get("data", ""))
        if len(data) != IMAGE_END:
            raise DriverError(f"backup image holds {len(data)} bytes, expected {IMAGE_END}")
        current = bytes.fromhex(self.backup()["data"])
        steps = [WriteStep("output", frame(WRITE, at, data[at:at + DATA_LEN]),
                           f"restore 0x{at:04x}")
                 for at in range(0, IMAGE_END, DATA_LEN)
                 if data[at:at + DATA_LEN] != current[at:at + DATA_LEN]]
        if steps:
            self.execute(steps)

    def status(self) -> dict:
        return {"active_profile": 0, **self._status()}
