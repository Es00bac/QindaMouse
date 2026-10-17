"""Offline checks of the Holtek (Venus MMO) driver against an emulated mouse.

The memory image combines the captured DEFAULT_BUTTON_MAP with the vendor's
RSProfile1-5.pfd settings. Literal report vectors are derived from hid.exe
1.3.4's report builders, cited per test; they are static evidence, not
emulated-execution traces. The legacy oracle remains for unchanged button
records and polling only. No real HID node is opened.
"""
from __future__ import annotations

import json
import dataclasses
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

import holtek_protocol as hp
import venus_session as vs

from qindamouse import actions as act
from qindamouse import registry
from qindamouse.driver import DriverError, NotSupported, WriteBlocked, WriteGate
from qindamouse.drivers.holtek import HoltekDriver, decode_record, decode_stage, encode_action
from qindamouse.model import DpiConfig, DpiStage, Macro, MacroEvent, ZoneState
from qindamouse.transport import RecordingTransport

ROOT = Path(__file__).resolve().parents[1]
DEVICE_SPEC = registry.spec("utechsmart-venus-mmo")
# Exercise candidate encoders only on an explicit synthetic offline spec.
# The real device's pending proof is tested separately and cannot be opted out.
SPEC = dataclasses.replace(DEVICE_SPEC, driver={k: v for k, v in DEVICE_SPEC.driver.items()
                                               if k != "write_verification"})
OPTED_IN = WriteGate({SPEC.id})
COLOURS = [(0xFF, 0, 0), (0, 0, 0xFF), (0, 0xFF, 0), (0xFF, 0, 0xFF), (0xFF, 0xFF, 0)]
POLLING = (0x02, 0x01, 0x08, 0x04, 0x03)    # 500, 1000, 125, 250 Hz; 03 is no code
BEGIN, END = (bytes.fromhex(h).ljust(16, b"\x00") for h in ("02f500", "02f501"))
ENTER, EXIT, RESET = (bytes.fromhex(h).ljust(16, b"\x00")
                      for h in ("02f10201", "02f10210", "02f10000"))


def feature(hex_bytes: str) -> tuple[str, bytes]:
    return ("feature", bytes.fromhex(hex_bytes).ljust(16, b"\x00"))


def delay(ms: int) -> tuple[str, bytes]:
    return ("delay", ms.to_bytes(4, "little"))


def bracketed(sent: list) -> list:
    """venus_session's write inside hid.exe's F5 bracket: F5 01 goes before the reset."""
    at = sent.index(("feature", RESET))
    return [("feature", BEGIN), delay(100), *sent[:at], ("feature", END), delay(100),
            *sent[at:]]


def record_address(profile: int, button_id: str) -> int:
    return hp.ADDR_BUTTONS_PROFILE[profile] + 2 + 4 * SPEC.button(button_id).driver["index"]


def image() -> bytearray:
    memory = bytearray(0x1030)     # macro slots 0x478 + 15 * 200 (hid.exe 0x412b50)
    memory[0x2C] = 1              # hid.exe 0x40eef0, active profile 2
    memory[hp.ADDR_ACTIVE_PROFILE] = 0x81                  # profile 2; bit 7 is masked off
    for profile, base in enumerate(hp.PROFILE_BASE_ADDRS):
        memory[base:base + 4] = (5, 0, 1, 0)
        # RSProfile defaults: indices 9/19/39/71/106; hid.exe table 0x47e4c8
        # and encoder 0x40fb00, five [enabled, raw, range, 0, 0, 0] records.
        memory[base + 4:base + 34] = bytes.fromhex(
            "01 16 00 00 00 00 01 2d 00 00 00 00 01 5a 00 00 00 00 "
            "01 5c 01 00 00 00 01 81 04 00 00 00")
        memory[base + 0x40:base + 0x42] = (20, 0)
        for index, entry in enumerate(hp.DEFAULT_BUTTON_MAP):
            memory[base + 0x42 + 4 * index:base + 0x46 + 4 * index] = entry
        # UI wheel entries 18/19 map to hardware slots 22/23 (0x40efb0).
        memory[base + 0x9A:base + 0xA2] = bytes.fromhex("8b000000 8c000000")
        led = hp.ADDR_LED_PROFILE[profile]
        memory[led:led + 8] = (0x80, *COLOURS[profile], 2, 5, 1, 2)
        memory[0x32 + 2 * profile] = POLLING[profile]
    for button, record in (("side-1", (0x94, 0, 0, 0)), ("side-2", (0x95, 0, 0, 0)),
                           ("side-3", (0x8F, 0x01, 0x1B, 0)),     # Cut, Ctrl+X (issue #27)
                           ("side-4", (0x8E, 0x01, 0xCD, 0x00))):  # media, table 0x47d470
        at = record_address(1, button)
        memory[at:at + 4] = record
    return memory


class HoltekMouse:
    """Interface 2 of a Venus MMO: F2 reads answered by get-feature, F3 writes."""

    def __init__(self, memory: bytes):
        self.mem = bytearray(memory)
        self.reply = b""
        self.control: list[bytes] = []

    def __call__(self, op, arg, length):
        if op == "get-feature":
            return self.reply.ljust(length, b"\x00")
        if op == "feature":
            address, count = arg[2] | arg[3] << 8, arg[4]
            if arg[1] == hp.CMD_READ:
                self.reply = bytes((hp.RID_SHORT, 0x08, arg[2], 0, count, 0, 0xFA, 0xFA)) + \
                    bytes(self.mem[address:address + count])
            elif arg[1] == hp.CMD_WRITE_DATA:
                self.mem[address:address + count] = arg[8:8 + count]
            else:
                self.control.append(bytes(arg[:4]))
        return b""


class OldHid:
    """hidapi as the old HoltekDevice sees it, forwarding to a RecordingTransport."""

    def __init__(self, transport):
        self.t = transport

    def device(self):
        return self

    def open_path(self, path):
        pass

    def set_nonblocking(self, value):
        pass

    def send_feature_report(self, data):
        self.t.send_feature(bytes(data))
        return len(data)

    def get_feature_report(self, report_id, length):
        return list(self.t.get_feature(report_id, length))

    def close(self):
        pass


@contextmanager
def legacy(profile: int):
    """venus_session on an emulated Venus MMO, after reading ``profile``."""
    mouse = HoltekMouse(image())
    transport = RecordingTransport(mouse)
    with tempfile.TemporaryDirectory() as tmp, \
            mock.patch.object(hp, "hid", OldHid(transport)), \
            mock.patch("time.sleep", lambda s: transport.sleep(round(s * 1000))):
        session = vs.VenusSession(config_dir=Path(tmp))
        session.set_device_type("holtek")
        session.device_path = "/dev/hidraw-test"
        session.holtek_reconnect = lambda: transport.sleep(2000)   # its first 2 s wait
        session.holtek_profile = profile
        config = session.read_settings_holtek()
        transport.sent.clear()
        yield session, transport, mouse, config


def old_sends(profile: int, operation) -> list:
    """What venus_session sends for one edit of ``profile`` (after reading it)."""
    with legacy(profile) as (session, transport, _, _):
        result = operation(session)
        assert getattr(result, "ok", True), result.error
    return transport.sent


def driver_for(memory=None, gate=OPTED_IN):
    mouse = HoltekMouse(image() if memory is None else memory)
    transport = RecordingTransport(mouse)
    driver = HoltekDriver(SPEC, transport, gate)
    driver.open()
    return driver, driver.read(), mouse, transport


def new_sends(edit) -> list:
    driver, old, _, transport = driver_for()
    new = old.copy()
    edit(new)
    transport.sent.clear()
    steps = driver.plan(old, new)
    assert transport.sent == [], "plan must not do I/O"
    driver.execute(steps)
    assert transport.opened, "the driver reopens the mouse after its reset"
    return transport.sent


def factory_buttons():
    buttons = {b.id: act.normalize(b.default) for b in SPEC.buttons}
    buttons["fire"] = {"kind": "default"}  # captured 92 03 01 00 is absent from hid.exe's table
    return buttons


class ReadTests(unittest.TestCase):
    def test_reads_every_profile_and_the_active_one(self):
        driver, config, _, _ = driver_for()
        self.assertEqual(len(config.profiles), 5)
        self.assertEqual(config.active_profile, 1)
        for index in (0, 2, 3, 4):
            self.assertEqual(config.profiles[index].buttons, factory_buttons())
        second = config.profiles[1].buttons
        self.assertEqual(second["side-1"], act.make("profile", op="up"))
        self.assertEqual(second["side-2"], act.make("profile", op="down"))
        self.assertEqual(second["side-3"], act.make("key", usage=0x1B, mods=act.MOD_CTRL))
        self.assertEqual(second["side-4"], act.make("consumer", usage=0xCD))
        self.assertEqual(driver.unknown, {(p, "fire"): bytes.fromhex("92030100")
                                          for p in range(5)})
        self.assertEqual(config.profiles[1].dpi, DpiConfig(
            [DpiStage(d) for d in (1000, 2000, 4000, 8200, 16400)], 1))
        self.assertEqual(config.profiles[3].lighting["logo"],
                         ZoneState("breathing", (0xFF, 0, 0xFF), 67, 50))
        self.assertEqual([p.polling for p in config.profiles], [500, 1000, 125, 250, None])
        self.assertEqual(driver.polling_codes, list(POLLING))
        self.assertEqual(driver.status(), {"active_profile": 1, "dpi_stage": 1})

    def test_reads_inside_the_f5_bracket(self):
        """hid.exe 0x413830: F5 00 before its reads, F5 01 after; backups the same."""
        driver, _, _, transport = driver_for()
        for read in (driver.read, driver.backup):
            transport.sent.clear()
            read()
            features = [data for op, data in transport.sent if op == "feature"]
            self.assertEqual(transport.sent[:2], [("feature", BEGIN), delay(100)])
            self.assertEqual(transport.sent[-2:], [("feature", END), delay(100)])
            self.assertTrue(all(data[1] == hp.CMD_READ for data in features[1:-1]))

    def test_spec_indices_match_the_old_button_table(self):
        for b in SPEC.buttons:
            if b.id.startswith("wheel-"):
                self.assertEqual(b.driver["index"], 22 if b.id == "wheel-up" else 23)
                continue
            profile = hp.BUTTON_PROFILES[f"Button {b.driver['index'] + 1}"]
            self.assertEqual(profile.index, b.driver["index"])


class PlanTests(unittest.TestCase):
    """Each plan equals what venus_session sends for the same edit, byte for byte."""

    EDITS = {   # button: (driver action, venus_session action, params)
        "left": (act.make("mouse", button="back"), "Back", {}),
        "right": (act.make("disabled"), "Disabled", {}),
        "middle": (act.make("key", usage=0x04), "Keyboard Key", {"key": 0x04, "mod": 0}),
        "dpi-up": (act.make("dpi", op="down"), "DPI Control", {"func": 3}),
        "dpi-down": (act.make("dpi", op="up"), "DPI Control", {"func": 2}),
        "profile": (act.make("mouse", button="forward"), "Forward", {}),
        "side-1": ({"kind": "default"}, "Keyboard Key", {"key": 0x59, "mod": 0}),
        "side-12": (act.make("profile", op="cycle"), "Profile Switch", {}),
    }

    def test_buttons(self):
        def old(session):
            for button, (_, action, params) in self.EDITS.items():
                key = f"Button {SPEC.button(button).driver['index'] + 1}"
                self.assertTrue(session.stage_binding(key, action, params))
            return session.commit_staged()

        def new(config):
            for button, (action, _, _) in self.EDITS.items():
                config.profiles[1].buttons[button] = action

        self.assertEqual(new_sends(new), bracketed(old_sends(1, old)))

    def test_dpi_uses_vendor_stage_records(self):
        """hid.exe 0x40fb00 / 0x40fc60: stage 3 = 2400 DPI, make it current."""
        def edit(config):
            config.profiles[1].dpi.stages[2].x = 2400
            config.profiles[1].dpi.active = 2
        sent = [data for op, data in new_sends(edit) if op == "feature" and data[1] == 0xF3]
        self.assertEqual(sent, [
            bytes.fromhex("02f30201020000000200000000000000"),
            bytes.fromhex("02f31001050000000136000000000000")])

    def test_lighting(self):
        # hid.exe 0x40fe30: clear 0x446, RGB/mode at 0x461, brightness at 0x467.
        for state, record in ((ZoneState("steady", (1, 2, 3), 100, 50), "010203010001"),
                              (ZoneState("breathing", (9, 8, 7), 100, 100), "090807020201"),
                              (ZoneState("off", (0, 0, 0), 100, 50), "000000000000")):
            with self.subTest(mode=state.mode):
                actual = new_sends(lambda c: c.profiles[3].lighting.update(logo=state))
                sent = [data for op, data in actual if op == "feature" and data[1] == 0xF3]
                self.assertEqual(sent, [
                    bytes.fromhex("02f34604020000000000000000000000"),
                    bytes.fromhex("02f3610406000000" + record + "0000"),
                    bytes.fromhex("02f36704010000000300000000000000")])

    def test_polling(self):
        """hid.exe 0x410230: all five codes at 0x32/0x38, then F1 02 08; no F5 code."""
        driver, old, mouse, transport = driver_for()
        new = old.copy()
        new.profiles[0].polling = 125
        transport.sent.clear()
        driver.write(old, new)
        self.assertEqual(transport.sent, [
            ("feature", BEGIN), delay(100), ("feature", ENTER), delay(10),
            feature("02f3320006000000" "080001000800"), delay(8),   # profiles 1-3
            feature("02f3380004000000" "04000300"), delay(8),       # profiles 4-5, 03 kept
            feature("02f10208"), delay(10),
            ("feature", EXIT), delay(10), ("feature", END), delay(100),
            ("feature", RESET), delay(2000)])
        self.assertEqual(mouse.mem[0x32:0x3C], bytes.fromhex("08000100080004000300"))
        self.assertEqual([p.polling for p in driver.read().profiles],
                         [125, 1000, 125, 250, None])
        self.assertEqual(driver.polling_codes, [0x08, 0x01, 0x08, 0x04, 0x03])

        bad = old.copy()
        bad.profiles[2].polling = 2000
        with self.assertRaises(NotSupported):
            driver.plan(old, bad)

    def test_legacy_polling(self):
        """venus_session reads a profile's rate and writes it the way hid.exe does."""
        with legacy(4) as (session, transport, mouse, config):
            self.assertIsNone(config.polling_rate)         # code 03 is no rate
            session.apply_polling(500)
            self.assertEqual(transport.sent, [
                feature("02f2320005"), delay(5), ("get-feature", b"\x02"),
                feature("02f2380003"), delay(5), ("get-feature", b"\x02"),
                feature("02f3320006000000" "020001000800"), delay(8),
                feature("02f3380004000000" "04000200"), delay(8),
                feature("02f10208"), delay(10)])
            self.assertEqual(mouse.mem[0x32:0x3C], bytes.fromhex("02000100080004000200"))
        with legacy(2) as (_, _, _, config):
            self.assertEqual(config.polling_rate, 125)

    def test_pr28_records(self):
        """Profile Up/Down and key+modifier records, as PR #28 decoded them."""
        edits = {"side-5": (act.make("profile", op="up"), (0x94, 0, 0, 0)),
                 "side-6": (act.make("profile", op="down"), (0x95, 0, 0, 0)),
                 "side-7": (act.make("key", usage=0x2B, mods=act.MOD_ALT), (0x8F, 4, 0x2B, 0)),
                 "side-8": (act.make("key", usage=0x0F, mods=act.MOD_GUI), (0x8F, 8, 0x0F, 0))}
        driver, config, mouse, _ = driver_for()
        new = config.copy()
        for button, (action, _) in edits.items():
            new.profiles[4].buttons[button] = action
        sent = [s.data for s in driver.plan(config, new) if s.op == "feature"]
        for button, (_, record) in edits.items():
            at = record_address(4, button)
            packet = bytes((hp.RID_SHORT, hp.CMD_WRITE_DATA, at & 0xFF, at >> 8, 4, 0, 0, 0,
                            *record)).ljust(16, b"\x00")
            self.assertIn(packet, sent)
        driver.execute(driver.plan(config, new))
        self.assertEqual(driver.read().profiles[4].buttons,
                         {**factory_buttons(), **{b: a for b, (a, _) in edits.items()}})

    def test_active_profile_uses_vendor_address_and_commit(self):
        driver, config, _, _ = driver_for()
        new = config.copy()
        new.active_profile = 3
        sent = [s.data for s in driver.plan(config, new) if s.op == "feature"]
        fixture = json.loads((ROOT / "tests/fixtures/holtek/active-profile-3-commit.json").read_text())
        self.assertEqual(sent[2:4], [bytes.fromhex(r["data"]) for r in fixture["reports"]])
        driver.write(config, new)
        self.assertEqual(driver.read().active_profile, 3)


class RecordTests(unittest.TestCase):
    def test_vendor_action_vectors(self):
        """hid.exe 0x412f10, table 0x47d470: literal records, not legacy builders."""
        cases = [
            (act.make("fire", count=5, interval_ms=40), "99810504"),
            (act.make("repeat", button="right", count=3, interval_ms=20), "99820302"),
            (act.make("repeat", button="middle", count=2, interval_ms=10), "99840201"),
            (act.make("repeat", button="key", usage=4, count=4, interval_ms=50), "99040405"),
            (act.make("consumer", usage=0xCD), "8e01cd00"),
            (act.make("macro", slot=2), "91020100"),
            (act.make("macro", slot=2, mode="hold", count=3), "91820300"),
            (act.make("macro", slot=2, mode="toggle"), "9142ffff"),
            (act.make("polling-step", op="up"), "97000000"),
            (act.make("polling-step", op="down"), "98000000"),
            (act.make("lighting-cycle"), "9b040000"),
        ]
        for action, raw in cases:
            with self.subTest(action=action):
                record = bytes.fromhex(raw)
                self.assertEqual(encode_action(action), record)
                self.assertEqual(decode_record(record), action)
        for raw in ("92030100", "8e01ff20", "81010000", "910fffff", "010203", ""):
            self.assertIsNone(decode_record(bytes.fromhex(raw)))

    def test_unknown_records_round_trip_unchanged(self):
        driver, config, mouse, _ = driver_for()
        at = record_address(1, "fire")
        new = config.copy()
        new.profiles[1].buttons["side-5"] = act.make("key", usage=0x2C)
        driver.write(config, new)
        self.assertEqual(mouse.mem[at:at + 4], bytes.fromhex("92030100"))

        claimed = new.copy()                  # a default over the unknown record: put it back
        claimed.profiles[1].buttons["fire"] = act.make("disabled")
        sent = [s.data for s in driver.plan(claimed, new) if s.op == "feature"]
        self.assertIn(bytes((hp.RID_SHORT, hp.CMD_WRITE_DATA, at & 0xFF, at >> 8, 4, 0, 0, 0,
                             0x92, 0x03, 0x01, 0x00)).ljust(16, b"\x00"), sent)

    def test_stage_enable_preserves_unknown_dpi_fields(self):
        memory = image()
        memory[0x44:0x4A] = bytes.fromhex("011609aabbcc")
        driver, old, mouse, _ = driver_for(memory)
        self.assertIsNone(decode_stage(0x16, 9))
        self.assertEqual(driver.plan(old, old.copy()), [])
        new = old.copy()
        new.profiles[0].dpi.stages[0].enabled = False
        driver.write(old, new)
        self.assertEqual(mouse.mem[0x44:0x4A], bytes.fromhex("001609aabbcc"))

    def test_later_dpi_edit_keeps_the_last_written_value(self):
        driver, old, mouse, _ = driver_for()
        new = old.copy()
        new.profiles[0].dpi.stages[2].x = 1600
        driver.write(old, new)
        later = new.copy()
        later.profiles[0].dpi.stages[2].enabled = False
        driver.write(new, later)
        self.assertEqual(mouse.mem[0x50:0x56], bytes.fromhex("002400000000"))

    def test_active_stage_cannot_be_disabled(self):
        driver, old, _, _ = driver_for()
        new = old.copy()
        new.profiles[0].dpi.stages[1].enabled = False
        with self.assertRaisesRegex(DriverError, "current DPI stage"):
            driver.plan(old, new)


class MacroTests(unittest.TestCase):
    def test_slot_upload_and_read_match_vendor_records(self):
        """ldcfg 0x424a30 events, hid.exe 0x412b50 slot 2 at 0x608."""
        driver, old, mouse, transport = driver_for()
        new = old.copy()
        new.macros[2] = Macro("", [MacroEvent("key", 4, True, 50),
                                    MacroEvent("key", 4, False)])
        expected = bytes.fromhex("04f30806c8000000 840400060500040400").ljust(1024, b"\x00")
        transport.sent.clear()
        steps = driver.plan(old, new)
        self.assertEqual(transport.sent, [])
        driver.execute(steps)
        self.assertEqual(transport.sent, [("feature", BEGIN), delay(100),
                                          ("feature", expected), ("feature", END), delay(100)])
        self.assertEqual(mouse.mem[0x608:0x611], bytes.fromhex("840400060500040400"))
        read = driver.read()
        self.assertEqual(read.macros[2], new.macros[2])
        cleared = read.copy()
        del cleared.macros[2]
        driver.write(read, cleared)
        self.assertEqual(mouse.mem[0x608:0x6D0], bytes(200))

    def test_macro_capacity_includes_delay_records(self):
        driver, old, _, _ = driver_for()
        new = old.copy()
        new.macros[0] = Macro("", [MacroEvent("key", 4, True, 50) for _ in range(32)])
        with self.assertRaisesRegex(DriverError, "delays included"):
            driver.plan(old, new)


class GateTests(unittest.TestCase):
    def test_real_spec_waits_for_full_transaction_proof_even_after_opt_in(self):
        transport = RecordingTransport(HoltekMouse(image()))
        driver = HoltekDriver(DEVICE_SPEC, transport, WriteGate({DEVICE_SPEC.id}))
        driver.open()
        config = driver.read()
        new = config.copy()
        new.active_profile = 3
        transport.sent.clear()
        with self.assertRaisesRegex(WriteBlocked, "protocol verification"):
            driver.write(config, new)
        self.assertEqual(transport.sent, [])

    def test_writes_wait_for_the_experimental_opt_in(self):
        driver, config, mouse, transport = driver_for(gate=WriteGate())
        before = bytes(mouse.mem)
        new = config.copy()
        new.profiles[0].buttons["side-1"] = act.make("disabled")
        transport.sent.clear()
        with self.assertRaises(WriteBlocked):
            driver.write(config, new)
        with self.assertRaises(WriteBlocked):
            driver.restore({"family": "holtek", "start": 0, "data": before.hex()})
        self.assertEqual(transport.sent, [])
        self.assertEqual(bytes(mouse.mem), before)
        driver.gate.experimental.add(SPEC.id)
        driver.write(config, new)
        self.assertEqual(driver.read().profiles[0].buttons["side-1"], act.make("disabled"))


class BackupTests(unittest.TestCase):
    def test_backup_restore_round_trip(self):
        driver, config, mouse, transport = driver_for()
        original = bytes(mouse.mem)
        backup = json.loads(json.dumps(driver.backup()))
        self.assertEqual(bytes.fromhex(backup["data"]), original)

        new = config.copy()
        new.profiles[2].buttons["fire"] = act.make("disabled")
        new.profiles[0].dpi.stages[0].x = 1600
        new.profiles[4].lighting["logo"] = ZoneState("steady", (1, 2, 3), 100, 50)
        new.profiles[1].polling = 250
        driver.write(config, new)
        self.assertNotEqual(bytes(mouse.mem), original)

        mouse.control.clear()
        transport.sent.clear()
        driver.restore(backup)
        self.assertEqual(bytes(mouse.mem), original)
        begin, end = BEGIN[:4], END[:4]
        self.assertEqual(mouse.control[:4], [begin, end, begin, hp.CTRL_ENTER_WRITE])
        self.assertEqual(mouse.control[-2:], [end, hp.CTRL_RESET])
        self.assertIn(feature("02f3320006000000" "020001000800"), transport.sent)
        self.assertNotIn(0x38, [data[2] | data[3] << 8 for op, data in transport.sent
                                if op == "feature" and data[1] == hp.CMD_WRITE_DATA])
        self.assertEqual(driver.read(), config)


class ImportTests(unittest.TestCase):
    def test_drivers_import_without_hidapi_or_pyusb(self):
        code = ("import sys; sys.modules['hid'] = None; sys.modules['usb'] = None\n"
                "import holtek_protocol, venus_protocol\n"
                "from qindamouse.driver import families\n"
                "assert holtek_protocol.hid is None and not venus_protocol.HIDAPI_AVAILABLE\n"
                "print(' '.join(families()))")
        result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True,
                                text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue({"areson", "holtek"} <= set(result.stdout.split()))


if __name__ == "__main__":
    unittest.main()
