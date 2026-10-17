"""Offline checks of the Razer driver against emulated firmware.

The emulators follow the device side as the firmware images in Razer's
updaters implement it (docs/protocols/razer.md): the mouse dispatcher
(Naga Pro firmware 0x49534) checks the checksum, answers in place and sets
status 02, 03 or 05; the receiver (0x190b4) answers its own commands and
relays the rest to the radio slot in transaction id bit 7, busy (01) until
the mouse answers and 04 without a link. Expected request bytes are the
buffers FWUpdaterDLL.dll builds (GetFWVersion 0x10002a20).
"""
from __future__ import annotations

import unittest

from qindamouse import actions as act
from qindamouse import registry
from qindamouse.driver import HidNode, NotSupported, WriteBlocked
from qindamouse.drivers import razer
from qindamouse.drivers.razer import RazerDriver
from qindamouse.transport import RecordingTransport

NAGA = registry.spec("razer-naga-pro")
DEATHADDER = registry.spec("razer-deathadder-v3-pro")
HYPERSPEED = registry.spec("razer-naga-v2-hyperspeed")
CABLE = HidNode(b"/dev/hidraw3", 0x1532, 0x008F, interface=0, usages=((1, 2),))
RECEIVER = HidNode(b"/dev/hidraw4", 0x1532, 0x0090, interface=0, usages=((1, 2),))

# FWUpdaterDLL GetFWVersion: report ID 0, size 08, class 00, id 87 (93 for the
# receiver, DevType 4), checksum 08 ^ 87 at byte 89 of the 91-byte buffer.
GET_FIRMWARE = bytes.fromhex("000000000000080087") + bytes(80) + bytes.fromhex("8f00")
GET_RECEIVER_FIRMWARE = bytes.fromhex("000000000000080093") + bytes(80) + bytes.fromhex("9b00")


def xor(data) -> int:
    value = 0
    for byte in data:
        value ^= byte
    return value


class Firmware:
    """A mouse's command dispatcher (Naga Pro firmware 0x49534 and its handlers)."""

    def __init__(self, version=(2, 3, 2), serial=b"PM2041H01234567", level=204,
                 charging=True, profile=2, profiles=True, charger=True):
        self.version, self.serial, self.level = version, serial, level
        self.charging, self.profile = charging, profile
        self.profiles, self.charger = profiles, charger

    def handle(self, report: bytearray) -> None:
        if xor(report[2:89]):
            report[0] = razer.FAILED                     # checksum over bytes 2-88
            return
        report[0] = razer.BUSY
        command, args = (report[6], report[7]), memoryview(report)[8:88]
        if command == (0x00, 0x87):
            args[0:4] = bytes((*self.version, 0))
        elif command == (0x00, 0x82):
            args[0:22] = self.serial.ljust(22, b"\0")
        elif command == (0x07, 0x80):
            args[1] = self.level
        elif command == (0x07, 0x84) and self.charger:
            args[1] = int(self.charging)
        elif command == (0x05, 0x84) and self.profiles:
            args[0] = self.profile
        elif command[0] == 0x05:
            report[0] = razer.FAILED                     # DeathAdder 0x2001f8a4: other ids fail
        else:
            report[0] = razer.UNSUPPORTED
        report[88] = xor(report[2:88])
        if report[0] == razer.BUSY:
            report[0] = razer.DONE


class Cable:
    """Interface 0 on the cable: SET_REPORT runs the firmware, GET_REPORT reads it back."""

    def __init__(self, firmware: Firmware):
        self.firmware, self.report = firmware, bytearray(90)

    def __call__(self, op, arg, length):
        if op == "feature":
            assert len(arg) == razer.REPORT_LEN and arg[0] == 0
            self.report = bytearray(arg[1:])
            self.firmware.handle(self.report)
        elif op == "get-feature":
            return bytes(1) + bytes(self.report)
        return b""


class Receiver:
    """A HyperSpeed receiver: 00 93 and 00 ba itself, the rest relayed to a slot."""

    def __init__(self, slots: dict[int, Firmware], version=(2, 3, 2), busy_polls=1):
        self.slots, self.version, self.busy_polls = slots, version, busy_polls
        self.report, self.relay, self.waiting = bytearray(90), None, 0

    def __call__(self, op, arg, length):
        if op == "feature":
            report = bytearray(arg[1:])
            command = (report[6], report[7])
            if xor(report[2:89]):
                report[0] = razer.FAILED
            elif command == (0x00, 0x93):
                report[8:12] = bytes((*self.version, 0))
                report[0] = razer.DONE
            elif command == (0x00, 0xBA):
                report[8:11] = bytes((2, int(0 in self.slots), int(1 in self.slots)))
                report[0] = razer.DONE
            elif report[1] >> 7 not in self.slots:
                report[0] = razer.NO_LINK
            else:
                report[0] = razer.BUSY
                self.relay, self.waiting = self.slots[report[1] >> 7], self.busy_polls
            self.report = report
        elif op == "get-feature":
            if self.relay is not None:
                if self.waiting:
                    self.waiting -= 1
                else:
                    self.report[0] = razer.NEW
                    self.relay.handle(self.report)
                    self.relay = None
            return bytes(1) + bytes(self.report)
        return b""


def driver_for(spec, node, device):
    transport = RecordingTransport(device)
    driver = RazerDriver(spec, transport, node=node)
    driver.open()
    return driver, transport


def requests(transport) -> list[tuple[int, int, int]]:
    """(transaction, class, id) of every request sent."""
    return [(data[2], data[7], data[8]) for op, data in transport.sent if op == "feature"]


class ReadTests(unittest.TestCase):
    def test_cable_read_matches_the_updater_request(self):
        driver, transport = driver_for(NAGA, CABLE, Cable(Firmware()))
        config = driver.read()
        self.assertEqual(config.info, {"firmware": "2.03.02", "serial": "PM2041H01234567",
                                       "battery": 80, "charging": True, "onboard_profile": 2})
        self.assertEqual(transport.sent[0], ("feature", GET_FIRMWARE))
        self.assertEqual(transport.sent[1], ("delay", (20).to_bytes(4, "little")))
        self.assertEqual(transport.sent[2], ("get-feature", b"\x00"))
        self.assertEqual(requests(transport), [(0, 0x00, 0x87), (0, 0x00, 0x82), (0, 0x07, 0x80),
                                               (0, 0x07, 0x84), (0, 0x05, 0x84)])
        self.assertTrue(all(a == {"kind": "default"} for a in config.profile().buttons.values()))
        self.assertEqual(driver.status(), {"battery": 80, "charging": True})

    def test_receiver_relays_to_the_linked_slot(self):
        mouse = Firmware(level=255, charging=False)
        driver, transport = driver_for(NAGA, RECEIVER, Receiver({1: mouse}, busy_polls=2))
        config = driver.read()
        self.assertEqual(config.info["receiver_firmware"], "2.03.02")
        self.assertEqual(config.info["battery"], 100)
        self.assertIs(config.info["charging"], False)
        self.assertEqual(transport.sent[0], ("feature", GET_RECEIVER_FIRMWARE))
        self.assertEqual(requests(transport)[:3], [(0, 0x00, 0x93), (0, 0x00, 0xBA),
                                                   (0x80, 0x00, 0x87)])

    def test_receiver_without_a_mouse(self):
        driver, transport = driver_for(NAGA, RECEIVER, Receiver({}))
        config = driver.read()
        self.assertEqual(set(config.info), {"receiver_firmware", "link"})
        self.assertEqual(driver.status(), {})

    def test_mouse_lost_while_reading(self):
        device = Receiver({0: Firmware()})
        original = device.__call__

        def drop_after_version(op, arg, length):
            if op == "feature" and arg[8] == 0x82:
                device.slots.clear()
            return original(op, arg, length)
        driver, transport = driver_for(NAGA, RECEIVER, drop_after_version)
        config = driver.read()
        self.assertEqual(config.info["firmware"], "2.03.02")
        self.assertIn("link", config.info)
        self.assertEqual(len([r for r in requests(transport) if r[2] == 0x82]), razer.ROUNDS)

    def test_reads_follow_the_spec(self):
        driver, transport = driver_for(DEATHADDER, None, Cable(Firmware(profiles=False)))
        self.assertNotIn("onboard_profile", driver.read().info)
        self.assertNotIn((0, 0x05, 0x84), requests(transport))
        node = HidNode(b"/dev/hidraw5", 0x1532, 0x00B4, interface=0, usages=((1, 2),))
        driver, transport = driver_for(HYPERSPEED, node,
                                       Receiver({0: Firmware(profiles=False, charger=False)},
                                                version=(1, 1, 0)))
        info = driver.read().info
        self.assertEqual((info["receiver_firmware"], info["battery"]), ("1.01.00", 80))
        self.assertNotIn("charging", info)

    def test_unknown_commands_and_rejections(self):
        driver, transport = driver_for(NAGA, CABLE, Cable(Firmware()))
        with self.assertRaises(NotSupported):
            driver._command((0x0C, 0x80, 1))
        self.assertEqual(len(requests(transport)), 1)        # 05 is final
        transport.sent.clear()
        with self.assertRaisesRegex(Exception, "rejected"):
            driver._command((0x05, 0x86, 1))
        self.assertEqual(len(requests(transport)), razer.ROUNDS)


class MatchTests(unittest.TestCase):
    def test_only_interface_0_of_each_model_matches(self):
        multi = HidNode(b"/dev/hidraw6", 0x1532, 0x0090, interface=2,
                        usages=((1, 6), (1, 2), (0x0C, 1)), report_ids=(1, 10, 2))
        found = registry.match([CABLE, RECEIVER, multi])
        self.assertEqual([(s.id, n.interface, n.pid) for s, n in found],
                         [("razer-naga-pro", 0, 0x008F), ("razer-naga-pro", 0, 0x0090)])
        boot = HidNode(b"/dev/hidraw7", 0x1532, 0x110E, interface=0, usages=((1, 2),))
        self.assertEqual(registry.match([boot]), [])


class WriteTests(unittest.TestCase):
    def test_nothing_is_written(self):
        driver, transport = driver_for(NAGA, CABLE, Cable(Firmware()))
        config = driver.read()
        self.assertEqual(driver.plan(config, config.copy()), [])
        changed = config.copy()
        changed.profile().buttons["side-1"] = act.make("disabled")
        transport.sent.clear()
        with self.assertRaises(NotSupported):
            driver.plan(config, changed)
        with self.assertRaises(WriteBlocked):              # decoded: the gate stays shut
            driver.execute([])
        self.assertEqual(transport.sent, [])


if __name__ == "__main__":
    unittest.main()
