"""Offline checks of the Areson OEM tool family beyond the Venus Pro.

Redragon M913: same tool, firmware and records as the Venus Pro, so its spec
must drive byte-identical traffic; it also gets the tool's key combinations.
Fantech Aria XD7: the vendor's "high-end" OemDrv build. Its expected bytes are
written out from that build's code (fantech-aria-xd7/unpacked/app/OemDrv.exe,
see docs/protocols/areson-oem.md): challenge 0x450cd0, DPI writer 0x451ba0 /
encoder 0x40d1c0, apply 0x411640, read 0x40fdc0, key converter 0x410b40,
key-data converter 0x410de0, profile commands 0x451330 / 0x4514d0. The framing
is venus_protocol's (hardware-proven on the Venus Pro).
"""
from __future__ import annotations

import json
import dataclasses
import unittest

import venus_protocol as vp

from qindamouse import actions as act
from qindamouse import parity, registry
from qindamouse.driver import DriverError, HidNode, NotSupported, WriteBlocked, WriteGate
from qindamouse.drivers.areson import AresonDriver
from qindamouse.model import DpiConfig, DpiStage, Macro, MacroEvent, ZoneState, default_config
from qindamouse.transport import RecordingTransport
from tests.test_driver_areson import EDITS, FACTORY, GOOD, AresonMouse

def offline_spec(name):
    """Explicit synthetic encoder fixture; real registry proof cannot be opted out."""
    spec = registry.spec(name)
    return dataclasses.replace(spec, driver={k: v for k, v in spec.driver.items()
                                              if k != "write_verification"})


VENUS = offline_spec("utechsmart-venus-pro")
M913 = offline_spec("redragon-m913")
XD7 = offline_spec("fantech-aria-xd7")
XD7_GATE = WriteGate({XD7.id})

# Cfg.ini [DEV_1] of the XD7: DPI, DC colours, DEFLEVEL=1, DR=0x1000.
XD7_DPI = [800, 1600, 2000, 2400, 3200, 5000, 26000]
XD7_COLOURS = [(255, 0, 0), (0, 0, 255), (0, 255, 0), (255, 0, 255), (0, 255, 255),
               (255, 128, 0), (255, 255, 255)]
# The DPI indicator's brightness levels 1-10 (table 0x5de578 of the XD7 build).
LED_LEVELS = (0x10, 0x1E, 0x3C, 0x5A, 0x80, 0x96, 0xB4, 0xD2, 0xE6, 0xFF)


def rec(*values: int) -> bytes:
    return bytes(values) + bytes((vp.calc_checksum(values),))


def xd7_image() -> bytearray:
    """One XD7 profile as the vendor's defaults state it (Cfg.ini, 0x44e400)."""
    memory = bytearray(b"\xff" * 0x10000)
    memory[0x00:0x06] = rec(0x01) + rec(len(XD7_DPI)) + rec(1)     # 1000 Hz, 7 stages, stage 2
    memory[0x0A:0x0C] = rec(0x01)                                    # LOD: ShowLOD=1 -> 1 mm
    for slot, dpi in enumerate(XD7_DPI):
        raw = dpi // 50 - 1
        memory[0x0C + 4 * slot:0x10 + 4 * slot] = rec(raw & 0xFF, raw & 0xFF,
                                                      (raw >> 8) << 2 | (raw >> 8) << 6)
        memory[0x2C + 4 * slot:0x30 + 4 * slot] = rec(*XD7_COLOURS[slot])
    memory[0x4C:0x52] = rec(2) + rec(0x80) + rec(3)                 # DpiLEDMode 0x30502
    for index, record in enumerate(((1, 1, 0), (1, 2, 0), (1, 4, 0), (1, 8, 0), (1, 0x10, 0),
                                    (2, 1, 0), (0, 0, 0), (0, 0, 0), (0, 0, 0), (0, 0, 0))):
        memory[0x60 + 4 * index:0x64 + 4 * index] = rec(*record)
    # 0xa9 debounce 12, 0xab motion sync 1, 0xad LED sleep 60 s / 10, 0xaf angle
    # snapping 0, 0xb1 ripple 0, 0xb3 light off while moving 1, 0xb5 sleep 6 x 10 s,
    # 0xb7 sensor mode 1 (the defaults of 0x44e400).
    memory[0xA9:0xB9] = (rec(12) + rec(1) + rec(6) + rec(0) + rec(0) + rec(1) + rec(6)
                         + rec(1))
    return memory


class Xd7Mouse(AresonMouse):
    """The high-end build's answers: CID/MID after the challenge, battery in
    percent, and four profiles of which the EEPROM shows the active one."""

    def __init__(self, image: bytes, cid: int = 4, mid: int = 3, profiles: int = 4,
                 active: int = 0):
        super().__init__(image)
        self.ids = (cid, mid)
        self.images = [bytearray(image) for _ in range(profiles)]
        self.active = active
        self.mem = self.images[active]
        self.switches: list[int] = []

    def _answer(self, arg: bytes, data: bytes) -> None:
        response = bytearray(arg)
        response[0], response[5] = vp.RESPONSE_REPORT_ID, len(data)
        response[6:16] = data.ljust(10, b"\x00")
        response[16] = vp.calc_checksum(response[:16])
        self.pending.append(bytes(response))

    def __call__(self, op, arg, length):
        if op == "feature" and arg[1] in (vp.CMD_CHALLENGE, vp.CMD_STATUS):
            self._answer(arg, bytes(4) + bytes(self.ids) + bytes(2) if arg[1] == vp.CMD_CHALLENGE
                         else bytes((87, 1)))
            return b""
        if op == "feature" and arg[1] == 0x0E:
            self._answer(arg, bytes((self.active,)))
            return b""
        if op == "feature" and arg[1] == 0x10:
            assert arg[2:6] == bytes((0, 0, 0, 1)), arg.hex()
            self.active = arg[6]
            self.mem = self.images[self.active]
            self.switches.append(self.active)
            self._answer(arg, bytes((1,)))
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


def features(sent) -> list[bytes]:
    return [data for op, data in sent if op == "feature" and data[1] not in (vp.CMD_READY, 0x0E)]


def feature_writes(sent) -> list[bytes]:
    return [data for op, data in sent if op == "feature" and data[1] == vp.CMD_WRITE]


def write(address: int, hex_data: str) -> bytes:
    return vp.build_memory_write(address, bytes.fromhex(hex_data))


def profile_command(n: int) -> bytes:
    """0x4514d0: report 08, command 10, bytes 00 00 00 01 n, checksum."""
    return vp.build_report(0x10, bytes((0, 0, 0, 1, n)) + bytes(9))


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
        self.assertEqual({b.id: b.driver for b in M913.buttons},
                         {b.id: b.driver for b in VENUS.buttons})
        self.assertEqual(M913.button("fire").default["interval_ms"], 58)

    def test_shared_ids_resolve_to_the_venus_pro_until_a_product_string_is_known(self):
        node = HidNode(b"/dev/hidraw4", 0x25A7, 0xFA07, interface=1, product="2.4G Wireless Receiver")
        self.assertEqual([s.id for s, _ in registry.match([node])], ["utechsmart-venus-pro"])
        self.assertEqual(M913.usb, ())

    def test_key_combination_of_two_keys(self):
        # Key-data converter (Venus Pro build 0x40a970, M913 0x40a480): Ctrl down,
        # A down, B down, Ctrl up, B up, A up; count 6, checksum 0x55 - sum.
        chord = act.make("chord", usage=0x04, usage2=0x05, mods=act.MOD_CTRL)
        block = bytes.fromhex("06 800100 810400 810500 400100 410500 410400")
        block += bytes((vp.calc_checksum(block),))
        writes = feature_writes(sends(M913, AresonMouse(GOOD),
                                      lambda c: c.profile().buttons.update({"side-1": chord}),
                                      WriteGate({M913.id})))
        self.assertEqual(writes, [vp.build_memory_write(0x100, block[:10]),
                                  vp.build_memory_write(0x10A, block[10:]),
                                  write(0x60, "05000050")])
        mouse = AresonMouse(GOOD)
        mouse.mem[0x100:0x100 + len(block)] = block
        mouse.mem[0x60:0x64] = bytes.fromhex("05000050")
        self.assertEqual(AresonDriver(M913, RecordingTransport(mouse)).read()
                         .profile().buttons["side-1"], chord)
        # The Venus Pro lacks a capture of such a write: the record stays as read.
        self.assertEqual(AresonDriver(VENUS, RecordingTransport(AresonMouse(bytes(mouse.mem))))
                         .read().profile().buttons["side-1"], {"kind": "default"})

    def test_more_than_three_items_are_refused(self):
        driver = AresonDriver(M913, RecordingTransport(AresonMouse(GOOD)), WriteGate({M913.id}))
        config = driver.read()
        edited = config.copy()
        edited.profile().buttons["side-1"] = act.make("chord", usage=4, usage2=5, usage3=6,
                                                      mods=act.MOD_CTRL)
        with self.assertRaises(Exception):
            driver.plan(config, edited)


class Xd7ReadTests(unittest.TestCase):
    def test_factory_settings_read_as_the_cfg_defaults(self):
        transport = RecordingTransport(Xd7Mouse(xd7_image()))
        config = AresonDriver(XD7, transport, XD7_GATE).read()
        self.assertEqual((len(config.profiles), config.active_profile), (4, 0))
        factory = default_config(XD7)
        for profile, want in zip(config.profiles, factory.profiles):
            self.assertEqual(profile.buttons, {b.id: act.normalize(b.default)
                                               for b in XD7.buttons})
            self.assertEqual([(s.x, s.y, s.color) for s in profile.dpi.stages],
                             [(d, None, c) for d, c in zip(XD7_DPI, XD7_COLOURS)])
            self.assertEqual(profile.dpi, want.dpi)
            self.assertEqual(profile.polling, 1000)
            self.assertEqual(profile.settings, want.settings)
            self.assertEqual(profile.settings, {"lod": 1, "angle-snapping": False,
                                                "ripple-control": False, "debounce": 12,
                                                "motion-sync": True, "sleep": 6})
            self.assertEqual(profile.lighting["dpi"].mode, "breathing")
            self.assertEqual((profile.lighting["dpi"].brightness,
                              profile.lighting["dpi"].speed), (50, 50))
        self.assertEqual(config.info, {"battery": 87, "charging": True})
        sent = [data for op, data in transport.sent if op == "feature"]
        # Startup as Psd_Thread does it: READY, then the length-8 challenge.
        self.assertEqual(sent[0], vp.build_simple(vp.CMD_READY))
        self.assertEqual((sent[1][1], sent[1][5], sent[1][10:16]), (vp.CMD_CHALLENGE, 8, bytes(6)))
        self.assertEqual(sent[2], vp.build_notify_enable())
        self.assertEqual(sent[3], vp.build_simple(0x0E))                # GetCurProfile
        reads = [(d[3] << 8 | d[4], d[5]) for d in sent if d[1] == vp.CMD_READ]
        self.assertEqual(reads[:19], [(10 * i, 10) for i in range(19)])   # 0x00-0xbd
        # The other profiles are read after switching to them; profile 1 again last.
        switches = [d for d in sent if d[1] == 0x10]
        self.assertEqual(switches, [profile_command(n) for n in (1, 2, 3, 0)])

    def test_each_profile_reads_its_own_records(self):
        mouse = Xd7Mouse(xd7_image(), active=2)
        mouse.images[1][0xA9:0xAB] = rec(4)                  # profile 2: debounce 4 ms
        mouse.images[3][0x0A:0x0C] = rec(2)                  # profile 4: LOD 2 mm
        mouse.images[3][0x74:0x78] = rec(0x09, 0, 0)         # profile 4: DPI key switches profile
        config = AresonDriver(XD7, RecordingTransport(mouse), XD7_GATE).read()
        self.assertEqual(config.active_profile, 2)
        self.assertEqual(mouse.active, 2)                    # switched back
        self.assertEqual(config.profiles[1].settings["debounce"], 4)
        self.assertEqual(config.profiles[3].settings["lod"], 2)
        self.assertEqual(config.profiles[3].buttons["dpi"], act.make("profile", op="cycle"))
        self.assertEqual(config.profiles[0].buttons["dpi"], act.make("dpi", op="cycle"))

    def test_another_model_on_the_same_receiver_is_refused(self):
        driver = AresonDriver(XD7, RecordingTransport(Xd7Mouse(xd7_image(), cid=4, mid=7)))
        with self.assertRaises(NotSupported):
            driver.read()

    def test_a_record_that_does_not_check_reads_as_unknown(self):
        image = xd7_image()
        image[0xAB:0xAD] = b"\xff\xff"                        # erased motion-sync record
        config = AresonDriver(XD7, RecordingTransport(Xd7Mouse(image)), XD7_GATE).read()
        self.assertNotIn("motion-sync", config.profile().settings)


class Xd7PlanTests(unittest.TestCase):
    def test_dpi_values_count_colour_and_current_stage(self):
        def edit(config):
            stages = [DpiStage(400), DpiStage(26000, color=(1, 2, 3)), DpiStage(1600)] + [
                dataclasses.replace(stage, enabled=False) for stage in config.profile().dpi.stages[3:]]
            config.profile().dpi = DpiConfig(stages, 2)
        writes = feature_writes(sends(XD7, Xd7Mouse(xd7_image()), edit, XD7_GATE))
        # 0x451ba0: [x, y, flags, chk], dpi/50-1, high bits X 2-3 / Y 6-7, written
        # through WriteEEPROM with 8-byte chunks; then colour (0x451a80), count
        # (flag 0x80) and current stage (flag 0x10) records, as apply 0x411640 orders them.
        self.assertEqual(writes, [
            vp.build_memory_write(0x0C, bytes.fromhex("07070047")),
            vp.build_memory_write(0x10, bytes.fromhex("070788bf")),
            vp.build_memory_write(0x30, bytes.fromhex("0102034f")),
            vp.build_memory_write(0x14, bytes.fromhex("1f1f0017")),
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

    def test_profile_switch_dpi_lock_and_combination_records(self):
        def edit(config):
            buttons = config.profile().buttons
            buttons["dpi"] = act.make("profile", op="cycle")              # 0xb0 -> 9
            buttons["back"] = act.make("dpi", op="lock", dpi=400)         # 0xa6 -> [0a, raw, 0]
            buttons["forward"] = act.make("chord", usage=0x1E, usage2=0x1F)
        writes = feature_writes(sends(XD7, Xd7Mouse(xd7_image()), edit, XD7_GATE))
        # 0x410b40: 0xb0 -> record 09; 0xa6 -> (encoder 0x40d1c0(400) & 0xff) << 8 | 0x0a,
        # 400 / 50 - 1 = 7; 0x410de0: 1 down, 2 down, 2 up, 1 up.
        block = bytes.fromhex("04 811e00 811f00 411f00 411e00")
        block += bytes((vp.calc_checksum(block),))
        self.assertEqual(writes, [                     # spec order: forward, back, dpi
            write(0x180, block[:10].hex()), write(0x18A, block[10:].hex()),
            write(0x70, "05000050"),
            write(0x6C, "0a070044"),
            write(0x74, "0900004c"),
        ])

    def test_settings_records_in_the_apply_order(self):
        def edit(config):
            config.profile().settings.update({"sleep": 30, "debounce": 4, "lod": 2,
                                              "motion-sync": False, "ripple-control": True,
                                              "angle-snapping": True})
        writes = feature_writes(sends(XD7, Xd7Mouse(xd7_image()), edit, XD7_GATE))
        # apply 0x411640: flags 0x200 LOD 0x0a, 0x400 FixLine 0xaf, 0x800 ripple 0xb1,
        # 0x1000 debounce 0xa9, 0x2000 motion sync 0xab, 0x40000 sleep 0xb5,
        # each [value, 0x55 - value].
        self.assertEqual(writes, [write(0x0A, "0253"), write(0xAF, "0154"), write(0xB1, "0154"),
                                  write(0xA9, "0451"), write(0xAB, "0055"), write(0xB5, "1e37")])

    def test_dpi_indicator_effects(self):
        cases = (
            (ZoneState("off", (0, 0, 0), 50, 50), "00 55"),
            (ZoneState("steady", (0, 0, 0), 100, 50), "01 54 ff 56 03 52"),
            (ZoneState("breathing", (0, 0, 0), 70, 100), "02 53 b4 a1 01 54"),
        )
        for state, expected in cases:
            with self.subTest(mode=state.mode):
                writes = feature_writes(sends(XD7, Xd7Mouse(xd7_image()),
                                              lambda c: c.profile().lighting.update(dpi=state),
                                              XD7_GATE))
                # apply 0x411640, LED flag 4: [mode, 0x55-mode, table[level], ~, speed, ~];
                # mode0 writes only00 55; its old brightness/speed bytes stay untouched.
                self.assertEqual(writes, [write(0x4C, expected)])

    def test_another_profile_is_written_after_switching_to_it_and_back(self):
        mouse = Xd7Mouse(xd7_image())

        def edit(config):
            config.profiles[2].buttons["left"] = act.make("mouse", button="right")
            config.profiles[2].settings["debounce"] = 20
        sent = features(sends(XD7, mouse, edit, XD7_GATE))
        self.assertEqual(sent, [profile_command(2), write(0x60, "01020052"),
                                write(0xA9, "1441"), profile_command(0)])
        self.assertEqual(mouse.images[2][0x60:0x64], bytes.fromhex("01020052"))
        self.assertEqual(mouse.images[0][0x60:0x64], bytes.fromhex("01010053"))
        self.assertEqual(mouse.active, 0)

    def test_switching_the_active_profile(self):
        mouse = Xd7Mouse(xd7_image())
        sent = features(sends(XD7, mouse, lambda c: setattr(c, "active_profile", 3), XD7_GATE))
        self.assertEqual(sent, [profile_command(3)])
        self.assertEqual(mouse.active, 3)

    def test_each_profile_has_its_own_macro_slots(self):
        mouse = Xd7Mouse(xd7_image())
        macro = Macro("ab", [MacroEvent("key", 0x04, True, 10), MacroEvent("key", 0x04, False, 10)])

        def edit(config):
            config.macros[19] = macro                                     # profile 2, slot 4
            config.profiles[1].buttons["back"] = act.make("macro", slot=19, mode="hold")
        driver = AresonDriver(XD7, RecordingTransport(mouse), XD7_GATE)
        old = driver.read()
        new = old.copy()
        edit(new)
        driver.write(old, new)
        image = vp.build_macro_image("ab", [vp.MacroEvent(0x04, True, 10),
                                            vp.MacroEvent(0x04, False, 10)])
        self.assertEqual(bytes(mouse.images[1][0x780:0x780 + len(image)]), image)
        self.assertEqual(mouse.images[1][0x6C:0x70], rec(0x06, 0x03, 0xFE))   # hold = fe
        self.assertEqual(bytes(mouse.images[0][0x780:0x780 + len(image)]),
                         bytes(xd7_image()[0x780:0x780 + len(image)]))
        again = AresonDriver(XD7, RecordingTransport(mouse), XD7_GATE).read()
        self.assertEqual(again.macros[19], macro)
        self.assertEqual(again.profiles[1].buttons["back"],
                         act.make("macro", slot=19, mode="hold"))
        bad = again.copy()
        bad.profiles[0].buttons["back"] = act.make("macro", slot=19)
        with self.assertRaises(NotSupported):
            driver.plan(again, bad)

    def test_unknown_records_survive(self):
        image = xd7_image()
        image[0x74:0x78] = rec(0x03, 0x1F, 0x00)    # a record type the build never writes
        mouse = Xd7Mouse(image)
        driver = AresonDriver(XD7, RecordingTransport(mouse), XD7_GATE)
        config = driver.read()
        self.assertEqual(config.profile().buttons["dpi"], {"kind": "default"})
        edited = config.copy()
        edited.profile().buttons["left"] = act.make("mouse", button="right")
        driver.write(config, edited)
        self.assertEqual(mouse.mem[0x74:0x78], image[0x74:0x78])
        self.assertEqual(mouse.mem[0xA9:0xB9], image[0xA9:0xB9])

    def test_factory_values_restore_a_changed_profile(self):
        image = xd7_image()
        image[0x00:0x02] = rec(0x08)                          # 125 Hz
        image[0xB5:0xB7] = rec(60)                            # sleep 10 min
        image[0x4C:0x52] = bytes.fromhex("0055")      # DPI indicator off
        mouse = Xd7Mouse(image)
        driver = AresonDriver(XD7, RecordingTransport(mouse), XD7_GATE)
        config = driver.read()
        factory = driver.factory_config()
        factory.macros, factory.info = config.macros, config.info
        driver.write(config, factory)
        for p in range(4):
            self.assertEqual(mouse.images[p][0x00:0x02], rec(0x01))
            self.assertEqual(mouse.images[p][0xB5:0xB7], rec(6))
            self.assertEqual(mouse.images[p][0x4C:0x52], bytes.fromhex("025380d50352"))

    def test_vendor_derived_writes_do_not_need_hardware_opt_in(self):
        driver = AresonDriver(XD7, RecordingTransport(Xd7Mouse(xd7_image())))
        config = driver.read()
        edited = config.copy()
        edited.profile().polling = 250
        self.assertTrue(driver.write(config, edited))

    def test_backup_and_restore_cover_every_profile(self):
        mouse = Xd7Mouse(xd7_image(), active=1)
        driver = AresonDriver(XD7, RecordingTransport(mouse), XD7_GATE)
        config = driver.read()
        image = json.loads(json.dumps(driver.backup()))
        self.assertEqual((image["active"], sorted(image["profiles"])), (1, ["0", "1", "2", "3"]))
        edited = config.copy()
        for profile in edited.profiles:
            profile.polling = 250
        edited.profiles[3].settings["lod"] = 2
        driver.write(config, edited)
        self.assertNotEqual(bytes(mouse.images[3]), bytes(xd7_image()))
        before = [bytes(m) for m in mouse.images]
        with self.assertRaises(NotSupported):
            driver.restore(image)
        self.assertEqual([bytes(m) for m in mouse.images], before)

    def test_read_and_backup_restore_selection_when_another_profile_read_fails(self):
        class FailingMouse(Xd7Mouse):
            def __call__(self, op, arg, length):
                if op == "feature" and arg[1] == vp.CMD_READ and self.active != 0:
                    raise DriverError("injected profile read failure")
                return super().__call__(op, arg, length)

        for operation in ("read", "backup"):
            with self.subTest(operation=operation):
                mouse = FailingMouse(xd7_image())
                driver = AresonDriver(XD7, RecordingTransport(mouse), XD7_GATE)
                with self.assertRaisesRegex(DriverError, "injected profile read failure"):
                    getattr(driver, operation)()
                self.assertEqual(mouse.active, 0)
                self.assertEqual(mouse.switches[-1], 0)

    def test_read_restores_selection_when_switch_acknowledgement_is_lost(self):
        class LostAckMouse(Xd7Mouse):
            def __call__(self, op, arg, length):
                result = super().__call__(op, arg, length)
                if op == "feature" and arg[1] == 0x10 and arg[6] != 0:
                    raise DriverError("lost switch acknowledgement")
                return result

        mouse = LostAckMouse(xd7_image())
        driver = AresonDriver(XD7, RecordingTransport(mouse), XD7_GATE)
        with self.assertRaisesRegex(DriverError, "lost switch acknowledgement"):
            driver.read()
        self.assertEqual(mouse.active, 0)

    def test_failed_profile_write_restores_original_selection(self):
        class FailingWriteMouse(Xd7Mouse):
            def __call__(self, op, arg, length):
                if op == "feature" and arg[1] == vp.CMD_WRITE:
                    raise DriverError("injected write failure")
                return super().__call__(op, arg, length)

        mouse = FailingWriteMouse(xd7_image())
        transport = RecordingTransport(mouse)
        driver = AresonDriver(XD7, transport, XD7_GATE)
        old = driver.read()
        new = old.copy()
        new.profiles[2].polling = 250
        transport.sent.clear()
        with self.assertRaisesRegex(DriverError, "injected write failure"):
            driver.write(old, new)
        self.assertEqual(mouse.active, old.active_profile)
        self.assertEqual(transport.sent[0][1][1], 0x0E)  # refresh selector before a partial write

    def test_raw_restore_is_refused_before_io(self):
        driver = AresonDriver(XD7, RecordingTransport(Xd7Mouse(xd7_image())), XD7_GATE)
        driver.transport.sent.clear()
        with self.assertRaises(NotSupported):
            driver.restore({"profiles": {"-1": ""}, "active": -1})
        self.assertEqual(driver.transport.sent, [])


class AuditTests(unittest.TestCase):
    def test_indicator_records_match_native_vendor_writer_inputs(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[1] / "tests/fixtures/areson"
        driver = AresonDriver(XD7, RecordingTransport(), XD7_GATE)
        for name, state in (("xd7-indicator-off", ZoneState("off")),
                            ("xd7-indicator-mode1-brightness-index5-speed3",
                             ZoneState("steady", brightness=50, speed=50))):
            fixture = json.loads((root / f"{name}.json").read_text())
            self.assertEqual(driver._dpi_led_record(0, state),
                             bytes.fromhex(fixture["reports"][0]["data"]))

    def test_indicator_off_preserves_brightness_and_speed(self):
        mouse = Xd7Mouse(xd7_image())
        before = bytes(mouse.images[0][0x4E:0x52])
        sends(XD7, mouse, lambda config: config.profile().lighting.update(dpi=ZoneState("off")),
              XD7_GATE)
        self.assertEqual(bytes(mouse.images[0][0x4E:0x52]), before)

    def test_negative_acknowledgements_are_errors(self):
        class NegativeAck(AresonMouse):
            def __call__(self, op, arg, length):
                answer = super().__call__(op, arg, length)
                if op == "feature":
                    response = bytearray(self.pending.pop())
                    response[2] = 1
                    response[16] = (0x55 - sum(response[:16])) & 255
                    self.pending.append(bytes(response))
                return answer
        driver = AresonDriver(VENUS, RecordingTransport(NegativeAck(GOOD)))
        with self.assertRaisesRegex(DriverError, "status 0x01"):
            driver._read(0, 2)

    def test_usb_revision_selects_sensor_without_a_fallback(self):
        for release, sensor in ((0, vp.SENSOR_3325), (0x1000, vp.SENSOR_3335),
                                (0x2000, vp.SENSOR_3330)):
            driver = AresonDriver(VENUS, RecordingTransport(),
                                  node=HidNode(b"fake", 0x25A7, 0xFA08, release=release))
            self.assertEqual(driver.sensor, sensor)
        for release in (None, 0xF000):
            with self.assertRaises(NotSupported):
                AresonDriver(VENUS, RecordingTransport(),
                             node=HidNode(b"fake", 0x25A7, 0xFA08, release=release))

    def test_unknown_dpi_does_not_become_a_nearby_valid_value(self):
        image = bytearray(FACTORY)
        image[0x0C] = 255
        with self.assertRaisesRegex(DriverError, "unsupported DPI"):
            AresonDriver(VENUS, RecordingTransport(AresonMouse(image))).read()

    def test_type05_macro_is_opaque_and_never_partially_decoded(self):
        from qindamouse.drivers.areson import decode_macro
        raw = bytearray(32)
        raw[31] = 3
        raw.extend(bytes.fromhex("8104000003 8501000003 4104000003"))
        self.assertIsNone(decode_macro(raw))

    def test_delay_minimum_is_specific_to_the_older_builds(self):
        macro = Macro("test", [MacroEvent("key", 4, True, 0), MacroEvent("key", 4, False, 2)])
        for spec, minimum in ((VENUS, 3), (M913, 3), (XD7, 0)):
            driver = AresonDriver(spec, RecordingTransport(), WriteGate({spec.id}))
            memory = bytearray(0x1B00)
            for step in driver._macro_steps(0, macro):
                if step.op == "feature" and step.data[1] == 7:
                    address, size = int.from_bytes(step.data[3:5], "big"), step.data[5]
                    memory[address:address + size] = step.data[6:6 + size]
            self.assertEqual(memory[0x323:0x325], bytes((0, minimum)))
            self.assertEqual(memory[0x328:0x32A], bytes((0, max(2, minimum))))

    def test_shared_usb_match_preserves_established_venus_writes(self):
        node = HidNode(b"fake", 0x25A7, 0xFA07, interface=1,
                       product="2.4G Wireless Receiver", release=0x1000)
        spec = registry.match([node])[0][0]
        self.assertEqual(spec.id, "utechsmart-venus-pro")
        self.assertTrue(WriteGate().allowed(spec))
        self.assertNotIn("reset", parity.gaps(spec))

    def test_real_xd7_read_and_backup_never_switch_profiles(self):
        spec = registry.spec("fantech-aria-xd7")
        spec = dataclasses.replace(spec, driver={**spec.driver, "write_verification": {
            "pending": ["buttons"], "reason": "Synthetic unresolved transport checksum defect."}})
        for operation in ("read", "backup"):
            mouse = Xd7Mouse(xd7_image(), active=2)
            transport = RecordingTransport(mouse)
            driver = AresonDriver(spec, transport, WriteGate({spec.id}))
            result = getattr(driver, operation)()
            self.assertEqual(mouse.active, 2)
            self.assertEqual(mouse.switches, [])
            if operation == "read":
                self.assertEqual(result.info["unread_profiles"], [0, 1, 3])
            else:
                self.assertTrue(result["partial"])
                self.assertEqual(list(result["profiles"]), ["2"])

    def test_unsupported_model_never_receives_active_notification(self):
        mouse = Xd7Mouse(xd7_image(), cid=255, mid=255)
        transport = RecordingTransport(mouse)
        driver = AresonDriver(XD7, transport, XD7_GATE)
        with self.assertRaises(NotSupported):
            driver.read()
        self.assertEqual([data[1] for op, data in transport.sent if op == "feature"], [3, 1])

    def test_unsupported_consumer_and_macro_allocations_are_refused(self):
        driver = AresonDriver(XD7, RecordingTransport(), XD7_GATE)
        with self.assertRaisesRegex(NotSupported, "consumer"):
            driver._binding_reports(3, act.make("consumer", usage=0xB0))
        with self.assertRaisesRegex(NotSupported, "physical button"):
            driver._binding_reports(3, act.make("macro", slot=1))

    def test_static_capability_coverage(self):
        self.assertEqual(parity.gaps(XD7), [])
        self.assertEqual(parity.gaps(M913), ["reset"])
        self.assertEqual(parity.gaps(VENUS), ["action:chord"])   # needs a hardware capture

    def test_real_vendor_derived_candidates_can_write_without_physical_tests(self):
        for name in ("redragon-m913", "fantech-aria-xd7"):
            with self.subTest(name=name):
                spec = registry.spec(name)
                mouse = Xd7Mouse(xd7_image()) if name == "fantech-aria-xd7" else AresonMouse(GOOD)
                transport = RecordingTransport(mouse)
                driver = AresonDriver(spec, transport)
                old = driver.read()
                new = old.copy()
                new.profile().polling = next(r for r in spec.polling if r != old.profile().polling)
                transport.sent.clear()
                self.assertTrue(driver.write(old, new))
                self.assertTrue(transport.sent)


if __name__ == "__main__":
    unittest.main()
