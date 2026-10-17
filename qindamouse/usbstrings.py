"""Read an indexed USB string from the USB parent of a matched hidraw node.

Only standard device-to-host GET_DESCRIPTOR requests are issued. USBFS has
no hidraw equivalent for arbitrary string indices; Corsair selects its host
protocol with string 4 (NXP) or 5 (Bragi). No interface is claimed or reset.
ABI: linux/usbdevice_fs.h usbdevfs_ctrltransfer and USBDEVFS_CONTROL.
"""
from __future__ import annotations

import ctypes
import fcntl
import os
from pathlib import Path


class Control(ctypes.Structure):
    _fields_ = [("request_type", ctypes.c_uint8), ("request", ctypes.c_uint8),
                ("value", ctypes.c_uint16), ("index", ctypes.c_uint16),
                ("length", ctypes.c_uint16), ("timeout", ctypes.c_uint),
                ("data", ctypes.c_void_p)]


USBDEVFS_CONTROL = (3 << 30) | (ctypes.sizeof(Control) << 16) | (ord("U") << 8)


def string_descriptor(hidraw_path, index: int, *, sys_root=Path("/sys"),
                      dev_root=Path("/dev"), expected=None, opener=None, ioctl=None) -> str:
    """Read UTF-16 string ``index``; refuse a mismatched USB parent or bad reply."""
    if type(index) is not int or not 1 <= index <= 255:
        raise ValueError("USB string index must be 1-255")
    opener = opener or os.open
    ioctl = ioctl or fcntl.ioctl
    name = Path(os.fsdecode(hidraw_path)).name
    path = (Path(sys_root) / "class/hidraw" / name / "device").resolve(strict=True)
    for parent in (path, *path.parents):
        if (parent / "busnum").exists() and (parent / "devnum").exists():
            break
    else:
        raise OSError("the hidraw node has no USB parent")
    identity = tuple(int((parent / field).read_text().strip(), 16)
                     for field in ("idVendor", "idProduct"))
    if expected is not None and identity != tuple(expected):
        raise OSError("USB parent identity changed; reconnect the mouse")
    bus, device = (int((parent / field).read_text().strip()) for field in ("busnum", "devnum"))
    if not (1 <= bus <= 999 and 1 <= device <= 999):
        raise OSError("invalid USB bus/device number")
    # Linux usbdev_do_ioctl requires FMODE_WRITE even for device-to-host
    # standard descriptor requests. The request vocabulary remains read-only.
    fd = opener(str(Path(dev_root) / "bus/usb" / f"{bus:03d}" / f"{device:03d}"),
                os.O_RDWR | os.O_CLOEXEC)

    def get(string_index, language):
        data = ctypes.create_string_buffer(255)
        control = Control(0x80, 6, 0x0300 | string_index, language, 255, 1000,
                          ctypes.addressof(data))
        # A mutable argument makes fcntl return the kernel byte count instead
        # of an immutable copy of the control structure.
        size = ioctl(fd, USBDEVFS_CONTROL, bytearray(bytes(control)), True)
        raw = data.raw[:size]
        if len(raw) < 2 or raw[1] != 3 or raw[0] < 2 or raw[0] > len(raw) or raw[0] % 2:
            raise OSError("invalid USB string descriptor")
        return raw[2:raw[0]]

    try:
        languages = get(0, 0)
        if not languages:
            raise OSError("USB device reports no string languages")
        supported = [int.from_bytes(languages[i:i + 2], "little")
                     for i in range(0, len(languages), 2)]
        language = 0x0409 if 0x0409 in supported else supported[0]
        return get(index, language).decode("utf-16-le", "strict")
    finally:
        os.close(fd)
