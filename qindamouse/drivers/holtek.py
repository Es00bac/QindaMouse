"""Holtek driver: UtechSmart Venus MMO wired, 04d9:fc55 interface 2.

The protocol is ``holtek_protocol`` (from the vendor's hid.exe v1.3.4) and the
Holtek part of PROTOCOL.md: 16-byte feature reports with no acknowledgement.
Reads are F2 requests answered by get-feature, through holtek_protocol's own
readers. Writes are F3 records inside an F1 write-mode session: enter (01),
each category's records followed by its commit (02 buttons, 04 DPI, 08
lighting), exit (10), then a reset (F1 00 00) that makes the firmware reload
flash and the mouse re-enumerate. ``plan`` reproduces venus_session's timing
(10 ms after control reports, 8 ms after records) and ends with the 2 s wait
it allowed for the reconnect; ``execute`` releases the node at the reset and
reopens the configuration interface afterwards. Polling (F5) applies at once
and needs no session.

PR #28 (branch fix/holtek-issue-27) decoded Profile Up 94, Profile Down 95
and key+modifier records [8f, mods, usage, 00]; they are encoded here until
holtek_protocol carries them.

Unknown firmware records. A button record that the builders would not
reproduce byte for byte reads as ``{"kind": "default"}``; its four bytes are
kept in ``self.unknown[(profile, button_id)]``. ``plan`` writes only buttons
whose action changed, so an untouched unknown record is never rewritten; a
``default`` action written for such a button writes the stashed bytes back,
and a successful ``write`` drops the stash of every button it rebound.
DPI stage colour indices and unknown lighting mode bytes are kept the same
way (``dpi_colors``, ``light_modes``) and written back unchanged.
Lighting brightness and speed are raw bytes whose scale is firmware-defined;
the spec does not offer them, and ``ZoneState`` carries them as read.
"""
from __future__ import annotations

import holtek_protocol as hp

from .. import actions as act
from ..diff import diff
from ..driver import Driver, DriverError, NotSupported, WriteStep, register
from ..model import DpiConfig, DpiStage, MouseConfig, ProfileConfig, ZoneState
from ..transport import TransportError
from .areson import _image_data

BTN_KEY_COMBO = getattr(hp, "BTN_KEY_COMBO", 0x8F)        # PR #28
BTN_PROFILE_UP = getattr(hp, "BTN_PROFILE_UP", 0x94)
BTN_PROFILE_DOWN = getattr(hp, "BTN_PROFILE_DOWN", 0x95)

ENTER, COMMIT_BUTTONS, COMMIT_DPI, COMMIT_LED, EXIT, RESET = (
    report.ljust(16, b"\x00") for report in (
        hp.CTRL_ENTER_WRITE, hp.CTRL_COMMIT_BTN, hp.CTRL_COMMIT_DPI, hp.CTRL_COMMIT_LED,
        hp.CTRL_EXIT_WRITE, hp.CTRL_RESET))
COMMITS = ((0x02, COMMIT_BUTTONS, "commit buttons"), (0x04, COMMIT_DPI, "commit DPI"),
           (0x08, COMMIT_LED, "commit lighting"))
PROFILES = len(hp.PROFILE_BASE_ADDRS)
IMAGE_END = 0x0480     # profiles 0x0040-0x03bf, colour table 0x0400, LED records 0x0448-0x046f

GUI_MOUSE = {"Left Click": "left", "Right Click": "right", "Middle Click": "middle",
             "Back": "back", "Forward": "forward"}
MOUSE_GUI = {button: name for name, button in GUI_MOUSE.items()}
PROFILE_GUI = {"cycle": "Profile Switch", "up": "Profile Up", "down": "Profile Down"}
# The mode bytes the old app wrote for its four lighting choices (venus_session.RGB_MODES).
MODE_BYTES = {"off": 0, "steady": 1, "neon": 2, "breathing": 3}
MODE_NAMES = {value: name for name, value in MODE_BYTES.items()}


def _f3(address: int, data: bytes) -> bytes:
    """One short F3 write, framed like holtek_protocol.build_write_packets."""
    packet = bytearray(16)
    packet[0:5] = (hp.RID_SHORT, hp.CMD_WRITE_DATA, address & 0xFF, address >> 8 & 0xFF, len(data))
    packet[8:8 + len(data)] = data
    return bytes(packet)


def _record_address(profile: int, index: int) -> int:
    return hp.ADDR_BUTTONS_PROFILE[profile] + 2 + 4 * index


def _gui(action: dict) -> tuple[str, dict]:
    """An action in holtek_protocol's (action name, params) form."""
    kind = action["kind"]
    if kind == "disabled":
        return "Disabled", {}
    if kind == "mouse":
        return MOUSE_GUI[action["button"]], {}
    if kind == "fire":                        # the record holds only the repeat count
        return "Fire Key", {"repeat": action["count"]}
    if kind == "key":
        return "Keyboard Key", {"key": action["usage"], "mod": action["mods"]}
    if kind == "dpi" and action["op"] in ("up", "down"):
        return "DPI Control", {"func": 2 if action["op"] == "up" else 3}
    if kind == "profile" and action["op"] in PROFILE_GUI:
        return PROFILE_GUI[action["op"]], {}
    raise NotSupported(f"Venus MMO buttons cannot do {act.describe(action)}")


def _pr28_entry(action: dict) -> bytes | None:
    """Records holtek_protocol on main cannot build yet (PR #28)."""
    if action["kind"] == "profile" and action["op"] == "up":
        return bytes((BTN_PROFILE_UP, 0, 0, 0))
    if action["kind"] == "profile" and action["op"] == "down":
        return bytes((BTN_PROFILE_DOWN, 0, 0, 0))
    if action["kind"] == "key" and action["mods"]:
        if action["mods"] & ~0x0F:
            raise NotSupported("Venus MMO key records take Ctrl, Shift, Alt and Win only")
        return bytes((BTN_KEY_COMBO, action["mods"], action["usage"], 0))
    return None


def _entry(action: dict) -> bytes:
    action = act.normalize(action)
    entry = _pr28_entry(action)
    if entry is None:
        try:
            entry = hp.build_button_entry(*_gui(action))
        except ValueError as exc:
            raise NotSupported(str(exc)) from None
    return entry


def decode_record(record: bytes) -> dict | None:
    """The action a button record encodes, or None if it is not canonical."""
    kind, high, code = record[0], record[1], record[2]
    if kind == BTN_PROFILE_UP:
        action = act.make("profile", op="up")
    elif kind == BTN_PROFILE_DOWN:
        action = act.make("profile", op="down")
    elif kind == BTN_KEY_COMBO:
        action = act.make("key", usage=code, mods=high)
    else:
        name, params = hp.button_action_to_gui(kind, code, type_hi=high)
        if name in GUI_MOUSE:
            action = act.make("mouse", button=GUI_MOUSE[name])
        elif name == "DPI Control" and params.get("func") in (2, 3):
            action = act.make("dpi", op="up" if params["func"] == 2 else "down")
        elif name == "Profile Switch":
            action = act.make("profile", op="cycle")
        elif name == "Fire Key":
            action = act.make("fire", count=params["repeat"])
        elif name == "Keyboard Key":
            action = act.make("key", usage=params["key"], mods=params.get("mod", 0))
        elif name == "Disabled":
            action = act.make("disabled")
        else:
            return None
    try:
        return action if _entry(action) == bytes(record) else None
    except DriverError:
        return None


def _session(groups: dict[int, list[tuple[bytes, str]]]) -> list[WriteStep]:
    """Write mode, each category's records and commit, exit, reset, reconnect wait."""
    if not any(groups.values()):
        return []
    steps = [WriteStep("feature", ENTER, "enter write mode"), WriteStep("delay", ms=10)]
    for category, commit, label in COMMITS:
        if groups[category]:
            for packet, text in groups[category]:
                steps += [WriteStep("feature", packet, text), WriteStep("delay", ms=8)]
            steps += [WriteStep("feature", commit, label), WriteStep("delay", ms=10)]
    return steps + [WriteStep("feature", EXIT, "exit write mode"), WriteStep("delay", ms=10),
                    WriteStep("feature", RESET, "reset: the mouse reloads its settings"),
                    WriteStep("delay", ms=2000, label="wait for the mouse to reconnect")]


class _Memory(hp.HoltekDevice):
    """holtek_protocol's readers (read_all_config, ...) over a QindaMouse transport."""

    def __init__(self, transport):
        super().__init__(b"")
        self._transport = transport
        self._dev = transport               # satisfies the parent's "open" checks

    def read_memory(self, addr: int, length: int) -> bytes:
        request = bytearray(16)
        request[0:5] = (hp.RID_SHORT, hp.CMD_READ, addr & 0xFF, addr >> 8 & 0xFF, length)
        self._transport.send_feature(bytes(request))
        self._transport.sleep(5)
        response = self._transport.get_feature(hp.RID_SHORT, 16)
        if len(response) < 8 + length:
            raise DriverError(f"Venus MMO: short read at 0x{addr:04x}")
        return bytes(response[8:8 + length])


@register
class HoltekDriver(Driver):
    family = "holtek"

    def __init__(self, spec, transport, gate=None, node=None):
        super().__init__(spec, transport, gate, node)
        self.unknown: dict[tuple[int, str], bytes] = {}
        self.dpi_colors: dict[int, list[int]] = {}
        self.light_modes: dict[int, int] = {}
        self._index = {b.id: int(b.driver["index"]) for b in spec.buttons}

    # Reading -------------------------------------------------------------------
    def read(self) -> MouseConfig:
        memory = _Memory(self.transport)
        zone = self.spec.zones[0].id if self.spec.zones else None
        self.unknown.clear()
        self.dpi_colors.clear()
        self.light_modes.clear()
        profiles, active = [], 0
        for profile in range(PROFILES):
            raw = hp.read_all_config(memory, profile=profile)
            active = raw["active_profile"]
            records = raw["raw_button_data"]
            buttons = {}
            for b in self.spec.buttons:
                index = self._index[b.id]
                record = bytes(records[2 + 4 * index:6 + 4 * index])
                action = decode_record(record)
                if action is None:
                    self.unknown[(profile, b.id)] = record
                    action = {"kind": "default"}
                buttons[b.id] = action
            dpi = None
            if raw["dpi_stages"]:
                self.dpi_colors[profile] = list(raw["dpi_colors"])
                dpi = DpiConfig([DpiStage(value) for value in raw["dpi_stages"]],
                                raw["dpi_stage_current"])
            lighting = {}
            led = raw["led"]
            if led and zone:
                mode = MODE_NAMES.get(led["mode"])
                if mode is None:
                    self.light_modes[profile] = led["mode"]
                    mode = "custom"
                lighting[zone] = ZoneState(mode, (led["r"], led["g"], led["b"]),
                                           led["brightness"], led["speed"])
            # F5 sets the polling rate, but no readable copy of it is known.
            profiles.append(ProfileConfig(buttons, dpi, None, lighting))
        return MouseConfig(profiles, min(active, PROFILES - 1), {}, {})

    # Planning --------------------------------------------------------------------
    def _button_packets(self, profile: int, button_id: str, action: dict) -> list[bytes]:
        index = self._index[button_id]
        if action["kind"] == "default":
            record = self.unknown.get((profile, button_id))
            if record is not None:             # restore exactly what was read
                return [_f3(_record_address(profile, index), record)]
            action = act.normalize(self.spec.button(button_id).default)
        entry = _pr28_entry(action)
        if entry is not None:
            return [_f3(_record_address(profile, index), entry)]
        try:
            return hp.build_write_packets(index, *_gui(action), profile=profile)
        except ValueError as exc:
            raise NotSupported(str(exc)) from None

    def _dpi_packets(self, profile: int, dpi: DpiConfig) -> list[bytes]:
        enabled = [s for s in dpi.stages if s.enabled]
        current = 0
        if 0 <= dpi.active < len(dpi.stages) and dpi.stages[dpi.active].enabled:
            current = sum(1 for s in dpi.stages[:dpi.active] if s.enabled)
        try:
            return hp.build_dpi_packets([s.x for s in enabled], profile=profile,
                                        current_stage=current,
                                        color_indices=self.dpi_colors.get(profile, []))
        except ValueError as exc:
            raise DriverError(f"Venus MMO: {exc}") from None

    def _led_packets(self, profile: int, state: ZoneState) -> list[bytes]:
        if state.mode == "custom" and profile in self.light_modes:
            mode = self.light_modes[profile]
        elif state.mode in MODE_BYTES:
            mode = MODE_BYTES[state.mode]
        else:
            raise NotSupported(f"Venus MMO has no {state.mode!r} lighting")
        return hp.build_led_packets(*state.color, mode, state.brightness, state.speed,
                                    profile=profile)

    def plan(self, old: MouseConfig, new: MouseConfig) -> list[WriteStep]:
        polling: list[WriteStep] = []
        groups: dict[int, list[tuple[bytes, str]]] = {0x02: [], 0x04: [], 0x08: []}
        for c in diff(old, new):
            where = f"profile {c.profile + 1}"
            if c.kind == "button":
                action = act.normalize(c.new)
                groups[0x02] += [(p, f"{where} {c.key}: {act.describe(action)}")
                                 for p in self._button_packets(c.profile, c.key, action)]
            elif c.kind == "dpi":
                groups[0x04] += [(p, f"{where} DPI") for p in self._dpi_packets(c.profile, c.new)]
            elif c.kind == "zone":
                groups[0x08] += [(p, f"{where} lighting: {c.new.mode}")
                                 for p in self._led_packets(c.profile, c.new)]
            elif c.kind == "polling":
                try:
                    packet = hp.build_polling_packet(c.new)
                except ValueError as exc:
                    raise NotSupported(str(exc)) from None
                polling += [WriteStep("feature", packet, f"polling {c.new} Hz"),
                            WriteStep("delay", ms=100)]
            elif c.kind == "active-profile":
                raise NotSupported("the Venus MMO changes profile with its profile button; "
                                   "writing the active profile is not decoded")
            elif c.kind == "macro":
                raise NotSupported("the Venus MMO has no known hardware macro format")
        return polling + _session(groups)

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
        for c in diff(old, new):
            if c.kind == "button" and c.new.get("kind") != "default":
                self.unknown.pop((c.profile, c.key), None)
        return steps

    # Backups and live status ---------------------------------------------------------
    def backup(self) -> dict:
        memory = _Memory(self.transport)
        data = b"".join(memory.read_memory(at, 8) for at in range(0, IMAGE_END, 8))
        return {"family": self.family, "start": 0, "data": data.hex()}

    def restore(self, image: dict) -> None:
        """Write back the 8-byte chunks of the writable records that differ."""
        self.gate.check(self.spec)
        data = _image_data(image, self.family, IMAGE_END)
        current = bytes.fromhex(self.backup()["data"])
        groups: dict[int, list[tuple[bytes, str]]] = {0x02: [], 0x04: [], 0x08: []}

        def chunks(category: int, start: int, end: int) -> None:
            for at in range(start, end, 8):
                piece = data[at:min(at + 8, end)]
                if piece != current[at:at + len(piece)]:
                    groups[category].append((_f3(at, piece), f"restore 0x{at:04x}"))

        for base in hp.PROFILE_BASE_ADDRS:
            chunks(0x04, base, base + 0x40)               # DPI header and ten entries
            chunks(0x02, base + 0x40, base + 0x40 + 82)   # button count and 20 records
        chunks(0x08, hp.ADDR_LED_PROFILE[0], hp.ADDR_LED_PROFILE[-1] + 8)
        self.execute(_session(groups))

    def status(self) -> dict:
        memory = _Memory(self.transport)
        active = min(memory.read_active_profile(), PROFILES - 1)
        return {"active_profile": active, "dpi_stage": memory.read_current_dpi_stage(active)}
