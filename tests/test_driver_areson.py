"""Offline checks of the Areson (Venus Pro) driver against an emulated mouse.

The expected bytes come from the old code path: venus_session drives the old
VenusDevice through a stand-in for hidapi that forwards to a
RecordingTransport, so both paths are recorded the same way (sent reports
and delays) against the same emulated EEPROM.
"""
from __future__ import annotations

import json
import dataclasses
import tempfile
import unittest
from collections import deque
from pathlib import Path
from unittest import mock

import venus_protocol as vp
import venus_session as vs
from venus_macro_draft import MacroDraft

from qindamouse import actions as act
from qindamouse import registry
from qindamouse.driver import NotSupported, WriteBlocked, WriteGate
from qindamouse.drivers.areson import MACRO_MODIFIERS, AresonDriver
from qindamouse.model import DpiConfig, DpiStage, Macro, MacroEvent, ZoneState
from qindamouse.transport import RecordingTransport

ROOT = Path(__file__).resolve().parents[1]
GOOD = (ROOT / "dumps/Good_Config_Windows.bin").read_bytes()          # written by the vendor app
FACTORY = (ROOT / "artifacts/bin/default_after_reset.bin").read_bytes()  # after command 09
REAL_SPEC = registry.spec("utechsmart-venus-pro")
SPEC = dataclasses.replace(REAL_SPEC, driver={k:v for k,v in REAL_SPEC.driver.items() if k != "write_verification"})


class AresonMouse:
    """Config interface of a Venus Pro: 08 requests in, 09 responses out."""

    def __init__(self, image: bytes):
        self.mem = bytearray(image)
        self.pending: deque[bytes] = deque()

    def __call__(self, op, arg, length):
        if op == "read":
            return self.pending.popleft() if self.pending else b""
        if op != "feature":
            return b""
        command, response, data = arg[1], bytearray(arg), None
        address, count = arg[3] << 8 | arg[4], arg[5]
        if command in (vp.CMD_READY, vp.CMD_NOTIFY):
            data = b"\x01"
        elif command == vp.CMD_CHALLENGE:
            data = vp.challenge_response(arg[6:10])
        elif command == vp.CMD_STATUS:
            data = b"\x07\x00"
        elif command == vp.CMD_READ:
            data = bytes(self.mem[address:address + count])
        elif command == vp.CMD_WRITE:
            self.mem[address:address + count] = arg[6:6 + count]
        response[0] = vp.RESPONSE_REPORT_ID
        if data is not None:
            response[5], response[6:16] = len(data), data.ljust(10, b"\x00")
        response[16] = vp.calc_checksum(response[:16])
        self.pending.append(bytes(response))
        return b""


class OldHid:
    """hidapi as the old VenusDevice sees it, forwarding to a RecordingTransport."""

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

    def read(self, length, timeout_ms=0):
        return list(self.t.read(length, timeout_ms))

    def close(self):
        pass


def old_sends(image: bytes, operation) -> list:
    """Reports and delays venus_session sends for one edit (after reading the mouse)."""
    transport = RecordingTransport(AresonMouse(image))
    with tempfile.TemporaryDirectory() as tmp, \
            mock.patch.object(vp, "hid", OldHid(transport)), \
            mock.patch.object(vp, "HIDAPI_AVAILABLE", True), \
            mock.patch("time.sleep", lambda s: transport.sleep(round(s * 1000))):
        session = vs.VenusSession(config_dir=Path(tmp))
        session.device_path = b"/dev/hidraw-test"
        session.read_settings()
        transport.sent.clear()
        result = operation(session)
        assert getattr(result, "ok", True), result.error
    return transport.sent


def new_sends(image: bytes, edit) -> list:
    """Reports and delays the driver plans and executes for the same edit."""
    transport = RecordingTransport(AresonMouse(image))
    driver = AresonDriver(SPEC, transport)
    old = driver.read()
    new = old.copy()
    edit(new)
    transport.sent.clear()
    steps = driver.plan(old, new)
    assert transport.sent == [], "plan must not do I/O"
    driver.execute(steps)
    return transport.sent


def read(image: bytes):
    transport = RecordingTransport(AresonMouse(image))
    driver = AresonDriver(SPEC, transport)
    return driver, driver.read(), transport


def legacy_key(button) -> str:
    """The venus_session button key ("Button N") of a spec button."""
    index = button.driver["index"]
    return next(key for key, p in vp.BUTTON_PROFILES.items()
                if p.apply_offset == 0x60 + 4 * index)


# (driver action, venus_session action, params), one per spec button, all
# different from what GOOD holds; the last one asks for the factory default.
EDITS = [
    (act.make("key", usage=0x04, mods=3), "Keyboard Key", {"key": 0x04, "mod": 3}),
    (act.make("consumer", usage=0xCD), "Media Key", {"code": 0xCD}),
    (act.make("mouse", button="back"), "Back", {}),
    (act.make("disabled"), "Disabled", {}),
    (act.make("double-click"), "Double Click", {"delay": 50, "repeat": 2}),
    (act.make("fire", interval_ms=40, count=5), "Fire Key", {"delay": 40, "repeat": 5}),
    (act.make("macro", slot=2, mode="hold"), "Macro", {"index": 3, "mode": 0xFE}),
    (act.make("macro", slot=0, mode="count", count=7), "Macro", {"index": 1, "mode": 7}),
    (act.make("macro", slot=15, mode="toggle"), "Macro", {"index": 16, "mode": 0xFF}),
    (act.make("macro", slot=4), "Macro", {"index": 5, "mode": 1}),
    (act.make("dpi", op="up"), "DPI Control", {"func": 2}),
    (act.make("polling-cycle"), "Polling Rate Toggle", {}),
    (act.make("lighting-toggle"), "RGB Toggle", {}),
    (act.make("dpi", op="cycle"), "DPI Control", {"func": 1}),
    (act.make("mouse", button="forward"), "Forward", {}),
    ({"kind": "default"}, "Keyboard Key", {"key": 0x56, "mod": 0}),
]

for i, (button, (action, legacy_action, params)) in enumerate(zip(SPEC.buttons, EDITS)):
    if action["kind"] == "macro":
        slot = button.driver["index"]
        EDITS[i] = (dict(action, slot=slot), legacy_action, dict(params, index=slot + 1))


class ReadTests(unittest.TestCase):
    def test_factory_image_reads_as_the_spec_defaults(self):
        _, config, _ = read(FACTORY)
        profile = config.profile()
        self.assertEqual(profile.buttons, {b.id: act.normalize(b.default) for b in SPEC.buttons})
        self.assertEqual([s.x for s in profile.dpi.stages], [1000, 2000, 4000, 8000, 16000])
        self.assertTrue(all(s.enabled for s in profile.dpi.stages))
        self.assertEqual(profile.polling, 125)
        self.assertEqual(profile.lighting["logo"], ZoneState("neon", (255, 0, 255), 50, 50))
        self.assertEqual(config.info, {"battery": 70, "cable": False})

    def test_vendor_config_reads_like_the_old_parser(self):
        driver, config, _ = read(GOOD)
        buttons = config.profile().buttons
        old = vs.parse_areson_config(GOOD[:0xA0], GOOD[0x100:0x200], GOOD[0x200:0x300])
        expected = {
            "Keyboard Key": lambda p: act.make("key", usage=p["key"], mods=p["mod"]),
            "Media Key": lambda p: act.make("consumer", usage=p["code"]),
            "DPI Control": lambda p: act.make("dpi", op={1: "cycle", 2: "up", 3: "down"}[p["func"]]),
            "Triple Click": lambda p: act.make("fire", interval_ms=p["delay"], count=p["repeat"]),
            "Macro": lambda p: act.make(
                "macro", slot=p["index"] - 1, count=p["count"],
                mode={1: "once", 0xFE: "hold", 0xFF: "toggle"}.get(p["mode"], "count")),
            "Polling Rate Toggle": lambda p: act.make("polling-cycle"),
            "RGB Toggle": lambda p: act.make("lighting-toggle"),
            **{name: (lambda p, b=b: act.make("mouse", button=b)) for name, b in
               (("Left Click", "left"), ("Right Click", "right"), ("Middle Click", "middle"))},
        }
        for b in SPEC.buttons:
            entry = old.buttons[legacy_key(b)]
            with self.subTest(button=b.id, old=entry):
                self.assertEqual(buttons[b.id], expected[entry["action"]](entry["params"]))
        profile = config.profile()
        self.assertEqual([s.x for s in profile.dpi.stages], [s.dpi for s in old.dpi_stages])
        self.assertEqual(profile.polling, old.polling_rate)
        zone = profile.lighting["logo"]
        self.assertEqual(zone.color, (old.rgb.r, old.rgb.g, old.rgb.b))
        self.assertEqual(zone.brightness, 50)  # static table80 is level5, not raw/3
        for slot in range(16):
            draft = MacroDraft()
            start = 0x300 + slot * 0x180
            name, _ = draft.load_slot_image(GOOD[start:start + 0x180])
            events = [MacroEvent("key", MACRO_MODIFIERS[d.keycode], d.is_down, d.delay_ms)
                      if d.is_modifier else
                      MacroEvent("mouse" if d.event_type == "mouse" else "key", d.keycode,
                                 d.is_down, d.delay_ms) for d in draft.events]
            if slot in config.macros:
                self.assertEqual(config.macros[slot], Macro(name, events))
            else:
                self.assertIn(slot, driver.opaque_macros)

    def test_spec_addresses_match_the_old_button_table(self):
        for b in SPEC.buttons:
            profile = vp.BUTTON_PROFILES[legacy_key(b)]
            self.assertEqual(int(b.driver["record"], 16), profile.apply_offset)
            self.assertEqual(int(b.driver["definition"], 16),
                             profile.code_hi << 8 | profile.code_lo)


class PlanTests(unittest.TestCase):
    """Each plan equals what venus_session sends for the same edit, byte for byte."""

    def test_every_binding_kind(self):
        def old(session):
            for b, (_, action, params) in zip(SPEC.buttons, EDITS):
                self.assertTrue(session.stage_binding(legacy_key(b), action, params))
            return session.commit_staged()

        def new(config):
            for b, (action, _, _) in zip(SPEC.buttons, EDITS):
                config.profile().buttons[b.id] = action

        self.assertEqual(new_sends(GOOD, new), old_sends(GOOD, old))

    def test_dpi(self):
        values = (800, 1600, 3200)
        expected = old_sends(GOOD, lambda s: s.apply_dpi(
            [vs.DpiStage(d, vp.dpi_record(d)[1]) for d in values], len(values)))
        stages = [DpiStage(d) for d in values] + [DpiStage(8000, enabled=False),
                                                   DpiStage(16000, enabled=False)]
        actual = new_sends(GOOD, lambda c: setattr(c.profile(), "dpi", DpiConfig(stages, 0)))
        # Legacy regression only: the vendor order is DPI records, then count.
        expected = expected[:2] + expected[4:] + expected[2:4]
        self.assertEqual(actual, expected)

    def test_polling(self):
        expected = old_sends(GOOD, lambda s: s.apply_polling(500))
        self.assertEqual(new_sends(GOOD, lambda c: setattr(c.profile(), "polling", 500)), expected)

    def test_lighting_modes(self):
        for state, old in (
                (ZoneState("breathing", (10, 20, 30), 60, 75), vs.RgbState(10, 20, 30, 3, 60, 2)),
                (ZoneState("neon", (255, 0, 0), 0, 0), vs.RgbState(255, 0, 0, 2, 0, 5)),
                (ZoneState("steady", (1, 2, 3), 100, 50), vs.RgbState(1, 2, 3, 1, 100, 3)),
                (ZoneState("off", (1, 2, 3), 100, 50), vs.RgbState(1, 2, 3, 0, 100, 3))):
            with self.subTest(mode=state.mode):
                expected = old_sends(GOOD, lambda s: s.apply_rgb(old))
                actual = new_sends(GOOD, lambda c: c.profile().lighting.update(logo=state))
                self.assertEqual(actual, expected)

    def test_macro(self):
        old_events = [vp.MacroEvent(0x12, True, 35),
                      vp.MacroEvent(0x02, True, 3, True, "modifier"),
                      vp.MacroEvent(0x12, False, 90),
                      vp.MacroEvent(0x02, False, 3, True, "modifier"),
                      vp.MacroEvent.mouse(0x01, True, 20), vp.MacroEvent.mouse(0x01, False, 3)]
        expected = old_sends(GOOD, lambda s: s.upload_macro(3, "Okay", old_events))
        events = [MacroEvent("key", 0x12, True, 35), MacroEvent("key", 0xE1, True, 3),
                  MacroEvent("key", 0x12, False, 40), MacroEvent("delay", delay_ms=50),
                  MacroEvent("key", 0xE1, False, 3), MacroEvent("mouse", 0x01, True, 20),
                  MacroEvent("mouse", 0x01, False, 3)]
        actual = new_sends(GOOD, lambda c: c.macros.update({2: Macro("Okay", events)}))
        self.assertEqual(actual, expected)


class RecordTests(unittest.TestCase):
    def test_unknown_records_round_trip_unchanged(self):
        image = bytearray(GOOD)
        image[0x68:0x6C] = (0x09, 0x00, 0x00, 0x4C)       # side-3: hidden generic profile switch
        block = bytes((3, 0x81, 0x04, 0, 0x81, 0x05, 0, 0x41, 0x04, 0))   # "a" held, then "b"
        image[0x160:0x16B] = block + bytes((vp.calc_checksum(block),))
        image[0x6C:0x70] = (0x05, 0x00, 0x00, 0x50)       # side-4 plays that definition
        mouse = AresonMouse(image)
        driver = AresonDriver(SPEC, RecordingTransport(mouse))
        config = driver.read()
        buttons = config.profile().buttons
        self.assertEqual((buttons["side-3"], buttons["side-4"]),
                         ({"kind": "default"}, {"kind": "default"}))

        edited = config.copy()
        edited.profile().buttons["side-5"] = act.make("mouse", button="left")
        edited.profile().lighting["logo"] = ZoneState("steady", (9, 9, 9), 50, 50)
        driver.write(config, edited)
        self.assertEqual(mouse.mem[0x68:0x70], image[0x68:0x70])
        self.assertEqual(mouse.mem[0x140:0x180], image[0x140:0x180])
        self.assertEqual(mouse.mem[0x70:0x74], bytes((0x01, 0x01, 0x00, 0x53)))

        # A "default" planned over a button read as unknown writes the read bytes back.
        claimed = edited.copy()
        for button in ("side-3", "side-4"):
            claimed.profile().buttons[button] = act.make("disabled")
        sent = [s.data for s in driver.plan(claimed, edited) if s.op == "feature"]
        for address, length in ((0x68, 4), (0x6C, 4), (0x160, 10), (0x16A, 10)):
            self.assertIn(vp.build_memory_write(address, bytes(image[address:address + length])),
                          sent)

    def test_write_forgets_the_stash_of_rebound_buttons(self):
        image = bytearray(FACTORY)
        image[0x60:0x64] = (0x09, 0x00, 0x00, 0x4C)
        mouse = AresonMouse(image)
        driver = AresonDriver(SPEC, RecordingTransport(mouse))
        config = driver.read()
        edited = config.copy()
        edited.profile().buttons["side-1"] = act.make("disabled")
        driver.write(config, edited)
        self.assertNotIn("side-1", driver.unknown)
        restored = edited.copy()
        restored.profile().buttons["side-1"] = {"kind": "default"}
        driver.write(edited, restored)       # now the factory default, key "1"
        self.assertEqual(mouse.mem[0x60:0x64], bytes((0x05, 0x00, 0x00, 0x50)))
        self.assertEqual(mouse.mem[0x100:0x108], bytes.fromhex("02811e00411e0055"))


class FactoryTests(unittest.TestCase):
    def test_restoring_factory_values_rebuilds_the_factory_records(self):
        """The spec's factory values, written through the captured write paths, give
        the records the firmware holds after its own reset (command 09, capture
        usbcap/reset to default wireless.pcapng; artifacts/bin/default_after_reset.bin)."""
        mouse = AresonMouse(GOOD)
        driver = AresonDriver(SPEC, RecordingTransport(mouse))
        config = driver.read()
        factory = driver.factory_config()
        factory.macros, factory.info = config.macros, config.info
        driver.write(config, factory)
        mem = bytes(mouse.mem)
        for start, end in ((0x00, 0x04), (0x0C, 0x20), (0x54, 0x5C), (0x5C, 0x5E), (0x60, 0xA0)):
            self.assertEqual(mem[start:end].hex(), FACTORY[start:end].hex(), hex(start))
        for b in SPEC.buttons:
            if b.default["kind"] == "key":
                at = 0x100 + 0x20 * b.driver["index"]
                self.assertEqual(mem[at:at + 8], FACTORY[at:at + 8], b.id)
        self.assertEqual(AresonDriver(SPEC, RecordingTransport(mouse)).read().profile(),
                         driver.factory_config().profile())


class BackupTests(unittest.TestCase):
    def test_backup_restore_round_trip(self):
        mouse = AresonMouse(GOOD)
        driver = AresonDriver(SPEC, RecordingTransport(mouse))
        config = driver.read()
        image = json.loads(json.dumps(driver.backup()))
        self.assertEqual(bytes.fromhex(image["data"]), GOOD[:0x1B00])

        edited = config.copy()
        profile = edited.profile()
        profile.buttons["left"] = act.make("key", usage=0x04, mods=1)
        profile.dpi = DpiConfig([DpiStage(400), DpiStage(800)], 0)
        profile.lighting["logo"] = ZoneState("breathing", (1, 2, 3), 20, 100)
        driver.write(config, edited)
        self.assertNotEqual(bytes(mouse.mem), GOOD)

        before = bytes(mouse.mem)
        with self.assertRaises(NotSupported):
            driver.restore(image)
        self.assertEqual(bytes(mouse.mem), before)

    def test_verified_spec_writes_without_opt_in(self):
        self.assertTrue(AresonDriver(SPEC, RecordingTransport()).gate.allowed(SPEC))


if __name__ == "__main__":
    unittest.main()


class SessionPathTests(unittest.TestCase):
    """MouseSession.connect -> real driver -> transport, as with hardware."""

    def test_connect_stage_commit_through_the_session(self):
        import tempfile
        from unittest import mock

        from qindamouse import actions as act
        from qindamouse.driver import HidNode
        from qindamouse.session import DeviceEntry, MouseSession

        mouse = AresonMouse(GOOD)
        node = HidNode(b"/dev/hidraw7", 0x25A7, 0xFA08, interface=1, release=0x1000)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch("qindamouse.session.HidTransport",
                           lambda path: RecordingTransport(mouse)):
            session = MouseSession(Path(tmp) / "c", Path(tmp) / "d")
            session.connect(DeviceEntry(SPEC, node))
            self.assertIs(session.driver.node, node)
            session.set_binding("side-3", act.make("key", usage=0x04, mods=act.MOD_CTRL))
            self.assertTrue(session.commit())
            self.assertEqual(session.changes(), [])
            session.disconnect()
            again = AresonDriver(SPEC, RecordingTransport(mouse)).read()
        self.assertEqual(again.profile().buttons["side-3"],
                         {"kind": "key", "usage": 0x04, "mods": act.MOD_CTRL})
