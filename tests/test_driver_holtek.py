"""Offline Holtek host-reader and record-codec checks.

Literal vectors cite vendor host builders and default files. Only the two
active-profile fixtures are genuine native execution traces. Complete Apply,
macro upload and raw restore remain unsupported; no real HID node is opened.
"""
from __future__ import annotations

import dataclasses
import json
import unittest
from pathlib import Path

from qindamouse import actions as act, parity, registry
from qindamouse.driver import DriverError, NotSupported, WriteBlocked, WriteGate
from qindamouse.drivers.holtek import (HoltekDriver, active_profile_reports, decode_macro,
                                      decode_record, decode_stage, encode_action,
                                      encode_macro, encode_stage)
from qindamouse.model import Macro, MacroEvent, ZoneState
from qindamouse.transport import RecordingTransport

ROOT = Path(__file__).resolve().parents[1]
DEVICE_SPEC = registry.spec("utechsmart-venus-mmo")
SPEC = dataclasses.replace(DEVICE_SPEC, driver={k: v for k, v in DEVICE_SPEC.driver.items()
                                               if k not in ("write_verification", "read_pending")})
BASES = (0x40, 0x100, 0x1B0, 0x260, 0x310)  # hid.exe table0x47e5bc
BEGIN, END = (bytes.fromhex(s).ljust(16, b"\0") for s in ("02f500", "02f501"))


def image():
    data = bytearray(0x1030)
    data[0x2C], data[0x3D] = 1, 0x81
    records = {0: "81000000", 1: "82000000", 2: "83000000", 3: "92030100",
               4: "8a000000", 5: "89000000", 19: "8d000000",
               22: "8b000000", 23: "8c000000"}
    # Historical hardware read defaults differ from the vendor reset files.
    records.update({i + 6: f"9000{0x59 + i:02x}00" for i in range(10)})
    records.update({16: "90005600", 17: "90005700"})
    for p, base in enumerate(BASES):
        data[base:base + 4] = bytes((5, 0, 1, 0))
        # RSProfile1-5 indices9,19,39,71,106 through hid.exe0x40fb00.
        data[base + 4:base + 34] = bytes.fromhex(
            "011600000000 012d00000000 015a00000000 015c01000000 017c04000000")
        for index, raw in records.items():
            at = base + 0x42 + 4 * index
            data[at:at + 4] = bytes.fromhex(raw)
        data[0x449 + 8 * p:0x450 + 8 * p] = bytes((255, 0, 0, 2, 5, 1, 2))
        data[0x32 + 2 * p] = (2, 1, 8, 4, 3)[p]
    return data


class MemoryMouse:
    def __init__(self, data):
        self.data, self.reply = bytearray(data), b""

    def __call__(self, op, arg, length):
        if op == "get-feature":
            return self.reply.ljust(length, b"\0")
        if op == "feature" and arg[1] == 0xF2:
            at, count = int.from_bytes(arg[2:4], "little"), arg[4]
            self.reply = bytes((arg[0], 8, arg[2], arg[3], count, 0, 0xFA, 0xFA)) + \
                self.data[at:at + count]
        return b""


def driver_for(data=None, gate=None, spec=SPEC):
    transport = RecordingTransport(MemoryMouse(image() if data is None else data))
    driver = HoltekDriver(spec, transport, gate or WriteGate({spec.id}))
    driver.open()
    return driver, driver.read(), transport


class ReadTests(unittest.TestCase):
    def test_host_fields_and_historical_opaque_records(self):
        driver, config, transport = driver_for()
        self.assertEqual(config.active_profile, 1)
        self.assertEqual(len(config.profiles), 5)
        self.assertEqual([s.x for s in config.profile().dpi.stages],
                         [1000, 2000, 4000, 8200, 16400])
        self.assertEqual(config.profile().buttons["fire"], {"kind": "default"})
        self.assertEqual(driver.unknown[(1, "fire")], bytes.fromhex("92030100"))
        self.assertEqual(config.profile().buttons["side-1"]["usage"], 0x59)
        self.assertEqual(config.profile().lighting["logo"],
                         ZoneState("breathing", (255, 0, 0), 67, 50))
        self.assertIsNone(config.profiles[4].polling)
        self.assertEqual(transport.sent[:2], [("feature", BEGIN), ("delay", (100).to_bytes(4, "little"))])
        self.assertEqual(transport.sent[-2:], [("feature", END), ("delay", (100).to_bytes(4, "little"))])
        self.assertEqual(driver.plan(config, config.copy()), [])

    def test_unknown_active_profile_is_not_guessed_from_another_address(self):
        data = image()
        data[0x2C] = 0xFF
        with self.assertRaisesRegex(DriverError, "unknown active-profile"):
            driver_for(data)

    def test_wheel_lines_use_host_defaults_without_inventing_read_requests(self):
        driver, config, transport = driver_for()
        self.assertEqual(config.profile().settings["wheel-scroll-lines"], 1)
        self.assertFalse(any(op == "feature" and data[1:5] == bytes.fromhex("f220000a")
                             for op, data in transport.sent))
        for key, value in (("pointer-speed", 10), ("double-click-speed", 5),
                           ("pointer-acceleration", 1)):
            self.assertEqual(config.profile().settings[key], value)

    def test_macro_reader_uses_vendor_twenty_slot_traversal(self):
        data = image()
        data[0x478:0x478 + 9] = bytes.fromhex("840400060500040400")
        driver, config, transport = driver_for(data)
        self.assertEqual(config.macros[0].events,
                         [MacroEvent("key", 4, True, 50), MacroEvent("key", 4, False)])
        requests = [raw for op, raw in transport.sent if op == "feature" and raw[1] == 0xF2]
        macro_requests = [raw for raw in requests if int.from_bytes(raw[2:4], "little") >= 0x478]
        self.assertEqual(len(macro_requests), 80)
        self.assertEqual(macro_requests[0], bytes.fromhex("03f2780432000000").ljust(64, b"\0"))
        self.assertEqual(macro_requests[-1], bytes.fromhex("03f2e61332000000").ljust(64, b"\0"))

    def test_unknown_dpi_and_stage_values_are_read_errors(self):
        for offset, value in ((0x45, 0x81), (0x46, 9), (0x42, 255)):
            data = image()
            data[offset] = value
            # 81/range04 decodes past the supported ladder; never estimate16400.
            if offset == 0x45:
                data[0x46] = 4
            with self.subTest(offset=offset), self.assertRaises(DriverError):
                driver_for(data)
        self.assertIsNone(decode_stage(0x81, 4))
        self.assertIsNone(decode_stage(0x16, 9))
        self.assertEqual(decode_stage(0x7C, 4), 16400)

    def test_flash_speed_remains_unknown(self):
        self.assertEqual(HoltekDriver._decode_light(bytes.fromhex("01020304050103")).mode,
                         "custom")


class RecordTests(unittest.TestCase):
    def test_vendor_action_vectors(self):
        # hid.exe0x47d470 table and0x412f10 encoder; static, not traces.
        vectors = [(act.make("disabled"), "00000000"),
                   (act.make("mouse", button="back"), "84000000"),
                   (act.make("key", usage=4, mods=3), "8f030400"),
                   (act.make("consumer", usage=0xCD), "8e01cd00"),
                   (act.make("dpi", op="cycle"), "88000000"),
                   (act.make("profile", op="down"), "95000000"),
                   (act.make("polling-step", op="up"), "97000000"),
                   (act.make("lighting-cycle"), "9b040000"),
                   (act.make("macro", slot=2, mode="hold"), "91820100"),
                   (act.make("macro", slot=2, mode="toggle"), "9142ffff"),
                   (act.make("fire", count=3, interval_ms=20), "99810302"),
                   (act.make("browser", op="home"), "8e01ff1f"),
                   (act.make("browser", op="back"), "8e01ff20"),
                   (act.make("browser", op="favorites"), "8e01ff25")]
        for action, raw in vectors:
            with self.subTest(raw=raw):
                self.assertEqual(encode_action(action), bytes.fromhex(raw))
                self.assertEqual(decode_record(bytes.fromhex(raw)), action)
        for raw in ("92030100", "8e01ff26", "8e01ff3a", "81010000", "010203", ""):
            self.assertIsNone(decode_record(bytes.fromhex(raw)))

    def test_windows_reset_defaults_are_separate_from_read_defaults(self):
        self.assertEqual([SPEC.button(f"side-{n}").default["usage"] for n in range(1, 13)],
                         [*range(0x1E, 0x28), 0x57, 0x56])
        self.assertEqual(SPEC.button("fire").default, {"kind": "default"})
        driver, _, _ = driver_for()
        with self.assertRaises(NotSupported):
            driver.factory_config()

    def test_button_writer_rejects_unproven_hardware_slot_and_opaque_replay(self):
        driver, _, _ = driver_for()
        self.assertEqual(driver._button_packets(0, "side-1", act.make("key", usage=4)),
                         [bytes.fromhex("02f39a00040000009000040000000000")])
        for button, action in (("profile", act.make("disabled")), ("fire", {"kind": "default"})):
            with self.subTest(button=button), self.assertRaises(NotSupported):
                driver._button_packets(0, button, action)

    def test_dpi_records_use_vendor_size_and_zero_padding(self):
        driver, config, _ = driver_for()
        old = config.profiles[1].dpi
        new = __import__('copy').deepcopy(old)
        new.stages[2].x, new.active = 2400, 2
        self.assertEqual(driver._dpi_packets(1, old, new), [
            bytes.fromhex("02f30201020000000200000000000000"),
            bytes.fromhex("02f31001050000000136000000000000")])
        self.assertEqual(encode_stage(16400), (0x7C, 4))
        new.stages[2].enabled = False
        with self.assertRaisesRegex(DriverError, "current DPI stage"):
            driver._dpi_packets(1, old, new)

    def test_mode_switch_reencodes_breathing_speed(self):
        driver, _, _ = driver_for()
        driver.led_records[0] = bytes.fromhex("01020301000103")  # steady; byte00 has no speed
        result = driver._led_packets(0, ZoneState("breathing", (1, 2, 3), 100, 100))
        self.assertEqual(result, [bytes.fromhex("02f34904060000000102030202010000"),
                                  bytes.fromhex("02f34f04010000000300000000000000")])
        with self.assertRaisesRegex(NotSupported, "FlashState"):
            driver._led_packets(0, ZoneState("flash", speed=100))

    def test_isolated_profile_builder_matches_both_native_fixtures(self):
        for commit in (False, True):
            name = "active-profile-3" + ("-commit" if commit else "")
            fixture = json.loads((ROOT / f"tests/fixtures/holtek/{name}.json").read_text())
            self.assertEqual(active_profile_reports(3, commit),
                             [bytes.fromhex(r["data"]) for r in fixture["reports"]])


class MacroTests(unittest.TestCase):
    def test_slot_payload_and_delay_rounding_are_static_vendor_records(self):
        macro = Macro("", [MacroEvent("key", 4, True, 50), MacroEvent("key", 4, False)])
        payload = encode_macro(macro)
        self.assertEqual(payload, bytes.fromhex("840400060500040400").ljust(200, b"\0"))
        self.assertEqual(decode_macro(payload), macro)
        self.assertEqual(encode_macro(Macro("", [MacroEvent("key", 4, True, 9)]))[:6],
                         bytes.fromhex("840400000000"))
        self.assertEqual(encode_macro(Macro("", [MacroEvent("delay", delay_ms=65535)]))[:3],
                         bytes.fromhex("069919"))
        with self.assertRaises(NotSupported):
            encode_macro(Macro("", [MacroEvent("delay", delay_ms=70000)]))
        with self.assertRaisesRegex(DriverError, "delays included"):
            encode_macro(Macro("", [MacroEvent("key", 4, True, 50) for _ in range(32)]))


class AvailabilityTests(unittest.TestCase):
    def test_profile_switch_is_the_exact_standalone_vendor_wrapper(self):
        driver, config, transport = driver_for(spec=DEVICE_SPEC)
        new = config.copy()
        new.active_profile = 3
        transport.sent.clear()
        driver.write(config, new)
        self.assertTrue(driver.gate.allowed(DEVICE_SPEC))
        self.assertEqual(transport.sent, [("feature", bytes.fromhex(raw).ljust(16, b"\0"))
                                         for raw in ("02f32c00020000000300", "02f10201")])

    def test_vendor_polling_wrapper_preserves_all_five_profiles(self):
        driver, config, _ = driver_for()
        config.profiles[4].polling = 125
        driver.polling_codes[4] = 8
        new = config.copy()
        new.profiles[0].polling = 1000
        self.assertEqual([s.data for s in driver.plan(config, new)], [
            bytes.fromhex("02f33200060000000100010008000000"),
            bytes.fromhex("02f33800040000000400080000000000"),
            bytes.fromhex("02f10208").ljust(16, b"\0")])

    def test_dpi_and_lighting_wrappers_write_all_profiles_with_correct_commits(self):
        driver, config, _ = driver_for()
        new = config.copy()
        new.profiles[0].dpi.stages[1].x = 2400
        reports = [s.data for s in driver.plan(config, new)]
        self.assertEqual(len(reports), 6)
        self.assertEqual(reports[0], bytes.fromhex("02f34a00050000000136000000000000"))
        self.assertEqual(reports[-1], bytes.fromhex("02f10202").ljust(16, b"\0"))
        new = config.copy()
        new.profiles[0].lighting["logo"].color = (1, 2, 3)
        reports = [s.data for s in driver.plan(config, new)]
        self.assertEqual(len(reports), 12)
        self.assertEqual(reports[0], bytes.fromhex("02f34604020000000000000000000000"))
        self.assertEqual(reports[1], bytes.fromhex("02f34904060000000102030205010000"))
        self.assertEqual(reports[-1], bytes.fromhex("02f10204").ljust(16, b"\0"))

    def test_current_stage_and_wheel_wrappers_match_vendor_shapes(self):
        driver, config, _ = driver_for()
        new = config.copy()
        new.profiles[0].dpi.active = 2
        reports = [s.data for s in driver.plan(config, new)]
        self.assertEqual(len(reports), 7)
        self.assertEqual(reports[0], bytes.fromhex("02f34200020000000200000000000000"))
        self.assertEqual(reports[-2:], [bytes.fromhex(raw).ljust(16, b"\0")
                                        for raw in ("02f10202", "02f10210")])
        new = config.copy()
        new.profiles[2].settings["wheel-scroll-lines"] = 5
        self.assertEqual([s.data for s in driver.plan(config, new)], [
            bytes.fromhex("03f320000a00000001000100050001000100").ljust(64, b"\0")])
        self.assertIn("buttons", parity.gaps(DEVICE_SPEC))
        self.assertNotIn("dpi", parity.gaps(DEVICE_SPEC))
        self.assertNotIn("setting:wheel-scroll-lines", parity.gaps(DEVICE_SPEC))

    def test_unresolved_operations_are_narrow_and_refused_before_io(self):
        driver, config, transport = driver_for(spec=DEVICE_SPEC)
        transport.sent.clear()
        new = config.copy()
        new.profiles[0].buttons["left"] = act.make("disabled")
        with self.assertRaisesRegex(NotSupported, "button Apply"):
            driver.write(config, new)
        with self.assertRaises(NotSupported):
            driver.restore({})
        self.assertEqual(transport.sent, [])
        self.assertIn("host-mail", parity.gaps(DEVICE_SPEC))
        self.assertIn("microphone-mute", parity.gaps(DEVICE_SPEC))


if __name__ == "__main__":
    unittest.main()
