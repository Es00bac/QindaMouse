"""Logitech G600 MMO mouse (046d:c24a): its own feature-report protocol.

The G600 does not use HID++ 2.0 onboard profiles. Logitech Gaming Software
9.04 (LCore.exe, class G600Device::cG600Device) talks to the interface whose
collection is usage page 0xFF80 (LGS device manifest) with feature reports:

=====  =====  ===========================================================
id     bytes  meaning
=====  =====  ===========================================================
0xF0   4      status. Get: byte 1 bits 1-2 active profile, bit 3 set when
              profile writes are accepted. Set ``[F0, 0x40 | p << 1, 0, 0]``
              makes profile p active (LCore 0x14060b060, 0x14060b160).
0xF1   8      current LED colour (bytes 1-3) and effect (byte 4 bits 0-1).
0xF3+p 154    profile p (0..2), read with get-feature, written with
              set-feature after the 0xF0 check (0x14060a770, 0x14060a8d0).
=====  =====  ===========================================================

Profile bytes after the report id (offsets from LCore's accessors on the
153-byte copy at ``this+0x48``):

====== =========================================================================
0-2    LED colour R, G, B (0x140612870)
3      bits 0-1: LED effect, 0 steady, 1 breathing, 2 colour cycle
4      lighting speed byte, 0-100 (LCore 0x140618d10/0x140618bd0 pass it through
       unconverted; the control's maximum 100 is set at 0x14060bb4d; LGS's
       restore-defaults writes 63 for the animated default 0x140617f3c and 0
       for steady; the firmware's time scale is not published)
10     report rate: 1000 / (value + 1) Hz (0x14060b490)
11     DPI shift value, DPI / 50; 0 off (encoder 0x14060b520)
12     default DPI stage, 1-based
13-16  four DPI stages, DPI / 50 (decoder 0x14060b550: 1..164 = 50..8200); 0 off
30-89  20 buttons, 3 bytes each: function code, modifiers, key usage (0x140613de0)
90-92  G-shift LED colour
93-152 the 20 buttons of the G-shift layer, same records
====== =========================================================================

Button function codes (map 0x140618550; meanings from LGS's factory defaults
0x14060f8b0 and the manifest): 0 none, or a key when modifiers/usage are set;
1-3 left/right/middle, 4 back, 5 forward, 6-16 buttons 6-16, 0x11 DPI up,
0x12 DPI down, 0x13 DPI cycle, 0x14 mode (profile) switch, 0x15 DPI shift,
0x16 default DPI, 0x17 G-shift. Both binding layers can be edited. Codes without a model action and bytes
not listed above are kept as read; defaults are profile/layer-specific.
"""
from __future__ import annotations

from .. import actions as act
from ..diff import diff
from ..driver import Driver, DriverError, NotSupported, WriteStep, register
from ..model import DpiConfig, DpiStage, MouseConfig, ProfileConfig, ZoneState

STATUS, LED, PROFILE_BASE = 0xF0, 0xF1, 0xF3
STATUS_LENGTH, LED_LENGTH, PROFILE_LENGTH = 4, 8, 154
PROFILES = 3
WRITE_READY = 0x08

RGB, EFFECT, RATE_BYTE, SHIFT, DEFAULT, STAGES = 0, 3, 10, 11, 12, 13
DURATION = 4
BUTTONS, SHIFT_COLOR, SHIFT_BUTTONS, BUTTON_COUNT = 30, 90, 93, 20
DPI_STEP, DPI_MAX_CODE = 50, 0xA4
SPEED_MAX = 100               # the LGS speed control's maximum (LCore 0x14060bb4d)
SPEED_DEFAULT = 0x3F          # LGS's restore-defaults speed byte (LCore 0x140617f3c)
EFFECTS = {0: "steady", 1: "breathing", 2: "cycle"}
EFFECT_CODES = {name: code for code, name in EFFECTS.items()}

MOUSE_CODES = {0x01: "left", 0x02: "right", 0x03: "middle", 0x04: "back", 0x05: "forward"}
CODE_MOUSE = {name: code for code, name in MOUSE_CODES.items()}
FUNCTION_CODES = {0x11: ("dpi", "up"), 0x12: ("dpi", "down"), 0x13: ("dpi", "cycle"),
                  0x14: ("profile", "cycle"), 0x15: ("dpi", "shift"), 0x16: ("dpi", "default"),
                  0x17: ("layer-shift", "")}
CODE_FUNCTION = {pair: code for code, pair in FUNCTION_CODES.items()}


def rate_hz(code: int) -> int:
    return (1000, 500, 333, 250, 200, 166, 142, 125)[code] if 0 <= code < 8 else 1000


def rate_code(hz: int) -> int:
    for code in range(8):
        if rate_hz(code) == hz:
            return code
    raise NotSupported(f"the G600 reports at 1000 / n Hz (n = 1..8), not {hz} Hz")


def dpi_code(dpi: int) -> int:
    """LGS's encoder: the nearest multiple of 50, divided by 50."""
    return (dpi + DPI_STEP // 2) // DPI_STEP


def decode_button(record: bytes, shift_dpi: int) -> dict | None:
    code, mods, usage = record[:3]
    if code == 0:
        if mods == 0 and usage == 0:
            return act.make("disabled")
        if usage:
            return act.make("key", usage=usage, mods=mods)
        return None
    if code in MOUSE_CODES:
        return act.make("mouse", button=MOUSE_CODES[code])
    if code in FUNCTION_CODES:
        kind, op = FUNCTION_CODES[code]
        if kind == "dpi" and op == "shift":
            return act.make("dpi", op="shift", dpi=min(shift_dpi, 60000))
        return act.make(kind, op=op) if op else act.make(kind)
    return None


def encode_button(action: dict) -> bytes:
    action = act.normalize(action)
    kind = action["kind"]
    if kind == "disabled":
        return b"\x00\x00\x00"
    if kind == "mouse":
        return bytes((CODE_MOUSE[action["button"]], 0, 0))
    if kind == "key":
        return bytes((0, action["mods"], action["usage"]))
    code = CODE_FUNCTION.get((kind, action.get("op", "")))
    if code is None:
        raise NotSupported(f"G600 buttons cannot do {act.describe(action)}")
    return bytes((code, 0, 0))


@register
class G600Driver(Driver):
    family = "logitech-g600"

    def __init__(self, spec, transport, gate=None, node=None):
        super().__init__(spec, transport, gate, node)
        self.profiles: list[bytes] = []                   # 153 data bytes per profile
        self.unknown: dict[tuple[int, str], bytes] = {}   # records kept as read
        self.rates: dict[int, tuple[int, int]] = {}       # profile -> (rate byte, speed)
        self._index = {b.id: int(b.driver["index"]) for b in spec.buttons}

    def _check_transport(self) -> None:
        reason = self.spec.driver.get("hardware_transport_pending")
        if reason:
            raise NotSupported(f"{self.spec.name}: hardware communication is unavailable "
                               f"pending protocol verification. {reason}")

    def open(self) -> None:
        self._check_transport()
        super().open()

    # Reading -----------------------------------------------------------------
    def _get(self, report_id: int, length: int) -> bytes:
        self._check_transport()
        data = self.transport.get_feature(report_id, length)
        if len(data) < length or data[0] != report_id:
            raise DriverError(f"G600: short reply to feature report 0x{report_id:02x}")
        return bytes(data[:length])

    def read(self) -> MouseConfig:
        self.profiles = [self._get(PROFILE_BASE + n, PROFILE_LENGTH)[1:] for n in range(PROFILES)]
        self.unknown.clear()
        self.rates.clear()
        profiles = [self._decode(n, data) for n, data in enumerate(self.profiles)]
        status = self._get(STATUS, STATUS_LENGTH)[1]
        active = min(status >> 1 & 0x03, PROFILES - 1)
        return MouseConfig(profiles, active, {}, {})

    def _decode(self, n: int, data: bytes) -> ProfileConfig:
        shift_dpi = data[SHIFT] * DPI_STEP
        buttons = {}
        for key in self._binding_keys():
            at = self._slot(key)
            action = decode_button(data[at:at + 3], shift_dpi)
            if action is None:
                self.unknown[(n, key)] = bytes(data[at:at + 3])
                action = {"kind": "default"}
            buttons[key] = action
        stages = [DpiStage(code * DPI_STEP) for code in data[STAGES:STAGES + 4]
                  if 0 < code <= DPI_MAX_CODE]
        positions = [p for p in range(4) if 0 < data[STAGES + p] <= DPI_MAX_CODE]
        default = data[DEFAULT] - 1
        dpi = DpiConfig(stages, positions.index(default) if default in positions else 0) \
            if stages else None
        settings = {}
        if self._has_setting("lighting-speed") and data[DURATION] <= SPEED_MAX:
            settings["lighting-speed"] = data[DURATION]
        lighting = {}
        if self.spec.zones:
            effect = EFFECTS.get(data[EFFECT] & 0x03, "custom")
            if effect == "steady" and not any(data[RGB:RGB + 3]):
                effect = "off"                  # G HUB's Off: steady black (see _put_zone)
            # The speed byte is stored raw; its firmware time scale is not
            # published, so the zone carries no speed of its own.
            speed = 50
            self.rates[n] = (data[DURATION], speed)
            lighting[self.spec.zones[0].id] = ZoneState(effect, tuple(data[RGB:RGB + 3]), 100,
                                                        speed)
        return ProfileConfig(buttons, dpi, rate_hz(data[RATE_BYTE]), lighting, settings)

    # Planning (pure) --------------------------------------------------------------
    def plan(self, old: MouseConfig, new: MouseConfig) -> list[WriteStep]:
        steps: list[WriteStep] = []
        for n, data in sorted(self._edited(old, new).items()):
            steps += [WriteStep("get-feature", bytes((STATUS,)), "check the G600 accepts writes",
                                length=STATUS_LENGTH),
                      WriteStep("feature", bytes((PROFILE_BASE + n,)) + bytes(data),
                                f"profile {n + 1}"),
                      WriteStep("delay", ms=50)]
        for c in diff(old, new):
            if c.kind == "active-profile":
                steps.append(WriteStep("feature", bytes((STATUS, 0x40 | c.new << 1, 0, 0)),
                                       f"activate profile {c.new + 1}"))
        return steps

    def _edited(self, old: MouseConfig, new: MouseConfig) -> dict[int, bytearray]:
        edited: dict[int, bytearray] = {}
        for c in sorted(diff(old, new), key=lambda c: c.kind != "dpi"):
            if c.kind == "macro":
                raise NotSupported("the G600 macro format is not decoded")
            if c.kind == "active-profile":
                continue
            if c.kind == "setting" and c.key != "lighting-speed":
                raise NotSupported(f"the G600 has no setting {c.key!r}")
            data = edited.setdefault(c.profile, bytearray(self.profiles[c.profile]))
            if c.kind == "button":
                self._put_button(data, c.profile, c.key, c.new)
            elif c.kind == "dpi":
                self._put_dpi(data, c.new)
            elif c.kind == "polling":
                data[RATE_BYTE] = rate_code(c.new)
            elif c.kind == "zone":
                self._put_zone(data, c.profile, c.new)
            elif c.kind == "setting":
                self._put_setting(data, c.key, c.new)
        return edited

    def _has_setting(self, setting_id: str) -> bool:
        return any(s.id == setting_id for s in self.spec.settings)

    def _put_setting(self, data: bytearray, setting_id: str, value) -> None:
        if setting_id != "lighting-speed" or not self._has_setting(setting_id):
            raise NotSupported(f"the G600 has no setting {setting_id!r}")
        if not 0 <= int(value) <= SPEED_MAX:
            raise NotSupported(f"the LGS lighting speed is 0-{SPEED_MAX}, not {value!r}")
        data[DURATION] = int(value)

    def _binding_keys(self) -> list[str]:
        keys = [b.id for b in self.spec.buttons]
        for layer in self.spec.layers:
            keys += [f"{b.id}@{layer.id}" for b in self.spec.buttons]
        return keys

    def _slot(self, key: str) -> int:
        """The 3-byte record of a binding: buttons 30-89, the G-shift layer 93-152
        (LCore 0x140613de0)."""
        button_id, _, layer = key.partition("@")
        return (SHIFT_BUTTONS if layer else BUTTONS) + 3 * self._index[button_id]

    def _put_button(self, data: bytearray, n: int, button_id: str, action: dict) -> None:
        at = self._slot(button_id)
        if action.get("kind") == "default":
            record = self.unknown.get((n, button_id))
            if record is None:
                defaults = self.spec.driver.get("profile_defaults", [])
                default = defaults[n].get(button_id) if n < len(defaults) else None
                if default is None:
                    raise NotSupported(f"G600 profile {n + 1} has no verified default for {button_id}")
                record = bytes.fromhex(default)
        else:
            record = encode_button(action)
            action = act.normalize(action)
            if action["kind"] == "dpi" and action["op"] == "shift":
                code = dpi_code(action["dpi"])
                if not 0 < code <= DPI_MAX_CODE:
                    raise NotSupported(f"the G600 shifts to 50-8200 DPI, not {action['dpi']}")
                data[SHIFT] = code
        data[at:at + 3] = record

    def _put_dpi(self, data: bytearray, dpi: DpiConfig) -> None:
        stages = [s for s in dpi.stages if s.enabled]
        if not 1 <= len(stages) <= 4:
            raise NotSupported("the G600 holds one to four DPI stages")
        codes = [dpi_code(s.x) for s in stages]
        if any(not 0 < code <= DPI_MAX_CODE for code in codes):
            raise NotSupported("G600 DPI stages are 50-8200")
        data[STAGES:STAGES + 4] = bytes(codes).ljust(4, b"\x00")
        data[DEFAULT] = min(sum(1 for s in dpi.stages[:dpi.active] if s.enabled),
                            len(stages) - 1) + 1

    def _put_zone(self, data: bytearray, n: int, state: ZoneState) -> None:
        color = (0, 0, 0) if state.mode == "off" else tuple(state.color)
        data[RGB:RGB + 3] = bytes(color)
        data[SHIFT_COLOR:SHIFT_COLOR + 3] = bytes(color)            # as LGS does
        if state.mode != "custom":
            code = EFFECT_CODES["steady"] if state.mode == "off" else EFFECT_CODES.get(state.mode)
            if code is None:
                raise NotSupported(f"the G600 has no {state.mode!r} lighting")
            data[EFFECT] = (data[EFFECT] & 0xFC) | code
        raw, speed = self.rates.get(n, (data[DURATION], None))
        if state.speed != speed:
            raise NotSupported("the G600 zone carries no separate speed: use the "
                               "lighting-speed setting (its byte's time scale is unpublished)")
        data[DURATION] = raw

    # Writing --------------------------------------------------------------------
    def _send(self, step: WriteStep) -> None:
        self._check_transport()
        if step.op == "get-feature" and step.data[:1] == bytes((STATUS,)):
            status = self.transport.get_feature(STATUS, STATUS_LENGTH)
            if len(status) < 2 or not status[1] & WRITE_READY:
                raise DriverError("the G600 is not accepting profile writes now "
                                  f"(status 0x{status[1] if len(status) > 1 else 0:02x})")
            return
        super()._send(step)

    def write(self, old, new, progress=None):
        edited = self._edited(old, new)
        steps = super().write(old, new, progress)
        for n, data in edited.items():
            self.profiles[n] = bytes(data)
        for c in diff(old, new):
            if c.kind == "button" and c.new.get("kind") != "default":
                self.unknown.pop((c.profile, c.key), None)
        return steps

    def factory_config(self) -> MouseConfig:
        config = super().factory_config()
        defaults = self.spec.driver.get("profile_defaults", [])
        for n, profile in enumerate(config.profiles):
            for key in self._binding_keys():
                raw = defaults[n].get(key) if n < len(defaults) else None
                profile.buttons[key] = (decode_button(bytes.fromhex(raw), 400) if raw else None) or {"kind": "default"}
        return config

    # Backups and status ---------------------------------------------------------
    def backup(self) -> dict:
        return {"family": self.family,
                "profiles": [self._get(PROFILE_BASE + n, PROFILE_LENGTH)[1:].hex()
                             for n in range(PROFILES)]}

    def restore(self, image: dict) -> None:
        if image.get("family") != self.family or len(image.get("profiles", ())) != PROFILES:
            raise NotSupported("not a G600 backup")
        self.gate.check(self.spec)
        steps = []
        for n, data in enumerate(image["profiles"]):
            raw = bytes.fromhex(data)
            if len(raw) != PROFILE_LENGTH - 1:
                raise DriverError("G600 backup profile has the wrong size")
            steps += [WriteStep("get-feature", bytes((STATUS,)), "check the G600 accepts writes",
                                length=STATUS_LENGTH),
                      WriteStep("feature", bytes((PROFILE_BASE + n,)) + raw,
                                f"restore profile {n + 1}"),
                      WriteStep("delay", ms=50)]
        self.execute(steps)

    def status(self) -> dict:
        self._check_transport()
        try:
            status = self._get(STATUS, STATUS_LENGTH)[1]
        except Exception:  # noqa: BLE001  status polling must not raise
            return {}
        return {"active_profile": min(status >> 1 & 0x03, PROFILES - 1)}
