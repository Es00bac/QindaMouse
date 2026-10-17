"""Sinowealth OEM driver: Beiying "Combo-8948" tools (Glorious Model O, Trust GXT 970).

The protocol is docs/protocols/sinowealth.md, decoded from the vendors' own
OemDrv builds (class CDrv8948). Two feature reports on the 0xff00:0x0001
collection: report 05 (6 bytes) carries short commands and their answers,
report 04 (520 bytes) carries data blocks. Reading state is what the vendor
tool reads: the product signature (when the spec names one) and profile 1's
settings block (command 11, then get-feature 04). The button table and the
macro buffers are write-only: the vendor tool never reads them back and
keeps its own copy, so they read as ``{"kind": "default"}`` / no macros.

Settings block (``self.config``, 0x8c bytes as read; the firmware keeps the
first 0x7b). ``plan`` changes only the bytes of what changed (polling, DPI
stages and colours, the lighting effect and its colour) in a copy of what was
read; every other byte, including effects and settings the driver does not
model, is written back as read. An effect the spec does not map reads as
``custom`` and is kept unless the user picks another one.

Buttons: one 20-record table per write. Because the firmware's table cannot be
read, a write sets every spec button: buttons left at ``default`` get their
factory action and unused slots the vendor's "no function" record, exactly the
table the vendor tool would write with those settings.
"""
from __future__ import annotations

from .. import actions as act
from ..diff import diff
from ..driver import Driver, DriverError, NotSupported, WriteStep, register
from ..model import DpiConfig, DpiStage, MouseConfig, ProfileConfig, ZoneState
from .areson import _image_data

CMD_ID, DATA_ID = 0x05, 0x04
CMD_LEN, DATA_LEN = 6, 0x208
CMD_PSD, CMD_READ_CONFIG = 0x01, 0x11            # profile 1 (0x21, 0x31: profiles 2, 3)
WRITE_CONFIG, WRITE_BUTTONS, WRITE_MACRO = 0x11, 0x12, 0x30
CONFIG_STORED = 0x7b       # length field of the settings write: bytes the firmware keeps
CONFIG_SENT = 0x8c         # bytes the vendor copies into that write
MARKER = 0x64              # settings byte 0; the vendor refuses a block without it
SLOTS = 8                  # DPI stage records
BUTTON_SLOTS = 20
NO_FUNCTION = bytes((0x50, 0x01, 0, 0))
MACRO_SLOTS = 10           # buffers 1-10 (11+ belong to the vendor's "bullet" macros)
MACRO_BYTES = 0x1fe
MACRO_EVENTS = (0x1fa - 2) // 3
MAX_DELAY = 0xfff

POLLING = {1: 125, 2: 250, 3: 500, 4: 1000}
POLLING_CODES = {rate: code for code, rate in POLLING.items()}
MOUSE_MASKS = {"left": 0x01, "right": 0x02, "middle": 0x04, "back": 0x08, "forward": 0x10}
DPI_OPS = {"cycle": 0x00, "up": 0x01, "down": 0x02}
SCROLL = {"up": (0x12, 0x01), "down": (0x12, 0xFF), "left": (0x13, 0xFF), "right": (0x13, 0x01)}
# Consumer usages the vendor converter can store: (byte, bit) of the 22-type bitmap record.
CONSUMER_BITS = {0xB5: (1, 0x01), 0xB6: (1, 0x02), 0xB7: (1, 0x04), 0xCD: (1, 0x08),
                 0xE2: (1, 0x10), 0xE9: (1, 0x40), 0xEA: (1, 0x80), 0x183: (2, 0x01),
                 0x194: (2, 0x02), 0x18A: (2, 0x10), 0x192: (2, 0x20), 0x221: (3, 0x01),
                 0x223: (3, 0x02), 0x224: (3, 0x04), 0x225: (3, 0x08), 0x226: (3, 0x10),
                 0x227: (3, 0x20), 0x22A: (3, 0x40)}
MACRO_MODES = {"once": 1, "count": 1, "toggle": 2, "hold": 4}
# Macro event classes (high nibble of the event's first byte).
EV_MOUSE, EV_KEY, EV_MODIFIER = 0x1, 0x5, 0x6
MODIFIER_BITS = {0xE0: 1, 0xE1: 2, 0xE2: 4, 0xE3: 8, 0xE4: 1, 0xE5: 2, 0xE6: 4, 0xE7: 8}

EFFECT = 0x2D              # selected effect code
LED_OFF = 0x7A             # written with the effect: 0, or the tool's LedOffVal for "off"
# Where an effect keeps its first colour (and, for 3, the colour count before it).
EFFECT_COLOR = {2: 0x31, 3: 0x36, 10: 0x76}


def _command(code: int, *args: int) -> bytes:
    return bytes((CMD_ID, code, *args)).ljust(CMD_LEN, b"\0")


def _data_report(code: int, length: int, payload: bytes) -> bytes:
    """[04, code, length (big-endian), 00 00 00 00, payload], zero padded to 520 bytes."""
    report = bytes((DATA_ID, code, length >> 8, length & 0xFF, 0, 0, 0, 0)) + payload
    if len(report) > DATA_LEN:
        raise DriverError("data block too long")
    return report.ljust(DATA_LEN, b"\0")


def config_report(config: bytes) -> bytes:
    return _data_report(WRITE_CONFIG, CONFIG_STORED, bytes(config[:CONFIG_SENT]))


def buttons_report(table: bytes) -> bytes:
    return _data_report(WRITE_BUTTONS, 4 * BUTTON_SLOTS, bytes(table))


def macro_report(buffer_id: int, data: bytes) -> bytes:
    return _data_report(WRITE_MACRO, 0x200, bytes((buffer_id,)) + bytes(data))


def encode_action(action: dict) -> bytes:
    """The four-byte button record the vendor converter (CDrv8948) builds."""
    action = act.normalize(action)
    kind = action["kind"]
    if kind == "disabled":
        return NO_FUNCTION
    if kind == "mouse":
        return bytes((0x11, MOUSE_MASKS[action["button"]], 0, 0))
    if kind == "double-click":                 # the vendor's Double Click: 50 ms, twice
        return bytes((0x31, 0x01, 50, 2))
    if kind == "fire":                         # left-click fire: interval, loop count
        return bytes((0x31, 0x01, action["interval_ms"], action["count"]))
    if kind == "scroll":
        return bytes((*SCROLL[action["dir"]], 0, 0))
    if kind == "key":
        return bytes((0x21, action["mods"], action["usage"], 0))
    if kind == "consumer":
        if action["usage"] not in CONSUMER_BITS:
            raise NotSupported(f"media key 0x{action['usage']:03x} has no record")
        record = bytearray((0x22, 0, 0, 0))
        index, bit = CONSUMER_BITS[action["usage"]]
        record[index] = bit
        return bytes(record)
    if kind == "dpi" and action["op"] in DPI_OPS:
        return bytes((0x41, DPI_OPS[action["op"]], 0, 0))
    if kind == "polling-cycle":
        return bytes((0x50, 0x04, 0, 0))
    if kind == "lighting-toggle":
        return bytes((0x50, 0x02, 0, 0))
    if kind == "macro":
        if not 0 <= action["slot"] < MACRO_SLOTS:
            raise NotSupported(f"macro slots are 1-{MACRO_SLOTS}")
        count = action["count"] if action["mode"] == "count" else 1
        return bytes((0x70, action["slot"] + 1, MACRO_MODES[action["mode"]], count))
    raise NotSupported(f"buttons cannot do {act.describe(action)}")


def encode_macro(macro) -> bytes:
    """A macro buffer: [count (big-endian 16-bit)] then three bytes per event."""
    events: list[list[int]] = []
    for e in macro.events:
        if e.kind == "delay":                   # a stored event carries the delay after it
            if not events:
                raise DriverError("a macro cannot start with a delay")
            events[-1][1] += e.delay_ms
            continue
        if e.kind == "key" and e.code in MODIFIER_BITS:
            events.append([EV_MODIFIER, e.delay_ms, MODIFIER_BITS[e.code], e.down])
        elif e.kind == "key" and 0 < e.code <= 0xFF:
            events.append([EV_KEY, e.delay_ms, e.code, e.down])
        elif e.kind == "mouse" and e.code in MOUSE_MASKS.values():
            events.append([EV_MOUSE, e.delay_ms, e.code, e.down])
        else:
            raise NotSupported(f"macros cannot hold {e.kind} events")
    if not events or len(events) > MACRO_EVENTS:
        raise DriverError(f"a macro holds 1-{MACRO_EVENTS} events")
    data = bytearray((len(events) >> 8, len(events) & 0xFF))
    for kind, delay, code, down in events:
        delay = max(1, min(MAX_DELAY, delay))
        data += bytes((kind << 4 | delay >> 8 & 0x0F | (0x80 if down else 0),
                       delay & 0xFF or 1, code))
    return bytes(data).ljust(MACRO_BYTES, b"\0")


@register
class SinowealthDriver(Driver):
    family = "sinowealth"

    def __init__(self, spec, transport, gate=None, node=None):
        super().__init__(spec, transport, gate, node)
        data = spec.driver
        self.config = b""                       # settings block as read (CONFIG_SENT bytes)
        self.custom_effect: int | None = None
        self._slot = {b.id: int(b.driver["slot"]) for b in spec.buttons}
        self._wait = int(data.get("read_wait_ms", 40))
        self._gap = int(data.get("write_gap_ms", 40))
        self._rgb = tuple(data.get("rgb_order", (0, 1, 2)))
        self._off_value = int(data.get("led_off_value", 0))
        self._effects = {name: int(code) for name, code in data.get("effects", {}).items()}
        self._names = {code: name for name, code in self._effects.items()}
        self._tables = {}
        for code, ranges in data.get("dpi_tables", {}).items():
            table = {}
            for first, last, step, raw in ranges:
                for dpi in range(first, last + 1, step):
                    table[dpi] = raw
                    raw += 1
            self._tables[int(code)] = table

    # Transport ---------------------------------------------------------------
    def _ask(self, code: int) -> bytes:
        """A short command and its answer (get-feature 05), as CDrv8948 does."""
        self.transport.send_feature(_command(code))
        self.transport.sleep(self._wait)
        answer = self.transport.get_feature(CMD_ID, CMD_LEN)
        if len(answer) < CMD_LEN or answer[0] != CMD_ID:
            raise DriverError(f"{self.spec.name}: no answer to command 0x{code:02x}")
        return answer

    def _read_config(self) -> bytes:
        self.transport.send_feature(_command(CMD_READ_CONFIG))
        self.transport.sleep(self._wait)
        block = self.transport.get_feature(DATA_ID, DATA_LEN)
        if len(block) < 8 + CONFIG_SENT or block[0] != DATA_ID:
            raise DriverError(f"{self.spec.name}: settings read returned {len(block)} bytes")
        config = bytes(block[8:8 + CONFIG_SENT])
        if config[0] != MARKER:
            raise DriverError(f"{self.spec.name}: settings block does not start with 0x64")
        return config

    def _check_node(self) -> None:
        ids = set(getattr(self.node, "report_ids", ()) or ())
        if ids and not {CMD_ID, DATA_ID} <= ids:
            raise DriverError(f"{self.spec.name}: this interface lacks reports 04/05; "
                              "the configuration reports are on another hidraw node")

    # Reading -------------------------------------------------------------------
    def read(self) -> MouseConfig:
        self._check_node()
        psd = self.spec.driver.get("psd")
        if psd:
            answer = self._ask(CMD_PSD)
            if answer[2:6] != bytes.fromhex(psd):
                raise DriverError(f"{self.spec.name}: product signature {answer[2:6].hex()} "
                                  f"is not {psd}; the vendor tool refuses this firmware too")
        self.config = self._read_config()
        sensor = self.config[1] & 0x3F
        if sensor not in self._tables:
            raise DriverError(f"{self.spec.name}: sensor code 0x{sensor:02x} is not decoded")
        buttons = {b.id: {"kind": "default"} for b in self.spec.buttons}
        lighting = {}
        if self.spec.zones:
            lighting[self.spec.zones[0].id] = self._decode_light(self.config)
        profile = ProfileConfig(buttons, self._decode_dpi(self.config),
                                POLLING.get(self.config[2] & 0x0F), lighting)
        return MouseConfig([profile], 0, {}, {"sensor": f"0x{sensor:02x}"})

    def _dpi_value(self, raw: int, sensor: int) -> int:
        """The table DPI of a raw record byte (the nearest entry for an unused slot)."""
        return min(self._tables[sensor].items(), key=lambda item: (abs(item[1] - raw), item[0]))[0]

    def _decode_dpi(self, config: bytes) -> DpiConfig:
        sensor, xy, disabled = config[1] & 0x3F, bool(config[2] & 0x80), config[4]
        stages = []
        for slot in range(self._stage_slots()):
            if xy:
                x = self._dpi_value(config[5 + 2 * slot], sensor)
                y = self._dpi_value(config[6 + 2 * slot], sensor)
            else:
                x = y = self._dpi_value(config[5 + slot], sensor)
            color = self._dpi_color(config, slot) if self._stage_colors() else None
            stages.append(DpiStage(x, None if y == x else y, color, not disabled >> slot & 1))
        position, active, seen = config[3] >> 4, 0, 0
        for slot in range(SLOTS):
            if not disabled >> slot & 1:
                seen += 1
                if seen == position:
                    active = slot if slot < len(stages) else 0
                    break
        return DpiConfig(stages, active)

    def _stage_slots(self) -> int:
        return min(SLOTS, self.spec.dpi.stages if self.spec.dpi else SLOTS)

    def _stage_colors(self) -> bool:
        return bool(self.spec.dpi and self.spec.dpi.stage_colors)

    @staticmethod
    def _dpi_color(config: bytes, slot: int) -> tuple[int, int, int]:
        return tuple(config[0x15 + 3 * slot:0x18 + 3 * slot])

    def _color_at(self, config: bytes, at: int) -> tuple[int, int, int]:
        stored = config[at:at + 3]
        rgb = [0, 0, 0]
        for channel, index in enumerate(self._rgb):
            rgb[channel] = stored[index]
        return tuple(rgb)

    def _decode_light(self, config: bytes) -> ZoneState:
        code = config[EFFECT]
        name = self._names.get(code)
        self.custom_effect = None
        if name is None:
            self.custom_effect, name = code, "custom"
        at = EFFECT_COLOR.get(code, EFFECT_COLOR[2])
        if code == 3 and not config[0x35]:
            at = EFFECT_COLOR[2]
        return ZoneState(name, self._color_at(config, at))

    # Planning --------------------------------------------------------------------
    def _dpi_raw(self, dpi: int, sensor: int) -> int:
        table = self._tables[sensor]
        nearest = min(table, key=lambda value: (abs(value - dpi), value))
        return table[nearest]

    def _apply_dpi(self, config: bytearray, dpi: DpiConfig) -> None:
        stages = list(dpi.stages)
        if len(stages) > self._stage_slots() or not any(s.enabled for s in stages):
            raise DriverError(f"{self.spec.name} takes 1-{self._stage_slots()} DPI stages")
        sensor = config[1] & 0x3F
        old_xy = bool(config[2] & 0x80)
        raws = []                        # (x, y) per slot; slots past the shown ones as read
        for slot in range(SLOTS):
            if slot < len(stages):
                stage = stages[slot]
                y = stage.x if stage.y is None else stage.y
                raws.append((self._dpi_raw(stage.x, sensor), self._dpi_raw(y, sensor)))
            elif old_xy:
                raws.append((config[5 + 2 * slot], config[6 + 2 * slot]))
            else:
                raws.append((config[5 + slot], config[5 + slot]))
        disabled = config[4]
        for slot, stage in enumerate(stages):
            disabled = disabled & ~(1 << slot) | (0 if stage.enabled else 1 << slot)
        xy = any(x != y for x, y in raws)
        config[5:0x15] = bytes(16)
        for slot, (x, y) in enumerate(raws):
            if xy:
                config[5 + 2 * slot:7 + 2 * slot] = (x, y)
            else:
                config[5 + slot] = x
        config[2] = config[2] | 0x80 if xy else config[2] & 0x7F
        enabled = [slot for slot in range(SLOTS) if not disabled >> slot & 1]
        # The vendor counts enabled stages up to the current one; past a disabled
        # current stage it counts them all (0x4158f0).
        position = len([slot for slot in enabled if slot <= dpi.active]) \
            if dpi.active in enabled else len(enabled)
        config[3] = len(enabled) & 0x0F | position << 4
        config[4] = disabled
        if self._stage_colors():
            for slot, stage in enumerate(stages):
                if stage.color is not None:
                    config[0x15 + 3 * slot:0x18 + 3 * slot] = bytes(stage.color)

    def _store_color(self, config: bytearray, at: int, color) -> None:
        for channel, index in enumerate(self._rgb):
            config[at + index] = color[channel]

    def _apply_light(self, config: bytearray, state: ZoneState) -> None:
        if state.mode == "custom":                  # an effect read but not decoded
            raise NotSupported(f"{self.spec.name}: this lighting effect is not decoded; "
                               "pick another effect")
        if state.mode not in self._effects:
            raise NotSupported(f"{self.spec.name} has no {state.mode!r} lighting")
        code = self._effects[state.mode]
        config[EFFECT] = code
        config[LED_OFF] = self._off_value if code == 0 else 0
        if code == 3:                               # one-colour breathing: colour list of 1
            config[0x35] = 1
        if code in EFFECT_COLOR:
            self._store_color(config, EFFECT_COLOR[code], state.color)

    def _button_table(self, buttons: dict) -> bytes:
        table = [NO_FUNCTION] * BUTTON_SLOTS
        for b in self.spec.buttons:
            action = buttons.get(b.id, {"kind": "default"})
            if action.get("kind") == "default":
                action = b.default
            table[self._slot[b.id] - 1] = encode_action(action)
        return b"".join(table)

    def _images(self, old: MouseConfig, new: MouseConfig):
        """(settings block or None, button table or None, {buffer id: macro bytes})."""
        if not self.config:
            raise DriverError(f"read the {self.spec.name} before planning a write")
        config = bytearray(self.config)
        table, macros = None, {}
        for c in diff(old, new):
            if c.kind == "button":
                table = self._button_table(new.profile().buttons)
            elif c.kind == "dpi":
                self._apply_dpi(config, c.new)
            elif c.kind == "polling":
                if c.new not in POLLING_CODES:
                    raise NotSupported(f"{self.spec.name} cannot poll at {c.new} Hz")
                config[2] = config[2] & 0xF0 | POLLING_CODES[c.new]
            elif c.kind == "zone":
                self._apply_light(config, c.new)
            elif c.kind == "macro":
                slot = int(c.key)
                if not 0 <= slot < MACRO_SLOTS:
                    raise NotSupported(f"macro slots are 1-{MACRO_SLOTS}")
                if c.new is None or not c.new.events:
                    raise NotSupported("the vendor tool never erases a macro buffer; overwrite "
                                       "it or unbind its buttons instead")
                macros[slot + 1] = encode_macro(c.new)
            elif c.kind == "active-profile":
                raise NotSupported(f"the {self.spec.name} has one profile")
        config[0] = MARKER
        return (bytes(config) if bytes(config) != self.config else None), table, macros

    def warnings(self, old: MouseConfig, new: MouseConfig) -> list[str]:
        kinds = {c.kind for c in diff(old, new)}
        out = []
        if "button" in kinds:
            out.append("The mouse cannot report its button settings, so every button is "
                       "written as shown here. Bindings made in the vendor software, or "
                       "before QindaMouse was last opened, are replaced by these.")
        if "macro" in kinds:
            out.append("Macro memory cannot be read back: the macros shown here replace "
                       "whatever is stored in the mouse.")
        return out

    def plan(self, old: MouseConfig, new: MouseConfig) -> list[WriteStep]:
        config, table, macros = self._images(old, new)
        reports = [(macro_report(buffer, data), f"macro {buffer}")
                   for buffer, data in sorted(macros.items())]
        if table is not None:
            reports.append((buttons_report(table), "buttons"))
        if config is not None:
            reports.append((config_report(config), "settings"))
        steps = []
        for report, label in reports:
            steps += [WriteStep("feature", report, label), WriteStep("delay", ms=self._gap)]
        return steps

    def write(self, old, new, progress=None):
        config, _, _ = self._images(old, new)
        steps = super().write(old, new, progress)
        if config is not None:
            self.config = config
        return steps

    # Backups ---------------------------------------------------------------------
    def backup(self) -> dict:
        """The settings block; the button table and macros cannot be read back."""
        return {"family": self.family, "start": 0, "data": self._read_config().hex()}

    def restore(self, image: dict) -> None:
        self.gate.check(self.spec)
        data = _image_data(image, self.family, CONFIG_SENT)
        if data[0] != MARKER:
            raise DriverError("not a settings block")
        if self._read_config() != data:
            self.execute([WriteStep("feature", config_report(data), "restore settings"),
                          WriteStep("delay", ms=self._gap)])
        self.config = data
