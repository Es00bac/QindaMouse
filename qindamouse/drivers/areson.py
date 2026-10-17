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
as ``(record, definition_block)``. ``plan`` writes only buttons whose action
changed, so an untouched unknown record is never rewritten. When a
``default`` action must be written for such a button, the stashed bytes are
written back rather than the factory default, and a successful ``write``
drops the stash of every button it rebound.

Variants (docs/protocols/areson-oem.md). Specs without spec-level ``driver``
data get exactly the Venus Pro behaviour (the Redragon M913 runs the same
tool and firmware). The vendor's later "high-end" OemDrv build (Fantech Aria
XD7) keeps the framing, records and macros but changes a few things, each
switched on by spec ``driver`` data:

- ``identify: {cid, mid}``: the startup challenge has length 8 and the
  answer carries the model's CID/MID (data bytes 4-5) instead of a checked
  transform; a mouse reporting other ids is refused.
- ``config_end``: how much of the settings block the vendor reads (the
  high-end map adds LOD, debounce and sleep records up to 0xb7; they are
  read and never written).
- ``dpi_step``: DPI records hold ``dpi / step - 1`` as 10-bit X and Y values,
  high bits in the record's flag byte (X bits 2-3, Y bits 6-7), instead of a
  per-sensor table; stage colours at 0x2c are read and written.
- ``active_stage``: the current-stage record at 0x0004 is written when the
  active stage changes.
- ``battery: percent``: status command 04 answers percent and a charging flag.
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

MOUSE_MASKS = {"left": 0x01, "right": 0x02, "middle": 0x04, "back": 0x08, "forward": 0x10}
DPI_FUNCTIONS = {"cycle": 1, "up": 2, "down": 3}
REPEATS = {"once": vp.MACRO_REPEAT_ONCE, "hold": vp.MACRO_REPEAT_HOLD,
           "toggle": vp.MACRO_REPEAT_TOGGLE}
LIGHT_MODES = {"off": vp.RGB_MODE_OFF, "steady": vp.RGB_MODE_STEADY,
               "breathing": vp.RGB_MODE_BREATHING, "neon": vp.RGB_MODE_NEON}
# Stored macros use the vendor's modifier codes; QindaMouse macro events carry
# HID usages, so a modifier is its E0..E7 usage. Right GUI collapses to 08,
# as in the vendor converter (StMacro_To_HdMacro).
MACRO_MODIFIERS = {0x01: 0xE0, 0x02: 0xE1, 0x04: 0xE2, 0x08: 0xE3, 0x10: 0xE4,
                   0x20: 0xE5, 0x40: 0xE6}
MODIFIER_CODES = {usage: code for code, usage in MACRO_MODIFIERS.items()} | {0xE7: 0x08}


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
        self.unknown: dict[str, tuple[bytes, bytes]] = {}
        self._index = {b.id: int(b.driver["index"]) for b in spec.buttons}
        self._stage_record = b""
        data = spec.driver                       # variants, see the module docstring
        self._identify = data.get("identify")
        self._config_end = _hex(data.get("config_end"), CONFIG_END)
        self._dpi_step = int(data.get("dpi_step", 0))
        self._active_stage = bool(data.get("active_stage"))
        self._battery_percent = data.get("battery") == "percent"
        self._slots = spec.dpi.stages if spec.dpi else STAGE_SLOTS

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

    # Reading -------------------------------------------------------------------
    def read(self) -> MouseConfig:
        self._start_session()
        image = bytearray(b"\xff" * 0x300)
        image[0:self._config_end] = self._read(0, self._config_end)
        image[DEFINITIONS:0x300] = self._read(DEFINITIONS, 0x200)
        image = bytes(image)
        if self._identify:
            self._stage_record = image[0x04:0x06]
        self.unknown.clear()
        buttons = {}
        for b in self.spec.buttons:
            index = self._index[b.id]
            action = self._decode_button(image, index)
            if action is None:
                self.unknown[b.id] = (image[0x60 + 4 * index:0x64 + 4 * index],
                                      image[DEFINITIONS + 0x20 * index:
                                            DEFINITIONS + 0x20 * (index + 1)])
                action = {"kind": "default"}
            buttons[b.id] = action
        macros = self._read_macros()
        info = {}
        try:
            info.update(self._battery())
        except DriverError:
            pass
        lighting = {self.spec.zones[0].id: self._decode_light(image)} if self.spec.zones else {}
        profile = ProfileConfig(buttons, self._decode_dpi(image),
                                vp.POLLING_CODE_TO_RATE.get(image[0]), lighting)
        return MouseConfig([profile], 0, macros, info)

    def _decode_button(self, image: bytes, index: int) -> dict | None:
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
            candidate = act.make("macro", slot=d1, mode=mode, count=1 if mode != "count" else d2)
        elif kind == vp.BUTTON_TYPE_POLL_RATE:
            candidate = act.make("polling-cycle")
        elif kind == vp.BUTTON_TYPE_RGB_TOGGLE:
            candidate = act.make("lighting-toggle")
        if not candidate:
            return None
        # Accept a decode only if writing it back reproduces the EEPROM exactly.
        try:
            reports = self._binding_reports(index, candidate)
        except DriverError:
            return None
        trial = bytearray(image)
        for report in reports:
            _apply(trial, report)
        return candidate if trial == image else None

    @staticmethod
    def _decode_definition(block: bytes) -> dict | None:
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
        return act.make("key", usage=keys[0], mods=mods)

    def _decode_dpi(self, image: bytes) -> DpiConfig:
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
        value, check = (self._stage_record + b"\0\0")[:2]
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

    def _read_macros(self) -> dict[int, Macro]:
        macros = {}
        for slot in range(16):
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
                macros[slot] = macro
        return macros

    # Planning --------------------------------------------------------------------
    def _binding_reports(self, index: int, action: dict) -> list[bytes]:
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
            if kind == "consumer":
                return [*vp.build_consumer_binding(definition >> 8, definition & 0xFF,
                                                   action["usage"]),
                        vp.build_keyboard_bind(record)]
            if kind == "macro":
                return [vp.build_macro_bind(record, action["slot"], self._repeat(action))]
            if kind == "dpi" and action["op"] in DPI_FUNCTIONS:
                return [vp.build_dpi_control(record, DPI_FUNCTIONS[action["op"]])]
            if kind == "polling-cycle":
                return [vp.build_poll_rate_toggle(record)]
            if kind == "lighting-toggle":
                return [vp.build_rgb_toggle(record)]
        except ValueError as exc:
            raise DriverError(f"{self.spec.name}: {exc}") from None
        raise NotSupported(f"{self.spec.name} buttons cannot do {act.describe(action)}")

    @staticmethod
    def _repeat(action: dict) -> int:
        if action["mode"] in REPEATS:
            return REPEATS[action["mode"]]
        if not 1 <= action["count"] <= 0xFD:      # 0xfe/0xff mean hold/toggle
            raise DriverError("a macro repeat count must be 1-253")
        return action["count"]

    def _button_reports(self, button_id: str, action: dict) -> list[bytes]:
        index = self._index[button_id]
        if action["kind"] != "default":
            return self._binding_reports(index, action)
        if button_id in self.unknown:             # restore exactly what was read
            record, block = self.unknown[button_id]
            definition = (_writes(DEFINITIONS + 0x20 * index, block)
                          if record[0] == vp.BUTTON_TYPE_KEYBOARD else [])
            return [*definition, vp.build_memory_write(0x60 + 4 * index, record)]
        return self._binding_reports(index, self.spec.button(button_id).default)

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

    def _macro_steps(self, slot: int, macro: Macro | None) -> list[WriteStep]:
        if not 0 <= slot <= 15:
            raise DriverError("macro slots are 0-15")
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
        page, offset = vp.get_macro_slot_info(slot)
        address = page << 8 | offset
        return _group([(vp.build_macro_chunk((address + start) & 0xFF,
                                             image[start:start + vp.MAX_DATA_LEN],
                                             (address + start) >> 8),
                        f"macro {slot + 1}: bytes {start}-{min(start + 10, len(image)) - 1}")
                       for start in range(0, len(image), vp.MAX_DATA_LEN)])

    def plan(self, old: MouseConfig, new: MouseConfig) -> list[WriteStep]:
        changes = diff(old, new)
        steps: list[WriteStep] = []
        for c in changes:              # macros before the buttons that may play them
            if c.kind == "macro":
                steps += self._macro_steps(int(c.key), c.new)
        buttons = []
        for c in changes:
            if c.kind == "button":
                action = act.normalize(c.new)
                buttons += [(r, f"{c.key}: {act.describe(action)}")
                            for r in self._button_reports(c.key, action)]
        if buttons:
            steps += _group(buttons)
        for c in changes:
            if c.kind == "dpi":
                steps += self._dpi_steps(c.old, c.new)
            elif c.kind == "polling":
                if c.new not in vp.POLLING_RATE_PAYLOADS:
                    raise NotSupported(f"{self.spec.name} cannot poll at {c.new} Hz")
                steps += _group([(vp.build_report(vp.CMD_WRITE, vp.POLLING_RATE_PAYLOADS[c.new]),
                                  f"polling {c.new} Hz")])
            elif c.kind == "zone":
                steps += self._light_steps(c.new)
            elif c.kind == "active-profile":
                raise NotSupported(f"the {self.spec.name} has one profile")
        return steps

    # Writing -----------------------------------------------------------------------
    def execute(self, steps, progress=None) -> None:
        self.gate.check(self.spec)
        steps = list(steps)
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
                self.unknown.pop(c.key, None)
        return steps

    # Backups and live status ---------------------------------------------------------
    def backup(self) -> dict:
        self._start_session()
        return {"family": self.family, "start": 0, "data": self._read(0, IMAGE_END).hex()}

    def restore(self, image: dict) -> None:
        """Write back every page-aligned 10-byte chunk that differs from the image."""
        self.gate.check(self.spec)
        data = _image_data(image, self.family, IMAGE_END)
        current = bytes.fromhex(self.backup()["data"])
        reports = []
        for page in range(IMAGE_END >> 8):
            for offset in range(0, 0x100, vp.MAX_DATA_LEN):
                at, count = page << 8 | offset, min(vp.MAX_DATA_LEN, 0x100 - offset)
                if data[at:at + count] != current[at:at + count]:
                    reports.append((vp.build_flash_write(page, offset, data[at:at + count]),
                                    f"restore 0x{at:04x}"))
        if reports:
            self.execute(_group(reports))

    def status(self) -> dict:
        return {"active_profile": 0, **self._battery()}
