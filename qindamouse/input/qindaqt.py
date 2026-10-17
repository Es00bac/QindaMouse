"""Focus on the QindaQt desktop, read-only, through its compositor's D-Bus API.

QindaQt (``container-wm``, its KWin fork) exports ``org.qindaqt.Compositor1``
on the session bus: name ``org.qindaqt.Compositor``, object
``/org/qindaqt/Compositor``. ``Windows()`` returns ``ay``, UTF-8 JSON
``{"status": "ok", "windows": [{"id", "applicationId", "active", ...}]}``
where at most one window is ``active`` and ``applicationId`` is the Wayland
app_id (XWayland windows: the WM_CLASS class); the ``WindowsChanged`` signal
(no arguments, coalesced to one per 250 ms) says to read it again. Sources:
``compositor/dbus/org.qindaqt.Compositor1.xml``,
``src/compositor/kwin/kwincontrolendpoint.cpp`` and
``managedwindowregistry.cpp`` in container-wm; the interface takes no caller
authentication. Only normal windows are listed: while a dialog, a panel or
the lock screen has the focus no window is active, and the last application
stays in effect.

The D-Bus client is the minimum of the D-Bus specification this needs, in
little-endian messages: SASL ``AUTH EXTERNAL`` with the hex-encoded uid,
``Hello``, ``AddMatch``, ``NameHasOwner`` and the ``Windows`` call. A message
is ``'l' type flags 1``, body length, serial, then the header fields
``a(yv)`` (1 PATH o, 2 INTERFACE s, 3 MEMBER s, 4 ERROR_NAME s, 5
REPLY_SERIAL u, 6 DESTINATION s, 7 SENDER s, 8 SIGNATURE g), padded to 8,
then the body; strings are a UINT32 length, the bytes and a NUL, aligned to
4; a signature is a byte length, the bytes and a NUL.
"""
from __future__ import annotations

import json
import os
import select
import socket
import struct
import time
import urllib.parse

METHOD_CALL, METHOD_RETURN, ERROR, SIGNAL = 1, 2, 3, 4
NAME = "org.qindaqt.Compositor"
PATH = "/org/qindaqt/Compositor"
INTERFACE = "org.qindaqt.Compositor1"
BUS = ("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus")


class DBusError(OSError):
    pass


def detected(env=os.environ) -> bool:
    desktops = (env.get("XDG_CURRENT_DESKTOP") or "").split(":")
    return any(d.strip().casefold() == "qindaqt" for d in desktops) and \
        bool(env.get("DBUS_SESSION_BUS_ADDRESS"))


# --- marshalling ----------------------------------------------------------------------

def _align(buf: bytearray, n: int) -> None:
    buf.extend(b"\0" * ((n - len(buf) % n) % n))


def _put(buf: bytearray, sig: str, value) -> None:
    if sig in "so":
        raw = value.encode()
        _align(buf, 4)
        buf.extend(struct.pack("<I", len(raw)) + raw + b"\0")
    elif sig == "g":
        raw = value.encode()
        buf.extend(bytes([len(raw)]) + raw + b"\0")
    elif sig == "u":
        _align(buf, 4)
        buf.extend(struct.pack("<I", value))
    else:
        raise DBusError(f"cannot marshal {sig!r}")


def build_message(kind: int, serial: int, *, path="", interface="", member="",
                  destination="", signature="", args=()) -> bytes:
    body = bytearray()
    for sig, value in zip(signature, args):
        _put(body, sig, value)            # the body starts 8-aligned: same alignment
    message = bytearray(struct.pack("<BBBBIII", ord("l"), kind, 0, 1, len(body), serial, 0))
    for code, sig, value in ((1, "o", path), (2, "s", interface), (3, "s", member),
                             (6, "s", destination), (8, "g", signature)):
        if value:
            _align(message, 8)            # each field is a STRUCT (BYTE, VARIANT)
            message.append(code)
            _put(message, "g", sig)
            _put(message, sig, value)
    struct.pack_into("<I", message, 12, len(message) - 16)
    _align(message, 8)
    return bytes(message + body)


class Reader:
    """Unmarshals the basic types this client meets (offsets as in the message)."""

    def __init__(self, data: bytes, offset: int = 0, little: bool = True):
        self.data, self.pos, self.e = data, offset, "<" if little else ">"

    def align(self, n: int) -> None:
        self.pos += (n - self.pos % n) % n

    def take(self, sig: str):
        if sig == "y":
            self.pos += 1
            return self.data[self.pos - 1]
        if sig in "ub":
            self.align(4)
            value, = struct.unpack_from(self.e + "I", self.data, self.pos)
            self.pos += 4
            return bool(value) if sig == "b" else value
        if sig in "so":
            n = self.take("u")
            value = self.data[self.pos:self.pos + n].decode("utf-8", "replace")
            self.pos += n + 1
            return value
        if sig == "g":
            n = self.take("y")
            value = self.data[self.pos:self.pos + n].decode()
            self.pos += n + 1
            return value
        if sig == "ay":
            n = self.take("u")
            value = self.data[self.pos:self.pos + n]
            self.pos += n
            return bytes(value)
        raise DBusError(f"cannot read {sig!r}")


def parse_message(data: bytes) -> tuple[dict, int]:
    """(message, bytes used) from the front of ``data``; ({}, 0) when incomplete."""
    if len(data) < 16:
        return {}, 0
    little = data[0:1] == b"l"
    e = "<" if little else ">"
    kind = data[1]
    body_len, serial, fields_len = struct.unpack_from(e + "III", data, 4)
    header_end = 16 + fields_len + (8 - (16 + fields_len) % 8) % 8
    total = header_end + body_len
    if len(data) < total:
        return {}, 0
    r = Reader(data, 16, little)
    fields = {}
    while r.pos < 16 + fields_len:
        r.align(8)
        code = r.take("y")
        sig = r.take("g")
        fields[code] = r.take(sig)
    message = {"type": kind, "serial": serial, "fields": fields,
               "body": bytes(data[header_end:total]), "little": little}
    return message, total


def read_body(message: dict, signature: str) -> list:
    r = Reader(message["body"], 0, message["little"])
    out = []
    i = 0
    while i < len(signature):
        sig = "ay" if signature[i:i + 2] == "ay" else signature[i]
        out.append(r.take(sig))
        i += len(sig)
    return out


# --- the connection -----------------------------------------------------------------------

def _socket_for(address: str) -> socket.socket:
    last = None
    for part in address.split(";"):
        transport, _, params = part.partition(":")
        if transport != "unix":
            continue
        keys = dict(kv.split("=", 1) for kv in params.split(",") if "=" in kv)
        target = None
        if "path" in keys:
            target = urllib.parse.unquote(keys["path"])
        elif "abstract" in keys:
            target = "\0" + urllib.parse.unquote(keys["abstract"])
        if target is None:
            continue
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(2)
        try:
            sock.connect(target)
            return sock
        except OSError as exc:
            sock.close()
            last = exc
    raise DBusError(getattr(last, "errno", 0) or 0, f"cannot reach the session bus ({address})")


class Bus:
    def __init__(self, sock: socket.socket):
        self.sock = sock
        self._serial = 0
        self._buf = b""
        self._queue: list[dict] = []
        sock.sendall(b"\0" + b"AUTH EXTERNAL " + str(os.getuid()).encode().hex().encode()
                     + b"\r\n")
        line = self._line()
        if not line.startswith(b"OK"):
            raise DBusError(f"the session bus refused us: {line!r}")
        sock.sendall(b"BEGIN\r\n")
        self.unique = read_body(self.call(*BUS, "Hello"), "s")[0]

    @classmethod
    def session(cls, env=os.environ) -> "Bus":
        return cls(_socket_for(env.get("DBUS_SESSION_BUS_ADDRESS", "")))

    def _line(self) -> bytes:
        while b"\r\n" not in self._buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise DBusError("the session bus closed the connection")
            self._buf += chunk
        line, _, self._buf = self._buf.partition(b"\r\n")
        return line

    def fileno(self) -> int:
        return self.sock.fileno()

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass

    def _fill(self, timeout: float | None) -> None:
        if timeout is not None and not select.select([self.sock], [], [], timeout)[0]:
            raise DBusError("the session bus did not answer")
        self.sock.setblocking(False)
        try:
            while True:
                chunk = self.sock.recv(65536)
                if not chunk:
                    raise DBusError("the session bus closed the connection")
                self._buf += chunk
        except BlockingIOError:
            pass
        finally:
            self.sock.settimeout(2)
        while True:
            message, used = parse_message(self._buf)
            if not used:
                return
            self._buf = self._buf[used:]
            self._queue.append(message)

    def call(self, destination, path, interface, member, signature="", args=(),
             timeout: float = 2.0) -> dict:
        self._serial += 1
        serial = self._serial
        self.sock.sendall(build_message(METHOD_CALL, serial, path=path, interface=interface,
                                        member=member, destination=destination,
                                        signature=signature, args=args))
        end = time.monotonic() + timeout
        while True:
            for message in list(self._queue):
                if message["fields"].get(5) == serial:
                    self._queue.remove(message)
                    if message["type"] == ERROR:
                        raise DBusError(f"{member}: {message['fields'].get(4, 'error')}")
                    return message
            left = end - time.monotonic()
            if left <= 0:
                raise DBusError(f"{member}: no answer")
            self._fill(left)

    def signals(self) -> list[dict]:
        """Signals that arrived (reads what is waiting, never blocks)."""
        self._fill(None)
        out = [m for m in self._queue if m["type"] == SIGNAL]
        self._queue = [m for m in self._queue if m["type"] != SIGNAL]
        return out


class QindaQtTracker:
    source = "qindaqt"
    label = "QindaQt"

    def __init__(self, bus: Bus):
        self.bus = bus
        self.last: tuple[str, ...] = ()
        bus.call(*BUS, "AddMatch", "s", (f"type='signal',path='{PATH}',"
                                         f"interface='{INTERFACE}',member='WindowsChanged'",))
        bus.call(*BUS, "AddMatch", "s", ("type='signal',sender='org.freedesktop.DBus',"
                                         "interface='org.freedesktop.DBus',"
                                         f"member='NameOwnerChanged',arg0='{NAME}'",))

    def fileno(self) -> int | None:
        return self.bus.fileno()

    def dispatch(self) -> bool:
        return any(m["fields"].get(3) in ("WindowsChanged", "NameOwnerChanged")
                   for m in self.bus.signals())

    def focused(self) -> tuple[str, ...]:
        try:
            raw = read_body(self.bus.call(NAME, PATH, INTERFACE, "Windows"), "ay")[0]
            data = json.loads(raw.decode("utf-8"))
        except DBusError as exc:
            if "ServiceUnknown" in str(exc) or "NameHasNoOwner" in str(exc):
                self.last = ()                # the compositor went away
                return ()
            raise
        except ValueError:
            return self.last
        active = [w for w in data.get("windows", ()) if w.get("active")]
        if active:
            app = str(active[0].get("applicationId") or "")
            self.last = (app,) if app else ()
        return self.last

    def close(self) -> None:
        self.bus.close()


def open_tracker(env=os.environ) -> QindaQtTracker:
    bus = Bus.session(env)
    try:
        if not read_body(bus.call(*BUS, "NameHasOwner", "s", (NAME,)), "b")[0]:
            raise DBusError(f"{NAME} is not on the session bus")
        return QindaQtTracker(bus)
    except Exception:
        bus.close()
        raise
