"""Razer Synapse3 host protocol, audited without a device.

Registry devices currently send no read, status or write traffic: complete
host read/reply sequences are unproved. The Naga Pro wired polling encoder
matches genuine native p-code traces; its pure plan is a preview because
response validation and model-level transport still need independent proof.
See docs/protocols/razer.md for the exact vendor DLL/configuration sources.
"""
from __future__ import annotations

from ..diff import diff
from ..driver import Driver, NotSupported, WriteStep, register
from ..model import MouseConfig, ProfileConfig

REPORT_LEN = 91
POLLING_INTERVALS = {125: 8, 250: 4, 500: 2, 1000: 1}


def polling_report(hz: int) -> bytes:
    """Naga Pro wired SetPollingRate, complete captured 91-byte buffer.

    RzCtl_008F.dll0x10021ec0 computes1000/hz;0x1002e080 supplies command
    0005/size1;0x1002bc10 builds the frame and checksum. Native lab cases
    exercise all four exact divisors. The Synapse UI offers125/500/1000;
    250 remains an encoder/reference input, absent from the device picker.
    """
    if isinstance(hz, bool) or not isinstance(hz, int) or hz not in POLLING_INTERVALS:
        raise NotSupported(f"unproved Razer polling rate {hz!r}")
    report = bytearray(REPORT_LEN)
    report[2] = 0x1F  # CProtocol25 route-base0 |1f; receiver route is unproved here.
    report[6:10] = bytes((1, 0, 5, POLLING_INTERVALS[hz]))
    for byte in report[3:89]:
        report[89] ^= byte
    return bytes(report)


@register
class RazerDriver(Driver):
    family = "razer"
    features = frozenset()

    def read(self) -> MouseConfig:
        """Unknown state, with no traffic from excluded historical evidence."""
        buttons = {button.id: {"kind": "default"} for button in self.spec.buttons}
        reason = self.spec.driver.get("read_verification", {}).get("reason",
            "Live state is unavailable until the Synapse host read/reply path is independently proved.")
        return MouseConfig([ProfileConfig(buttons)], 0, {}, {"unavailable": reason})

    def status(self) -> dict:
        return {}

    def plan(self, old: MouseConfig, new: MouseConfig) -> list[WriteStep]:
        """Preview the one native-traced sender; never enable a transaction."""
        if len(old.profiles) != 1 or len(new.profiles) != 1:
            raise NotSupported("Razer profile storage is not decoded")
        unchanged = new.copy()
        unchanged.profile(0).polling = old.profile(0).polling
        unchanged.info = old.info
        if unchanged.to_dict() != old.to_dict():
            raise NotSupported(f"{self.spec.name}: only a wired polling report preview is decoded")
        changes = diff(old, new)
        if not changes:
            return []
        wired = self.node is not None and (self.node.vid, self.node.pid) == (0x1532, 0x008F)
        if self.spec.id != "razer-naga-pro" or not wired:
            raise NotSupported(f"{self.spec.name}: this model/connection has no complete host sender trace")
        if any(c.kind != "polling" or c.profile != 0 for c in changes):
            raise NotSupported(f"{self.spec.name}: only a wired polling report preview is decoded")
        steps = []
        for change in changes:
            if isinstance(change.new, bool) or change.new not in self.spec.polling:
                raise NotSupported(f"{self.spec.name} does not offer polling {change.new!r}")
            steps.append(WriteStep("feature", polling_report(change.new),
                                   f"polling {change.new} Hz; response handling pending"))
        return steps

    def execute(self, steps, progress=None) -> None:
        self.gate.check(self.spec)
        # Even a synthetic spec clearing pending metadata cannot turn the
        # sender-only preview into a transaction lacking reply validation.
        raise NotSupported(f"{self.spec.name}: host reply handling is not independently proved")
