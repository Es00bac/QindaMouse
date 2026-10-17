"""uinput: virtual input devices the service writes events into.

Sources (this machine's uapi headers):

- ``/usr/include/linux/uinput.h``: ``UINPUT_IOCTL_BASE 'U'``,
  ``UI_DEV_CREATE _IO('U', 1)``, ``UI_DEV_DESTROY _IO('U', 2)``,
  ``UI_DEV_SETUP _IOW('U', 3, struct uinput_setup)``,
  ``UI_ABS_SETUP _IOW('U', 4, struct uinput_abs_setup)``, ``UI_SET_EVBIT``
  .. ``UI_SET_PROPBIT`` ``_IOW('U', 100..110, int)`` (108 ``UI_SET_PHYS`` takes
  a ``char*``), ``UINPUT_MAX_NAME_SIZE 80``; ``struct uinput_setup`` is
  ``struct input_id`` + ``char name[80]`` + ``__u32 ff_effects_max``;
  ``struct uinput_abs_setup`` is ``__u16 code`` (two bytes of padding before
  the ``__s32`` fields) + ``struct input_absinfo``.
- ``/usr/include/linux/input.h``: ``struct input_id``, ``struct input_absinfo``,
  ``struct input_event`` (see ``evdev``).

The UI_SET_*BIT requests take the code by value. Events are written as
``struct input_event`` records; each batch ends with EV_SYN/SYN_REPORT so a
reader sees it as one frame. Closing the descriptor destroys the device too,
so a crash never leaves one behind.
"""
from __future__ import annotations

import os
import struct
from fcntl import ioctl as _sys_ioctl

from . import codes as c
from .evdev import ABSINFO, INPUT_ID, INT, Capabilities, _IO, _IOW, pack_event

UINPUT_MAX_NAME_SIZE = 80
UINPUT_SETUP = struct.Struct(f"@{INPUT_ID.format[1:]}{UINPUT_MAX_NAME_SIZE}sI")
UINPUT_ABS_SETUP = struct.Struct("@H2x" + ABSINFO.format[1:])

UI_DEV_CREATE = _IO("U", 1)
UI_DEV_DESTROY = _IO("U", 2)
UI_DEV_SETUP = _IOW("U", 3, UINPUT_SETUP.size)
UI_ABS_SETUP = _IOW("U", 4, UINPUT_ABS_SETUP.size)
UI_SET_EVBIT = _IOW("U", 100, INT)
UI_SET_KEYBIT = _IOW("U", 101, INT)
UI_SET_RELBIT = _IOW("U", 102, INT)
UI_SET_ABSBIT = _IOW("U", 103, INT)
UI_SET_MSCBIT = _IOW("U", 104, INT)
UI_SET_LEDBIT = _IOW("U", 105, INT)
UI_SET_SNDBIT = _IOW("U", 106, INT)
UI_SET_PHYS = _IOW("U", 108, struct.calcsize("P"))
UI_SET_SWBIT = _IOW("U", 109, INT)
UI_SET_PROPBIT = _IOW("U", 110, INT)

_SET_BIT = {c.EV_KEY: UI_SET_KEYBIT, c.EV_REL: UI_SET_RELBIT, c.EV_MSC: UI_SET_MSCBIT,
            c.EV_LED: UI_SET_LEDBIT, c.EV_SND: UI_SET_SNDBIT, c.EV_SW: UI_SET_SWBIT}

PATH = "/dev/uinput"
PHYS_PREFIX = "qindamouse"        # marks the service's own devices

# Tests replace this to run without /dev/uinput.
_ioctl = _sys_ioctl


class UinputError(OSError):
    pass


def pack_setup(name: str, bustype: int, vendor: int, product: int, version: int) -> bytes:
    raw = name.encode("utf-8", "replace")[:UINPUT_MAX_NAME_SIZE - 1]
    return UINPUT_SETUP.pack(bustype, vendor, product, version, raw, 0)


def pack_abs_setup(code: int, absinfo) -> bytes:
    return UINPUT_ABS_SETUP.pack(code, *absinfo)


def actions_capabilities() -> Capabilities:
    """The device QindaMouse's own actions come from: every key and media key it
    can send, the mouse buttons, wheel and pointer motion."""
    return Capabilities(codes={c.EV_KEY: set(c.ACTION_KEYS) | set(c.ACTION_BUTTONS),
                               c.EV_REL: {c.REL_X, c.REL_Y, c.REL_WHEEL, c.REL_HWHEEL}},
                        repeat=(250, 33))


class VirtualDevice:
    """One uinput device. Tracks what it holds down, so ``release_all`` can
    let go of every key and button before it is destroyed."""

    def __init__(self, name: str, caps: Capabilities, *, bustype: int = c.BUS_VIRTUAL,
                 vendor: int = 0, product: int = 0, version: int = 1, phys: str = "",
                 path: str = PATH, opener=os.open):
        self.name = name
        self.caps = caps
        try:
            self.fd = opener(path, os.O_WRONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        except OSError as exc:
            raise UinputError(exc.errno, f"cannot open {path}: {exc.strerror}") from None
        self.created = False
        self._held: dict[int, int] = {}        # EV_KEY code -> how many presses hold it
        try:
            self._setup(name, bustype, vendor, product, version, phys or PHYS_PREFIX)
        except Exception:
            os.close(self.fd)
            self.fd = -1
            raise

    def fileno(self) -> int:
        return self.fd

    def _call(self, request: int, arg=0) -> None:
        try:
            _ioctl(self.fd, request, arg)
        except OSError as exc:
            raise UinputError(exc.errno, f"uinput ioctl 0x{request:08x} failed: "
                                         f"{exc.strerror}") from None

    def _setup(self, name, bustype, vendor, product, version, phys) -> None:
        caps = self.caps
        for ev_type in sorted(caps.types):
            self._call(UI_SET_EVBIT, ev_type)
        for ev_type, codes in sorted(caps.codes.items()):
            request = _SET_BIT.get(ev_type)
            if request is not None:
                for code in sorted(codes):
                    self._call(request, code)
        for axis, info in sorted(caps.absinfo.items()):
            self._call(UI_ABS_SETUP, pack_abs_setup(axis, info))
        for prop in sorted(caps.props):
            self._call(UI_SET_PROPBIT, prop)
        self._call(UI_SET_PHYS, phys.encode("utf-8", "replace") + b"\0")
        self._call(UI_DEV_SETUP, pack_setup(name, bustype, vendor, product, version))
        self._call(UI_DEV_CREATE)
        self.created = True
        if caps.repeat:                        # the kernel repeats held keys itself
            delay, period = caps.repeat
            self._write([(c.EV_REP, c.REP_DELAY, delay), (c.EV_REP, c.REP_PERIOD, period)])

    def _write(self, events) -> None:
        data = b"".join(pack_event(t, code, v) for t, code, v in events)
        try:
            os.write(self.fd, data)
        except OSError as exc:
            raise UinputError(exc.errno, f"uinput write failed: {exc.strerror}") from None

    def emit(self, events) -> None:
        """Write ``events`` (type, code, value) as one frame, ending with SYN_REPORT.
        Key presses and releases go through the hold count."""
        frame = []
        for ev_type, code, value in events:
            if ev_type == c.EV_KEY and value in (0, 1):
                count = self._held.get(code, 0)
                if value:
                    self._held[code] = count + 1
                    if count:
                        continue
                else:
                    if not count:
                        continue
                    if count > 1:
                        self._held[code] = count - 1
                        continue
                    del self._held[code]
            frame.append((ev_type, code, value))
        if frame:
            self._write(frame + [(c.EV_SYN, c.SYN_REPORT, 0)])

    @property
    def held(self) -> set[int]:
        return set(self._held)

    def release_all(self) -> None:
        if self.fd < 0 or not self._held:
            return
        frame = [(c.EV_KEY, code, 0) for code in sorted(self._held)]
        self._held.clear()
        self._write(frame + [(c.EV_SYN, c.SYN_REPORT, 0)])

    def close(self) -> None:
        """Release what is held, destroy the device and close it. Safe to repeat."""
        if self.fd < 0:
            return
        try:
            try:
                self.release_all()
            finally:
                if self.created:
                    try:
                        _ioctl(self.fd, UI_DEV_DESTROY, 0)
                    except OSError:
                        pass              # closing the descriptor destroys it as well
                    self.created = False
        finally:
            os.close(self.fd)
            self.fd = -1
