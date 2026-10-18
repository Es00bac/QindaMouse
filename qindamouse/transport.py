"""Transports between a driver and a hidraw node.

``HidTransport`` talks to hardware through the kernel's hidraw interface. ``RecordingTransport``
records what a driver sends and replays scripted replies; offline tests and
the demo driver use it, so a driver's I/O is testable without a mouse.
"""
from __future__ import annotations

import errno
import time
from collections import deque
from contextlib import contextmanager


class TransportError(RuntimeError):
    pass


class HidTransport:
    """A hidraw node, through the kernel's hidraw ioctls (no hidapi)."""

    def __init__(self, path: bytes | str, timeout_ms: int = 1000):
        self.path = path if isinstance(path, bytes) else path.encode()
        self.timeout_ms = timeout_ms
        self._dev = None
        self._channel = None

    @contextmanager
    def transaction(self):
        from .channel import for_path
        if self._channel is None:self._channel=for_path(self.path)
        try:
            with self._channel.transaction(max(1.0,self.timeout_ms/1000)):yield
        except (TimeoutError,OSError) as exc:
            raise TransportError(str(exc)) from exc

    def open(self) -> None:
        if self._dev is not None:return
        from .hidraw import HidrawDevice, HidrawError
        try:
            self._dev = HidrawDevice(self.path)
        except HidrawError as exc:
            hint = (" Install or refresh the QindaMouse udev access rules."
                    if exc.errno in (errno.EACCES, errno.EPERM) else
                    " The device disappeared; discovery will reconnect it automatically."
                    if exc.errno in (errno.ENOENT,errno.ENODEV) else
                    " Close other configuration tools using the mouse."
                    if exc.errno==errno.EBUSY else "")
            raise TransportError(f"{exc.strerror}.{hint}") from exc

    def close(self) -> None:
        if self._dev is not None:
            self._dev.close()
            self._dev = None

    def _need(self):
        if self._dev is None:
            raise TransportError("device is not open")
        return self._dev

    def _call(self, fn, *args):
        from .hidraw import HidrawError
        try:
            return fn(*args)
        except HidrawError as exc:
            raise TransportError(exc.strerror) from exc

    def send_feature(self, data: bytes) -> None:
        count=self._call(self._need().send_feature, bytes(data))
        if count!=len(data):raise TransportError(f'short feature write: {count}/{len(data)} bytes; not retried')

    def get_feature(self, report_id: int, length: int) -> bytes:
        data = self._call(self._need().get_feature, report_id, length)
        if not data:
            raise TransportError(f"feature report 0x{report_id:02x} read failed")
        return data

    def write(self, data: bytes) -> None:
        count=self._call(self._need().write, bytes(data))
        if count!=len(data):raise TransportError(f'short output write: {count}/{len(data)} bytes; not retried')

    def read(self, length: int, timeout_ms: int | None = None) -> bytes:
        return self._call(self._need().read, length,
                          self.timeout_ms if timeout_ms is None else timeout_ms)

    def drain(self) -> None:
        self._call(self._need().drain)

    def fileno(self) -> int:
        """The open hidraw descriptor (the input service polls it for reports)."""
        return self._need().fd
    def get_string_descriptor(self, index: int, expected=None) -> str:
        from .usbstrings import string_descriptor
        try:
            return string_descriptor(self.path, index, expected=expected)
        except (OSError, UnicodeError, ValueError) as exc:
            raise TransportError(f"cannot read USB protocol string {index}: {exc}") from exc

    def sleep(self, ms: int) -> None:
        time.sleep(ms / 1000)


class RecordingTransport:
    """Records sent reports; answers reads from a reply function or queue.

    ``replies`` may be a callable ``(op, data_or_report_id, length) -> bytes``
    (an emulated device) or a list of byte strings returned in order.
    """

    def __init__(self, replies=None):
        self.sent: list[tuple[str, bytes]] = []
        self.opened = False
        self._fn = replies if callable(replies) else None
        self._queue = deque(replies or ()) if not callable(replies) else deque()

    def open(self) -> None:
        self.opened = True

    def close(self) -> None:
        self.opened = False

    def _reply(self, op: str, arg, length: int) -> bytes:
        if self._fn is not None:
            return bytes(self._fn(op, arg, length))
        if not self._queue:
            raise TransportError(f"no scripted reply for {op}")
        return bytes(self._queue.popleft())

    def send_feature(self, data: bytes) -> None:
        self.sent.append(("feature", bytes(data)))
        if self._fn is not None:
            self._fn("feature", bytes(data), 0)

    def get_feature(self, report_id: int, length: int) -> bytes:
        self.sent.append(("get-feature", bytes([report_id])))
        return self._reply("get-feature", report_id, length)

    def write(self, data: bytes) -> None:
        self.sent.append(("output", bytes(data)))
        if self._fn is not None:
            self._fn("output", bytes(data), 0)

    def read(self, length: int, timeout_ms: int | None = None) -> bytes:
        return self._reply("read", None, length)

    def drain(self) -> None:
        pass

    def sleep(self, ms: int) -> None:
        self.sent.append(("delay", ms.to_bytes(4, "little")))
