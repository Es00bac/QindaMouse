"""Offline checks of the Holtek (Redragon RDCfg) driver against an emulated mouse.

Fixtures record only the builders named by each case in
rdcfg-vectors.json and the separate native Ghidra fixtures. Other literal
vectors are static transcription checks. The responder deliberately models
only the exact field read shapes established by RDCfg disassembly. Literal
request/reply vectors check the mixed report IDs and sizes independently.
Registered specs use the same source-backed field reader without a hardware gate.
"""
from __future__ import annotations

import dataclasses
import json
import unittest
from pathlib import Path

from qindamouse import actions as act
from qindamouse import registry
from qindamouse.driver import HidNode, NotSupported, DriverError, WriteBlocked, WriteGate
from qindamouse.drivers import holtek_redragon as hr
from qindamouse.drivers.holtek_redragon import HoltekRedragonDriver
from qindamouse.model import DpiConfig, DpiStage, Macro, MacroEvent, ZoneState, default_config
from qindamouse.transport import RecordingTransport

SPEC = registry.spec("redragon-m908-impact")
REFERENCE = json.loads((Path(__file__).parent / "fixtures/holtek-redragon/rdcfg-vectors.json")
                       .read_text())["vectors"]
BASES = (0x40, 0x100, 0x1B0, 0x260, 0x310)
MEMORY = 0x1500                        # configuration area and 20 macro slots

# RDCfg's M908 factory records, profile 0 (button address -> record).
FACTORY_BUTTONS = {
    0x82: "81000000", 0x86: "82000000", 0x8A: "83000000", 0x8E: "99810300",
    0x92: "8a000000", 0x96: "89000000", 0x9A: "90001e00", 0x9E: "90001f00",
    0xA2: "90002000", 0xA6: "90002100", 0xAA: "90002200", 0xAE: "90002300",
    0xB2: "90002400", 0xB6: "90002500", 0xBA: "90002600", 0xBE: "90002700",
    0xC2: "90005700", 0xC6: "90005600", 0xDA: "8b000000", 0xDE: "8c000000"}
FACTORY_DPI = ["02f3440005000000010b000b00000000", "02f34a00050000000116001600000000",
               "02f3500005000000012d002d00000000", "02f35600050000000143004300000000",
               "02f35c0005000000018c008c00000000"]
FACTORY_LED = ["02f34604020000000000000000000000"] + [
    f"02f3{0x49 + 8 * p:02x}0407000000ff00000204000200" for p in range(5)]
FACTORY_POLLING = ["02f33200060000000200020002000000", "02f33800040000000200020000000000"]
# 0x458580 with scrollspeed=1 in every profile (DefaultProfile.prof)
FACTORY_SCROLL = "03f320000a0000000100010001000100010000"
SESSION = ["02f50000000000000000000000000000", "02f50100000000000000000000000000"]
COMMIT_ALL = ["02f10204000000000000000000000000", "02f10201000000000000000000000000",
              "02f10202000000000000000000000000", "02f10208000000000000000000000000",
              "02f10210000000000000000000000000"]

# The 2928's (lighting type 4) factory records, 0x457a20 with its DefaultProfile.prof.
FACTORY_2928_LED = ["02f34604020000000100000000000000", "02f348040800000081ff000002080103",
                    "02f350040800000081ff000003050003", "02f358040800000081ff000001050103",
                    "02f360040800000081ff000004080103", "02f36804080000008000000000000000"]
FACTORY_2928_BUTTONS = {0: "81000000", 1: "82000000", 2: "83000000", 3: "85000000",
                        4: "84000000", 5: "88000000", 10: "8b000000", 11: "8c000000"}


def b(hexes):
    return [bytes.fromhex(h) for h in hexes]


class RedragonMouse:
    """Interface 2 of an RDCfg mouse: F2 reads answered by get-feature 02, F3 writes
    in reports 02 (16 bytes), 03 (64) and 04 (1024)."""

    LENGTHS = {0x02: 16, 0x03: 64, 0x04: 1024}

    def __init__(self, memory: bytes):
        self.mem = bytearray(memory)
        self.reply = b""
        self.commits: list[int] = []
        self.sessions: list[int] = []
        self.reports: list[bytes] = []

    def __call__(self, op, arg, length):
        if op == "get-feature":
            assert self.reply and arg == self.reply[0], (arg, self.reply[:8].hex())
            assert length == (64 if arg == 3 else 16), length
            return self.reply.ljust(length, b"\x00")
        if op != "feature":
            return b""
        expected_len = 16 if arg[1] == 0xF2 else self.LENGTHS.get(arg[0])
        assert len(arg) == expected_len, arg[:8].hex()
        self.reports.append(bytes(arg))
        address, count = arg[2] | arg[3] << 8, arg[4]
        if arg[1] == 0xF2:
            short = (address == 0x2c and count == 1 or address == 0x32 and count == 5 or
                     address in [0x449 + 8 * p for p in range(5)] and count == 7)
            dpi = address in [base + 2 for base in BASES] and count == 0x20
            button = count == 4 and any(address == base + 0x42 + 4 * r
                                        for base in BASES for r in range(26))
            assert (short or button) and arg[0] == 2 or dpi and arg[0] == 3, arg.hex()
            reply_id = 3 if dpi or button else 2
            self.reply = bytes((reply_id, *arg[1:8])) + bytes(self.mem[address:address + count])
        elif arg[1] == 0xF3:
            self.mem[address:address + count] = arg[8:8 + count]
        elif arg[1] == 0xF1:
            self.commits.append(arg[3])
        elif arg[1] == 0xF5:
            self.sessions.append(arg[2])
        return b""


def apply(memory: bytearray, reports) -> None:
    for r in reports:
        if r[1] == 0xF3:
            address = r[2] | r[3] << 8
            memory[address:address + r[4]] = r[8:8 + r[4]]


def factory() -> bytearray:
    memory = bytearray(MEMORY)
    for base in BASES:
        for at, record in FACTORY_BUTTONS.items():
            memory[base - 0x40 + at:base - 0x40 + at + 4] = bytes.fromhex(record)
        apply(memory, [bytes((*r[:2], (r[2] + base - 0x40) & 0xFF, (r[2] + base - 0x40) >> 8,
                              *r[4:])) for r in b(FACTORY_DPI)])
    apply(memory, b(FACTORY_LED) + b(FACTORY_POLLING) + b([FACTORY_SCROLL]))
    return memory


def factory_2928() -> bytearray:
    memory = bytearray(MEMORY)
    for base in BASES:
        for r, record in FACTORY_2928_BUTTONS.items():
            memory[base + 0x42 + 4 * r:base + 0x46 + 4 * r] = bytes.fromhex(record)
        apply(memory, [bytes((*r[:2], (r[2] + base - 0x40) & 0xFF, (r[2] + base - 0x40) >> 8,
                              *r[4:])) for r in b(FACTORY_DPI)])
    apply(memory, b(FACTORY_2928_LED) + b(FACTORY_POLLING) + b([FACTORY_SCROLL]))
    return memory


def driver_for(spec=SPEC, memory=None, gate=None):
    # A strict field responder; expected request shapes come from bounded asm,
    # with no generic memory/macro/scroll/type4-selector read path.
    spec = dataclasses.replace(spec, driver={k: v for k, v in spec.driver.items()
                                          if k not in ("read_verification", "write_verification")})
    mouse = RedragonMouse(factory() if memory is None else memory)
    transport = RecordingTransport(mouse)
    driver = HoltekRedragonDriver(spec, transport, gate or WriteGate({spec.id}))
    driver.open()
    return driver, driver.read(), mouse, transport


def features(steps):
    return [s.data for s in steps if s.op == "feature"]


def factory_buttons(spec=SPEC):
    return {x.id: act.normalize(x.default) for x in spec.buttons}


def record_of(report_hex: str) -> bytes:
    """Bytes 8-11 of a button report traced from 0x45d280 (the record)."""
    return bytes.fromhex(report_hex)[8:12]


class ReadTests(unittest.TestCase):
    def test_additional_source_builder_captures(self):
        self.assertEqual(REFERENCE["controls"]["session begin"]["reports"], [SESSION[0]])
        self.assertEqual(REFERENCE["controls"]["session end"]["reports"], [SESSION[1]])
        self.assertEqual(REFERENCE["controls"]["commit all"]["reports"], COMMIT_ALL)
        driver, old, _, _ = driver_for()
        new = old.copy()
        new.active_profile = 3
        captured = REFERENCE["controls"]["active profile 4"]["reports"]
        self.assertTrue(set(b(captured)).issubset(features(driver.plan(old, new))))
        for sensor, case in REFERENCE["dpi boundaries"].items():
            spec = next(s for s in registry.load_specs().values()
                        if s.family == "holtek-redragon" and s.driver["rdcfg"] == case["model"])
            driver, old, _, _ = driver_for(spec)
            new = old.copy()
            new.profiles[0].dpi = DpiConfig([DpiStage(v) for v in case["values"]], 0)
            # Record encoding compared against independently captured full reports.
            for stage, expected in zip(new.profiles[0].dpi.stages, b(case["reports"])):
                self.assertEqual(driver._dpi_record(stage), expected[8:13])

    def test_reads_the_factory_profiles(self):
        driver, config, mouse, transport = driver_for()
        self.assertEqual(len(config.profiles), 5)
        self.assertEqual(config.active_profile, 0)
        self.assertEqual(mouse.sessions, [0, 1])          # RDCfg 0x45f6d0 brackets its reads
        sent = [d for op, d in transport.sent if op == "feature"]
        self.assertEqual((sent[0], sent[-1]), tuple(b(SESSION)))
        for index, profile in enumerate(config.profiles):
            self.assertEqual(profile.buttons, factory_buttons())
            self.assertEqual(profile.dpi, DpiConfig(
                [DpiStage(500), DpiStage(1000), DpiStage(2000), DpiStage(3000),
                 DpiStage(6200)], 0))
            self.assertEqual(profile.polling, 500 if index < 3 else None)
            self.assertEqual(profile.lighting["logo"], ZoneState("wave", (255, 0, 0), 67, 62))
            self.assertEqual(profile.settings, {})
        self.assertEqual(config.macros, {})
        # the fire key's factory record is kept: 99 81 03 00 has a 0 ms delay
        self.assertEqual(driver.unknown[(2, "fire")], bytes.fromhex("99810300"))
        self.assertEqual(driver.status(), {"active_profile": 0, "dpi_stage": 0})

    def test_factory_values_match_rdcfg(self):
        """The spec's factory values are what RDCfg's Reset writes (DefaultProfile.prof)."""
        for spec, memory in ((SPEC, factory()),
                             (registry.spec("redragon-2928"), factory_2928())):
            with self.subTest(spec=spec.id):
                driver, config, _, _ = driver_for(spec, memory)
                expected = driver.factory_config()
                for actual, default in zip(config.profiles, expected.profiles):
                    self.assertEqual(actual.buttons, default.buttons)
                    self.assertEqual(actual.dpi, default.dpi)
                self.assertTrue(config.info["partial_read"])
                if driver.led_type == 4:
                    self.assertIsNone(driver.type4_raw)

    def test_sensor_tables_match_rdcfg(self):
        """DPI records RDCfg writes for other sensors decode to RDCfg's DPI labels."""
        cases = {   # spec: (RDCfg 0x4587c0 reports for indices, DPI RDCfg shows for them)
            "redragon-m711-cobra": (["02f34400050000000102000200000000",
                                     "02f34a00050000000173007300000000",
                                     "02f3500005000000013b013b01000000",
                                     "02f35600050000000173017301000000",
                                     "02f35c00050000000108000800000000"],
                                    [100, 5000, 5200, 10000, 400]),
            "redragon-m990-legend": (["02f34400050000000100000000000000",
                                      "02f34a00050000000177007700000000",
                                      "02f3500005000000013c013c01000000",
                                      "02f35600050000000177017701000000",
                                      "02f35c00050000000108000800000000"],
                                     [100, 12000, 12200, 24000, 900]),
            "redragon-m998-rgb": (["02f34400050000000102000200000000",
                                   "02f34a00050000000140014001000000",
                                   "02f350000500000001a180a180000000",
                                   "02f35600050000000140814081000000",
                                   "02f35c0005000000010a000a00000000"],
                                  [100, 16000, 16100, 32000, 500])}
        for spec_id, (reports, values) in cases.items():
            with self.subTest(spec=spec_id):
                spec = registry.spec(spec_id)
                memory = bytearray(MEMORY)
                apply(memory, b(reports))
                driver, config, _, _ = driver_for(spec, memory)
                self.assertEqual([s.x for s in config.profiles[0].dpi.stages], values)
                # and the plan for those values reproduces RDCfg's records
                fresh, old, _, _ = driver_for(spec, bytearray(MEMORY))
                new = old.copy()
                new.profiles[0].dpi = DpiConfig([DpiStage(v) for v in values], 0)
                sent = features(fresh.plan(old, new))
                self.assertEqual([r for r in sent if r[1] == 0xF3 and r[4] == 5], b(reports))

    def test_reads_the_macros_buttons_play(self):
        memory = factory()
        rec = 0x40 + 0x42 + 4 * 6                       # profile 0, side-1
        memory[rec:rec + 4] = bytes.fromhex("91020300")  # macro slot 3, three times
        slot = 0x478 + 200 * 2
        memory[slot:slot + 12] = bytes.fromhex("840400060300040400060500")
        memory[0x478 + 200 * 5:0x478 + 200 * 5 + 3] = bytes.fromhex("770000")   # not played
        driver, config, mouse, transport = driver_for(memory=memory)
        self.assertEqual(config.profiles[0].buttons["side-1"],
                         act.make("macro", slot=2, mode="count", count=3))
        self.assertEqual(config.macros, {})
        self.assertEqual(driver.macro_raw, {})
        reads = [d for op, d in transport.sent if op == "feature" and d[1] == 0xF2]
        self.assertFalse([r for r in reads if r[2] | r[3] << 8 >= 0x478])
        self.assertEqual(bytes(mouse.mem[slot:slot + 12]), bytes.fromhex("840400060300040400060500"))



class MixedFieldReadTests(unittest.TestCase):
    def test_all_registered_models_use_only_their_source_button_record_set(self):
        specs = [spec for spec in registry.load_specs().values() if spec.family == "holtek-redragon"]
        self.assertEqual(len(specs), 35)
        for spec in specs:
            with self.subTest(model=spec.id):
                mouse = RedragonMouse(factory())
                driver = HoltekRedragonDriver(spec, RecordingTransport(mouse), WriteGate())
                config = driver.read()
                self.assertEqual(len(config.profiles), 5)
                expected = {(p, r) for p in range(5) for r in spec.driver["writable_records"]}
                self.assertEqual(set(driver._button_raw), expected)

    def test_literal_requests_and_mixed_get_report_sizes(self):
        driver, config, mouse, transport = driver_for()
        sent = transport.sent
        active = bytes.fromhex("02f22c00010000000000000000000000")
        light = bytes.fromhex("02f24904070000000000000000000000")
        polling = bytes.fromhex("02f23200050000000000000000000000")
        dpi = bytes.fromhex("03f24200200000000000000000000000")
        button = bytes.fromhex("02f28200040000000000000000000000")
        delay = ("delay", (10).to_bytes(4, "little"))
        self.assertEqual(sent[:7], [("feature", b(SESSION)[0]), delay,
                                    ("feature", active), ("get-feature", b"\x02"),
                                    ("feature", light), delay, ("get-feature", b"\x02")])
        for request, reply in ((polling, 2), (dpi, 3), (button, 3)):
            index = sent.index(("feature", request))
            self.assertEqual(sent[index:index + 3],
                             [("feature", request), delay, ("get-feature", bytes((reply,)))])
        # The strict responder asserts get lengths16/64 independently; no macro F2 exists.
        self.assertTrue(config.info["partial_read"])
        self.assertEqual(driver.macro_raw, {})

    def test_status_uses_active_byte_and_complete_dpi_block(self):
        driver, _, mouse, transport = driver_for()
        mouse.mem[0x2c] = 2
        mouse.mem[0x1b2] = 3
        transport.sent.clear()
        self.assertEqual(driver.status(), {"active_profile": 2, "dpi_stage": 3})
        self.assertEqual([data for op, data in transport.sent if op == "feature"], b([
            "02f22c00010000000000000000000000", "03f2b201200000000000000000000000"]))
        mouse.mem[0x1b2] = 255
        with self.assertRaisesRegex(DriverError, "DPI stage"):
            driver.status()

    def test_duplicate_vendor_polling_read_does_not_invent_profiles_four_and_five(self):
        memory = factory()
        memory[0x32:0x3c:2] = bytes((8, 4, 2, 1, 8))
        driver, old, _, transport = driver_for(memory=memory)
        self.assertEqual([p.polling for p in old.profiles], [125, 250, 500, None, None])
        transport.sent.clear()
        new = old.copy()
        new.profiles[0].polling = 1000
        with self.assertRaisesRegex(NotSupported, "all five rates"):
            driver.write(old, new)
        self.assertEqual(transport.sent, [])
        new = old.copy()
        new.profiles[0].settings["scroll-speed"] = 3
        with self.assertRaisesRegex(NotSupported, "all five values"):
            driver.write(old, new)
        self.assertEqual(transport.sent, [])

    def test_failed_read_closes_session_and_unknown_dpi_stays_opaque(self):
        mouse = RedragonMouse(factory())
        def short_dpi(op, arg, length):
            if op == "get-feature" and arg == 3:
                return bytes((3, 0xf2))
            return mouse(op, arg, length)
        driver = HoltekRedragonDriver(SPEC, RecordingTransport(short_dpi))
        with self.assertRaisesRegex(DriverError, "short or wrong-report"):
            driver.read()
        self.assertEqual(mouse.sessions, [0, 1])
        memory = factory()
        memory[0x45:0x47] = bytes.fromhex("ffff")
        driver, config, _, _ = driver_for(memory=memory)
        self.assertIsNone(config.profiles[0].dpi)
        self.assertEqual(driver.read_fields[0x42][3:5], bytes.fromhex("ffff"))

    def test_type_four_read_keeps_effect_headers_and_selector_unknown(self):
        spec = registry.spec("redragon-2928")
        driver, old, _, transport = driver_for(spec, factory_2928())
        self.assertTrue(all(p.lighting["logo"].mode == "custom" for p in old.profiles))
        self.assertIsNone(driver.type4_raw)
        self.assertNotIn(0x446, driver.read_fields)
        self.assertNotIn(0x448, driver.read_fields)
        new = old.copy()
        new.profiles[0].lighting["logo"] = ZoneState("cycle")
        transport.sent.clear()
        with self.assertRaisesRegex(NotSupported, "effect snapshot"):
            driver.write(old, new)
        self.assertEqual(transport.sent, [])


class PlanTests(unittest.TestCase):
    """Each plan's records equal what RDCfg's builders send for the same edit."""

    def test_regenerated_vendor_trace_fixtures(self):
        """Fixtures were regenerated by the strict interpreter, without the driver."""
        driver, old, _, _ = driver_for()
        cases = {"macro count 300, slot 5": act.make("macro", slot=5, mode="count", count=300),
                 "macro hold, slot 2": act.make("macro", slot=2, mode="hold"),
                 "macro toggle, slot 2": act.make("macro", slot=2, mode="toggle"),
                 "fire right x5, 40 ms": act.make("fire", button="right", count=5, interval_ms=40)}
        for name, action in cases.items():
            with self.subTest(case=name):
                new = old.copy()
                new.profile().buttons["side-1"] = action
                if action.get("count", 1) > 255:
                    self.assertEqual(hr.encode_button(action, driver.sniper, driver.led_switch),
                                     bytes.fromhex(REFERENCE["buttons"][name])[8:12])
                    with self.assertRaises(NotSupported):
                        driver.plan(old, new)
                else:
                    self.assertIn(bytes.fromhex(REFERENCE["buttons"][name]),
                                  features(driver.plan(old, new)))
        macro = Macro("", [MacroEvent("key", 4, True, 30), MacroEvent("key", 4, False, 50)])
        new = old.copy()
        new.macros[0] = macro
        self.assertIn(bytes.fromhex(REFERENCE["macros"]["keys with pauses"]["reports"][0][1]),
                      features(driver.plan(old, new)))
        new = old.copy()
        for profile, value in zip(new.profiles, (1, 5, 10, 15, 20)):
            profile.settings["scroll-speed"] = value
        self.assertIn(bytes.fromhex(REFERENCE["scroll 1/5/10/15/20"][0][1]),
                      features(driver.plan(old, new)))

    def test_buttons(self):
        edits = {   # button: (action, RDCfg report: function id / Res1 / times / delay)
            "side-1": (act.make("key", usage=0x04), "02f35a01040000009000040000000000"),
            "side-2": (act.make("key", usage=0x1B, mods=act.MOD_CTRL),
                       "02f35e01040000008f011b0000000000"),
            "side-3": (act.make("consumer", usage=0xE9), "02f36201040000008e01e90000000000"),
            "side-4": (act.make("profile", op="up"), "02f36601040000009400000000000000"),
            "dpi-up": (act.make("profile", op="cycle"), "02f35201040000008d00000000000000"),
            "dpi-down": (act.make("dpi", op="cycle"), "02f35601040000008800000000000000"),
            "middle": (act.make("scroll", dir="up"), "02f34a01040000008b00000000000000"),
            "right": (act.make("disabled"), "02f34601040000000000000000000000"),
            "fire": (act.make("fire", interval_ms=30, count=5),
                     "02f34e01040000009981050300000000")}
        driver, old, mouse, _ = driver_for()
        new = old.copy()
        for button, (action, _) in edits.items():
            new.profiles[1].buttons[button] = action
        steps = driver.plan(old, new)
        sent = features(steps)
        self.assertEqual(sent[0], b(SESSION)[0])
        self.assertEqual(sent[-6:], b(COMMIT_ALL) + b(SESSION)[1:])
        self.assertEqual(sorted(sent[1:-6]), sorted(b(r for _, r in edits.values())))
        driver.execute(steps)
        self.assertEqual(mouse.commits, [0x04, 0x01, 0x02, 0x08, 0x10])
        self.assertEqual(driver.read().profiles[1].buttons,
                         {**factory_buttons(), **{k: a for k, (a, _) in edits.items()}})

    def test_every_rdcfg_binding_type(self):
        """Records against tools/rdcfg_trace.py ``vectors`` (0x45d280, profile 0 slot 6)."""
        cases = [
            (act.make("macro", slot=2, mode="count", count=3), "02f39a00040000009102030000000000"),
            (act.make("macro", slot=2, mode="hold"), "02f39a00040000009182ffff00000000"),
            (act.make("macro", slot=2, mode="toggle"), "02f39a00040000009142ffff00000000"),
            (act.make("macro", slot=5, mode="count", count=300), "02f39a000400000091052c0100000000"),
            (act.make("recoil", slot=1), "02f39a00040000009d01010000000000"),
            (act.make("recoil", slot=4, mode="hold"), "02f39a00040000009d84ffff00000000"),
            (act.make("fire", button="right", count=5, interval_ms=40),
             "02f39a00040000009982050400000000"),
            (act.make("fire", button="middle", count=2, interval_ms=250),
             "02f39a00040000009984021900000000"),
            (act.make("fire", button="key", usage=0x04, count=7, interval_ms=10),
             "02f39a00040000009904070100000000"),              # RDCfg: 15 ms -> 1
            (act.make("lighting-cycle"), "02f39a00040000009b04000000000000"),
            (act.make("polling-up"), "02f39a00040000009700000000000000"),
            (act.make("polling-down"), "02f39a00040000009800000000000000"),
            (act.make("dpi", op="shift", dpi=200), "02f39a00040000009a01040400000000"),
            (act.make("dpi", op="shift", dpi=1100), "02f39a00040000009a01181800000000"),
            (act.make("key", usage=0x1B, mods=act.MOD_CTRL), "02f39a00040000008f011b0000000000"),
            (act.make("key", usage=0x2B, mods=act.MOD_ALT), "02f39a00040000008f042b0000000000"),
            (act.make("key", usage=0x0F, mods=act.MOD_GUI), "02f39a00040000008f080f0000000000"),
            (act.make("consumer", usage=0x18A), "02f39a00040000008e018a0100000000"),
            (act.make("consumer", usage=0x183), "02f39a00040000008e01830100000000"),
            (act.make("consumer", usage=0xCD), "02f39a00040000008e01cd0000000000")]
        cases += [(act.make("browser", op=op), f"02f39a00040000008e01ff{code:02x}00000000")
                  for op, code in (("home", 0x1F), ("back", 0x20), ("forward", 0x21), ("stop", 0x22),
                                   ("refresh", 0x23), ("search", 0x24), ("favorites", 0x25))]
        driver, old, mouse, _ = driver_for()
        for action, rdcfg in cases:
            with self.subTest(action=action):
                record = record_of(rdcfg)
                self.assertEqual(hr.encode_button(action, driver.sniper, driver.led_switch), record)
                self.assertEqual(hr.decode_button(record, driver.sniper, driver.led_switch), action)
                new = old.copy()
                new.profiles[0].buttons["side-1"] = action
                if hr.check_action(driver.spec, action):
                    with self.assertRaises(NotSupported):
                        driver.plan(old, new)
                    self.assertIsNone(driver._decode(record))
                else:
                    self.assertIn(bytes.fromhex("02f39a0004000000") + record + bytes(4),
                                  features(driver.plan(old, new)))
        # the factory fire record (0 ms) and function 0x0d's record have no action
        for raw in ("99810300", "30000000"):
            self.assertIsNone(driver._decode(bytes.fromhex(raw)))
        self.assertEqual(hr.encode_button(act.make("lighting-cycle"), led=0x08),
                         record_of("02f39a00040000009b08000000000000"))       # type 4 (2928)

    def test_sniper_per_sensor(self):
        """0x45d280 with the sniper slider's ends (0x4860b0) for every sensor."""
        traces = {3325: [(100, "9a010202"), (1000, "9a011616")],
                  3327: [(200, "9a010404"), (1100, "9a011818")],
                  3360: [(100, "9a010000"), (1000, "9a010909")],
                  3389: [(100, "9a010202"), (1000, "9a011414")],
                  3399: [(50, "9a010000"), (1000, "9a011313")],
                  3395: [(50, "9a010000"), (1000, "9a011313")]}
        for sensor, cases in traces.items():
            table = hr.sniper_table(sensor)
            for dpi, record in cases:
                with self.subTest(sensor=sensor, dpi=dpi):
                    action = act.make("dpi", op="shift", dpi=dpi)
                    self.assertEqual(hr.encode_button(action, table), bytes.fromhex(record))
                    self.assertEqual(hr.decode_button(bytes.fromhex(record), table), action)
        for spec in registry.load_specs().values():
            if spec.family == "holtek-redragon":
                self.assertEqual(spec.limit("dpi", "dpi")["choices"],
                                 sorted(hr.sniper_table(spec.driver["sensor"])))

    def test_macro_slots(self):
        """Report 04 against 0x45a9f0 traces (tools/rdcfg_trace.py ``vectors``)."""
        def key(usage, down=True, ms=0):
            return MacroEvent("key", usage, down, ms)
        cases = [   # slot, events, RDCfg report bytes 0-7, data (zero padded to 200)
            (0, [key(4, True, 30), key(4, False, 50)], "04f37804c8000000",
             "840400060300040400060500"),
            (1, [key(4), key(4, False)], "04f34005c8000000", "840400040400060100"),
            (2, [key(4), key(4, False), MacroEvent("mouse", 1, True), MacroEvent("mouse", 1, False),
                 MacroEvent("move", 0, True, 0, -5, 3)], "04f30806c8000000",
             "84040004040081010001010006010002fb03060100"),
            (3, [key(5), key(5, False), key(6), key(6, False)], "04f3d006c8000000",
             "840500040500840600040600060100060100"),
            (19, [key(5 + i // 2, i % 2 == 0) for i in range(9)], "04f35013c8000000",
             "840500040500840600040600060100840700040700840800040800060100840900060100"),
            (4, [key(0x2C, True, 3000), key(0x2C, False)], "04f39807c8000000",
             "842c00062c01042c00")]
        for slot, events, head, data in cases:
            with self.subTest(slot=slot):
                driver, old, mouse, _ = driver_for()
                new = old.copy()
                new.macros[slot] = Macro("", events)
                steps = driver.plan(old, new)
                sent = features(steps)
                report = (bytes.fromhex(head) + bytes.fromhex(data).ljust(200, b"\0")) \
                    .ljust(1024, b"\0")
                self.assertEqual(sent, b(SESSION[:1]) + [report] + b(SESSION[1:]))
                driver.execute(steps)
                raw = bytes(mouse.mem[0x478 + 200 * slot:0x478 + 200 * (slot + 1)])
                self.assertEqual(hr.encode_macro(hr.decode_macro(raw)), raw)

    def test_macro_limits(self):
        driver, old, _, _ = driver_for()
        long = Macro("", [MacroEvent("key", 4, i % 2 == 0, 10) for i in range(32)])
        for macro, error in ((long, DriverError),
                             (Macro("", [MacroEvent("consumer", 0xE9)]), NotSupported)):
            with self.subTest(macro=macro):
                new = old.copy()
                new.macros[0] = macro
                with self.assertRaises(error):
                    driver.plan(old.copy() if macro else _with_macro(old), new)
        seven = registry.spec("redragon-m719-invader")
        self.assertEqual(seven.macros.slots, 7)
        self.assertEqual(SPEC.macros.slots, 20)

    def test_native_pcode_scroll_and_macro_clear(self):
        root = Path(__file__).parent / "fixtures/holtek-redragon"
        scroll = json.loads((root / "scroll-1-5-10-15-20.json").read_text())
        clear = json.loads((root / "macro-clear-slot-2.json").read_text())
        driver, old, mouse, _ = driver_for()
        new = old.copy()
        for profile, value in zip(new.profiles, (1, 5, 10, 15, 20)):
            profile.settings["scroll-speed"] = value
        self.assertIn(bytes.fromhex(scroll["reports"][0]["data"]), features(driver.plan(old, new)))
        old.macros[2] = Macro("", [MacroEvent("key", 4)])
        new = old.copy()
        del new.macros[2]
        self.assertIn(bytes.fromhex(clear["reports"][0]["data"]), features(driver.plan(old, new)))

    def test_dpi_and_current_stage(self):
        driver, old, mouse, _ = driver_for()
        new = old.copy()
        # RDCfg indices 4, 9, 49, 29/40, 61 (stage 5 unused); current stage 4
        new.profiles[1].dpi = DpiConfig([DpiStage(500), DpiStage(1000), DpiStage(5000),
                                         DpiStage(3000, 4100), DpiStage(6200, enabled=False)],
                                        3)
        sent = features(driver.plan(old, new))
        rdcfg_dpi = b(["02f3040105000000010b000b00000000", "02f30a01050000000116001600000000",
                       "02f31001050000000171007100000000", "02f31601050000000143005c00000000",
                       "02f31c0105000000008c008c00000000"])
        rdcfg_stage = b(["02f30201010000000300000000000000", "02f10202000000000000000000000000",
                         "02f10210000000000000000000000000"])
        self.assertEqual(sent[1:4], rdcfg_stage)               # 0x458670: stage + 02, 10
        self.assertEqual(sent[4:7], rdcfg_dpi[2:])            # only the changed stages
        driver.execute(driver.plan(old, new))
        self.assertEqual(driver.read().profiles[1].dpi, new.profiles[1].dpi)

    def test_snaps_to_the_sensor_table(self):
        driver, old, _, _ = driver_for()
        new = old.copy()
        new.profiles[0].dpi = DpiConfig([DpiStage(6300), DpiStage(12500), *old.profiles[0].dpi.stages[2:]], 0)
        records = [r for r in features(driver.plan(old, new)) if r[1] == 0xF3]
        self.assertEqual(records[0][8:13], bytes((1, 0x8C, 0, 0x8C, 0)))   # 6200
        self.assertEqual(records[1][8:13], bytes((1, 0x8C, 1, 0x8C, 1)))   # 12400 (top)

    def test_polling(self):
        driver, old, _, _ = driver_for()
        new = old.copy()
        new.profiles[1].polling = 1000
        new.profiles[3].polling = new.profiles[4].polling = 500  # explicit host input
        sent = features(driver.plan(old, new))
        self.assertEqual(sent[1:3], b(["02f33200060000000200010002000000",
                                       "02f33800040000000200020000000000"]))

    def test_scroll_speed(self):
        """0x458580 with scrollspeed 1/5/10/15/20 in profiles 1-5: one report 03."""
        driver, old, mouse, _ = driver_for()
        new = old.copy()
        for p, v in enumerate((1, 5, 10, 15, 20)):
            new.profiles[p].settings["scroll-speed"] = v
        sent = features(driver.plan(old, new))
        rdcfg = bytes.fromhex("03f320000a000000010005000a000f001400").ljust(64, b"\0")
        self.assertEqual(sent, b(SESSION[:1]) + [rdcfg] + b(COMMIT_ALL) + b(SESSION[1:]))
        driver.write(old, new)
        self.assertEqual(mouse.mem[0x20:0x2a:2], bytes((1, 5, 10, 15, 20)))
        self.assertTrue(all("scroll-speed" not in p.settings for p in driver.read().profiles))

    def test_lift_off_distance(self):
        """0x458e20 on the 2903 3399: [v, 00] at 0x2a, then its own commit 08."""
        spec = registry.spec("redragon-2903-3399")
        memory = bytearray(MEMORY)
        memory[0x2A] = 2                                   # Config.ini LiftHigh=2: 1 mm
        driver, old, mouse, _ = driver_for(spec, memory)
        self.assertEqual(old.settings, {"pointer-speed": 10})  # no established LOD read
        new = old.copy()
        new.settings["lod"] = 1
        sent = features(driver.plan(old, new))
        self.assertEqual(sent[1:3], b(["02f32a00020000000100000000000000",
                                       "02f10208000000000000000000000000"]))
        self.assertEqual([s.id for s in registry.spec("redragon-2903-3395").settings],
                         ["scroll-speed", "pointer-speed", "lod"])
        self.assertNotIn("lod", [s.id for s in SPEC.settings])

    def test_lighting(self):
        cases = ((ZoneState("breathing", (0x12, 0x34, 0x56), 100, 100),
                  "02f36104070000001234560101040300"),
                 (ZoneState("steady", (0xFF, 0x80, 0x00), 33, 50),
                  "02f3610407000000ff80000100020100"),
                 # 0x457a20 traces, effect 4 (go without trace) and 5 (reactive), breath 6
                 (ZoneState("trail", (0x12, 0x34, 0x56), 100, 75),
                  "02f36104070000001234560603000300"),
                 (ZoneState("reactive", (0x12, 0x34, 0x56), 100, 75),
                  "02f36104070000001234560703000300"))
        for state, rdcfg in cases:
            with self.subTest(mode=state.mode):
                driver, old, mouse, _ = driver_for()
                new = old.copy()
                new.profiles[3].lighting["logo"] = state
                sent = features(driver.plan(old, new))
                self.assertEqual(sent[1:3], b([FACTORY_LED[0], rdcfg]))
                driver.execute(driver.plan(old, new))
                self.assertEqual(driver.read().profiles[3].lighting["logo"], state)

    def test_lighting_table_a(self):
        """Types 0 and 2 (Perdition, M719 Invader) use RDCfg's other mode table."""
        cases = (("redragon-m719-invader", ZoneState("cycle", (0, 0xFF, 0x40), 67, 38),
                  "02f349040700000000ff400306010200"),
                 ("redragon-m719-invader", ZoneState("wave", (0x12, 0x34, 0x56), 100, 75),
                  "02f34904070000001234560503010300"),
                 ("redragon-perdition", ZoneState("spectrum-breathing", (0x12, 0x34, 0x56),
                                                  100, 75), "02f34904070000001234560203030300"))
        for spec_id, state, rdcfg in cases:
            with self.subTest(spec=spec_id, mode=state.mode):
                spec = registry.spec(spec_id)
                driver, old, _, _ = driver_for(spec)
                self.assertIn(state.mode, spec.zones[0].modes)
                new = old.copy()
                new.profiles[0].lighting["logo"] = state
                self.assertEqual(features(driver.plan(old, new))[2], bytes.fromhex(rdcfg))

    def test_lighting_type_4(self):
        """The 2928 keeps one effect mask and five effect records (0x457a20 traces)."""
        spec = registry.spec("redragon-2928")
        # RDCfg's records with breathing selected: the other effects keep their values
        memory = factory_2928()
        apply(memory, b(["02f34804080000008100223302070101", "02f35004080000008111223303070001",
                         "02f35804080000008122223301070101", "02f36004080000008166223304070101"]))
        driver, old, mouse, _ = driver_for(spec, memory)
        self.assertEqual(old.profiles[3].lighting["logo"].mode, "custom")
        # Codec-only fixture: supply the exact known host effect snapshot.
        driver.type4_raw = bytes(memory[0x446:0x470])
        for profile in old.profiles:
            profile.lighting["logo"] = driver._decode_type4()
        self.assertEqual(old.profiles[3].lighting["logo"], ZoneState("breathing", (0, 0x22, 0x33),
                                                                     33, 25))
        new = old.copy()
        new.profiles[2].lighting["logo"] = ZoneState("cycle", (0x12, 0x34, 0x56), 100, 75)
        sent = features(driver.plan(old, new))
        rdcfg = b(["02f34604020000000200000000000000", "02f34804080000008100223302070101",
                   "02f35004080000008112345603030003", "02f35804080000008122223301070101",
                   "02f36004080000008166223304070101", "02f36804080000008000000000000000"])
        self.assertEqual(sent[1:7], rdcfg)
        self.assertEqual(driver.warnings(old, new),
                         [f"{spec.name} keeps one lighting setting for all profiles."])
        driver.write(old, new)
        self.assertEqual(driver._decode_type4(), new.profiles[2].lighting["logo"])
        # flash and off: the mask follows RDCfg's (08, 10)
        for state, mask in ((ZoneState("flash", (1, 2, 3), 100, 50), "08"),
                            (ZoneState("off", (0, 0, 0), 100, 50), "10")):
            changed = new.copy()
            changed.profiles[0].lighting["logo"] = state
            self.assertEqual(features(driver.plan(new, changed))[1],
                             bytes.fromhex(f"02f3460402000000{mask}00000000000000"))
        clash = new.copy()
        clash.profiles[0].lighting["logo"] = ZoneState("steady", (1, 2, 3), 100, 50)
        clash.profiles[1].lighting["logo"] = ZoneState("flash", (1, 2, 3), 100, 50)
        with self.assertRaises(DriverError):
            driver.plan(new, clash)

    def test_active_profile(self):
        driver, old, mouse, _ = driver_for()
        new = old.copy()
        new.active_profile = 2
        sent = features(driver.plan(old, new))
        self.assertEqual(sent[1], bytes.fromhex("02f32c00020000000200000000000000"))
        driver.write(old, new)
        self.assertEqual(driver.read().active_profile, 2)

    def test_unsupported_actions_are_refused(self):
        driver, old, _, _ = driver_for()
        for action in (act.make("macro", slot=20), act.make("key", usage=4, mods=act.MOD_RCTRL),
                       act.make("consumer", usage=0x192), act.make("fire", interval_ms=35),
                       act.make("dpi", op="shift", dpi=250), act.make("dpi", op="stage"),
                       act.make("fire", button="key", usage=0x84)):
            with self.subTest(action=action):
                new = old.copy()
                new.profiles[0].buttons["side-1"] = action
                with self.assertRaises(NotSupported):
                    driver.plan(old, new)
        new = old.copy()
        new.profiles[0].buttons["left"] = act.make("recoil", slot=0)   # 0x4756d0
        with self.assertRaises(NotSupported):
            driver.plan(old, new)

    def test_one_left_click_stays(self):
        """RDCfg refuses to take the left click off its last button (0x4756d0)."""
        driver, old, _, _ = driver_for()
        new = old.copy()
        new.profiles[4].buttons["left"] = act.make("key", usage=4)
        with self.assertRaises(DriverError):
            driver.plan(old, new)
        new.profiles[4].buttons["side-1"] = act.make("mouse", button="left")
        self.assertTrue(driver.plan(old, new))


def _with_macro(config):
    with_macro = config.copy()
    with_macro.macros[0] = Macro("", [MacroEvent("key", 4)])
    return with_macro


class RecordTests(unittest.TestCase):
    def test_unknown_records_round_trip_unchanged(self):
        memory = factory()
        unknown = bytes.fromhex("30000000")                 # RDCfg function 0x0d, no menu entry
        trace = bytes.fromhex("10203006040402")              # type 3 mode 6 with flag 4
        at = 0x40 + 0x42 + 4 * 10                           # profile 0, side-5
        memory[at:at + 4] = unknown
        memory[0x448 + 1:0x448 + 8] = trace
        driver, config, mouse, _ = driver_for(memory=memory)
        self.assertEqual(config.profiles[0].buttons["side-5"], {"kind": "default"})
        self.assertEqual(config.profiles[0].lighting["logo"].mode, "custom")
        new = config.copy()
        new.profiles[0].buttons["side-6"] = act.make("key", usage=0x2C)
        new.profiles[1].lighting["logo"] = ZoneState("off", (0, 0, 0), 100, 50)
        driver.write(config, new)
        self.assertEqual(mouse.mem[at:at + 4], unknown)
        self.assertEqual(mouse.mem[0x449:0x450], trace)

        claimed = new.copy()                  # a default over the unknown record: put it back
        claimed.profiles[0].buttons["side-5"] = act.make("disabled")
        self.assertIn(bytes((2, 0xF3, at & 0xFF, at >> 8, 4, 0, 0, 0, *unknown)).ljust(16, b"\0"),
                      features(driver.plan(claimed, new)))
        fire = new.copy()                     # the fire key's default is its factory record
        fire.profiles[0].buttons["fire"] = act.make("disabled")
        self.assertIn(bytes.fromhex("02f38e00040000009981030000000000"),
                      features(driver.plan(fire, new)))

    def test_undecodable_macro_slots_are_left_alone(self):
        memory = factory()
        rec = 0x40 + 0x42 + 4 * 7
        memory[rec:rec + 4] = bytes.fromhex("9d80ffff")       # gun file, slot 1, hold
        memory[0x478:0x478 + 3] = bytes.fromhex("770101")
        driver, config, _, _ = driver_for(memory=memory)
        self.assertEqual(config.profiles[0].buttons["side-2"], act.make("recoil", mode="hold"))
        self.assertEqual(config.macros, {})
        self.assertEqual(driver.macro_raw, {})  # unread slot is not fabricated


class GateTests(unittest.TestCase):
    def test_registered_specs_read_and_write_source_fields_without_hardware_opt_in(self):
        mouse = RedragonMouse(factory())
        transport = RecordingTransport(mouse)
        driver = HoltekRedragonDriver(SPEC, transport, WriteGate())
        old = driver.read()
        self.assertEqual(driver.status(), {"active_profile": 0, "dpi_stage": 0})
        self.assertEqual(driver.backup()["format"], "rdcfg-fields-v1")
        new = old.copy()
        new.profiles[0].buttons["side-1"] = act.make("disabled")
        driver.write(old, new)
        self.assertEqual(driver.read().profiles[0].buttons["side-1"], act.make("disabled"))

    def test_fresh_type4_plan_refuses_unknown_effect_records(self):
        spec = registry.spec("redragon-2928")
        driver = HoltekRedragonDriver(spec, RecordingTransport(), WriteGate({spec.id}))
        old = default_config(spec)
        new = old.copy()
        new.profiles[0].lighting["logo"] = ZoneState("cycle")
        with self.assertRaisesRegex(NotSupported, "complete verified effect snapshot"):
            driver.plan(old, new)
        driver.type4_raw = bytes(42)
        with self.assertRaisesRegex(NotSupported, "complete verified effect snapshot"):
            driver.plan(old, new)

    def test_unknown_single_key_stays_raw_and_cannot_be_configured(self):
        driver, old, _, _ = driver_for()
        self.assertIsNone(driver._decode(bytes.fromhex("9000ff00")))
        new = old.copy()
        new.profiles[0].buttons["side-1"] = act.make("key", usage=0xff)
        with self.assertRaises(NotSupported):
            driver.plan(old, new)

    def test_native_macro_tail_is_conditioned_on_initial_stack(self):
        directory = Path(__file__).parent / "fixtures/holtek-redragon"
        zero = json.loads((directory / "macro-clear-slot-2.json").read_text())
        poison = json.loads((directory / "macro-clear-slot-2-nonzero-stack-tail.json").read_text())
        a, b = (bytes.fromhex(x["reports"][0]["data"]) for x in (zero, poison))
        self.assertEqual(a[:-1], b[:-1])
        self.assertEqual((a[-1], b[-1]), (0, 0xa5))

    def test_delay_truncates_like_vendor_integer_division(self):
        self.assertEqual(hr._delay_steps(15), [bytes.fromhex("060100")])
        with self.assertRaises(DriverError):
            hr._delay_steps(9)

    def test_removed_dpi_records_require_explicit_disabled_stages(self):
        driver, old, _, transport = driver_for()
        new = old.copy()
        new.profiles[0].dpi.stages = new.profiles[0].dpi.stages[:2]
        transport.sent.clear()
        with self.assertRaises(DriverError):
            driver.plan(old, new)
        self.assertEqual(transport.sent, [])

    def test_vendor_setting_companions_are_zero(self):
        driver, old, _, _ = driver_for()
        driver.polling_raw = bytes([2, 0xa5] * 5)
        driver.active_raw = bytes((0, 0xa5))
        new = old.copy()
        new.profiles[0].polling = 1000
        new.profiles[3].polling = new.profiles[4].polling = 500
        new.active_profile = 3
        sent = features(driver.plan(old, new))
        for report in sent:
            at = report[2] | report[3] << 8
            if report[1] == hr.CMD_WRITE and at in (hr.ADDR_POLLING, hr.ADDR_POLLING + 6, hr.ADDR_ACTIVE):
                self.assertEqual(report[9:8 + report[4]:2], bytes(report[4] // 2))

    def test_vendor_derived_writes_do_not_require_hardware_opt_in(self):
        driver, config, mouse, transport = driver_for(gate=WriteGate())
        new = config.copy()
        new.profiles[0].buttons["side-1"] = act.make("disabled")
        new.macros[3] = Macro("", [MacroEvent("key", 4), MacroEvent("key", 4, False)])
        for profile in new.profiles:
            profile.settings["scroll-speed"] = 1  # explicit host settings for complete write
        new.profiles[2].settings["scroll-speed"] = 9
        transport.sent.clear()
        driver.write(config, new)
        self.assertTrue(transport.sent)
        self.assertEqual(driver.read().profiles[0].buttons["side-1"], act.make("disabled"))
        self.assertTrue(transport.sent)


class BackupTests(unittest.TestCase):
    def test_snapshot_records_only_source_fields_and_identifies_missing_ranges(self):
        driver, _, mouse, _ = driver_for()
        image = json.loads(json.dumps(driver.backup()))
        self.assertEqual(image["format"], "rdcfg-fields-v1")
        self.assertTrue(image["partial"])
        self.assertFalse(image["restore_supported"])
        self.assertNotIn("data", image)
        self.assertNotIn("macros", image)
        fields = {int(at, 16): bytes.fromhex(raw) for at, raw in image["fields"].items()}
        self.assertEqual(fields[0x2c], bytes(mouse.mem[0x2c:0x2d]))
        self.assertEqual(fields[0x32], bytes(mouse.mem[0x32:0x37]))
        self.assertEqual(fields[0x42], bytes(mouse.mem[0x42:0x62]))
        self.assertEqual(fields[0x82], bytes.fromhex("81000000"))
        self.assertNotIn(0x20, fields)
        self.assertNotIn(0x38, fields)
        self.assertTrue(all(at < 0x478 for at in fields))

    def test_partial_and_legacy_raw_restore_refuse_before_io(self):
        driver, _, _, transport = driver_for()
        for image in (driver.backup(), {"family": driver.family, "start": 0,
                                       "data": bytes(0x478).hex(), "macros": {"-1": "00"}}):
            transport.sent.clear()
            with self.assertRaisesRegex(NotSupported, "field-specific restore"):
                driver.restore(image)
            self.assertEqual(transport.sent, [])

    def test_unread_macro_and_record_holes_survive_unrelated_field_writes(self):
        spec = registry.spec("redragon-m990-legend")
        driver, old, mouse, _ = driver_for(spec)
        mouse.mem[0x448] = 0xa5
        hole = 0x40 + 0x42 + 4 * 7
        mouse.mem[hole:hole + 4] = bytes.fromhex("deadbeef")
        mouse.mem[0x478:0x478 + 4] = bytes.fromhex("77010203")
        new = old.copy()
        new.active_profile = 3
        driver.write(old, new)
        self.assertEqual(mouse.mem[0x448], 0xa5)
        self.assertEqual(mouse.mem[hole:hole + 4], bytes.fromhex("deadbeef"))
        self.assertEqual(mouse.mem[0x478:0x478 + 4], bytes.fromhex("77010203"))


class R3ReviewFixes(unittest.TestCase):
    """Regressions for the findings of the third Astra review."""

    def test_combo_modifier_usages_fold_into_the_mask(self):
        """RDCfg 0x45d280/0x45d820: a modifier usage becomes a mask bit and the
        ordinary-key byte stays zero; 8f 01 e1 00 is never written."""
        for action in ({"kind": "key", "usage": 0xE1, "mods": act.MOD_CTRL},
                       {"kind": "key", "usage": 0xE0, "mods": act.MOD_SHIFT}):
            action = act.normalize(action)
            self.assertEqual(hr.encode_button(action), bytes.fromhex("8f030000"))
        # a single modifier stays a single-key record, as before
        self.assertEqual(hr.encode_button(act.make("key", usage=0xE0)),
                         bytes.fromhex("9000e000"))
        # ordinary keys with modifiers are unchanged
        self.assertEqual(hr.encode_button(act.make("key", usage=0x1B, mods=act.MOD_CTRL)),
                         bytes.fromhex("8f011b00"))
        # the folded record decodes to an editable action that re-encodes it
        for raw, expected in ((bytes.fromhex("8f030000"), (0xE0, act.MOD_SHIFT)),
                              (bytes.fromhex("8f0f0000"), (0xE0, 0x0E))):
            action = hr.decode_button(raw)
            self.assertEqual((action["usage"], action["mods"]), expected)
            self.assertEqual(hr.encode_button(action), raw)
        # 8f 01 00 00 (Ctrl alone as a combo) does not round-trip: stays raw
        self.assertIsNone(hr.decode_button(bytes.fromhex("8f010000")))

    def test_fire_keyboard_targets_hold_the_conversion_domain(self):
        """The Fire dialog converts through 0x430a70 (0x46655a): only the 104
        outputs of table 0x4b36c0 reach the record."""
        good = act.make("fire", button="key", usage=0x42, count=1, interval_ms=10)
        self.assertEqual(hr.encode_button(good), bytes.fromhex("99420101"))
        for usage in (0x66, 0x00, 0xE8, 0xFF):        # outside the table
            with self.subTest(usage=hex(usage)):
                action = act.make("fire", button="key", usage=usage, count=1, interval_ms=10)
                with self.assertRaises(NotSupported):
                    hr.encode_button(action)
                self.assertIsNone(driver_for()[0]._decode(bytes((0x99, usage, 1, 1))))
        # mouse targets and their collision check are unchanged
        self.assertEqual(hr.encode_button(act.make("fire", button="right", count=5,
                                                   interval_ms=40)),
                         bytes.fromhex("99820504"))
        for usage in hr.FIRE_TARGETS.values():
            action = act.make("fire", button="key", usage=usage, count=1, interval_ms=10)
            with self.assertRaises(NotSupported):
                hr.encode_button(action)

    def test_macro_decode_keeps_unknown_key_steps_raw(self):
        """A slot with a key usage outside the table is not offered as an
        editable macro the encoder would refuse (r3 note)."""
        raw = bytes.fromhex("84ff0006000100") + bytes(193)
        self.assertIsNone(hr.decode_macro(raw))
        driver, _, mouse, _ = driver_for()
        base = BASES[0] + 0x42 + 4 * 6                    # profile 1, side-1 (record 6)
        mouse.mem[base:base + 4] = bytes.fromhex("91020100")   # macro slot 3, once
        mouse.mem[0x478 + 200 * 2:0x478 + 200 * 3] = raw
        config = driver.read()
        self.assertNotIn(2, config.macros)                # stays raw, never rewritten
        self.assertEqual(driver.macro_raw, {})  # source has no slot reader


class ParityFeatureTests(unittest.TestCase):
    """The Windows-parity items closed for this family (protocol document)."""

    def test_browser_bindings_round_trip_through_a_plan(self):
        driver, old, _, _ = driver_for()
        action = act.make("browser", op="back")              # browser back: 8e 01 ff 20
        new = old.copy()
        new.profiles[0].buttons["side-1"] = action
        self.assertIn(bytes.fromhex("02f39a0004000000") + bytes.fromhex("8e01ff20") + bytes(4),
                      features(driver.plan(old, new)))
        self.assertEqual(driver._decode(bytes.fromhex("8e01ff20")), action)
        self.assertIsNone(driver._decode(bytes.fromhex("8e01ff26")))   # mail: host code, not a binding

    def test_pointer_speed_is_a_host_side_setting_without_device_bytes(self):
        driver, old, mouse, transport = driver_for()
        self.assertEqual(old.settings["pointer-speed"], 10)   # DefaultProfile.prof mousespeed
        new = old.copy()
        new.settings["pointer-speed"] = 14
        transport.sent.clear()
        self.assertEqual(driver.plan(old, new), [])           # nothing goes to the mouse
        driver.write(old, new)
        self.assertEqual(transport.sent, [])
        new.settings["pointer-speed"] = 21
        with self.assertRaises(DriverError):
            driver.plan(old, new)

    def test_macro_capacity_matches_the_vendor_editor(self):
        """RDCfg 0x443700: 62 list entries with pauses, 40 without; the specs
        offer the full list capacity and the encoder validates by step count."""
        self.assertEqual(SPEC.macros.max_events, 62)
        paused = hr.encode_macro(Macro("", [MacroEvent("key", 4, i % 2 == 0, 10)
                                            for i in range(31)]))      # 62 steps
        self.assertEqual(len(paused), 200)
        self.assertEqual(paused[:6], bytes.fromhex("840400060100"))
        self.assertEqual(paused[186], 0)
        hr.encode_macro(Macro("", [MacroEvent("key", 4)] * 40))         # 40, unpadded limit
        for macro in (Macro("", [MacroEvent("key", 4, i % 2 == 0, 10) for i in range(32)]),
                      Macro("", [MacroEvent("key", 4)] * 41)):
            with self.subTest(events=len(macro.events)):
                with self.assertRaises(DriverError):
                    hr.encode_macro(macro)


class HostTests(unittest.TestCase):
    def test_browser_functions_run_on_the_host(self):
        """RDCfg 0x485ae0: consumer input [id, ff, 1f..25] -> the host performs it."""
        for code, usage in ((0x1F, 0x223), (0x20, 0x224), (0x25, 0x22A)):
            self.assertEqual(HoltekRedragonDriver.host_action(bytes((0x03, 0xFF, code))),
                             act.make("consumer", usage=usage))
        self.assertEqual(HoltekRedragonDriver.host_action(bytes((0x03, 0xFF, 0x24))),
                         act.make("key", usage=0x09, mods=1))
        self.assertIsNone(HoltekRedragonDriver.host_action(bytes((0x03, 0xE9, 0x00))))
        self.assertIsNone(HoltekRedragonDriver.host_action(bytes((0x03, 0x00, 0x00))))


class MatchTests(unittest.TestCase):
    def test_bcd_device_ranges_pick_the_model(self):
        def node(release):
            return HidNode(b"/dev/hidraw7", 0x04D9, 0xFC30, interface=2, release=release,
                           usages=((0x000C, 1), (0xFFA0, 1)))
        for release, expected in ((0x0105, ["redragon-m711-cobra"]),
                                  (0x0410, ["redragon-m711-cobra-fps"]),
                                  (0x0650, ["redragon-m711-cobra-fps-2"]),
                                  (0x0710, ["redragon-2710-h"]), (0x0900, [])):
            with self.subTest(release=hex(release)):
                self.assertEqual([s.id for s, _ in registry.match([node(release)])], expected)

    def test_holtek_isp_bootloader_is_never_matched(self):
        isp = HidNode(b"/dev/hidraw8", 0x04D9, 0x8022, interface=0)
        self.assertEqual(registry.match([isp]), [])
        self.assertIn((0x04D9, 0x8022), registry.BOOTLOADERS)

    def test_every_model_records_its_remaining_parity_gaps(self):
        """The merged input service covers host macros; all side keys have records."""
        from qindamouse import parity
        for spec in registry.load_specs().values():
            if spec.family == "holtek-redragon":
                with self.subTest(spec=spec.id):
                    gaps = parity.gaps(spec)
                    self.assertTrue(set(spec.driver["write_verification"]["pending"]).issubset(gaps))
                    self.assertNotIn("software-macros", gaps)
                    if "legend" in spec.id:
                        self.assertTrue({f"side-{i}" for i in range(13, 17)}.issubset(
                            {button.id for button in spec.buttons}))


if __name__ == "__main__":
    unittest.main()
