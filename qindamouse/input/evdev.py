"""evdev: a mouse's /dev/input/event* nodes, read and grabbed through ioctls.

Sources (this machine's uapi headers):

- ``/usr/include/asm-generic/ioctl.h``: the request encoding ``_IOC(dir, type,
  nr, size)`` = dir << 30 | size << 16 | type << 8 | nr, with ``_IOC_WRITE`` 1
  and ``_IOC_READ`` 2 (x86, ARM, arm64 and RISC-V use these generic values).
- ``/usr/include/linux/input.h``: ``struct input_event`` (a ``struct timeval``
  of two longs, then ``__u16 type``, ``__u16 code``, ``__s32 value``; the
  32-bit time64 variant uses two ``__kernel_ulong_t``, also native longs),
  ``struct input_id`` (four ``__u16``), ``struct input_absinfo`` (six
  ``__s32``) and the requests ``EVIOCGID _IOR('E', 0x02, struct input_id)``,
  ``EVIOCGREP _IOR('E', 0x03, unsigned int[2])``, ``EVIOCGNAME(len)
  _IOC(_IOC_READ, 'E', 0x06, len)``, ``EVIOCGPHYS(len)`` 0x07,
  ``EVIOCGPROP(len)`` 0x09, ``EVIOCGKEY(len)`` 0x18, ``EVIOCGBIT(ev, len)
  _IOC(_IOC_READ, 'E', 0x20 + ev, len)``, ``EVIOCGABS(abs) _IOR('E', 0x40 +
  abs, struct input_absinfo)`` and ``EVIOCGRAB _IOW('E', 0x90, int)``.

EVIOCGRAB takes its flag by value (non-zero grabs, zero releases); the bit
queries fill an array of native ``unsigned long`` words, bit ``n`` in word
``n // bits-per-long``.

Discovery reads sysfs only: a hidraw node's ``device`` link is its HID
device; the interfaces of the same USB device (or the HID device itself on
Bluetooth) hold the mouse's ``input/inputN/eventM`` directories.
"""
from __future__ import annotations

import errno
import os
import struct
from dataclasses import dataclass, field
from fcntl import ioctl as _sys_ioctl
from pathlib import Path

from . import codes as c

_IOC_NONE, _IOC_WRITE, _IOC_READ = 0, 1, 2


def _IOC(direction: int, kind: str, nr: int, size: int) -> int:
    return (direction << 30) | (size << 16) | (ord(kind) << 8) | nr


def _IO(kind: str, nr: int) -> int:
    return _IOC(_IOC_NONE, kind, nr, 0)


def _IOR(kind: str, nr: int, size: int) -> int:
    return _IOC(_IOC_READ, kind, nr, size)


def _IOW(kind: str, nr: int, size: int) -> int:
    return _IOC(_IOC_WRITE, kind, nr, size)


def ioc_nr(request: int) -> int:
    return request & 0xFF


def ioc_size(request: int) -> int:
    return (request >> 16) & 0x3FFF


INT = struct.calcsize("i")
LONG_BITS = struct.calcsize("L") * 8

INPUT_EVENT = struct.Struct("@llHHi")      # struct timeval {long, long}, type, code, value
INPUT_ID = struct.Struct("@HHHH")          # bustype, vendor, product, version
ABSINFO = struct.Struct("@iiiiii")         # value, minimum, maximum, fuzz, flat, resolution
REPEAT = struct.Struct("@II")              # unsigned int[2]: delay, period

EVIOCGID = _IOR("E", 0x02, INPUT_ID.size)
EVIOCGREP = _IOR("E", 0x03, REPEAT.size)
EVIOCGRAB = _IOW("E", 0x90, INT)


def EVIOCGNAME(length: int) -> int:
    return _IOC(_IOC_READ, "E", 0x06, length)


def EVIOCGPHYS(length: int) -> int:
    return _IOC(_IOC_READ, "E", 0x07, length)


def EVIOCGPROP(length: int) -> int:
    return _IOC(_IOC_READ, "E", 0x09, length)


def EVIOCGKEY(length: int) -> int:
    return _IOC(_IOC_READ, "E", 0x18, length)


def EVIOCGBIT(ev_type: int, length: int) -> int:
    return _IOC(_IOC_READ, "E", 0x20 + ev_type, length)


def EVIOCGABS(axis: int) -> int:
    return _IOR("E", 0x40 + axis, ABSINFO.size)


# Tests replace this to run without device nodes.
_ioctl = _sys_ioctl


def bits_buffer(max_code: int) -> bytearray:
    """A zeroed buffer of whole native longs holding bits 0..max_code."""
    words = max_code // LONG_BITS + 1
    return bytearray(words * LONG_BITS // 8)


def decode_bits(buf: bytes) -> set[int]:
    words = struct.unpack(f"@{len(buf) * 8 // LONG_BITS}L", bytes(buf))
    return {i * LONG_BITS + b for i, w in enumerate(words) for b in range(LONG_BITS)
            if w >> b & 1}


def encode_bits(bits, max_code: int) -> bytes:
    """The inverse of ``decode_bits`` (what the kernel fills in); used by tests."""
    words = [0] * (max_code // LONG_BITS + 1)
    for b in bits:
        words[b // LONG_BITS] |= 1 << (b % LONG_BITS)
    return struct.pack(f"@{len(words)}L", *words)


def pack_event(ev_type: int, code: int, value: int, sec: int = 0, usec: int = 0) -> bytes:
    return INPUT_EVENT.pack(sec, usec, ev_type, code, value)


def unpack_events(data: bytes) -> list[tuple[int, int, int]]:
    """(type, code, value) of each whole ``struct input_event`` in ``data``."""
    size = INPUT_EVENT.size
    return [INPUT_EVENT.unpack_from(data, i)[2:] for i in range(0, len(data) - size + 1, size)]


# --- capabilities ---------------------------------------------------------------

@dataclass
class Capabilities:
    """What an input device can report: what a uinput clone declares."""
    codes: dict[int, set[int]] = field(default_factory=dict)   # type -> codes (no EV_SYN)
    absinfo: dict[int, tuple[int, ...]] = field(default_factory=dict)
    props: set[int] = field(default_factory=set)
    repeat: tuple[int, int] | None = None                       # EV_REP delay, period (ms)

    @property
    def types(self) -> set[int]:
        return set(self.codes) | ({c.EV_REP} if self.repeat else set())

    def keys(self) -> set[int]:
        return self.codes.get(c.EV_KEY, set())

    def is_pointer(self) -> bool:
        return {c.REL_X, c.REL_Y} <= self.codes.get(c.EV_REL, set())


# --- sysfs discovery ----------------------------------------------------------------

@dataclass(frozen=True)
class InputInfo:
    """One event node of a mouse, as sysfs describes it (nothing opened)."""
    devnode: str                  # /dev/input/eventN
    sysdir: Path                  # .../input/inputM
    name: str = ""
    phys: str = ""
    key_bits: frozenset = frozenset()
    pointer: bool = False


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def sysfs_bits(text: str) -> set[int]:
    """A sysfs ``capabilities/*`` value: hex longs, most significant first."""
    out = set()
    for index, word in enumerate(reversed(text.split())):
        try:
            value = int(word, 16)
        except ValueError:
            return set()
        out |= {index * LONG_BITS + b for b in range(LONG_BITS) if value >> b & 1}
    return out


def _input_info(input_dir: Path, dev_root: Path) -> InputInfo | None:
    events = sorted(p for p in input_dir.glob("event*") if p.name[5:].isdigit())
    if not events:
        return None
    caps = input_dir / "capabilities"
    rel = sysfs_bits(_text(caps / "rel"))
    return InputInfo(devnode=str(dev_root / "input" / events[0].name), sysdir=input_dir,
                     name=_text(input_dir / "name"), phys=_text(input_dir / "phys"),
                     key_bits=frozenset(sysfs_bits(_text(caps / "key"))),
                     pointer={c.REL_X, c.REL_Y} <= rel)


def _is_hid(p: Path) -> bool:
    return p.name.count(":") == 2 and "." in p.name and (p / "report_descriptor").exists()


def _hid_devices(root: Path, depth: int = 0):
    """HID device directories (``BBBB:VVVV:PPPP.NNNN``) below ``root``, with how
    deeply each is nested inside another HID device."""
    stack = [(root, depth)]
    seen = set()
    while stack:
        path, depth = stack.pop()
        try:
            children = sorted(p for p in path.iterdir() if p.is_dir() and not p.is_symlink())
        except OSError:
            continue
        for child in children:
            if child in seen:
                continue
            seen.add(child)
            if _is_hid(child):
                yield child, depth
                stack.append((child, depth + 1))
            elif child.name not in ("input", "hidraw", "power", "driver", "subsystem"):
                stack.append((child, depth))


def mouse_root(hidraw: bytes | str, sys_root: Path = Path("/sys")) -> Path | None:
    """The sysfs directory holding every interface of the mouse behind ``hidraw``:
    its USB device, or the HID device itself where there is no USB interface."""
    name = os.path.basename(os.fsdecode(hidraw))
    try:
        hid_dir = (sys_root / "class/hidraw" / name / "device").resolve(strict=True)
    except OSError:
        return None
    parent = hid_dir.parent
    if (parent / "bInterfaceNumber").exists():
        return parent.parent
    return hid_dir


def find_inputs(hidraw: bytes | str, sys_root: Path = Path("/sys"),
                dev_root: Path = Path("/dev")) -> list[InputInfo]:
    """Event nodes of the mouse that owns hidraw node ``hidraw``.

    Every input device of the mouse's USB interfaces belongs to it. HID devices
    nested inside another (a wireless receiver's paired devices) count only
    when one of their input devices moves a pointer, so a keyboard paired to
    the same receiver is never included. Virtual devices are never below a
    USB device, so the service's own uinput devices cannot match.
    """
    root = mouse_root(hidraw, sys_root)
    if root is None or "/virtual/" in str(root):
        return []
    hids = [(root, 0), *_hid_devices(root, 1)] if _is_hid(root) else list(_hid_devices(root))
    found: list[InputInfo] = []
    for hid_dir, depth in hids:
        infos = [i for i in (_input_info(d, dev_root) for d in
                             sorted((hid_dir / "input").glob("input*"))) if i]
        if depth > 0 and not any(i.pointer for i in infos):
            continue
        found += infos
    return sorted(found, key=lambda i: (len(i.devnode), i.devnode))


# --- an open event node ---------------------------------------------------------------

class EvdevError(OSError):
    pass


class EventNode:
    """An open /dev/input/event* node (read/write, non-blocking).

    Write access is used only to finish original-device releases when an
    acquisition overlaps input; normal event forwarding uses the clone.
    """

    def __init__(self, path: str, fd: int | None = None, opener=os.open):
        self.path = path
        if fd is None:
            try:
                fd = opener(path, os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)
            except OSError as exc:
                raise EvdevError(exc.errno, f"cannot open {path}: {exc.strerror}") from None
        self.fd = fd
        self.grabbed = False
        self._partial = b""

    def fileno(self) -> int:
        return self.fd

    def _query(self, request: int, size: int) -> bytearray:
        buf = bytearray(size)
        try:
            _ioctl(self.fd, request, buf, True)
        except OSError as exc:
            raise EvdevError(exc.errno, f"{self.path}: ioctl failed: {exc.strerror}") from None
        return buf

    def name(self) -> str:
        return bytes(self._query(EVIOCGNAME(256), 256)).split(b"\0", 1)[0].decode(
            "utf-8", "replace")

    def phys(self) -> str:
        try:
            raw = self._query(EVIOCGPHYS(256), 256)
        except EvdevError:              # devices without a physical path answer ENOENT
            return ""
        return bytes(raw).split(b"\0", 1)[0].decode("utf-8", "replace")

    def device_id(self) -> tuple[int, int, int, int]:
        return INPUT_ID.unpack(bytes(self._query(EVIOCGID, INPUT_ID.size)))

    def bits(self, ev_type: int) -> set[int]:
        """EVIOCGBIT: the codes of ``ev_type`` (0: the event types) the device reports."""
        max_code = c.EV_MAX if ev_type == 0 else c.TYPE_MAX.get(ev_type, c.KEY_MAX)
        buf = bits_buffer(max_code)
        return decode_bits(self._query(EVIOCGBIT(ev_type, len(buf)), len(buf)))

    def keys_down(self) -> set[int]:
        buf = bits_buffer(c.KEY_MAX)
        return decode_bits(self._query(EVIOCGKEY(len(buf)), len(buf)))

    def capabilities(self) -> Capabilities:
        caps = Capabilities()
        for ev_type in sorted(self.bits(0)):
            if ev_type in (c.EV_SYN, c.EV_REP, c.EV_FF, c.EV_PWR, c.EV_FF_STATUS):
                continue          # force feedback needs effect uploads; mice have none
            if ev_type in c.TYPE_MAX:
                caps.codes[ev_type] = self.bits(ev_type)
        for axis in sorted(caps.codes.get(c.EV_ABS, ())):
            caps.absinfo[axis] = ABSINFO.unpack(bytes(self._query(EVIOCGABS(axis),
                                                                  ABSINFO.size)))
        buf = bits_buffer(c.INPUT_PROP_MAX)
        try:
            caps.props = decode_bits(self._query(EVIOCGPROP(len(buf)), len(buf)))
        except EvdevError:
            caps.props = set()
        if c.EV_REP in self.bits(0):
            caps.repeat = tuple(REPEAT.unpack(bytes(self._query(EVIOCGREP, REPEAT.size))))
        return caps

    def grab(self) -> None:
        try:
            _ioctl(self.fd, EVIOCGRAB, 1)
        except OSError as exc:
            raise EvdevError(exc.errno, f"{self.path}: cannot grab: {exc.strerror}"
                             + (" (another program holds it)" if exc.errno == errno.EBUSY
                                else "")) from None
        self.grabbed = True

    def ungrab(self) -> None:
        if self.grabbed and self.fd >= 0:
            try:
                _ioctl(self.fd, EVIOCGRAB, 0)
            except OSError:
                pass              # the device is gone; closing releases the grab anyway
        self.grabbed = False

    def handoff_releases(self, codes) -> None:
        """Abort acquisition without stranding a desktop's pre-grab press.

        Linux input_get_disposition ignores a release if its key bitmap is
        already up. Prime those keys while exclusively grabbed, then release
        them after ungrabbing. Other clients normally receive only the release
        on the original device; input racing the ungrab can pass through as a
        native tap instead. Boundary presses are cancelled, including still-held
        keys: their release can race ungrab too, so leaving them to the mouse
        would reproduce the same stranded press.
        """
        if not self.grabbed:
            raise EvdevError(errno.EINVAL, f"{self.path}: handoff requires an exclusive grab")
        codes = sorted(set(codes))
        if not codes:
            self.ungrab()
            return
        def emit(value):
            data = b"".join(pack_event(c.EV_KEY, code, value) for code in codes)
            data += pack_event(c.EV_SYN, c.SYN_REPORT, 0)
            written = os.write(self.fd, data)
            if written != len(data):
                raise EvdevError(errno.EIO, f"{self.path}: incomplete acquisition handoff")
        try:
            emit(1)
        finally:
            self.ungrab()
            # A real release may have raced the ungrab and cleared the input
            # core bitmap after the exclusive prime. Re-prime before the final
            # release so that the kernel cannot discard it as a duplicate.
            # A boundary click can consequently pass through natively when
            # acquisition is cancelled; it never runs its host action too.
            try:
                emit(1)
            finally:
                emit(0)

    def read(self) -> list[tuple[int, int, int]]:
        """A bounded event batch as (type, code, value); [] when there is none.
        Raises EvdevError (ENODEV) when the device has gone."""
        return [event[2:] for event in self.read_timed()]

    def read_timed(self) -> list[tuple[int, int, int, int, int]]:
        """Bounded batch retaining the kernel timestamp for sibling-node ordering."""
        data = self._partial
        for _ in range(16):
            try:
                chunk = os.read(self.fd, INPUT_EVENT.size * 64)
            except BlockingIOError:
                break
            except OSError as exc:
                raise EvdevError(exc.errno, f"{self.path}: read failed: {exc.strerror}") \
                    from None
            if not chunk:
                if not data:
                    raise EvdevError(errno.ENODEV, f"{self.path}: device closed")
                break
            data += chunk
            if len(chunk) < INPUT_EVENT.size * 64:
                break
        whole = len(data) - len(data) % INPUT_EVENT.size
        self._partial = data[whole:]
        return [INPUT_EVENT.unpack_from(data, i) for i in range(0, whole, INPUT_EVENT.size)]

    def close(self) -> None:
        self.ungrab()
        if self.fd >= 0:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = -1
