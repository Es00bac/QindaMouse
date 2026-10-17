"""Indexed protocol strings: temporary sysfs, fake USB ioctl, no real device opens."""
import ctypes
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from qindamouse.usbstrings import Control, USBDEVFS_CONTROL, string_descriptor


class UsbStringTests(unittest.TestCase):
    def test_standard_get_descriptor_only_with_required_usbfs_access(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            usb = root / "sys/devices/usb1/1-2"
            hid = usb / "1-2:1.0/hid"
            hid.mkdir(parents=True)
            for name, value in {"busnum": "1", "devnum": "7", "idVendor": "1b1c",
                                "idProduct": "1bba"}.items():
                (usb / name).write_text(value)
            entry = root / "sys/class/hidraw/hidraw3"
            entry.mkdir(parents=True)
            (entry / "device").symlink_to(hid)
            requests = []

            def ioctl(fd, request, raw, mutate):
                self.assertIsInstance(raw, bytearray)
                self.assertTrue(mutate)
                control = Control.from_buffer_copy(raw)
                self.assertEqual(request, USBDEVFS_CONTROL)
                self.assertEqual((control.request_type, control.request), (0x80, 6))
                self.assertEqual(control.value >> 8, 3)
                requests.append((control.value, control.index))
                reply = b"\x04\x03\x09\x04" if control.value == 0x300 else \
                    bytes((18, 3)) + "BP04+RH".encode("utf-16-le")
                if control.value != 0x300:
                    reply = bytes((len(reply), 3)) + reply[2:]
                ctypes.memmove(control.data, reply, len(reply))
                return len(reply)

            opener = mock.Mock(return_value=9999)
            with mock.patch("os.close") as close:
                result = string_descriptor(b"/dev/hidraw3", 5, sys_root=root / "sys",
                                           dev_root=root / "dev", expected=(0x1B1C, 0x1BBA),
                                           opener=opener, ioctl=ioctl)
            self.assertEqual(result, "BP04+RH")
            self.assertEqual(requests, [(0x300, 0), (0x305, 0x409)])
            self.assertEqual(opener.call_args.args, (str(root / "dev/bus/usb/001/007"),
                                                    os.O_RDWR | os.O_CLOEXEC))
            close.assert_called_once_with(9999)
            with self.assertRaisesRegex(OSError, "identity changed"):
                string_descriptor(b"/dev/hidraw3", 4, sys_root=root / "sys",
                                  expected=(0x1B1C, 0xFFFF), opener=opener, ioctl=ioctl)
            self.assertEqual(opener.call_count, 1)
