"""A minimal X11 protocol client: which window is active, and its WM_CLASS.

Written from the X Window System Protocol (X11R7, "Connection Setup",
"Requests", "Encoding") and the EWMH ``_NET_ACTIVE_WINDOW`` root property; it
speaks just enough of the core protocol for that, in little-endian byte
order:

- setup: ``'l' 0 major=11 minor=0 len(name) len(data) 0 0``, then the padded
  authorization name and data (MIT-MAGIC-COOKIE-1 from the Xauthority file);
  the reply's fixed part is 8 bytes plus 32 bytes of server information, the
  vendor string, 8 bytes per pixmap format, then the screens (the root
  window is the first CARD32 of a screen; a screen is 40 bytes plus its
  depths, a depth 8 bytes plus 24 per visual);
- InternAtom (16), GetProperty (20) and ChangeWindowAttributes (2) with the
  event mask PropertyChange (0x400000) on the root window;
- replies (first byte 1, 32 bytes plus 4 * length), errors (0) and events
  (PropertyNotify is 28: window at offset 4, atom at 8).

Predefined atoms: STRING 31, WINDOW 33, WM_CLASS 67.
"""
from __future__ import annotations

import os
import socket
import struct
from pathlib import Path

ATOM_STRING, ATOM_WINDOW, ATOM_WM_CLASS = 31, 33, 67
PROPERTY_NOTIFY = 28
PROPERTY_CHANGE_MASK = 0x00400000
CW_EVENT_MASK = 0x00000800
COOKIE = b"MIT-MAGIC-COOKIE-1"
FAMILY_LOCAL, FAMILY_WILD = 256, 65535


class X11Error(OSError):
    pass


def _pad(n: int) -> int:
    return (4 - n % 4) % 4


def parse_display(display: str) -> tuple[str, int, int]:
    """``host:display.screen`` -> (host, display, screen); host "" is local."""
    host, sep, rest = display.rpartition(":")
    if not sep:
        raise X11Error(f"bad DISPLAY {display!r}")
    number, _, screen = rest.partition(".")
    try:
        return (host if host != "unix" else ""), int(number), int(screen or 0)
    except ValueError:
        raise X11Error(f"bad DISPLAY {display!r}") from None


def read_xauthority(path: Path, display: int, hostname: str) -> bytes | None:
    """The MIT-MAGIC-COOKIE-1 for local display ``display``, from an Xauthority file
    (records of family u16 then four u16-length-prefixed fields, big-endian)."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    i, wild = 0, None
    while i + 2 <= len(data):
        family = struct.unpack_from(">H", data, i)[0]
        i += 2
        fields = []
        for _ in range(4):
            if i + 2 > len(data):
                return wild
            n = struct.unpack_from(">H", data, i)[0]
            fields.append(data[i + 2:i + 2 + n])
            i += 2 + n
        address, number, name, cookie = fields
        if name != COOKIE or (number and number != str(display).encode()):
            continue
        if family == FAMILY_LOCAL and address.decode(errors="replace") == hostname:
            return cookie
        if family == FAMILY_WILD and wild is None:
            wild = cookie
    return wild


def connect_socket(host: str, display: int) -> socket.socket:
    if host:
        return socket.create_connection((host, 6000 + display), timeout=2)
    last = None
    for address in (f"\0/tmp/.X11-unix/X{display}", f"/tmp/.X11-unix/X{display}"):
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(2)
        try:
            sock.connect(address)
            return sock
        except OSError as exc:
            sock.close()
            last = exc
    raise X11Error(getattr(last, "errno", 0) or 0, f"cannot reach X display :{display}")


class X11Client:
    """One connection, set up to watch ``_NET_ACTIVE_WINDOW`` on the root window."""

    def __init__(self, sock, cookie: bytes | None = None, screen: int = 0):
        self.sock = sock
        self._buf = b""
        self._seq = 0
        self._events: list[bytes] = []
        self.root = self._setup(cookie, screen)
        self.net_active = self.intern("_NET_ACTIVE_WINDOW")
        self._send(struct.pack("<BBHII", 2, 0, 4, self.root, CW_EVENT_MASK)
                   + struct.pack("<I", PROPERTY_CHANGE_MASK))
        sock.setblocking(False)

    @classmethod
    def from_environment(cls, env=os.environ) -> "X11Client":
        display = env.get("DISPLAY", "")
        if not display:
            raise X11Error("DISPLAY is not set")
        host, number, screen = parse_display(display)
        auth = Path(env.get("XAUTHORITY") or Path(env.get("HOME", "~")).expanduser()
                    / ".Xauthority")
        cookie = read_xauthority(auth, number, socket.gethostname())
        return cls(connect_socket(host, number), cookie, screen)

    def fileno(self) -> int:
        return self.sock.fileno()

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass

    # -- wire ----------------------------------------------------------------------
    def _recv_exact(self, n: int) -> bytes:
        while len(self._buf) < n:
            try:
                chunk = self.sock.recv(65536)
            except BlockingIOError:
                self._wait()
                continue
            if not chunk:
                raise X11Error("the X server closed the connection")
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def _wait(self) -> None:
        import select
        if not select.select([self.sock], [], [], 2)[0]:
            raise X11Error("the X server did not answer")

    def _setup(self, cookie: bytes | None, screen: int) -> int:
        name = COOKIE if cookie else b""
        data = cookie or b""
        self.sock.sendall(struct.pack("<BxHHHHxx", ord("l"), 11, 0, len(name), len(data))
                          + name + b"\0" * _pad(len(name)) + data + b"\0" * _pad(len(data)))
        head = self._recv_exact(8)
        status, reason_len, _, _, length = struct.unpack("<BBHHH", head)
        body = self._recv_exact(length * 4)
        if status != 1:
            reason = body[:reason_len] if status == 0 else body
            raise X11Error(f"X server refused the connection: "
                           f"{reason.decode(errors='replace').strip() or status}")
        vendor_len, = struct.unpack_from("<H", body, 16)
        screens, formats = body[20], body[21]
        offset = 32 + vendor_len + _pad(vendor_len) + 8 * formats
        for index in range(screens):
            root, = struct.unpack_from("<I", body, offset)
            if index == screen:
                return root
            depths = body[offset + 39]
            offset += 40
            for _ in range(depths):
                visuals, = struct.unpack_from("<H", body, offset + 2)
                offset += 8 + 24 * visuals
        raise X11Error(f"X screen {screen} does not exist")

    def _send(self, request: bytes) -> int:
        self.sock.setblocking(True)
        try:
            self.sock.sendall(request)
        finally:
            self.sock.setblocking(False)
        self._seq = (self._seq + 1) & 0xFFFF
        return self._seq

    def _packet(self) -> bytes:
        head = self._recv_exact(32)
        if head[0] == 1:                                   # reply: 4 * length more
            extra, = struct.unpack_from("<I", head, 4)
            return head + self._recv_exact(extra * 4)
        return head

    def _reply(self, seq: int) -> bytes | None:
        """The reply to request ``seq`` (None for an error); events seen meanwhile
        are kept for ``pending``."""
        while True:
            packet = self._packet()
            got, = struct.unpack_from("<H", packet, 2)
            if packet[0] == 1 and got == seq:
                return packet
            if packet[0] == 0 and got == seq:
                return None
            if packet[0] not in (0, 1):
                self._events.append(packet)

    def intern(self, name: str) -> int:
        raw = name.encode()
        seq = self._send(struct.pack("<BBHHxx", 16, 0, 2 + (len(raw) + _pad(len(raw))) // 4,
                                     len(raw)) + raw + b"\0" * _pad(len(raw)))
        reply = self._reply(seq)
        if reply is None:
            raise X11Error(f"InternAtom {name} failed")
        return struct.unpack_from("<I", reply, 8)[0]

    def get_property(self, window: int, atom: int, kind: int, length: int = 64) -> bytes | None:
        seq = self._send(struct.pack("<BBHIIIII", 20, 0, 6, window, atom, kind, 0, length))
        reply = self._reply(seq)
        if reply is None:
            return None
        fmt = reply[1]
        count, = struct.unpack_from("<I", reply, 16)
        return reply[32:32 + count * max(fmt, 8) // 8]

    # -- what the service asks --------------------------------------------------------
    def active_window(self) -> int:
        value = self.get_property(self.root, self.net_active, ATOM_WINDOW, 1)
        return struct.unpack("<I", value[:4])[0] if value and len(value) >= 4 else 0

    def wm_class(self, window: int) -> tuple[str, ...]:
        """(instance, class) of ``window``, () when it has none or is gone."""
        if not window:
            return ()
        value = self.get_property(window, ATOM_WM_CLASS, ATOM_STRING, 64)
        if not value:
            return ()
        return tuple(p.decode("utf-8", "replace") for p in value.split(b"\0") if p)

    def pending(self) -> bool:
        """Read what arrived; True when the active window may have changed."""
        try:
            while True:
                chunk = self.sock.recv(65536)
                if not chunk:
                    raise X11Error("the X server closed the connection")
                self._buf += chunk
        except BlockingIOError:
            pass
        changed = False
        while len(self._buf) >= 32:
            if self._buf[0] == 1:
                extra, = struct.unpack_from("<I", self._buf, 4)
                if len(self._buf) < 32 + extra * 4:
                    break
                self._buf = self._buf[32 + extra * 4:]
                continue
            self._events.append(self._buf[:32])
            self._buf = self._buf[32:]
        for event in self._events:
            if event[0] & 0x7F == PROPERTY_NOTIFY and \
                    struct.unpack_from("<I", event, 8)[0] == self.net_active:
                changed = True
        self._events.clear()
        return changed

    def focused_ids(self) -> tuple[str, ...]:
        return self.wm_class(self.active_window())
