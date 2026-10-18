"""Native Linux hidraw access: enumeration via sysfs, reports via ioctls.

This replaces hidapi so the library depends on nothing but the kernel. The
ioctl numbers are from <linux/hidraw.h>, encoded with the asm-generic _IOC
layout used by x86, ARM, arm64 and RISC-V.

Report buffers follow the hidraw (and hidapi) convention: byte 0 is the
report ID, or 0 for a device that does not number its reports.
"""
from __future__ import annotations

import errno
import fcntl
import os
import select
import struct
from dataclasses import dataclass
from pathlib import Path

SYSFS_HIDRAW = Path("/sys/class/hidraw")

_IOC_WRITE, _IOC_READ = 1, 2


def _ioc(direction: int, nr: int, size: int) -> int:
    return (direction << 30) | (size << 16) | (ord("H") << 8) | nr


HID_MAX_DESCRIPTOR_SIZE = 4096
HIDIOCGRDESCSIZE = _ioc(_IOC_READ, 0x01, 4)
HIDIOCGRDESC = _ioc(_IOC_READ, 0x02, 4 + HID_MAX_DESCRIPTOR_SIZE)
HIDIOCGRAWINFO = _ioc(_IOC_READ, 0x03, 8)


def HIDIOCSFEATURE(length: int) -> int:
    return _ioc(_IOC_WRITE | _IOC_READ, 0x06, length)


def HIDIOCGFEATURE(length: int) -> int:
    return _ioc(_IOC_WRITE | _IOC_READ, 0x07, length)


def HIDIOCGINPUT(length: int) -> int:
    return _ioc(_IOC_WRITE | _IOC_READ, 0x0A, length)


class HidrawError(OSError):
    pass


# --- report descriptors ----------------------------------------------------

def top_level_usages(descriptor: bytes) -> list[tuple[int, int]]:
    """(usage page, usage) of each top-level collection, in order."""
    usages: list[tuple[int, int]] = []
    page = 0
    local_usages: list[tuple[int | None, int]] = []
    depth = 0
    i = 0
    while i < len(descriptor):
        prefix = descriptor[i]
        if prefix == 0xFE:                       # long item: size, tag, data
            if i + 1 >= len(descriptor):
                break
            i += 3 + descriptor[i + 1]
            continue
        size = (0, 1, 2, 4)[prefix & 3]
        kind = (prefix >> 2) & 3
        tag = prefix >> 4
        value = int.from_bytes(descriptor[i + 1:i + 1 + size], "little")
        i += 1 + size
        if kind == 1 and tag == 0:               # Usage Page
            page = value
        elif kind == 2 and tag == 0:             # Usage (4 bytes: page in the high half)
            local_usages.append((value >> 16, value & 0xFFFF) if size == 4 else (None, value))
        elif kind == 0:                          # main item
            if tag == 0xA:                       # Collection
                if depth == 0:
                    explicit, usage = local_usages[0] if local_usages else (None, 0)
                    usages.append((page if explicit is None else explicit, usage))
                depth += 1
            elif tag == 0xC:                     # End Collection
                depth = max(depth - 1, 0)
            local_usages = []
    return usages


def report_ids(descriptor: bytes) -> list[int]:
    """Every Report ID the descriptor declares (empty: unnumbered reports)."""
    ids = []
    i = 0
    while i < len(descriptor):
        prefix = descriptor[i]
        if prefix == 0xFE:
            if i + 1 >= len(descriptor):
                break
            i += 3 + descriptor[i + 1]
            continue
        size = (0, 1, 2, 4)[prefix & 3]
        if prefix & 0xFC == 0x84 and size:       # global tag 8: Report ID
            value = descriptor[i + 1]
            if value not in ids:
                ids.append(value)
        i += 1 + size
    return ids


def report_sizes(descriptor: bytes) -> dict[str, dict[int, int]]:
    """Descriptor report body sizes in bytes, by type and ID (0 unnumbered).

    Sum all main-item fields, including constant padding; preserve global
    Push/Pop. API buffers add a report-ID byte separately. No device is opened.
    """
    state = {7: 0, 8: 0, 9: 0}  # global report size, ID, count
    stack = []
    bits = {8: {}, 9: {}, 11: {}}  # Input / Output / Feature main items
    at = 0
    while at < len(descriptor):
        prefix = descriptor[at]
        if prefix == 0xFE:
            if at + 2 >= len(descriptor) or at + 3 + descriptor[at + 1] > len(descriptor):
                raise ValueError("truncated HID long item")
            at += 3 + descriptor[at + 1]
            continue
        size = (0, 1, 2, 4)[prefix & 3]
        if at + 1 + size > len(descriptor):
            raise ValueError("truncated HID report descriptor")
        kind, tag = (prefix >> 2) & 3, prefix >> 4
        value = int.from_bytes(descriptor[at + 1:at + 1 + size], "little")
        at += 1 + size
        if kind == 1:
            if tag == 10:
                stack.append(dict(state))
            elif tag == 11:
                if not stack:
                    raise ValueError("unbalanced HID global pop")
                state = stack.pop()
            elif tag in state:
                if tag == 8 and not 1 <= value <= 255:
                    raise ValueError("invalid HID report ID")
                state[tag] = value
        elif kind == 0 and tag in bits:
            if state[7] <= 0 or state[9] <= 0 or state[7] * state[9] > 65535 * 8:
                raise ValueError("invalid HID report size/count")
            rid = state[8]
            bits[tag][rid] = bits[tag].get(rid, 0) + state[7] * state[9]
    if stack:
        raise ValueError("unbalanced HID global push")
    return {name: {rid: (count + 7) // 8 for rid, count in bits[tag].items()}
            for name, tag in (("input", 8), ("output", 9), ("feature", 11))}


# --- enumeration -----------------------------------------------------------

@dataclass(frozen=True)
class HidrawInfo:
    path: bytes
    bus: int
    vid: int
    pid: int
    interface: int | None
    usages: tuple[tuple[int, int], ...]
    report_ids: tuple[int, ...]
    product: str
    manufacturer: str
    serial: str
    phys: str
    release: int | None = None        # USB bcdDevice, e.g. 0x0101
    report_descriptor: bytes = b""
    physical_id: str = ""
    connection_id: str = ""


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _parse_uevent(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        key, _, value = line.partition("=")
        out[key] = value
    return out


def describe_node(entry: Path) -> HidrawInfo | None:
    """Information about one /sys/class/hidraw/<name> entry, or None."""
    device = entry / "device"
    uevent = _parse_uevent(_read(device / "uevent"))
    hid_id = uevent.get("HID_ID", "")
    try:
        bus, vid, pid = (int(part, 16) for part in hid_id.split(":"))
    except ValueError:
        return None
    try:
        descriptor = (device / "report_descriptor").read_bytes()
    except OSError:
        descriptor = b""
    hid_dir = device.resolve()
    interface = None
    usb_dir = None
    number = _read(hid_dir.parent / "bInterfaceNumber")
    if number:
        try:
            interface = int(number, 16)
        except ValueError:
            interface = None
        usb_dir = hid_dir.parent.parent
    product = _read(usb_dir / "product") if usb_dir else ""
    manufacturer = _read(usb_dir / "manufacturer") if usb_dir else ""
    release = None
    bcd = _read(usb_dir / "bcdDevice") if usb_dir else ""
    if bcd:
        try:
            release = int(bcd, 16)
        except ValueError:
            release = None
    if not product:
        product = uevent.get("HID_NAME", "")
    physical_id=(str(usb_dir.resolve()) if usb_dir else
                 uevent.get("HID_PHYS", "").rsplit('/input',1)[0] or str(hid_dir))
    connection_id=(_read(usb_dir/'devnum')+'/' if usb_dir else '')+hid_dir.name
    return HidrawInfo(
        path=f"/dev/{entry.name}".encode(), bus=bus, vid=vid & 0xFFFF, pid=pid & 0xFFFF,
        interface=interface, usages=tuple(top_level_usages(descriptor)),
        report_ids=tuple(report_ids(descriptor)), product=product,
        manufacturer=manufacturer, serial=uevent.get("HID_UNIQ", "") or (_read(usb_dir/'serial') if usb_dir else ''),
        phys=uevent.get("HID_PHYS", ""), release=release, report_descriptor=descriptor,
        physical_id=physical_id,connection_id=connection_id)


def enumerate_hidraw(root: Path = SYSFS_HIDRAW) -> list[HidrawInfo]:
    if not root.is_dir():
        return []
    nodes = []
    for entry in sorted(root.iterdir(), key=lambda p: (len(p.name), p.name)):
        info = describe_node(entry)
        if info is not None:
            nodes.append(info)
    return nodes


# --- device access ---------------------------------------------------------

class HidrawDevice:
    """An open /dev/hidraw* node."""

    def __init__(self, path: bytes | str):
        self.path = os.fsdecode(path)
        try:
            self.fd = os.open(self.path, os.O_RDWR | os.O_CLOEXEC | os.O_NONBLOCK)
        except OSError as exc:
            raise HidrawError(exc.errno, f"cannot open {self.path}: {exc.strerror}") from None

    def close(self) -> None:
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _ioctl(self, request: int, buf: bytearray) -> int:
        try:
            return fcntl.ioctl(self.fd, request, buf, True)
        except OSError as exc:
            raise HidrawError(exc.errno, f"{self.path}: ioctl failed: {exc.strerror}") from None

    def raw_info(self) -> tuple[int, int, int]:
        buf = bytearray(8)
        self._ioctl(HIDIOCGRAWINFO, buf)
        bus, vid, pid = struct.unpack("<Ihh", buf)
        return bus, vid & 0xFFFF, pid & 0xFFFF

    def report_descriptor(self) -> bytes:
        size = bytearray(4)
        self._ioctl(HIDIOCGRDESCSIZE, size)
        length = int.from_bytes(size, "little")
        buf = bytearray(4 + HID_MAX_DESCRIPTOR_SIZE)
        buf[0:4] = length.to_bytes(4, "little")
        self._ioctl(HIDIOCGRDESC, buf)
        return bytes(buf[4:4 + length])

    def send_feature(self, data: bytes) -> int:
        buf = bytearray(data)
        return self._ioctl(HIDIOCSFEATURE(len(buf)), buf)

    def get_feature(self, report_id: int, length: int) -> bytes:
        buf = bytearray(length)
        buf[0] = report_id
        count = self._ioctl(HIDIOCGFEATURE(length), buf)
        return bytes(buf[:count])

    def get_input(self, report_id: int, length: int) -> bytes:
        buf = bytearray(length)
        buf[0] = report_id
        count = self._ioctl(HIDIOCGINPUT(length), buf)
        return bytes(buf[:count])

    def write(self, data: bytes) -> int:
        try:
            return os.write(self.fd, bytes(data))
        except OSError as exc:
            raise HidrawError(exc.errno, f"{self.path}: write failed: {exc.strerror}") from None

    def read(self, length: int, timeout_ms: int) -> bytes:
        """One input report, or b"" if none arrives within the timeout."""
        poller = select.poll()
        poller.register(self.fd, select.POLLIN)
        ready=poller.poll(max(timeout_ms, 0))
        if not ready:
            return b""
        if any(flags & (select.POLLERR|select.POLLHUP|select.POLLNVAL) for _,flags in ready):
            raise HidrawError(errno.ENODEV,f"{self.path}: device disconnected")
        try:
            return os.read(self.fd, length)
        except BlockingIOError:
            return b""
        except OSError as exc:
            if exc.errno == errno.EAGAIN:
                return b""
            raise HidrawError(exc.errno, f"{self.path}: read failed: {exc.strerror}") from None

    def drain(self, length: int = 64, max_reports: int = 512) -> int:
        """Discard queued reports, bounded even when a mouse keeps streaming."""
        dropped = 0
        while dropped < max_reports and self.read(length, 0):
            dropped += 1
        return dropped
