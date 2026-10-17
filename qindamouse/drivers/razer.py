"""Razer driver: wireless mice on the cable or their HyperSpeed receiver (USB 1532).

The protocol is docs/protocols/razer.md. It was decoded from Razer's firmware
updaters: the framing and transfer loop from FWUpdaterDLL.dll, and the
device side from the mouse and receiver firmware images the updaters carry
in DeviceUpdater.resources (Intel HEX).

Every exchange is one 90-byte feature report without a report ID on USB
interface 0, the boot mouse (91 bytes on hidraw, which puts the ID 0 in
front). The host sends the request with SET_REPORT and polls GET_REPORT
until the firmware has changed the status byte from busy (01) to done (02),
failed (03), no link (04, receiver only) or not supported (05). On the
receiver, the transaction id's top bit picks one of two radio slots: the
receiver answers its own commands (firmware version, linked slots) and
forwards the others to the mouse in that slot.

This driver only reads: firmware version, serial number, battery level, and
where the spec's ``driver.reads`` lists them, charging state and the active
onboard profile. The firmware's DPI, polling, lighting and button commands
are documented but not implemented, so the specs list no action kinds and
``plan`` writes nothing. It never sends set-device-mode (00 04: mode 1 resets
into the bootloader), restore defaults (00 0b), pairing (00 41/42/46), class
0x10 DFU or class 0xfe factory commands.
"""
from __future__ import annotations

from ..diff import diff
from ..driver import Driver, DriverError, NotSupported, register
from ..model import MouseConfig, ProfileConfig
from ..transport import TransportError

REPORT_LEN = 91          # FeatureReportLen in DeviceUpdater.resources: ID 0 + 90 bytes
ARGS_LEN = 80
DELAY_MS = 20            # FWUpdaterDLL GetFWVersion 0x10002a20: 20 ms before every poll
POLLS = 10               # GetFWVersion polls 5 times; the receiver's relay gets more time
ROUNDS = 3               # FWUpdaterDLL transfer 0x10002550 sends a request up to three times

NEW, BUSY, DONE, FAILED, NO_LINK, UNSUPPORTED = range(6)

# (class, id, data size) of every request this driver sends.
FIRMWARE = (0x00, 0x87, 8)            # mouse: args 0-2 = version (FWUpdaterDLL 0x10002a20)
RECEIVER_FIRMWARE = (0x00, 0x93, 8)   # receiver: its own version (the DLL's DevType 4 branch)
SERIAL = (0x00, 0x82, 22)             # the 22-byte serial buffer (Naga Pro firmware 0x4700c)
LINKS = (0x00, 0xBA, 3)               # receiver: [2, slot 0 linked, slot 1 linked] (0x18cfc)
PROFILE = (0x05, 0x84, 1)             # active onboard profile, 1-based (0x4998c)
BATTERY = (0x07, 0x80, 2)             # args 1 = level, 255 = 100 % (0x49674, 0x29610)
CHARGING = (0x07, 0x84, 2)            # args 1 = 1 while charging (0x49674)


class NotLinked(DriverError):
    """The receiver answered, but no mouse is linked to it (asleep or off)."""


def checksum(report: bytes) -> int:
    """XOR of bytes 2-87 of the 90-byte report (FWUpdaterDLL 0x100024f0)."""
    value = 0
    for byte in report[2:88]:
        value ^= byte
    return value


def request(command: tuple[int, int, int], args: bytes = b"", transaction: int = 0) -> bytes:
    """The 91-byte SET_REPORT buffer: report ID 0, then the 90-byte report."""
    command_class, command_id, size = command
    report = bytearray(90)
    report[1] = transaction
    report[5] = size
    report[6] = command_class
    report[7] = command_id
    report[8:8 + len(args)] = args
    report[88] = checksum(report)
    return bytes(1) + bytes(report)


def version(args: bytes) -> str:
    """As the updater shows it: {0:D}.{1:D2}.{2:D2} (WirelessSetFWU GetDevFWVer)."""
    return f"{args[0]}.{args[1]:02d}.{args[2]:02d}"


@register
class RazerDriver(Driver):
    family = "razer"
    features = frozenset({"battery"})

    def __init__(self, spec, transport, gate=None, node=None):
        super().__init__(spec, transport, gate, node)
        self.transaction = 0
        self.reads = set(spec.driver.get("reads", ()))
        self.receiver = node is not None and \
            f"{node.pid:04x}" in spec.driver.get("receiver_pids", ())

    # Transport ---------------------------------------------------------------
    def _command(self, command: tuple[int, int, int]) -> bytes:
        """Send one request; return the 80 argument bytes of its answer."""
        t = self.transport
        sent = request(command, transaction=self.transaction)
        key = (self.transaction, command[0], command[1])
        status = None
        for _ in range(ROUNDS):
            t.send_feature(sent)
            for _ in range(POLLS):
                t.sleep(DELAY_MS)
                reply = t.get_feature(0, REPORT_LEN)
                report = reply[1:] if len(reply) == REPORT_LEN else reply
                if len(report) != 90 or (report[1], report[6], report[7]) != key:
                    continue                 # not (yet) the answer to this request
                status = report[0]
                if status == DONE:
                    return bytes(report[8:8 + ARGS_LEN])
                if status not in (NEW, BUSY):
                    break
            if status == UNSUPPORTED:
                raise NotSupported(f"{self.spec.name} does not support command "
                                   f"{command[0]:02x} {command[1]:02x}")
        if status == NO_LINK:
            raise NotLinked(f"the {self.spec.name} receiver has no mouse linked; "
                            "wake the mouse and read it again")
        problem = "rejected" if status == FAILED else "did not answer"
        raise DriverError(f"{self.spec.name} {problem} command {command[0]:02x} {command[1]:02x}")

    def _link(self) -> bool:
        """On the receiver, address the linked radio slot (slot 0 first)."""
        if not self.receiver:
            return True
        try:
            links = self._command(LINKS)
        except NotSupported:          # keep the updater's transaction id 00 (slot 0)
            return True
        for slot in (0, 1):
            if links[1 + slot]:
                self.transaction = slot << 7
                return True
        return False

    # Reading -------------------------------------------------------------------
    def read(self) -> MouseConfig:
        info: dict = {}
        if self.receiver:
            info["receiver_firmware"] = version(self._command(RECEIVER_FIRMWARE))
        try:
            if self._link():
                info["firmware"] = version(self._command(FIRMWARE))
                serial = self._serial()
                if serial:
                    info["serial"] = serial
                info.update(self._power())
                if "profile" in self.reads:
                    info["onboard_profile"] = self._command(PROFILE)[0]
            else:
                info["link"] = "no mouse linked to the receiver"
        except NotLinked:
            info["link"] = "the mouse went out of reach while it was read"
        buttons = {b.id: {"kind": "default"} for b in self.spec.buttons}
        return MouseConfig([ProfileConfig(buttons)], 0, {}, info)

    def _serial(self) -> str:
        raw = self._command(SERIAL)[:SERIAL[2]].split(b"\0", 1)[0].strip(b"\xff ")
        if not raw or set(raw) == {0x30}:         # never programmed: empty or all "0"
            return ""
        return raw.decode("ascii", "replace")

    def _power(self) -> dict:
        info = {"battery": round(self._command(BATTERY)[1] * 100 / 255)}
        if "charging" in self.reads:
            info["charging"] = bool(self._command(CHARGING)[1])
        return info

    def status(self) -> dict:
        try:
            return self._power() if self._link() else {}
        except (DriverError, TransportError):
            return {}

    # Writing -------------------------------------------------------------------
    def plan(self, old: MouseConfig, new: MouseConfig) -> list:
        if diff(old, new):
            raise NotSupported(f"QindaMouse reads the {self.spec.name} but cannot change its "
                               "settings yet")
        return []
