"""Driver interface, write plans, and the write gate.

AGENT-GUARD: every byte a driver sends to a mouse goes through
``Driver.execute`` -> ``WriteGate.check`` -> transport. A driver that writes
from ``read`` or ``plan`` bypasses the gate and the backup; reads may only
send the requests their protocol needs to read state back.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Iterable

from .model import DeviceSpec, MouseConfig


class DriverError(RuntimeError):
    pass


class NotSupported(DriverError):
    pass


class WriteBlocked(DriverError):
    """A write to a device whose support level needs the user's opt-in."""


@dataclass(frozen=True)
class HidNode:
    """One hidraw interface, as enumerated from sysfs."""
    path: bytes
    vid: int
    pid: int
    interface: int | None = None
    usage_page: int | None = None
    usage: int | None = None
    product: str = ""
    manufacturer: str = ""
    serial: str = ""
    bus: int = 3                  # 3 USB, 5 Bluetooth
    usages: tuple = ()            # (page, usage) of every top-level collection
    report_ids: tuple = ()
    release: int | None = None    # USB bcdDevice (firmware/hardware revision)


@dataclass(frozen=True)
class WriteStep:
    """One transport operation of a write plan.

    ``op`` is ``feature`` (send_feature_report), ``output`` (write),
    ``get-feature`` (a read the protocol needs mid-write, e.g. a handshake),
    ``delay`` (``data`` empty, ``ms`` set), or ``call`` for in-process
    operations such as the demo driver (``target``/``args`` name it).
    """
    op: str
    data: bytes = b""
    label: str = ""
    ms: int = 0
    target: str = ""
    args: tuple = ()
    length: int = 0               # get-feature: bytes to read

    def describe(self) -> str:
        if self.op in ("feature", "output"):
            return f"{self.op} {self.data.hex(' ')}" + (f"  # {self.label}" if self.label else "")
        if self.op == "delay":
            return f"delay {self.ms} ms"
        if self.op == "get-feature":
            return f"get-feature {self.data.hex(' ')} ({self.length} bytes)"
        return f"call {self.target}{self.args}"


@dataclass
class WriteGate:
    """Per-session policy: which specs may be written."""
    experimental: set[str] = field(default_factory=set)   # device ids opted in

    def allowed(self, spec: DeviceSpec) -> bool:
        return not spec.writes_need_opt_in or spec.id in self.experimental

    def check(self, spec: DeviceSpec) -> None:
        if not self.allowed(spec):
            raise WriteBlocked(
                f"{spec.name} support is '{spec.support}': its protocol was decoded "
                "from vendor software and has not been confirmed on this hardware. "
                "Enable experimental writes for this mouse to continue.")


class Driver:
    """Base class for a chip-family driver. Subclasses set ``family``."""

    family = ""

    def __init__(self, spec: DeviceSpec, transport, gate: WriteGate | None = None,
                 node: HidNode | None = None):
        self.spec = spec
        self.transport = transport
        self.gate = gate or WriteGate()
        self.node = node          # the matched hidraw node (None in tests/demo)

    # Receivers -------------------------------------------------------------
    @classmethod
    def probe(cls, node: HidNode, transport, candidates: list[DeviceSpec]) -> list[DeviceSpec]:
        """Which of ``candidates`` are really behind ``node``.

        Called by ``registry.match`` for a node matched through a ``receiver``
        usb entry: a wireless receiver whose PID several models share. Every
        candidate lists that receiver; ``transport`` is open on the node. Only
        requests that identify paired devices belong here, never writes. The
        default trusts the USB match.
        """
        return list(candidates)

    # Lifecycle -----------------------------------------------------------
    def open(self) -> None:
        self.transport.open()

    def close(self) -> None:
        self.transport.close()

    # State ---------------------------------------------------------------
    def read(self) -> MouseConfig:
        raise NotImplementedError

    def plan(self, old: MouseConfig, new: MouseConfig) -> list[WriteStep]:
        """Pure: the steps that turn ``old`` into ``new``. No I/O."""
        raise NotImplementedError

    def warnings(self, old: MouseConfig, new: MouseConfig) -> list[str]:
        """Plain-language consequences of writing ``new`` the owner should
        confirm first (e.g. "every button is rewritten"). Pure, like ``plan``."""
        return []

    def execute(self, steps: Iterable[WriteStep],
                progress: Callable[[int, int, str], None] | None = None) -> None:
        self.gate.check(self.spec)
        steps = list(steps)
        for index, step in enumerate(steps):
            if progress:
                progress(index, len(steps), step.label)
            self._send(step)

    def write(self, old: MouseConfig, new: MouseConfig, progress=None) -> list[WriteStep]:
        steps = self.plan(old, new)
        self.execute(steps, progress)
        return steps

    def _send(self, step: WriteStep) -> None:
        t = self.transport
        if step.op == "feature":
            t.send_feature(step.data)
        elif step.op == "output":
            t.write(step.data)
        elif step.op == "get-feature":
            t.get_feature(step.data[0] if step.data else 0, step.length)
        elif step.op == "delay":
            t.sleep(step.ms)
        else:
            raise DriverError(f"{self.family}: cannot execute {step.op!r}")

    # Backups -------------------------------------------------------------
    def backup(self) -> dict | None:
        """A raw image of the device's settings, or None if unsupported."""
        return None

    def restore(self, image: dict) -> None:
        raise NotSupported(f"{self.family}: restore is not supported")

    # Live information ------------------------------------------------------
    def status(self) -> dict:
        """Cheap live values (battery, active profile/DPI); polled by the UI."""
        return {}


_DRIVERS: dict[str, type[Driver]] = {}


def register(cls: type[Driver]) -> type[Driver]:
    if not cls.family:
        raise TypeError(f"{cls.__name__} has no family")
    _DRIVERS[cls.family] = cls
    return cls


def driver_class(family: str) -> type[Driver]:
    from . import drivers  # noqa: F401  registers the bundled drivers
    try:
        return _DRIVERS[family]
    except KeyError:
        raise NotSupported(f"no driver for family {family!r}") from None


def families() -> list[str]:
    from . import drivers  # noqa: F401
    return sorted(_DRIVERS)
