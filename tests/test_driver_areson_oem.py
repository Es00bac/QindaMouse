"""Offline checks of the Areson OEM tool family beyond the Venus Pro.

Redragon M913: same tool, firmware and records as the Venus Pro, so its spec
must drive byte-identical traffic. Fantech Aria XD7: the vendor's "high-end"
OemDrv build. Its expected bytes are written out from that build's code
(fantech-aria-xd7/unpacked/app/OemDrv.exe, see docs/protocols/areson-oem.md):
challenge 0x450cd0, DPI writer 0x451ba0 / encoder 0x40d1c0, apply 0x411640.
The framing is venus_protocol's (hardware-proven on the Venus Pro).
"""
from __future__ import annotations

import unittest

import venus_protocol as vp

from qindamouse import actions as act
from qindamouse import registry
from qindamouse.driver import HidNode, NotSupported, WriteBlocked, WriteGate
from qindamouse.drivers.areson import AresonDriver
from qindamouse.model import DpiConfig, DpiStage
from qindamouse.transport import RecordingTransport
from tests.test_driver_areson import EDITS, FACTORY, GOOD, AresonMouse

VENUS = registry.spec("utechsmart-venus-pro")
M913 = registry.spec("redragon-m913")
XD7 = registry.spec("fantech-aria-xd7")
XD7_GATE = WriteGate({XD7.id})

# Cfg.ini [DEV_1] of the XD7: DPI, DC colours, DEFLEVEL=1, DR=0x1000.
XD7_DPI = [800, 1600, 2000, 2400, 3200, 5000, 26000]
XD7_COLOURS = [(255, 0, 0), (0, 0, 255), (0, 255, 0), (255, 0, 255), (0, 255, 255),
               (255, 128, 0), (255, 255, 255)]


def rec(*values: int) -> bytes:
    return bytes(values) + bytes((vp.calc_checksum(values),))


def xd7_image() -> bytearray:
    """The XD7 factory settings as its Cfg.ini states them."""
    memory = bytearray(b"\xff" * 0x10000)
    memory[0x00:0x06] = rec(0x01) + rec(len(XD7_DPI)) + rec(1)     # 1000 Hz, 7 stages, stage 2
    memory[0x0A:0x0C] = rec(0x02)                                    # LOD (read, never written)
    for slot, dpi in enumerate(XD7_DPI):
        raw = dpi // 50 - 1
        memory[0x0C + 4 * slot:0x10 + 4 * slot] = rec(raw & 0xFF, raw & 0xFF,
                                                      (raw >> 8) << 2 | (raw >> 8) << 6)
        memory[0x2C + 4 * slot:0x30 + 4 * slot] = rec(*XD7_COLOURS[slot])
    for index, record in enumerate(((1, 1, 0), (1, 2, 0), (1, 4, 0), (1, 8, 0), (1, 0x10, 0),
                                    (2, 1, 0), (0, 0, 0), (0, 0, 0), (0, 0, 0), (0, 0, 0))):
        memory[0x60 + 4 * index:0x64 + 4 * index] = rec(*record)
    memory[0xA9:0xB9] = rec(12) + rec(0) + rec(6) + rec(0) + rec(0) + rec(0) + rec(0) + rec(0)
    return memory


class Xd7Mouse(AresonMouse):
    """The high-end build's answers: CID/MID after the challenge, battery in percent."""

    def __init__(self, image: bytes, cid: int = 4, mid: int = 3):
        super().__init__(image)
        self.ids = (cid, mid)

    def __call__(self, op, arg, length):
        if op == "feature" and arg[1] in (vp.CMD_CHALLENGE, vp.CMD_STATUS):
            data = bytes(4) + bytes(self.ids) + bytes(2) if arg[1] == vp.CMD_CHALLENGE \
                else bytes((87, 1))
            response = bytearray(arg)
            response[0], response[5] = vp.RESPONSE_REPORT_ID, len(data)
            response[6:16] = data.ljust(10, b"\x00")
            response[16] = vp.calc_checksum(response[:16])
            self.pending.append(bytes(response))
            return b""
        return super().__call__(op, arg, length)


def sends(spec, mouse, edit, gate=None) -> list:
    transport = RecordingTransport(mouse)
    driver = AresonDriver(spec, transport, gate)
    old = driver.read()
    new = old.copy()
    edit(new)
    transport.sent.clear()
    steps = driver.plan(old, new)
    assert transport.sent == [], "plan must not do I/O"
    driver.execute(steps)
    return transport.sent


def feature_writes(sent) -> list[bytes]:
    return [data for op, data in sent if op == "feature" and data[1] == vp.CMD_WRITE]


class M913Tests(unittest.TestCase):
    def test_reads_and_writes_exactly_like_the_venus_pro(self):
        for image in (FACTORY, GOOD):
            venus, m913 = (AresonDriver(s, RecordingTransport(AresonMouse(image))).read()
                           for s in (VENUS, M913))
            self.assertEqual(m913, venus)

        def edit(config):
            for b, (action, _, _) in zip(VENUS.buttons, EDITS):
                config.profile().buttons[b.id] = action
            config.profile().dpi = DpiConfig([DpiStage(800), DpiStage(1600)], 0)
            config.profile().polling = 500
        self.assertEqual(sends(M913, AresonMouse(GOOD), edit, WriteGate({M913.id})),
                         sends(VENUS, AresonMouse(GOOD), edit))
        self.assertEqual({b.id: (b.default, b.driver) for b in M913.buttons},
                         {b.id: (b.default, b.driver) for b in VENUS.buttons})

    def test_shared_ids_resolve_to_the_venus_pro_until_a_product_string_is_known(self):
        node = HidNode(b"/dev/hidraw4", 0x25A7, 0xFA07, interface=1, product="2.4G Wireless Receiver")
        self.assertEqual([s.id for s, _ in registry.match([node])], ["utechsmart-venus-pro"])
        self.assertEqual(M913.usb, ())


class Xd7ReadTests(unittest.TestCase):
    def test_factory_settings_read_as_the_cfg_defaults(self):
        transport = RecordingTransport(Xd7Mouse(xd7_image()))
        config = AresonDriver(XD7, transport).read()
        profile = config.profile()
        self.assertEqual(profile.buttons, {b.id: act.normalize(b.default) for b in XD7.buttons})
        self.assertEqual([(s.x, s.y, s.color) for s in profile.dpi.stages],
                         [(d, None, c) for d, c in zip(XD7_DPI, XD7_COLOURS)])
        self.assertEqual(profile.dpi.active, 1)
        self.assertEqual((profile.polling, profile.lighting), (1000, {}))
        self.assertEqual(config.info, {"battery": 87, "charging": True})
        sent = [data for op, data in transport.sent if op == "feature"]
        # Startup as Psd_Thread does it: READY, then the length-8 challenge.
        self.assertEqual(sent[0], vp.build_simple(vp.CMD_READY))
        self.assertEqual((sent[1][1], sent[1][5], sent[1][10:16]), (vp.CMD_CHALLENGE, 8, bytes(6)))
        self.assertEqual(sent[2], vp.build_notify_enable())
        reads = [(d[3] << 8 | d[4], d[5]) for d in sent if d[1] == vp.CMD_READ]
        self.assertEqual(reads[:19], [(10 * i, 10) for i in range(19)])   # 0x00-0xbd

    def test_another_model_on_the_same_receiver_is_refused(self):
        driver = AresonDriver(XD7, RecordingTransport(Xd7Mouse(xd7_image(), cid=4, mid=7)))
        with self.assertRaises(NotSupported):
            driver.read()


class Xd7PlanTests(unittest.TestCase):
    def test_dpi_values_count_colour_and_current_stage(self):
        def edit(config):
            stages = [DpiStage(400), DpiStage(26000, color=(1, 2, 3)), DpiStage(1600)]
            config.profile().dpi = DpiConfig(stages, 2)
        writes = feature_writes(sends(XD7, Xd7Mouse(xd7_image()), edit, XD7_GATE))
        # 0x451ba0: [x, y, flags, chk], dpi/50-1, high bits X 2-3 / Y 6-7, written
        # through WriteEEPROM with 8-byte chunks; then colour (0x451a80), count
        # (flag 0x80) and current stage (flag 0x10) records, as apply 0x411640 orders them.
        self.assertEqual(writes, [
            vp.build_memory_write(0x0C, bytes.fromhex("07070047 070788bf")),
            vp.build_memory_write(0x14, bytes.fromhex("1f1f0017")),
            vp.build_memory_write(0x30, bytes.fromhex("0102034f")),
            vp.build_memory_write(0x02, bytes.fromhex("0352")),
            vp.build_memory_write(0x04, bytes.fromhex("0253")),
        ])

    def test_only_the_current_stage(self):
        writes = feature_writes(sends(XD7, Xd7Mouse(xd7_image()),
                                      lambda c: setattr(c.profile().dpi, "active", 4), XD7_GATE))
        self.assertEqual(writes, [vp.build_memory_write(0x04, bytes.fromhex("0451"))])

    def test_bindings_and_polling_use_the_venus_pro_records(self):
        def edit(config):
            buttons = config.profile().buttons
            buttons["dpi"] = act.make("key", usage=0x04, mods=act.MOD_CTRL)
            buttons["back"] = act.make("fire", interval_ms=40, count=3)
            config.profile().polling = 500
        writes = feature_writes(sends(XD7, Xd7Mouse(xd7_image()), edit, XD7_GATE))
        self.assertEqual(writes, [
            vp.build_memory_write(0x6C, bytes.fromhex("04280326")),        # back: index 3
            *vp.build_key_binding(0x01, 0xA0, 0x04, act.MOD_CTRL),         # dpi: index 5
            vp.build_memory_write(0x74, bytes.fromhex("05000050")),
            vp.build_report(vp.CMD_WRITE, vp.POLLING_RATE_PAYLOADS[500]),
        ])

    def test_unknown_records_survive(self):
        image = xd7_image()
        image[0x74:0x78] = rec(0x0A, 0x1F, 0x00)    # DPI lock (converter 0x410b40 code a6)
        mouse = Xd7Mouse(image)
        driver = AresonDriver(XD7, RecordingTransport(mouse), XD7_GATE)
        config = driver.read()
        self.assertEqual(config.profile().buttons["dpi"], {"kind": "default"})
        edited = config.copy()
        edited.profile().buttons["left"] = act.make("mouse", button="right")
        driver.write(config, edited)
        self.assertEqual(mouse.mem[0x74:0x78], image[0x74:0x78])
        self.assertEqual(mouse.mem[0xA9:0xB9], image[0xA9:0xB9])

    def test_writes_need_the_opt_in(self):
        driver = AresonDriver(XD7, RecordingTransport(Xd7Mouse(xd7_image())))
        config = driver.read()
        edited = config.copy()
        edited.profile().polling = 250
        with self.assertRaises(WriteBlocked):
            driver.write(config, edited)


if __name__ == "__main__":
    unittest.main()
