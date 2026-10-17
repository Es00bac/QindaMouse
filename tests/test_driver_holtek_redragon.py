"""Offline checks of the Holtek (Redragon RDCfg) driver against an emulated mouse.

Expected bytes are RDCfg.exe 1.0.58's own reports: its builders (button
record 0x45d280, DPI 0x4587c0, lighting 0x457a20, polling 0x458350, current
stage 0x458670, active profile 0x459160, commits 0x459c90, session 0x4578d0)
were run in an x86 interpreter over the disassembly with the M908 Impact's
DefaultProfile.prof loaded, and the reports they passed to
hid_send_feature_report were recorded (docs/protocols/holtek-redragon.md).
The emulated mouse starts from the M908 factory records those builders write.
"""
from __future__ import annotations

import json
import unittest

from qindamouse import actions as act
from qindamouse import registry
from qindamouse.driver import HidNode, NotSupported, WriteBlocked, WriteGate
from qindamouse.drivers.holtek_redragon import HoltekRedragonDriver
from qindamouse.model import DpiConfig, DpiStage, ZoneState
from qindamouse.transport import RecordingTransport

SPEC = registry.spec("redragon-m908-impact")
OPTED_IN = WriteGate({SPEC.id})
BASES = (0x40, 0x100, 0x1B0, 0x260, 0x310)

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
SESSION = ["02f50000000000000000000000000000", "02f50100000000000000000000000000"]
COMMIT_ALL = ["02f10204000000000000000000000000", "02f10201000000000000000000000000",
              "02f10202000000000000000000000000", "02f10208000000000000000000000000",
              "02f10210000000000000000000000000"]


def b(hexes):
    return [bytes.fromhex(h) for h in hexes]


class RedragonMouse:
    """Interface 2 of an RDCfg mouse: F2 reads answered by get-feature 02, F3 writes."""

    def __init__(self, memory: bytes):
        self.mem = bytearray(memory)
        self.reply = b""
        self.commits: list[int] = []
        self.sessions: list[int] = []

    def __call__(self, op, arg, length):
        if op == "get-feature":
            return self.reply.ljust(length, b"\x00")
        if op != "feature":
            return b""
        assert arg[0] == 0x02 and len(arg) == 16, arg.hex()
        address, count = arg[2] | arg[3] << 8, arg[4]
        if arg[1] == 0xF2:
            self.reply = bytes(arg[:8]) + bytes(self.mem[address:address + count])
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
    memory = bytearray(0x1000)
    for base in BASES:
        for at, record in FACTORY_BUTTONS.items():
            memory[base - 0x40 + at:base - 0x40 + at + 4] = bytes.fromhex(record)
        apply(memory, [bytes((*r[:2], (r[2] + base - 0x40) & 0xFF, (r[2] + base - 0x40) >> 8,
                              *r[4:])) for r in b(FACTORY_DPI)])
    apply(memory, b(FACTORY_LED) + b(FACTORY_POLLING))
    return memory


def driver_for(spec=SPEC, memory=None, gate=None):
    mouse = RedragonMouse(factory() if memory is None else memory)
    transport = RecordingTransport(mouse)
    driver = HoltekRedragonDriver(spec, transport, gate or WriteGate({spec.id}))
    driver.open()
    return driver, driver.read(), mouse, transport


def features(steps):
    return [s.data for s in steps if s.op == "feature"]


def factory_buttons(spec=SPEC):
    return {x.id: act.normalize(x.default) for x in spec.buttons}


class ReadTests(unittest.TestCase):
    def test_reads_the_factory_profiles(self):
        driver, config, mouse, transport = driver_for()
        self.assertEqual(len(config.profiles), 5)
        self.assertEqual(config.active_profile, 0)
        self.assertEqual(mouse.sessions, [0, 1])          # RDCfg 0x45f6d0 brackets its reads
        sent = [d for op, d in transport.sent if op == "feature"]
        self.assertEqual((sent[0], sent[-1]), tuple(b(SESSION)))
        for profile in config.profiles:
            self.assertEqual(profile.buttons, factory_buttons())
            self.assertEqual(profile.dpi, DpiConfig(
                [DpiStage(500), DpiStage(1000), DpiStage(2000), DpiStage(3000),
                 DpiStage(6200)], 0))
            self.assertEqual(profile.polling, 500)
            self.assertEqual(profile.lighting["logo"], ZoneState("wave", (255, 0, 0), 67, 62))
        # the fire key's factory record is kept: it has no exact vocabulary action
        self.assertEqual(driver.unknown[(2, "fire")], bytes.fromhex("99810300"))
        self.assertEqual(driver.status(), {"active_profile": 0, "dpi_stage": 0})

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
                memory = bytearray(0x1000)
                apply(memory, b(reports))
                driver, config, _, _ = driver_for(spec, memory)
                self.assertEqual([s.x for s in config.profiles[0].dpi.stages], values)
                # and the plan for those values reproduces RDCfg's records
                fresh, old, _, _ = driver_for(spec, bytearray(0x1000))
                new = old.copy()
                new.profiles[0].dpi = DpiConfig([DpiStage(v) for v in values], 0)
                sent = features(fresh.plan(old, new))
                self.assertEqual([r for r in sent if r[1] == 0xF3 and r[4] == 5], b(reports))


class PlanTests(unittest.TestCase):
    """Each plan's records equal what RDCfg's builders send for the same edit."""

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
        new.profiles[0].dpi = DpiConfig([DpiStage(6300), DpiStage(12500)], 0)
        records = [r for r in features(driver.plan(old, new)) if r[1] == 0xF3]
        self.assertEqual(records[0][8:13], bytes((1, 0x8C, 0, 0x8C, 0)))   # 6200
        self.assertEqual(records[1][8:13], bytes((1, 0x8C, 1, 0x8C, 1)))   # 12400 (top)

    def test_polling(self):
        driver, old, _, _ = driver_for()
        new = old.copy()
        new.profiles[1].polling = 1000
        sent = features(driver.plan(old, new))
        self.assertEqual(sent[1:3], b(["02f33200060000000200010002000000",
                                       "02f33800040000000200020000000000"]))

    def test_lighting(self):
        cases = ((ZoneState("breathing", (0x12, 0x34, 0x56), 100, 100),
                  "02f36104070000001234560101040300"),
                 (ZoneState("steady", (0xFF, 0x80, 0x00), 33, 50),
                  "02f3610407000000ff80000100020100"))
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
        """Type-2 models (M719 Invader) use RDCfg's other mode table."""
        spec = registry.spec("redragon-m719-invader")
        driver, old, _, _ = driver_for(spec)
        new = old.copy()
        new.profiles[0].lighting["logo"] = ZoneState("cycle", (0, 0xFF, 0x40), 67, 38)
        sent = features(driver.plan(old, new))
        self.assertEqual(sent[2], bytes.fromhex("02f349040700000000ff400306010200"))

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
        for action in (act.make("macro", slot=0), act.make("key", usage=4, mods=act.MOD_RCTRL),
                       act.make("consumer", usage=0x223), act.make("fire", interval_ms=35)):
            with self.subTest(action=action):
                new = old.copy()
                new.profiles[0].buttons["side-1"] = action
                with self.assertRaises(NotSupported):
                    driver.plan(old, new)


class RecordTests(unittest.TestCase):
    def test_unknown_records_round_trip_unchanged(self):
        memory = factory()
        macro = bytes.fromhex("91000100")                    # RDCfg macro record, not decoded
        go_without_trace = bytes.fromhex("10203006040002")   # type 3 mode 6
        at = 0x40 + 0x42 + 4 * 10                           # profile 0, side-5
        memory[at:at + 4] = macro
        memory[0x448 + 1:0x448 + 8] = go_without_trace
        driver, config, mouse, _ = driver_for(memory=memory)
        self.assertEqual(config.profiles[0].buttons["side-5"], {"kind": "default"})
        self.assertEqual(config.profiles[0].lighting["logo"].mode, "custom")
        new = config.copy()
        new.profiles[0].buttons["side-6"] = act.make("key", usage=0x2C)
        new.profiles[1].lighting["logo"] = ZoneState("off", (0, 0, 0), 100, 50)
        driver.write(config, new)
        self.assertEqual(mouse.mem[at:at + 4], macro)
        self.assertEqual(mouse.mem[0x449:0x450], go_without_trace)

        claimed = new.copy()                  # a default over the unknown record: put it back
        claimed.profiles[0].buttons["side-5"] = act.make("disabled")
        self.assertIn(bytes((2, 0xF3, at & 0xFF, at >> 8, 4, 0, 0, 0, *macro)).ljust(16, b"\0"),
                      features(driver.plan(claimed, new)))
        fire = new.copy()                     # the fire key's default is its factory record
        fire.profiles[0].buttons["fire"] = act.make("disabled")
        self.assertIn(bytes.fromhex("02f38e00040000009981030000000000"),
                      features(driver.plan(fire, new)))


class GateTests(unittest.TestCase):
    def test_writes_wait_for_the_experimental_opt_in(self):
        driver, config, mouse, transport = driver_for(gate=WriteGate())
        before = bytes(mouse.mem)
        new = config.copy()
        new.profiles[0].buttons["side-1"] = act.make("disabled")
        transport.sent.clear()
        with self.assertRaises(WriteBlocked):
            driver.write(config, new)
        with self.assertRaises(WriteBlocked):
            driver.restore({"family": driver.family, "start": 0, "data": before[:0x478].hex()})
        self.assertEqual(transport.sent, [])
        self.assertEqual(bytes(mouse.mem), before)
        driver.gate.experimental.add(SPEC.id)
        driver.write(config, new)
        self.assertEqual(driver.read().profiles[0].buttons["side-1"], act.make("disabled"))


class BackupTests(unittest.TestCase):
    def test_backup_restore_round_trip(self):
        driver, config, mouse, _ = driver_for()
        original = bytes(mouse.mem)
        backup = json.loads(json.dumps(driver.backup()))
        self.assertEqual(bytes.fromhex(backup["data"]), original[:0x478])
        new = config.copy()
        new.profiles[2].buttons["side-7"] = act.make("mouse", button="back")
        new.profiles[0].dpi = DpiConfig([DpiStage(1600), DpiStage(3200)], 1)
        new.profiles[4].lighting["logo"] = ZoneState("steady", (1, 2, 3), 100, 50)
        new.profiles[3].polling = 125
        new.active_profile = 4
        driver.write(config, new)
        self.assertNotEqual(bytes(mouse.mem), original)
        mouse.commits.clear()
        driver.restore(backup)
        self.assertEqual(bytes(mouse.mem), original)
        self.assertEqual(mouse.commits, [0x04, 0x01, 0x02, 0x08, 0x10])
        self.assertEqual(driver.read(), config)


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


if __name__ == "__main__":
    unittest.main()
