"""Holtek (Redragon) driver: the 04d9 mice of Redragon's RDCfg.exe 1.0.58.

The protocol is docs/protocols/holtek-redragon.md, decoded from RDCfg.exe
(Qt5 + hidapi). It shares the Venus MMO's framing (16-byte feature report 02,
F1 commit / F2 read / F3 write, profile bases 0x40..0x310) but not its record
meanings, so it is its own family; ``holtek.py`` is untouched.

Everything goes to the vendor collection (usage page 0xffa0) on interface 2.
A session starts with F5 00 and ends with F5 01, as RDCfg brackets its read
and write passes. Reads are F2 requests answered by get-feature report 02,
eight bytes at a time. A write session sends only the changed records, in
RDCfg's write order (lighting, polling, current DPI stages, DPI records,
active profile, buttons), then RDCfg's commit sequence F1 02 04/01/02/08/10.
There is no reset and no reply to check; RDCfg never sends a reset.

Per model, the spec ``driver`` data names the sensor (RDCfg's sensor id, the
PixArt part number), its DPI index range and RDCfg's lighting table; each
button names its record index. DPI records hold sensor register codes, so a
requested DPI snaps to the nearest value the sensor table holds.

Unknown firmware records. A button record that this module would not rebuild
byte for byte reads as ``{"kind": "default"}`` and its bytes stay in
``self.unknown``; ``plan`` writes only buttons whose action changed, and a
``default`` written for such a button writes the stashed bytes back. A
lighting record that does not decode exactly reads as mode ``custom`` and is
written back unchanged. DPI records are written only for stages that changed,
so an undecodable record is never rewritten unless the user edits that stage.
"""
from __future__ import annotations

from .. import actions as act
from ..diff import diff
from ..driver import Driver, DriverError, NotSupported, WriteStep, register
from ..model import DpiConfig, DpiStage, MouseConfig, ProfileConfig, ZoneState
from .areson import _image_data

RID = 0x02
REPORT_LEN = 16
CMD_COMMIT, CMD_READ, CMD_WRITE, CMD_SESSION = 0xF1, 0xF2, 0xF3, 0xF5
MAX_DATA = 8                   # data bytes in one report-02 read or write

PROFILES = 5
PROFILE_BASES = (0x0040, 0x0100, 0x01B0, 0x0260, 0x0310)   # RDCfg table 0x4bb830
STAGE = 0x02                   # base + 2: current DPI stage (index 0-4)
DPI_RECORDS = 0x04             # base + 4 + 6i: [used, x lo, x hi, y lo, y hi, -]
DPI_STAGES = 5
BUTTONS = 0x42                 # base + 0x42 + 4r: button record r
ADDR_ACTIVE = 0x002C           # [profile, 00]
ADDR_POLLING = 0x0032          # profile p: [code, 00] at 0x32 + 2p
ADDR_LED_SELECT = 0x0446       # RDCfg writes 00 00 before lighting records
ADDR_LED = 0x0448              # profile p: 8 bytes at 0x448 + 8p; RDCfg writes bytes 1-7
IMAGE_END = 0x0478             # configuration area below the macro slots (0x478 + 200 * n)

SESSION_START, SESSION_END = (bytes((RID, CMD_SESSION, x)).ljust(REPORT_LEN, b"\0")
                              for x in (0x00, 0x01))
COMMIT_ORDER = (0x04, 0x01, 0x02, 0x08, 0x10)              # RDCfg 0x459c90

# Button records [type, b1, b2, b3] (RDCfg function table 0x4bb320).
MOUSE = {"left": 0x81, "right": 0x82, "middle": 0x83, "back": 0x84, "forward": 0x85}
DPI_OPS = {"up": 0x8A, "down": 0x89, "cycle": 0x88}
PROFILE_OPS = {"up": 0x94, "down": 0x95, "cycle": 0x8D}
SCROLL = {"up": 0x8B, "down": 0x8C}
KEY, COMBO, CONSUMER, FIRE = 0x90, 0x8F, 0x8E, 0x99
FIRE_LEFT = 0x81
# The consumer usages RDCfg's media menu writes as [8e, 01, lo, hi].
CONSUMER_USAGES = (0xCD, 0xB7, 0xB6, 0xB5, 0xE9, 0xEA, 0xE2, 0x183, 0x18A)

POLLING_CODES = {125: 0x08, 250: 0x04, 500: 0x02, 1000: 0x01}
POLLING_RATES = {code: hz for hz, code in POLLING_CODES.items()}

# Lighting record bytes 1-7: [R, G, B, mode, 9 - speed, flag, brightness].
# Mode name -> (mode, flag, animated) for RDCfg's two writer tables.
LED_TABLES = {
    "a": {"off": (0, 0, False), "steady": (1, 1, False), "breathing": (2, 1, True),
          "cycle": (3, 1, True), "wave": (5, 1, True), "flash": (4, 1, True)},
    "b": {"off": (0, 0, False), "steady": (1, 2, False), "breathing": (1, 4, True),
          "cycle": (1, 8, True), "wave": (2, 0, True), "reactive": (7, 0, True),
          "flash": (1, 0x10, True)},
}
LED_TYPE_TABLE = {0: "a", 2: "a", 3: "b"}                  # RDCfg 0x432550 -> writer branch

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


def _commit(mask: int, label: str = "") -> list[WriteStep]:
    packet = bytes((RID, CMD_COMMIT, 0x02, mask)).ljust(REPORT_LEN, b"\0")
    return [WriteStep("feature", packet, label or f"commit {mask:02x}"),
            WriteStep("delay", ms=10)]


def encode_button(action: dict) -> bytes:
    """The 4-byte record RDCfg writes for ``action`` (RDCfg 0x45d280)."""
    action = act.normalize(action)
    kind = action["kind"]
    if kind == "disabled":
        return bytes(4)
    if kind == "mouse":
        return bytes((MOUSE[action["button"]], 0, 0, 0))
    if kind == "key":
        mods, usage = action["mods"], action["usage"]
        if not mods:
            return bytes((KEY, 0, usage, 0))
        if mods & ~0x0F:
            raise NotSupported("key records take left Ctrl, Shift, Alt and Win only")
        return bytes((COMBO, mods, usage, 0))
    if kind == "consumer" and action["usage"] in CONSUMER_USAGES:
        return bytes((CONSUMER, 0x01, action["usage"] & 0xFF, action["usage"] >> 8))
    if kind == "dpi" and action["op"] in DPI_OPS:
        return bytes((DPI_OPS[action["op"]], 0, 0, 0))
    if kind == "profile" and action["op"] in PROFILE_OPS:
        return bytes((PROFILE_OPS[action["op"]], 0, 0, 0))
    if kind == "scroll" and action["dir"] in SCROLL:
        return bytes((SCROLL[action["dir"]], 0, 0, 0))
    if kind == "fire":
        interval, count = action["interval_ms"], action["count"]
        if interval % 10 or not 10 <= interval <= 250 or not 1 <= count <= 255:
            raise NotSupported("fire records hold 1-255 clicks 10-250 ms apart, in 10 ms steps")
        return bytes((FIRE, FIRE_LEFT, count, interval // 10))
    raise NotSupported(f"Redragon buttons cannot do {act.describe(action)}")


def decode_button(record: bytes) -> dict | None:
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
    elif kind == COMBO and b1:
        candidate = act.make("key", usage=b2, mods=b1)
    elif kind == CONSUMER:
        candidate = act.make("consumer", usage=b2 | b3 << 8)
    elif kind in DPI_OPS.values():
        candidate = act.make("dpi", op=next(o for o, c in DPI_OPS.items() if c == kind))
    elif kind in PROFILE_OPS.values():
        candidate = act.make("profile", op=next(o for o, c in PROFILE_OPS.items() if c == kind))
    elif kind in SCROLL.values():
        candidate = act.make("scroll", dir=next(d for d, c in SCROLL.items() if c == kind))
    elif kind == FIRE and b1 == FIRE_LEFT and b2 and 1 <= b3 <= 25:
        candidate = act.make("fire", interval_ms=b3 * 10, count=b2)
    if candidate is None:
        return None
    try:
        return candidate if encode_button(candidate) == bytes(record) else None
    except (DriverError, act.ActionError):
        return None


@register
class HoltekRedragonDriver(Driver):
    family = "holtek-redragon"

    def __init__(self, spec, transport, gate=None, node=None):
        super().__init__(spec, transport, gate, node)
        data = spec.driver
        self.sensor = int(data["sensor"])
        low, high = data["dpi_index"]
        self.dpi_table = [_sensor_entry(self.sensor, v) for v in range(int(low), int(high) + 1)]
        self.led = LED_TABLES[LED_TYPE_TABLE[int(data["led"])]] if spec.zones else {}
        self._record = {b.id: int(b.driver["record"]) for b in spec.buttons}
        self._factory = {b.id: bytes.fromhex(b.driver["factory"]) for b in spec.buttons
                         if "factory" in b.driver}
        # Every record RDCfg writes for the model, bound in the spec or not.
        self.records = int(data.get("records", max(self._record.values()) + 1))
        self.unknown: dict[tuple[int, str], bytes] = {}
        self.light_raw: dict[int, bytes] = {}      # profile -> lighting bytes 1-7 as read
        self.custom_light: set[int] = set()        # profiles whose lighting did not decode
        self.polling_raw = bytes(10)
        self.active_raw = bytes(2)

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
    def read(self) -> MouseConfig:
        self.unknown.clear()
        self._session(False)
        try:
            self.active_raw = self._read(ADDR_ACTIVE, 2)
            self.polling_raw = self._read(ADDR_POLLING, 10)
            profiles = [self._read_profile(p) for p in range(PROFILES)]
        finally:
            self._session(True)
        active = self.active_raw[0] if self.active_raw[0] < PROFILES else 0
        return MouseConfig(profiles, active, {}, {})

    def _read_profile(self, p: int) -> ProfileConfig:
        base = PROFILE_BASES[p]
        block = self._read(base + STAGE, DPI_RECORDS - STAGE + 6 * DPI_STAGES)
        records = self._read(base + BUTTONS, 4 * self.records)
        buttons = {}
        for b in self.spec.buttons:
            r = self._record[b.id]
            record = records[4 * r:4 * r + 4]
            action = decode_button(record)
            if action is None:
                self.unknown[(p, b.id)] = record
                action = {"kind": "default"}
            buttons[b.id] = action
        code = self.polling_raw[2 * p]
        lighting = {}
        if self.spec.zones:
            light = self._read(ADDR_LED + 8 * p, 8)
            lighting[self.spec.zones[0].id] = self._decode_light(p, light[1:8])
        return ProfileConfig(buttons, self._decode_dpi(block), POLLING_RATES.get(code),
                             lighting)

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
        return encode_button(action)

    def plan(self, old: MouseConfig, new: MouseConfig) -> list[WriteStep]:
        light, stages, dpi, active, buttons = [], [], [], [], []
        polling = False
        for c in diff(old, new):
            where = f"profile {c.profile + 1}"
            if c.kind == "button":
                action = act.normalize(c.new)
                r = self._record[c.key]
                address = PROFILE_BASES[c.profile] + BUTTONS + 4 * r
                buttons += _write(address, self._button_record(c.profile, c.key, action),
                                  f"{where} {c.key}: {act.describe(action)}")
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
                active = _write(ADDR_ACTIVE, bytes((c.new, self.active_raw[1])),
                                f"active profile {c.new + 1}", ms=100)
            elif c.kind == "macro":
                raise NotSupported("Redragon hardware macros are not decoded yet")
        steps = []
        if light:          # RDCfg 0x457a20 clears 0x0446 before the lighting records
            steps += _write(ADDR_LED_SELECT, bytes(2), "lighting select") + light
        if polling:
            steps += self._polling_steps(new)
        if stages:         # RDCfg 0x458670 commits the stage bytes itself
            steps += stages + _commit(0x02) + _commit(0x10)
        steps += dpi + active + buttons
        if not steps:
            return []
        commits = [s for mask in COMMIT_ORDER for s in _commit(mask)]
        return ([WriteStep("feature", SESSION_START, "start session"), WriteStep("delay", ms=10)]
                + steps + commits +
                [WriteStep("feature", SESSION_END, "end session"), WriteStep("delay", ms=10)])

    def _dpi_steps(self, p: int, old: DpiConfig | None, new: DpiConfig):
        """(current-stage write, DPI record writes) for the stages that changed."""
        stages, dpi = [], []
        if len(new.stages) > DPI_STAGES:
            raise DriverError(f"{self.spec.name} has {DPI_STAGES} DPI stages")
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
        """RDCfg 0x458350: codes for profiles 0-2 at 0x32, 3-4 at 0x38 (other bytes kept)."""
        raw = bytearray(self.polling_raw)
        for p, profile in enumerate(new.profiles[:PROFILES]):
            if profile.polling is not None:
                raw[2 * p] = POLLING_CODES[profile.polling]
        return (_write(ADDR_POLLING, bytes(raw[0:6]), "polling, profiles 1-3", ms=50) +
                _write(ADDR_POLLING + 6, bytes(raw[6:10]), "polling, profiles 4-5", ms=50))

    # Writing ---------------------------------------------------------------------
    def write(self, old, new, progress=None):
        steps = super().write(old, new, progress)
        for c in diff(old, new):
            if c.kind == "button" and c.new.get("kind") != "default":
                self.unknown.pop((c.profile, c.key), None)
            elif c.kind == "zone" and c.new.mode != "custom":
                self.custom_light.discard(c.profile)
                self.light_raw[c.profile] = self._encode_light(c.profile, c.new)
            elif c.kind == "active-profile":
                self.active_raw = bytes((c.new, self.active_raw[1]))
        raw = bytearray(self.polling_raw)
        for p, profile in enumerate(new.profiles[:PROFILES]):
            if profile.polling in POLLING_CODES:
                raw[2 * p] = POLLING_CODES[profile.polling]
        self.polling_raw = bytes(raw)
        return steps

    # Backups and live status -----------------------------------------------------
    def backup(self) -> dict:
        self._session(False)
        try:
            data = self._read(0, IMAGE_END)
        finally:
            self._session(True)
        return {"family": self.family, "start": 0, "data": data.hex()}

    def restore(self, image: dict) -> None:
        """Write back the records RDCfg writes wherever they differ from the image."""
        self.gate.check(self.spec)
        data = _image_data(image, self.family, IMAGE_END)
        current = bytes.fromhex(self.backup()["data"])
        steps = []

        def put(start, length, label):
            if data[start:start + length] != current[start:start + length]:
                steps.extend(_write(start, data[start:start + length], label))

        put(ADDR_LED_SELECT, 2, "lighting select")
        for p in range(PROFILES):
            put(ADDR_LED + 8 * p, 8, f"lighting record {p + 1}")
        put(ADDR_POLLING, 6, "polling, profiles 1-3")
        put(ADDR_POLLING + 6, 4, "polling, profiles 4-5")
        for p, base in enumerate(PROFILE_BASES):
            put(base + STAGE, 1, f"profile {p + 1} current DPI stage")
            for i in range(DPI_STAGES):
                put(base + DPI_RECORDS + 6 * i, 5, f"profile {p + 1} DPI stage {i + 1}")
        put(ADDR_ACTIVE, 2, "active profile")
        for p, base in enumerate(PROFILE_BASES):
            for r in range(self.records):
                put(base + BUTTONS + 4 * r, 4, f"profile {p + 1} button record {r}")
        if not steps:
            return
        commits = [s for mask in COMMIT_ORDER for s in _commit(mask)]
        self.execute([WriteStep("feature", SESSION_START, "start session"),
                      WriteStep("delay", ms=10)] + steps + commits +
                     [WriteStep("feature", SESSION_END, "end session"),
                      WriteStep("delay", ms=10)])

    def status(self) -> dict:
        """Active profile and its current DPI stage, read without a session."""
        active = self._read(ADDR_ACTIVE, 1)[0]
        if active >= PROFILES:
            return {}
        stage = self._read(PROFILE_BASES[active] + STAGE, 1)[0]
        return {"active_profile": active, "dpi_stage": stage}
