"""Offline checks of the Sinowealth OEM driver (Glorious Model O, Trust GXT 970).

The emulated mouse answers the two feature reports of the vendors' CDrv8948
class: 05 carries commands and their answers, 04 carries 520-byte data
blocks. Its settings block is synthetic, using selected values from Cfg.ini
([SENSOR_1] DPI 400/800/1600/3200/5000/10000 with DEFLEVEL 2 and DC colours,
DR 0x1000, LEDParam: Glorious Mode, LedOpt3 colours) laid out the way the
tool's fills write it (OemDrv.exe 0x4158f0 settings, 0x415e70 lighting).
Expected reports are spelled out from the vendor's builders (0x413f10
settings, 0x413fc0 button table, 0x414060 macro buffer, 0x4147c0 records,
0x414e80 macro events), not produced by the driver's own helpers.
"""
from __future__ import annotations

import json
import dataclasses
import unittest

from qindamouse import actions as act
from qindamouse import registry
from qindamouse.driver import DriverError, NotSupported, WriteBlocked, WriteGate
from qindamouse.drivers.sinowealth import SinowealthDriver, encode_macro, encode_action, KEY_USAGES
from qindamouse.model import DpiConfig, DpiStage, Macro, MacroEvent, ZoneState
from qindamouse.transport import RecordingTransport

def offline_spec(name):
    """Synthetic, recording-only encoder fixture; real proof is checked separately."""
    spec = registry.spec(name)
    return dataclasses.replace(spec, driver={k: v for k, v in spec.driver.items()
                                              if k != "write_verification"})


MODEL_O = offline_spec("glorious-model-o")
GXT = offline_spec("trust-gxt-970")
NO_FUNCTION = bytes((0x50, 0x01, 0, 0))


def model_o_block() -> bytearray:
    """Synthetic Model O-like settings block with deliberate non-default effects/LOD."""
    block = bytearray(0x1F8)
    block[0:5] = (0x64, 0x06, 0x04, 0x36, 0xC0)   # marker, PMW3360, 1000 Hz, 6 on/3rd, 7-8 off
    block[5:11] = (3, 7, 15, 31, 49, 99)               # 400 ... 10000 DPI (DPIHW = DPI / 100 - 1)
    colours = ((255, 255, 0), (0, 0, 255), (255, 0, 0), (0, 255, 0), (255, 0, 255),
               (255, 255, 255))
    for slot, colour in enumerate(colours):
        block[0x15 + 3 * slot:0x18 + 3 * slot] = colour
    block[0x2D:0x30] = (0x01, 0x41, 0x00)              # Glorious Mode, brightness 4 / speed 1
    block[0x30:0x34] = (0x40, 255, 0, 0)               # Single Color block, red (stored R,B,G)
    block[0x34:0x36] = (0x41, 7)                       # Breathing: seven LedOpt3 colours
    for index, (r, g, b) in enumerate(((255, 0, 0), (0, 0, 255), (0, 255, 0), (0, 255, 255),
                                       (255, 0, 255), (255, 255, 0), (255, 255, 255))):
        block[0x36 + 3 * index:0x39 + 3 * index] = (r, b, g)
    block[0x4B], block[0x4C], block[0x6C], block[0x74] = 0x41, 0x41, 0x41, 0x41
    block[0x75:0x79] = (0x01, 0, 0, 255)                # Breathing (Single Color): green in R,B,G order
    block[0x79] = 0x02                                  # LOD byte, not modelled
    block[0x7B:0x8C] = b"\x5a" * 0x11                   # beyond the stored length, as read
    return block


class SinowealthMouse:
    """Configuration interface: 05 commands answered by get-feature, 04 blocks."""

    def __init__(self, block: bytes, psd: bytes = b"V103"):
        self.block = bytearray(block)
        self.psd = psd
        self.command = 0
        self.buttons = None
        self.macros: dict[int, bytes] = {}

    def __call__(self, op, arg, length):
        if op == "feature" and arg[0] == 0x05:
            self.command = arg[1]
        elif op == "feature" and arg[0] == 0x04:
            if arg[1] == 0x11:
                self.block[:0x7B] = arg[8:8 + 0x7B]
            elif arg[1] == 0x12:
                self.buttons = bytes(arg[8:8 + 80])
            elif arg[1] == 0x30:
                self.macros[arg[8]] = bytes(arg[9:9 + 0x1FE])
        elif op == "get-feature" and arg == 0x05:
            data = self.psd if self.command == 0x01 else bytes(4)
            return bytes((0x05, self.command)) + data
        elif op == "get-feature" and arg == 0x04 and self.command == 0x11:
            return (bytes((0x04, 0x11, 0x00, 0x7B, 0, 0, 0, 0)) + self.block).ljust(0x208, b"\0")
        return b""


def gxt_block(polling: int = 0x04) -> bytearray:
    """A GXT 970 (PMW3325) block with stage 1 on; the rest as zeros."""
    return bytearray((0x64, 0x0B, polling, 0x11, 0xFE, 0x01)).ljust(0x1F8, b"\0")


def connect(spec=MODEL_O, block=None, gate=None, **mouse):
    device = SinowealthMouse(model_o_block() if block is None else block, **mouse)
    transport = RecordingTransport(device)
    driver = SinowealthDriver(spec, transport, gate or WriteGate({spec.id}))
    return driver, driver.read(), device, transport


def settings_report(block: bytes) -> bytes:
    return (bytes((0x04, 0x11, 0x00, 0x7B, 0, 0, 0, 0)) + bytes(block[:0x8C])).ljust(0x208, b"\0")


def sent_features(steps) -> list[bytes]:
    return [s.data for s in steps if s.op == "feature"]


class ReadTests(unittest.TestCase):
    def test_vendor_derived_candidates_write_without_hardware_opt_in(self):
        from qindamouse import parity
        for name in ("glorious-model-o", "trust-gxt-970"):
            with self.subTest(name=name):
                spec = registry.spec(name)
                driver, old, _, transport = connect(spec=spec,
                                                    block=gxt_block() if name == "trust-gxt-970" else None)
                new = old.copy()
                new.profile().polling = 125
                transport.sent.clear()
                self.assertTrue(driver.write(old, new))
                self.assertTrue(transport.sent)
                self.assertEqual(driver.read().profile().polling, 125)

    def test_synthetic_block_decodes_the_expected_fields(self):
        _, config, _, transport = connect()
        self.assertEqual(transport.sent, [
            ("feature", bytes((5, 0x01, 0, 0, 0, 0))), ("delay", (40).to_bytes(4, "little")),
            ("get-feature", b"\x05"),
            ("feature", bytes((5, 0x11, 0, 0, 0, 0))), ("delay", (40).to_bytes(4, "little")),
            ("get-feature", b"\x04"),
        ("feature", bytes((5, 0x1a, 0, 0, 0, 0))), ("delay", (40).to_bytes(4, "little")),
        ("get-feature", b"\x05")])
        profile = config.profile()
        self.assertEqual(profile.buttons, {b.id: {"kind": "default"} for b in MODEL_O.buttons})
        self.assertEqual([s.x for s in profile.dpi.stages], [400, 800, 1600, 3200, 5000, 10000])
        self.assertTrue(all(s.enabled and s.y is None for s in profile.dpi.stages))
        self.assertEqual(profile.dpi.active, 2)
        self.assertEqual(profile.dpi.stages[0].color, (255, 255, 0))
        self.assertEqual(profile.polling, 1000)
        self.assertEqual(profile.lighting["underglow"], ZoneState("cycle", (255, 0, 0)))
        self.assertEqual(config.macros, {})

    def test_wrong_product_signature_is_refused(self):
        with self.assertRaises(DriverError):
            connect(psd=b"V108")

    def test_gxt_reads_both_sensor_tables(self):
        block = model_o_block()
        block[1], block[2], block[3], block[4] = 0x0E, 0x83, 0x12, 0xFC   # PMW3327, 500 Hz, XY
        block[5:9] = (74, 1, 57, 59)                    # 12400/200, 5800/6000
        _, config, _, transport = connect(GXT, block)
        self.assertIn(("feature", bytes((5, 0x01, 0, 0, 0, 0))), transport.sent)
        stages = config.profile().dpi.stages
        self.assertEqual([(stages[0].x, stages[0].y), (stages[1].x, stages[1].y)],
                         [(12400, 200), (5800, 6000)])
        self.assertEqual([s.enabled for s in stages], [True, True, False, False, False, False])
        self.assertEqual(config.profile().polling, 500)
        block[1] = 0x0B                                 # PMW3325: 59 = 10000, 50 = 5500
        block[2], block[5:7] = 0x03, (59, 50)
        stages = connect(GXT, block)[1].profile().dpi.stages
        self.assertEqual([stages[0].x, stages[1].x], [10000, 5500])


class PlanTests(unittest.TestCase):
    def test_dpi_and_polling(self):
        driver, config, _, _ = connect()
        edited = config.copy()
        stages = [DpiStage(800, color=(1, 2, 3)), DpiStage(1600), DpiStage(3200, enabled=False),
                  DpiStage(5000), DpiStage(6400, 3200), DpiStage(12000, enabled=False)]
        edited.profile().dpi = DpiConfig(stages, 3)
        edited.profile().polling = 500
        block = model_o_block()
        block[2] = 0x80 | 0x03                          # XY records, 500 Hz
        block[3] = 0x04 | 3 << 4                        # four stages on, the 3rd of them current
        block[4] = 0xC0 | 0x04 | 0x20
        block[5:0x15] = bytes((7, 7, 15, 15, 31, 31, 49, 49, 63, 31, 119, 119, 0, 0, 0, 0))
        block[0x15:0x18] = (1, 2, 3)
        steps = driver.plan(config, edited)
        self.assertEqual(sent_features(steps), [settings_report(block)])
        self.assertEqual([s.ms for s in steps if s.op == "delay"], [20])

    def test_dpi_values_snap_to_the_sensor_table(self):
        driver, config, _, _ = connect(GXT, gxt_block(0x03))
        edited = config.copy()
        edited.profile().dpi = DpiConfig([DpiStage(5200)], 0)
        report = sent_features(driver.plan(config, edited))[0]
        self.assertEqual(report[8 + 5], 49)             # 5200 is not stored: 5000 (raw 49)

    def test_lighting(self):
        driver, config, _, _ = connect()
        for state, changes in (
                (ZoneState("steady", (1, 2, 3)), {0x2D: 2, 0x31: 1, 0x32: 3, 0x33: 2, 0x7A: 0}),
                (ZoneState("breathing", (9, 8, 7)), {0x2D: 10, 0x76: 9, 0x77: 7, 0x78: 8}),
                (ZoneState("off", (255, 0, 0)), {0x2D: 0, 0x7A: 3}),
                (ZoneState("wave", (255, 0, 0)), {0x2D: 9})):
            with self.subTest(mode=state.mode):
                edited = config.copy()
                edited.profile().lighting["underglow"] = state
                block = model_o_block()
                for at, value in changes.items():
                    block[at] = value
                self.assertEqual(sent_features(driver.plan(config, edited)),
                                 [settings_report(block)])

    def test_gxt_breathing_is_a_one_colour_list(self):
        driver, config, _, _ = connect(GXT, gxt_block())
        edited = config.copy()
        edited.profile().lighting["logo"] = ZoneState("breathing", (10, 20, 30))
        report = sent_features(driver.plan(config, edited))[0]
        self.assertEqual(report[8 + 0x2D], 3)
        self.assertEqual(report[8 + 0x35:8 + 0x39], bytes((1, 10, 20, 30)))

    def test_buttons_write_the_whole_table(self):
        driver, config, device, _ = connect()
        edited = config.copy()
        edited.profile().buttons["back"] = act.make("key", usage=0x04, mods=act.MOD_CTRL)
        edited.profile().buttons["dpi"] = act.make("consumer", usage=0xE9)
        table = (bytes((0x11, 0x01, 0, 0)) + bytes((0x11, 0x02, 0, 0)) + bytes((0x11, 0x04, 0, 0))
                 + bytes((0x21, 0x01, 0x04, 0)) + bytes((0x11, 0x10, 0, 0))
                 + bytes((0x22, 0x40, 0, 0)) + NO_FUNCTION * 14)
        report = (bytes((0x04, 0x12, 0x00, 0x50, 0, 0, 0, 0)) + table).ljust(0x208, b"\0")
        self.assertEqual(sent_features(driver.plan(config, edited)), [report])
        driver.write(config, edited)
        self.assertEqual(device.buttons, table)

    def test_gxt_factory_table_follows_the_cfg_slots(self):
        driver, config, device, _ = connect(GXT, gxt_block())
        edited = config.copy()
        edited.profile().buttons["side-1"] = act.make("disabled")
        driver.write(config, edited)
        slots = [device.buttons[4 * i:4 * i + 4] for i in range(20)]
        self.assertEqual(slots[0:5], [bytes((0x11, 1, 0, 0)), bytes((0x11, 2, 0, 0)),
                                      bytes((0x11, 4, 0, 0)), bytes((0x41, 1, 0, 0)),
                                      bytes((0x41, 2, 0, 0))])
        keys = {slot: bytes((0x21, 0, usage, 0)) for slot, usage in
                ((7, 0x1F), (8, 0x20), (6, 0x21), (13, 0x22), (12, 0x23), (9, 0x24),
                 (10, 0x25), (11, 0x26))}
        for slot, record in keys.items():
            self.assertEqual(slots[slot - 1], record)
        self.assertEqual(slots[13], NO_FUNCTION)          # side-1 (slot 14) disabled

    def test_macro_and_its_button(self):
        driver, config, device, _ = connect()
        edited = config.copy()
        edited.macros[2] = Macro("x", [MacroEvent("key", 0xE0, True, 20),
                                       MacroEvent("key", 0x04, True, 30),
                                       MacroEvent("key", 0x04, False, 200),
                                       MacroEvent("delay", delay_ms=100),
                                       MacroEvent("key", 0xE4, False, 3),
                                       MacroEvent("mouse", 0x01, True, 256)])
        edited.profile().buttons["forward"] = act.make("macro", slot=2, mode="hold")
        driver.write(config, edited)
        # Logical forward is the first referenced macro, irrespective of library slot2.
        self.assertEqual(device.buttons[16:20], bytes.fromhex("70010401"))
        self.assertEqual(set(device.macros), {1})
        events = bytes((0, 5, 0xE0, 20, 0x01, 0xD0, 30, 0x04, 0x51, 0x2C, 0x04,
                        0x60, 3, 0x01, 0x91, 0x01, 0x01))
        self.assertEqual(encode_macro(edited.macros[2])[:len(events)], events)



class ReviewRegressionTests(unittest.TestCase):
    def test_gxt_clears_unused_breathing_palette(self):
        block = gxt_block()
        block[0x36:0x4b] = bytes([0xa5] * 21)
        driver, old, _, _ = connect(GXT, block)
        new = old.copy()
        new.profile().lighting["logo"] = ZoneState("breathing", (10, 20, 30))
        report = sent_features(driver.plan(old, new))[0]
        self.assertEqual(report[8 + 0x35:8 + 0x4b], bytes((1, 10, 20, 30)) + bytes(18))

    def test_gxt_stage_colour_sentinel_and_reduced_mask(self):
        block = gxt_block()
        block[0x15:0x18] = bytes((3, 4, 5))
        driver, old, _, _ = connect(GXT, block)
        new = old.copy()
        new.profile().dpi.stages[0].color = (1, 1, 1)
        report = sent_features(driver.plan(old, new))[0]
        self.assertEqual(report[8 + 0x15:8 + 0x18], bytes(3))
        driver, old, _, _ = connect()
        new = old.copy()
        new.profile().dpi = DpiConfig([DpiStage(800)], 0)
        report = sent_features(driver.plan(old, new))[0]
        self.assertEqual(report[8 + 3:8 + 5], bytes.fromhex("11fe"))

    def test_colour_edit_preserves_equal_axis_xy_records(self):
        block = model_o_block()
        block[2] |= 0x80
        block[5:0x15] = bytes.fromhex("030307070f0f1f1f3131636300000000")
        driver, old, _, _ = connect(block=block)
        new = old.copy()
        new.profile().dpi.stages[0].color = (1, 2, 3)
        report = sent_features(driver.plan(old, new))[0]
        self.assertEqual(report[8 + 2], 0x84)
        self.assertEqual(report[8 + 5:8 + 0x15], block[5:0x15])

    def test_unknown_enabled_dpi_is_rejected_but_disabled_raw_stays_intact(self):
        block = model_o_block()
        block[5] = 0
        with self.assertRaisesRegex(DriverError, "enabled DPI register"):
            connect(block=block)
        block[5] = 3
        block[4] |= 2
        block[6] = 0  # undecoded disabled slot
        driver, old, _, _ = connect(block=block)
        new = old.copy()
        new.profile().dpi.stages[0].color = (1, 2, 3)
        report = sent_features(driver.plan(old, new))[0]
        self.assertEqual(report[8 + 6], 0)

    def test_domain_checks_and_macro_allocation_refuse_before_io(self):
        driver, old, _, transport = connect()
        for action in (act.make("key", usage=0x68), act.make("scroll", dir="left")):
            new = old.copy()
            new.profile().buttons["back"] = action
            transport.sent.clear()
            with self.assertRaises(NotSupported):
                driver.write(old, new)
            self.assertEqual(transport.sent, [])
        with self.assertRaises(NotSupported):
            encode_macro(Macro("", [MacroEvent("key", 0x68)]))
        new = old.copy()
        new.macros[2] = Macro("", [MacroEvent("key", 4)])
        with self.assertRaisesRegex(NotSupported, "sequential allocation"):
            driver.plan(old, new)
        new = old.copy()
        new.profile().buttons["back"] = act.make("macro", slot=2)
        with self.assertRaisesRegex(NotSupported, "local event data"):
            driver.plan(old, new)

    def test_sparse_shared_macros_allocate_in_logical_button_order(self):
        for spec, block in ((MODEL_O, model_o_block()), (GXT, gxt_block())):
            driver, old, device, transport = connect(spec, block)
            new = old.copy()
            new.macros[8] = Macro("a", [MacroEvent("key", 4, True, 20)])
            new.macros[2] = Macro("b", [MacroEvent("key", 5, True, 30)])
            first, second, third = [b.id for b in spec.buttons[:3]]
            new.profile().buttons[first] = act.make("macro", slot=8)
            new.profile().buttons[second] = act.make("macro", slot=2, mode="count", count=7)
            new.profile().buttons[third] = act.make("macro", slot=8, mode="hold")
            transport.sent.clear()
            driver.write(old, new)
            self.assertEqual(device.buttons[:12], bytes.fromhex("700101017002010770010401"))
            self.assertEqual(device.macros[1], bytes.fromhex("0001d01404").ljust(510, b"\0"))
            self.assertEqual(device.macros[2], bytes.fromhex("0001d01e05").ljust(510, b"\0"))
            features = [raw for op, raw in transport.sent if op == "feature"]
            self.assertEqual([raw[1] for raw in features],
                             [0x30, 0x30, 0x12] if spec == GXT else [0x11, 0x30, 0x30, 0x12])
            macro_reports = [raw for raw in features if raw[1] == 0x30]
            self.assertEqual(macro_reports[0],
                             bytes.fromhex("0430020000000000010001d01404").ljust(520, b"\0"))
            delays = [int.from_bytes(raw, "little") for op, raw in transport.sent if op == "delay"]
            self.assertEqual(delays, [20, 38, 20, 38, 38] if spec == GXT else [40, 22, 22, 22])

    def test_live_rmw_preserves_external_changes_and_vendor_order(self):
        for spec, block, expected_delays in ((MODEL_O, model_o_block(), [40, 22, 20]),
                                             (GXT, gxt_block(), [38, 38, 20, 38])):
            with self.subTest(spec=spec.id):
                driver, old, device, transport = connect(spec, block)
                new = old.copy()
                button = "back" if spec == MODEL_O else "side-1"
                new.profile().buttons[button] = act.make("disabled")
                new.profile().polling = 125
                device.block[0x31] = 55  # external update after initial read
                transport.sent.clear()
                driver.write(old, new)
                self.assertEqual(device.block[0x31], 55)
                features = [data for op, data in transport.sent if op == "feature"]
                self.assertEqual([x[1] for x in features],
                                 [0x12, 0x11, 0x11] if spec == GXT else [0x11, 0x12, 0x11])
                delays = [int.from_bytes(data, "little") for op, data in transport.sent if op == "delay"]
                self.assertEqual(delays, expected_delays)
                with self.assertRaisesRegex(NotSupported, "byte previews"):
                    driver.execute(driver.plan(old, new))


class RecordTests(unittest.TestCase):
    def test_unmodelled_bytes_are_written_back_as_read(self):
        block = model_o_block()
        block[0x2D] = 0xfe                               # unknown effect remains opaque
        driver, config, device, _ = connect(block=block)
        self.assertEqual(config.profile().lighting["underglow"].mode, "custom")
        edited = config.copy()
        edited.profile().polling = 125
        driver.write(config, edited)
        expected = bytearray(block)
        expected[2] = 0x01
        self.assertEqual(device.block, expected)
        recolour = edited.copy()
        recolour.profile().lighting["underglow"] = ZoneState("custom", (1, 1, 1))
        with self.assertRaises(NotSupported):
            driver.plan(edited, recolour)

    def test_unsupported_actions_and_clearing_macros_are_refused(self):
        driver, config, _, _ = connect()
        for edit in (lambda c: c.profile().buttons.update(left=act.make("consumer", usage=0x30)),
                     lambda c: c.profile().buttons.update(left=act.make("profile", op="cycle")),
                     lambda c: c.macros.update({10: Macro("x", [MacroEvent("key", 4)])})):
            edited = config.copy()
            edit(edited)
            with self.assertRaises(NotSupported):
                driver.plan(config, edited)

    def test_backup_restore_round_trip(self):
        driver, config, device, _ = connect()
        image = json.loads(json.dumps(driver.backup()))
        self.assertEqual(bytes.fromhex(image["data"]), bytes(model_o_block()[:0x8C]))
        edited = config.copy()
        edited.profile().polling = 250
        edited.profile().lighting["underglow"] = ZoneState("off", (0, 0, 0))
        driver.write(config, edited)
        self.assertNotEqual(device.block[:0x8C], model_o_block()[:0x8C])
        driver.restore(image)
        self.assertEqual(device.block, model_o_block())
        self.assertEqual(driver.read(), config)


class GateTests(unittest.TestCase):
    def test_decoded_specs_write_and_restore_without_hardware_opt_in(self):
        driver, config, device, _ = connect(gate=WriteGate())
        edited = config.copy()
        edited.profile().polling = 500
        image = driver.backup()
        driver.write(config, edited)
        self.assertNotEqual(device.block, model_o_block())
        driver.restore(image)
        self.assertEqual(device.block, model_o_block())


if __name__ == "__main__":
    unittest.main()
