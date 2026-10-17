"""Corsair driver: the NXP ("Nxp2000") and Bragi mice of iCUE 4.33.

The protocols and vendor-software addresses are in docs/protocols/corsair.md.
Transport choices follow indexed vendor USB protocol strings and HID report
sizes. Unsupported profile/action operations are refused individually.

NXP mice (iCUE's LegacyProtocols.dll) take 64-byte messages on the vendor
collection (usage page 0xffc2), sent as unnumbered HID reports (report id 0,
then the message): byte 0 is the message type, 07 set and 0e get. Firmware
"P00" uses feature reports (usage 2); "P04"/"P05" write output reports
(usage 4) and answer with input reports (usage 3) that echo the request.

iCUE never reads an NXP mouse's settings back: it writes DPI, polling and
the stored LED colours with storage byte 01 ("permanent") and keeps its own
copy. ``read`` therefore reports the model's factory DPI stages
from the iCUE device manifest (``info["assumed"]`` says so) and no polling
rate, and ``plan`` rewrites every DPI record, the enabled-stage mask and the
current stage with authoritative hidden state. Without it, only edited stage
records/current-stage selection are written; mask changes are refused. Unread
lighting is unknown. NXP mice with hardware profiles keep DPI, lighting and buttons in
profile files that are not decoded; their specs offer the polling rate only.

Bragi mice (iCUE.dll ``bragiprotocol``) use usage page 0xff42, usage 1.
USB string 5 selects report IDs and compact/extended headers; report lengths
come from the actual descriptor. A compact request starts ``08|address, command``; the answer
``address|error<<4, command, status``. Settings are properties: GetProperty
(02) and SetProperty (01) with a 16-bit property id and a 4-byte value. The
stored DPI stages, their colours, the enabled-stage mask, the current stage
and the polling rate are all properties, so ``read`` reports what the mouse
holds and ``plan`` sets only the properties that changed. Behind a wireless
receiver the mouse is a subdevice (address 1-7) found through the receiver's
ConnectedSubdevicesBitmap and each subdevice's UsbPid.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .. import actions as act
from ..diff import diff
from ..driver import Driver, DriverError, NotSupported, WriteStep, register
from ..model import DpiConfig, DpiStage, MouseConfig, ProfileConfig, ZoneState
from ..transport import TransportError

# --- NXP (LegacyProtocols.dll) ------------------------------------------------
NXP_PAGE = 0xFFC2
NXP_LEN = 64                      # NxpReport::build: 0x40-byte message, type byte first
NXP_SET, NXP_GET = 0x07, 0x0E     # nxp_msg::"ReportId" SetFeature / GetFeature (message types)
CMD_GET_DEVICE_INFO = 0x01
CMD_SET_POLLING = 0x0A
CMD_MOUSE = 0x13                  # MousePerformanceAsFunc
SUB_CURRENT_DPI = 0x02
SUB_ENABLED_DPI = 0x05
DPI_SUBS = (0xD1, 0xD2, 0xD3, 0xD4, 0xD5, 0xD0)      # stages 1-5, then the sniper stage
DPI_INDEX = (1, 2, 3, 4, 5, 0)                        # the stage number SUB_CURRENT_DPI takes
PERMANENT = 0x01                                      # DeviceStorageMode 1 (hardware storage)
NXP_POLLING = {125: 8, 250: 4, 500: 2, 1000: 1}       # interval in ms
NXP_LEDS = {"MouseFrontLed": 0x10, "MouseLogoLed": 0x11, "MouseScrollLed": 0x12,
            "MouseSideLed": 0x13}                     # stored-colour sub-commands
# Commands this driver never sends (see the protocol document): ResetDevice 02,
# SetFactoryDefault 0b, EraseStorage 0c, ReadWriteStorage 0d, firmware update.


def nxp_message(kind: int, command: int, payload: bytes | list = b"") -> bytes:
    """A 64-byte NXP message: type (07 set, 0e get), command, arguments."""
    if len(payload) > NXP_LEN - 2:
        raise DriverError("NXP payload exceeds its 64-byte message")
    message = bytearray(NXP_LEN)
    message[0], message[1] = kind, command
    message[2:2 + len(payload)] = bytes(payload)
    return bytes(message)


def nxp_report(kind: int, command: int, payload: bytes | list = b"") -> bytes:
    """The hidraw report: report number 0 (unnumbered), then the message."""
    return b"\x00" + nxp_message(kind, command, payload)


# --- Bragi (iCUE.dll bragiprotocol) ---------------------------------------------
BRAGI_LEN = 64                    # default for pure codec examples, not live selection
BRAGI_REPLY = 0x08                # header bit 3: "reply expected" (writer 0x181537e90)
BRAGI_SET, BRAGI_GET = 0x01, 0x02  # bragiprotocol::CommandId SetProperty / GetProperty
BRAGI_TIMEOUT_MS = 750            # QindaMouse conservative timeout policy; vendor options vary
P_POLLING = 0x01                  # bragiprotocol::PropertyId
P_BATTERY_LEVEL = 0x0F            # per mille
P_USB_PID = 0x12
P_FIRMWARE = 0x13                 # major, minor, build (u16)
P_CURRENT_STAGE = 0x1E            # CurrentStoredMouseSensorResolutionStageIndex, 0-based
P_ENABLED_STAGES = 0x1F           # bit n = stage n + 1, bit 31 = sniper
P_SUBDEVICES = 0x36               # ConnectedSubdevicesBitmap; routing offset not assumed
BRAGI_POLLING = (125, 250, 500, 1000, 2000, 4000, 8000)   # value = position + 1
BRAGI_STATUS = {1: "invalid argument", 2: "insufficient buffer size", 3: "invalid state",
                4: "command not supported", 5: "property not supported",
                6: "invalid device address", 7: "hardware error", 9: "invalid operation",
                10: "invalid firmware file"}
BRAGI_ERROR = {1: "device is busy", 15: "malformed report"}
# Commands this driver never sends: ResetDefault 0f, ApplyFirmware 10/16,
# CalibrationControl 0a, PairingControl 11, CreateFile/RemoveFile/OpenFile and
# the buffer commands 05-09, and SetProperty OperatingMode 03 (bootloader modes).


def stage_props(stage: int) -> tuple[int, int, int, int]:
    """Stage n (0-based): single DPI, X, Y and colour property (table 0x1828a9a98)."""
    return 0x18 + stage, 0x23 + 2 * stage, 0x24 + 2 * stage, 0x2F + stage


@dataclass(frozen=True)
class BragiFraming:
    extended: bool = False
    numbered: bool = False
    input_size: int = BRAGI_LEN
    output_size: int = BRAGI_LEN

    @property
    def header_size(self):
        return 3 if self.extended else 2

    def message(self, address, command, payload=b""):
        limit = 127 if self.extended else 7
        if not 0 <= address <= limit or not 0 <= command < 128:
            raise DriverError("invalid Bragi command address or id")
        header = bytes((address, 1, command)) if self.extended else bytes((8 | address, command))
        if len(header) + len(payload) > self.output_size:
            raise DriverError("Bragi payload exceeds the descriptor's output report")
        return (header + bytes(payload)).ljust(self.output_size, b"\x00")

    def report(self, address, command, payload=b""):
        # iCUE.dll 0x180c52a70: R flag chooses output report 2; reply is report 1.
        return bytes((2 if self.numbered else 0,)) + self.message(address, command, payload)


def bragi_framing(transport, node=None) -> BragiFraming:
    """Select BPnn[+RH] from USB string 5 and report sizes from HID caps."""
    from ..hidraw import report_sizes
    expected = (node.vid, node.pid) if node is not None else None
    try:
        version = transport.get_string_descriptor(5, expected=expected)
    except (AttributeError, TransportError) as exc:
        raise NotSupported(f"cannot select Bragi transport: {exc}") from None
    parsed = re.fullmatch(r"BP[0-9]{2}(?:\+([RH]*))?", version)
    if not parsed:
        raise NotSupported(f"unsupported Bragi protocol string {version!r}")
    flags = parsed.group(1) or ""
    try:
        sizes = report_sizes(getattr(node, "report_descriptor", b""))
    except ValueError as exc:
        raise NotSupported(f"invalid Bragi report descriptor: {exc}") from None
    numbered = "R" in flags
    inputs, outputs = sizes["input"], sizes["output"]
    input_size, output_size = inputs.get(int(numbered)), outputs.get(2 if numbered else 0)
    header = 3 if "H" in flags else 2
    if input_size is None or output_size is None or input_size < header + 5 or output_size < header + 6:
        raise NotSupported("Bragi command report sizes/IDs do not match its protocol string")
    return BragiFraming("H" in flags, numbered, input_size, output_size)


def bragi_message(address: int, command: int, payload: bytes | list = b"") -> bytes:
    return BragiFraming().message(address, command, payload)


def bragi_report(address: int, command: int, payload: bytes | list = b"") -> bytes:
    """The hidraw report: report number 0 (unnumbered), then the message."""
    return BragiFraming().report(address, command, payload)


def bragi_get(address: int, prop: int, framing=None) -> bytes:
    return (framing or BragiFraming()).report(address, BRAGI_GET, prop.to_bytes(2, "little"))


def bragi_set(address: int, prop: int, value: int | bytes, framing=None) -> bytes:
    if not isinstance(value, int) and len(value) > 4:
        raise DriverError("Bragi scalar properties contain exactly four value bytes")
    raw = value.to_bytes(4, "little") if isinstance(value, int) else bytes(value).ljust(4, b"\x00")
    return (framing or BragiFraming()).report(address, BRAGI_SET, prop.to_bytes(2, "little") + raw)


class BragiStatus(DriverError):
    """A Bragi request the mouse answered with a non-zero status."""

    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


def bragi_exchange(transport, request: bytes, timeout_ms: int = BRAGI_TIMEOUT_MS) -> bytes:
    """Write one request; return the answer's status and data (bytes 2 on)."""
    framing = getattr(transport, "corsair_framing", BragiFraming())
    address = request[1] if framing.extended else request[1] & 7
    command = request[framing.header_size]
    transport.drain()
    transport.write(request)
    for _ in range(3):
        reply = bytes(transport.read(framing.input_size + int(framing.numbered), timeout_ms))
        if framing.numbered:
            if not reply or reply[0] != 1:
                continue
            reply = reply[1:]
        header = framing.header_size
        if len(reply) < header + 1:
            continue
        reply_address = reply[0] if framing.extended else reply[0] & 7
        if reply_address != address or reply[header - 1] != command:
            continue
        error = reply[1] if framing.extended else reply[0] >> 4
        if error:
            raise DriverError(f"Bragi command 0x{command:02x}: "
                              f"{BRAGI_ERROR.get(error, f'error {error}')}")
        if reply[header]:
            raise BragiStatus(f"Bragi command 0x{command:02x}: "
                              f"{BRAGI_STATUS.get(reply[header], f'status {reply[header]}')}", reply[header])
        return reply[header:]
    raise DriverError(f"no answer to Bragi command 0x{command:02x}")


def bragi_value(transport, address: int, prop: int) -> bytes:
    """GetProperty: the 4 value bytes after the status byte."""
    data = bragi_exchange(transport, bragi_get(address, prop, getattr(transport, "corsair_framing", None)))
    if len(data) < 5:
        raise DriverError(f"short answer to property 0x{prop:02x}")
    return data[1:5]


def subdevice_pids(transport) -> dict[int, int]:
    """Address -> USB PID of every subdevice a receiver reports as connected."""
    bitmap = int.from_bytes(bragi_value(transport, 0, P_SUBDEVICES), "little")
    found = {}
    # The bitmap-to-address offset was not established by the old codec.
    # Identify valid routes by the addressed read itself instead of guessing
    # that bitmap bit n is address n. These are read-only property requests.
    framing = getattr(transport, "corsair_framing", BragiFraming())
    limit = 32 if framing.extended else 7
    for address in range(1, limit + 1) if bitmap else ():
        try:
            found[address] = int.from_bytes(
                bragi_value(transport, address, P_USB_PID)[:2], "little")
        except BragiStatus as exc:
            if exc.status in (4, 5, 6):
                continue
            raise
    return found


def _bcd(value: int) -> int:
    return int(f"{value:x}") if all(c in "0123456789" for c in f"{value:x}") else value


def nxp_version(raw: int) -> str:
    """The firmware version FUN_1800ecca0 prints: BCD major.minor."""
    return f"{_bcd(raw >> 8)}.{_bcd(raw & 0xFF):02d}"


def _hex_rgb(text: str) -> tuple[int, int, int]:
    text = text.lstrip("#")
    return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))


@register
class CorsairDriver(Driver):
    family = "corsair"
    features = frozenset({"battery"})  # queried only on manifest battery-capable models
    unavailable_features = frozenset({
        "software-macros", "app-profiles", "action:text", "action:command",
        "action:host-macro", "action:launch"})
    timeout_ms = 500

    def __init__(self, spec, transport, gate=None, node=None):
        super().__init__(spec, transport, gate, node)
        self.protocol = spec.driver.get("protocol", "nxp")
        self.address: int | None = None          # Bragi: 0 wired, nonzero receiver route
        self.stored: dict[int, bytes] = {}       # Bragi: property -> value as last read/set
        self._transport_ready = False
        self._nxp_output = False

    def _init_transport(self):
        if self._transport_ready:
            return
        if self.protocol == "bragi":
            self.transport.corsair_framing = bragi_framing(self.transport, self.node)
        elif self.protocol == "nxp":
            expected = (self.node.vid, self.node.pid) if self.node is not None else None
            try:
                version = self.transport.get_string_descriptor(4, expected=expected)
            except (AttributeError, TransportError) as exc:
                raise NotSupported(f"cannot select NXP transport: {exc}") from None
            parsed = re.fullmatch(r"P([0-9]+)", version)
            if not parsed or int(parsed.group(1)) not in (0, 4, 5):
                raise NotSupported(f"unsupported NXP protocol string {version!r}")
            self._nxp_output = int(parsed.group(1)) in (4, 5)
        else:
            raise NotSupported(f"{self.spec.name}: unknown protocol {self.protocol!r}")
        self._transport_ready = True

    # Receivers -----------------------------------------------------------------
    @classmethod
    def probe(cls, node, transport, candidates):
        """Bragi receivers: ConnectedSubdevicesBitmap, then each subdevice's UsbPid."""
        try:
            transport.corsair_framing = bragi_framing(transport, node)
        except NotSupported:
            return []       # Unknown framing must not identify every receiver candidate.
        pids = set(subdevice_pids(transport).values())
        return [s for s in candidates
                if any(u.pid in pids for u in s.usb if not u.receiver)]

    # NXP transport -----------------------------------------------------------
    @property
    def nxp_output(self) -> bool:
        """True for P04/P05 firmware: output reports out, input reports back."""
        self._init_transport()
        return self._nxp_output

    def _nxp_step(self, command: int, payload, label: str) -> WriteStep:
        report = nxp_report(NXP_SET, command, payload)
        return WriteStep("output" if self.nxp_output else "feature", report, label)

    def _nxp_get(self, command: int, payload=b"") -> bytes:
        """Send a 0e request; return the 64-byte reply message."""
        request = nxp_report(NXP_GET, command, payload)
        t = self.transport
        if not self.nxp_output:
            t.send_feature(request)
            reply = bytes(t.get_feature(0, NXP_LEN + 1))[1:]   # report number 0 first
            if len(reply) < 12:
                raise DriverError(f"{self.spec.name}: short reply to command 0x{command:02x}")
            return reply
        echo = request[1:].rstrip(b"\x00")
        t.drain()
        t.write(request)
        for _ in range(3):                      # sendGetReport reads up to three replies
            reply = bytes(t.read(NXP_LEN, self.timeout_ms))
            if reply[:len(echo)] == echo:
                return reply
        raise DriverError(f"{self.spec.name}: no reply to command 0x{command:02x}")

    # Bragi transport ---------------------------------------------------------
    def _bragi_address(self) -> int:
        """0 for a mouse on its own cable; its subdevice address behind a receiver."""
        self._init_transport()
        if self.address is not None:
            return self.address
        node = self.node
        receiver = node is not None and any(
            u.receiver and (u.vid, u.pid) == (node.vid, node.pid) for u in self.spec.usb)
        if not receiver:
            self.address = 0
            return 0
        own = {u.pid for u in self.spec.usb if not u.receiver}
        for address, pid in sorted(subdevice_pids(self.transport).items()):
            if pid in own:
                self.address = address
                return address
        raise DriverError(f"{self.spec.name} is not connected to this receiver; "
                          "switch it on or pair it with the receiver")

    def _get(self, prop: int) -> bytes:
        value = bragi_value(self.transport, self._bragi_address(), prop)
        self.stored[prop] = value
        return value

    def _try_get(self, prop: int) -> bytes | None:
        try:
            return self._get(prop)
        except BragiStatus as exc:
            if exc.status == 5:  # PropertyNotSupported, not hardware/state/argument errors.
                self.stored.pop(prop, None)
                return None
            raise

    def _bragi_step(self, prop: int, value: int | bytes, label: str) -> WriteStep:
        if self.address is None:
            raise DriverError(f"{self.spec.name}: read the mouse before planning a write")
        if prop not in self.stored:
            raise NotSupported(f"{self.spec.name}: property 0x{prop:02x} was not successfully read")
        raw = value.to_bytes(4, "little") if isinstance(value, int) else bytes(value)
        return WriteStep("output", bragi_set(self.address, prop, raw, self.transport.corsair_framing), label,
                         args=(prop, raw))

    # Reading -------------------------------------------------------------------
    def read(self) -> MouseConfig:
        self._init_transport()
        if self.protocol == "bragi":
            return self._bragi_read()
        if self.protocol != "nxp":
            raise NotSupported(f"{self.spec.name}: unknown protocol {self.protocol!r}")
        info = {}
        reply = self._nxp_get(CMD_GET_DEVICE_INFO)
        first = int.from_bytes(reply[8:10], "little")
        second = int.from_bytes(reply[10:12], "little")
        # LegacyProtocols.dll0x18006c3e0: the sole nonzero version is the
        # second result; offset6 is used only if both primary words are zero.
        firmware = first if first and second else 0
        bootloader = second if first and second else first or second or int.from_bytes(
            reply[6:8], "little")
        if firmware:
            info["firmware"] = nxp_version(firmware)
        if bootloader:
            info["bootloader"] = nxp_version(bootloader)
        if self.spec.dpi:
            info["assumed"] = ("DPI: factory presets from the host manifest; current DPI, "
                               "sniper enable state, axis independence, lighting and polling "
                               "are unknown (NXP does not read stored settings)")
        return MouseConfig([self._factory_profile()], 0, {}, info)

    def _factory_profile(self) -> ProfileConfig:
        d = self.spec.driver.get("factory", {})
        dpi = None
        if self.spec.dpi and d.get("dpi"):
            stages = [DpiStage(x, None if y == x else y, _hex_rgb(c) if c else None, on)
                      for x, y, c, on in d["dpi"]][:self.spec.dpi.stages]
            dpi = DpiConfig(stages, min(d.get("dpi_active", 0), len(stages) - 1))
        buttons = {b.id: act.normalize(b.default) for b in self.spec.buttons}
        return ProfileConfig(buttons, dpi, None, {})  # Unread lighting is unknown.

    def _bragi_read(self) -> MouseConfig:
        self.stored.clear()
        info = {}
        firmware = self._try_get(P_FIRMWARE)
        if firmware:
            build = int.from_bytes(firmware[2:4], "little")
            info["firmware"] = f"{firmware[0]}.{firmware[1]}.{build}"
        if self.address:
            info["receiver"] = f"subdevice {self.address}"
        dpi = None
        if self.spec.dpi:
            xy = self.spec.driver.get("xy_properties", False)
            mask = int.from_bytes(self._get(P_ENABLED_STAGES), "little")
            stages = []
            for n in range(self.spec.dpi.stages):
                single, px, py, pc = stage_props(n)
                if xy:
                    x = int.from_bytes(self._get(px)[:2], "little")
                    y = int.from_bytes(self._get(py)[:2], "little")
                else:
                    x = y = int.from_bytes(self._get(single)[:2], "little")
                colour = self._try_get(pc)
                stages.append(DpiStage(x, None if y == x else y,
                                       (colour[2], colour[1], colour[0]) if colour else None,
                                       bool(mask >> n & 1)))
            current = self._get(P_CURRENT_STAGE)[0]
            if current >= len(stages):
                raise DriverError(f"{self.spec.name}: invalid current DPI stage {current}")
            dpi = DpiConfig(stages, current)
        polling = None
        if self.spec.polling:
            index = self._get(P_POLLING)[0]
            if 1 <= index <= len(BRAGI_POLLING):
                polling = BRAGI_POLLING[index - 1]
        buttons = {b.id: act.normalize(b.default) for b in self.spec.buttons}
        info.update(self._battery())
        return MouseConfig([ProfileConfig(buttons, dpi, polling, {})], 0, {}, info)

    def _battery(self) -> dict:
        if not self.spec.driver.get("battery"):
            return {}
        level = self._try_get(P_BATTERY_LEVEL)
        if level is None:
            return {}
        return {"battery": min(100, int.from_bytes(level[:2], "little") // 10)}

    # Planning --------------------------------------------------------------------
    def _nxp_dpi_steps(self, dpi: DpiConfig, state: dict, old: DpiConfig | None = None) -> list[WriteStep]:
        """CommitDpis order; preserve unknown records/mask on ordinary stage edits.

        A full mask rewrite requires authoritative sniper state. Production
        edits can replace explicit stage records without rewriting that mask.
        """
        if self.spec.dpi is None:
            raise NotSupported(f"{self.spec.name}: hardware-profile DPI files are not decoded")
        slots = self.spec.dpi.stages
        enabled = [i for i, s in enumerate(dpi.stages) if s.enabled]
        if not 1 <= len(dpi.stages) <= slots or not enabled:
            raise DriverError(f"{self.spec.name} stores 1-{slots} DPI stages")
        if isinstance(dpi.active, bool) or not isinstance(dpi.active, int) or dpi.active not in enabled:
            raise DriverError("the active DPI stage must exist and be enabled")
        sniper = state.get("sniper_enabled")
        independent = state.get("independent_xy")
        known = isinstance(sniper, bool) and isinstance(independent, list) and \
                len(independent) >= len(dpi.stages) and all(isinstance(v, bool) for v in independent)
        if not known:
            if old is None or len(old.stages) != len(dpi.stages) or \
                    [s.enabled for s in old.stages] != [s.enabled for s in dpi.stages]:
                raise NotSupported(f"{self.spec.name}: changing the enabled-stage mask requires "
                                   "the current sniper enable state, which NXP cannot read")
            # A stage record explicitly replaces its X/Y/colour values. Its
            # independent flag is represented by an explicit Y value, even
            # when the two coordinates are equal. Other records and the mask
            # remain untouched; no hidden sniper state is guessed.
            independent = [s.y is not None for s in dpi.stages]
            sniper = False  # unused: no mask will be sent
        if not isinstance(sniper, bool) or not isinstance(independent, list) or \
                len(independent) < len(dpi.stages) or \
                any(not isinstance(v, bool) for v in independent):
            raise NotSupported(f"{self.spec.name}: current sniper enable and axis independence "
                               "must be known before rewriting DPI stages")
        steps, mask = [], int(sniper)
        for slot, stage in enumerate(dpi.stages):
            x = stage.x
            y = stage.y if stage.y is not None else x
            d = self.spec.dpi
            if any(isinstance(v, bool) or not isinstance(v, int) or not d.min <= v <= d.max or
                   (v - d.min) % d.step for v in (x, y)):
                raise DriverError(f"DPI must be {d.min}-{d.max} in steps of {d.step}")
            if (x != y or independent[slot]) and not d.per_axis:
                raise NotSupported(f"{self.spec.name} stores one DPI value for both axes")
            if known or stage != old.stages[slot]:
                colour = stage.color or (0, 0, 0)
                steps.append(self._nxp_step(
                    CMD_MOUSE, [DPI_SUBS[slot], PERMANENT, int(independent[slot] or x != y),
                                x & 0xFF, x >> 8,
                                y & 0xFF, y >> 8, *colour], f"DPI stage {slot + 1}: {x}"))
            if stage.enabled:
                mask |= 1 << (slot + 1)
        if known:
            steps.append(self._nxp_step(CMD_MOUSE, [SUB_ENABLED_DPI, PERMANENT, mask],
                                        f"DPI stages enabled 0x{mask:02x}"))
        active = dpi.active
        if known or old.active != active:
            steps.append(self._nxp_step(CMD_MOUSE, [SUB_CURRENT_DPI, PERMANENT, DPI_INDEX[active]],
                                        f"DPI stage {active + 1} active"))
        return steps

    def _nxp_zone_step(self, zone_id: str, state: ZoneState) -> WriteStep:
        if state.mode not in ("steady", "off"):
            raise NotSupported(f"{self.spec.name} stores a steady colour only")
        led = self.spec.driver.get("leds", {}).get(zone_id)
        if led not in NXP_LEDS:
            raise NotSupported(f"{self.spec.name}: no stored colour for {zone_id}")
        colour = state.color if state.mode == "steady" else (0, 0, 0)
        if state.mode == "steady" and state.brightness < 100:
            colour = tuple(round(c * state.brightness / 100) for c in colour)
        return self._nxp_step(CMD_MOUSE, [NXP_LEDS[led], PERMANENT, *colour],
                              f"{zone_id}: {state.mode}")

    def _bragi_dpi_steps(self, old: DpiConfig | None, new: DpiConfig) -> list[WriteStep]:
        """Changed stage values and colours, then the mask, then the current stage.

        The order of iCUE's CommitDpis (0x180c23620, 0x180c23410) and
        SetCurrentDpiIndex (property 1e). Mask bits this driver does not show
        (the sniper stage, bit 31) keep their stored value.
        """
        d = self.spec.dpi
        enabled = [i for i, s in enumerate(new.stages) if s.enabled]
        if not 1 <= len(new.stages) <= d.stages or not enabled:
            raise DriverError(f"{self.spec.name} stores 1-{d.stages} DPI stages")
        if isinstance(new.active, bool) or not isinstance(new.active, int) or new.active not in enabled:
            raise DriverError("the active DPI stage must exist and be enabled")
        if P_ENABLED_STAGES not in self.stored:
            raise DriverError(f"{self.spec.name}: read the mouse before planning a write")
        xy = self.spec.driver.get("xy_properties", False)
        before = old.stages if old else []
        steps = []
        for n, stage in enumerate(new.stages):
            x, y = stage.x, stage.y if stage.y is not None else stage.x
            if any(isinstance(v, bool) or not isinstance(v, int) or not d.min <= v <= d.max or
                   (v - d.min) % d.step for v in (x, y)):
                raise DriverError(f"DPI must be {d.min}-{d.max} in steps of {d.step}")
            if x != y and not d.per_axis:
                raise NotSupported(f"{self.spec.name} requires equal X and Y DPI")
            was = before[n] if n < len(before) else None
            ox = was.x if was else None
            oy = (was.y if was.y is not None else was.x) if was else None
            single, px, py, pc = stage_props(n)
            if xy and not d.per_axis:
                # The swapped-axis workaround is unresolved for M65 Ultra.
                # Equal coordinates in both fields avoid guessing its axis order.
                if x != ox or y != oy:
                    steps.append(self._bragi_step(px, x, f"DPI stage {n + 1} X: {x}"))
                    steps.append(self._bragi_step(py, y, f"DPI stage {n + 1} Y: {y}"))
            elif xy:
                if x != ox:
                    steps.append(self._bragi_step(px, x, f"DPI stage {n + 1} X: {x}"))
                if y != oy:
                    steps.append(self._bragi_step(py, y, f"DPI stage {n + 1} Y: {y}"))
            else:
                if x != y:
                    raise NotSupported(f"{self.spec.name} stores one DPI value for both axes")
                if x != ox:
                    steps.append(self._bragi_step(single, x, f"DPI stage {n + 1}: {x}"))
            if stage.color is not None and stage.color != (was.color if was else None):
                r, g, b = stage.color
                steps.append(self._bragi_step(pc, bytes((b, g, r, 0)),
                                              f"DPI stage {n + 1} colour #{r:02x}{g:02x}{b:02x}"))
        stored = int.from_bytes(self.stored[P_ENABLED_STAGES], "little")
        mask = stored & ~((1 << d.stages) - 1)
        for n in enabled:
            mask |= 1 << n
        if mask != stored:
            steps.append(self._bragi_step(P_ENABLED_STAGES, mask, f"DPI stages enabled 0x{mask:x}"))
        active = new.active
        if old is None or old.active != active:
            steps.append(self._bragi_step(P_CURRENT_STAGE, active,
                                          f"DPI stage {active + 1} active"))
        return steps

    def plan(self, old: MouseConfig, new: MouseConfig) -> list[WriteStep]:
        steps: list[WriteStep] = []
        for c in diff(old, new):
            if c.kind == "dpi":
                steps += (self._bragi_dpi_steps(c.old, c.new) if self.protocol == "bragi"
                          else self._nxp_dpi_steps(c.new, old.info.get("nxp_dpi_state", {}), c.old))
            elif c.kind == "polling":
                if c.new not in self.spec.polling:
                    raise NotSupported(f"{self.spec.name} cannot poll at {c.new} Hz")
                if self.protocol == "bragi":
                    steps.append(self._bragi_step(P_POLLING, BRAGI_POLLING.index(c.new) + 1,
                                                  f"polling {c.new} Hz"))
                else:
                    steps.append(self._nxp_step(CMD_SET_POLLING, [0, 0, NXP_POLLING[c.new]],
                                                f"polling {c.new} Hz"))
            elif c.kind == "zone":
                if self.protocol == "bragi":
                    raise NotSupported(f"{self.spec.name}: hardware lighting is not decoded")
                steps.append(self._nxp_zone_step(c.key, c.new))
            elif c.kind == "button":
                raise NotSupported(f"{self.spec.name}: button records are not decoded")
            elif c.kind == "macro":
                raise NotSupported(f"{self.spec.name}: onboard macros are not decoded")
            elif c.kind == "active-profile":
                raise NotSupported(f"{self.spec.name}: profile switching is not decoded")
            else:
                raise NotSupported(f"{self.spec.name}: {c.kind} is not decoded")
        if self.protocol == "nxp":
            # ReportOptions interval10 in host builders; waiting the full
            # interval after each command is conservative versus its elapsed clock.
            return [item for step in steps for item in
                    (step, WriteStep("delay", ms=10, label="NXP command interval"))]
        return steps

    def warnings(self, old: MouseConfig, new: MouseConfig) -> list[str]:
        if self.protocol != "nxp" or not any(c.kind == "dpi" for c in diff(old, new)):
            return []
        return ["The mouse cannot report its DPI settings. Edited stage records replace their "
                "stored X/Y and colour values as shown; unedited stages and the unknown "
                "sniper enable bit are preserved. Initial values are manifest factory presets."]

    # Writing ---------------------------------------------------------------------
    def execute(self, steps, progress=None) -> None:
        self.gate.check(self.spec)
        steps = list(steps)
        for index, step in enumerate(steps):
            if progress:
                progress(index, len(steps), step.label)
            try:
                self._send(step)
            except (TransportError, DriverError) as exc:
                if index:
                    raise DriverError(f"{exc}. Earlier writes are stored; read the mouse "
                                      "again before retrying.") from None
                raise

    def _send(self, step: WriteStep) -> None:
        if self.protocol != "bragi" or step.op != "output":
            super()._send(step)
            return
        bragi_exchange(self.transport, step.data)
        if step.args:
            prop, raw = step.args
            self.stored[prop] = bytes(raw)

    # Backups ---------------------------------------------------------------------
    def backup(self) -> dict | None:
        """Bragi: the stored properties as read (DPI stages, colours, mask, polling)."""
        if self.protocol != "bragi" or not self.stored:
            return None
        writable = self._writable()
        return {"family": self.family, "protocol": "bragi",
                "properties": {f"{p:02x}": v.hex() for p, v in sorted(self.stored.items())
                               if p in writable}}

    def _writable(self) -> set[int]:
        props = {P_POLLING} if self.spec.polling else set()
        if self.spec.dpi:
            props |= {P_ENABLED_STAGES, P_CURRENT_STAGE}
            for n in range(self.spec.dpi.stages):
                single, px, py, pc = stage_props(n)
                props |= {px, py, pc} if self.spec.driver.get("xy_properties") else {single, pc}
        return props & self.stored.keys()

    def restore(self, image: dict) -> None:
        self.gate.check(self.spec)  # Before receiver discovery or any other I/O.
        if self.protocol != "bragi" or image.get("protocol") != "bragi":
            raise NotSupported(f"{self.family}: this backup cannot be restored")
        writable = self._writable()
        self._bragi_address()
        saved = {}
        for key, value in image.get("properties", {}).items():
            prop, raw = int(key, 16), bytes.fromhex(value)
            if prop not in writable or len(raw) != 4:
                raise NotSupported(f"{self.family}: backup property {key} is not restorable")
            saved[prop] = raw
        if self.spec.dpi:
            d = self.spec.dpi
            if not {P_CURRENT_STAGE, P_ENABLED_STAGES} <= self.stored.keys():
                raise NotSupported(f"{self.spec.name}: read the complete DPI state before restore")
            for n in range(d.stages):
                single, px, py, pc = stage_props(n)
                numeric = (px, py) if self.spec.driver.get("xy_properties") else (single,)
                for prop in numeric:
                    if prop in saved:
                        value = int.from_bytes(saved[prop], "little")
                        if not d.min <= value <= d.max or (value - d.min) % d.step:
                            raise NotSupported(f"{self.spec.name}: backup DPI is outside model limits")
                if pc in saved and saved[pc][3] != 0:
                    raise NotSupported(f"{self.spec.name}: backup colour has unknown reserved bits")
                if self.spec.driver.get("xy_properties") and not d.per_axis and \
                        (px in saved or py in saved):
                    if px not in saved or py not in saved or saved[px] != saved[py]:
                        raise NotSupported(f"{self.spec.name}: restore requires equal paired X/Y values")
            current = int.from_bytes(saved.get(P_CURRENT_STAGE, self.stored[P_CURRENT_STAGE]), "little")
            mask = int.from_bytes(saved.get(P_ENABLED_STAGES, self.stored[P_ENABLED_STAGES]), "little")
            if current >= d.stages or not mask & (1 << current):
                raise NotSupported(f"{self.spec.name}: backup has no enabled active DPI stage")
        if P_POLLING in saved:
            rate = int.from_bytes(saved[P_POLLING], "little")
            if not 1 <= rate <= len(BRAGI_POLLING) or BRAGI_POLLING[rate - 1] not in self.spec.polling:
                raise NotSupported(f"{self.spec.name}: backup polling is outside model limits")
        # iCUE's order: each stage's values then its colour; mask, current, polling.
        last = (P_ENABLED_STAGES, P_CURRENT_STAGE, P_POLLING)
        order = []
        if self.spec.dpi:
            for n in range(self.spec.dpi.stages):
                single, px, py, pc = stage_props(n)
                stage = (px, py, pc) if self.spec.driver.get("xy_properties") else (single, pc)
                order.extend(p for p in stage if p in saved)
        order.extend(p for p in last if p in saved)
        self.execute([self._bragi_step(p, saved[p], f"property 0x{p:02x}") for p in order])

    # Live information ----------------------------------------------------------------
    def status(self) -> dict:
        if self.protocol != "bragi":
            return {}
        out = self._battery()
        if self.spec.dpi:
            stage = self._try_get(P_CURRENT_STAGE)
            if stage is not None:
                if stage[0] >= self.spec.dpi.stages:
                    raise DriverError(f"{self.spec.name}: invalid current DPI stage {stage[0]}")
                out["dpi_stage"] = stage[0]
        return out
