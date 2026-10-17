"""Transports between a driver and a hidraw node.

``HidTransport`` talks to hardware through hidapi. ``RecordingTransport``
records what a driver sends and replays scripted replies; offline tests and
the demo driver use it, so a driver's I/O is testable without a mouse.
"""
from __future__ import annotations

import time
from collections import deque


class TransportError(RuntimeError):
    pass


class HidTransport:
    def __init__(self, path: bytes | str, timeout_ms: int = 1000):
        self.path = path if isinstance(path, bytes) else path.encode()
        self.timeout_ms = timeout_ms
        self._dev = None

    def open(self) -> None:
        import hid
        dev = hid.device()
        try:
            dev.open_path(self.path)
        except OSError as exc:
            raise TransportError(
                f"cannot open {self.path.decode(errors='replace')}: {exc}. "
                "Check the udev rule and close other tools using the mouse.") from exc
        self._dev = dev

    def close(self) -> None:
        if self._dev is not None:
            self._dev.close()
            self._dev = None

    def _need(self):
        if self._dev is None:
            raise TransportError("device is not open")
        return self._dev

    def send_feature(self, data: bytes) -> None:
        if self._need().send_feature_report(bytes(data)) < 0:
            raise TransportError("feature report write failed")

    def get_feature(self, report_id: int, length: int) -> bytes:
        data = self._need().get_feature_report(report_id, length)
        if not data:
            raise TransportError(f"feature report 0x{report_id:02x} read failed")
        return bytes(data)

    def write(self, data: bytes) -> None:
        if self._need().write(bytes(data)) < 0:
            raise TransportError("output report write failed")

    def read(self, length: int, timeout_ms: int | None = None) -> bytes:
        return bytes(self._need().read(length, timeout_ms or self.timeout_ms))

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

    def sleep(self, ms: int) -> None:
        self.sent.append(("delay", ms.to_bytes(4, "little")))
