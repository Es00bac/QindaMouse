"""Holtek (Redragon) driver: the 04d9 mice of Redragon's RDCfg.exe 1.0.58.

The protocol is docs/protocols/holtek-redragon.md. Host builders were
inspected statically and executed only in instruction interpreters. Complete
model write transactions and the mixed report-02/report-03 read pass are
pending independent reference proof. Registered specs refuse read, status,
backup, restore, reset and writes before any HID reports are sent. Pure
planning and explicitly synthetic tests remain available.

The offline implementation below models a universal memory reader that the
vendor evidence does not establish. It must not be used on registered mice.
Write builders use report 02 for small records, report 03 for scroll and
report 04 for macros; the vendor Apply pass commits without a reset.

Per model, the spec ``driver`` data names the sensor (RDCfg's sensor id, the
PixArt part number), its DPI index range and RDCfg's lighting type; each
button names its record index. DPI records hold sensor register codes, so a
requested DPI snaps to the nearest value the sensor table holds.

Unknown firmware records. A button record that this module would not rebuild
byte for byte reads as ``{"kind": "default"}`` and its bytes stay in
``self.unknown``; ``plan`` writes only buttons whose action changed, and a
``default`` written for such a button writes the stashed bytes back. A
lighting record that does not decode exactly reads as mode ``custom`` and is
written back unchanged. DPI records are written only for stages that changed,
so an undecodable record is never rewritten unless the user edits that stage.
Macro slots are read only when a button record plays them; a slot that does
not decode is left out of the config and never rewritten.
"""
from __future__ import annotations

from .. import actions as act
from ..diff import diff
from ..driver import Driver, DriverError, NotSupported, WriteStep, register
from ..model import (DpiConfig, DpiStage, Macro, MacroEvent, MouseConfig, ProfileConfig,
                     ZoneState, check_action)
from .areson import _image_data

RID = 0x02
REPORT_LEN = 16
RID_LONG, LONG_LEN = 0x03, 64       # scroll-speed write (RDCfg 0x458580, 0x40 bytes)
RID_MACRO, MACRO_LEN = 0x04, 1024   # macro-slot write (RDCfg 0x45a9f0, 0x400 bytes)
CMD_COMMIT, CMD_READ, CMD_WRITE, CMD_SESSION = 0xF1, 0xF2, 0xF3, 0xF5
MAX_DATA = 8                   # data bytes in one report-02 read or write

PROFILES = 5
PROFILE_BASES = (0x0040, 0x0100, 0x01B0, 0x0260, 0x0310)   # RDCfg table 0x4bb830
STAGE = 0x02                   # base + 2: current DPI stage (index 0-4)
DPI_RECORDS = 0x04             # base + 4 + 6i: [used, x lo, x hi, y lo, y hi, -]
DPI_STAGES = 5
BUTTONS = 0x42                 # base + 0x42 + 4r: button record r
ADDR_SCROLL = 0x0020           # profile p: [speed, 00] at 0x20 + 2p (report 03, 10 bytes)
ADDR_LIFT = 0x002A             # [value, 00]: 0 = 3 mm, 1 = 2 mm, 2 = 1 mm (0x458e20)
ADDR_ACTIVE = 0x002C           # [profile, 00]
ADDR_POLLING = 0x0032          # profile p: [code, 00] at 0x32 + 2p
ADDR_LED_SELECT = 0x0446       # 00 00, or the type-4 effect mask
ADDR_LED = 0x0448              # profile p: 8 bytes at 0x448 + 8p; RDCfg writes bytes 1-7
IMAGE_END = 0x0478             # configuration area below the macro slots
ADDR_MACROS, MACRO_SIZE = 0x0478, 200   # slot n at 0x478 + 200n (0x45a9f0)

SESSION_START, SESSION_END = (bytes((RID, CMD_SESSION, x)).ljust(REPORT_LEN, b"\0")
                              for x in (0x00, 0x01))
COMMIT_ORDER = (0x04, 0x01, 0x02, 0x08, 0x10)              # RDCfg 0x459c90

# Button records [type, b1, b2, b3] (RDCfg function table 0x4bb320, builder 0x45d280).
MOUSE = {"left": 0x81, "right": 0x82, "middle": 0x83, "back": 0x84, "forward": 0x85}
DPI_OPS = {"up": 0x8A, "down": 0x89, "cycle": 0x88}
PROFILE_OPS = {"up": 0x94, "down": 0x95, "cycle": 0x8D}
SCROLL = {"up": 0x8B, "down": 0x8C}
SIMPLE = {"polling-up": 0x97, "polling-down": 0x98}        # Rate + / Rate -
KEY, COMBO, CONSUMER, FIRE, SNIPER, LED_SWITCH = 0x90, 0x8F, 0x8E, 0x99, 0x9A, 0x9B
MACRO_TYPES = {"macro": 0x91, "recoil": 0x9D}              # Macro (200), Gun file (0x1fe)
MACRO_HOLD, MACRO_TOGGLE = 0x80, 0x40                      # mode bits of b1 (0x45d280)
FIRE_TARGETS = {"left": 0x81, "right": 0x82, "middle": 0x84}   # FireKey dialog, 0x4664a0
# The consumer usages RDCfg's media menu writes as [8e, 01, lo, hi].
CONSUMER_USAGES = (0xCD, 0xB7, 0xB6, 0xB5, 0xE9, 0xEA, 0xE2, 0x183, 0x18A)
# Browser functions: [8e, 01, ff, code]. The mouse reports consumer value
# code << 8 | ff and RDCfg's input thread (0x485ae0) performs the function on
# the host; QindaMouse names them by the HID consumer usage they stand for.
BROWSER = {0x223: 0x1F, 0x224: 0x20, 0x225: 0x21, 0x226: 0x22, 0x227: 0x23, 0x221: 0x24,
           0x22A: 0x25}
BROWSER_CODES = {code: usage for usage, code in BROWSER.items()}
BROWSER_OPERATIONS = dict(zip(("home", "back", "forward", "stop", "refresh", "search",
                               "favorites"), BROWSER))
# Static outputs of RDCfg0x430a70's 104-entry scan-code/HID table0x4b36c0.
KEY_USAGES = frozenset(bytes.fromhex(
    "0405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f202122232425262728"
    "292a2b2c2d2e2f3031333435363738393a3b3c3d3e3f404142434445464748494a4b4c4d"
    "4e4f505152535455565758595a5b5c5d5e5f6061626365e0e1e2e3e4e5e6e7"))

POLLING_CODES = {125: 0x08, 250: 0x04, 500: 0x02, 1000: 0x01}
POLLING_RATES = {code: hz for hz, code in POLLING_CODES.items()}

# Lighting record bytes 1-7: [R, G, B, mode, 9 - speed, flag, brightness].
# Mode name -> (mode, flag, animated) for RDCfg's two writer tables (0x457a20).
LED_TABLES = {
    "a": {"off": (0, 0, False), "steady": (1, 1, False), "breathing": (2, 1, True),
          "cycle": (3, 1, True), "wave": (5, 1, True), "flash": (4, 1, True),
          "spectrum-breathing": (2, 3, True)},
    "b": {"off": (0, 0, False), "steady": (1, 2, False), "breathing": (1, 4, True),
          "cycle": (1, 8, True), "wave": (2, 0, True), "trail": (6, 0, True),
          "reactive": (7, 0, True), "flash": (1, 0x10, True)},
}
LED_TYPE_TABLE = {0: "a", 1: "a", 2: "a", 3: "b"}           # RDCfg 0x432550 -> writer branch
# Lighting type 4 (one state for the mouse): the mask at 0x446 picks one of
# five effect records at 0x448 + 8i, [81, R, G, B, mode, 9 - speed, flag, brightness].
TYPE4 = (("breathing", 0x01, 2, 1), ("cycle", 0x02, 3, 0), ("steady", 0x04, 1, 1),
         ("flash", 0x08, 4, 1), ("off", 0x10, 0, 0))
TYPE4_OFF = bytes((0x80,)) + bytes(7)

# Sniper (DPI shift) slider ranges per sensor (RDCfg 0x4860b0); the record
# holds the low-range register code of that index for both axes (0x45d280).
SNIPER_RANGE = {3325: (1, 10), 3327: (1, 10), 3360: (1, 10), 3389: (2, 20),
                3399: (0, 19), 3395: (0, 19)}

# Macro steps [type, lo, hi] (RDCfg macro editor 0x443700, 0x445e80, 0x446750).
STEP_KEY_DOWN, STEP_KEY_UP = 0x84, 0x04         # lo: HID usage
STEP_MOUSE_DOWN, STEP_MOUSE_UP = 0x81, 0x01     # lo: button bit 1/2/4/8/16
STEP_MOVE, STEP_DELAY = 0x02, 0x06              # move: lo dx, hi dy; delay: 10 ms units
DELAY_UNIT_MS = 10
PAD_STEP = bytes((STEP_DELAY, 1, 0))            # RDCfg pads pause-less macros (0x45a9f0)
MAX_STEPS, MAX_STEPS_NO_DELAY = 62, 40          # RDCfg's list limits (0x443700)
MOUSE_BITS = (0x01, 0x02, 0x04, 0x08, 0x10)

# Sensor register tables (RDCfg 0x4bb2df and 0x4bb1dc).
_T3325 = bytes.fromhex("00020406080b0d0f121416191b1d20222427292b2e30323437393b3e404245"
                       "47494c4e505355575a5c5e616365686a6c6f7173")
_T3327 = bytes.fromhex("000406090b0d0f121416181b1d1f212426282b2d2f313436383a3d3f414346"
                       "484a4d4f515356585a5c5f616366686a6c6f717375787a7c7f818385878a8c")


def _sensor_entry(sensor: int, v: int) -> tuple[int, tuple[int, int], tuple[int, int]]:
    """(DPI, X code, Y code) RDCfg shows and writes for slider index ``v``.

    DPI: RDCfg 0x432cb0; codes: the DPI writer 0x4587c0. The 3399/3395 writer
    switches the Y axis to its high range one index later than X.
    """
    if sensor == 3325:
        dpi = v * 100 if v <= 50 else 5000 + (v - 50) * 200
        code = (_T3325[v], 0) if v <= 50 else (_T3325[v - 25], 1)
        return dpi, code, code
    if sensor == 3327:
        if v <= 61:
            dpi, code = (v + 1) * 100, (_T3327[v], 0)
        elif v <= 92:
            dpi, code = 6200 + (v - 61) * 200, (_T3327[v - 31], 1)
        else:
            dpi, code = 16400 if v == 106 else 12300 + (v - 92) * 300, (_T3327[v - 52], 4)
        return dpi, code, code
    if sensor == 3360:
        dpi = v * 100 if v <= 120 else 12000 + (v - 120) * 200
        code = (v - 1, 0) if v <= 120 else (v - 61, 1)
        return dpi, code, code
    if sensor == 3389:
        dpi = v * 50 if v <= 320 else 16000 + (v - 320) * 100
        code = (v & 0xFF, v >> 8) if v <= 320 else ((v - 160) & 0xFF, (v - 160) >> 8 | 0x80)
        return dpi, code, code
    if sensor in (3399, 3395):
        knee, top, sub = (400, 20000, 200) if sensor == 3399 else (520, 26000, 260)
        dpi = (v + 1) * 50 if v < knee else top + (v - knee + 1) * 100

        def code(threshold):
            return (v & 0xFF, v >> 8) if v < threshold else \
                ((v - sub) & 0xFF, (v - sub) >> 8 | 0x80)
        return dpi, code(knee), code(knee + 1)
    raise DriverError(f"sensor {sensor} has no decoded DPI table")


def sniper_table(sensor: int) -> dict[int, int]:
    """DPI -> register code of every value RDCfg's sniper slider offers."""
    low, high = SNIPER_RANGE[sensor]
    return {_sensor_entry(sensor, v)[0]: _sensor_entry(sensor, v)[1][0]
            for v in range(low, high + 1)}


def _report(cmd: int, address: int = 0, data: bytes = b"", length: int | None = None) -> bytes:
    if len(data) > MAX_DATA:
        raise DriverError("a report-02 record holds at most 8 bytes")
    count = len(data) if length is None else length
    packet = bytearray(REPORT_LEN)
    packet[0:5] = (RID, cmd, address & 0xFF, address >> 8 & 0xFF, count)
    packet[8:8 + len(data)] = data
    return bytes(packet)


def _write(address: int, data: bytes, label: str, ms: int = 10) -> list[WriteStep]:
    return [WriteStep("feature", _report(CMD_WRITE, address, data), label),
            WriteStep("delay", ms=ms)]


def _commit(mask: int, label: str = "", ms: int = 10) -> list[WriteStep]:
    packet = bytes((RID, CMD_COMMIT, 0x02, mask)).ljust(REPORT_LEN, b"\0")
    return [WriteStep("feature", packet, label or f"commit {mask:02x}"),
            WriteStep("delay", ms=ms)]


def scroll_report(values: bytes) -> bytes:
    """RDCfg 0x458580: report 03 writing [speed, 00] of profiles 1-5 at 0x20."""
    data = b"".join(bytes((v, 0)) for v in values)
    return (bytes((RID_LONG, CMD_WRITE, ADDR_SCROLL, 0, len(data), 0, 0, 0)) + data) \
        .ljust(LONG_LEN, b"\0")


def macro_report(slot: int, data: bytes) -> bytes:
    """Candidate report04 for a200-byte slot. Final padding byte is uninitialized
    by RDCfg; zero here is an unverified choice and registered uploads stay blocked."""
    if not 0 <= slot < 20 or len(data) > MACRO_SIZE:
        raise DriverError("a macro report needs a slot from 0-19 and at most 200 bytes")
    address = ADDR_MACROS + MACRO_SIZE * slot
    return (bytes((RID_MACRO, CMD_WRITE, address & 0xFF, address >> 8, MACRO_SIZE, 0, 0, 0)) +
            data.ljust(MACRO_SIZE, b"\0")).ljust(MACRO_LEN, b"\0")


# Buttons ---------------------------------------------------------------------------

def encode_button(action: dict, sniper: dict | None = None, led: int = 0x04,
                  slots: int = 20) -> bytes:
    """The 4-byte record RDCfg writes for ``action`` (RDCfg 0x45d280).

    ``sniper``: DPI -> register code for the model's sensor; ``led``: the
    LED-switch parameter (04, or 08 on lighting type 4); ``slots``: macro slots.
    """
    action = act.normalize(action)
    kind = action["kind"]
    if kind == "disabled":
        return bytes(4)
    if kind == "mouse":
        return bytes((MOUSE[action["button"]], 0, 0, 0))
    if kind == "key":
        mods, usage = action["mods"], action["usage"]
        if usage not in KEY_USAGES:
            raise NotSupported("key usage is outside RDCfg's conversion table")
        if mods & ~0x0F:
            raise NotSupported("key records take left Ctrl, Shift, Alt and Win only")
        if not mods:
            return bytes((KEY, 0, usage, 0))
        if 0xE0 <= usage <= 0xE7:
            # RDCfg 0x45d280 (0x45d820, 0x45da60) converts a modifier usage
            # through 0x430ac0 into its mask bit and leaves the ordinary-key
            # byte zero: Ctrl+Shift is 8f 03 00 00, never 8f 01 e1 00.
            return bytes((COMBO, mods | 1 << (usage - 0xE0), 0, 0))
        return bytes((COMBO, mods, usage, 0))
    if kind == "consumer" and action["usage"] in CONSUMER_USAGES:
        return bytes((CONSUMER, 0x01, action["usage"] & 0xFF, action["usage"] >> 8))
    if kind == "browser" and action["op"] in BROWSER_OPERATIONS:
        return bytes((CONSUMER, 0x01, 0xFF, BROWSER[BROWSER_OPERATIONS[action["op"]]]))
    if kind == "dpi" and action["op"] in DPI_OPS:
        return bytes((DPI_OPS[action["op"]], 0, 0, 0))
    if kind == "dpi" and action["op"] == "shift" and sniper and action["dpi"] in sniper:
        code = sniper[action["dpi"]]
        return bytes((SNIPER, 0x01, code, code))
    if kind == "profile" and action["op"] in PROFILE_OPS:
        return bytes((PROFILE_OPS[action["op"]], 0, 0, 0))
    if kind == "scroll" and action["dir"] in SCROLL:
        return bytes((SCROLL[action["dir"]], 0, 0, 0))
    if kind in SIMPLE:
        return bytes((SIMPLE[kind], 0, 0, 0))
    if kind == "lighting-cycle":
        return bytes((LED_SWITCH, led, 0, 0))
    if kind == "fire":
        interval, count, button = action["interval_ms"], action["count"], action["button"]
        if interval % 10 or not 10 <= interval <= 250 or not 1 <= count <= 255:
            raise NotSupported("fire records hold 1-255 presses 10-250 ms apart, in 10 ms steps")
        if button == "key":
            target = action["usage"]
            # The Fire dialog converts through 0x430a70 like the single-key
            # menu (0x46655a): only the 104 outputs of table 0x4b36c0 reach
            # the record, so usages such as 0x66 cannot be repeated.
            if target not in KEY_USAGES or target in FIRE_TARGETS.values():
                raise NotSupported(f"a fire record cannot repeat key 0x{target:02x}")
        else:
            target = FIRE_TARGETS[button]
        return bytes((FIRE, target, count, interval // 10))
    if kind in MACRO_TYPES:
        slot, mode = action["slot"], action["mode"]
        if not 0 <= slot < min(slots, 0x40):
            raise NotSupported(f"macro slots are 1-{slots}")
        if mode == "hold":
            return bytes((MACRO_TYPES[kind], slot | MACRO_HOLD, 0xFF, 0xFF))
        if mode == "toggle":
            return bytes((MACRO_TYPES[kind], slot | MACRO_TOGGLE, 0xFF, 0xFF))
        count = 1 if mode == "once" else action["count"]
        return bytes((MACRO_TYPES[kind], slot, count & 0xFF, count >> 8))
    raise NotSupported(f"Redragon buttons cannot do {act.describe(action)}")


def decode_button(record: bytes, sniper: dict | None = None, led: int = 0x04,
                  slots: int = 20) -> dict | None:
    """The action a record encodes, or None unless re-encoding reproduces it."""
    kind, b1, b2, b3 = record
    names = {code: name for name, code in MOUSE.items()}
    candidate = None
    if record == bytes(4):
        candidate = act.make("disabled")
    elif kind in names:
        candidate = act.make("mouse", button=names[kind])
    elif kind == KEY:
        candidate = act.make("key", usage=b2, mods=0)
    elif kind == COMBO and b1 and not b2 and not b1 & ~0x0F:
        # Modifier-only combo (8f mm 00 00): the lowest set bit stands for the
        # key, the rest is the mask; re-encoding folds the bit back in.
        bit = b1 & -b1
        candidate = act.make("key", usage=0xE0 + bit.bit_length() - 1, mods=b1 & ~bit)
    elif kind == COMBO and b1:
        candidate = act.make("key", usage=b2, mods=b1)
    elif kind == CONSUMER and b2 == 0xFF and b3 in BROWSER_CODES:
        candidate = act.make("browser", op=next(op for op, usage in BROWSER_OPERATIONS.items()
                                                if usage == BROWSER_CODES[b3]))
    elif kind == CONSUMER:
        candidate = act.make("consumer", usage=b2 | b3 << 8)
    elif kind in DPI_OPS.values():
        candidate = act.make("dpi", op=next(o for o, c in DPI_OPS.items() if c == kind))
    elif kind == SNIPER and sniper:
        dpi = next((d for d, c in sniper.items() if c == b2), None)
        candidate = act.make("dpi", op="shift", dpi=dpi) if dpi is not None else None
    elif kind in PROFILE_OPS.values():
        candidate = act.make("profile", op=next(o for o, c in PROFILE_OPS.items() if c == kind))
    elif kind in SCROLL.values():
        candidate = act.make("scroll", dir=next(d for d, c in SCROLL.items() if c == kind))
    elif kind in SIMPLE.values():
        candidate = act.make(next(k for k, c in SIMPLE.items() if c == kind))
    elif kind == LED_SWITCH:
        candidate = act.make("lighting-cycle")
    elif kind == FIRE and 1 <= b2 and 1 <= b3 <= 25:
        button = next((n for n, c in FIRE_TARGETS.items() if c == b1), "key")
        candidate = act.make("fire", interval_ms=b3 * 10, count=b2, button=button,
                             **({"usage": b1} if button == "key" else {}))
    elif kind in MACRO_TYPES.values():
        name = next(k for k, c in MACRO_TYPES.items() if c == kind)
        slot = b1 & 0x3F
        if b1 & MACRO_HOLD and not b1 & MACRO_TOGGLE:
            candidate = act.make(name, slot=slot, mode="hold")
        elif b1 & MACRO_TOGGLE and not b1 & MACRO_HOLD:
            candidate = act.make(name, slot=slot, mode="toggle")
        elif b2 == 1 and not b3:
            candidate = act.make(name, slot=slot, mode="once")
        elif (b2 | b3 << 8) >= 2:
            candidate = act.make(name, slot=slot, mode="count", count=b2 | b3 << 8)
    if candidate is None:
        return None
    try:
        same = encode_button(candidate, sniper, led, slots) == bytes(record)
    except (DriverError, act.ActionError):
        return None
    return candidate if same else None


# Macros ----------------------------------------------------------------------------

def _delay_steps(ms: int) -> list[bytes]:
    if 0 < ms < DELAY_UNIT_MS:
        raise DriverError("Redragon macro pauses must be at least 10 ms")
    units = max(0, ms // DELAY_UNIT_MS)
    steps = []
    while units > 0:
        chunk = min(units, 0xFFFF)
        steps.append(bytes((STEP_DELAY, chunk & 0xFF, chunk >> 8)))
        units -= chunk
    return steps


def macro_steps(macro: Macro) -> list[bytes]:
    """The RDCfg macro list for ``macro``: one step per event, then its pause."""
    steps = []
    for e in macro.events:
        if e.kind == "key":
            if e.code not in KEY_USAGES:
                raise NotSupported(f"key usage 0x{e.code:x} does not fit a macro step")
            steps.append(bytes((STEP_KEY_DOWN if e.down else STEP_KEY_UP, e.code, 0)))
        elif e.kind == "mouse":
            if e.code not in MOUSE_BITS:
                raise NotSupported(f"mouse button 0x{e.code:x} does not fit a macro step")
            steps.append(bytes((STEP_MOUSE_DOWN if e.down else STEP_MOUSE_UP, e.code, 0)))
        elif e.kind == "move":
            if not (-128 <= e.dx <= 127 and -128 <= e.dy <= 127):
                raise NotSupported("a macro move is at most 127 counts per axis")
            steps.append(bytes((STEP_MOVE, e.dx & 0xFF, e.dy & 0xFF)))
        elif e.kind != "delay":
            raise NotSupported(f"Redragon macros cannot hold {e.kind} events")
        steps += _delay_steps(e.delay_ms)
    return steps


def encode_macro(macro: Macro) -> bytes:
    """The 200-byte slot RDCfg's writer (0x45a9f0) sends for ``macro``: the steps,
    or, when no step is a pause, a 10 ms pause after every fourth step and at
    the end."""
    steps = macro_steps(macro)
    if not steps:
        raise NotSupported("an empty macro cannot be stored")
    paused = any(s[0] == STEP_DELAY for s in steps)
    limit = MAX_STEPS if paused else MAX_STEPS_NO_DELAY
    if len(steps) > limit:
        raise DriverError(f"the macro needs {len(steps)} firmware steps; a slot holds {limit}"
                          + ("" if paused else " without pauses"))
    if not paused:
        padded = []
        for i, step in enumerate(steps):
            padded.append(step)
            if i % 4 == 3:
                padded.append(PAD_STEP)
        steps = padded + [PAD_STEP]
    return b"".join(steps).ljust(MACRO_SIZE, b"\0")


def decode_macro(raw: bytes) -> Macro | None:
    """A slot's steps as a Macro (pauses folded into the step before them);
    None for an empty slot or one holding steps RDCfg never writes."""
    events: list[MacroEvent] = []
    for i in range(0, MACRO_SIZE - 2, 3):
        kind, lo, hi = raw[i:i + 3]
        if kind == 0:
            break
        if kind in (STEP_KEY_DOWN, STEP_KEY_UP) and not hi and lo in KEY_USAGES:
            # Key steps outside the 104-entry conversion table stay raw: the
            # encoder could not reproduce them, so the slot is not editable.
            events.append(MacroEvent("key", lo, kind == STEP_KEY_DOWN))
        elif kind in (STEP_MOUSE_DOWN, STEP_MOUSE_UP) and not hi and lo in MOUSE_BITS:
            events.append(MacroEvent("mouse", lo, kind == STEP_MOUSE_DOWN))
        elif kind == STEP_MOVE:
            events.append(MacroEvent("move", 0, True, 0, lo - 256 * (lo >> 7),
                                     hi - 256 * (hi >> 7)))
        elif kind == STEP_DELAY and (lo or hi):
            ms = (lo | hi << 8) * DELAY_UNIT_MS
            if events and events[-1].kind != "delay" and not events[-1].delay_ms:
                events[-1].delay_ms = ms
            else:
                events.append(MacroEvent("delay", 0, True, ms))
        else:
            return None
    return Macro("", events) if events else None


@register
class HoltekRedragonDriver(Driver):
    family = "holtek-redragon"
    # Parity beyond the spec data: the codec offers the vendor macro editor's
    # full capacity (RDCfg 0x443700: up to 62 list entries with pauses, 40
    # without), validated by encoded step count in encode_macro.
    features = frozenset({"setting:macro-capacity"})

    def __init__(self, spec, transport, gate=None, node=None):
        super().__init__(spec, transport, gate, node)
        data = spec.driver
        self.sensor = int(data["sensor"])
        low, high = data["dpi_index"]
        self.dpi_table = [_sensor_entry(self.sensor, v) for v in range(int(low), int(high) + 1)]
        self.led_type = int(data["led"])
        self.led = LED_TABLES[LED_TYPE_TABLE[self.led_type]] \
            if spec.zones and self.led_type in LED_TYPE_TABLE else {}
        self.led_switch = 0x08 if self.led_type == 4 else 0x04
        self.sniper = sniper_table(self.sensor) if self.sensor in SNIPER_RANGE else {}
        self.slots = spec.macros.slots if spec.macros else 0
        self._record = {b.id: int(b.driver["record"]) for b in spec.buttons}
        self._factory = {b.id: bytes.fromhex(b.driver["factory"]) for b in spec.buttons
                         if "factory" in b.driver}
        # Every record RDCfg writes for the model, bound in the spec or not.
        self.records = int(data.get("records", max(self._record.values()) + 1))
        self.writable_records = tuple(data.get("writable_records", sorted(set(self._record.values()))))
        self.unknown: dict[tuple[int, str], bytes] = {}
        self.light_raw: dict[int, bytes] = {}      # profile -> lighting bytes 1-7 as read
        self.custom_light: set[int] = set()        # profiles whose lighting did not decode
        self.type4_raw: bytes | None = None  # type 4: select + five records as read
        self.polling_raw = bytes(10)
        self.scroll_raw = bytes(10)
        self.active_raw = bytes(2)
        self.lift_raw = bytes(2)
        self.macro_raw: dict[int, bytes] = {}      # slot -> 200 bytes as read
        self._settings = {s.id: s for s in spec.settings}

    # Small helpers ---------------------------------------------------------------
    def _encode(self, action: dict) -> bytes:
        problem = check_action(self.spec, action)
        if problem:
            raise NotSupported(problem)
        return encode_button(action, self.sniper, self.led_switch, self.slots or 20)

    def _decode(self, record: bytes) -> dict | None:
        candidate = decode_button(record, self.sniper, self.led_switch, self.slots or 20)
        return candidate if candidate is not None and not check_action(self.spec, candidate) else None

    @property
    def _has_lift(self) -> bool:
        return "lod" in self._settings

    # Transport -------------------------------------------------------------------
    def _read(self, address: int, length: int) -> bytes:
        """Memory through F2 requests answered by get-feature report 02."""
        data = bytearray()
        while len(data) < length:
            at = address + len(data)
            count = min(MAX_DATA, length - len(data))
            self.transport.send_feature(_report(CMD_READ, at, length=count))
            self.transport.sleep(10)
            reply = self.transport.get_feature(RID, REPORT_LEN)
            if len(reply) < 8 + count or reply[0] != RID:
                raise DriverError(f"{self.spec.name}: short reply reading 0x{at:04x}")
            data += reply[8:8 + count]
        return bytes(data)

    def _session(self, end: bool) -> None:
        self.transport.send_feature(SESSION_END if end else SESSION_START)
        self.transport.sleep(10)

    # Reading ---------------------------------------------------------------------
    def _require_read_reference(self) -> None:
        # The earlier universal F2/report-02 reader below is an offline model,
        # not the vendor's mixed report-02/report-03 read transaction. Refuse
        # real registered specs before even opening a session.
        if "read_verification" in self.spec.driver:
            proof = self.spec.driver["read_verification"]
            if not isinstance(proof, dict) or proof.get("status") != "verified":
                raise NotSupported(f"{self.spec.name}: readback is unavailable pending "
                                   "independent verification of the vendor read sequence; "
                                   "generic memory and macro-slot reads are unverified")

    def read(self) -> MouseConfig:
        self._require_read_reference()
        self.unknown.clear()
        self._session(False)
        try:
            self.scroll_raw = self._read(ADDR_SCROLL, 10)
            if self._has_lift:
                self.lift_raw = self._read(ADDR_LIFT, 2)
            self.active_raw = self._read(ADDR_ACTIVE, 2)
            self.polling_raw = self._read(ADDR_POLLING, 10)
            if self.spec.zones and self.led_type == 4:
                self.type4_raw = self._read(ADDR_LED_SELECT, 2 + 8 * len(TYPE4))
            profiles = [self._read_profile(p) for p in range(PROFILES)]
            macros = self._read_macros(profiles)
        finally:
            self._session(True)
        active = self.active_raw[0] if self.active_raw[0] < PROFILES else 0
        settings = {}
        if self._has_lift:
            settings["lod"] = self.lift_raw[0]
        if "pointer-speed" in self._settings:
            # RDCfg's POINTER SPEED never reaches the mouse: 0x45bd70 applies
            # the profile's mousespeed to the OS at Apply time, so the device
            # has nothing to read back and the default is what a profile ships.
            settings["pointer-speed"] = self._settings["pointer-speed"].default
        return MouseConfig(profiles, active, macros, {}, settings)

    def _read_profile(self, p: int) -> ProfileConfig:
        base = PROFILE_BASES[p]
        block = self._read(base + STAGE, DPI_RECORDS - STAGE + 6 * DPI_STAGES)
        records = self._read(base + BUTTONS, 4 * self.records)
        buttons = {}
        for b in self.spec.buttons:
            r = self._record[b.id]
            record = records[4 * r:4 * r + 4]
            action = self._decode(record)
            if action is None:
                self.unknown[(p, b.id)] = record
                action = {"kind": "default"}
            buttons[b.id] = action
        code = self.polling_raw[2 * p]
        lighting = {}
        if self.spec.zones and self.led_type == 4:
            lighting[self.spec.zones[0].id] = self._decode_type4()
        elif self.spec.zones:
            light = self._read(ADDR_LED + 8 * p, 8)
            lighting[self.spec.zones[0].id] = self._decode_light(p, light[1:8])
        settings = {}
        if "scroll-speed" in self._settings:
            settings["scroll-speed"] = self.scroll_raw[2 * p]
        return ProfileConfig(buttons, self._decode_dpi(block), POLLING_RATES.get(code),
                             lighting, settings)

    def _read_macros(self, profiles: list[ProfileConfig]) -> dict[int, Macro]:
        """The slots a button record plays (RDCfg never reads them; same F2 read)."""
        self.macro_raw.clear()
        slots = sorted({a["slot"] for p in profiles for a in p.buttons.values()
                        if a.get("kind") in MACRO_TYPES and a["slot"] < self.slots})
        macros = {}
        for slot in slots:
            raw = self._read(ADDR_MACROS + MACRO_SIZE * slot, MACRO_SIZE)
            self.macro_raw[slot] = raw
            macro = decode_macro(raw)
            if macro is not None:
                macros[slot] = macro
        return macros

    def _decode_dpi(self, block: bytes) -> DpiConfig:
        stages = []
        for record in (block[2 + 6 * i:7 + 6 * i] for i in range(DPI_STAGES)):
            x, y = self._dpi_value(record[1:3], 1), self._dpi_value(record[3:5], 2)
            stages.append(DpiStage(x, None if y == x else y, enabled=record[0] == 1))
        active = block[0] if block[0] < DPI_STAGES else 0
        return DpiConfig(stages, active)

    def _dpi_value(self, code: bytes, axis: int) -> int:
        """The DPI a register code stands for; the nearest one for codes RDCfg never writes."""
        code = tuple(code)
        for entry in self.dpi_table:
            if entry[axis] == code:
                return entry[0]
        same = [e for e in self.dpi_table if e[axis][1] == code[1]] or self.dpi_table
        return min(same, key=lambda e: (abs(e[axis][0] - code[0]), e[0]))[0]

    def _decode_light(self, p: int, record: bytes) -> ZoneState:
        self.light_raw[p] = bytes(record)
        self.custom_light.discard(p)
        r, g, b, mode, speed, flag, bright = record
        for name, (m, f, animated) in self.led.items():
            if (m, f) != (mode, flag) or not 1 <= bright <= 3:
                continue
            if animated and not 1 <= speed <= 8 or not animated and speed:
                continue
            state = ZoneState(name, (r, g, b), round(bright * 100 / 3),
                              round((9 - speed) * 100 / 8) if animated else 50)
            if self._encode_light(p, state) == bytes(record):
                return state
        self.custom_light.add(p)
        return ZoneState("custom", (r, g, b), round(min(bright, 3) * 100 / 3), 50)

    def _decode_type4(self) -> ZoneState:
        """The effect the type-4 mask selects, from its own record."""
        mask = self.type4_raw[0]
        for i, (name, bit, mode, flag) in enumerate(TYPE4):
            if mask != bit or self.type4_raw[1]:
                continue
            record = self.type4_raw[2 + 8 * i:10 + 8 * i]
            state = ZoneState("off", (0, 0, 0), 100, 50) if name == "off" else \
                ZoneState(name, tuple(record[1:4]), round(min(max(record[7], 1), 3) * 100 / 3),
                          round((9 - record[5]) * 100 / 8) if 1 <= record[5] <= 8 else 50)
            if self._type4_record(i, state) == record:
                return state
        return ZoneState("custom", (0, 0, 0), 100, 50)

    # Planning --------------------------------------------------------------------
    def _encode_light(self, p: int, state: ZoneState) -> bytes:
        if state.mode == "custom" and p in self.custom_light:
            return self.light_raw[p]
        if state.mode not in self.led:
            raise NotSupported(f"{self.spec.name} has no {state.mode!r} lighting")
        mode, flag, animated = self.led[state.mode]
        bright = max(1, min(3, round(state.brightness * 3 / 100)))
        speed = 9 - max(1, min(8, round(state.speed * 8 / 100))) if animated else 0
        return bytes((*state.color, mode, speed, flag, bright))

    def _type4_record(self, index: int, state: ZoneState) -> bytes:
        name, _, mode, flag = TYPE4[index]
        if name == "off":
            return TYPE4_OFF
        bright = max(1, min(3, round(state.brightness * 3 / 100)))
        speed = 9 - max(1, min(8, round(state.speed * 8 / 100)))
        return bytes((0x81, *state.color, mode, speed, flag, bright))

    def _type4_steps(self, state: ZoneState) -> list[WriteStep]:
        """RDCfg 0x457a20 on lighting type 4: the mask, then all five records
        (the selected effect's from ``state``, the others as read)."""
        index = next((i for i, t in enumerate(TYPE4) if t[0] == state.mode), None)
        if index is None:
            if state.mode == "custom":
                return []
            raise NotSupported(f"{self.spec.name} has no {state.mode!r} lighting")
        if self.type4_raw is None or len(self.type4_raw) != 2 + 8 * len(TYPE4):
            raise NotSupported("type-4 lighting needs a complete verified effect snapshot")
        raw = bytearray(self.type4_raw)
        for i, (_, _, mode, flag) in enumerate(TYPE4):
            if i == index:
                continue  # this record is explicitly replaced by the requested edit
            record = raw[2 + 8 * i:10 + 8 * i]
            known = bytes(record) == TYPE4_OFF if TYPE4[i][0] == "off" else (
                record[0] == 0x81 and record[4] == mode and record[6] == flag
                and 1 <= record[5] <= 8 and 1 <= record[7] <= 3)
            if not known:
                raise NotSupported("type-4 lighting needs a complete verified effect snapshot")
        raw[2 + 8 * index:10 + 8 * index] = self._type4_record(index, state)
        steps = _write(ADDR_LED_SELECT, bytes((TYPE4[index][1], 0)), "lighting select")
        for i in range(len(TYPE4)):
            steps += _write(ADDR_LED + 8 * i, bytes(raw[2 + 8 * i:10 + 8 * i]),
                            f"lighting effect record {i + 1}" +
                            (f": {state.mode}" if i == index else ""))
        return steps

    def _dpi_record(self, stage: DpiStage) -> bytes:
        def nearest(dpi):
            return min(self.dpi_table, key=lambda e: (abs(e[0] - dpi), e[0]))
        x = nearest(stage.x)
        y = nearest(stage.x if stage.y is None else stage.y)
        return bytes((1 if stage.enabled else 0, *x[1], *y[2]))

    def _button_record(self, p: int, button_id: str, action: dict) -> bytes:
        if action["kind"] == "default":
            if (p, button_id) in self.unknown:          # restore exactly what was read
                return self.unknown[(p, button_id)]
            if button_id in self._factory:
                return self._factory[button_id]
            action = self.spec.button(button_id).default
        if action["kind"] == "recoil" and self._record[button_id] == 0:
            raise NotSupported("the left button cannot be a gun file (RDCfg refuses it)")
        return self._encode(action)

    def _left_clicks(self, buttons: dict) -> int:
        count = 0
        for b in self.spec.buttons:
            action = buttons.get(b.id) or {"kind": "default"}
            if action["kind"] == "default":
                action = b.default
            count += action.get("kind") == "mouse" and action.get("button") == "left"
        return count

    def plan(self, old: MouseConfig, new: MouseConfig) -> list[WriteStep]:
        light, stages, dpi, active, buttons, macros = [], [], [], [], [], []
        polling = scroll = lift = False
        type4 = None
        for c in diff(old, new):
            where = f"profile {c.profile + 1}"
            if c.kind == "button":
                action = act.normalize(c.new)
                r = self._record[c.key]
                address = PROFILE_BASES[c.profile] + BUTTONS + 4 * r
                buttons += _write(address, self._button_record(c.profile, c.key, action),
                                  f"{where} {c.key}: {act.describe(action)}")
            elif c.kind == "zone" and self.led_type == 4:
                if type4 is not None and type4 != c.new:
                    raise DriverError(f"{self.spec.name} keeps one lighting setting for all "
                                      "profiles; set the same lighting in each")
                type4 = c.new
            elif c.kind == "zone":
                record = self._encode_light(c.profile, c.new)
                light += _write(ADDR_LED + 8 * c.profile + 1, record,
                                f"{where} lighting: {c.new.mode}")
            elif c.kind == "polling":
                if c.new not in POLLING_CODES:
                    raise NotSupported(f"{self.spec.name} cannot poll at {c.new} Hz")
                polling = True
            elif c.kind == "dpi":
                stage_steps, record_steps = self._dpi_steps(c.profile, c.old, c.new)
                stages += stage_steps
                dpi += record_steps
            elif c.kind == "active-profile":
                if not 0 <= c.new < PROFILES:
                    raise DriverError(f"profile {c.new + 1} does not exist")
                active = _write(ADDR_ACTIVE, bytes((c.new, 0)),
                                f"active profile {c.new + 1}", ms=100)
            elif c.kind == "setting" and c.key == "scroll-speed" and c.profile >= 0:
                self._check_setting(c.key, c.new)
                scroll = True
            elif c.kind == "setting" and c.key == "lod" and c.profile < 0 and self._has_lift:
                self._check_setting(c.key, c.new)
                lift = True
            elif c.kind == "setting" and c.key == "pointer-speed" and c.profile < 0 \
                    and "pointer-speed" in self._settings:
                # Host-side, like RDCfg (0x45bd70): no bytes for the mouse; the
                # input service applies the speed while the profile is active.
                self._check_setting(c.key, c.new)
            elif c.kind == "setting":
                raise NotSupported(f"{self.spec.name} has no setting {c.key!r}")
            elif c.kind == "macro":
                macros += self._macro_steps(int(c.key), c.new)
        for p, (a, b) in enumerate(zip(old.profiles, new.profiles)):
            if self._left_clicks(a.buttons) and not self._left_clicks(b.buttons):
                raise DriverError(f"profile {p + 1}: at least one button must keep the left "
                                  "click (RDCfg refuses this too)")
        steps = []
        if type4 is not None:
            steps += self._type4_steps(type4)
        if light:          # RDCfg 0x457a20 clears 0x0446 before the lighting records
            steps += _write(ADDR_LED_SELECT, bytes(2), "lighting select") + light
        if polling:
            steps += self._polling_steps(new)
        if scroll:
            steps += self._scroll_steps(new)
        if stages:         # RDCfg 0x458670 commits the stage bytes itself
            steps += stages + _commit(0x02) + _commit(0x10)
        steps += dpi
        if lift:           # RDCfg 0x458e20 commits it itself
            steps += _write(ADDR_LIFT, bytes((new.settings["lod"], 0)),
                            f"lift-off distance: {self._setting_text('lod', new.settings['lod'])}",
                            ms=10) + _commit(0x08, ms=100)
        steps += active + buttons
        if not steps and not macros:
            return []
        commits = [s for mask in COMMIT_ORDER for s in _commit(mask)] if steps else []
        return ([WriteStep("feature", SESSION_START, "start session"), WriteStep("delay", ms=10)]
                + steps + commits + macros +
                [WriteStep("feature", SESSION_END, "end session"), WriteStep("delay", ms=10)])

    def _check_setting(self, setting_id: str, value) -> None:
        problem = self.spec.setting(setting_id).problem(value)
        if problem:
            raise DriverError(problem)

    def _setting_text(self, setting_id: str, value) -> str:
        return self.spec.setting(setting_id).text(value)

    def _dpi_steps(self, p: int, old: DpiConfig | None, new: DpiConfig):
        """(current-stage write, DPI record writes) for the stages that changed."""
        stages, dpi = [], []
        if len(new.stages) != DPI_STAGES:
            raise DriverError(f"{self.spec.name} requires {DPI_STAGES} DPI records; disable unused stages explicitly")
        if not any(s.enabled for s in new.stages):
            raise DriverError("at least one DPI stage must stay enabled")
        if not 0 <= new.active < len(new.stages) or not new.stages[new.active].enabled:
            raise DriverError("the current DPI stage must be an enabled stage")
        base = PROFILE_BASES[p]
        before = old.stages if old else []
        for i, stage in enumerate(new.stages):
            if i < len(before) and before[i] == stage:
                continue                           # unchanged: its record is not rewritten
            dpi += _write(base + DPI_RECORDS + 6 * i, self._dpi_record(stage),
                          f"profile {p + 1} DPI stage {i + 1}: {stage.x}")
        if old is None or old.active != new.active:
            stages += _write(base + STAGE, bytes((new.active,)),
                             f"profile {p + 1} current DPI stage {new.active + 1}")
        return stages, dpi

    def _polling_steps(self, new: MouseConfig) -> list[WriteStep]:
        """RDCfg 0x458350: codes for profiles 0-2 at 0x32, 3-4 at 0x38, zero companions."""
        raw = bytearray(2 * PROFILES)
        for p, profile in enumerate(new.profiles[:PROFILES]):
            if profile.polling is not None:
                raw[2 * p] = POLLING_CODES[profile.polling]
        return (_write(ADDR_POLLING, bytes(raw[0:6]), "polling, profiles 1-3", ms=50) +
                _write(ADDR_POLLING + 6, bytes(raw[6:10]), "polling, profiles 4-5", ms=50))

    def _scroll_values(self, config: MouseConfig) -> bytes:
        values = bytearray(self.scroll_raw[0::2][:PROFILES])
        for p, profile in enumerate(config.profiles[:PROFILES]):
            if "scroll-speed" in profile.settings:
                values[p] = profile.settings["scroll-speed"]
        return bytes(values)

    def _scroll_steps(self, new: MouseConfig) -> list[WriteStep]:
        """RDCfg 0x458580: one report 03 with all five profiles' scroll speed."""
        values = self._scroll_values(new)
        return [WriteStep("feature", scroll_report(values),
                          "scroll speed, profiles 1-5: " + "/".join(map(str, values))),
                WriteStep("delay", ms=100)]

    def _macro_steps(self, slot: int, macro: Macro | None) -> list[WriteStep]:
        if not 0 <= slot < self.slots:
            raise DriverError(f"{self.spec.name} has macro slots 1-{self.slots}")
        if macro is None or not macro.events:
            data, label = bytes(MACRO_SIZE), "clear"
        else:
            data, label = encode_macro(macro), f"{len(macro.events)} events"
        return [WriteStep("feature", macro_report(slot, data),
                          f"macro {slot + 1}: {label}"),
                WriteStep("delay", ms=100)]

    # Writing ---------------------------------------------------------------------
    def write(self, old, new, progress=None):
        steps = super().write(old, new, progress)
        for c in diff(old, new):
            if c.kind == "button" and c.new.get("kind") != "default":
                self.unknown.pop((c.profile, c.key), None)
            elif c.kind == "zone" and self.led_type == 4 and c.new.mode != "custom":
                index = next(i for i, t in enumerate(TYPE4) if t[0] == c.new.mode)
                raw = bytearray(self.type4_raw)
                raw[0:2] = (TYPE4[index][1], 0)
                raw[2 + 8 * index:10 + 8 * index] = self._type4_record(index, c.new)
                self.type4_raw = bytes(raw)
            elif c.kind == "zone" and c.new.mode != "custom":
                self.custom_light.discard(c.profile)
                self.light_raw[c.profile] = self._encode_light(c.profile, c.new)
            elif c.kind == "active-profile":
                self.active_raw = bytes((c.new, 0))
            elif c.kind == "setting" and c.key == "lod":
                self.lift_raw = bytes((c.new, 0))
            elif c.kind == "macro" and c.new is not None and c.new.events:
                self.macro_raw[int(c.key)] = encode_macro(c.new)
            elif c.kind == "macro":
                self.macro_raw.pop(int(c.key), None)
        raw = bytearray(2 * PROFILES)
        for p, profile in enumerate(new.profiles[:PROFILES]):
            if profile.polling in POLLING_CODES:
                raw[2 * p] = POLLING_CODES[profile.polling]
        self.polling_raw = bytes(raw)
        self.scroll_raw = b"".join(bytes((v, 0)) for v in self._scroll_values(new))
        return steps

    def warnings(self, old: MouseConfig, new: MouseConfig) -> list[str]:
        out = []
        if self.led_type == 4 and any(c.kind == "zone" for c in diff(old, new)):
            out.append(f"{self.spec.name} keeps one lighting setting for all profiles.")
        return out

    # Backups and live status -----------------------------------------------------
    def backup(self) -> dict:
        self._require_read_reference()
        self._session(False)
        try:
            data = self._read(0, IMAGE_END)
            slots = sorted({rec[1] & 0x3F for p in PROFILE_BASES for r in range(self.records)
                            for rec in [data[p + BUTTONS + 4 * r:p + BUTTONS + 4 * r + 4]]
                            if rec[0] in MACRO_TYPES.values() and rec[1] & 0x3F < self.slots})
            macros = {str(s): self._read(ADDR_MACROS + MACRO_SIZE * s, MACRO_SIZE).hex()
                      for s in slots}
        finally:
            self._session(True)
        image = {"family": self.family, "start": 0, "data": data.hex()}
        if macros:
            image["macros"] = macros
        return image

    def restore(self, image: dict) -> None:
        """Write back the records RDCfg writes wherever they differ from the image."""
        self.gate.check(self.spec)
        data = _image_data(image, self.family, IMAGE_END)
        saved_macros = {}
        try:
            for key, raw in image.get("macros", {}).items():
                slot, body = int(key), bytes.fromhex(raw)
                if not 0 <= slot < self.slots or len(body) != MACRO_SIZE or slot in saved_macros:
                    raise ValueError("macro slot or size outside this model's range")
                saved_macros[slot] = body
        except (AttributeError, TypeError, ValueError) as exc:
            raise DriverError(f"invalid macro backup: {exc}") from None
        companion_addresses = [ADDR_ACTIVE + 1, *range(ADDR_POLLING + 1, ADDR_POLLING + 10, 2)]
        if self._has_lift:
            companion_addresses.append(ADDR_LIFT + 1)
        if any(data[at] for at in companion_addresses):
            raise DriverError("backup contains nonzero setting companion bytes outside vendor builders")
        current_image = self.backup()
        current = bytes.fromhex(current_image["data"])
        steps = []

        def put(start, length, label):
            if data[start:start + length] != current[start:start + length]:
                steps.extend(_write(start, data[start:start + length], label))

        put(ADDR_LED_SELECT, 2, "lighting select")
        if self.led_type == 4:
            for i in range(len(TYPE4)):
                put(ADDR_LED + 8 * i, 8, f"lighting effect record {i + 1}")
        else:
            for p in range(PROFILES):
                put(ADDR_LED + 8 * p + 1, 7, f"lighting record {p + 1}")
        put(ADDR_POLLING, 6, "polling, profiles 1-3")
        put(ADDR_POLLING + 6, 4, "polling, profiles 4-5")
        if data[ADDR_SCROLL:ADDR_SCROLL + 10] != current[ADDR_SCROLL:ADDR_SCROLL + 10]:
            steps += [WriteStep("feature", scroll_report(data[ADDR_SCROLL:ADDR_SCROLL + 10:2]),
                                "scroll speed, profiles 1-5"), WriteStep("delay", ms=100)]
        for p, base in enumerate(PROFILE_BASES):
            put(base + STAGE, 1, f"profile {p + 1} current DPI stage")
            for i in range(DPI_STAGES):
                put(base + DPI_RECORDS + 6 * i, 5, f"profile {p + 1} DPI stage {i + 1}")
        if self._has_lift and data[ADDR_LIFT:ADDR_LIFT + 2] != current[ADDR_LIFT:ADDR_LIFT + 2]:
            steps += _write(ADDR_LIFT, data[ADDR_LIFT:ADDR_LIFT + 2], "lift-off distance") + \
                _commit(0x08, ms=100)
        put(ADDR_ACTIVE, 2, "active profile")
        for p, base in enumerate(PROFILE_BASES):
            for r in self.writable_records:
                put(base + BUTTONS + 4 * r, 4, f"profile {p + 1} button record {r}")
        macros = []
        now = current_image.get("macros", {})
        for slot, raw in sorted(saved_macros.items()):
            if now.get(str(slot)) != raw.hex():
                macros += [WriteStep("feature", macro_report(slot, raw),
                                     f"macro {slot + 1}"), WriteStep("delay", ms=100)]
        if not steps and not macros:
            return
        commits = [s for mask in COMMIT_ORDER for s in _commit(mask)] if steps else []
        self.execute([WriteStep("feature", SESSION_START, "start session"),
                      WriteStep("delay", ms=10)] + steps + commits + macros +
                     [WriteStep("feature", SESSION_END, "end session"),
                      WriteStep("delay", ms=10)])

    def status(self) -> dict:
        """Active profile and its current DPI stage, read without a session."""
        self._require_read_reference()
        active = self._read(ADDR_ACTIVE, 1)[0]
        if active >= PROFILES:
            return {}
        stage = self._read(PROFILE_BASES[active] + STAGE, 1)[0]
        return {"active_profile": active, "dpi_stage": stage}

    def factory_config(self) -> MouseConfig:
        if "reset" in self.spec.driver.get("write_verification", {}).get("pending", []):
            raise NotSupported(f"{self.spec.name}: factory reset is unavailable pending "
                               "verification of all effect and button factory records")
        return super().factory_config()

    # Host side -------------------------------------------------------------------
    @staticmethod
    def host_action(report: bytes) -> dict | None:
        """What RDCfg does on the host for an input report of the consumer
        collection (its reader thread 0x485ae0): a browser function bound as
        ``[8e, 01, ff, code]`` arrives as ``[id, ff, code]`` and RDCfg performs
        it (opens the start page, or presses VK_BROWSER_* / Ctrl+F). Returns
        the consumer action QindaMouse's input service should emit, else None."""
        if len(report) >= 3 and report[1:3] == bytes((0xFF, 0x24)):
            return act.make("key", usage=0x09, mods=1)  # find in page
        if len(report) >= 3 and report[1] == 0xFF and report[2] in BROWSER_CODES:
            return act.make("consumer", usage=BROWSER_CODES[report[2]])
        if len(report) >= 3 and report[1] == 0xFF and report[2] == 0x26:
            return act.make("consumer", usage=0x18A)     # RDCfg 0x45f940: the mail client
        return None
