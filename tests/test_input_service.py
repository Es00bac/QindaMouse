"""The input service (qindamouse/input, software.py, service.py), offline.

Nothing here opens /dev/input, /dev/uinput or a hidraw node: event nodes are
pipes, uinput devices are temporary files, ioctls go to ``FakeKernel``, and
sysfs is a directory tree built per test.
"""
from __future__ import annotations

import dataclasses
import errno
import os
import re
import socket
import struct
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from qindamouse import actions as act  # noqa: E402
from qindamouse import registry  # noqa: E402
from qindamouse import software as sw  # noqa: E402
from qindamouse.driver import (_DRIVERS, Driver, HidNode, WriteBlocked, WriteStep,  # noqa: E402
                               register)
from qindamouse.input import codes as c  # noqa: E402
from qindamouse.input import engine as eng  # noqa: E402
from qindamouse.input import evdev, status, uinput, x11  # noqa: E402
from qindamouse.model import MacroEvent, default_config  # noqa: E402
from qindamouse.session import DeviceEntry, MouseSession, SessionError  # noqa: E402

UAPI = Path("/usr/include/linux")
LP64 = struct.calcsize("l") == 8


# --- fakes --------------------------------------------------------------------------

class FakeKernel:
    """Stands in for fcntl.ioctl: records every call, answers evdev queries from
    per-descriptor device descriptions."""

    def __init__(self):
        self.calls: list[tuple[int, int, object]] = []
        self.devices: dict[int, dict] = {}

    def add(self, fd, *, name="Test Mouse", bits=None, ident=(3, 0x25A7, 0xFA07, 0x111),
            down=(), rep=None, absinfo=None):
        self.devices[fd] = {"name": name, "bits": bits or {}, "id": ident, "down": set(down),
                            "rep": rep, "abs": absinfo or {}}

    def __call__(self, fd, request, arg=0, mutate=True):
        self.calls.append((fd, request, arg if isinstance(arg, int) else bytes(arg)))
        dev = self.devices.get(fd)
        if (request >> 8) & 0xFF != ord("E") or dev is None or isinstance(arg, int):
            return 0
        nr = evdev.ioc_nr(request)
        if nr == 0x06:
            raw = dev["name"].encode() + b"\0"
            arg[:len(raw)] = raw
        elif nr == 0x07:
            raise OSError(errno.ENOENT, "no phys")
        elif nr == 0x02:
            arg[:] = evdev.INPUT_ID.pack(*dev["id"])
        elif nr == 0x03:
            if dev["rep"] is None:
                raise OSError(errno.EINVAL, "no repeat")
            arg[:] = evdev.REPEAT.pack(*dev["rep"])
        elif nr == 0x09:
            arg[:] = evdev.encode_bits((), len(arg) * 8 - 1)
        elif nr == 0x18:
            arg[:] = evdev.encode_bits(dev["down"], len(arg) * 8 - 1)
        elif 0x20 <= nr < 0x40:
            types = set(dev["bits"]) | ({c.EV_REP} if dev["rep"] else set())
            bits = types if nr == 0x20 else dev["bits"].get(nr - 0x20, set())
            arg[:] = evdev.encode_bits(bits, len(arg) * 8 - 1)
        elif 0x40 <= nr < 0x80:
            arg[:] = evdev.ABSINFO.pack(*dev["abs"].get(nr - 0x40, (0,) * 6))
        return 0

    def requests(self, fd=None):
        return [r for f, r, _ in self.calls if fd is None or f == fd]


class FileOpener:
    """uinput devices as temporary files, so what a device wrote can be read back."""

    def __init__(self, root: Path):
        self.root = root
        self.files: list[Path] = []
        self.fds: list[int] = []

    def __call__(self, path, flags):
        target = self.root / f"uinput-{len(self.files)}"
        self.files.append(target)
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        self.fds.append(fd)
        return fd

    def events(self, index: int):
        return evdev.unpack_events(self.files[index].read_bytes())


def frame(*events):
    return b"".join(evdev.pack_event(*e) for e in events) + \
        evdev.pack_event(c.EV_SYN, c.SYN_REPORT, 0)


def make_sysfs(root: Path, interfaces, nested=()):
    """A USB mouse at sys/devices/usb1/1-2: ``interfaces`` is a list of input
    devices per USB interface, (event number, name, key codes, pointer); the
    hidraw node hidraw0 belongs to interface 1. ``nested`` adds HID devices
    inside interface 1's HID device (a receiver's paired devices)."""
    sys_root = root / "sys"
    usb = sys_root / "devices/usb1/1-2"
    hid_dirs = []
    for number, inputs in enumerate(interfaces):
        iface = usb / f"1-2:1.{number}"
        iface.mkdir(parents=True)
        (iface / "bInterfaceNumber").write_text(f"{number:02x}\n")
        hid = iface / f"0003:25A7:FA07.000{number + 1}"
        hid.mkdir()
        (hid / "report_descriptor").write_bytes(b"\x05\x01")
        hid_dirs.append(hid)
        _inputs(hid, inputs)
    for index, inputs in enumerate(nested):
        child = hid_dirs[1] / f"0003:25A7:40{index}0.00{index + 5}"
        child.mkdir()
        (child / "report_descriptor").write_bytes(b"\x05\x01")
        _inputs(child, inputs)
    link = sys_root / "class/hidraw/hidraw0"
    link.mkdir(parents=True)
    (hid_dirs[1] / "hidraw/hidraw0").mkdir(parents=True)
    os.symlink(hid_dirs[1], link / "device")
    return sys_root


def _inputs(hid: Path, inputs):
    for event, name, keys, pointer in inputs:
        d = hid / f"input/input{event}"
        (d / f"event{event}").mkdir(parents=True)
        (d / "name").write_text(name + "\n")
        (d / "phys").write_text(f"usb-1-2/input{event}\n")
        (d / "capabilities").mkdir()
        words = [0] * 12
        for k in keys:
            words[k // 64] |= 1 << (k % 64)
        while len(words) > 1 and not words[-1]:
            words.pop()
        (d / "capabilities/key").write_text(" ".join(f"{w:x}" for w in reversed(words)) + "\n")
        (d / "capabilities/rel").write_text("103\n" if pointer else "0\n")


# --- ioctl numbers, structs, codes ----------------------------------------------------

class IoctlAndStructTests(unittest.TestCase):
    def test_request_numbers_follow_the_ioc_encoding(self):
        # _IOC(dir, type, nr, size) = dir << 30 | size << 16 | type << 8 | nr
        self.assertEqual(evdev.EVIOCGRAB, 0x40044590)
        self.assertEqual(evdev.EVIOCGNAME(256), 0x81004506)
        self.assertEqual(evdev.EVIOCGID, 0x80084502)
        self.assertEqual(evdev.EVIOCGREP, 0x80084503)
        self.assertEqual(evdev.EVIOCGBIT(c.EV_KEY, 96), 0x80604521)
        self.assertEqual(evdev.EVIOCGKEY(96), 0x80604518)
        self.assertEqual(evdev.EVIOCGABS(0x20), 0x80184560)
        self.assertEqual(uinput.UI_DEV_CREATE, 0x5501)
        self.assertEqual(uinput.UI_DEV_DESTROY, 0x5502)
        self.assertEqual(uinput.UI_DEV_SETUP, 0x405C5503)
        self.assertEqual(uinput.UI_ABS_SETUP, 0x401C5504)
        self.assertEqual(uinput.UI_SET_EVBIT, 0x40045564)
        self.assertEqual(uinput.UI_SET_KEYBIT, 0x40045565)
        self.assertEqual(uinput.UI_SET_PROPBIT, 0x4004556E)
        if LP64:
            self.assertEqual(uinput.UI_SET_PHYS, 0x4008556C)

    def test_struct_layouts(self):
        if LP64:
            self.assertEqual(evdev.INPUT_EVENT.size, 24)
        raw = evdev.pack_event(c.EV_KEY, c.KEY["F13"], 1, 5, 7)
        self.assertEqual(evdev.unpack_events(raw + raw[:5]), [(c.EV_KEY, 183, 1)])
        self.assertEqual(raw[-8:], struct.pack("@HHi", 1, 183, 1))
        setup = uinput.pack_setup("Mouse", 3, 0x25A7, 0xFA07, 0x0111)
        self.assertEqual(len(setup), 92)                   # input_id + name[80] + __u32
        self.assertEqual(setup[:8], struct.pack("@HHHH", 3, 0x25A7, 0xFA07, 0x0111))
        self.assertEqual(setup[8:14], b"Mouse\0")
        self.assertEqual(setup[88:], b"\0\0\0\0")
        absolute = uinput.pack_abs_setup(0x20, (5, 0, 100, 0, 0, 0))
        self.assertEqual(len(absolute), 28)                # __u16 code, padding, absinfo
        self.assertEqual(absolute[4:8], struct.pack("@i", 5))

    def test_bit_arrays_and_sysfs_capabilities(self):
        bits = {0, 1, 63, 64, 183, 0x110, c.KEY_MAX}
        buf = evdev.encode_bits(bits, c.KEY_MAX)
        self.assertEqual(len(buf), len(evdev.bits_buffer(c.KEY_MAX)))
        self.assertEqual(evdev.decode_bits(buf), bits)
        # a keyboard's consumer-control capabilities/key, from a real sysfs
        sample = ("3f00033fff 0 0 483ffff17aff32d bfd4444600000000 1 130ff38b17d000 "
                  "677bfad9415fed 19ed68000004400 10000002")
        keys = evdev.sysfs_bits(sample)
        self.assertIn(c.KEY["PLAYPAUSE"], keys)
        self.assertIn(c.KEY["VOLUMEUP"], keys)
        self.assertNotIn(c.KEY["F13"], keys)
        self.assertEqual(evdev.sysfs_bits("103"), {0, 1, 8})          # REL_X, REL_Y, REL_WHEEL

    @unittest.skipUnless((UAPI / "input-event-codes.h").exists(), "uapi headers not installed")
    def test_codes_match_the_uapi_headers(self):
        defines = {}
        for header in ("input-event-codes.h", "input.h"):
            for line in (UAPI / header).read_text().splitlines():
                m = re.match(r"#define\s+(\w+)\s+(0x[0-9a-fA-F]+|\d+)\b", line)
                if m:
                    defines[m.group(1)] = int(m.group(2), 0)
        for name in ("EV_SYN", "EV_KEY", "EV_REL", "EV_ABS", "EV_MSC", "EV_SW", "EV_LED",
                     "EV_SND", "EV_REP", "EV_FF", "EV_MAX", "SYN_REPORT", "SYN_DROPPED",
                     "KEY_MAX", "REL_MAX", "ABS_MAX", "MSC_MAX", "LED_MAX", "SND_MAX",
                     "SW_MAX", "FF_MAX", "INPUT_PROP_MAX", "REL_X", "REL_Y", "REL_WHEEL",
                     "REL_HWHEEL", "MSC_SCAN", "REP_DELAY", "REP_PERIOD", "BTN_LEFT",
                     "BTN_RIGHT", "BTN_MIDDLE", "BTN_SIDE", "BTN_EXTRA", "BTN_TASK",
                     "BUS_VIRTUAL"):
            self.assertEqual(getattr(c, name), defines[name], name)
        for name, value in c.KEY.items():
            self.assertEqual(value, defines[f"KEY_{name}"], f"KEY_{name}")
        uinput_h = (UAPI / "uinput.h").read_text()
        self.assertIn("#define UINPUT_MAX_NAME_SIZE\t80", uinput_h)
        for nr, name in ((1, "UI_DEV_CREATE"), (2, "UI_DEV_DESTROY")):
            self.assertRegex(uinput_h, rf"#define {name}\s+_IO\(UINPUT_IOCTL_BASE, {nr}\)")

    def test_hid_tables(self):
        self.assertEqual(c.HID_KEYS[0x04], c.KEY["A"])
        self.assertEqual(c.HID_KEYS[0x1E], c.KEY["1"])
        self.assertEqual(c.HID_KEYS[0x68], c.KEY["F13"])
        self.assertEqual(c.HID_KEYS[0xE1], c.KEY["LEFTSHIFT"])
        self.assertEqual(c.CONSUMER_KEYS[0xCD], c.KEY["PLAYPAUSE"])
        from qindamouse import keys
        self.assertFalse(set(keys.KEY_NAMES) - set(c.HID_KEYS), "a key the UI offers has no code")
        self.assertFalse(set(keys.CONSUMER_NAMES) - set(c.CONSUMER_KEYS))
        self.assertEqual(c.untypable("héllo wörld!"), "éö")


# --- discovery and devices ---------------------------------------------------------------

class DiscoveryTests(unittest.TestCase):
    def test_event_nodes_of_the_mouse_and_its_pointer_children_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sys_root = make_sysfs(root, [
                [(5, "Venus Mouse", (c.BTN_LEFT, c.BTN_RIGHT), True)],
                [(6, "Venus Keyboard", (c.KEY["1"], c.KEY["F13"]), False)]],
                nested=[[(9, "Paired Mouse", (c.BTN_LEFT,), True)],
                        [(10, "Paired Keyboard", (c.KEY["A"],), False)]])
            found = evdev.find_inputs(b"/dev/hidraw0", sys_root, root / "dev")
            self.assertEqual([i.devnode for i in found], [
                str(root / "dev/input/event5"), str(root / "dev/input/event6"),
                str(root / "dev/input/event9")])
            keyboard = found[1]
            self.assertEqual(keyboard.name, "Venus Keyboard")
            self.assertIn(c.KEY["F13"], keyboard.key_bits)
            self.assertTrue(found[0].pointer)
            self.assertEqual(evdev.find_inputs(b"/dev/hidraw7", sys_root), [])

    def test_event_node_reads_queries_and_grabs_through_ioctls(self):
        kernel = FakeKernel()
        r, w = os.pipe()
        os.set_blocking(r, False)
        kernel.add(r, name="Venus Keyboard", rep=(300, 40),
                   bits={c.EV_KEY: {c.KEY["1"], c.KEY["F13"]}, c.EV_MSC: {c.MSC_SCAN}})
        with mock.patch.object(evdev, "_ioctl", kernel):
            node = evdev.EventNode("/dev/input/event6", fd=r)
            self.assertEqual(node.name(), "Venus Keyboard")
            caps = node.capabilities()
            self.assertEqual(caps.keys(), {c.KEY["1"], c.KEY["F13"]})
            self.assertEqual(caps.repeat, (300, 40))
            self.assertEqual(caps.types, {c.EV_KEY, c.EV_MSC, c.EV_REP})
            self.assertEqual(node.device_id(), (3, 0x25A7, 0xFA07, 0x111))
            node.grab()
            data = frame((c.EV_MSC, c.MSC_SCAN, 0x70068), (c.EV_KEY, c.KEY["F13"], 1))
            os.write(w, data[:30])
            first = node.read()                       # half an event stays buffered
            os.write(w, data[30:])
            self.assertEqual(first + node.read(), [(c.EV_MSC, c.MSC_SCAN, 0x70068),
                                                   (c.EV_KEY, 183, 1), (0, 0, 0)])
            node.close()
        self.assertIn((r, evdev.EVIOCGRAB, 1), kernel.calls)
        self.assertIn((r, evdev.EVIOCGRAB, 0), kernel.calls)
        os.close(w)

    def test_handoff_releases_even_when_a_physical_release_races_ungrab(self):
        key = c.KEY["1"]
        desktop, kernel_down = {key}, {key}
        with tempfile.TemporaryFile() as file:
            node = evdev.EventNode("synthetic event node", fd=os.dup(file.fileno()))
            node.grabbed = True

            def ioctl(fd, request, arg):
                if request == evdev.EVIOCGRAB and not arg:
                    kernel_down.clear()   # physical release while the grab still hides it

            def write(fd, data):
                for kind, code, value in evdev.unpack_events(data):
                    if kind == c.EV_KEY and bool(value) != (code in kernel_down):
                        (kernel_down.add if value else kernel_down.discard)(code)
                        if not node.grabbed:
                            (desktop.add if value else desktop.discard)(code)
                return len(data)

            with mock.patch.object(evdev, "_ioctl", ioctl), mock.patch.object(os, "write", write):
                node.handoff_releases({key})
                self.assertFalse(desktop)
                self.assertFalse(kernel_down)
                self.assertFalse(node.grabbed)
                node.close()

    def test_virtual_device_declares_writes_and_releases(self):
        kernel = FakeKernel()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(uinput, "_ioctl", kernel):
            opener = FileOpener(Path(tmp))
            caps = evdev.Capabilities(codes={c.EV_KEY: {c.KEY["A"], c.BTN_LEFT},
                                             c.EV_REL: {c.REL_X}},
                                      absinfo={0x20: (0, 0, 100, 0, 0, 0)}, repeat=(250, 33))
            dev = uinput.VirtualDevice("Clone", caps, vendor=0x25A7, product=0xFA07,
                                       phys="qindamouse:test", opener=opener)
            fd = opener.fds[0]
            calls = [(r, a) for f, r, a in kernel.calls if f == fd]
            self.assertIn((uinput.UI_SET_EVBIT, c.EV_KEY), calls)
            self.assertIn((uinput.UI_SET_EVBIT, c.EV_REP), calls)
            self.assertIn((uinput.UI_SET_KEYBIT, c.BTN_LEFT), calls)
            self.assertIn((uinput.UI_SET_RELBIT, c.REL_X), calls)
            self.assertIn((uinput.UI_ABS_SETUP, uinput.pack_abs_setup(0x20, (0, 0, 100, 0, 0, 0))),
                          calls)
            self.assertIn((uinput.UI_SET_PHYS, b"qindamouse:test\0"), calls)
            requests = [r for r, _ in calls]
            self.assertLess(requests.index(uinput.UI_DEV_SETUP), requests.index(uinput.UI_DEV_CREATE))
            dev.emit([(c.EV_KEY, c.KEY["A"], 1)])
            dev.emit([(c.EV_KEY, c.KEY["A"], 1)])          # held twice: one press reaches out
            dev.emit([(c.EV_KEY, c.KEY["A"], 0)])          # still held once: nothing
            dev.emit([(c.EV_KEY, c.BTN_LEFT, 1), (c.EV_REL, c.REL_X, 4)])
            dev.close()
            dev.close()                                    # a second close does nothing
            events = opener.events(0)
            self.assertEqual(events[:2], [(c.EV_REP, c.REP_DELAY, 250),
                                          (c.EV_REP, c.REP_PERIOD, 33)])
            self.assertEqual(events[2:], [
                (c.EV_KEY, 30, 1), (0, 0, 0),
                (c.EV_KEY, c.BTN_LEFT, 1), (c.EV_REL, c.REL_X, 4), (0, 0, 0),
                (c.EV_KEY, 30, 0), (c.EV_KEY, c.BTN_LEFT, 0), (0, 0, 0)])   # release_all
            destroy = [r for f, r, _ in kernel.calls if r == uinput.UI_DEV_DESTROY]
            self.assertEqual(destroy, [uinput.UI_DEV_DESTROY])


# --- the engine --------------------------------------------------------------------------

class Clock:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


class Recorder:
    def __init__(self, clock):
        self.clock, self.frames = clock, []

    def emit(self, events):
        self.frames.append((round((self.clock.t - 100.0) * 1000), list(events)))


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.out = Recorder(self.clock)
        self.started = []
        self.engine = eng.Engine(self.out, self.clock, run_program=self._run)

    def _run(self, argv):
        self.started.append(argv)
        return mock.Mock(poll=lambda: 0)

    def advance(self, ms):
        end = self.clock.t + ms / 1000
        while (due := self.engine.next_due()) is not None and due <= end:
            self.clock.t = due
            self.engine.run_due(due)
        self.clock.t = end

    def library(self):
        return {0: eng.macro_steps([MacroEvent("key", 0x04, True, 20),
                                    MacroEvent("key", 0x04, False, 30),
                                    MacroEvent("macro", 1, True, 0)]),
                1: eng.macro_steps([MacroEvent("key", 0x05, True, 5),
                                    MacroEvent("key", 0x05, False, 0)])}

    def test_macro_order_and_timing(self):
        A, B = c.KEY["A"], c.KEY["B"]
        self.engine.press(("m", "side-1"), act.make("host-macro", macro=0, mode="count",
                                                    count=2), self.library())
        self.engine.release(("m", "side-1"))           # a counted macro plays on
        self.advance(500)
        self.assertEqual(self.out.frames, [
            (0, [(1, A, 1)]), (20, [(1, A, 0)]), (50, [(1, B, 1)]),
            (55, [(1, B, 0), (1, A, 1)]), (75, [(1, A, 0)]), (105, [(1, B, 1)]),
            (110, [(1, B, 0)])])
        self.assertFalse(self.engine.busy())

    def test_nested_macro_call_runs_before_its_own_trailing_delay(self):
        A, B = c.KEY["A"], c.KEY["B"]
        library = {
            0: eng.macro_steps([MacroEvent("macro", 1, True, 100),   # call, then pause
                                MacroEvent("key", 0x05, True, 0),
                                MacroEvent("key", 0x05, False, 0)]),
            1: eng.macro_steps([MacroEvent("key", 0x04, True, 10),   # a 10 ms A tap
                                MacroEvent("key", 0x04, False, 0)])}
        self.engine.press(("m", "n"), act.make("host-macro", macro=0), library)
        self.advance(200)
        self.assertEqual(self.out.frames, [(0, [(1, A, 1)]), (10, [(1, A, 0)]),
                                           (110, [(1, B, 1), (1, B, 0)])])  # child first, then the call's delay
        self.out.frames.clear()
        self.clock.t = 100.0
        library[1] = eng.macro_steps([MacroEvent("key", 0x04, True, 10),
                                      MacroEvent("key", 0x04, False, 20)])
        self.engine.press(("m", "n"), act.make("host-macro", macro=0), library)
        self.advance(200)
        self.assertEqual(self.out.frames, [(0, [(1, A, 1)]), (10, [(1, A, 0)]),
                                           (130, [(1, B, 1), (1, B, 0)])])  # the child's own pauses, then the call's delay
        self.assertFalse(self.engine.busy())

    def test_hold_and_toggle_stop_and_release(self):
        B = c.KEY["B"]
        lib = self.library()
        self.engine.press(("m", "x"), act.make("host-macro", macro=1, mode="hold"), lib)
        self.advance(12)                              # 5 ms of macro, padded to 10 ms loops
        self.engine.release(("m", "x"))
        self.assertEqual(self.out.frames, [(0, [(1, B, 1)]), (5, [(1, B, 0)]),
                                           (10, [(1, B, 1)]), (12, [(1, B, 0)])])
        self.out.frames.clear()
        toggle = act.make("host-macro", macro=1, mode="toggle")
        self.engine.press(("m", "y"), toggle, lib)
        self.engine.release(("m", "y"))               # a toggle keeps going
        self.advance(25)
        self.engine.press(("m", "y"), toggle, lib)     # the second press stops it
        self.advance(100)
        self.assertEqual(len(self.out.frames), 6)
        self.assertFalse(self.engine.busy())

    def test_recursion_and_repeat_caps(self):
        endless = {7: eng.macro_steps([MacroEvent("key", 0x04, True, 0),
                                       MacroEvent("key", 0x04, False, 0),
                                       MacroEvent("macro", 7, True, 0)])}
        self.engine.press(("m", "r"), act.make("host-macro", macro=7), endless)
        self.advance(10)
        presses = sum(1 for _, f in self.out.frames for e in f if e[2] == 1)
        self.assertEqual(presses, eng.MAX_DEPTH)      # one per nesting level, then it ends
        self.out.frames.clear()
        with mock.patch.object(eng, "MAX_REPEATS", 3):
            self.engine.press(("m", "t"), act.make("host-macro", macro=7, mode="toggle"),
                              endless)
            self.advance(1000)
        self.assertEqual(len(self.out.frames), 3)      # three iterations, then it stops
        self.assertFalse(self.engine.busy())

    def test_key_text_scroll_and_command_actions(self):
        ctrl, shift, a = c.KEY["LEFTCTRL"], c.KEY["LEFTSHIFT"], c.KEY["A"]
        self.engine.press(("m", "k"), act.make("key", usage=0x04, mods=act.MOD_CTRL))
        self.engine.release(("m", "k"))
        self.engine.press(("m", "w"), act.make("scroll", dir="down"))
        self.engine.press(("m", "t"), act.make("text", text="aA"))
        self.advance(50)
        self.engine.press(("m", "c"), act.make("command", argv=["firefox", "--new-window"]))
        self.assertEqual(self.out.frames, [
            (0, [(1, ctrl, 1), (1, a, 1)]), (0, [(1, a, 0), (1, ctrl, 0)]),
            (0, [(c.EV_REL, c.REL_WHEEL, -1)]),
            (0, [(1, a, 1)]), (3, [(1, a, 0)]), (6, [(1, shift, 1), (1, a, 1)]),
            (9, [(1, a, 0), (1, shift, 0)])])
        self.assertEqual(self.started, [["firefox", "--new-window"]])

    def test_spawn_never_uses_a_shell(self):
        with mock.patch("subprocess.Popen") as popen:
            eng.spawn(["~/bin/tool", "a b"])
        args, kwargs = popen.call_args
        self.assertEqual(args[0], [os.path.expanduser("~/bin/tool"), "a b"])
        self.assertIs(kwargs["shell"], False)
        self.assertTrue(kwargs["start_new_session"])

    def test_long_macro_yields_and_caps_each_activation(self):
        steps = [eng.Step("key", 4, bool(i % 2 == 0)) for i in range(100)]
        with mock.patch.object(eng, "STEP_BUDGET", 4), mock.patch.object(eng, "MAX_EVENTS", 10):
            self.engine.press(("m", "long"), act.make("host-macro", macro=0), {0: steps})
            self.assertEqual(sum(len(f) for _, f in self.out.frames), 4)
            self.assertGreater(self.engine.next_due(), self.clock())
            self.engine.run_due(self.clock())
            self.assertEqual(sum(len(f) for _, f in self.out.frames), 4)
            self.advance(20)
        self.assertEqual(sum(len(f) for _, f in self.out.frames), 10)
        self.assertFalse(self.engine.busy())

    def test_playback_cannot_release_another_buttons_key(self):
        action = act.make("key", usage=4, mods=0)
        self.engine.press(("m", "held"), action)
        self.engine.press(("m", "macro"), act.make("host-macro", macro=0), {
            0: [eng.Step("key", 4, False), eng.Step("key", 4, True), eng.Step("key", 4, False)]})
        self.assertEqual(self.out.frames, [(0, [(1, c.KEY["A"], 1)])])
        self.engine.release(("m", "held"))
        self.assertEqual(self.out.frames[-1], (0, [(1, c.KEY["A"], 0)]))

    def test_bad_program_argument_is_local_to_the_action(self):
        with self.assertRaises(act.ActionError):
            act.make("command", argv=["program", "bad\0argument"])
        self.engine.run_program = mock.Mock(side_effect=ValueError("embedded null byte"))
        self.engine.press(("m", "bad"), {"kind": "command", "argv": ["bad\0program"]})
        self.assertFalse(self.engine.busy())

    def test_stop_releases_everything_held(self):
        self.engine.press(("m", "a"), act.make("mouse", button="back"))
        self.engine.press(("m", "b"), act.make("host-macro", macro=0, mode="hold"),
                          self.library())
        self.out.frames.clear()
        self.engine.stop()
        released = sorted(e[1] for _, f in self.out.frames for e in f if e[2] == 0)
        self.assertEqual(released, sorted([c.BTN_SIDE, c.KEY["A"]]))
        self.assertFalse(self.engine.busy())


# --- the binding store, triggers, the session ------------------------------------------

class StoreAndTriggerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.spec = registry.spec("utechsmart-venus-pro")

    def tearDown(self):
        self.tmp.cleanup()

    def test_store_round_trip_and_lenient_loading(self):
        cfg = sw.SoftwareConfig(
            bindings={"side-1": act.make("text", text="gg")},
            apps=[sw.AppProfile("wow*.exe", "WoW", {"side-2": act.make("command",
                                                                        argv=["obs"])}, 1)],
            macros={3: sw.HostMacro("rot", [MacroEvent("key", 4, True, 10),
                                            MacroEvent("macro", 3, True, 0)][:1])},
            triggers={"side-1": [2]}, assigned={"fire": act.make("key", usage=0x68, mods=0)})
        sw.save(self.root, self.spec.id, cfg)
        loaded, warnings = sw.load(self.root, self.spec.id)
        self.assertEqual(loaded, cfg)
        self.assertEqual(warnings, [])
        path = sw.path(self.root, self.spec.id)
        data = sw.to_dict(cfg, self.spec.id)
        data["bindings"]["side-9"] = {"kind": "dpi"}                    # not for the host
        data["bindings"]["side-8"] = {"kind": "text", "text": "naïve"}  # cannot be typed
        path.write_text(__import__("json").dumps(data))
        loaded, warnings = sw.load(self.root, self.spec.id)
        self.assertEqual(set(loaded.bindings), {"side-1"})
        self.assertEqual(len(warnings), 2)
        self.assertEqual(sw.load(self.root, "nothing-here"), (sw.SoftwareConfig(), []))
        self.assertTrue(sw.app_ids_match("WoW*.exe", ("wow-64.exe", "Wine")))
        self.assertTrue(sw.app_ids_match("org.kde.dolphin.desktop", ("org.kde.dolphin",)))
        self.assertFalse(sw.app_ids_match("firefox", ("Navigator",)))

    def test_library_cycles_are_refused(self):
        a = sw.HostMacro("a", [MacroEvent("macro", 1)])
        b = sw.HostMacro("b", [MacroEvent("macro", 0)])
        self.assertIn("plays it again", sw.check_library({0: a, 1: b}))
        self.assertIn("does not exist", sw.check_library({0: a}))
        self.assertIsNone(sw.check_library({0: a, 1: sw.HostMacro("b")}))

    def test_loaded_library_and_profile_errors_are_reported(self):
        for events in ([{"kind": "macro", "code": 0}],
                       [{"kind": "macro", "code": 1}]):
            warnings = []
            sw.from_dict({"macros": {"0": {"events": events}}}, warnings)
            self.assertTrue(warnings)
        for profile in (-1, True, "2", []):
            warnings = []
            sw.from_dict({"apps": [{"app": "game", "profile": profile}]}, warnings)
            self.assertTrue(warnings)

    def test_malformed_containers_and_discriminators_are_warnings(self):
        for field in ("bindings", "macros", "triggers", "assigned"):
            with self.subTest(field=field):
                warnings = []
                sw.from_dict({field: []}, warnings)
                self.assertTrue(warnings)
        for kind in ([], {}, None, 7):
            warnings = []
            cfg = sw.from_dict({"bindings": {"side-1": {"kind": kind}}}, warnings)
            self.assertFalse(cfg.bound())
            self.assertTrue(warnings)
        for field in ("code", "delay_ms"):
            warnings = []
            sw.from_dict({"macros": {"0": {"events": [{"kind": "key", field: float("inf")}]}}},
                         warnings)
            self.assertTrue(warnings)

    def test_shifted_bindings_reserve_trigger_codes(self):
        from qindamouse.model import LayerSpec
        spec = dataclasses.replace(self.spec, layers=(LayerSpec("shift", "Shift"),))
        config = default_config(spec)
        config.profile().buttons["side-2@shift"] = act.make("key", usage=0x68, mods=0)
        software = sw.SoftwareConfig(bindings={"fire": act.make("text", text="x")})
        self.assertEqual(sw.assign_trigger(spec, config, software, "fire")["usage"], 0x69)

    def test_triggers_use_unique_codes_or_a_free_f_key(self):
        config = default_config(self.spec)
        soft = sw.SoftwareConfig(bindings={"side-1": act.make("text", text="x"),
                                           "fire": act.make("text", text="y")})
        triggers, gaps = sw.plan_triggers(self.spec, config, soft)
        self.assertEqual(triggers, {"side-1": [c.KEY["1"]]})   # side-1 already sends "1"
        self.assertEqual(gaps, {"fire": [0]})                  # rapid fire sends nothing unique
        config.profile().buttons["side-12"] = act.make("key", usage=0x68, mods=0)  # F13 taken
        assigned = sw.assign_trigger(self.spec, config, soft, "fire", emit_ok=lambda k: k != 185)
        self.assertEqual(assigned, act.make("key", usage=0x69, mods=0))           # F14
        self.assertEqual(config.profile().buttons["fire"], assigned)
        sw.tidy(self.spec, config, soft)
        self.assertEqual(soft.triggers["fire"], [c.KEY["F14"]])
        # a key another button also sends is no trigger
        config.profile().buttons["side-2"] = act.make("key", usage=0x1E, mods=0)
        self.assertNotIn("side-1", sw.plan_triggers(self.spec, config, soft)[0])
        soft.bindings.pop("fire")
        sw.release_assignment(self.spec, config, soft, "fire")
        self.assertEqual(config.profile().buttons["fire"], self.spec.button("fire").default)
        no_keys = dataclasses.replace(self.spec, actions=("mouse", "disabled"))
        config = default_config(self.spec)
        self.assertEqual(sw.assign_trigger(no_keys, config, soft, "side-1",
                                           emit_ok=lambda k: False if k < 0x100 else True),
                         act.make("mouse", button="forward"))

    def test_host_kinds_never_reach_firmware(self):
        from qindamouse.model import SpecError, check_action, spec_from_dict
        self.assertIn("run by QindaMouse", check_action(self.spec, act.make("text", text="x")))
        import json
        data = json.loads((registry.DEVICES_DIR / "utechsmart-venus-pro.json").read_text())
        data["actions"].append("command")
        with self.assertRaises(SpecError):
            spec_from_dict(data)


@register
class HostModeDriver(Driver):
    """A family whose Windows software runs the mouse in a host mode."""
    family = "test-hostmode"
    reads = 0

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.live_profile = 0

    def read(self):
        HostModeDriver.reads += 1
        config = default_config(self.spec)
        config.active_profile = self.live_profile
        return config

    def status(self):
        return {"active_profile": self.live_profile}

    def write(self, old, new, progress=None):
        steps = super().write(old, new, progress)
        self.live_profile = new.active_profile
        return steps

    def plan(self, old, new):
        if old.active_profile != new.active_profile:
            return [WriteStep("feature", bytes([0x05, new.active_profile]), "profile")]
        return [WriteStep("feature", b"\x07", "write")] if old != new else []

    def software_steps(self, enable):
        return [WriteStep("feature", b"\x0a\x01" if enable else b"\x0a\x00", "host mode")]

    def parse_input(self, report):
        if report[:1] != b"\x09":
            return None
        return {"side-1": bool(report[1] & 1), "side-2": bool(report[1] & 2)}


class FakeHidTransport:
    """A hidraw node made of a pipe: reports written to ``w`` are read back."""

    def __init__(self):
        self.r, self.w = os.pipe()
        os.set_blocking(self.r, False)
        self.sent = []

    def open(self):
        pass

    def close(self):
        for fd in (self.r, self.w):
            try:
                os.close(fd)
            except OSError:
                pass

    def fileno(self):
        return self.r

    def send_feature(self, data):
        self.sent.append(bytes(data))

    def read(self, length, timeout_ms=None):
        try:
            return os.read(self.r, length)
        except BlockingIOError:
            return b""

    def sleep(self, ms):
        pass


class FakeSession(MouseSession):
    """A MouseSession whose connect builds the driver on a fake transport."""
    transports: list = []

    def connect(self, entry):
        self.disconnect()
        transport = FakeHidTransport()
        FakeSession.transports.append(transport)
        driver = HostModeDriver(entry.spec, transport, self.gate, node=entry.node) \
            if entry.spec.family == HostModeDriver.family else \
            FakeProfileDriver(entry.spec, transport, self.gate, node=entry.node)
        self.entry, self.driver = entry, driver
        self._load_software(entry)
        self._set_device_config(driver.read())
        return self.device_config


class FakeProfileDriver(HostModeDriver):
    family = "test-profiles"

    def software_steps(self, enable):
        return Driver.software_steps(self, enable)


register(FakeProfileDriver)


class SessionSoftwareTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.config = root / "config"
        self.session = MouseSession(self.config, root / "data")
        base = registry.spec("utechsmart-venus-pro")
        self.spec = dataclasses.replace(base, id="test-decoded-pro", support="decoded",
                                        family=FakeProfileDriver.family)

    def tearDown(self):
        self.tmp.cleanup()

    def connect(self, spec):
        s = self.session
        s.entry = DeviceEntry(spec, HidNode(b"/dev/hidraw-test", 0x25A7, 0xFA07))
        s.driver = FakeProfileDriver(spec, FakeHidTransport(), s.gate)
        s._load_software(s.entry)
        s._set_device_config(s.driver.read())
        return s

    def test_software_only_changes_save_the_file_without_the_gate(self):
        s = self.connect(self.spec)
        s.set_software_binding("side-1", act.make("text", text="hello"))
        self.assertEqual(s.plan(), [])                     # nothing goes to the mouse
        self.assertEqual([c.kind for c in s.changes()], ["host-binding"])
        self.assertTrue(s.undo())
        self.assertEqual(s.changes(), [])
        self.assertTrue(s.redo())
        self.assertEqual(s.commit(), [])                   # decoded and not opted in: fine
        loaded, _ = sw.load(self.config, self.spec.id)
        self.assertEqual(loaded.bindings["side-1"]["text"], "hello")
        self.assertEqual(loaded.triggers, {"side-1": [c.KEY["1"]]})
        self.assertEqual(s.driver.transport.sent, [])

    def test_a_firmware_trigger_goes_through_the_plan_and_the_gate(self):
        proof = {"pending": ["buttons"], "reason": "Synthetic trigger checksum unresolved."}
        spec = dataclasses.replace(self.spec, windows=("buttons",), driver={
            **self.spec.driver, "write_verification": proof})
        s = self.connect(spec)
        s.set_software_binding("fire", act.make("command", argv=["obs"]))
        self.assertEqual(s.staged.profile().buttons["fire"], act.make("key", usage=0x68, mods=0))
        self.assertTrue(s.plan())
        with self.assertRaises(WriteBlocked):
            s.commit()
        self.assertFalse(sw.path(self.config, self.spec.id).exists())
        proof["pending"] = []         # resolve the specific protocol defect
        s.set_experimental(self.spec.id, True)
        self.assertTrue(s.commit())
        loaded, _ = sw.load(self.config, self.spec.id)
        self.assertEqual(loaded.triggers, {"fire": [c.KEY["F13"]]})
        # choosing a firmware action again ends the software binding
        s.set_binding("fire", act.make("key", usage=0x05, mods=0))
        self.assertEqual(s.software.bindings, {})
        with self.assertRaises(SessionError):
            s.set_binding("side-1", act.make("text", text="x"))

    def test_app_profiles_and_the_host_macro_library(self):
        s = self.connect(self.spec)
        s.add_app_profile("wow.exe", "World of Warcraft")
        with self.assertRaises(SessionError):
            s.add_app_profile("wow.exe")
        s.update_app_profile("wow.exe", profile=0)
        s.set_software_binding("side-2", act.make("mouse", button="back"), app="wow.exe")
        with self.assertRaises(SessionError):          # the macro does not exist yet
            s.set_software_binding("side-3", act.make("host-macro", macro=4))
        s.set_host_macro(4, sw.HostMacro("loot", [MacroEvent("key", 0x08, True, 30)]))
        s.set_software_binding("side-3", act.make("host-macro", macro=4, mode="toggle"))
        with self.assertRaises(SessionError):          # still played by side-3
            s.set_host_macro(4, None)
        with self.assertRaises(SessionError):          # would call itself
            s.set_host_macro(4, sw.HostMacro("loot", [MacroEvent("macro", 4)]))
        kinds = [c.kind for c in s.changes()]
        self.assertEqual(sorted(kinds), ["app-binding", "app-profile", "host-binding",
                                         "host-macro"])
        s.commit()
        loaded, _ = sw.load(self.config, self.spec.id)
        self.assertEqual(loaded.app("wow.exe").profile, 0)
        self.assertEqual(loaded.app("wow.exe").bindings["side-2"]["button"], "back")
        s.remove_app_profile("wow.exe")
        self.assertIsNone(s.software.app("wow.exe"))

    def test_host_mode_mice_need_no_triggers(self):
        spec = dataclasses.replace(self.spec, family=HostModeDriver.family)
        s = self.connect(spec)
        self.assertTrue(s.host_mode)
        s.set_software_binding("fire", act.make("text", text="x"))
        self.assertEqual(s.firmware_changes(), [])
        self.assertEqual(s.software.triggers, {})

    def test_scoped_assignment_preserves_behavior_outside_the_application(self):
        s = self.connect(self.spec)
        s.add_app_profile("app")
        with self.assertRaisesRegex(SessionError, "all-applications"):
            s.set_software_binding("fire", act.make("text", text="x"), "app")
        self.assertFalse(s.firmware_changes())
        s.set_software_binding("side-1", act.make("text", text="x"), "app")
        self.assertFalse(s.firmware_changes())
        s.set_software_binding("fire", act.make("text", text="y"))
        s.set_software_binding("fire", act.make("text", text="z"), "app")
        with self.assertRaisesRegex(SessionError, "all-applications"):
            s.set_software_binding("fire", None)
        self.assertIn("fire", s.software.bindings)

    def test_macro_edit_rechecks_trigger_ownership_before_apply(self):
        from qindamouse.model import Macro
        s = self.connect(self.spec)
        s.set_software_binding("fire", act.make("text", text="x"))
        s.set_binding("side-2", act.make("macro", slot=0))
        s.set_macro(0, Macro("collision", [MacroEvent("key", 0x68)]))
        self.assertIn("fire", s.software_gaps())
        self.assertNotIn("fire", s.software.triggers)
        with self.assertRaisesRegex(SessionError, "unique onboard trigger"):
            s.commit()
        self.assertEqual(s.driver.transport.sent, [])


# --- the service ---------------------------------------------------------------------

class FakeTracker:
    source, label = "x11", "X11"

    def __init__(self):
        self.ids = ("Navigator", "firefox")
        self.closed = False

    def fileno(self):
        return None

    def dispatch(self):
        return True

    def focused(self):
        return self.ids

    def close(self):
        self.closed = True


class ServiceTests(unittest.TestCase):
    def setUp(self):
        from qindamouse import service
        self.service_mod = service
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.config = self.root / "config"
        self.kernel = FakeKernel()
        for module in (evdev, uinput):
            patcher = mock.patch.object(module, "_ioctl", self.kernel)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.files = FileOpener(self.root)
        self.pipes: dict[str, tuple[int, int]] = {}
        self.spec = dataclasses.replace(registry.spec("utechsmart-venus-pro"),
                                        id="test-pro", family=FakeProfileDriver.family)
        self.node = HidNode(b"/dev/hidraw0", 0x25A7, 0xFA07, interface=1)
        self.sys_root = make_sysfs(self.root, [
            [(5, "Venus Mouse", (c.BTN_LEFT, c.BTN_RIGHT), True)],
            [(6, "Venus Keyboard", (c.KEY["1"], c.KEY["2"], c.KEY["F13"]), False)]])
        self.tracker = FakeTracker()
        self.clock = Clock()

    def tearDown(self):
        for r, w in self.pipes.values():
            for fd in (r, w):
                try:
                    os.close(fd)
                except OSError:
                    pass
        self.tmp.cleanup()

    def open_event(self, path):
        r, w = os.pipe()
        os.set_blocking(r, False)
        self.pipes[path] = (r, w)
        keys = {c.KEY["1"], c.KEY["2"], c.KEY["F13"]} if path.endswith("event6") else \
            {c.BTN_LEFT, c.BTN_RIGHT}
        bits = {c.EV_KEY: keys, c.EV_MSC: {c.MSC_SCAN}}
        if path.endswith("event5"):
            bits[c.EV_REL] = {c.REL_X, c.REL_Y}
        self.kernel.add(r, name=Path(path).name, bits=bits,
                        rep=(250, 33) if path.endswith("event6") else None)
        return evdev.EventNode(path, fd=r)

    def create_device(self, name, caps, **kwargs):
        return uinput.VirtualDevice(name, caps, opener=self.files, **kwargs)

    def make(self, spec=None, session_factory=FakeSession):
        spec = spec or self.spec
        return self.service_mod.Service(
            self.config, self.root / "data", status_dir=self.root / "run",
            sys_root=self.sys_root, dev_root=self.root / "dev",
            match=lambda: [(spec, self.node)], signature=lambda: ("one",),
            open_event=self.open_event, create_device=self.create_device,
            open_focus=lambda: (self.tracker, ""), session_factory=session_factory,
            clock=self.clock, run_program=lambda argv: mock.Mock(poll=lambda: 0))

    def save(self, spec=None, **fields):
        spec = spec or self.spec
        cfg = sw.SoftwareConfig(**fields)
        sw.tidy(spec, default_config(spec), cfg)
        sw.save(self.config, spec.id, cfg)

    def write(self, devnode_suffix, *events):
        path = next(p for p in self.pipes if p.endswith(devnode_suffix))
        os.write(self.pipes[path][1], frame(*events))

    def test_bound_buttons_run_actions_and_the_rest_is_forwarded(self):
        self.save(bindings={"side-1": act.make("key", usage=0x06, mods=act.MOD_CTRL)})
        svc = self.make()
        svc.start()
        self.assertEqual(sorted(self.pipes), [str(self.root / "dev/input/event6")])  # only it
        self.write("event6", (c.EV_MSC, c.MSC_SCAN, 0x7001E), (c.EV_KEY, c.KEY["1"], 1))
        self.write("event6", (c.EV_MSC, c.MSC_SCAN, 0x7001F), (c.EV_KEY, c.KEY["2"], 1))
        self.write("event6", (c.EV_KEY, c.KEY["2"], 2))          # kernel repeat: dropped
        svc.step(max_wait=0)
        ctrl, key_c = c.KEY["LEFTCTRL"], c.KEY["C"]
        actions, clone = self.files.events(0), self.files.events(1)
        self.assertEqual(actions[-3:], [(1, ctrl, 1), (1, key_c, 1), (0, 0, 0)])
        self.assertEqual(clone[2:], [(c.EV_MSC, c.MSC_SCAN, 0x7001F), (1, c.KEY["2"], 1),
                                     (0, 0, 0)])
        status_data = status.read(self.root / "run")
        self.assertEqual(status_data["devices"][0]["state"], "active")
        self.assertEqual(status_data["focus"]["app"], ["Navigator", "firefox"])
        # stop while side-1 and "2" are held: every press is released, then destroyed
        fd = self.pipes[str(self.root / "dev/input/event6")][0]
        svc.shutdown()
        actions, clone = self.files.events(0), self.files.events(1)
        self.assertEqual(actions[-3:], [(1, key_c, 0), (1, ctrl, 0), (0, 0, 0)])
        self.assertEqual(clone[-2:], [(1, c.KEY["2"], 0), (0, 0, 0)])
        self.assertIn((fd, evdev.EVIOCGRAB, 0), self.kernel.calls)
        self.assertEqual(self.kernel.requests().count(uinput.UI_DEV_DESTROY), 2)
        with self.assertRaises(OSError):
            os.fstat(fd)                                         # the node is closed
        self.assertTrue(self.tracker.closed)
        self.assertEqual(status.read(self.root / "run")["state"], "stopped")

    def test_a_press_during_clone_creation_backs_out_and_retries(self):
        self.save(bindings={"side-1": act.make("key", usage=0x06, mods=0)})
        svc = self.make()
        real_create = svc.create_device
        pressing = {"held": True}

        def create_while_pressed(name, caps, **kwargs):
            dev = real_create(name, caps, **kwargs)
            if name != "QindaMouse virtual input" and pressing["held"]:
                # A press arrives while the clone is being created: this node
                # is still delivering to the desktop, and the key stays held.
                self.write("event6", (c.EV_KEY, c.KEY["1"], 1))
                fd = self.pipes[next(p for p in self.pipes if p.endswith("event6"))][0]
                self.kernel.devices[fd]["down"] = {c.KEY["1"]}
            return dev

        svc.create_device = create_while_pressed
        svc.start()
        mouse = next(iter(svc.mice.values()))
        self.assertEqual(mouse.state, "waiting")
        self.assertIn("buttons to be released", mouse.detail)
        self.assertFalse(mouse.sources)                  # nothing stays grabbed
        grabbed = [(f, a) for f, r, a in self.kernel.calls if r == evdev.EVIOCGRAB]
        attempts = len(self.files.files) - 1
        self.assertGreaterEqual(attempts, 1)
        self.assertEqual(grabbed, [])    # recheck before grabbing; native release stays native
        self.assertEqual(self.kernel.requests().count(uinput.UI_DEV_DESTROY), attempts)
        self.assertEqual(len(self.files.files), 1 + attempts)   # each clone destroyed
        self.assertFalse([e for e in self.files.events(0) if e[0] == c.EV_KEY])
        for index in range(1, len(self.files.files)):     # no stale press forwarded
            self.assertFalse([e for e in self.files.events(index) if e[0] == c.EV_KEY])
        # the button is released: the next rescan acquires the quiet node and
        # only the fresh press acts
        pressing["held"] = False
        svc.rescan()
        self.assertEqual(len(mouse.sources), 1)
        self.assertEqual(mouse.state, "active")
        self.write("event6", (c.EV_KEY, c.KEY["1"], 1), (c.EV_KEY, c.KEY["1"], 0))
        svc.step(max_wait=0)
        keys = [e for e in self.files.events(0) if e[0] == c.EV_KEY and e[2] == 1]
        self.assertEqual(keys, [(1, c.KEY["C"], 1)])
        svc.shutdown()

    def test_release_during_grab_finishes_on_the_original_device(self):
        self.save(bindings={"side-1": act.make("key", usage=0x06, mods=0)})
        svc = self.make()
        real_ioctl, real_write = self.kernel, os.write
        key = c.KEY["1"]
        desktop, grabbed, native_writes = set(), set(), []

        def ioctl(fd, request, arg=0, mutate=True):
            if request == evdev.EVIOCGRAB:
                if arg:
                    # Press immediately before the kernel acquires the grab;
                    # release before ioctl returns. EVIOCGKEY is empty now.
                    desktop.add(key)
                    path = next(p for p, pair in self.pipes.items() if pair[0] == fd)
                    real_write(self.pipes[path][1], frame((c.EV_KEY, key, 1),
                                                         (c.EV_KEY, key, 0)))
                    grabbed.add(fd)
                else:
                    grabbed.discard(fd)
            return real_ioctl(fd, request, arg, mutate)

        def write(fd, data):
            if fd not in self.kernel.devices:
                return real_write(fd, data)
            native_writes.append((fd in grabbed, evdev.unpack_events(data)))
            down = self.kernel.devices[fd]["down"]
            for kind, code, value in evdev.unpack_events(data):
                if kind == c.EV_KEY and bool(value) != (code in down):
                    (down.add if value else down.discard)(code)
                    if fd not in grabbed:
                        (desktop.add if value else desktop.discard)(code)
            return len(data)

        with mock.patch.object(evdev, "_ioctl", ioctl), mock.patch.object(os, "write", write):
            svc.start()
            mouse = next(iter(svc.mice.values()))
            self.assertFalse(mouse.sources)
            self.assertEqual(mouse.state, "waiting")
            self.assertFalse(desktop)   # the original desktop press receives its release
            self.assertFalse(grabbed)
            self.assertTrue(native_writes)
            for index in range(0, len(native_writes), 3):
                self.assertEqual(native_writes[index],
                                 (True, [(c.EV_KEY, key, 1), (c.EV_SYN, c.SYN_REPORT, 0)]))
                self.assertEqual(native_writes[index + 1],
                                 (False, [(c.EV_KEY, key, 1), (c.EV_SYN, c.SYN_REPORT, 0)]))
                self.assertEqual(native_writes[index + 2],
                                 (False, [(c.EV_KEY, key, 0), (c.EV_SYN, c.SYN_REPORT, 0)]))
            self.assertFalse([e for e in self.files.events(0) if e[0] == c.EV_KEY])
            svc.shutdown()

    def test_app_profiles_switch_bindings_and_the_onboard_profile(self):
        spec = dataclasses.replace(self.spec, profiles=3, support="verified")
        self.save(spec, bindings={"side-1": act.make("key", usage=0x04, mods=0)},
                  apps=[sw.AppProfile("wow.exe", bindings={
                      "side-1": act.make("key", usage=0x05, mods=0)}, profile=2)])
        FakeSession.transports.clear()
        svc = self.make(spec)
        svc.start()
        self.write("event6", (c.EV_KEY, c.KEY["1"], 1), (c.EV_KEY, c.KEY["1"], 0))
        svc.step(max_wait=0)
        self.tracker.ids = ("wow.exe", "Wine")
        svc._on_focus()
        self.write("event6", (c.EV_KEY, c.KEY["1"], 1), (c.EV_KEY, c.KEY["1"], 0))
        svc.step(max_wait=0)
        pressed = [e[1] for e in self.files.events(0) if e[0] == c.EV_KEY and e[2] == 1]
        self.assertEqual(pressed, [c.KEY["A"], c.KEY["B"]])
        self.assertEqual(FakeSession.transports[0].sent, [b"\x05\x02"])   # onboard profile 3
        self.tracker.ids = ("Navigator", "firefox")
        svc._on_focus()                                   # back to the profile it had
        self.assertEqual(FakeSession.transports[0].sent, [b"\x05\x02", b"\x05\x00"])
        svc.shutdown()

    def test_host_mode_runs_behind_the_gate_and_is_left_on_exit(self):
        proof = {"pending": ["software-macros"], "reason": "Synthetic host-mode record unresolved."}
        spec = dataclasses.replace(self.spec, family=HostModeDriver.family, support="decoded",
                                   windows=("software-macros",), driver={
                                       **self.spec.driver, "write_verification": proof})
        self.save(spec, bindings={"side-2": act.make("text", text="gg")})
        FakeSession.transports.clear()
        svc = self.make(spec)
        svc.start()
        self.assertEqual(svc.mice[next(iter(svc.mice))].state, "blocked")
        self.assertEqual(FakeSession.transports[0].sent, [])          # nothing was written
        proof["pending"] = []         # protocol fix, not hardware confirmation
        MouseSession(self.config).set_experimental(spec.id, True)
        svc.check_reload()
        transport = FakeSession.transports[-1]
        self.assertEqual(transport.sent, [b"\x0a\x01"])
        self.assertEqual(self.pipes, {})                              # no evdev grab
        os.write(transport.w, b"\x09\x02")                           # side-2 down
        svc.step(max_wait=0)
        os.write(transport.w, b"\x09\x00")
        svc.step(max_wait=0)
        for _ in range(10):
            self.clock.t += 0.005
            svc.engine.run_due()
        typed = [e[1] for e in self.files.events(0) if e[0] == c.EV_KEY and e[2] == 1]
        self.assertEqual(typed, [c.KEY["G"], c.KEY["G"]])
        svc.shutdown()
        self.assertEqual(transport.sent, [b"\x0a\x01", b"\x0a\x00"])
        self.assertTrue(len(list((self.config.parent / "data" / "backups").glob("*.json"))))

    def test_an_exception_in_the_loop_still_releases_everything(self):
        self.save(bindings={"side-1": act.make("mouse", button="back")})
        svc = self.make()

        def boom(max_wait=None):
            self.write("event6", (c.EV_KEY, c.KEY["1"], 1))
            svc.poller.poll(0)
            for fd, _ in svc.poller.poll(0):
                svc.handlers[fd]()
            raise RuntimeError("bug")
        svc.step = boom
        with self.assertRaises(RuntimeError):
            svc.run()
        actions = self.files.events(0)
        self.assertEqual(actions[-2:], [(1, c.BTN_SIDE, 0), (0, 0, 0)])
        self.assertIn(evdev.EVIOCGRAB, self.kernel.requests())
        grabs = [a for _, r, a in self.kernel.calls if r == evdev.EVIOCGRAB]
        self.assertEqual(grabs, [1, 0])

    def test_no_permission_is_reported(self):
        self.save(bindings={"side-1": act.make("mouse", button="back")})
        svc = self.make()

        def denied(name, caps, **kwargs):
            raise OSError(errno.EACCES, "Permission denied")
        svc.create_device = denied
        svc.start()
        data = status.read(self.root / "run")
        self.assertEqual(data["uinput"], "denied")
        self.assertEqual(data["devices"][0]["state"], "denied")
        self.assertEqual(self.pipes, {})
        svc.shutdown()

    def test_late_uinput_permissions_recover_without_a_usb_change(self):
        self.save(bindings={"side-1":act.make("mouse",button="back")})
        svc=self.make();create=svc.create_device
        svc.create_device=mock.Mock(side_effect=OSError(errno.EACCES,"permissions pending"))
        svc.start()
        mouse=next(iter(svc.mice.values()))
        self.assertEqual(mouse.state,'denied')
        svc.create_device=create
        self.clock.t+=registry.PROBE_TTL_S+1
        svc.rescan()
        self.assertEqual(mouse.state,'active')
        self.assertEqual(svc.uinput_state,'ok')
        svc.shutdown()

    def test_reload_releases_native_key_before_it_becomes_a_trigger(self):
        self.save(bindings={"side-1": act.make("text", text="x")})
        svc = self.make()
        svc.start()
        self.addCleanup(svc.shutdown)
        self.write("event6", (1, c.KEY["2"], 1))
        svc.step(max_wait=0)
        mouse = next(iter(svc.mice.values()))
        source = next(iter(mouse.sources.values()))
        self.assertIn(c.KEY["2"], source.clone.held)
        self.save(bindings={"side-1": act.make("text", text="x"),
                            "side-2": act.make("key", usage=4, mods=0)})
        svc.check_reload()
        self.assertNotIn(c.KEY["2"], source.clone.held)
        self.write("event6", (1, c.KEY["2"], 0))
        svc.step(max_wait=0)
        self.assertFalse(source.clone.held)
        self.assertFalse(svc.engine.busy())

    def test_source_loss_releases_held_actions(self):
        self.save(bindings={"side-1": act.make("key", usage=4, mods=act.MOD_CTRL)})
        svc = self.make()
        svc.start()
        self.addCleanup(svc.shutdown)
        self.write("event6", (1, c.KEY["1"], 1))
        svc.step(max_wait=0)
        self.assertTrue(svc.engine.busy())
        mouse = next(iter(svc.mice.values()))
        source = next(iter(mouse.sources.values()))
        with mock.patch.object(source.node, "read_timed", side_effect=OSError(errno.ENODEV, "gone")):
            svc._on_source(mouse, source)
        self.assertFalse(svc.engine.busy())
        self.assertIn((1, c.KEY["LEFTCTRL"], 0), self.files.events(0))
        self.assertIn((1, c.KEY["A"], 0), self.files.events(0))

    def test_overflow_recovers_native_state_and_aggregates_trigger_codes(self):
        self.save(bindings={"side-1": act.make("key", usage=4, mods=act.MOD_CTRL)})
        svc = self.make()
        svc.start()
        self.addCleanup(svc.shutdown)
        mouse = next(iter(svc.mice.values()))
        source = next(iter(mouse.sources.values()))
        mouse.codes[c.KEY["F13"]] = "side-1"  # another onboard profile's code
        self.write("event6", (1, c.KEY["1"], 1))
        svc.step(max_wait=0)
        self.kernel.devices[source.node.fileno()]["down"] = {c.KEY["1"], c.KEY["2"]}
        svc._resync(mouse, source)
        self.assertIn(c.KEY["2"], source.clone.held)  # lost native press recovered
        self.assertTrue(svc.engine.busy())          # absence of F13 is not a release
        self.kernel.devices[source.node.fileno()]["down"] = {c.KEY["F13"]}
        svc._resync(mouse, source)
        self.assertTrue(svc.engine.busy())
        self.assertFalse(source.clone.held)
        self.kernel.devices[source.node.fileno()]["down"] = set()
        svc._resync(mouse, source)
        self.assertFalse(svc.engine.busy())
        before = list(self.files.events(0))
        self.kernel.devices[source.node.fileno()]["down"] = {c.KEY["1"]}
        svc._resync(mouse, source)
        self.assertEqual(self.files.events(0), before)  # no replay of a lost mapped press

    def test_motion_is_forwarded_before_a_mapped_action(self):
        self.save(bindings={"right": act.make("key", usage=4, mods=0)})
        svc = self.make()
        svc.start()
        self.addCleanup(svc.shutdown)
        mouse = next(iter(svc.mice.values()))
        source = next(iter(mouse.sources.values()))
        order = []
        clone_emit, action_emit = source.clone.emit, svc.actions.emit
        def clone(events):
            if events:
                order.append(("native", list(events)))
            clone_emit(events)
        def action(events):
            if events:
                order.append(("action", list(events)))
            action_emit(events)
        with mock.patch.object(source.clone, "emit", side_effect=clone), \
                mock.patch.object(svc.actions, "emit", side_effect=action):
            self.write("event5", (c.EV_REL, c.REL_X, 12), (1, c.BTN_RIGHT, 1))
            svc.step(max_wait=0)
        self.assertEqual(order[:2], [("native", [(c.EV_REL, c.REL_X, 12)]),
                                      ("action", [(1, c.KEY["A"], 1)])])

    def test_unread_sibling_motion_precedes_a_later_keyboard_trigger(self):
        self.save(bindings={"right": act.make("key", usage=4, mods=0),
                            "side-1": act.make("mouse", button="left")})
        svc = self.make()
        svc.start()
        self.addCleanup(svc.shutdown)
        mouse = next(iter(svc.mice.values()))
        pointer = next(s for p, s in mouse.sources.items() if p.endswith("event5"))
        keyboard = next(s for p, s in mouse.sources.items() if p.endswith("event6"))
        os.write(self.pipes[pointer.info.devnode][1],
                 evdev.pack_event(c.EV_REL, c.REL_X, 9, 10, 100) +
                 evdev.pack_event(c.EV_SYN, c.SYN_REPORT, 0, 10, 110))
        os.write(self.pipes[keyboard.info.devnode][1],
                 evdev.pack_event(c.EV_KEY, c.KEY["1"], 1, 10, 200))
        order = []
        pointer_emit, action_emit = pointer.clone.emit, svc.actions.emit
        def native(events):
            if events:
                order.append("motion")
            pointer_emit(events)
        def mapped(events):
            if events:
                order.append("click")
            action_emit(events)
        with mock.patch.object(pointer.clone, "emit", side_effect=native), \
                mock.patch.object(svc.actions, "emit", side_effect=mapped):
            svc._on_source(mouse, keyboard)   # keyboard descriptor dispatched first
        self.assertEqual(order, ["motion", "click"])

    def test_overflow_snapshot_and_queued_press_release_are_idempotent(self):
        self.save(bindings={"side-1": act.make("key", usage=4, mods=0)})
        svc = self.make()
        svc.start()
        self.addCleanup(svc.shutdown)
        mouse = next(iter(svc.mice.values()))
        source = next(iter(mouse.sources.values()))
        self.kernel.devices[source.node.fileno()]["down"] = {c.KEY["2"]}
        self.write("event6", (c.EV_SYN, c.SYN_DROPPED, 0),
                   (c.EV_SYN, c.SYN_REPORT, 0), (c.EV_KEY, c.KEY["2"], 1))
        svc.step(max_wait=0)
        self.write("event6", (c.EV_KEY, c.KEY["2"], 0))
        svc.step(max_wait=0)
        self.assertFalse(source.clone.held)
        events = [e for e in self.files.events(1) if e[0] == c.EV_KEY]
        self.assertEqual(events, [(1, c.KEY["2"], 1), (1, c.KEY["2"], 0)])

    def test_external_profile_changes_become_the_next_restore_target(self):
        spec = dataclasses.replace(self.spec, profiles=3, support="verified")
        self.save(spec, apps=[sw.AppProfile("wow.exe", profile=2)])
        svc = self.make(spec)
        svc.start()
        self.addCleanup(svc.shutdown)
        mouse = next(iter(svc.mice.values()))
        self.tracker.ids = ("wow.exe",)
        svc._on_focus()
        self.tracker.ids = ("firefox",)
        svc._on_focus()
        mouse.session.driver.live_profile = 1  # another application/onboard button changed it
        self.tracker.ids = ("wow.exe",)
        svc._on_focus()
        self.assertEqual(mouse.saved_profile, 1)
        self.tracker.ids = ("firefox",)
        svc._on_focus()
        self.assertEqual(mouse.session.driver.live_profile, 1)
        self.assertIsNone(mouse.saved_profile)

    def test_profile_only_rules_and_focus_failure_restore_the_original(self):
        spec = dataclasses.replace(self.spec, profiles=3, support="verified")
        self.save(spec, apps=[sw.AppProfile("wow.exe", profile=2)])
        self.tracker.ids = ("wow.exe",)
        FakeSession.transports.clear()
        svc = self.make(spec)
        svc.start()
        self.addCleanup(svc.shutdown)
        self.assertEqual(self.pipes, {})
        self.assertEqual(self.files.files, [])
        self.assertEqual(FakeSession.transports[-1].sent, [b"\x05\x02"])
        with mock.patch.object(self.tracker, "dispatch", side_effect=OSError("focus gone")):
            svc._on_focus()
        mouse = next(iter(svc.mice.values()))
        self.assertIsNone(mouse.app)
        self.assertIsNone(mouse.saved_profile)
        self.assertEqual(FakeSession.transports[-1].sent, [b"\x05\x02", b"\x05\x00"])

    def test_profile_gate_refresh_and_failed_restore_are_retried(self):
        proof = {"pending": ["profiles"], "reason": "Synthetic profile selector unresolved."}
        spec = dataclasses.replace(self.spec, profiles=3, support="decoded",
                                   windows=("profiles",), driver={
                                       **self.spec.driver, "write_verification": proof})
        self.save(spec, apps=[sw.AppProfile("wow.exe", profile=2)])
        self.tracker.ids = ("wow.exe",)
        FakeSession.transports.clear()
        svc = self.make(spec)
        svc.start()
        self.addCleanup(svc.shutdown)
        mouse = next(iter(svc.mice.values()))
        transport = FakeSession.transports[-1]
        self.assertEqual(transport.sent, [])
        proof["pending"] = []
        MouseSession(self.config).set_experimental(spec.id, True)
        svc.check_reload()
        self.assertEqual(transport.sent, [b"\x05\x02"])
        proof["pending"] = ["profiles"]   # a newly known protocol defect blocks restoration
        MouseSession(self.config).set_experimental(spec.id, False)
        self.tracker.ids = ("firefox",)
        svc._on_focus()
        self.assertEqual(transport.sent, [b"\x05\x02"])
        self.assertEqual(mouse.saved_profile, 0)
        self.assertTrue(mouse.note)
        proof["pending"] = []
        MouseSession(self.config).set_experimental(spec.id, True)
        svc.check_reload()
        self.assertEqual(transport.sent, [b"\x05\x02", b"\x05\x00"])
        self.assertIsNone(mouse.saved_profile)

    def test_bad_reload_preserves_the_last_working_bindings(self):
        self.save(bindings={"side-1": act.make("key", usage=4, mods=0)})
        svc = self.make()
        svc.start()
        self.addCleanup(svc.shutdown)
        sw.path(self.config, self.spec.id).write_text('{"format":1,"bindings":[]}')
        svc.check_reload()
        mouse = next(iter(svc.mice.values()))
        self.assertIn("side-1", mouse.bindings)
        self.assertIn("invalid software", mouse.note)
        self.write("event6", (1, c.KEY["1"], 1), (1, c.KEY["1"], 0))
        svc.step(max_wait=0)
        self.assertIn((1, c.KEY["A"], 1), self.files.events(0))

    def test_transient_discovery_error_retries_the_same_signature(self):
        svc = self.make()
        self.addCleanup(svc.shutdown)
        svc.match = mock.Mock(side_effect=[OSError("temporary"), [(self.spec, self.node)]])
        svc.rescan()
        self.assertFalse(svc.mice)
        svc.rescan()
        self.assertEqual(len(svc.mice), 1)

    def test_receiver_pairing_refreshes_with_unchanged_hidraw_nodes(self):
        svc=self.make();self.addCleanup(svc.shutdown)
        svc.match=mock.Mock(side_effect=[[],[(self.spec,self.node)]])
        svc.rescan();self.assertFalse(svc.mice)
        self.clock.t+=self.service_mod.registry.PROBE_TTL_S+1
        svc.rescan();self.assertEqual(len(svc.mice),1)

    def test_replug_with_reused_path_replaces_the_old_connection(self):
        svc=self.make();self.addCleanup(svc.shutdown)
        svc.rescan();old=next(iter(svc.mice.values()))
        new=dataclasses.replace(self.node,connection_id='new-kernel-instance')
        svc.match=lambda:[(self.spec,new)]
        self.clock.t+=self.service_mod.registry.PROBE_TTL_S+1
        svc.rescan();self.assertIsNot(next(iter(svc.mice.values())),old)

    def test_temporary_topology_error_does_not_detach_working_mice(self):
        svc=self.make();self.addCleanup(svc.shutdown)
        svc.rescan();old=dict(svc.mice)
        svc.signature=mock.Mock(side_effect=OSError('temporary sysfs error'))
        svc.rescan();self.assertEqual(svc.mice,old)

    def test_host_mode_cleanup_remains_available_after_opt_in_is_revoked(self):
        spec = dataclasses.replace(self.spec, family=HostModeDriver.family, support="decoded")
        self.save(spec, bindings={"side-1": act.make("key", usage=4, mods=0)})
        MouseSession(self.config).set_experimental(spec.id, True)
        FakeSession.transports.clear()
        svc = self.make(spec)
        svc.start()
        transport = FakeSession.transports[-1]
        MouseSession(self.config).set_experimental(spec.id, False)
        svc.check_reload()
        svc.shutdown()
        self.assertEqual(transport.sent, [b"\x0a\x01", b"\x0a\x00"])


# --- X11 --------------------------------------------------------------------------------

class FakeXServer(threading.Thread):
    """Answers the setup, InternAtom and GetProperty requests the client sends."""

    def __init__(self, sock, root=0x1E3, active=0x2A00007, wm_class=b"Navigator\0firefox\0"):
        super().__init__(daemon=True)
        self.sock, self.root, self.active, self.wm_class = sock, root, active, wm_class
        self.requests = []
        self.atoms = {"_NET_ACTIVE_WINDOW": 300}

    def recv(self, n):
        out = b""
        while len(out) < n:
            chunk = self.sock.recv(n - len(out))
            if not chunk:
                raise EOFError
            out += chunk
        return out

    def run(self):
        try:
            head = self.recv(12)
            n, d = struct.unpack_from("<HH", head, 6)
            self.auth = self.recv(n + (4 - n % 4) % 4 + d + (4 - d % 4) % 4)
            vendor = b"Fake"
            info = struct.pack("<IIIIHHBBBBBBBB4x", 1, 0x400000, 0x1FFFFF, 0, len(vendor),
                               0xFFFF, 1, 1, 0, 0, 32, 32, 8, 255) + vendor
            info += struct.pack("<BBB5x", 24, 32, 32)                     # one pixmap format
            screen = struct.pack("<IIIIIHHHHHHIBBBB", self.root, 0x20, 0xFFFFFF, 0, 0,
                                 1920, 1080, 500, 300, 1, 1, 0x21, 0, 0, 24, 1)
            screen += struct.pack("<BxHxxxx", 24, 1) + b"\0" * 24
            body = info + screen
            self.sock.sendall(struct.pack("<BxHHH", 1, 11, 0, len(body) // 4) + body)
            seq = 0
            while True:
                head = self.recv(4)
                opcode, _, length = struct.unpack("<BBH", head)
                rest = self.recv(length * 4 - 4)
                seq += 1
                self.requests.append(opcode)
                if opcode == 16:
                    n, = struct.unpack_from("<H", rest, 0)
                    atom = self.atoms[rest[4:4 + n].decode()]
                    self.sock.sendall(struct.pack("<BxHII20x", 1, seq, 0, atom))
                elif opcode == 20:
                    window, prop = struct.unpack_from("<II", rest, 0)
                    if prop == 300:
                        value, fmt = struct.pack("<I", self.active), 32
                    else:
                        value, fmt = self.wm_class, 8
                    padded = value + b"\0" * ((4 - len(value) % 4) % 4)
                    count = len(value) // (fmt // 8)
                    self.sock.sendall(struct.pack("<BBHIIII12x", 1, fmt, seq, len(padded) // 4,
                                                  31, 0, count) + padded)
        except (EOFError, OSError):
            pass

    def notify(self, atom=300):
        self.sock.sendall(struct.pack("<BxHIII16x", 28, 0, self.root, atom, 0))


class X11Tests(unittest.TestCase):
    def test_active_window_class_and_change_events(self):
        client_sock, server_sock = socket.socketpair()
        server = FakeXServer(server_sock)
        server.start()
        client = x11.X11Client(client_sock, cookie=b"\x01" * 16)
        self.assertEqual(client.root, 0x1E3)
        self.assertEqual(client.focused_ids(), ("Navigator", "firefox"))
        self.assertTrue(server.auth.startswith(x11.COOKIE))
        self.assertEqual(server.requests[:2], [16, 2])     # InternAtom, then select events
        self.assertFalse(client.pending())
        server.notify()
        import select
        select.select([client_sock], [], [], 2)
        self.assertTrue(client.pending())
        client.close()
        server_sock.close()

    def test_display_and_xauthority_parsing(self):
        self.assertEqual(x11.parse_display(":0"), ("", 0, 0))
        self.assertEqual(x11.parse_display("unix:1.2"), ("", 1, 2))
        self.assertEqual(x11.parse_display("box:10"), ("box", 10, 0))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Xauthority"

            def record(family, address, number, cookie):
                fields = [address, number, x11.COOKIE, cookie]
                return struct.pack(">H", family) + b"".join(
                    struct.pack(">H", len(f)) + f for f in fields)
            path.write_bytes(record(256, b"otherhost", b"0", b"A" * 16) +
                             record(256, b"myhost", b"1", b"B" * 16) +
                             record(256, b"myhost", b"0", b"C" * 16))
            self.assertEqual(x11.read_xauthority(path, 0, "myhost"), b"C" * 16)
            self.assertIsNone(x11.read_xauthority(path, 5, "myhost"))


if __name__ == "__main__":
    unittest.main()
