"""Areson (Compx) driver: UtechSmart Venus Pro, 25a7:fa07 receiver and 25a7:fa08 cable.

The protocol is the Areson part of PROTOCOL.md. Every packet is built by the
hardware-proven ``venus_protocol`` builders and sequenced the way
``venus_session`` sends it: each write group starts with READY (03), every
request waits for its 09 acknowledgement, and the firmware gets 50 ms to
settle after each one. ``plan`` therefore emits every report followed by a
50 ms delay, and ``execute`` checks each acknowledgement before going on.
EEPROM writes persist as soon as they are acknowledged; there is no commit.

Unknown firmware records. A button record (with its event definition, for
type 05) that the builders would not reproduce byte for byte reads as
``{"kind": "default"}``; its raw bytes are kept in ``self.unknown[button_id]``
(profile 1; ``self.stash[profile]`` for every profile) as ``(record,
definition_block)``. ``plan`` writes only buttons whose action changed, so an
untouched unknown record is never rewritten. When a ``default`` action must
be written for such a button, the stashed bytes are written back rather than
the factory default, and a successful ``write`` drops the stash of every
button it rebound.

Variants (docs/protocols/areson-oem.md). Specs without spec-level ``driver``
data get exactly the Venus Pro behaviour (the Redragon M913 runs the same
tool and firmware). The vendor's later "high-end" OemDrv build (Fantech Aria
XD7) keeps the framing, records and macros but changes a few things, each
switched on by spec ``driver`` data or spec contents:

- ``identify: {cid, mid}``: the startup challenge has length 8 and the
  answer carries the model's CID/MID (data bytes 4-5) instead of a checked
  transform; a mouse reporting other ids is refused.
- ``config_end``: how much of the settings block the vendor reads (the
  high-end map adds LOD, debounce, motion-sync and sleep records up to 0xb8).
- ``dpi_step``: DPI records hold ``dpi / step - 1`` as 10-bit X and Y values,
  high bits in the record's flag byte (X bits 2-3, Y bits 6-7), instead of a
  per-sensor table; stage colours at 0x2c are read and written. It also sizes
  the DPI-lock record ``[0a, dpi / step - 1, 00]``.
- ``active_stage``: the current-stage record at 0x0004 is written when the
  active stage changes.
- ``battery: percent``: status command 04 answers percent and a charging flag.
- ``dpi_led: {zone, brightness}``: the DPI indicator's effect record at 0x4c
  ``[mode, ~, brightness, ~, speed, ~]`` is the lighting zone ``zone``; its
  brightness levels 1-10 are stored through the ``brightness`` table.
- spec ``settings`` with ``driver.address``: two-byte ``[value, 0x55 - value]``
  records in the settings block, one per profile.
- ``profiles`` > 1: the mouse keeps that many configurations and shows the
  active one at the EEPROM addresses. Command 0e answers the active profile
  (data byte 0), 10 ``[00 00 00 01 n]`` makes profile n active. Reading or
  writing another profile switches to it and back, as the vendor's profile
  list does. Each profile has its own 16 macro slots, so a spec with N
  profiles has 16 * N macro slots; slot 16p + s is profile p's slot s.
- a spec whose actions include ``chord``, ``profile`` or the ``dpi`` op
  ``lock`` gets the vendor's key-combination (up to three keys), profile
  switch (09) and DPI-lock (0a) records. The Venus Pro spec lists none of
  them: no hardware capture covers those writes.
"""
from __future__ import annotations

import dataclasses
import secrets
import time

import venus_protocol as vp

from .. import actions as act
from ..diff import diff
from ..driver import Driver, DriverError, NotSupported, WriteStep, register
from ..model import (DpiConfig, DpiStage, Macro, MacroEvent, MouseConfig, ProfileConfig,
                     ZoneState)
from ..transport import TransportError

SETTLE_MS = round(vp.REPORT_SETTLE_SECONDS * 1000)
READY = vp.build_simple(vp.CMD_READY)
CONFIG_END = 0x00A0        # page 0 block read by the vendor app and venus_session
DEFINITIONS = 0x0100       # 16 event-definition blocks of 0x20 bytes, to 0x02ff
IMAGE_END = 0x1B00         # everything the vendor application uses (backups)
STAGE_SLOTS = 5            # DPI records the vendor UI exposes (Cfg.ini DM=5)
MACRO_SLOTS = 16           # macro slots of one profile (0x0300 + 0x180 * slot)
CMD_GET_PROFILE = 0x0E     # high-end build 0x451330: answer data[0] = active profile
CMD_SET_PROFILE = 0x10     # high-end build 0x4514d0: [00 00 00 01 n]
DPI_LED = 0x004C           # high-end apply 0x411640, LED flag 4: six bytes
TYPE_PROFILE_SWITCH = 0x09
TYPE_DPI_LOCK = 0x0A

MOUSE_MASKS = {"left": 0x01, "right": 0x02, "middle": 0x04, "back": 0x08, "forward": 0x10}
DPI_FUNCTIONS = {"cycle": 1, "up": 2, "down": 3}
REPEATS = {"once": vp.MACRO_REPEAT_ONCE, "hold": vp.MACRO_REPEAT_HOLD,
           "toggle": vp.MACRO_REPEAT_TOGGLE}
LIGHT_MODES = {"off": vp.RGB_MODE_OFF, "steady": vp.RGB_MODE_STEADY,
               "breathing": vp.RGB_MODE_BREATHING, "neon": vp.RGB_MODE_NEON}
# The DPI indicator's effect codes (high-end build: combo items 0x4384c3..0x438595,
# OFF / Steady / Breathing = tc_led_mode7 / 1 / 2).
DPI_LED_MODES = {"off": 0, "steady": 1, "breathing": 2}
# Stored macros use the vendor's modifier codes; QindaMouse macro events carry
# HID usages, so a modifier is its E0..E7 usage. Right GUI collapses to 08,
# as in the vendor converter (StMacro_To_HdMacro).
MACRO_MODIFIERS = {0x01: 0xE0, 0x02: 0xE1, 0x04: 0xE2, 0x08: 0xE3, 0x10: 0xE4,
                   0x20: 0xE5, 0x40: 0xE6}
MODIFIER_CODES = {usage: code for code, usage in MACRO_MODIFIERS.items()} | {0xE7: 0x08}
# Key-combination modifiers, one event each in this order (key-data converter:
# Venus Pro 0x40a970, high-end 0x410de0); right-hand modifiers have no event.
COMBO_MODIFIERS = (0x01, 0x02, 0x04, 0x08)


def _group(reports: list[tuple[bytes, str]]) -> list[WriteStep]:
    """READY, then each report; every request is followed by the settle delay."""
    steps = []
    for report, label in [(READY, "ready"), *reports]:
        steps += [WriteStep("feature", report, label), WriteStep("delay", ms=SETTLE_MS)]
    return steps


def _apply(memory: bytearray, report: bytes) -> None:
    """What an acknowledged 07 write does to the EEPROM."""
    address, length = report[3] << 8 | report[4], report[5]
    memory[address:address + length] = report[6:6 + length]


def _writes(address: int, data: bytes, size: int = vp.MAX_DATA_LEN) -> list[bytes]:
    return [vp.build_memory_write(address + start, data[start:start + size])
            for start in range(0, len(data), size)]


def _record(*values: int) -> bytes:
    """Values followed by their 0x55 inner checksum (DPI, colour, count records)."""
    return bytes(values) + bytes((vp.calc_checksum(values),))


def _pair_value(record: bytes) -> int | None:
    """The value of a two-byte ``[value, 0x55 - value]`` record, None if it does not check."""
    return record[0] if len(record) == 2 and (record[0] + record[1]) & 0xFF == 0x55 else None


def _hex(value, default: int) -> int:
    if value is None:
        return default
    return int(value, 16) if isinstance(value, str) else int(value)


def _brightness(raw: int) -> int:          # as venus_session.parse_areson_config
    return 100 if raw == 0xFF else 0 if raw <= 1 else min(100, round(raw / 3))


def _speed_percent(raw: int) -> int:       # 1 fastest .. 5 slowest -> 100..0 %
    return (vp.RGB_EFFECT_SPEED_MAX - max(1, min(5, raw))) * 25


def _speed_raw(percent: int) -> int:
    return max(vp.RGB_EFFECT_SPEED_MIN,
               min(vp.RGB_EFFECT_SPEED_MAX, vp.RGB_EFFECT_SPEED_MAX - round(percent / 25)))


def _image_data(image: dict, family: str, length: int) -> bytes:
    if image.get("family") != family or image.get("start", 0) != 0:
        raise DriverError(f"not a {family} backup image")
    data = image.get("data", "")
    data = bytes.fromhex(data) if isinstance(data, str) else bytes(data)
    if len(data) != length:
        raise DriverError(f"backup image holds {len(data)} bytes, expected {length}")
    return data


def identify_request(challenge: bytes) -> bytes:
    """The high-end build's startup challenge: length 8, four random bytes, zeros."""
    return vp.build_report(vp.CMD_CHALLENGE, bytes((0, 0, 0, 8)) + challenge + bytes(6))


def get_profile_request() -> bytes:
    """High-end build GetCurProfile (0x451330 -> 0x4513a0): command 0e, no data."""
    return vp.build_simple(CMD_GET_PROFILE)


def set_profile_request(profile: int) -> bytes:
    """High-end build SetCurProfile (0x4514d0): ``08 10 00 00 00 01 n``."""
    if not 0 <= profile <= 0xFF:
        raise DriverError("profile index out of range")
    return vp.build_report(CMD_SET_PROFILE, bytes((0, 0, 0, 1, profile)) + bytes(9))


def combo_block(mods: int, usages) -> bytes:
    """A key-combination definition block, as the vendor's key-data converter
    builds it (Venus Pro 0x40a970, high-end 0x410de0): modifier downs (Ctrl,
    Shift, Alt, Win), the key downs in order, modifier ups in the same order,
    the key ups in reverse order; ``[count, events..., checksum]``."""
    if mods & ~0x0F:
        raise DriverError("key combinations take left Ctrl, Shift, Alt and Win only")
    bits = [bit for bit in COMBO_MODIFIERS if mods & bit]
    keys = [u for u in usages if u]
    if not keys or any(not 0 < u <= 0xFF for u in keys):
        raise DriverError("a key combination needs one to three key usages")
    events = ([(0x80, b, 0) for b in bits] + [(0x81, k, 0) for k in keys]
              + [(0x40, b, 0) for b in bits] + [(0x41, k, 0) for k in reversed(keys)])
    body = bytes((len(events),)) + bytes(v for event in events for v in event)
    return body + bytes((vp.calc_checksum(body),))


def decode_macro(raw: bytes) -> Macro | None:
    """A slot image (header, events, terminator) as a Macro; None if empty."""
    count = raw[0x1F]
    if not 1 <= count <= vp.MACRO_MAX_EVENTS:
        return None
    name, length = "", raw[0]
    if 0 < length <= 30 and length % 2 == 0:
        try:
            name = raw[1:1 + length].decode("utf-16-le")
        except UnicodeDecodeError:
            pass
    events = []
    for index in range(count):         # same event rules as MacroDraft.load_slot_image
        status, code, _, high, low = raw[0x20 + 5 * index:0x25 + 5 * index]
        down, kind, delay = bool(status & 0x80), status & 0x3F, high << 8 | low
        if status & 0xC0 not in (0x80, 0x40):
            break
        if kind == 0x01:
            events.append(MacroEvent("key", code, down, delay))
        elif kind == 0x00 and code in MACRO_MODIFIERS:
            events.append(MacroEvent("key", MACRO_MODIFIERS[code], down, delay))
        elif kind == 0x04:
            events.append(MacroEvent("mouse", code, down, delay))
        else:
            break
    return Macro(name, events)


@register
class AresonDriver(Driver):
    family = "areson"
    features = frozenset({"battery"})
    # Every captured Venus Pro uses the PMW3335 table, the vendor's fallback.
    # PMW3325/3330 builds are told apart by bcdDevice, which HidNode lacks.
    sensor = vp.SENSOR_3335
    timeout_ms = 500

    def __init__(self, spec, transport, gate=None, node=None):
        super().__init__(spec, transport, gate, node)
        self.stash: dict[int, dict[str, tuple[bytes, bytes]]] = {0: {}}
        self._index = {b.id: int(b.driver["index"]) for b in spec.buttons}
        self._stage_record = b""
        self._stage_records: dict[int, bytes] = {}
        self._led_records: dict[int, bytes] = {}      # DPI indicator records as read
        data = spec.driver                       # variants, see the module docstring
        self._identify = data.get("identify")
        self._config_end = _hex(data.get("config_end"), CONFIG_END)
        self._dpi_step = int(data.get("dpi_step", 0))
        self._active_stage = bool(data.get("active_stage"))
        self._battery_percent = data.get("battery") == "percent"
        self._slots = spec.dpi.stages if spec.dpi else STAGE_SLOTS
        led = data.get("dpi_led") or {}
        self._led_zone = led.get("zone")
        self._led_levels = tuple(int(v) for v in led.get("brightness", ()))
        self._settings = [(s, _hex(s.driver["address"], 0)) for s in spec.settings
                          if "address" in s.driver]
        self._profiles = max(1, spec.profiles)

    @property
    def unknown(self) -> dict[str, tuple[bytes, bytes]]:
        """Profile 1's unknown records (the only profile of a one-profile model)."""
        return self.stash.setdefault(0, {})

    # Transport ---------------------------------------------------------------
    def _exchange(self, report: bytes) -> bytes:
        """Send one 08 request and return its matching 09 response."""
        t = self.transport
        t.drain()
        t.send_feature(report)
        command, address = report[1], report[3:5]
        deadline = time.monotonic() + self.timeout_ms / 1000
        note = ""
        while (left := deadline - time.monotonic()) > 0:
            response = t.read(64, max(1, min(50, int(left * 1000))))[:vp.REPORT_LEN]
            if (len(response) < vp.REPORT_LEN or response[0] != vp.RESPONSE_REPORT_ID
                    or response[1] != command):
                continue
            if command in (vp.CMD_WRITE, vp.CMD_READ) and response[3:5] != address:
                continue
            if not vp.report_checksum_valid(response):
                note = " (a response had a bad checksum)"
                continue
            return response
        raise DriverError(f"{self.spec.name}: command 0x{command:02x} timed out{note}")

    def _read(self, address: int, length: int, page_aligned: bool = True) -> bytes:
        """EEPROM bytes, ten per request (page-aligned like venus_session's reads)."""
        data = bytearray()
        while len(data) < length:
            at = address + len(data)
            count = min(vp.MAX_DATA_LEN, length - len(data))
            if page_aligned:
                count = min(count, 0x100 - (at & 0xFF))
            response = self._exchange(vp.build_flash_read(at >> 8, at & 0xFF, count))
            if response[5] != count:
                raise DriverError(f"read at 0x{at:04x} returned {response[5]} bytes")
            data += response[6:6 + count]
        return bytes(data)

    def _start_session(self) -> None:
        """The vendor's non-destructive startup: ready, challenge, 0x0004, notify."""
        for attempt in range(3):
            try:
                ids = self._handshake()
                break
            except (DriverError, TransportError):
                if attempt == 2:
                    raise
                self.transport.sleep(500)          # venus_session: wait, reopen, retry
                self.transport.close()
                self.transport.sleep(100)
                self.transport.open()
        if self._identify and ids != (int(self._identify["cid"]), int(self._identify["mid"])):
            raise NotSupported(f"this mouse reports CID {ids[0]:02x}, MID {ids[1]:02x}, "
                               f"not the {self.spec.name}")

    def _handshake(self) -> tuple[int, int] | None:
        if self._exchange(READY)[6] != 1:
            raise DriverError(f"{self.spec.name} did not report ready")
        challenge = bytes(secrets.randbelow(100) + 1 for _ in range(4))
        ids = None
        if self._identify:                 # high-end build: length 8, CID/MID in the answer
            response = self._exchange(identify_request(challenge))
            ids = (response[10], response[11])
        else:
            response = self._exchange(vp.build_challenge(challenge))
            if response[5] != 4 or response[6:10] != vp.challenge_response(challenge):
                raise DriverError(f"{self.spec.name} rejected the startup challenge")
            self._stage_record = self._read(0x0004, 2)
        response = self._exchange(vp.build_notify_enable())
        if response[5] != 1 or response[6] != 1:
            raise DriverError(f"{self.spec.name} refused the driver notification")
        return ids

    def _battery(self) -> dict:
        response = self._exchange(vp.build_simple(vp.CMD_STATUS))
        if self._battery_percent:
            if response[6] > 100:
                raise DriverError(f"{self.spec.name}: invalid status response")
            return {"battery": response[6], "charging": bool(response[7])}
        if response[5] < 2 or response[6] > 10:
            raise DriverError(f"{self.spec.name}: invalid status response")
        return {"battery": response[6] * 10, "cable": bool(response[7])}

    def _current_profile(self) -> int:
        """Command 0e: the profile the mouse is using (0-based)."""
        profile = self._exchange(get_profile_request())[6]
        if profile >= self._profiles:
            raise DriverError(f"{self.spec.name} reports profile {profile + 1} of "
                              f"{self._profiles}")
        return profile

    def _switch(self, profile: int) -> None:
        self._exchange(set_profile_request(profile))
        self.transport.sleep(SETTLE_MS)

    # Reading -------------------------------------------------------------------
    def read(self) -> MouseConfig:
        self._start_session()
        self.stash = {0: {}}
        if self._profiles == 1:
            image = self._read_settings_image()
            profile, macros = self._decode_profile(0, image), self._read_macros(0)
            info = {}
            try:
                info.update(self._battery())
            except DriverError:
                pass
            return MouseConfig([profile], 0, macros, info)
        current = self._current_profile()
        images, macros = {}, {}
        switched = False
        try:
            for p in [current] + [q for q in range(self._profiles) if q != current]:
                if p != current:
                    switched = True
                    self._switch(p)
                images[p] = self._read_settings_image()
                macros.update(self._read_macros(p))
        finally:
            if switched:
                self._switch(current)
        info = {}
        try:
            info.update(self._battery())
        except DriverError:
            pass
        profiles = [self._decode_profile(p, images[p]) for p in range(self._profiles)]
        return MouseConfig(profiles, current, macros, info)

    def _read_settings_image(self) -> bytes:
        image = bytearray(b"\xff" * 0x300)
        image[0:self._config_end] = self._read(0, self._config_end)
        image[DEFINITIONS:0x300] = self._read(DEFINITIONS, 0x200)
        return bytes(image)

    def _decode_profile(self, profile: int, image: bytes) -> ProfileConfig:
        stage_record = image[0x04:0x06] if self._identify else self._stage_record
        self._stage_records[profile] = stage_record
        stash = self.stash.setdefault(profile, {})
        stash.clear()
        buttons = {}
        for b in self.spec.buttons:
            index = self._index[b.id]
            action = self._decode_button(image, index, profile)
            if action is None:
                stash[b.id] = (image[0x60 + 4 * index:0x64 + 4 * index],
                               image[DEFINITIONS + 0x20 * index:
                                     DEFINITIONS + 0x20 * (index + 1)])
                action = {"kind": "default"}
            buttons[b.id] = action
        lighting = {}
        for zone in self.spec.zones:
            if zone.id == self._led_zone:
                self._led_records[profile] = image[DPI_LED:DPI_LED + 6]
                lighting[zone.id] = self._decode_dpi_led(image[DPI_LED:DPI_LED + 6])
            else:
                lighting[zone.id] = self._decode_light(image)
        settings = {}
        for setting, address in self._settings:
            value = self._decode_setting(setting, image[address:address + 2])
            if value is not None:
                settings[setting.id] = value
        return ProfileConfig(buttons, self._decode_dpi(image, stage_record),
                             vp.POLLING_CODE_TO_RATE.get(image[0]), lighting, settings)

    @staticmethod
    def _decode_setting(setting, record: bytes):
        """A ``[value, 0x55 - value]`` setting record; None when it does not check or
        holds a value the setting cannot take (the record is then left alone)."""
        value = _pair_value(record)
        if value is None:
            return None
        if setting.type == "bool":
            return bool(value) if value in (0, 1) else None
        return value if setting.problem(value) is None else None

    def _decode_button(self, image: bytes, index: int, profile: int = 0) -> dict | None:
        kind, d1, d2 = image[0x60 + 4 * index:0x63 + 4 * index]
        candidate = None
        if kind == vp.BUTTON_TYPE_DISABLED:
            candidate = act.make("disabled")
        elif kind == vp.BUTTON_TYPE_MOUSE:
            button = next((n for n, m in MOUSE_MASKS.items() if m == d1), None)
            candidate = button and act.make("mouse", button=button)
        elif kind == vp.BUTTON_TYPE_DPI_LEGACY:
            op = next((n for n, f in DPI_FUNCTIONS.items() if f == d1), None)
            candidate = op and act.make("dpi", op=op)
        elif kind == vp.BUTTON_TYPE_SPECIAL:
            candidate = (act.make("double-click") if (d1, d2) == (50, 2) else
                         act.make("fire", interval_ms=d1, count=d2) if d1 else None)
        elif kind == vp.BUTTON_TYPE_KEYBOARD:
            start = DEFINITIONS + 0x20 * index
            candidate = self._decode_definition(image[start:start + 0x20])
        elif kind == vp.BUTTON_TYPE_MACRO and d1 <= 0x0F and d2:
            mode = {vp.MACRO_REPEAT_HOLD: "hold", vp.MACRO_REPEAT_TOGGLE: "toggle",
                    vp.MACRO_REPEAT_ONCE: "once"}.get(d2, "count")
            candidate = act.make("macro", slot=MACRO_SLOTS * profile + d1, mode=mode,
                                 count=1 if mode != "count" else d2)
        elif kind == vp.BUTTON_TYPE_POLL_RATE:
            candidate = act.make("polling-cycle")
        elif kind == vp.BUTTON_TYPE_RGB_TOGGLE:
            candidate = act.make("lighting-toggle")
        elif kind == TYPE_PROFILE_SWITCH and "profile" in self.spec.actions:
            candidate = act.make("profile", op="cycle")
        elif kind == TYPE_DPI_LOCK and self._dpi_step and self._offers_dpi_lock():
            candidate = act.make("dpi", op="lock", dpi=(d1 + 1) * self._dpi_step)
        if not candidate:
            return None
        # Accept a decode only if writing it back reproduces the EEPROM exactly.
        try:
            reports = self._binding_reports(index, candidate, profile)
        except DriverError:
            return None
        trial = bytearray(image)
        for report in reports:
            _apply(trial, report)
        return candidate if trial == image else None

    def _offers_dpi_lock(self) -> bool:
        return "dpi" in self.spec.actions and "lock" in self.spec.limit("dpi", "op").get(
            "choices", ())

    def _decode_definition(self, block: bytes) -> dict | None:
        count = block[0]
        if not 1 <= count <= 10:
            return None
        events = [block[1 + 3 * k:4 + 3 * k] for k in range(count)]
        usages = [e[1] | e[2] << 8 for e in events if e[0] == 0x82]
        if usages:
            return act.make("consumer", usage=usages[0])
        keys = [e[1] for e in events if e[0] == 0x81 and e[2] == 0]
        if not keys:
            return None
        mods = 0
        for e in events:
            if e[0] == 0x80:
                mods |= e[1]
        if len(keys) > 1 and "chord" in self.spec.actions and len(keys) <= 3:
            keys += [0] * (3 - len(keys))
            return act.make("chord", usage=keys[0], usage2=keys[1], usage3=keys[2], mods=mods)
        return act.make("key", usage=keys[0], mods=mods)

    def _decode_dpi(self, image: bytes, stage_record: bytes = b"") -> DpiConfig:
        slots = self._slots
        count = image[0x02] if 1 <= image[0x02] <= slots else slots
        if self._dpi_step:
            stages = [self._decode_stage(image, slot, slot < count) for slot in range(slots)]
        else:
            stages = [DpiStage(vp.value_to_dpi(image[0x0C + 4 * slot],
                                               image[0x0E + 4 * slot] & 1, self.sensor),
                               enabled=slot < count)
                      for slot in range(slots)]
        # 0x0004 [stage, 0x55 - stage]: read by the vendor at startup and seen to
        # follow the DPI button; the Venus Pro tool never writes it, the
        # high-end one does (``active_stage``).
        value, check = (stage_record + b"\0\0")[:2]
        active = value if (value + check) & 0xFF == 0x55 and value < count else 0
        return DpiConfig(stages, active)

    def _decode_stage(self, image: bytes, slot: int, enabled: bool) -> DpiStage:
        """A ``dpi_step`` record [x, y, flags, chk]: 10-bit X/Y, flag bit 4 doubles."""
        x, y, flags = image[0x0C + 4 * slot:0x0F + 4 * slot]
        unit = self._dpi_step * (2 if flags & 0x10 else 1)
        dpi_x = (x | (flags & 0x0C) << 6) + 1
        dpi_y = (y | (flags & 0xC0) << 2) + 1
        lo, hi = self.spec.dpi.min, self.spec.dpi.max
        dpi_x, dpi_y = (min(max(v * unit, lo), hi) for v in (dpi_x, dpi_y))
        color = image[0x2C + 4 * slot:0x2F + 4 * slot]
        valid = _record(*color) == image[0x2C + 4 * slot:0x30 + 4 * slot]
        return DpiStage(dpi_x, None if dpi_y == dpi_x else dpi_y,
                        tuple(color) if valid and self.spec.dpi.stage_colors else None,
                        enabled)

    def _stage_bytes(self, stage: DpiStage) -> bytes:
        """The ``dpi_step`` record a stage writes (no doubling flag up to 1024 steps)."""
        raws = []
        for dpi in (stage.x, stage.y or stage.x):
            raw, rest = divmod(dpi, self._dpi_step)
            if rest or not 1 <= raw <= 0x400:
                raise DriverError(f"{self.spec.name} stores DPI in steps of "
                                  f"{self._dpi_step} up to {0x400 * self._dpi_step}")
            raws.append(raw - 1)
        x, y = raws
        return _record(x & 0xFF, y & 0xFF, (x >> 8) << 2 | (y >> 8) << 6)

    @staticmethod
    def _decode_light(image: bytes) -> ZoneState:
        app = vp.rgb_mode_from_hardware(image[0x58])
        mode = next(name for name, value in LIGHT_MODES.items() if value == app)
        return ZoneState(mode, (image[0x54], image[0x55], image[0x56]),
                         _brightness(image[0x5A]), _speed_percent(image[0x5C]))

    def _decode_dpi_led(self, record: bytes) -> ZoneState:
        """The DPI indicator record [mode, ~, brightness, ~, speed, ~] (high-end read
        0x40fdc0: mode 0x4c, brightness table index of 0x4e, speed 0x50)."""
        mode = _pair_value(record[0:2])
        name = next((n for n, code in DPI_LED_MODES.items() if code == mode), "custom")
        bright, speed = _pair_value(record[2:4]), _pair_value(record[4:6])
        level = self._led_levels.index(bright) + 1 if bright in self._led_levels else None
        return ZoneState(name, brightness=50 if level is None else level * 10,
                         speed=50 if speed is None or not 1 <= speed <= 5 else _speed_percent(speed))

    def _read_macros(self, profile: int = 0) -> dict[int, Macro]:
        macros = {}
        for slot in range(MACRO_SLOTS):
            page, offset = vp.get_macro_slot_info(slot)
            address, raw, need = page << 8 | offset, bytearray(), vp.MACRO_HEADER_SIZE
            while len(raw) < need:         # the header first, then only the used part
                raw += self._read(address + len(raw), min(vp.MAX_DATA_LEN,
                                                          vp.MACRO_SLOT_SIZE - len(raw)),
                                  page_aligned=False)
                if need == vp.MACRO_HEADER_SIZE and len(raw) >= need \
                        and 1 <= raw[0x1F] <= vp.MACRO_MAX_EVENTS:
                    need = vp.MACRO_HEADER_SIZE + 5 * raw[0x1F] + vp.MACRO_TERMINATOR_SIZE
            macro = decode_macro(bytes(raw))
            if macro is not None:
                macros[MACRO_SLOTS * profile + slot] = macro
        return macros

    # Planning --------------------------------------------------------------------
    def _binding_reports(self, index: int, action: dict, profile: int = 0) -> list[bytes]:
        """The writes venus_session.build_packets_for_key sends for one binding."""
        record, definition = 0x60 + 4 * index, DEFINITIONS + 0x20 * index
        action = act.normalize(action)
        kind = action["kind"]
        try:
            if kind == "disabled":
                return [vp.build_disabled(record)]
            if kind == "mouse":
                return [vp.build_mouse_param(record, MOUSE_MASKS[action["button"]])]
            if kind == "double-click":     # the vendor's Double Click: 50 ms, twice
                return [vp.build_special_binding(record, 50, 2)]
            if kind == "fire":
                return [vp.build_special_binding(record, action["interval_ms"], action["count"])]
            if kind == "key":
                return [*vp.build_key_binding(definition >> 8, definition & 0xFF,
                                              action["usage"], action["mods"]),
                        vp.build_keyboard_bind(record)]
            if kind == "chord" and "chord" in self.spec.actions:
                return [*self._chord_writes(definition, action), vp.build_keyboard_bind(record)]
            if kind == "consumer":
                return [*vp.build_consumer_binding(definition >> 8, definition & 0xFF,
                                                   action["usage"]),
                        vp.build_keyboard_bind(record)]
            if kind == "macro":
                slot = action["slot"] - MACRO_SLOTS * profile
                if not 0 <= slot < MACRO_SLOTS:
                    raise NotSupported(f"profile {profile + 1} buttons play macros "
                                       f"{MACRO_SLOTS * profile + 1}-"
                                       f"{MACRO_SLOTS * (profile + 1)}")
                return [vp.build_macro_bind(record, slot, self._repeat(action))]
            if kind == "dpi" and action["op"] in DPI_FUNCTIONS:
                return [vp.build_dpi_control(record, DPI_FUNCTIONS[action["op"]])]
            if kind == "dpi" and action["op"] == "lock" and self._dpi_step \
                    and self._offers_dpi_lock():
                raw, rest = divmod(action["dpi"], self._dpi_step)
                if rest or not 1 <= raw <= 0x100:
                    raise DriverError(f"{self.spec.name} locks DPI in steps of "
                                      f"{self._dpi_step} up to {0x100 * self._dpi_step}")
                return [vp.build_memory_write(record, _record(TYPE_DPI_LOCK, raw - 1, 0))]
            if kind == "profile" and action["op"] == "cycle" and "profile" in self.spec.actions:
                return [vp.build_memory_write(record, _record(TYPE_PROFILE_SWITCH, 0, 0))]
            if kind == "polling-cycle":
                return [vp.build_poll_rate_toggle(record)]
            if kind == "lighting-toggle":
                return [vp.build_rgb_toggle(record)]
        except ValueError as exc:
            raise DriverError(f"{self.spec.name}: {exc}") from None
        raise NotSupported(f"{self.spec.name} buttons cannot do {act.describe(action)}")

    @staticmethod
    def _chord_writes(definition: int, action: dict) -> list[bytes]:
        """A key combination of up to three items (keys and modifiers), the most
        the vendor's combo capture (0x42c020 in the high-end build) accepts."""
        usages = [action["usage"], action["usage2"], action["usage3"]]
        items = sum(1 for u in usages if u) + bin(action["mods"] & 0x0F).count("1")
        if items > 3:
            raise DriverError("the vendor stores at most three keys and modifiers together")
        return _writes(definition, combo_block(action["mods"], usages))

    @staticmethod
    def _repeat(action: dict) -> int:
        if action["mode"] in REPEATS:
            return REPEATS[action["mode"]]
        if not 1 <= action["count"] <= 0xFD:      # 0xfe/0xff mean hold/toggle
            raise DriverError("a macro repeat count must be 1-253")
        return action["count"]

    def _button_reports(self, button_id: str, action: dict, profile: int = 0) -> list[bytes]:
        index = self._index[button_id]
        if action["kind"] != "default":
            return self._binding_reports(index, action, profile)
        stash = self.stash.get(profile, {})
        if button_id in stash:                    # restore exactly what was read
            record, block = stash[button_id]
            definition = (_writes(DEFINITIONS + 0x20 * index, block)
                          if record[0] == vp.BUTTON_TYPE_KEYBOARD else [])
            return [*definition, vp.build_memory_write(0x60 + 4 * index, record)]
        return self._binding_reports(index, self.spec.button(button_id).default, profile)

    def _dpi_steps(self, old: DpiConfig | None, new: DpiConfig) -> list[WriteStep]:
        enabled = [s for s in new.stages if s.enabled]
        limit = self.spec.dpi.stages if self.spec.dpi else STAGE_SLOTS
        if not 1 <= len(enabled) <= limit:
            raise DriverError(f"{self.spec.name} takes 1-{limit} DPI stages")
        if self._dpi_step:
            return self._step_dpi_steps(old, new, enabled)
        records = [vp.dpi_record(s.x, self.sensor) for s in enabled]
        if old is not None and records == [vp.dpi_record(s.x, self.sensor)
                                           for s in old.stages if s.enabled]:
            return []          # only the current stage changed; nothing writes it
        reports = [(vp.build_dpi_stage_count(len(records)), f"DPI: {len(records)} stages")]
        reports += [(vp.build_dpi(slot, raw, flag=flag), f"DPI stage {slot + 1}: {dpi}")
                    for slot, (dpi, raw, flag) in enumerate(records)]
        return _group(reports)

    def _step_dpi_steps(self, old: DpiConfig | None, new: DpiConfig,
                        enabled: list[DpiStage]) -> list[WriteStep]:
        """``dpi_step`` variant, in the high-end tool's order: stage records (8-byte
        writes, two records each), stage colours, the stage count, the current stage."""
        before = [s for s in old.stages if s.enabled] if old is not None else []
        records = b"".join(self._stage_bytes(s) for s in enabled)
        reports = []
        if len(before) != len(enabled) or \
                records != b"".join(self._stage_bytes(s) for s in before):
            reports += [(r, "DPI stages") for r in _writes(0x0C, records, size=8)]
        for slot, stage in enumerate(enabled):
            was = before[slot].color if slot < len(before) else None
            if self.spec.dpi.stage_colors and stage.color is not None and stage.color != was:
                reports.append((vp.build_memory_write(0x2C + 4 * slot, _record(*stage.color)),
                                f"DPI stage {slot + 1} colour"))
        if len(before) != len(enabled):
            reports.append((vp.build_dpi_stage_count(len(enabled)),
                            f"DPI: {len(enabled)} stages"))
        if self._active_stage and (old is None or old.active != new.active):
            if not 0 <= new.active < len(enabled):
                raise DriverError(f"{self.spec.name}: the current DPI stage must be enabled")
            reports.append((vp.build_memory_write(0x0004, _record(new.active)),
                            f"DPI: current stage {new.active + 1}"))
        return _group(reports) if reports else []

    def _light_steps(self, state: ZoneState) -> list[WriteStep]:
        if state.mode not in LIGHT_MODES:
            raise NotSupported(f"{self.spec.name} has no {state.mode!r} lighting")
        packets = vp.build_rgb_packets(*state.color, LIGHT_MODES[state.mode], state.brightness,
                                       _speed_raw(state.speed))
        return _group([(p, f"lighting: {state.mode}") for p in packets])

    def _dpi_led_record(self, profile: int, state: ZoneState) -> bytes:
        """What the high-end apply (0x411640, LED flag 4) writes at 0x4c: off is
        ``00 55 00 00 00 00``; an effect is [mode, ~, brightness, ~, speed, ~]
        with brightness from the level table and speed 1-5."""
        if state.mode == "custom":
            read = self._led_records.get(profile)
            if read is None:
                raise NotSupported(f"{self.spec.name}: pick a DPI indicator effect")
            return bytes(read)
        if state.mode not in DPI_LED_MODES:
            raise NotSupported(f"{self.spec.name}'s DPI indicator has no {state.mode!r} effect")
        mode = DPI_LED_MODES[state.mode]
        if mode == 0:
            return bytes((0, 0x55, 0, 0, 0, 0))
        level = max(1, min(len(self._led_levels), round(state.brightness / 10)))
        bright = self._led_levels[level - 1]
        speed = _speed_raw(state.speed)
        return bytes((mode, (0x55 - mode) & 0xFF, bright, (0x55 - bright) & 0xFF,
                      speed, (0x55 - speed) & 0xFF))

    def _macro_steps(self, slot: int, macro: Macro | None, profile: int = 0) -> list[WriteStep]:
        local = slot - MACRO_SLOTS * profile
        if not 0 <= local < MACRO_SLOTS:
            raise DriverError(f"macro slots are 1-{MACRO_SLOTS * self._profiles}")
        if macro is None or not macro.events:
            raise NotSupported("the vendor software never erases a macro slot; overwrite it "
                               "or unbind its buttons instead")
        events: list[vp.MacroEvent] = []
        for e in macro.events:
            if e.kind == "delay":       # a stored event carries the delay after it
                if not events:
                    raise DriverError("a macro cannot start with a delay")
                events[-1] = dataclasses.replace(events[-1],
                                                 delay_ms=events[-1].delay_ms + e.delay_ms)
            elif e.kind == "key" and e.code in MODIFIER_CODES:
                events.append(vp.MacroEvent(MODIFIER_CODES[e.code], e.down, e.delay_ms,
                                            True, "modifier"))
            elif e.kind == "key" and 0 <= e.code <= 0xFF:
                events.append(vp.MacroEvent(e.code, e.down, e.delay_ms))
            elif e.kind == "mouse" and e.code in MOUSE_MASKS.values():
                events.append(vp.MacroEvent.mouse(e.code, e.down, e.delay_ms))
            else:
                raise NotSupported(f"{self.spec.name} macros cannot hold {e.kind} events")
        try:
            image = vp.build_macro_image(macro.name or "Macro", events)
        except ValueError as exc:
            raise DriverError(f"macro {slot + 1}: {exc}") from None
        page, offset = vp.get_macro_slot_info(local)
        address = page << 8 | offset
        return _group([(vp.build_macro_chunk((address + start) & 0xFF,
                                             image[start:start + vp.MAX_DATA_LEN],
                                             (address + start) >> 8),
                        f"macro {slot + 1}: bytes {start}-{min(start + 10, len(image)) - 1}")
                       for start in range(0, len(image), vp.MAX_DATA_LEN)])

    def _profile_steps(self, profile: int, changes) -> list[WriteStep]:
        """The writes of one profile's changes, as the one-profile driver orders them:
        macros, buttons, then DPI, polling, lighting and settings in diff order."""
        steps: list[WriteStep] = []
        for c in changes:              # macros before the buttons that may play them
            if c.kind == "macro":
                steps += self._macro_steps(int(c.key), c.new, profile)
        buttons = []
        for c in changes:
            if c.kind == "button":
                action = act.normalize(c.new)
                buttons += [(r, f"{c.key}: {act.describe(action)}")
                            for r in self._button_reports(c.key, action, profile)]
        if buttons:
            steps += _group(buttons)
        settings = []
        for c in changes:
            if c.kind == "dpi":
                steps += self._dpi_steps(c.old, c.new)
            elif c.kind == "polling":
                if c.new not in vp.POLLING_RATE_PAYLOADS:
                    raise NotSupported(f"{self.spec.name} cannot poll at {c.new} Hz")
                steps += _group([(vp.build_report(vp.CMD_WRITE, vp.POLLING_RATE_PAYLOADS[c.new]),
                                  f"polling {c.new} Hz")])
            elif c.kind == "zone":
                if c.key == self._led_zone:
                    steps += _group([(vp.build_memory_write(
                        DPI_LED, self._dpi_led_record(profile, c.new)),
                        f"DPI indicator: {c.new.mode}")])
                else:
                    steps += self._light_steps(c.new)
            elif c.kind == "setting":
                settings.append(c)
        if settings:
            steps += _group(self._setting_reports(settings))
        return steps

    def _setting_reports(self, changes) -> list[tuple[bytes, str]]:
        """``[value, 0x55 - value]`` at each setting's address, in the spec's order
        (the order of the high-end apply 0x411640's flags)."""
        wanted = {c.key: c.new for c in changes}
        reports = []
        for setting, address in self._settings:
            if setting.id not in wanted:
                continue
            value = wanted.pop(setting.id)
            problem = setting.problem(value)
            if problem:
                raise DriverError(problem)
            raw = int(value)
            reports.append((vp.build_memory_write(address, _record(raw)),
                            f"{setting.label}: {setting.text(value)}"))
        if wanted:
            raise NotSupported(f"{self.spec.name} has no setting {sorted(wanted)[0]!r}")
        return reports

    def plan(self, old: MouseConfig, new: MouseConfig) -> list[WriteStep]:
        changes = diff(old, new)
        if self._profiles == 1:
            for c in changes:
                if c.kind == "active-profile":
                    raise NotSupported(f"the {self.spec.name} has one profile")
                if c.kind == "setting" and c.profile < 0:
                    raise NotSupported(f"{self.spec.name} has no setting {c.key!r}")
            return self._profile_steps(0, changes)
        by_profile: dict[int, list] = {}
        for c in changes:
            if c.kind == "active-profile":
                continue
            if c.kind == "macro":
                profile = int(c.key) // MACRO_SLOTS
            elif c.profile < 0:
                raise NotSupported(f"{self.spec.name} keeps its settings per profile")
            else:
                profile = c.profile
            if not 0 <= profile < self._profiles:
                raise DriverError(f"{self.spec.name} has profiles 1-{self._profiles}")
            by_profile.setdefault(profile, []).append(c)
        if not 0 <= new.active_profile < self._profiles:
            raise DriverError(f"{self.spec.name} has profiles 1-{self._profiles}")
        steps: list[WriteStep] = []
        at = old.active_profile
        for profile in sorted(by_profile, key=lambda p: (p != at, p)):
            if profile != at:
                steps += self._switch_steps(profile)
                at = profile
            steps += self._profile_steps(profile, by_profile[profile])
        if at != new.active_profile:
            steps += self._switch_steps(new.active_profile)
        return steps

    @staticmethod
    def _switch_steps(profile: int) -> list[WriteStep]:
        return [WriteStep("feature", set_profile_request(profile), f"profile {profile + 1}"),
                WriteStep("delay", ms=SETTLE_MS)]

    def warnings(self, old: MouseConfig, new: MouseConfig) -> list[str]:
        if self._profiles == 1:
            return []
        touched = {c.profile for c in diff(old, new) if c.profile >= 0}
        touched |= {int(c.key) // MACRO_SLOTS for c in diff(old, new) if c.kind == "macro"}
        others = sorted(p for p in touched if p != new.active_profile)
        if not others:
            return []
        names = ", ".join(str(p + 1) for p in others)
        return [f"The mouse stores a profile only while it is active, so writing profile "
                f"{names} makes it active for a moment; profile {new.active_profile + 1} is "
                "active again when the write is done."]

    # Writing -----------------------------------------------------------------------
    def execute(self, steps, progress=None) -> None:
        self.gate.check(self.spec)
        steps = list(steps)
        original = self._current_profile() if self._profiles > 1 and any(
            s.op == "feature" and len(s.data) > 1 and s.data[1] == CMD_SET_PROFILE
            for s in steps) else None
        try:
            self._execute_steps(steps, progress)
        except Exception as exc:
            if original is not None:
                try:
                    self._switch(original)
                except Exception as restore_error:
                    raise DriverError(f"{exc}. Restoring active profile {original + 1} also "
                                      f"failed: {restore_error}") from exc
            raise

    def _execute_steps(self, steps, progress=None) -> None:
        for index, step in enumerate(steps):
            if progress:
                progress(index, len(steps), step.label)
            if step.op != "feature":
                self._send(step)
                continue
            try:
                response = self._exchange(step.data)
                if step.data == READY and (response[5] < 1 or response[6] != 1):
                    raise DriverError(f"{self.spec.name} did not enter the ready state")
            except DriverError as exc:
                if index:
                    raise DriverError(f"{exc}. Writes acknowledged before it are stored; "
                                      "read the mouse again before retrying.") from None
                raise

    def write(self, old, new, progress=None):
        steps = super().write(old, new, progress)
        for c in diff(old, new):
            if c.kind == "button" and c.new.get("kind") != "default":
                self.stash.get(max(c.profile, 0), {}).pop(c.key, None)
            elif c.kind == "zone" and c.key == self._led_zone:
                self._led_records[c.profile] = self._dpi_led_record(c.profile, c.new)
        return steps

    # Backups and live status ---------------------------------------------------------
    def backup(self) -> dict:
        self._start_session()
        if self._profiles == 1:
            return {"family": self.family, "start": 0, "data": self._read(0, IMAGE_END).hex()}
        current = self._current_profile()
        images = {}
        switched = False
        try:
            for p in [current] + [q for q in range(self._profiles) if q != current]:
                if p != current:
                    switched = True
                    self._switch(p)
                images[p] = self._read(0, IMAGE_END).hex()
        finally:
            if switched:
                self._switch(current)
        return {"family": self.family, "start": 0, "data": images[current], "active": current,
                "profiles": {str(p): data for p, data in sorted(images.items())}}

    def restore(self, image: dict) -> None:
        """Write back every page-aligned 10-byte chunk that differs from the image
        (each profile's, switching to it and back, for a multi-profile model)."""
        self.gate.check(self.spec)
        if self._profiles == 1:
            data = _image_data(image, self.family, IMAGE_END)
            current = bytes.fromhex(self.backup()["data"])
            reports = self._restore_reports(data, current)
            if reports:
                self.execute(_group(reports))
            return
        saved = image.get("profiles")
        if not isinstance(saved, dict) or set(saved) != {str(p) for p in range(self._profiles)}:
            raise DriverError(f"this backup does not hold all {self._profiles} profiles")
        wanted = {p: _image_data({**image, "data": saved[str(p)]}, self.family, IMAGE_END)
                  for p in range(self._profiles)}
        target = image.get("active")
        if "active" in image and (isinstance(target, bool) or not isinstance(target, int)
                                  or not 0 <= target < self._profiles):
            raise DriverError(f"this backup's active profile must be 0-{self._profiles - 1}")
        now = self.backup()
        current = int(now["active"])
        have = {int(p): bytes.fromhex(data) for p, data in now["profiles"].items()}
        steps, at = [], current
        for p in sorted(wanted, key=lambda q: (q != current, q)):
            reports = self._restore_reports(wanted[p], have[p])
            if not reports:
                continue
            if p != at:
                steps += self._switch_steps(p)
                at = p
            steps += _group(reports)
        target = current if target is None else target
        if at != target:
            steps += self._switch_steps(target)
        if steps:
            self.execute(steps)

    @staticmethod
    def _restore_reports(data: bytes, current: bytes) -> list[tuple[bytes, str]]:
        reports = []
        for page in range(IMAGE_END >> 8):
            for offset in range(0, 0x100, vp.MAX_DATA_LEN):
                at, count = page << 8 | offset, min(vp.MAX_DATA_LEN, 0x100 - offset)
                if data[at:at + count] != current[at:at + count]:
                    reports.append((vp.build_flash_write(page, offset, data[at:at + count]),
                                    f"restore 0x{at:04x}"))
        return reports

    def status(self) -> dict:
        active = self._current_profile() if self._profiles > 1 else 0
        return {"active_profile": active, **self._battery()}
