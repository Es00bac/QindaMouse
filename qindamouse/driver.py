"""Driver interface, write plans, and the write gate.

AGENT-GUARD: every byte a driver sends to a mouse goes through
``Driver.execute`` -> ``WriteGate.check`` -> transport. A driver that writes
from ``read`` or ``plan`` bypasses the gate and the backup; reads may only
send the requests their protocol needs to read state back. Operations
(pairing, calibration, ...) run through ``execute`` too, or call
``self.gate.check`` themselves before their first byte.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from contextlib import contextmanager,nullcontext
from contextvars import ContextVar
from functools import wraps
from typing import Callable, Iterable

from .model import DeviceSpec, MouseConfig, default_config
from .verification import changed_features, operation_features, write_block_reason


class DriverError(RuntimeError):
    pass


class NotSupported(DriverError):
    pass


class WriteBlocked(DriverError):
    """A write that depends on a documented unresolved protocol problem."""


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
    report_descriptor: bytes = b""  # sysfs HID capabilities, for descriptor-selected protocols
    physical_id: str = ""          # shared USB parent (not VID/PID/possibly-empty serial)
    connection_id: str = ""        # kernel instance; changes after unplug/replug

    @property
    def physical_key(self) -> tuple:
        import os
        return (self.vid,self.pid,self.physical_id or self.serial or os.fsdecode(self.path))

    @property
    def connection_key(self) -> tuple:
        return (*self.physical_key,self.connection_id,self.path)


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


@dataclass(frozen=True)
class Operation:
    """A one-off action the vendor's software offers besides settings:
    pairing a receiver, surface calibration, a firmware-side reset, ...

    ``confirm`` is shown before it runs (empty: it runs on click)."""
    id: str
    label: str
    description: str = ""
    confirm: str = ""
    icon: str = "wrench"


@dataclass
class WriteGate:
    """Refuse documented protocol defects; support labels never require hardware."""
    experimental: set[str] = field(default_factory=set)   # legacy saved-setting compatibility
    _scope: ContextVar = field(default_factory=lambda: ContextVar("write_features", default={}),
                               init=False, repr=False, compare=False)

    def allowed(self, spec: DeviceSpec, features=None) -> bool:
        selected = self._scope.get().get(spec.id) if features is None else features
        return not write_block_reason(spec, selected)

    def check(self, spec: DeviceSpec, features=None) -> None:
        selected = self._scope.get().get(spec.id) if features is None else features
        reason = write_block_reason(spec, selected)
        if reason:
            raise WriteBlocked(f"{spec.name}: {reason}")

    @contextmanager
    def for_features(self, spec: DeviceSpec, features):
        """Authorize only this edit's features; raw execution stays conservative."""
        selected = frozenset(features)
        self.check(spec, selected)
        token = self._scope.set({**self._scope.get(), spec.id: selected})
        try:
            yield
        finally:
            self._scope.reset(token)


def configuration_write(method):
    """Keep all family write overrides behind the same per-edit protocol check."""
    @wraps(method)
    def checked(self, old, new, progress=None):
        with self.gate.for_features(self.spec, changed_features(old, new)):
            return method(self, old, new, progress)
    return checked


def operation_write(method):
    @wraps(method)
    def checked(self, op_id, progress=None):
        with self.gate.for_features(self.spec, operation_features(op_id)):
            return method(self, op_id, progress)
    return checked


def protocol_transaction(method):
    @wraps(method)
    def serialized(self,*args,**kwargs):
        scope=getattr(self.transport,'transaction',nullcontext)
        with scope():return method(self,*args,**kwargs)
    serialized._protocol_transaction=True
    return serialized


class Driver:
    """Base class for a chip-family driver. Subclasses set ``family``."""

    family = ""
    # Windows-parity features this driver provides beyond what the spec shows
    # (model.WINDOWS_FEATURES): "battery" when status() reports it, "pairing"
    # and "calibration" when operations() offer them, ...
    features: frozenset = frozenset()

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if cls.family != 'demo':
            for name in ('open','read','status','execute','write','backup','restore','run_operation'):
                method=cls.__dict__.get(name)
                if method is not None and not getattr(method,'_protocol_transaction',False):
                    setattr(cls,name,protocol_transaction(method))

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

    @configuration_write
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

    def factory_config(self) -> MouseConfig:
        """What the vendor tool's "restore defaults" sets; staged, then written
        like any edit. The default is the spec's ``factory`` values."""
        return default_config(self.spec)

    # Operations ----------------------------------------------------------
    def operations(self) -> list[Operation]:
        """The one-off actions this model offers (pairing, calibration, ...)."""
        return []

    def operation_steps(self, op_id: str) -> list[WriteStep]:
        """Pure, like ``plan``: the steps of an operation that needs no replies."""
        raise NotSupported(f"{self.family}: no operation {op_id!r}")

    @operation_write
    def run_operation(self, op_id: str, progress=None) -> str:
        """Run one operation; returns a line for the log. An operation that
        waits for the mouse (pairing) overrides this and calls
        ``self.gate.check(self.spec)`` before sending anything."""
        if op_id not in {op.id for op in self.operations()}:
            raise NotSupported(f"{self.spec.name} has no operation {op_id!r}")
        self.execute(self.operation_steps(op_id), progress)
        return next(op.label for op in self.operations() if op.id == op_id) + ": done"

    # Host-side features (the input service) -----------------------------------
    def software_steps(self, enable: bool) -> list[WriteStep]:
        """Pure: the steps that hand the buttons to the host (``enable``) or
        back to the firmware, for mice whose Windows software runs features in
        a host ("software") mode. The input service executes them behind the
        gate."""
        raise NotSupported(f"{self.family}: no software mode")

    def parse_input(self, report: bytes) -> dict[str, bool] | None:
        """Pure: spec button id -> pressed, for a raw input report the mouse
        sends in software mode; None for reports that carry no buttons."""
        return None

    # Live information ------------------------------------------------------
    def status(self) -> dict:
        """Cheap live values (battery, active profile/DPI); polled by the UI."""
        return {}


_DRIVERS: dict[str, type[Driver]] = {}


def register(cls: type[Driver]) -> type[Driver]:
    if not cls.family:
        raise TypeError(f"{cls.__name__} has no family")
    if cls.family != "demo" and "write" in cls.__dict__:
        cls.write = configuration_write(cls.write)
    if cls.family != "demo" and "run_operation" in cls.__dict__:
        cls.run_operation = operation_write(cls.run_operation)
    if cls.family != 'demo':
        for name in ('open','read','status','execute','write','backup','restore','run_operation'):
            method=getattr(cls,name)
            if not getattr(method,'_protocol_transaction',False):
                setattr(cls,name,protocol_transaction(method))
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
