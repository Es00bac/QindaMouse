"""Native hidraw layer: ioctl numbers, descriptor parsing, sysfs enumeration."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from qindamouse import hidraw, registry
from qindamouse.model import UsbMatch

# Vendor-defined collection (0xFF00/0x01) with report ID 8, then a mouse.
DESCRIPTOR = bytes.fromhex(
    "06 00 ff 09 01 a1 01 85 08 09 01 15 00 26 ff 00 75 08 95 10 b1 02 c0"
    " 05 01 09 02 a1 01 85 01 09 01 a1 00 05 09 19 01 29 05 81 02 c0 c0")


class IoctlTests(unittest.TestCase):
    def test_numbers_match_linux_hidraw_h(self):
        self.assertEqual(hidraw.HIDIOCGRDESCSIZE, 0x80044801)
        self.assertEqual(hidraw.HIDIOCGRAWINFO, 0x80084803)
        self.assertEqual(hidraw.HIDIOCGRDESC, 0x90044802)
        self.assertEqual(hidraw.HIDIOCSFEATURE(17), 0xC0114806)
        self.assertEqual(hidraw.HIDIOCGFEATURE(17), 0xC0114807)


class DescriptorTests(unittest.TestCase):
    def test_top_level_usages_and_report_ids(self):
        self.assertEqual(hidraw.top_level_usages(DESCRIPTOR), [(0xFF00, 0x01), (0x01, 0x02)])
        self.assertEqual(hidraw.report_ids(DESCRIPTOR), [8, 1])

    def test_extended_usage_carries_its_page(self):
        desc = bytes.fromhex("05 01 0b 01 00 0c 00 a1 01 c0")   # Usage 0x000C0001
        self.assertEqual(hidraw.top_level_usages(desc), [(0x0C, 0x01)])


class SysfsTests(unittest.TestCase):
    def make_tree(self, root: Path) -> Path:
        usb = root / "devices/usb1/1-1"
        hid = usb / "1-1:1.1/0003:25A7:FA07.0004"
        hid.mkdir(parents=True)
        (usb / "product").write_text("Venus Pro\n")
        (usb / "manufacturer").write_text("UtechSmart\n")
        (usb / "bcdDevice").write_text("0101\n")
        (usb / "1-1:1.1/bInterfaceNumber").write_text("01\n")
        (hid / "uevent").write_text("HID_ID=0003:000025A7:0000FA07\nHID_NAME=x\nHID_UNIQ=\n")
        (hid / "report_descriptor").write_bytes(DESCRIPTOR)
        cls = root / "class/hidraw/hidraw3"
        cls.mkdir(parents=True)
        (cls / "device").symlink_to(hid)
        return root / "class/hidraw"

    def test_enumerate_reads_ids_interface_strings_and_usages(self):
        with tempfile.TemporaryDirectory() as tmp:
            nodes = hidraw.enumerate_hidraw(self.make_tree(Path(tmp)))
        self.assertEqual(len(nodes), 1)
        n = nodes[0]
        self.assertEqual((n.path, n.bus, n.vid, n.pid, n.interface),
                         (b"/dev/hidraw3", 3, 0x25A7, 0xFA07, 1))
        self.assertEqual((n.product, n.manufacturer), ("Venus Pro", "UtechSmart"))
        self.assertEqual(n.usages, ((0xFF00, 0x01), (0x01, 0x02)))
        self.assertEqual(n.release, 0x0101)

    def test_usage_page_match_considers_every_collection(self):
        with tempfile.TemporaryDirectory() as tmp:
            info = hidraw.enumerate_hidraw(self.make_tree(Path(tmp)))[0]
        node = registry.HidNode(info.path, info.vid, info.pid, info.interface,
                                usages=info.usages)
        self.assertTrue(UsbMatch(0x25A7, 0xFA07, usage_page=0xFF00).matches(node))
        self.assertTrue(UsbMatch(0x25A7, 0xFA07, usage_page=0x01, usage=0x02).matches(node))
        self.assertFalse(UsbMatch(0x25A7, 0xFA07, usage_page=0x0C).matches(node))

    def test_live_enumeration_does_not_fail(self):
        for node in registry.enumerate_nodes():   # whatever this machine has
            self.assertTrue(node.path.startswith(b"/dev/hidraw"))


if __name__ == "__main__":
    unittest.main()
