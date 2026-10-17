"""Logitech HID++ 2.0 gaming mice, wired or behind a Lightspeed/Unifying receiver.

Implemented from Logitech's published HID++ documents and from Logitech's
own Windows software (Onboard Memory Manager's ``logi_nethidppio.dll``,
Logitech Gaming Software). docs/protocols/logitech.md gives every message
with its source. In short:

* Framing: output reports 0x10 (7 bytes), 0x11 (20) and 0x12 (64) carry
  report id, device index (0xFF corded or receiver, 1..6 behind a receiver),
  feature index, function << 4 | software id, parameters. A reply repeats
  device, feature and fn|swid bytes; the report ID may differ. Errors are ``[id, dev, 0xFF, feature, fn|swid, code]``
  (HID++ 2.0) or ``[0x10, dev, 0x8F, sub-id, register, code]`` (HID++ 1.0,
  receivers).
* Features are found with Root 0x0000 and FeatureSet 0x0001. Read here:
  0x0003 firmware, 0x0005 name, 0x1000/0x1001/0x1004 battery, 0x2201 DPI,
  0x8060/0x8061 report rate, 0x8100 onboard profiles.
* G mice keep their settings in 0x8100 onboard profiles: flash sectors of
  ``sector_size`` bytes whose last two bytes are a CRC-16/CCITT (init
  0xFFFF, big-endian). Sector 0 is the profile directory, ROM profiles start
  at 0x0101. The byte layout of a profile depends on the profile format the
  mouse reports (``LAYOUTS``, Logitech's own table).

``read`` only sends requests. Writes are planned: whole 0x8100 sectors
(start, 16-byte chunks, end; the mouse checks the CRC) or, on a mouse without
onboard profiles, the direct 0x2201/0x8060/0x8061 setters. ``execute`` sends
exactly those reports and waits for each reply. What the model cannot express
(macros, unknown function codes or
lighting effects) is kept as read and written back unchanged. Firmware
update (``NEVER_SENT``) is refused before anything reaches the mouse.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field, replace
from math import lcm

from .. import actions as act
from ..diff import diff
from ..driver import Driver, DriverError, NotSupported, Operation, WriteStep, register
from ..model import DpiConfig, DpiStage, MouseConfig, ProfileConfig, ZoneState
from ..transport import TransportError

# --- framing -------------------------------------------------------------------

SHORT, LONG, VERY_LONG = 0x10, 0x11, 0x12
REPORT_LENGTH = {SHORT: 7, LONG: 20, VERY_LONG: 64}
CORDED = 0xFF            # device index of a corded device or of a receiver
SW_ID = 0x0D             # 1..15; 0 marks unsolicited notifications
ERROR_20 = 0xFF          # feature index of a HID++ 2.0 error reply
ERROR_10 = 0x8F          # sub-id of a HID++ 1.0 error reply
PING = b"\x00\x00\x5a"   # Root getProtocolVersion with ping data 0x5A

ERRORS_20 = {1: "unknown error", 2: "invalid argument", 3: "out of range",
             4: "hardware error", 5: "not allowed", 6: "invalid feature index",
             7: "invalid function", 8: "busy", 9: "unsupported"}
ERRORS_10 = {1: "invalid sub-id", 2: "invalid address", 3: "invalid value",
             4: "connection failed", 5: "too many devices", 6: "already exists",
             7: "busy", 8: "unknown device", 9: "device unreachable (asleep or off)",
             0x0A: "request unavailable", 0x0B: "invalid parameter", 0x0C: "wrong PIN"}


class HidppError(DriverError):
    def __init__(self, message: str, code: int = 0, version: int = 20):
        super().__init__(message)
        self.code = code
        self.version = version


def frame(device: int, feature: int, function: int, params: bytes = b"",
          report_ids=(SHORT, LONG), sw_id: int = SW_ID) -> bytes:
    """One HID++ 2.0 request in the shortest report type the device declares."""
    params = bytes(params)
    for rid in (SHORT, LONG, VERY_LONG):
        if rid in report_ids and len(params) <= REPORT_LENGTH[rid] - 4:
            return bytes((rid, device, feature, (function & 0x0F) << 4 | sw_id)) + \
                params.ljust(REPORT_LENGTH[rid] - 4, b"\x00")
    raise DriverError(f"HID++: {len(params)} parameter bytes do not fit {report_ids}")


def register_request(device: int, sub_id: int, address: int, params: bytes = b"") -> bytes:
    """A HID++ 1.0 register request: 0x80/0x81/0x83 short, 0x82 long."""
    if sub_id == 0x82:
        return bytes((LONG, device, sub_id, address)) + bytes(params).ljust(16, b"\x00")
    return bytes((SHORT, device, sub_id, address)) + bytes(params).ljust(3, b"\x00")


def reply_to(request: bytes, reply: bytes) -> bytes | None:
    """The payload of ``reply`` if it answers ``request``; raise on an error reply.

    None for unrelated input: notifications, other programs' traffic, other
    device indexes.
    """
    if len(reply) < 6 or reply[0] not in REPORT_LENGTH or reply[1] != request[1]:
        return None
    if reply[2] == request[2] and reply[3] == request[3]:
        return bytes(reply[4:])
    if reply[2] in (ERROR_20, ERROR_10) and reply[3] == request[2] and reply[4] == request[3]:
        code = reply[5]
        if reply[2] == ERROR_20:
            raise HidppError(f"HID++ error {code} ({ERRORS_20.get(code, 'unknown')}) from "
                             f"feature index {request[2]}, function {request[3] >> 4}", code, 20)
        raise HidppError(f"HID++ 1.0 error {code} ({ERRORS_10.get(code, 'unknown')}) from "
                         f"sub-id 0x{request[2]:02x} register 0x{request[3]:02x}", code, 10)
    return None


class Channel:
    """Request/response over one transport for one device index."""

    def __init__(self, transport, device: int = CORDED, report_ids=(SHORT, LONG),
                 timeout_ms: int = 1000, retries: int = 2, check=None):
        self.transport = transport
        self.device = device
        self.report_ids = tuple(report_ids)
        self.timeout_ms = timeout_ms
        self.retries = retries
        self.check = check

    def exchange(self, request: bytes, resend_on_timeout: bool = True) -> bytes:
        """Send one prepared request; return its reply payload.

        Retries are QindaMouse policy, not a vendor guarantee: only requests
        that are safe to repeat (reads) are resent, after a timeout and after
        a Busy error. A mutating request is never resent: the 2012
        specification describes Busy as "cannot answer now", which does not
        establish that the request left nothing behind.
        """
        if self.check:
            self.check()
        for attempt in range(self.retries + 1):
            self.transport.write(request)
            deadline = time.monotonic() + self.timeout_ms / 1000
            while True:
                left = max(int((deadline - time.monotonic()) * 1000), 0)
                reply = self.transport.read(64, left)
                if not reply:
                    break
                try:
                    payload = reply_to(request, reply)
                except HidppError as exc:
                    if resend_on_timeout and exc.code == 8 and exc.version == 20 \
                            and attempt < self.retries:
                        self.transport.sleep(20)
                        break
                    raise
                if payload is not None:
                    return payload
                if left == 0:
                    reply = b""
                    break
            if not resend_on_timeout and not reply:
                break
        raise HidppError(f"HID++: no reply to {request[:4].hex(' ')}")

    def call(self, feature_index: int, function: int, params: bytes = b"",
             resend_on_timeout: bool = True) -> bytes:
        return self.exchange(frame(self.device, feature_index, function, params,
                                   self.report_ids), resend_on_timeout=resend_on_timeout)

    def read_register(self, address: int, params: bytes = b"") -> bytes:
        return self.exchange(register_request(self.device, 0x83, address, params))


# --- receiver pairing (HID++ 1.0 register 0xB2 [hidpp10]; Onboard Memory Manager's
# HIDReceiver.Pair -> logi_nethidppio.dll 0x180113ce0, open-lock builder 0x18010ab20,
# unpair 0x1801000d0) -------------------------------------------------------------
REG_PAIRING = 0xB2
PAIR_OPEN, PAIR_CLOSE, PAIR_UNPAIR = 0x01, 0x02, 0x03
PAIR_TIMEOUT_S = 0x19            # 25 s, what OMM asks for
NOTIFY_LOCK = 0x4A               # receiver lock change: r0 bit 0 open, r1 error
NOTIFY_CONNECT = 0x41            # device connection: r1 low nibble type, r2-r3 wireless PID
PAIR_ERRORS = {1: "timed out", 2: "unsupported device", 3: "too many devices",
               6: "connection sequence timed out"}


def pairing_request(action: int, index: int = 0, timeout: int = 0) -> bytes:
    """SET_REGISTER 0xB2: ``10 FF 80 B2 action index timeout``."""
    return register_request(CORDED, 0x80, REG_PAIRING, bytes((action, index, timeout)))


# --- features --------------------------------------------------------------------

ROOT, FEATURE_SET, FIRMWARE, NAME = 0x0000, 0x0001, 0x0003, 0x0005
BATTERY_LEVEL, BATTERY_VOLTAGE, BATTERY_UNIFIED = 0x1000, 0x1001, 0x1004
ADJUSTABLE_DPI = 0x2201
EXTENDED_ADJUSTABLE_DPI = 0x2202   # x2202: capabilities, per-direction ranges, LOD list
REPORT_RATE, EXTENDED_REPORT_RATE = 0x8060, 0x8061
COLOR_LED_EFFECTS, RGB_EFFECTS = 0x8070, 0x8071
ONBOARD_PROFILES = 0x8100
MODE_STATUS = 0x8090      # [x8090]: fn 0 get (status0, status1), fn 1 set (status, masks)
BUTTON_SPY = 0x8110       # OMM/G HUB mouse button spy: fn 1 start, fn 2 stop, event status
SURFACE_TUNING = 0x2240   # G HUB feature_2240_surface_tuning (lghub_agent 0x141dfacb0-...)
ST_GET_INFO, ST_SET_PARAMS, ST_ENTER, ST_SHUTTER, ST_SQUAL, ST_STOP, ST_EXIT = range(7)
TUNING_TIMEOUT_S = 30

# 0x8090 status1 bits as G HUB reads them (ToProtoModeStatus, lghub_agent 0x1418458f0):
# bit 0 hybrid (LIGHTFORCE power saving) vs optical only; bits 1-2 gaming surface mode,
# 01 on (LOD mode), 10 off (compatibility), 00 auto.
SURFACE_MODES = {0: "auto", 1: "on", 2: "off"}

# Feature-type bits of the Root/FeatureSet replies [x0000 Table 2, x0001]:
# bit 6 hidden ("should not be known/managed/used by end user configuration SW"),
# bit 5 engineering (hidden and disabled for user software). Onboard Memory
# Manager's Add8070Options skips a feature with option bit 0x40 (IL_0022-0030).
# Obsolete features (bit 7) stay usable: they are advertised for older software.
FEATURE_HIDDEN = 0x40 | 0x20
# x2202 getSensorCapabilities flags: bit 0 Y-DPI, bit 1 LOD, bit 2 calibration,
# bit 3 profile support. OMM get_SupportsAdvancedDPI (rva 0x8a88) requires the
# feature, the capabilities read and one of the Y/LOD bits before editing them.
CAP_DPI_Y, CAP_LOD = 0x01, 0x02
# x8070/x8071 effect-capability bit for a 16-bit period (Table 7's cycling and
# wave periods must be multiples of the reported effectPeriod).
CAP_PERIOD16 = 0x8000

# Firmware update: never sent. QindaMouse does not update firmware, and these can
# leave a mouse in its bootloader. Ids from the LGS firmware updaters' classes
# Feature00c0DFUControl, Feature00c1DFUControl, Feature00c2DFUControl and
# Feature00d0DFU (G203Update_v15.exe, G403Update.exe RTTI).
NEVER_SENT = frozenset({0x00C0, 0x00C1, 0x00C2, 0x00D0})

# 0x8100 functions (logi_nethidppio.dll request builders 0x1800e96a0-0x1800ebf30)
OP_INFO, OP_SET_MODE, OP_GET_MODE, OP_SET_PROFILE, OP_GET_PROFILE = 0, 1, 2, 3, 4
OP_READ, OP_WRITE_START, OP_WRITE_DATA, OP_WRITE_END = 5, 6, 7, 8
OP_GET_DPI_INDEX, OP_SET_DPI_INDEX = 0x0B, 0x0C
MODE_ONBOARD, MODE_HOST = 1, 2
ROM_SECTOR = 0x0100      # ROM (out-of-box) profile n is sector 0x0100 + n
DIRECTORY = 0x0000


def crc16(data: bytes) -> int:
    """CRC-16/CCITT of a 0x8100 sector body: poly 0x1021, init 0xFFFF."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021 if crc & 0x8000 else crc << 1) & 0xFFFF
    return crc


def seal(sector: bytes) -> bytes:
    """``sector`` with its last two bytes set to the big-endian CRC of the rest."""
    body = bytes(sector[:-2])
    return body + crc16(body).to_bytes(2, "big")


def sealed(sector: bytes) -> bool:
    return len(sector) > 2 and crc16(sector[:-2]) == int.from_bytes(sector[-2:], "big")


# --- onboard profile layouts -------------------------------------------------

@dataclass(frozen=True)
class Layout:
    """Offsets of one profile format's components in a profile sector
    (logi_nethidppio.dll 0x1800e7810 and the component builders it calls:
    0x1800ea2b0 base, 0x1800ea4b0 0x8070 LEDs, 0x1800ea590 timeouts and 0x8071
    clusters, 0x1800ea780 format 6, 0x1800eab60 formats 7-8)."""
    rate: int | None = 0x00              # report period in ms (formats 1-5)
    rate_wireless: int | None = None     # 0x8061 rate index (formats 6+)
    rate_wired: int | None = None
    dpi: int = 0x01                      # default index, shift index, then the table
    dpi_entry: int = 2                   # x LE16, or x LE16, y LE16, lift-off byte
    dpi_count: int = 5
    power_mode: int | None = 0x10
    angle_snap: int | None = 0x11
    write_counter: int | None = None     # 2 bytes (formats 4+)
    ps_timeout: int | None = None        # power-save timeout, 2 bytes (formats 4+)
    po_timeout: int | None = None        # power-off timeout, 2 bytes (formats 4+)
    bunny: int | None = None             # bunny hopping, 1 byte in 10 ms (formats 7+)
    buttons: int = 0x20
    g_shift: int = 0x60
    button_slots: int = 16
    name: int = 0xA0
    leds: tuple[int, ...] = ()           # active effect per slot: logo/side or clusters 0/1
    leds_idle: tuple[int, ...] = ()      # the same slots' power-save effects
    rgb: bool = False                    # slots hold 0x8071 cluster effects (formats 5+)
    flags: int | None = None             # lighting flags byte (formats 5+)


_T4 = dict(write_counter=0x12, ps_timeout=0x1C, po_timeout=0x1E)
_RGB = dict(leds=(0xD0, 0xDB), leds_idle=(0xE6, 0xF1), rgb=True, flags=0xFC)
_V6 = dict(rate=None, rate_wireless=0x00, rate_wired=0x01, dpi=0x02, dpi_entry=5,
           power_mode=0x21, angle_snap=0x22, write_counter=0x23, ps_timeout=0x2C,
           po_timeout=0x2E, buttons=0x30, g_shift=0x70, button_slots=12, **_RGB)
LAYOUTS = {1: Layout(), 2: Layout(leds=(0xD0, 0xDB)), 3: Layout(leds=(0xD0, 0xDB)),
           4: Layout(leds=(0xD0, 0xDB), leds_idle=(0xE6, 0xF1), **_T4),
           5: Layout(**_T4, **_RGB), 6: Layout(**_V6), 7: Layout(**_V6, bunny=0x25),
           8: Layout(**_V6, bunny=0x25)}

RATE_PERIODS = {1: 1000, 2: 500, 4: 250, 8: 125}       # formats 1-5 (enum ReportRate)
LOD_VALUES = (1, 2, 3)            # lift-off distance per stage: low, medium, high (OMM DPI::InitializeDPI)
RATE_INDEX = {0: 125, 1: 250, 2: 500, 3: 1000, 4: 2000, 5: 4000, 6: 8000}   # 0x8061
NAME_UNITS = 24                   # the name component: 24 UTF-16LE code units (0x30 bytes)


def decode_name(field: bytes) -> str:
    """A profile name as the native getter (dll 0x18006cc00) reads it: 0xFFFF
    in the first unit means unset; otherwise the UTF-16LE text up to the first
    0x0000 unit."""
    units = [field[n] << 8 | field[n + 1] for n in range(0, len(field) - 1, 2)]
    if not units or units[0] == 0xFFFF:
        return ""
    end = units.index(0) if 0 in units else len(units)
    return bytes(field[:2 * end]).decode("utf-16-le", "replace")


def encode_name(name: str) -> bytes:
    """The native setter (dll 0x18006dd50): the name as UTF-16LE, truncated to
    23 code units, then NUL units fill the 24-unit field (the last unit is
    always 0)."""
    raw = str(name).encode("utf-16-le", "replace")[:NAME_UNITS * 2 - 2]
    return raw.ljust(NAME_UNITS * 2, b"\x00")

# --- button records (logi_nethidppio.dll decoder 0x18006bf90, encoder 0x18006d280) ---
BEHAVIOR_REMAP, BEHAVIOR_FUNCTION = 0x80, 0x90       # 0x00/0x10 macros, 0x20 stop all
REMAP_NONE, REMAP_MOUSE, REMAP_KEY, REMAP_CONSUMER = 0, 1, 2, 3
CONSUMER_PAGE = 0x0C              # HID page byte of a media-key record
MOUSE_BITS = {"left": 0x01, "right": 0x02, "middle": 0x04, "back": 0x08, "forward": 0x10}
BIT_MOUSE = {bit: name for name, bit in MOUSE_BITS.items()}
# Feature8100/FUNCTION_OPCODES the model can express; the rest (profile n 0x0D, whose
# profile number Logitech's codec never serializes, performance mode 0x0E, host button
# 0x0F) are kept as read. G-shift (0x0B) is the layer-shift action (Onboard Memory
# Manager offers it, HIDAction 0x538c); default DPI (6) and the battery indicator (0x0C)
# are G HUB's Mouse.DPI_DEFAULT and Device.BATTERY_LIFE actions (macros.proto).
FUNCTIONS = {0x01: ("scroll", "left"), 0x02: ("scroll", "right"), 0x03: ("dpi", "up"),
             0x04: ("dpi", "down"), 0x05: ("dpi", "cycle"), 0x06: ("dpi", "default"),
             0x07: ("dpi", "shift"), 0x08: ("profile", "up"), 0x09: ("profile", "down"),
             0x0A: ("profile", "cycle"), 0x0B: ("layer-shift", ""), 0x0C: ("battery-check", ""),
             0x10: ("scroll", "down"), 0x11: ("scroll", "up")}
FUNCTION_CODES = {pair: code for code, pair in FUNCTIONS.items()}
FN_NO_ACTION = 0x00
FN_G_SHIFT = 0x0B


def _function_action(kind: str, op: str) -> dict:
    if kind == "scroll":
        return act.make(kind, dir=op)
    return act.make(kind, op=op) if op else act.make(kind)


def _function_key(action: dict) -> tuple[str, str]:
    kind = action["kind"]
    if kind == "scroll":
        return kind, action["dir"]
    return kind, action.get("op", "")


def decode_button(record: bytes) -> dict | None:
    """The action a 4-byte button record encodes; None if the model has no match."""
    b0, b1, b2, b3 = record[:4]
    behavior = 0xFF if b0 == 0xFF or (b0 == 0 and b1 == 0) else b0 & 0xF0
    if behavior == BEHAVIOR_REMAP:
        if b1 == REMAP_NONE:
            return act.make("disabled")
        if b1 == REMAP_MOUSE and (b2 << 8 | b3) in BIT_MOUSE:
            return act.make("mouse", button=BIT_MOUSE[b2 << 8 | b3])
        if b1 == REMAP_KEY and b3:
            return act.make("key", usage=b3, mods=b2)
        if b1 == REMAP_CONSUMER and b2 == CONSUMER_PAGE and b3:
            # The word is page << 8 | usage (OMM Assignment.onKeyPressCallback
            # IL_0251-0260); only page 0x0C names a consumer usage. A record
            # with any other page byte stays unknown (kept raw, written back).
            return act.make("consumer", usage=b3)
    elif behavior == BEHAVIOR_FUNCTION:
        if b1 == FN_NO_ACTION:
            return act.make("disabled")
        if b1 in FUNCTIONS:
            return _function_action(*FUNCTIONS[b1])
    return None


def encode_button(action: dict) -> bytes:
    """The record for ``action``; unused bytes are 0xFF as Logitech's encoder leaves them."""
    action = act.normalize(action)
    kind = action["kind"]
    if kind == "disabled":                  # "No Action", as OMM writes it (HIDAction 0x538c)
        return bytes((BEHAVIOR_FUNCTION, FN_NO_ACTION, 0xFF, 0xFF))
    if kind == "mouse":
        bit = MOUSE_BITS[action["button"]]
        return bytes((BEHAVIOR_REMAP, REMAP_MOUSE, bit >> 8, bit & 0xFF))
    if kind == "key":
        return bytes((BEHAVIOR_REMAP, REMAP_KEY, action["mods"], action["usage"]))
    if kind == "consumer":
        # OMM stores HID page << 8 | usage (Assignment.onKeyPressCallback IL_0251-025f),
        # which the native encoder writes big-endian: Play/Pause is 80 03 0C CD.
        usage = action["usage"]
        if usage > 0xFF:
            raise NotSupported(f"onboard media keys carry an 8-bit consumer usage, not "
                               f"0x{usage:x}")
        return bytes((BEHAVIOR_REMAP, REMAP_CONSUMER, CONSUMER_PAGE, usage))
    code = FUNCTION_CODES.get(_function_key(action))
    if code is not None:
        return bytes((BEHAVIOR_FUNCTION, code, 0xFF, 0xFF))
    raise NotSupported(f"Logitech onboard profiles cannot store {act.describe(action)}")


# --- lighting: an effect id and 10 parameters (Logitech x8070/x8071 documents) ---
# Records as Onboard Memory Manager writes them (HIDProfile.SetGenericEffect*,
# rva 0xa2b0-0xa7bc; parameter positions from logi_nethidppio.dll's EffectData
# setters and the x8070 effect table). 0x8071 clusters use the same ids for these.
EFFECT_OFF, EFFECT_FIXED, EFFECT_BREATHING, EFFECT_CYCLE, EFFECT_WAVE = 0, 1, 2, 3, 4
EFFECT_BREATHING_WAVE = 10
DEFAULT_PERIOD_MS = 5000          # what Onboard Memory Manager writes
IDLE_INTENSITY = 50               # OMM's power-save copy: intensity 0x32, colour halved
SINGLE_CLUSTER_EFFECTS = (EFFECT_OFF, EFFECT_FIXED, EFFECT_CYCLE, EFFECT_BREATHING_WAVE)
# Colour wave direction byte (x8070 effect 4, parameter 8) for the zone directions.
WAVE_DIRECTIONS = {1: "right", 6: "left", 2: "down", 7: "up", 3: "out", 8: "in"}
DIRECTION_WAVES = {name: code for code, name in WAVE_DIRECTIONS.items()}
DIRECTION_WAVES.update({"in": 4, "out": 5})                 # inward, outward
WAVE_DIRECTIONS.update({4: "in", 5: "out"})


def _speed(period_ms: int) -> int:
    """ZoneState.speed (100 is fastest) for an effect period of 1-20 s."""
    period_ms = max(1000, min(period_ms or DEFAULT_PERIOD_MS, 20000))
    return round(100 - (period_ms - 1000) * 99 / 19000)


def _period(speed: int) -> int:
    return round(1000 + (100 - max(1, min(int(speed), 100))) * 19000 / 99)


def snap_period(period_ms: int, quantum: int) -> int:
    """The nearest representable period: x8070 Table 7 requires cycling and
    wave periods to be multiples of the effect's ``effectPeriod`` from
    getZoneEffectInfo/getInfo, so a period the device cannot store is never
    written (QindaMouse applies the same grid to breathing waveform periods)."""
    quantum = max(1, int(quantum or 1))
    if quantum > 0xFFFF:
        raise NotSupported("the effect period grid has no 16-bit value")
    return min(0xFFFF // quantum, max(1, round(period_ms / quantum))) * quantum


def period_positions(effect: int) -> tuple[int, ...]:
    """Where the 16-bit period of ``effect`` sits in its 10 parameter bytes."""
    return {EFFECT_BREATHING_WAVE: (4, 5), EFFECT_CYCLE: (6, 7),
            EFFECT_WAVE: (7, 10)}.get(effect, ())


def decode_effect(record: bytes) -> ZoneState | None:
    effect, p = record[0], record[1:11]
    if effect == EFFECT_OFF:
        return ZoneState("off", (0, 0, 0), 100, 50)
    if effect == EFFECT_FIXED:
        return ZoneState("steady", (p[0], p[1], p[2]), 100, 50)
    if effect == EFFECT_BREATHING_WAVE:
        return ZoneState("breathing", (p[0], p[1], p[2]), min(p[6] or 100, 100),
                         _speed(p[3] << 8 | p[4]))
    if effect == EFFECT_CYCLE:
        return ZoneState("cycle", (255, 255, 255), min(p[7] or 100, 100),
                         _speed(p[5] << 8 | p[6]))
    if effect == EFFECT_WAVE:
        return ZoneState("wave", (255, 255, 255), min(p[8] or 100, 100),
                         _speed(p[9] << 8 | p[6]), (), WAVE_DIRECTIONS.get(p[7], ""))
    return None                       # breathing (2) speed byte, other effects: kept raw


def encode_effect(state: ZoneState, quantum: int | None = None) -> bytes:
    """Effect record as Onboard Memory Manager writes it (fixed without ramp,
    breathing as the waveform effect 10, cycling and wave with a 16-bit period).
    ``quantum`` is the effect's period increment from the device's effect
    information; the period is snapped onto that grid."""
    r, g, b = state.color
    period = _period(state.speed)
    if quantum:
        period = snap_period(period, quantum)
    level = max(1, min(int(state.brightness), 100))
    if state.mode == "off":
        return bytes(11)
    if state.mode == "steady":
        return bytes((EFFECT_FIXED, r, g, b, 2, 0, 0, 0, 0, 0, 0))
    if state.mode == "breathing":
        return bytes((EFFECT_BREATHING_WAVE, r, g, b, period >> 8, period & 0xFF, 0, level,
                      0, 0, 0))
    if state.mode == "cycle":
        return bytes((EFFECT_CYCLE, 0, 0, 0, 0, 0, period >> 8, period & 0xFF, level, 0, 0))
    if state.mode == "wave":
        direction = DIRECTION_WAVES.get(state.direction or "right", 1)
        return bytes((EFFECT_WAVE, 0, 0, 0, 0, 0, 0, period & 0xFF, direction, level,
                      period >> 8))
    raise NotSupported(f"Logitech lighting has no {state.mode!r} effect here")


def idle_effect(record: bytes, color_edit: bool = False) -> bytes:
    """OMM's passive record: intensity 50. Fixed RGB is halved; breathing RGB
    is halved by set_SelectedColor 0x9954, but retained by mode selection 0xa550.
    """
    out = bytearray(record)
    effect = out[0]
    if effect == EFFECT_FIXED or (effect == EFFECT_BREATHING_WAVE and color_edit):
        out[1:4] = bytes(v // 2 for v in out[1:4])
    intensity = {EFFECT_BREATHING_WAVE: 7, EFFECT_CYCLE: 8, EFFECT_WAVE: 9}.get(effect)
    if intensity is not None:
        out[intensity] = IDLE_INTENSITY
    return bytes(out)


def patch_effect(record: bytes, state: ZoneState, quantum: int | None = None) -> bytes:
    """Patch only edited fields of a known effect, preserving raw periods,
    animation/waveform and other operands that ZoneState cannot represent.
    """
    before = decode_effect(record)
    encoded = encode_effect(state, quantum)
    if before is None or before.mode != state.mode:
        return encoded
    out = bytearray(record)
    if state.color != before.color and out[0] in (EFFECT_FIXED, EFFECT_BREATHING_WAVE):
        out[1:4] = bytes(state.color)
    if state.speed != before.speed:
        for at in period_positions(out[0]):
            out[at] = encoded[at]
    if state.brightness != before.brightness:
        at = {EFFECT_BREATHING_WAVE: 7, EFFECT_CYCLE: 8, EFFECT_WAVE: 9}.get(out[0])
        if at is not None:
            out[at] = encoded[at]
    if state.direction != before.direction and out[0] == EFFECT_WAVE:
        out[8] = encoded[8]
    return bytes(out)


# --- battery: 0x1001 voltage to charge, Logitech's 240 mAh discharge table ---------
SOC_TABLE = ((4186, 100), (4067, 90), (3989, 80), (3922, 70), (3859, 60), (3811, 50),
             (3778, 40), (3751, 30), (3717, 20), (3671, 10), (3646, 5), (3500, 0))


def voltage_percent(millivolts: int, table=SOC_TABLE) -> int:
    """Charge for a 0x1001 voltage: ``table`` is (mV, percent) from full to empty, the
    240 mAh table or a model's own curve (spec ``driver.battery_mv``, from G HUB's
    per-model battery.xml discharge curves)."""
    table = [tuple(row) for row in table]
    if millivolts >= table[0][0]:
        return 100
    for (hi_mv, hi_pc), (lo_mv, lo_pc) in zip(table, table[1:]):
        if millivolts >= lo_mv:
            return round(lo_pc + (millivolts - lo_mv) * (hi_pc - lo_pc) / (hi_mv - lo_mv))
    return 0


# --- DPI lists (0x2201/0x2202: values, a 0xE000|step word between range ends, 0 ends) ---

def dpi_values(words) -> tuple[list[int], list[tuple[int, int, int]]]:
    """(single values, (low, step, high) ranges) of a sensor DPI list."""
    values: list[int] = []
    ranges: list[tuple[int, int, int]] = []
    words = list(words)
    i = 0
    previous_end = None
    while i < len(words) and words[i]:
        if words[i] >= 0xE000:
            low = values.pop() if values else previous_end
            if low is None or i + 1 >= len(words) or not words[i + 1]:
                break
            previous_end = words[i + 1]
            ranges.append((low, words[i] & 0x1FFF, previous_end))
            i += 2
            continue
        values.append(words[i])
        previous_end = None
        i += 1

    return values, ranges


# --- what read() learns ---------------------------------------------------------

@dataclass
class OnboardInfo:
    memory_model: int
    profile_format: int
    macro_format: int
    profile_count: int
    profile_count_oob: int
    button_count: int
    sector_count: int
    sector_size: int
    mechanical_layout: int = 0
    device_connection: int = 0

    @classmethod
    def parse(cls, p: bytes) -> "OnboardInfo":
        """getInfo (fn 0) reply (logi_nethidppio.dll 0x1800da560)."""
        return cls(p[0], p[1], p[2], p[3], p[4], p[5], p[6], p[7] << 8 | p[8], p[9],
                   p[10] & 0x07)


@dataclass
class Slot:
    """One profile: where it lives and its sector as read."""
    sector: int               # >= 0x0100 when the mouse still uses its ROM profile
    enabled: bool
    data: bytes
    entry: bytes = b"\x00\x00\x01\x00"     # directory entry (bytes 2, 3 kept)


@dataclass
class DeviceState:
    features: dict[int, int] = field(default_factory=dict)   # feature id -> index
    feature_flags: dict[int, int] = field(default_factory=dict)  # feature id -> type
    sensor_caps: int | None = None                # 0x2202 flags, None when unread
    sensor_dpi: dict[int, tuple] = field(default_factory=dict)  # direction -> (values, ranges)
    effect_info: dict[int, dict[tuple[int, int], tuple[int, int]]] = field(default_factory=dict)
    info: OnboardInfo | None = None
    directory: bytes = b""
    blank_sectors: set[int] = field(default_factory=set)  # read as entirely erased
    slots: list[Slot] = field(default_factory=list)
    mode: int = MODE_ONBOARD
    mode_status: int = 0                          # 0x8090 status1 as read
    rate_capabilities: dict[int, int] = field(default_factory=dict)
    actual_rates: int | None = None


@register
class HidppDriver(Driver):
    family = "logitech-hidpp"
    features = frozenset({"battery", "pairing", "calibration"})

    def __init__(self, spec, transport, gate=None, node=None):
        super().__init__(spec, transport, gate, node)
        ids = tuple(getattr(node, "report_ids", ()) or ())
        self.report_ids = tuple(r for r in (SHORT, LONG, VERY_LONG) if r in ids) or (SHORT, LONG)
        self.channel = Channel(transport, CORDED, self.report_ids)
        self.state = DeviceState()
        self.unknown: dict[tuple[int, str], bytes] = {}      # raw button records kept
        self.raw_effects: dict[tuple[int, str], bytes] = {}  # raw lighting records kept
        self._index = {b.id: int(b.driver["index"]) for b in spec.buttons}
        # Lighting slot per zone: spec order (slot 0 the logo or cluster 0, slot 1 the side
        # or cluster 1, OMM SetLogoLighting/SetSideLighting/SetCluster*), or driver.zone_slots.
        self._zone_slot = dict((spec.driver or {}).get("zone_slots") or
                               {z.id: n for n, z in enumerate(spec.zones)})
        # USB PIDs of the mouse itself (wired PID, wireless PID, 0x0003 model ids): they
        # pick per-variant data such as the battery curve.
        self.model_pids: list[int] = [] if node is None else [node.pid]
        self.rom_sectors: dict[int, bytes] = {}           # factory profiles, read on demand

    # Receivers ------------------------------------------------------------------
    @classmethod
    def probe(cls, node, transport, candidates):
        ids = tuple(getattr(node, "report_ids", ()) or ()) or (SHORT, LONG)
        present = []
        for identity in paired_devices(transport, ids):
            matched = [s for s in candidates if identify(s, identity)]
            if not matched and not identity.name:          # register only: ask the mouse
                asked = ask_identity(transport, identity.index, ids)
                matched = [s for s in candidates if asked and identify(s, asked)]
            present += [s for s in matched if s not in present]
        return present

    def open(self) -> None:
        super().open()
        getattr(self.transport, "drain", lambda: None)()        # stale input reports
        receiver = any(u.receiver and u.pid == getattr(self.node, "pid", None)
                       for u in self.spec.usb)
        if not receiver:
            return
        for identity in paired_devices(self.transport, self.report_ids):
            if not identify(self.spec, identity):
                asked = ask_identity(self.transport, identity.index, self.report_ids)
                if asked is None or not identify(self.spec, asked):
                    continue
            self.channel.device = identity.index
            self.model_pids = [p for p in (identity.wpid, *identity.pids) if p]
            return
        self.close()
        raise DriverError(f"{self.spec.name} is not paired to this receiver or is switched "
                          "off. Move the mouse to wake it, then rescan.")

    # Requests --------------------------------------------------------------------
    def _feature(self, feature_id: int) -> int | None:
        if feature_id in NEVER_SENT:
            raise NotSupported(f"HID++ feature 0x{feature_id:04x} is firmware update; "
                               "QindaMouse never sends it")
        # A hidden or engineering feature is not a user-configuration path even
        # when its ID is recognized [x0000/x0001; OMM Add8070Options IL_0022-0030].
        if self.state.feature_flags.get(feature_id, 0) & FEATURE_HIDDEN:
            return None
        return self.state.features.get(feature_id)

    def _call(self, feature_id: int, function: int, params: bytes = b"",
              resend_on_timeout: bool = True) -> bytes:
        index = self._feature(feature_id)
        if index is None:
            raise NotSupported(f"{self.spec.name} has no HID++ feature 0x{feature_id:04x}")
        return self.channel.call(index, function, params, resend_on_timeout=resend_on_timeout)

    def _discover(self) -> None:
        version = self.channel.call(0, 1, PING)
        if version[0] < 2:
            raise NotSupported(f"{self.spec.name} speaks HID++ {version[0]}.{version[1]}; "
                               "this driver needs HID++ 2.0")
        features = {ROOT: 0}
        flags = {ROOT: 0}
        index = self.channel.call(0, 0, FEATURE_SET.to_bytes(2, "big"))[0]
        if index:
            features[FEATURE_SET] = index
            for n in range(1, self.channel.call(index, 0)[0] + 1):
                reply = self.channel.call(index, 1, bytes((n,)))
                feature = reply[0] << 8 | reply[1]
                features[feature] = n
                flags[feature] = reply[2]          # the feature type [x0001 getFeatureID]
        self.state.features = features
        self.state.feature_flags = flags

    def _read_sector(self, sector: int, size: int) -> bytes:
        """memoryRead (fn 5) in 16-byte chunks; the last read ends at the sector end."""
        data = bytearray(size)
        offset = 0
        while offset < size:
            at = max(min(offset, size - 16), 0)
            chunk = self._call(ONBOARD_PROFILES, OP_READ,
                               sector.to_bytes(2, "big") + at.to_bytes(2, "big") + b"\x10")
            data[at:at + 16] = chunk[:16]
            offset = at + 16
        return bytes(data[:size])

    # Reading -----------------------------------------------------------------------
    def read(self) -> MouseConfig:
        self._discover()
        info: dict = {}
        self._read_identity(info)
        self.unknown.clear()
        self.raw_effects.clear()
        if self._feature(ONBOARD_PROFILES) is not None:
            config = self._read_onboard(info)
        else:
            config = self._read_direct()
        config.info.update(info)
        return config

    def _read_identity(self, info: dict) -> None:
        if self._feature(NAME) is not None:
            length = self._call(NAME, 0)[0]
            raw = b""
            while len(raw) < length:
                raw += self._call(NAME, 1, bytes((len(raw),)))[:length - len(raw)]
            info["device_name"] = raw.decode("utf-8", "replace").rstrip("\x00")
        if self._feature(FIRMWARE) is not None:
            device_info = self._call(FIRMWARE, 0)
            for n in range(3):                       # model id: one PID per transport
                pid = device_info[7 + 2 * n] << 8 | device_info[8 + 2 * n]
                if pid and pid not in self.model_pids:
                    self.model_pids.append(pid)
            for entity in range(device_info[0]):
                p = self._call(FIRMWARE, 1, bytes((entity,)))
                if p[0] == 0:                                   # main application
                    info["firmware"] = (f"{p[1:4].decode('ascii', 'replace')}{p[4]:02X}."
                                        f"{p[5]:02X} B{p[6]:02X}{p[7]:02X}")
                    break
        self.state.rate_capabilities.clear()
        self.state.actual_rates = None
        self.state.sensor_caps = None
        self.state.sensor_dpi.clear()
        self.state.effect_info.clear()
        if self._feature(EXTENDED_REPORT_RATE) is not None:
            for connection in (0, 1):
                try:
                    reply = self._call(EXTENDED_REPORT_RATE, 0, bytes((connection,)))
                    self.state.rate_capabilities[connection] = int.from_bytes(reply[:2], "big")
                except HidppError:
                    pass  # an unsupported connection stays unavailable
            reply = self._call(EXTENDED_REPORT_RATE, 1)
            self.state.actual_rates = int.from_bytes(reply[:2], "big")
        self._read_sensor_capabilities(info)
        self._read_effect_info()

    def _read_sensor_capabilities(self, info: dict) -> None:
        """What the sensor itself supports: x2202's capability flags, the
        per-direction DPI ranges and (for the info line) the plain 0x2201 list.
        Writes are validated against these (OMM get_SupportsAdvancedDPI 0x8a88
        reads exactly this feature before offering X/Y DPI and LOD)."""
        if self._feature(EXTENDED_ADJUSTABLE_DPI) is not None:
            caps = self._call(EXTENDED_ADJUSTABLE_DPI, 1, b"\x00")[2]
            self.state.sensor_caps = caps
            for direction in (0, 1):
                if direction and not caps & CAP_DPI_Y:
                    continue                     # x2202: Y answers invalid argument
                try:
                    self.state.sensor_dpi[direction] = dpi_values(self._sensor_dpi_words(
                        EXTENDED_ADJUSTABLE_DPI, 2, bytes((0, direction))))
                except HidppError:
                    pass
            values = self.state.sensor_dpi.get(0, ([], []))
        elif self._feature(ADJUSTABLE_DPI) is not None:
            p = self._call(ADJUSTABLE_DPI, 1, b"\x00")          # sensor 0's DPI list
            values = dpi_values(p[n] << 8 | p[n + 1] for n in range(1, len(p) - 1, 2))
            self.state.sensor_dpi[0] = values
        else:
            return
        singles, ranges = values
        if ranges:
            info["sensor_dpi"] = ", ".join(f"{lo}-{hi} step {st}" for lo, st, hi in ranges)
        elif singles:
            info["sensor_dpi"] = ", ".join(str(v) for v in singles)

    def _sensor_dpi_words(self, feature_id: int, function: int, params: bytes):
        """x2202 getSensorDpiRanges' 16-bit words: replies carry 13 list bytes
        each (Table 5) and a value may straddle two replies, so the byte
        streams are concatenated until the 0x0000 terminator."""
        stream = bytearray()
        for page in range(16):
            reply = self._call(feature_id, function, params + bytes((page,)))
            stream += bytes(reply[3:16])
            if 0 in (stream[n] << 8 | stream[n + 1] for n in range(0, len(stream) - 1, 2)):
                break                          # the end-of-list sentinel
        words = []
        for n in range(0, len(stream) - 1, 2):
            word = stream[n] << 8 | stream[n + 1]
            if word == 0:
                break
            words.append(word)
        return words

    def _read_effect_info(self) -> None:
        """Each advertised effect's capabilities and period increment: x8070
        getZoneEffectInfo (fn 0 zone count, fn 1 zone info, fn 2 effect info)
        and the same walk over x8071's getInfo (device, cluster, effect)."""

        def effect_reply(p: bytes) -> tuple[int, int, int]:
            return p[2] << 8 | p[3], p[4] << 8 | p[5], p[6] << 8 | p[7]

        for feature_id in (COLOR_LED_EFFECTS, RGB_EFFECTS):
            if self._feature(feature_id) is None:
                continue
            try:
                if feature_id == COLOR_LED_EFFECTS:
                    zones = self._call(feature_id, 0)[0]
                    counts = [self._call(feature_id, 1, bytes((z,)))[3] for z in range(zones)]
                    function = 2                     # getZoneEffectInfo
                else:
                    zones = self._call(feature_id, 0, b"\xff\xff\x00")[2]
                    counts = [self._call(feature_id, 0, bytes((c, 0xFF, 0)))[4]
                              for c in range(zones)]
                    function = 0                     # getInfo about an effect
                quanta: dict[tuple[int, int], tuple[int, int]] = {}
                for a, count in enumerate(counts):
                    for b in range(count):
                        try:
                            effect, caps, period = effect_reply(
                                self._call(feature_id, function, bytes((a, b))))
                        except HidppError:
                            continue
                        quanta[a, effect] = (caps, period)
                self.state.effect_info[feature_id] = quanta
            except (HidppError, IndexError):
                continue                       # a device may drop any of these reads

    def _read_onboard(self, info: dict) -> MouseConfig:
        state = self.state
        state.info = onboard = OnboardInfo.parse(self._call(ONBOARD_PROFILES, OP_INFO))
        layout = LAYOUTS.get(onboard.profile_format)
        if layout is None:
            raise NotSupported(f"{self.spec.name}: onboard profile format "
                               f"{onboard.profile_format} is not decoded")
        info["profile_format"] = onboard.profile_format
        state.mode = self._call(ONBOARD_PROFILES, OP_GET_MODE)[0]
        state.directory = self._read_sector(DIRECTORY, onboard.sector_size)
        entries = parse_directory(state.directory) if sealed(state.directory) else []
        if not entries:                      # never configured: the ROM profiles are in use
            entries = [(ROM_SECTOR + n, True, bytes((1, n, 1, 0)))
                       for n in range(1, max(onboard.profile_count_oob, 1) + 1)]
            info["profiles"] = "factory (ROM) profiles"
        state.slots = []
        for n, (sector, enabled, entry) in enumerate(entries[:onboard.profile_count]):
            data = self._read_sector(sector, onboard.sector_size)
            if sector < ROM_SECTOR and not sealed(data):
                # Damaged user sector: show the ROM copy, but keep the original
                # user sector as the slot's target - it is still this profile's
                # writable storage, and an edit must repair it in place instead
                # of allocating a guessed sector elsewhere.
                source = ROM_SECTOR + min(n + 1, max(onboard.profile_count_oob, 1))
                data = self._read_sector(source, onboard.sector_size)
                self.rom_sectors[source] = data
                info[f"profile_{n + 1}"] = "user sector failed its CRC; showing the ROM profile"
            state.slots.append(Slot(sector, enabled, data, entry))
            if sector >= ROM_SECTOR:
                self.rom_sectors[sector] = data
        state.blank_sectors.clear()
        if any(slot.sector >= ROM_SECTOR for slot in state.slots):
            # An unreferenced sector may contain opaque macro data. Only a
            # completely erased, successfully read sector is allocatable.
            occupied = {sector for sector, _, _ in entries}
            for candidate in range(1, min(ROM_SECTOR, onboard.sector_count,
                                          onboard.profile_count + 1)):
                if candidate in occupied:
                    continue
                try:
                    candidate_data = self._read_sector(candidate, onboard.sector_size)
                except HidppError:
                    continue
                if candidate_data == b"\xff" * onboard.sector_size:
                    state.blank_sectors.add(candidate)
        current = int.from_bytes(self._call(ONBOARD_PROFILES, OP_GET_PROFILE)[:2], "big")
        profiles = [self._decode_profile(n, slot.data, layout)
                    for n, slot in enumerate(state.slots)]
        if not profiles:
            raise DriverError(f"{self.spec.name} reports no onboard profiles")
        active = next((n for n, s in enumerate(state.slots) if s.sector == current), 0)
        settings = {}
        if self._has_setting("onboard-mode"):
            settings["onboard-mode"] = state.mode == MODE_ONBOARD
        settings.update(self._read_mode_status())
        return MouseConfig(profiles, active, {}, {}, settings)

    def _read_mode_status(self) -> dict:
        wanted = [sid for sid in ("lightforce-mode", "surface-mode") if self._has_setting(sid)]
        if not wanted or self._feature(MODE_STATUS) is None:
            return {}
        status1 = self._call(MODE_STATUS, 0)[1]
        self.state.mode_status = status1
        out = {}
        if "lightforce-mode" in wanted:
            out["lightforce-mode"] = "hybrid" if status1 & 0x01 else "optical"
        if "surface-mode" in wanted:
            out["surface-mode"] = SURFACE_MODES.get(status1 >> 1 & 0x03, "auto")
        return out

    def _binding_slot(self, layout: Layout, key: str) -> int | None:
        """Offset of a binding's 4-byte record: the main layer, or for "<id>@shift" the
        profile's G-shift layer (Onboard Memory Manager edits both, populateFields
        IL_0963 / OnAssignmentChanged IL_0066). None if the format has no such slot."""
        button_id, _, layer = key.partition("@")
        index = self._index[button_id]
        if button_id in self.spec.driver.get("unverified_buttons", ()):
            return None
        if index >= layout.button_slots:
            return None
        return (layout.g_shift if layer else layout.buttons) + 4 * index

    def _binding_keys(self) -> list[str]:
        keys = [b.id for b in self.spec.buttons]
        for layer in self.spec.layers:
            keys += [f"{b.id}@{layer.id}" for b in self.spec.buttons]
        return keys

    def _decode_profile(self, n: int, data: bytes, layout: Layout) -> ProfileConfig:
        buttons = {}
        for key in self._binding_keys():
            at = self._binding_slot(layout, key)
            action = decode_button(data[at:at + 4]) if at is not None else None
            if action is None:
                if at is not None:
                    self.unknown[(n, key)] = bytes(data[at:at + 4])
                action = {"kind": "default"}
            buttons[key] = action
        stages, positions = [], []
        for slot in range(layout.dpi_count):
            at = layout.dpi + 2 + slot * layout.dpi_entry
            x = int.from_bytes(data[at:at + 2], "little")
            enabled = x not in (0, 0xFFFF)
            y = int.from_bytes(data[at + 2:at + 4], "little") if layout.dpi_entry >= 4 else x
            # Physical positions are part of the record: default, shift and
            # per-stage LOD all name them. Disabled slots must not compact.
            stages.append(DpiStage(x if enabled else self.spec.dpi.min,
                                   None if not enabled or y in (x, 0, 0xFFFF) else y,
                                   enabled=enabled))
            if enabled:
                positions.append(slot)
        default, shift = data[layout.dpi], data[layout.dpi + 1]
        active = default if default in positions else (positions[0] if positions else 0)
        dpi = DpiConfig(stages, active) if positions else None
        if shift in positions:
            for action in buttons.values():
                if action.get("kind") == "dpi" and action.get("op") == "shift":
                    action["dpi"] = min(stages[shift].x, 60000)
        if layout.rate is not None:
            polling = RATE_PERIODS.get(data[layout.rate])
        elif self._has_setting("polling-wired"):     # wired rate is its own setting
            polling = RATE_INDEX.get(data[layout.rate_wireless])
        else:
            at = layout.rate_wired if self.channel.device == CORDED else layout.rate_wireless
            polling = RATE_INDEX.get(data[at])
        lighting = {}
        for zone in self.spec.zones:
            slot = self._zone_slot[zone.id]
            if slot >= len(layout.leds):
                continue
            record = bytes(data[layout.leds[slot]:layout.leds[slot] + 11])
            state = decode_effect(record)
            if state is None or state.mode not in zone.modes:
                self.raw_effects[(n, zone.id)] = record
                state = ZoneState("custom", (255, 255, 255), 100, 50) \
                    if "custom" in zone.modes else None
            if state is not None:
                lighting[zone.id] = state
        return ProfileConfig(buttons, dpi, polling, lighting,
                             self._profile_settings(n, data, layout))

    # Settings ---------------------------------------------------------------------
    def _has_setting(self, setting_id: str) -> bool:
        return any(s.id == setting_id for s in self.spec.settings)

    def _stage_offsets(self, data, layout: Layout) -> list[int]:
        return [layout.dpi + 2 + n * layout.dpi_entry for n in range(layout.dpi_count)]

    def _profile_settings(self, n: int, data: bytes, layout: Layout) -> dict:
        """Profile-scope settings the spec declares, as the sector stores them."""
        out = {}
        stages = self._stage_offsets(data, layout)
        for setting in self.spec.settings:
            if setting.scope != "profile":
                continue
            sid, value = setting.id, None
            if sid == "polling-wired" and layout.rate_wired is not None:
                value = RATE_INDEX.get(data[layout.rate_wired])
            elif sid in ("lod", "lod-shift") and layout.dpi_entry >= 5:
                index = data[layout.dpi] if sid == "lod" else data[layout.dpi + 1]
                if index < layout.dpi_count:
                    value = data[stages[index] + 4] if data[stages[index] + 4] in LOD_VALUES \
                        else None
            elif sid == "bunny-hopping" and layout.bunny is not None:
                raw = data[layout.bunny]
                value = 0 if raw in (0, 0xFF) else min(raw * 10, setting.max or raw * 10)
            elif sid == "angle-snapping" and layout.angle_snap is not None:
                if data[layout.angle_snap] in (0, 1):
                    value = bool(data[layout.angle_snap])
            elif sid == "profile-name" and layout.name:
                value = decode_name(data[layout.name:layout.name + NAME_UNITS * 2])
            elif sid == "profile-enabled" and n < len(self.state.slots):
                value = self.state.slots[n].enabled
            if value is not None and setting.problem(value) is None:
                out[sid] = value
        return out

    def _put_setting(self, data: bytearray, layout: Layout, setting_id: str, value) -> None:
        fmt = self.state.info.profile_format
        stages = self._stage_offsets(data, layout)
        if setting_id == "polling-wired" and layout.rate_wired is not None:
            index = {v: k for k, v in RATE_INDEX.items()}.get(value)
            if index is None or index > 3:        # OMM offers wired 125-1000 Hz only
                raise NotSupported(f"the wired report rate is 125-1000 Hz, not {value} Hz")
            self._check_rate(value, 0)
            data[layout.rate_wired] = index
        elif setting_id in ("lod", "lod-shift") and layout.dpi_entry >= 5:
            if value not in LOD_VALUES:
                raise NotSupported(f"lift-off distance {value!r} is not 1-3")
            shift = data[layout.dpi + 1]
            for n, at in enumerate(stages):
                if (n == shift) == (setting_id == "lod-shift"):
                    data[at + 4] = value
        elif setting_id == "bunny-hopping" and layout.bunny is not None:
            data[layout.bunny] = value // 10
        elif setting_id == "angle-snapping" and layout.angle_snap is not None:
            data[layout.angle_snap] = int(bool(value))
        elif setting_id == "profile-name" and layout.name:
            data[layout.name:layout.name + NAME_UNITS * 2] = encode_name(value)
        else:
            raise NotSupported(f"profile format {fmt} has no {setting_id}")

    def _check_sensor_setting(self, layout: Layout, setting_id: str, value) -> None:
        """X/Y DPI and LOD are sensor options: the profile layout only shows
        where they would be stored. OMM's get_SupportsAdvancedDPI (0x8a88)
        requires the sensor's own 0x2202 capabilities before editing either,
        and so does QindaMouse."""
        if setting_id not in ("lod", "lod-shift"):
            return
        if self.state.sensor_caps is None or not self.state.sensor_caps & CAP_LOD:
            raise NotSupported(f"{self.spec.name}: the sensor's lift-off distance support "
                               "has not been established (0x2202 capabilities unread or "
                               "absent); LOD edits are refused")
        if value not in LOD_VALUES:
            raise NotSupported(f"lift-off distance {value!r} is not 1-3 "
                               "(x2202 getSensorLodList: 1 low, 2 medium, 3 high)")

    def _check_sensor_dpi(self, dpi: DpiConfig, layout: Layout | None = None) -> None:
        """Every stage value must be one the sensor itself offers (x2202
        getSensorDpiRanges per direction, or 0x2201's list); an asymmetric Y
        value additionally needs the sensor's Y capability and Y range."""
        if 0 not in self.state.sensor_dpi:
            raise NotSupported(f"{self.spec.name}: the sensor's DPI list has not been read, "
                               "so no DPI value can be checked against it")
        values, ranges = self.state.sensor_dpi[0]
        for stage in dpi.stages:
            if not stage.enabled:
                continue
            if stage.x not in values and not any(lo <= stage.x <= hi and
                                                 (stage.x - lo) % step == 0
                                                 for lo, step, hi in ranges):
                raise NotSupported(f"{stage.x} DPI is not a resolution the sensor offers")
        if not any(stage.enabled and stage.y is not None and stage.y != stage.x
                   for stage in dpi.stages):
            return
        if self.state.sensor_caps is None or not self.state.sensor_caps & CAP_DPI_Y:
            raise NotSupported(f"{self.spec.name}: the sensor's separate Y-DPI support has "
                               "not been established (0x2202 capabilities unread or absent)")
        y_values, y_ranges = self.state.sensor_dpi.get(1, ([], []))
        for stage in dpi.stages:
            if not stage.enabled or stage.y is None or stage.y == stage.x:
                continue
            if stage.y not in y_values and not any(lo <= stage.y <= hi and
                                                   (stage.y - lo) % step == 0
                                                   for lo, step, hi in y_ranges):
                raise NotSupported(f"{stage.y} DPI is not a Y resolution the sensor offers")

    def _read_direct(self) -> MouseConfig:
        """A mouse without onboard profiles: its current DPI and report rate."""
        dpi = polling = None
        if self._feature(ADJUSTABLE_DPI) is not None:
            p = self._call(ADJUSTABLE_DPI, 2, b"\x00")
            dpi = DpiConfig([DpiStage(p[1] << 8 | p[2])], 0)
        if self._feature(EXTENDED_REPORT_RATE) is not None:
            wireless = int(self.channel.device != CORDED)
            polling = RATE_INDEX.get(self._call(EXTENDED_REPORT_RATE, 2, bytes((wireless,)))[0])
        elif self._feature(REPORT_RATE) is not None:
            period = self._call(REPORT_RATE, 1)[0]
            polling = 1000 // period if period else None
        buttons = {b.id: {"kind": "default"} for b in self.spec.buttons}
        return MouseConfig([ProfileConfig(buttons, dpi, polling, {})], 0, {}, {})

    # Planning (pure) ----------------------------------------------------------------
    def plan(self, old: MouseConfig, new: MouseConfig) -> list[WriteStep]:
        return self._build(old, new)[0]

    def _build(self, old: MouseConfig, new: MouseConfig):
        """The write steps and the slots and directory the mouse holds afterwards."""
        changes = diff(old, new)
        if self.state.info is None:
            return self._plan_direct(changes), None, None
        layout = LAYOUTS[self.state.info.profile_format]
        for profile in new.profiles:
            for action in profile.buttons.values():
                action = act.normalize(action)
                if action["kind"] == "dpi" and action["op"] == "shift" and \
                        (profile.dpi is None or not any(stage.enabled and stage.x == action["dpi"]
                                                       for stage in profile.dpi.stages)):
                    raise NotSupported("DPI shift needs an enabled stage of its assigned DPI")
        edited: dict[int, bytearray] = {}
        slots = [replace(s) for s in self.state.slots]
        flags_changed = False
        mode = None                                   # an explicit on-board memory switch
        status_steps: list[WriteStep] = []
        for c in sorted(changes, key=lambda c: c.kind != "dpi"):   # stages before DPI shift
            if c.kind == "macro":
                raise NotSupported("Logitech onboard macros are not decoded yet")
            if c.kind == "active-profile":
                continue
            if c.kind == "setting" and c.profile < 0:
                if c.key == "onboard-mode":
                    mode = MODE_ONBOARD if c.new else MODE_HOST
                elif c.key in ("lightforce-mode", "surface-mode"):
                    status_steps.append(self._mode_status_step(c.key, c.new))
                else:
                    raise NotSupported(f"{self.spec.name} has no device setting {c.key!r}")
                continue
            if c.kind == "setting" and c.key == "profile-enabled":
                slots[c.profile] = replace(slots[c.profile], enabled=bool(c.new))
                flags_changed = True
                continue
            data = edited.setdefault(c.profile, bytearray(self.state.slots[c.profile].data))
            if c.kind == "button":
                self._put_button(data, layout, c.profile, c.key, c.new)
            elif c.kind == "dpi":
                self._check_sensor_dpi(c.new, layout)
                self._put_dpi(data, layout, c.new)
            elif c.kind == "polling":
                self._put_polling(data, layout, c.new)
            elif c.kind == "zone":
                self._put_zone(data, layout, c.profile, c.key, c.new)
            elif c.kind == "setting":
                self._check_sensor_setting(layout, c.key, c.new)
                self._put_setting(data, layout, c.key, c.new)
        self._check_gshift_lock(edited, layout)
        steps: list[WriteStep] = []
        # A semantic Default edit can resolve to the bytes already stored.
        edited = {n: data for n, data in edited.items()
                  if seal(bytes(data)) != slots[n].data}
        moved = False
        taken = {sector for sector, _, _ in parse_directory(self.state.directory)}
        taken.update(s.sector for s in slots)
        for n, data in sorted(edited.items()):
            target = slots[n].sector
            if target >= ROM_SECTOR:      # ROM is read-only: copy into a free user sector
                target = self._free_sector(taken)
                moved = True
            taken.add(target)
            slots[n] = replace(slots[n], sector=target, data=seal(bytes(data)))
            steps += self._write_sector(target, slots[n].data, f"profile {n + 1}")
        directory = self.state.directory
        if flags_changed or ((moved or not parse_directory(directory) or not sealed(directory))
                             and edited):
            directory = build_directory(slots, self.state.info.sector_size)
            steps += self._write_sector(DIRECTORY, directory, "profile directory")
        for c in changes:
            if c.kind == "active-profile":
                steps.append(self._step(OP_SET_PROFILE, slots[c.new].sector.to_bytes(2, "big"),
                                        f"activate profile {c.new + 1}"))
        # No implicit mode switch: OMM's profile write path (HIDProfile.Write
        # 0x1cca4) sends the sector and the directory only; host and on-board
        # mode change only through the onboard-mode setting or software_steps.
        if mode is not None and mode != self.state.mode:
            steps.append(self._step(OP_SET_MODE, bytes((mode,)),
                                    "use the onboard profiles" if mode == MODE_ONBOARD else
                                    "hand the mouse to the host (on-board memory off)"))
        return steps + status_steps, slots, directory

    def _free_sector(self, taken: set[int]) -> int:
        """A user sector no directory entry and no other edit in this plan
        claims. QindaMouse policy: the profile write path itself (sector plus a
        rewritten directory, ProfileDirectory.Write) is vendor-established, but
        no exported vendor code shows how a fresh sector is chosen, so an edit
        to a ROM-backed profile only ever takes a provably unoccupied sector
        and refuses when none is left. A candidate must also have been read
        as completely erased; unreferenced opaque macro data is never overwritten."""
        for sector in sorted(self.state.blank_sectors):
            if sector not in taken:
                return sector
        raise NotSupported(f"{self.spec.name} has no verified blank user sector left "
                           "that no profile occupies")

    def _check_gshift_lock(self, edited: dict[int, bytearray], layout: Layout) -> None:
        """OMM OnAssignmentChanged (rva 0x9244, IL_0191-01e7) disables a G-shift
        button's shifted row and assigns it the same G-shift action. While a
        button's base record is G-shift, its shifted row stays locked to it."""
        for data in edited.values():
            for button in self.spec.buttons:
                base = self._binding_slot(layout, button.id)
                shifted = self._binding_slot(layout, f"{button.id}@shift")
                if base is None or shifted is None:
                    continue
                record = bytes((BEHAVIOR_FUNCTION, FN_G_SHIFT, 0xFF, 0xFF))
                if bytes(data[base:base + 4]) == record and \
                        bytes(data[shifted:shifted + 4]) != record:
                    raise NotSupported(f"{self.spec.binding_label(button.id)}: while it is "
                                       "G-shift, its shifted row is locked to G-shift too")

    def _mode_status_step(self, setting_id: str, value) -> WriteStep:
        """0x8090 fn 1 setModeStatus(status0, status1, mask0, mask1) [x8090]; only the
        masked status1 bits change."""
        if setting_id == "lightforce-mode":
            bits, mask = (0x01 if value == "hybrid" else 0x00), 0x01
        else:
            code = {v: k for k, v in SURFACE_MODES.items()}.get(value)
            if code is None:
                raise NotSupported(f"gaming surface mode {value!r} is auto, on or off")
            bits, mask = code << 1, 0x06
        return self._step(1, bytes((0, bits, 0, mask)), f"{setting_id}: {value}", MODE_STATUS)

    def _step(self, function: int, params: bytes, label: str,
              feature_id: int = ONBOARD_PROFILES) -> WriteStep:
        index = self._feature(feature_id)
        if index is None:
            raise NotSupported(f"{self.spec.name} has no HID++ feature 0x{feature_id:04x}")
        return WriteStep("output", frame(self.channel.device, index, function, params,
                                         self.report_ids), label)

    def _write_sector(self, sector: int, data: bytes, label: str) -> list[WriteStep]:
        """Start write (sector, offset 0, length), 16-byte chunks (0xFF padded), end."""
        steps = [self._step(OP_WRITE_START, sector.to_bytes(2, "big") + b"\x00\x00" +
                            len(data).to_bytes(2, "big"), f"{label}: write sector 0x{sector:04x}")]
        for at in range(0, len(data), 16):
            steps.append(self._step(OP_WRITE_DATA, data[at:at + 16].ljust(16, b"\xff"),
                                    f"{label}: bytes {at}-{min(at + 16, len(data)) - 1}"))
        return steps + [self._step(OP_WRITE_END, b"", f"{label}: end write (CRC checked)")]

    def _put_button(self, data: bytearray, layout: Layout, n: int, key: str,
                    action: dict) -> None:
        at = self._binding_slot(layout, key)
        if at is None:
            raise NotSupported(f"{self.spec.binding_label(key)} has no slot in profile format "
                               f"{self.state.info.profile_format}")
        layered = "@" in key
        if action.get("kind") == "default":
            record = self.unknown.get((n, key))
            if record is None:
                # Without a preserved raw record, Default means "the factory
                # binding" - which is only writable where a source established
                # it (spec.factory / per-binding provenance). The absent depot
                # defaults cannot be substituted by a guess.
                if self.spec.driver.get("factory_defaults_pending"):
                    raise NotSupported(f"{self.spec.binding_label(key)}: this model's factory "
                                       "default is unverified, so Default cannot be written; "
                                       "choose an action instead")
                default = self.spec.binding_default(key)
                record = bytes(data[at:at + 4]) if default["kind"] == "default" \
                    else encode_button(default)
        else:
            action = act.normalize(action)
            if layered and (action["kind"] == "layer-shift" or
                            (action["kind"] == "dpi" and action["op"] == "shift")):
                # OMM leaves DPI shift and G-shift out of the G-shift layer's list
                # (lambda 0x197ba); the G-shift row of a G-shift button follows it.
                raise NotSupported("the G-shift layer cannot hold DPI shift or G-shift")
            record = encode_button(action)
            if action["kind"] == "dpi" and action["op"] == "shift":
                self._point_shift(data, layout, action["dpi"])
            if action["kind"] == "layer-shift" and "shift" in {l.id for l in self.spec.layers}:
                shifted = self._binding_slot(layout, f"{key}@shift")
                if shifted is not None:   # OMM locks that row to G-shift (IL_0191-01e7)
                    data[shifted:shifted + 4] = record
        data[at:at + 4] = record

    def _point_shift(self, data: bytearray, layout: Layout, dpi: int) -> None:
        """DPI shift uses one of the profile's stages: the one with this DPI."""
        for slot in range(layout.dpi_count):
            at = layout.dpi + 2 + slot * layout.dpi_entry
            if int.from_bytes(data[at:at + 2], "little") == dpi:
                data[layout.dpi + 1] = slot
                return
        raise NotSupported(f"DPI shift to {dpi} needs a DPI stage of {dpi} in this profile")

    def _put_dpi(self, data: bytearray, layout: Layout, dpi: DpiConfig) -> None:
        enabled = [n for n, stage in enumerate(dpi.stages) if stage.enabled]
        if not enabled or len(dpi.stages) > layout.dpi_count:
            raise NotSupported(f"between 1 and {layout.dpi_count} physical DPI slots are stored")
        start = layout.dpi + 2
        for slot in range(layout.dpi_count):
            at = start + slot * layout.dpi_entry
            stage = dpi.stages[slot] if slot < len(dpi.stages) else None
            x = stage.x if stage and stage.enabled else 0
            entry = x.to_bytes(2, "little")
            if layout.dpi_entry >= 4:
                y = (stage.y if stage.y is not None else x) if x else 0
                entry += y.to_bytes(2, "little")
            if layout.dpi_entry >= 5:
                entry += bytes((data[at + 4],))
            data[at:at + layout.dpi_entry] = entry
        data[layout.dpi] = dpi.active if dpi.active in enabled else enabled[0]
        if data[layout.dpi + 1] not in enabled:
            data[layout.dpi + 1] = enabled[0]

    def _check_rate(self, hz: int, connection: int) -> None:
        """Intersect model limits, the device's connection bitmap and actual
        connection rates (x8061 functions 0/1; OMM populateFields IL_04f6-059e).
        """
        if hz not in self.spec.polling:
            raise NotSupported(f"{self.spec.name} does not offer {hz} Hz")
        if self._feature(EXTENDED_REPORT_RATE) is None:
            raise NotSupported("extended report-rate capabilities have not been read")
        index = {v: k for k, v in RATE_INDEX.items()}.get(hz)
        capabilities = self.state.rate_capabilities.get(connection, 0)
        actual = self.state.actual_rates or 0
        if index is None or not (capabilities & actual & (1 << index)):
            raise NotSupported(f"{hz} Hz is not supported by the device and current connection")

    def _put_polling(self, data: bytearray, layout: Layout, hz: int) -> None:
        if layout.rate is not None:
            periods = {v: k for k, v in RATE_PERIODS.items()}
            if hz not in periods:
                raise NotSupported(f"profile format {self.state.info.profile_format} stores "
                                   f"125-1000 Hz, not {hz} Hz")
            data[layout.rate] = periods[hz]
            return
        index = {v: k for k, v in RATE_INDEX.items()}.get(hz)
        if index is None:
            raise NotSupported(f"{hz} Hz is not a HID++ report rate")
        connection = 1 if self._has_setting("polling-wired") else int(self.channel.device != CORDED)
        self._check_rate(hz, connection)
        data[layout.rate_wireless if connection else layout.rate_wired] = index

    def _put_zone(self, data: bytearray, layout: Layout, n: int, zone_id: str,
                  state: ZoneState) -> None:
        slot = self._zone_slot.get(zone_id, len(layout.leds))
        if slot >= len(layout.leds):
            raise NotSupported(f"profile format {self.state.info.profile_format} has no "
                               f"lighting slot for {zone_id}")
        at = layout.leds[slot]
        if state.mode == "custom":
            record = self.raw_effects.get((n, zone_id))
            if record is None:
                raise NotSupported("there is no stored custom effect to keep")
            data[at:at + 11] = record
            return
        if state.mode == "wave" and not layout.rgb:
            raise NotSupported("colour wave is an 0x8071 cluster effect (profile formats 5+)")
        previous = bytes(data[at:at + 11])
        before = decode_effect(previous)
        mode_changed = before is None or before.mode != state.mode
        effect = {"breathing": EFFECT_BREATHING_WAVE, "cycle": EFFECT_CYCLE,
                  "wave": EFFECT_WAVE}.get(state.mode)
        whole_modes = self.spec.driver.get("whole_cluster_modes", ())
        targets = list(range(len(layout.leds))) if state.mode in whole_modes else [slot]
        quantum = None
        if (mode_changed or (before is not None and state.speed != before.speed)) and \
                effect is not None:
            # Writing period bytes needs the device's own effect information:
            # the capabilities say whether the slot holds a 16-bit period at
            # all, and effectPeriod is the grid those bytes must land on
            # (x8070 Table 7; x8071 getInfo). Without it the raw record stays.
            caps, increment = self._effect_capabilities(layout, effect, targets)
            if caps is None:
                raise NotSupported(f"{self.spec.name}: the {state.mode} effect's period "
                                   "capabilities have not been read (0x8070/0x8071 effect "
                                   "information absent); keep the stored effect and speed")
            if not caps & 0x0001 or not caps & CAP_PERIOD16:
                raise NotSupported(f"{self.spec.name}: the {state.mode} effect stores an "
                                   "8-bit speed, not a 16-bit period QindaMouse can produce")
            if not increment:
                raise NotSupported("the effect period increment is unavailable")
            quantum = increment
        if state.mode == "wave" and (mode_changed or state.direction != before.direction):
            caps, _ = self._effect_capabilities(layout, EFFECT_WAVE, targets)
            direction = DIRECTION_WAVES.get(state.direction or "right", 1)
            direction_bit = 0x0010 << direction if direction else 0
            if caps is None or not caps & 0x0001 or not caps & direction_bit:
                raise NotSupported("the wave direction is not advertised by every target cluster")
        record = patch_effect(previous, state, quantum)
        for target in targets:
            where = layout.leds[target]
            data[where:where + 11] = record
            if target < len(layout.leds_idle):
                idle_at = layout.leds_idle[target]
                old_idle = bytes(data[idle_at:idle_at + 11])
                if mode_changed or len(targets) > 1:
                    passive = idle_effect(record)
                else:
                    passive = bytearray(old_idle)
                    if before and state.color != before.color and record[0] in (EFFECT_FIXED, EFFECT_BREATHING_WAVE):
                        passive[1:4] = bytes(v // 2 for v in state.color)
                    if before and state.speed != before.speed:
                        for pos in {EFFECT_BREATHING_WAVE: (4, 5), EFFECT_CYCLE: (6, 7),
                                    EFFECT_WAVE: (7, 10)}.get(record[0], ()):
                            passive[pos] = record[pos]
                    if before and state.direction != before.direction and record[0] == EFFECT_WAVE:
                        passive[8] = record[8]
                data[idle_at:idle_at + 11] = passive
        if layout.flags is not None:
            if state.mode in whole_modes:
                data[layout.flags] = 3
            elif whole_modes or all(data[led] in SINGLE_CLUSTER_EFFECTS for led in layout.leds):
                data[layout.flags] = 0

    def _effect_capabilities(self, layout: Layout, effect: int,
                             targets: list[int]) -> tuple[int | None, int]:
        """Intersect capabilities of every edited zone/cluster. An effect on
        another zone is not evidence for this one (x8070/x8071 effect info).
        A shared record must land on each target's period grid.
        """
        feature = RGB_EFFECTS if layout.rgb else COLOR_LED_EFFECTS
        entries = self.state.effect_info.get(feature, {})
        caps, increment = 0xFFFF, 1
        for target in targets:
            if (target, effect) not in entries:
                return None, 0
            target_caps, target_period = entries[target, effect]
            caps &= target_caps
            if not target_period:
                return caps, 0
            increment = lcm(increment, target_period)
        return caps, increment

    def _plan_direct(self, changes) -> list[WriteStep]:
        steps = []
        for c in changes:
            if c.kind == "dpi":
                self._check_sensor_dpi(c.new)
                stages = [s for s in c.new.stages if s.enabled]
                if len(stages) != 1:
                    raise NotSupported(f"{self.spec.name} without onboard profiles holds one "
                                       "DPI value")
                steps.append(self._step(3, b"\x00" + stages[0].x.to_bytes(2, "big") + b"\x00",
                                        f"DPI {stages[0].x}", ADJUSTABLE_DPI))
            elif c.kind == "polling" and self._feature(EXTENDED_REPORT_RATE) is not None:
                index = {v: k for k, v in RATE_INDEX.items()}.get(c.new)
                if index is None:
                    raise NotSupported(f"{c.new} Hz is not a HID++ report rate")
                self._check_rate(c.new, int(self.channel.device != CORDED))
                steps.append(self._step(3, bytes((index,)), f"report rate {c.new} Hz",
                                        EXTENDED_REPORT_RATE))
            elif c.kind == "polling":
                steps.append(self._step(2, bytes((1000 // c.new,)), f"report rate {c.new} Hz",
                                        REPORT_RATE))
            else:
                raise NotSupported(f"{self.spec.name} without onboard profiles cannot change "
                                   f"{c.kind}")
        return steps

    # Writing ------------------------------------------------------------------------
    def _send(self, step: WriteStep) -> None:
        if step.op != "output":
            super()._send(step)
            return
        if step.data[2] in {self.state.features.get(f) for f in NEVER_SENT} - {None}:
            raise NotSupported("refusing a HID++ firmware-update request")
        self.channel.exchange(step.data, resend_on_timeout=False)

    def write(self, old, new, progress=None):
        steps, slots, directory = self._build(old, new)
        self.execute(steps, progress)
        if slots is not None:
            self.state.slots, self.state.directory = slots, directory
            for step in steps:
                if step.op == "output" and step.data[2] == self.state.features.get(
                        ONBOARD_PROFILES) and step.data[3] >> 4 == OP_SET_MODE:
                    self.state.mode = step.data[4]
            for c in diff(old, new):
                if c.kind == "button" and c.new.get("kind") != "default":
                    self.unknown.pop((c.profile, c.key), None)
                if c.kind == "zone" and c.new.mode != "custom":
                    self.raw_effects.pop((c.profile, c.key), None)
        return steps

    # Backups and status --------------------------------------------------------------
    # Host mode (the input service) ------------------------------------------------------
    def software_steps(self, enable: bool) -> list[WriteStep]:
        """What G HUB sends when on-board memory mode is switched off and on again:
        0x8100 setOnboardMode (2 host, 1 on-board) and the mouse button spy 0x8110,
        fn 1 startSpy in host mode and fn 2 stopSpy in on-board mode
        (lghub_agent feature_8110_button_spy 0x1421ad8c0 / 0x1421a7c50). G HUB then
        also sends fn 4 setRemapping with its own per-assignment table; that table is
        the input service's to choose, so it is not part of these steps."""
        if self._feature(ONBOARD_PROFILES) is None:
            raise NotSupported(f"{self.spec.name} has no on-board/host mode switch")
        steps = []
        if enable:
            steps.append(self._step(OP_SET_MODE, bytes((MODE_HOST,)), "host mode"))
            if self._feature(BUTTON_SPY) is not None:
                steps.append(self._step(1, b"", "start the button spy", BUTTON_SPY))
        else:
            if self._feature(BUTTON_SPY) is not None:
                steps.append(self._step(2, b"", "stop the button spy", BUTTON_SPY))
            steps.append(self._step(OP_SET_MODE, bytes((MODE_ONBOARD,)), "on-board mode"))
        return steps

    def parse_input(self, report: bytes) -> dict[str, bool] | None:
        """A 0x8110 button-spy event (software id 0): status = p0 << 8 | p1, bit k is
        button k + 1 (OMM 0x18018b38f; G HUB event decoder 0x141e45238), and button n
        is the profile's button record n - 1 (OMM "Identify Button", 0x1f8cc)."""
        index = self._feature(BUTTON_SPY)
        if index is None or len(report) < 6 or report[0] not in REPORT_LENGTH:
            return None
        if report[1] != self.channel.device or report[2] != index or report[3] & 0x0F:
            return None
        status = report[4] << 8 | report[5]
        return {b.id: bool(status >> self._index[b.id] & 1) for b in self.spec.buttons
                if self._index[b.id] < 16 and
                b.id not in self.spec.driver.get("unverified_buttons", ())}

    def factory_config(self) -> MouseConfig:
        if self.spec.driver.get("factory_defaults_pending"):
            raise NotSupported("the model's static factory defaults are unverified; "
                               "the separate Restore factory profiles operation uses ROM bytes")
        return super().factory_config()

    # Operations -----------------------------------------------------------------------
    def _on_receiver(self) -> bool:
        pid = getattr(self.node, "pid", None)
        receivers = [u for u in self.spec.usb if u.receiver]
        return any(u.pid == pid for u in receivers) if pid is not None else bool(receivers)

    def operations(self) -> list[Operation]:
        ops = []
        if self._on_receiver() and self.spec.driver.get("pairing_protocol") == "LS1":
            ops += [Operation("pair", "Pair a mouse with this receiver",
                              "Opens the receiver for 25 seconds. Switch the mouse off and "
                              "on again (G HUB's pairing action for this model) to pair it.",
                              "The receiver accepts a new mouse for 25 seconds.", "link"),
                    Operation("unpair", "Unpair this mouse",
                              "Removes this mouse from the receiver. Pair it again to use it "
                              "wirelessly.", "The mouse will no longer connect through this "
                              "receiver until it is paired again.", "unlink")]
        if self._feature(SURFACE_TUNING) is not None or (
                not self.state.features and (self.spec.driver or {}).get("surface_tuning")):
            ops.append(Operation("surface-tuning", "Tune the sensor to this surface",
                                 "Calibrates the sensor while you move the mouse in wide, "
                                 "steady strokes over your mouse pad, then stores the result "
                                 "in the mouse (G HUB and LGS surface tuning).",
                                 "Keep moving the mouse over the surface until tuning "
                                 "finishes.", "crosshair"))
        if self.state.info is None or self.state.info.profile_count_oob:
            ops.append(Operation("restore-profiles", "Restore factory profiles",
                                 "Copies the mouse's factory (ROM) profiles back over its "
                                 "on-board profiles, as Onboard Memory Manager's Restore does.",
                                 "Every on-board profile is replaced by its factory version.",
                                 "rotate-ccw"))
        return ops

    def run_operation(self, op_id: str, progress=None) -> str:
        if op_id not in {op.id for op in self.operations()}:
            raise NotSupported(f"{self.spec.name} has no operation {op_id!r}")
        self.gate.check(self.spec)
        if op_id == "pair":
            return self._pair(progress)
        if op_id == "surface-tuning":
            return self._tune_surface(progress)
        if op_id == "unpair":
            reply_channel = Channel(self.transport, CORDED, self.report_ids, timeout_ms=5000,
                                    retries=0)
            reply_channel.exchange(pairing_request(PAIR_UNPAIR, self.channel.device),
                                   resend_on_timeout=False)
            return f"{self.spec.name} unpaired from device slot {self.channel.device}"
        info = self.state.info
        if info is None:
            raise NotSupported(f"{self.spec.name}: read the mouse first")
        for n in range(1, info.profile_count_oob + 1):      # reads only
            if ROM_SECTOR + n not in self.rom_sectors:
                self.rom_sectors[ROM_SECTOR + n] = self._read_sector(ROM_SECTOR + n,
                                                                     info.sector_size)
        steps = self.operation_steps(op_id)
        self.execute(steps, progress)
        written = sum(1 for step in steps if step.data[3] >> 4 == OP_WRITE_START) - 1
        return f"Factory profiles restored ({written} profiles and the directory)"

    def operation_steps(self, op_id: str) -> list[WriteStep]:
        """Restore user sector s from ROM0x0100+s, or ROM0x0101 when s exceeds
        the OOB count; retain target s and each entry's enabled state, enabling
        the first entry only when none is enabled (OMM HIDProfile.LoadOOBProfile
        0x1c9b4 preserves the entry; ProfileDirectory.Write 0x1f538 IL_0062-0073)."""
        if op_id != "restore-profiles":
            raise NotSupported(f"{self.family}: operation {op_id!r} waits for the mouse")
        info = self.state.info
        if info is None or not self.rom_sectors:
            raise NotSupported(f"{self.spec.name}: read the mouse first")
        steps: list[WriteStep] = []
        slots = []
        for n, slot in enumerate(self.state.slots):
            target = slot.sector
            if not 1 <= target < min(ROM_SECTOR, info.sector_count):
                raise NotSupported("factory restoration of a ROM-backed directory entry "
                                   "has no verified target mapping")
            source = ROM_SECTOR + (target if target <= info.profile_count_oob else 1)
            rom = self.rom_sectors.get(source)
            if rom is None:
                raise NotSupported(f"profile {n + 1} has no factory copy at 0x{source:04x}")
            data = seal(rom)
            steps += self._write_sector(target, data, f"factory profile {n + 1}")
            slots.append(replace(slot, data=data))
        if slots and not any(s.enabled for s in slots):
            slots[0] = replace(slots[0], enabled=True)
        steps += self._write_sector(DIRECTORY, build_directory(slots, info.sector_size),
                                    "profile directory")
        return steps

    def _tune_surface(self, progress) -> str:
        """0x2240 as G HUB runs it: enter tuning (fn 2), shutter calibration (fn 3) until
        event 0 (status, shutter), squal calibration (fn 4) until event 1 (status, a, b),
        exit (fn 6), then store the result with fn 1 [shutter, a, b, 0x01]
        (feature_2240_surface_tuning 0x1421af420, onShutterCalibrationDone 0x1421af9d0,
        onSqualCalibrationDone 0x1421afd80, event decoder 0x141dfb2f0)."""
        index = self._feature(SURFACE_TUNING)
        if index is None:
            raise NotSupported(f"{self.spec.name} has no HID++ feature 0x2240")
        results = []
        try:
            self._call(SURFACE_TUNING, ST_ENTER, resend_on_timeout=False)
            for step, (function, event, label) in enumerate(
                    ((ST_SHUTTER, 0, "shutter"), (ST_SQUAL, 1, "surface quality"))):
                self._call(SURFACE_TUNING, function, resend_on_timeout=False)
                payload = self._wait_event(index, event, progress, step, label)
                if payload is None:
                    self._call(SURFACE_TUNING, ST_STOP, resend_on_timeout=False)
                    return f"Surface tuning timed out during the {label} calibration"
                if payload[0] != 0:
                    return f"Surface tuning failed during the {label} calibration " \
                           f"(status {payload[0]})"
                results += list(payload[1:2] if event == 0 else payload[1:3])
        finally:
            self._call(SURFACE_TUNING, ST_EXIT, resend_on_timeout=False)
        self._call(SURFACE_TUNING, ST_SET_PARAMS, bytes(results) + b"\x01",
                   resend_on_timeout=False)
        return "Surface tuning stored in the mouse"

    def _wait_event(self, index: int, event: int, progress, step: int, label: str):
        """The payload of 0x2240 event ``event`` (function nibble, software id 0)."""
        deadline = time.monotonic() + TUNING_TIMEOUT_S
        while (left := deadline - time.monotonic()) > 0:
            if progress:
                progress(step, 2, f"Move the mouse over the surface ({label})")
            report = self.transport.read(64, int(min(left, 1.0) * 1000))
            if report and report[0] in REPORT_LENGTH and report[1] == self.channel.device \
                    and report[2] == index and report[3] == event << 4:
                return bytes(report[4:])
        return None

    def _pair(self, progress) -> str:
        """Open the lock (``10 FF 80 B2 01 00 19``), wait for the lock-change
        notification 0x4A (closed, error code), close the lock on a timeout."""
        receiver = Channel(self.transport, CORDED, self.report_ids, timeout_ms=2000, retries=0)
        receiver.exchange(pairing_request(PAIR_OPEN, 0, PAIR_TIMEOUT_S), resend_on_timeout=False)
        deadline = time.monotonic() + PAIR_TIMEOUT_S + 5
        paired = None
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                receiver.exchange(pairing_request(PAIR_CLOSE), resend_on_timeout=False)
                return "Pairing timed out; the receiver lock is closed again"
            if progress:
                progress(int(PAIR_TIMEOUT_S - min(left, PAIR_TIMEOUT_S)), PAIR_TIMEOUT_S,
                         "Switch the mouse off and on to pair it")
            report = self.transport.read(64, int(min(left, 1.0) * 1000))
            if not report or report[0] != SHORT:
                continue
            if report[2] == NOTIFY_CONNECT:
                paired = (report[1], report[6] << 8 | report[5])
            elif report[1] == CORDED and report[2] == NOTIFY_LOCK and not report[3] & 0x01:
                error = report[4]
                if error:
                    return f"Pairing failed: {PAIR_ERRORS.get(error, f'error {error}')}"
                if paired:
                    return f"Paired a device (wireless PID {paired[1]:04x}) in slot {paired[0]}"
                return "Pairing finished"

    def backup(self) -> dict | None:
        if self.state.info is None:
            return None
        return {"family": self.family, "profile_format": self.state.info.profile_format,
                "directory": self.state.directory.hex(),
                "sectors": {f"{s.sector:04x}": s.data.hex() for s in self.state.slots}}

    def restore(self, image: dict) -> None:
        if image.get("family") != self.family or self.state.info is None:
            raise NotSupported("not a Logitech onboard-profile backup")
        self.gate.check(self.spec)
        steps = []
        for sector, data in sorted(image["sectors"].items()):
            if int(sector, 16) < ROM_SECTOR:
                steps += self._write_sector(int(sector, 16), bytes.fromhex(data),
                                            f"restore 0x{sector}")
        directory = bytes.fromhex(image["directory"])
        if sealed(directory):
            steps += self._write_sector(DIRECTORY, directory, "restore the profile directory")
        self.execute(steps)

    def _battery_table(self):
        """The model's own voltage curve for the connected variant, else the 240 mAh one."""
        curves = (self.spec.driver or {}).get("battery_mv") or {}
        for pid in self.model_pids:
            if f"{pid:04x}" in curves:
                return curves[f"{pid:04x}"]
        return SOC_TABLE

    def status(self) -> dict:
        out: dict = {}
        try:
            if self._feature(BATTERY_UNIFIED) is not None:
                p = self._call(BATTERY_UNIFIED, 1)
                out["battery"], out["charging"] = p[0], p[2] in (1, 2, 5)
            elif self._feature(BATTERY_LEVEL) is not None:
                p = self._call(BATTERY_LEVEL, 0)
                out["battery"], out["charging"] = (p[0] or None), p[2] in (1, 2, 4)
            elif self._feature(BATTERY_VOLTAGE) is not None:
                p = self._call(BATTERY_VOLTAGE, 0)
                out["battery_mv"] = p[0] << 8 | p[1]
                if not self.spec.driver.get("unverified_battery_curve"):
                    out["battery"] = voltage_percent(out["battery_mv"], self._battery_table())
                out["charging"] = bool(p[2] & 0x80) and (p[2] & 0x07) == 0
            if self.state.info is not None:
                current = int.from_bytes(self._call(ONBOARD_PROFILES, OP_GET_PROFILE)[:2], "big")
                out["active_profile"] = next((n for n, s in enumerate(self.state.slots)
                                              if s.sector == current), None)
                out["dpi_stage"] = self._call(ONBOARD_PROFILES, OP_GET_DPI_INDEX)[0]
        except (DriverError, TransportError):
            pass
        return out


# --- profile directory (logi_nethidppio.dll 0x1800d9ed0) ------------------------------

def parse_directory(sector: bytes) -> list[tuple[int, bool, bytes]]:
    """(sector, enabled, raw entry) per 4-byte entry up to the 0xFFFF end mark."""
    out = []
    for at in range(0, len(sector) - 5, 4):
        number = sector[at] << 8 | sector[at + 1]
        if number == 0xFFFF:
            break
        out.append((number, bool(sector[at + 2] & 0x01), bytes(sector[at:at + 4])))
    return out


def build_directory(slots: list[Slot], size: int) -> bytes:
    """Entries [sector, enabled, reserved], 0xFFFF, 0xFF fill, CRC."""
    if not any(s.enabled for s in slots):
        raise NotSupported("the profile directory needs at least one enabled profile")
    data = bytearray(b"\xff" * size)
    for n, slot in enumerate(slots):
        entry = bytearray(slot.entry.ljust(4, b"\x00"))
        entry[0:2] = slot.sector.to_bytes(2, "big")
        entry[2] = (entry[2] & 0xFE) | int(slot.enabled)
        data[4 * n:4 * n + 4] = entry
    data[4 * len(slots):4 * len(slots) + 2] = b"\xff\xff"
    return seal(bytes(data))


# --- receivers ---------------------------------------------------------------------

@dataclass(frozen=True)
class Identity:
    index: int                       # device index behind the receiver, 1..6
    wpid: int | None = None          # wireless PID from the pairing register
    pids: tuple[int, ...] = ()       # 0x0003 model id: one PID per transport
    name: str = ""                   # 0x0005 device name


def paired_devices(transport, report_ids=(SHORT, LONG)) -> list[Identity]:
    """Devices paired to the receiver behind ``transport``.

    The pairing register (HID++ 1.0 register 0xB5, sub-address 0x20 + slot)
    holds each slot's wireless PID even while the mouse sleeps. A receiver
    without it (error 2, invalid address) is asked per device index instead.
    """
    channel = Channel(transport, CORDED, report_ids, timeout_ms=300, retries=0)
    found = []
    for slot in range(6):
        try:
            p = channel.read_register(0xB5, bytes((0x20 + slot,)))
        except HidppError as exc:
            if slot == 0 and (exc.code == 0 or (exc.version == 10 and exc.code == 2)):
                break                          # no pairing register: ask each device index
            continue                           # empty slot
        wpid = p[3] << 8 | p[4]
        if wpid not in (0, 0xFFFF):
            found.append(Identity(slot + 1, wpid))
    else:
        return found
    return [identity for index in range(1, 7)
            if (identity := ask_identity(transport, index, report_ids)) is not None]


def ask_identity(transport, index: int, report_ids=(SHORT, LONG)) -> Identity | None:
    """Ask device ``index`` itself (it must be awake): 0x0003 model id, 0x0005 name."""
    channel = Channel(transport, index, report_ids, timeout_ms=300, retries=0)
    try:
        if channel.call(0, 1, PING)[0] < 2:
            return None
        pids: tuple[int, ...] = ()
        firmware = channel.call(0, 0, FIRMWARE.to_bytes(2, "big"))[0]
        if firmware:
            p = channel.call(firmware, 0)
            pids = tuple(pid for pid in (p[7 + 2 * n] << 8 | p[8 + 2 * n] for n in range(3))
                         if pid)
        name = ""
        feature = channel.call(0, 0, NAME.to_bytes(2, "big"))[0]
        if feature:
            length = channel.call(feature, 0)[0]
            raw = b""
            while len(raw) < length:
                raw += channel.call(feature, 1, bytes((len(raw),)))[:length - len(raw)]
            name = raw.decode("utf-8", "replace").rstrip("\x00")
        return Identity(index, None, pids, name)
    except (HidppError, TransportError):
        return None


def identify(spec, identity: Identity) -> bool:
    """Whether ``identity`` is the model ``spec`` describes (``driver.wpid`` or
    ``driver.names``)."""
    driver = spec.driver or {}
    wpids = {int(w, 16) if isinstance(w, str) else int(w) for w in driver.get("wpid", ())}
    if identity.wpid is not None and identity.wpid in wpids:
        return True
    if wpids & set(identity.pids):
        return True
    names = {n.casefold() for n in driver.get("names", ())}
    return bool(identity.name) and identity.name.strip().casefold() in names
