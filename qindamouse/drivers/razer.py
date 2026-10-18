"""Razer Synapse3 host protocol, audited without a device.

The Naga Pro wired polling path follows RzCtl_008F.dll's configuration host
GetFeature/SetFeature routines. Other model/routing/feature codecs remain
explicit gaps. Runtime report descriptors select the configuration channel.
See docs/protocols/razer.md for the exact vendor DLL/configuration sources.
"""
from __future__ import annotations

from ..diff import diff
from ..driver import Driver, DriverError, NotSupported, WriteStep, register
from ..hidraw import report_sizes
from ..model import MouseConfig, ProfileConfig

REPORT_LEN = 91
POLLING_INTERVALS = {125: 8, 250: 4, 500: 2, 1000: 1}
# Bounded read polling is QindaMouse policy. The host waits before each API
# call and bounds busy polling at 40 iterations / 4 seconds; writes are never
# resent after an ambiguous reply (the vendor itself can resend).
PACE_MS = 100
REPLY_ATTEMPTS = 39


def _checksum(report: bytes) -> int:
    value = 0
    for byte in report[3:89]:
        value ^= byte
    return value


def _report(command: int, payload: bytes) -> bytes:
    report = bytearray(REPORT_LEN)
    report[2] = 0x1F
    report[5:7] = len(payload).to_bytes(2, "big")
    report[7:9] = command.to_bytes(2, "big")
    report[9:9 + len(payload)] = payload
    report[89] = _checksum(report)
    return bytes(report)


def polling_report(hz: int) -> bytes:
    """Naga Pro wired SetPollingRate, complete captured 91-byte buffer.

    RzCtl_008F.dll0x10021ec0 computes1000/hz;0x1002e080 supplies command
    0005/size1;0x1002bc10 builds the frame and checksum. Native lab cases
    exercise all four exact divisors. The Synapse UI offers125/500/1000;
    250 remains an encoder/reference input, absent from the device picker.
    """
    if isinstance(hz, bool) or not isinstance(hz, int) or hz not in POLLING_INTERVALS:
        raise NotSupported(f"unproved Razer polling rate {hz!r}")
    return _report(0x0005, bytes((POLLING_INTERVALS[hz],)))


@register
class RazerDriver(Driver):
    family = "razer"
    pace_ms = PACE_MS
    reply_attempts = REPLY_ATTEMPTS
    skip_stale_replies = False
    features = frozenset()
    # The library exists, but this family's opaque button state cannot yet
    # allocate a unique host trigger or switch an application-linked profile.
    unavailable_features = frozenset({"software-macros", "app-profiles", "action:text",
                                      "action:command", "action:host-macro", "action:launch"})

    def _wired_channel(self) -> bool:
        if self.spec.id != "razer-naga-pro" or self.node is None or \
                (self.node.vid, self.node.pid) != (0x1532, 0x008F):
            return False
        try:
            return report_sizes(self.node.report_descriptor)["feature"].get(0) == 90
        except ValueError:
            return False

    def _exchange(self, request: bytes) -> bytes:
        """Host 0x10027510 / 0x1002bc10: correlate, bound, validate, then decode."""
        self.transport.sleep(self.pace_ms)
        self.transport.send_feature(request)
        for _ in range(self.reply_attempts):
            self.transport.sleep(self.pace_ms)
            reply = self.transport.get_feature(0, REPORT_LEN)
            if len(reply) != REPORT_LEN or reply[0] != 0:
                raise DriverError(f"{self.spec.name}: invalid feature reply length/report ID")
            if reply[2] != request[2] or reply[7:9] != request[7:9]:
                if self.skip_stale_replies:continue
                raise DriverError(f"{self.spec.name}: reply belongs to another request")
            if reply[1] in (0, 1):
                continue
            if reply[1] != 2:
                raise DriverError(f"{self.spec.name}: command rejected with status {reply[1]:02x}")
            if _checksum(reply) != reply[89]:
                raise DriverError(f"{self.spec.name}: invalid reply checksum")
            if not self._reply_size(int.from_bytes(request[7:9],'big'),
                                    int.from_bytes(request[5:7],'big'),
                                    int.from_bytes(reply[5:7],'big')):
                raise DriverError(f"{self.spec.name}: unexpected reply payload length")
            return bytes(reply[9:9 + int.from_bytes(reply[5:7], "big")])
        raise DriverError(f"{self.spec.name}: timed out waiting for a completed reply")

    def _reply_size(self,command,requested,returned):
        return returned==requested

    def read(self) -> MouseConfig:
        """Read the established wired polling selector; leave other state unknown."""
        buttons = {button.id: {"kind": "default"} for button in self.spec.buttons}
        if self._wired_channel():
            interval = self._exchange(_report(0x0085, b"\0"))[0]
            rates = {value: hz for hz, value in POLLING_INTERVALS.items()}
            if interval not in rates:
                raise DriverError(f"{self.spec.name}: unknown polling interval {interval}")
            return MouseConfig([ProfileConfig(buttons, polling=rates[interval])], 0, {},
                               {"configuration": "Wired polling; other hardware state unavailable"})
        reason = self.spec.driver.get("read_verification", {}).get("reason",
            "Live state is unavailable until the Synapse host read/reply path is independently proved.")
        return MouseConfig([ProfileConfig(buttons)], 0, {}, {"unavailable": reason})

    def status(self) -> dict:
        return {}

    def plan(self, old: MouseConfig, new: MouseConfig) -> list[WriteStep]:
        """Only the source-established Naga Pro wired polling path is editable."""
        if len(old.profiles) != 1 or len(new.profiles) != 1:
            raise NotSupported("Razer profile storage is not decoded")
        unchanged = new.copy()
        unchanged.profile(0).polling = old.profile(0).polling
        unchanged.info = old.info
        if unchanged.to_dict() != old.to_dict():
            raise NotSupported(f"{self.spec.name}: only wired polling is decoded")
        changes = diff(old, new)
        if not changes:
            return []
        if not self._wired_channel():
            raise NotSupported(f"{self.spec.name}: this model/collection has no decoded configuration channel")
        if any(c.kind != "polling" or c.profile != 0 for c in changes):
            raise NotSupported(f"{self.spec.name}: only wired polling is decoded")
        steps = []
        for change in changes:
            if isinstance(change.new, bool) or change.new not in self.spec.polling:
                raise NotSupported(f"{self.spec.name} does not offer polling {change.new!r}")
            steps.append(WriteStep("feature", polling_report(change.new),
                                   f"polling {change.new} Hz"))
        return steps

    def execute(self, steps, progress=None) -> None:
        steps = list(steps)
        if not self._wired_channel():
            raise NotSupported(f"{self.spec.name}: no decoded configuration channel")
        allowed = {polling_report(hz) for hz in self.spec.polling if hz in POLLING_INTERVALS}
        if any(step.op != "feature" or step.data not in allowed for step in steps):
            raise NotSupported(f"{self.spec.name}: unsupported write operation")
        with self.gate.for_features(self.spec, ("polling",)):
            for index, step in enumerate(steps):
                if progress:
                    progress(index, len(steps), step.label)
                self._exchange(step.data)
