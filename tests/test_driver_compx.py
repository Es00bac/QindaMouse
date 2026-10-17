"""Offline checks of the CompX driver against an emulated mouse.

The historical literal ATK vectors have no retained execution provenance and
are static regression checks only. The separately captured atk-report-classes
fixture records a narrow source-VM run, including inputs and source ranges.
It does not execute semantic encoders, DPI lookup tables, reply handling or
complete controller transactions. factory_image()/CompxMouse use driver
helpers for behavioral tests and are not independent protocol oracles.
"""
from __future__ import annotations

import dataclasses
import json
import unittest
from collections import deque
from unittest import mock
from pathlib import Path

from qindamouse import actions as act
from qindamouse import registry
from qindamouse.driver import HidNode, WriteBlocked, WriteGate
from qindamouse.drivers import compx as cx
from qindamouse.drivers.compx import CompxDriver
from qindamouse.model import DpiConfig, DpiStage, Macro, MacroEvent, ZoneState
from qindamouse.transport import RecordingTransport

ATK = {
    # setKey: back->DPI+, right->disable, middle->wheel up, forward->tilt right,
    # DPI->onboard profile 2, left->fire 40 ms x3, DPI->profile cycle
    "keys": ["080700006c040202005100000000000081", "0807000064040100005400000000000089",
             "0807000068040b01004900000000000085", "080700007004030200500000000000007d",
             "08070000740409a200aa00000000000079", "080700006004042803260000000000008d",
             "08070000740409ff004d00000000000079"],
    # setKey: back->macro 3 "hold", forward->macro 1 "until pressed again", DPI->macro 6 x7
    "macro_keys": ["080700006c040602fe4f00000000000081", "0807000070040600fd520000000000007d",
                   "0807000074040605074300000000000079"],
    # setKey + setShortcutAction (SpecialKey combination encoder): back -> Ctrl+Shift+A
    "shortcut_combo": ["080700006c040500005000000000000081", "08070001600a068001008002008104004d",
                       "080700016a0a400100400200410400ff0a"],
    "shortcut_key": ["080700007004050000500000000000007d",         # forward -> B
                     "08070001800a0281050041050087000066"],
    "shortcut_media": ["0807000074040500005000000000000079",       # DPI -> Volume Up
                       "08070001a00a0282e90042e900bd000046"],
    "shortcut_modifier": ["08070001200a028002004002008f0000c6"],   # right -> Left Shift
    # setMouseDpiValues per sensor
    "dpi_3395": ["080700000c08070700470f0f0037000088", "0807000014081f3f00f7070788bf000080"],
    "dpi_3950": ["080700000c08070700475757881f000088", "08070000140867675532000000000000d5"],
    "dpi_ultra": ["080700000c082727000700002233000088", "0807000014083f3f6671dbdb336c000080"],
    "dpi_se": ["080700000c080909004376760069000088", "080700001408ebeb007fd3d3228d000080"],
    "colors": ["080700002c08ff00005600ff0056000068", "0807000034080000ff56000000000000b5"],
    "rate": ["08070000000a025303520154000000003d"],                  # 500 Hz, 3 stages, stage 2
    "light_breathing": ["080700004c080253ff560550015400009e"],      # high, fast
    "light_steady": ["080700004c08015410450154015400009e"],         # low, slow
    "light_off": ["080700004c08000080d5035200550000f3"],            # medium, medium
    "macro": ["08070003000a080202020202020202ff22", "080700030a0affffffffffffffffffff39",
              "08070003140affffffffffffffffffff2f", "080700031e0aff088002000014810400f9",
              "08070003280a0023410400005a4002000d", "08070003320a0001840100000f4401002d",
              "080700033c0a012c82cd00000542cd006d", "08070003460a0001c3000000000000002f"],
    "macro_reset": ["08070003000a080202020202020202ff22", "080700030a0affffffffffffffffffff39",
                    "08070003140affffffffffffffffffff2f", "080700031e0aff0000000000000000001c"],
}
FRAMES = {k: [bytes.fromhex(f) for f in v] for k, v in ATK.items()}
SOURCE_TRACES = {t["id"]: t for t in json.loads(
    (Path(__file__).parent / "fixtures/compx/atk-report-classes.json").read_text())["traces"]}
# ATK HUB Kt.buttonKeysValue: left, right, middle, back, forward, DPI cycle
DEFAULTS = [(1, 1, 0), (1, 2, 0), (1, 4, 0), (1, 8, 0), (1, 16, 0), (2, 1, 0)]


def factory_image(sensor: str = "PAW3395", stages=(400, 800, 1600, 3200, 6400, 12800, 1000, 2000),
                  count: int = 4) -> bytearray:
    codec = cx.SENSOR_CODECS[sensor]
    mem = bytearray(b"\xff" * cx.IMAGE_END)
    mem[0x00:0x06] = cx.field(0x01) + cx.field(count) + cx.field(1)       # 1000 Hz, stage 2
    for slot, dpi in enumerate(stages):
        mem[0x0C + 4 * slot:0x10 + 4 * slot] = cx.encode_stage(codec, dpi, dpi)
        mem[0x2C + 4 * slot:0x30 + 4 * slot] = cx.record(255 * (slot % 2), 0, 255 * (slot % 3 == 0))
    mem[0x4C:0x54] = cx.field(1) + cx.field(128) + cx.field(3) + cx.field(1)
    for index, rec in enumerate(DEFAULTS):
        mem[0x60 + 4 * index:0x64 + 4 * index] = cx.record(*rec)
    for slot in range(16):                    # ATK HUB _resetMacro: name field, count 0
        base = 0x300 + 0x180 * slot
        mem[base:base + 32] = cx.MACRO_HEADER + b"\0"
    return mem


class CompxMouse:
    """A CompX mouse behind its hidraw node: output report 08 in, input report 08 out."""

    def __init__(self, image: bytes, cid: int = 2, mid: int = 11, link: int = 0, answer=True):
        self.images = [bytearray(image) for _ in range(4)]
        self.active = 0
        self.cid, self.mid, self.link, self.answer = cid, mid, link, answer
        self.pending: deque[bytes] = deque()
        self.writes: list[bytes] = []

    @property
    def mem(self):
        return self.images[self.active]

    def __call__(self, op, arg, length):
        if op == "read":
            return self.pending.popleft() if self.pending else b""
        if op != "output":
            return b""
        req = bytes(arg)
        assert len(req) == 17 and req[0] == 0x08 and sum(req) & 0xFF == 0x55, req.hex()
        reply = bytearray(req)
        command, address, count = req[1], req[3] << 8 | req[4], req[5]
        if command == cx.IDENTIFY:
            if not self.answer:
                return b""
            reply[10:13] = (self.cid, self.mid, self.link)
        elif command == cx.READ:
            reply[6:6 + count] = self.mem[address:address + count]
        elif command == cx.WRITE:
            self.mem[address:address + count] = req[6:6 + count]
            self.writes.append(req)
        elif command == cx.BATTERY:
            reply[5:10] = (4, 87, 0, 0x0F, 0xD2)
        elif command == cx.VERSION:
            reply[5:8] = (2, 0x01, 0x14)
        elif command == cx.GET_PROFILE:
            reply[5:7] = (1, self.active)
        elif command == cx.SET_PROFILE:
            self.active = req[6]
        reply[16] = cx.check(reply[:16])
        self.pending.append(cx.frame(0x0A, data=b"\x01", length=1))   # a status report first
        self.pending.append(bytes(reply))
        return b""


def offline_spec(spec):
    return dataclasses.replace(spec, driver={k: v for k, v in spec.driver.items()
        if k not in ("read_verification", "write_verification", "raw_restore")})


def connect(spec_id="vxe-r1", image=None, gate=None, **kw):
    # Deliberately synthetic, with pending hardware proof removed explicitly.
    spec = offline_spec(registry.spec(spec_id))
    mouse = CompxMouse(factory_image() if image is None else image, **kw)
    driver = CompxDriver(spec, RecordingTransport(mouse), gate or WriteGate({spec.id}))
    return driver, driver.read(), mouse


def planned(driver, old, edit) -> list[bytes]:
    new = old.copy()
    edit(new)
    return [s.data for s in driver.plan(old, new) if s.op == "output"]


class ReadTests(unittest.TestCase):
    def test_factory_image_reads_as_the_spec_defaults(self):
        driver, config, _ = connect()
        profile = config.profile()
        self.assertEqual(profile.buttons,
                         {b.id: act.normalize(b.default) for b in driver.spec.buttons})
        self.assertEqual([(s.x, s.enabled) for s in profile.dpi.stages[:5]],
                         [(400, True), (800, True), (1600, True), (3200, True), (6400, False)])
        self.assertEqual((profile.dpi.active, profile.polling), (1, 1000))
        self.assertEqual(profile.dpi.stages[0].color, (0, 0, 255))
        self.assertEqual(profile.lighting["dpi"], ZoneState("steady", (255, 255, 255), 50, 50))
        self.assertEqual(config.macros, {})
        self.assertEqual(config.info, {"model": "R1", "cid_mid": "2,11", "link": "1K receiver",
                                       "firmware": "1.14", "onboard_profile": 1,
                                       "battery": 87, "charging": False})

    def test_the_cid_mid_selects_the_sensor_encoding(self):
        image = factory_image("PAW3395SE", stages=(400, 5050, 10000, 18000) * 2)
        _, config, _ = connect("vxe-r1-se", image, cid=2, mid=29)
        self.assertEqual([s.x for s in config.profile().dpi.stages[:4]], [400, 5050, 10000, 18000])
        self.assertEqual(config.info["model"], "R1SE")
        # A CID/MID the spec does not list reads, but its DPI encoding is not guessed.
        driver, config, _ = connect("vxe-r1", cid=2, mid=99)
        with self.assertRaises(cx.NotSupported):
            planned(driver, config, lambda c: setattr(c.profile().dpi, "active", 2))

    def test_codecs_decode_the_vendor_records(self):
        for key, sensor, values in (("dpi_3395", "PAW3395", [400, 800, (1600, 3200), 26000]),
                                    ("dpi_3950", "PAW3950", [400, 30000, 36000]),
                                    ("dpi_ultra", "PAW3950Ultra", [400, 10050, 26000, 42000]),
                                    ("dpi_se", "PAW3395SE", [400, 5050, 10000, 18000])):
            records = b"".join(f[6:14] for f in FRAMES[key])
            codec = cx.SENSOR_CODECS[sensor]
            for slot, value in enumerate(values):
                x, y = value if isinstance(value, tuple) else (value, value)
                with self.subTest(sensor=sensor, dpi=value):
                    self.assertEqual(cx.decode_stage(codec, records[4 * slot:4 * slot + 4]), (x, y))
                    self.assertEqual(cx.encode_stage(codec, x, y), records[4 * slot:4 * slot + 4])


class PlanTests(unittest.TestCase):
    """Static-vector and narrow captured-source comparisons; no device proof."""

    def setUp(self):
        self.driver, self.config, self.mouse = connect()

    def test_button_records(self):
        def edit(c):
            b = c.profile().buttons
            b.update(back=act.make("dpi", op="up"), right=act.make("disabled"),
                     middle=act.make("scroll", dir="up"), forward=act.make("scroll", dir="right"),
                     dpi=act.make("profile", op="select", profile=1),
                     left=act.make("fire", interval_ms=40, count=3))
        self.assertEqual(sorted(planned(self.driver, self.config, edit)),
                         sorted(FRAMES["keys"][:6]))
        cycle = planned(self.driver, self.config,
                        lambda c: c.profile().buttons.update(dpi=act.make("profile", op="cycle")))
        self.assertEqual(cycle, FRAMES["keys"][6:])

    def test_macro_bindings(self):
        def edit(c):
            c.profile().buttons.update(back=act.make("macro", slot=2, mode="hold"),
                                       forward=act.make("macro", slot=0, mode="toggle"),
                                       dpi=act.make("macro", slot=5, mode="count", count=7))
        self.assertEqual(sorted(planned(self.driver, self.config, edit)),
                         sorted(FRAMES["macro_keys"]))

    def test_keys_and_media_keys_write_the_shortcut_block_first(self):
        for button, action, key in (
                ("back", act.make("key", usage=0x04, mods=act.MOD_CTRL | act.MOD_SHIFT),
                 "shortcut_combo"),
                ("forward", act.make("key", usage=0x05, mods=0), "shortcut_key"),
                ("dpi", act.make("consumer", usage=0xE9), "shortcut_media")):
            with self.subTest(key=key):
                record, *block = FRAMES[key]
                frames = planned(self.driver, self.config,
                                 lambda c: c.profile().buttons.update({button: action}))
                self.assertEqual(frames, [*block, record])
        frames = planned(self.driver, self.config, lambda c: c.profile().buttons.update(
            right=act.make("key", usage=0xE1, mods=0)))
        self.assertEqual(frames[:-1], FRAMES["shortcut_modifier"])

    def test_dpi_stages_colours_count_and_stage(self):
        stages = [DpiStage(400, color=(255, 0, 0)), DpiStage(800, color=(0, 255, 0)),
                  DpiStage(1600, 3200, color=(0, 0, 255)), DpiStage(26000, enabled=False)]
        frames = planned(self.driver, self.config,
                         lambda c: setattr(c.profile(), "dpi", DpiConfig(stages, 0)))
        writes = {f[3] << 8 | f[4]: f[6:6 + f[5]] for f in frames}
        atk_dpi = b"".join(f[6:14] for f in FRAMES["dpi_3395"])
        atk_colours = b"".join(f[6:14] for f in FRAMES["colors"])
        # ATK HUB Wt.setMouseDpiValues/setMouseDpiColors: eight-byte Je/et pair
        # records at dpi1/dpi3/dpi5/dpi7 and the matching colour addresses, with
        # zeros where the dpiList no longer holds a stage; only changed pairs go.
        self.assertEqual(writes[0x14], atk_dpi[8:12] + b"\0" * 4)          # 1600 x 3200
        self.assertEqual(writes[0x2C], atk_colours[0:4] + atk_colours[4:8])
        self.assertEqual(writes[0x34], atk_colours[8:12] + b"\0" * 4)
        # The je record at 0x0000 carries polling, stage count and current stage;
        # its bhop/button-mode bytes stay as read (image 0xff filler here).
        self.assertEqual(writes[0x00], bytes.fromhex("015403520055ffffffff"))
        self.assertEqual(set(writes), {0x00, 0x14, 0x2C, 0x34})

    def test_polling_and_link_limits(self):
        frames = planned(self.driver, self.config, lambda c: setattr(c.profile(), "polling", 500))
        # ATK HUB je record: rate, stage count, current stage, preserved tail.
        self.assertEqual(frames, [bytes.fromhex("08070000000a025304510154ffffffff41")])
        self.assertEqual(frames[0][6:8], FRAMES["rate"][0][6:8])
        with self.assertRaisesRegex(cx.NotSupported, "1K receiver"):
            planned(self.driver, self.config, lambda c: setattr(c.profile(), "polling", 8000))
        driver, config, _ = connect(link=5)                                 # 8K receiver
        self.assertEqual(len(planned(driver, config,
                                     lambda c: setattr(c.profile(), "polling", 8000))), 1)

    def test_dpi_indicator(self):
        for state, key in ((ZoneState("breathing", (255, 255, 255), 100, 100), "light_breathing"),
                           (ZoneState("steady", (255, 255, 255), 6, 0), "light_steady"),
                           (ZoneState("off", (255, 255, 255), 50, 50), "light_off")):
            with self.subTest(mode=state.mode):
                frames = planned(self.driver, self.config,
                                 lambda c: c.profile().lighting.update(dpi=state))
                self.assertEqual(frames, FRAMES[key])

    def test_sensor_sleep_settings_write_the_st_record(self):
        # ATK HUB Wt.setMousePerformance (class st): one six-byte record at
        # sensorEnable 0xb5 — enable, time/10, sensorMode — neighbours as read.
        driver, old, mouse = connect()
        reports = planned(driver, old,
                          lambda c: c.profile().settings.update(**{"sensor-sleep": 120}))
        self.assertEqual(reports, [bytes.fromhex("08070000b506ffff0c49ffff000000003a")])
        reports = planned(driver, old,
                          lambda c: c.profile().settings.update(**{"sensor-sleep-enabled": True}))
        self.assertEqual(reports, [bytes.fromhex("08070000b5060154ffffffff000000003a")])
        # Both members edited together still produce one record, with every
        # edited value present (the vendor writes its whole UI state).
        def edit(c):
            c.profile().settings.update(**{"sensor-sleep-enabled": True, "sensor-sleep": 30})
        self.assertEqual(planned(driver, old, edit),
                         [bytes.fromhex("08070000b50601540352ffff00000000e3")])
        # A staged neighbour rides along in the record, so its own limits and
        # firmware gates apply even when its change is deduplicated away.
        def gated(c):
            c.profile().settings.update(**{"sensor-sleep": 30, "performance-mode": 2})
        with self.assertRaises(cx.DriverError):
            planned(driver, old, gated)
        # The sensor record never accompanies a light-time change.
        reports = planned(driver, old, lambda c: c.profile().settings.update(sleep=300))
        self.assertEqual([r[4] for r in reports], [0xA9])
        # Out-of-range or non-step delays never reach a plan.
        for value in (0, 5, 55, 2560):
            with self.assertRaises(cx.DriverError):
                planned(driver, old,
                        lambda c, v=value: c.profile().settings.update(**{"sensor-sleep": v}))
        # Written back and read again on the synthetic mouse.
        new = old.copy()
        new.profile().settings.update(**{"sensor-sleep-enabled": True, "sensor-sleep": 30})
        driver.write(old, new)
        self.assertEqual(mouse.mem[0xB5:0xBB], bytes.fromhex("01540352ffff"))
        image = bytearray(mouse.mem)
        image[0xB5:0xBB] = bytes.fromhex("01540352ffff")
        again = connect(image=image)[1]
        self.assertEqual({k: again.profile().settings[k] for k in ("sensor-sleep-enabled",
                                                                   "sensor-sleep")},
                         {"sensor-sleep-enabled": True, "sensor-sleep": 30})

    def test_macro_and_clearing_a_slot(self):
        events = [MacroEvent("key", 0xE1, True, 20), MacroEvent("key", 0x04, True, 35),
                  MacroEvent("key", 0x04, False, 40), MacroEvent("delay", delay_ms=50),
                  MacroEvent("key", 0xE1, False, 0), MacroEvent("mouse", 0x01, True, 15),
                  MacroEvent("mouse", 0x01, False, 300), MacroEvent("consumer", 0xCD, True, 5),
                  MacroEvent("consumer", 0xCD, False, 0)]
        frames = planned(self.driver, self.config,
                         lambda c: c.macros.update({0: Macro("", events)}))
        self.assertEqual(frames, FRAMES["macro"])
        self.driver.execute(self.driver.plan(self.config, self._with_macro(events)))
        config = self.driver.read()
        self.assertEqual(config.macros[0].events[2], MacroEvent("key", 0x04, False, 90))
        cleared = planned(self.driver, config, lambda c: c.macros.pop(0))
        self.assertEqual(cleared, FRAMES["macro_reset"])

    def _with_macro(self, events):
        new = self.config.copy()
        new.macros[0] = Macro("", events)
        return new


class RecordTests(unittest.TestCase):
    def test_unknown_records_round_trip_unchanged(self):
        image = factory_image()
        image[0x6C:0x70] = cx.record(0x7F, 0x01, 0x00)           # unknown future button class
        image[0x70:0x74] = cx.record(0x05, 0, 0)                 # forward: shortcut with 3 events
        block = bytes([3, 0x81, 0x04, 0, 0x81, 0x05, 0, 0x41, 0x04, 0])
        image[0x180:0x18B] = block + bytes((cx.check(block),))
        driver, config, mouse = connect(image=image)
        buttons = config.profile().buttons
        self.assertEqual((buttons["back"], buttons["forward"]),
                         ({"kind": "default"}, {"kind": "default"}))

        edited = config.copy()
        edited.profile().buttons["left"] = act.make("mouse", button="right")
        edited.profile().polling = 250
        driver.write(config, edited)
        self.assertEqual(mouse.mem[0x6C:0x74], image[0x6C:0x74])
        self.assertEqual(mouse.mem[0x180:0x1A0], image[0x180:0x1A0])
        self.assertEqual(mouse.mem[0x60:0x64], cx.record(1, 2, 0))

        # "default" planned over a button read as unknown writes the read bytes back.
        claimed = edited.copy()
        for button in ("back", "forward"):
            claimed.profile().buttons[button] = act.make("disabled")
        sent = [s.data for s in driver.plan(claimed, edited) if s.op == "output"]
        self.assertIn(cx.frame(cx.WRITE, 0x6C, image[0x6C:0x70]), sent)
        self.assertIn(cx.frame(cx.WRITE, 0x70, image[0x70:0x74]), sent)
        self.assertIn(cx.frame(cx.WRITE, 0x180, image[0x180:0x18A]), sent)

    def test_a_record_with_a_bad_check_reads_as_unknown(self):
        image = factory_image()
        image[0x63] ^= 0xFF                                      # left record's check byte
        _, config, _ = connect(image=image)
        self.assertEqual(config.profile().buttons["left"], {"kind": "default"})


class ProbeTests(unittest.TestCase):
    def match(self, node, **kw):
        found = registry.match([node], opener=lambda n: RecordingTransport(
            CompxMouse(factory_image(), **kw)))
        return sorted(s.id for s, _ in found)

    def test_shared_wired_ids_use_vendor_cid_mid_filters(self):
        node = HidNode(b"/synthetic/hidraw4", 0x3554, 0xF58F, usages=((0xFF04, 2),))
        self.assertEqual(self.match(node, cid=2, mid=11), ["vxe-r1"])
        self.assertEqual(self.match(node, cid=2, mid=31), ["vxe-r1-se"])

    def test_receiver_filters_vendor_atk_and_qt_ids(self):
        node = HidNode(b"/dev/hidraw5", 0x373B, 0x101B, usages=((0xFF04, 2),))
        self.assertIn("atk-f1-pro", self.match(node, cid=2, mid=36))
        pulsar = HidNode(b"/dev/hidraw6", 0x3710, 0x5406, interface=1)
        self.assertEqual(self.match(pulsar, cid=87, mid=17), ["pulsar-xlite-crazylight"])

    def test_a_silent_receiver_keeps_every_candidate(self):
        node = HidNode(b"/dev/hidraw5", 0x373B, 0x101B, usages=((0xFF04, 2),))
        with mock.patch.object(CompxDriver, "timeout_ms", 5):
            self.assertGreater(len(self.match(node, answer=False)), 10)


class GateAndBackupTests(unittest.TestCase):
    def test_native_qt_record_traces_match_names_delays_and_exact_frame_tails(self):
        def record(case):
            fixture = json.loads((Path(__file__).parent / "fixtures/compx" / (case + ".json")).read_text())
            self.assertEqual(fixture["oracle"]["kind"], "ghidra-pcode-host")
            self.assertEqual(fixture["reports"], [])  # queue/encoder observation, no HID sink
            return bytes.fromhex(fixture["observations"][0]["data"])
        driver, old, _ = connect("delux-m800-m900-pro-3395", cid=93, mid=1)
        shortcut = driver._binding(act.make("key", usage=5), 4)[0]
        self.assertEqual(shortcut, record("qt-shortcut-final-eight-bytes"))
        macro = Macro("AB", [MacroEvent("key", 4, True, 0), MacroEvent("key", 4, False, 0)])
        self.assertEqual(cx.macro_image(macro, qt_tool=True), record("qt-macro-ascii-ab-zero-delays"))
        self.assertEqual(driver._macro_writes(0, macro)[-1][0], record("qt-macro-final-three-bytes"))

    def test_registered_specs_read_backup_and_status_without_replay_gates(self):
        for name, cid, mid in (("vxe-r1", 2, 11), ("delux-m800-m900-pro-3395", 93, 1)):
            spec = registry.spec(name)  # no metadata stripping
            mouse = CompxMouse(factory_image(), cid=cid, mid=mid)
            mouse.active = 2
            driver = CompxDriver(spec, RecordingTransport(mouse), WriteGate({spec.id}))
            old = driver.read()
            self.assertEqual(old.active_profile, 2)
            self.assertEqual(len(old.profiles), 4)
            self.assertEqual(driver.status()["active_profile"], 2)
            self.assertEqual(len(driver.backup()["profiles"]), 4)
            self.assertEqual(mouse.active, 2)
            with self.assertRaisesRegex(cx.NotSupported, "field-specific restore"):
                driver.restore({"family": "compx"})

    def test_receiver_effect_edits_are_refused_but_timeout_preserves_raw_mode(self):
        driver, old, mouse = connect(link=5)
        driver._rx = bytes.fromhex("7f123456050501")
        old.profile().lighting["receiver"] = driver._rx_state(driver._rx)
        old.settings["receiver-light-off"] = 1
        self.assertEqual(old.profile().lighting["receiver"].mode, "custom")
        for mode in ("off", "steady", "cycle", "custom"):
            new = old.copy()
            new.profile().lighting["receiver"].mode = mode
            new.profile().lighting["receiver"].color = (1, 2, 3)
            with self.subTest(mode=mode), self.assertRaisesRegex(cx.NotSupported, "effect values"):
                driver.plan(old, new)
        new = old.copy()
        new.settings["receiver-light-off"] = 5
        self.assertEqual([step.data for step in driver.plan(old, new)],
                         [bytes.fromhex("08180000000a7f12345605050500000001")])
        driver.write(old, new)
        self.assertEqual(driver._rx, bytes.fromhex("7f123456050505"))
        unrelated = new.copy()
        unrelated.profile().polling = 500
        driver.write(new, unrelated)
        self.assertEqual(driver._rx, bytes.fromhex("7f123456050505"))

    def test_partial_write_restores_original_selector_even_after_lost_selection_reply(self):
        driver, old, mouse = connect()
        new = old.copy()
        new.profiles[2].buttons["left"] = act.make("disabled")
        exchange = driver._exchange
        failed = False
        def lose_selection(request):
            nonlocal failed
            result = exchange(request)
            if request[1] == cx.SET_PROFILE and request[6] == 2 and not failed:
                failed = True
                raise cx.DriverError("lost selection reply")
            return result
        with mock.patch.object(driver, "_exchange", side_effect=lose_selection):
            with self.assertRaisesRegex(cx.DriverError, "lost selection"):
                driver.write(old, new)
        self.assertTrue(failed)
        self.assertEqual(mouse.active, old.active_profile)
        self.assertEqual(driver.active, old.active_profile)

    def test_short_battery_and_version_replies_do_not_decode_padding(self):
        driver, old, _ = connect()
        exchange = driver._exchange
        def short(request):
            if request[1] in (cx.BATTERY, cx.VERSION):
                return cx.frame(request[1], length=0)
            return exchange(request)
        with mock.patch.object(driver, "_exchange", side_effect=short):
            with self.assertRaisesRegex(cx.DriverError, "battery reply"):
                driver.status()
            config = driver.read()
            self.assertNotIn("firmware", config.info)
            self.assertNotIn("battery", config.info)

    def test_failed_or_invalid_active_selector_never_switches(self):
        for value in (None, 255, "short", "long"):
            driver, _, mouse = connect()
            mouse.active = 2
            exchange = driver._exchange
            def selected(request):
                if request[1] == cx.GET_PROFILE:
                    if value is None:
                        raise cx.DriverError("selector query failed")
                    if isinstance(value, str):
                        return cx.frame(cx.GET_PROFILE, data=b"\x02", length=0 if value == "short" else 2)
                    return cx.frame(cx.GET_PROFILE, data=bytes((value,)))
                return exchange(request)
            with mock.patch.object(driver, "_exchange", side_effect=selected):
                for operation in (driver.read, driver.backup):
                    with self.assertRaises(cx.DriverError):
                        operation()
            self.assertEqual(mouse.active, 2)

    def test_atk_identification_uses_the_vendor_reply_decoder(self):
        candidates = [registry.spec("vxe-r1"), registry.spec("vxe-r1-se")]
        reply = bytes.fromhex("08010000000801020304020b0500000028")
        self.assertEqual(sum(reply) & 255, 0x55)
        with mock.patch.object(CompxDriver, "_ask", return_value=reply):
            self.assertEqual(CompxDriver.probe(None, RecordingTransport(), candidates), candidates[:1])

    def test_unknown_identification_reply_shape_cannot_filter_candidates(self):
        for count in (0, 7, 0x88):
            reply = cx.frame(cx.IDENTIFY, data=bytes(8), length=count)
            with mock.patch.object(CompxDriver, "_ask", return_value=reply):
                with self.assertRaisesRegex(cx.DriverError, "unverified payload length"):
                    CompxDriver.identify(RecordingTransport())

    def test_unrepresented_macro_value_bytes_remain_opaque(self):
        header = bytes.fromhex("024142" + "ff" * 28)
        self.assertIsNone(cx.decode_macro(header + bytes.fromhex("028104010000410401000087"), qt_tool=True))

    def test_qt_version_major_uses_decimal(self):
        driver, _, _ = connect("delux-m800-m900-pro-3395", cid=93, mid=1)
        exchange = driver._exchange
        def version(request):
            return cx.frame(cx.VERSION, data=bytes.fromhex("1014")) if request[1] == cx.VERSION else exchange(request)
        with mock.patch.object(driver, "_exchange", side_effect=version):
            self.assertEqual(driver.read().info["firmware"], "16.14")

    def test_registered_atk_plans_reproduce_vendor_forms_and_only_receiver_zone_is_pending(self):
        # The ATK write paths follow the vendor's own record forms now, so plans
        # are inspectable; root's scoped policy applies the remaining receiver gap.
        driver, old, _ = connect()
        reports = planned(driver, old, lambda c: c.profile().buttons.update(
            back=act.make("key", usage=4)))
        # setShortcutAction: 10-byte padded block, then rt.createOne's record.
        self.assertEqual(reports, [bytes.fromhex("08070001600a0281040041040089000086"),
                                   bytes.fromhex("080700006c040500005000000000000081")])
        new = old.copy()
        new.macros[0] = Macro("", [MacroEvent("key", 4), MacroEvent("key", 4, False, 1)])
        self.assertEqual(len(driver.plan(old, new)), 5)
        self.assertEqual(registry.spec("vxe-r1").driver["write_verification"]["pending"],
                         ["zone:receiver"])

    def test_vendor_specific_shortcut_tail_and_macro_names_delays(self):
        driver, old, _ = connect("delux-m800-m900-pro-3395", cid=93, mid=1)
        reports = planned(driver, old, lambda c: c.profile().buttons.update(
            forward=act.make("key", usage=5)))
        # Static derivation from Delux 0x180007720/0x180007830, not a trace.
        self.assertIn(bytes.fromhex("0807000180080281050041050087000068"), reports)
        macro = Macro("AB", [MacroEvent("key", 4, True, 0), MacroEvent("key", 4, False, 0)])
        self.assertEqual(driver.spec.macros.name_length, 30)
        self.assertEqual(cx.macro_image(Macro("x" * 30, macro.events), qt_tool=True)[0], 30)
        encoded = cx.macro_image(macro, qt_tool=True)
        self.assertEqual(encoded[:31], bytes.fromhex("024142" + "ff" * 28))
        self.assertEqual(encoded[31:], bytes.fromhex("028104000000410400000089"))
        self.assertEqual(cx.decode_macro(encoded, qt_tool=True), macro)
        self.assertEqual(driver._macro_writes(0, macro)[-1][0][5], 3)
        with self.assertRaises(cx.DriverError):
            cx.macro_image(Macro("AB", [MacroEvent("key", 4)]), qt_tool=True)
        # Names are single bytes in the host's local code page (MacroKeyToBuffer
        # copies them; the UI reads QString::fromLocal8Bit): latin-1 keeps every
        # byte of a vendor name intact and re-encodes it exactly.
        accent = cx.macro_image(Macro("é", macro.events), qt_tool=True)
        self.assertEqual(accent[:2], bytes.fromhex("01e9"))
        self.assertEqual(cx.decode_macro(accent, qt_tool=True), Macro("é", macro.events))
        for name in ("line\nbreak", "nul\x00", "del\x7f"):
            raw = cx.macro_image(Macro(name, macro.events), qt_tool=True)
            self.assertEqual(cx.decode_macro(raw, qt_tool=True), Macro(name, macro.events))
        with self.assertRaises(cx.NotSupported):
            cx.macro_image(Macro("Ā", macro.events), qt_tool=True)   # beyond one byte
        # ATK HUB's setMacro always writes the constant name field.
        atk = cx.macro_image(Macro("renamed", macro.events))
        self.assertEqual(atk[:31], cx.MACRO_HEADER)
        self.assertEqual(cx.decode_macro(atk).name, "")
        self.assertIsNone(cx.decode_macro(bytes([4]) + "AB".encode("utf-16-le")
                                          + bytes(25) + encoded[31:]))

    def test_unequal_scroll_pair_delays_stay_raw(self):
        raw = cx.MACRO_HEADER + bytes.fromhex("02060100000506000000142d")
        self.assertIsNone(cx.decode_macro(raw))

    def test_invalid_dpi_light_mode_check_uses_vendor_default(self):
        driver, _, _ = connect("delux-m800-m900-pro-3395", cid=93, mid=1)
        image = factory_image()
        image[0x4c:0x54] = bytes.fromhex("010080d503520154")
        self.assertEqual(driver._decode_led(image)["dpi"].mode, "breathing")

    def test_light_sleep_keeps_sensor_sleep_independent(self):
        driver, old, _ = connect()
        reports = planned(driver, old, lambda c: c.profile().settings.update(sleep=120))
        # ATK HUB setMouseFunction (class at): the whole ten-byte record at
        # 0xa9, unchanged neighbours kept as read. The vendor's own UI also
        # forces the sensor record here; QindaMouse keeps the two independent.
        self.assertEqual([r[3:5] for r in reports], [bytes.fromhex("00a9")])
        self.assertEqual(reports[0][5], 10)
        self.assertEqual(reports[0][6:10], bytes.fromhex("ffffffff"))
        self.assertEqual(reports[0][10:12], cx.field(12))

    def test_independent_source_class_traces(self):
        driver, old, mouse = connect()
        new = old.copy()
        new.profile().settings["lod"] = 2
        self.assertIn(bytes.fromhex(SOURCE_TRACES["lod-2"]["reports"][0]),
                      [s.data for s in driver.plan(old, new) if s.op == "output"])
        new = old.copy()
        new.active_profile = 1
        self.assertEqual([s.data for s in driver.plan(old, new) if s.op == "output"],
                         [bytes.fromhex(SOURCE_TRACES["profile-2"]["reports"][0])])
        self.assertEqual([s.data for s in driver.operation_steps("factory-reset")],
                         [bytes.fromhex(s) for s in SOURCE_TRACES["factory-reset"]["reports"]])
        self.assertEqual(cx.frame(cx.PAIR, data=bytes((2, 11))),
                         bytes.fromhex(SOURCE_TRACES["pair-2-11"]["reports"][0]))

    def test_profiles_are_distinct_and_original_selection_is_restored(self):
        spec = offline_spec(registry.spec("vxe-r1"))
        mouse = CompxMouse(factory_image())
        mouse.active = 2
        mouse.images[1][0:2] = bytes.fromhex("0253")
        driver = CompxDriver(spec, RecordingTransport(mouse), WriteGate({spec.id}))
        old = driver.read()
        self.assertEqual(mouse.active, 2)
        self.assertEqual(old.active_profile, 2)
        self.assertEqual([p.polling for p in old.profiles], [1000, 500, 1000, 1000])
        new = old.copy()
        new.profiles[1].polling = 250
        driver.write(old, new)
        self.assertEqual(mouse.images[1][0:2], bytes.fromhex("0451"))
        self.assertEqual(mouse.images[2][0:2], bytes.fromhex("0154"))
        self.assertEqual(mouse.active, 2)

    def test_read_restores_selector_when_switch_reply_is_lost(self):
        driver, _, mouse = connect()
        exchange = driver._exchange
        def fail_after_select(request):
            reply = exchange(request)
            if request[1] == cx.SET_PROFILE and request[6] == 1:
                raise cx.DriverError("lost selection reply")
            return reply
        with mock.patch.object(driver, "_exchange", side_effect=fail_after_select):
            with self.assertRaisesRegex(cx.DriverError, "lost selection reply"):
                driver.read()
        self.assertEqual(mouse.active, 0)

    def test_setting_limits_and_backup_profile_are_validated(self):
        driver, old, _ = connect()
        new = old.copy()
        new.profile().settings["debounce"] = 256
        with self.assertRaises(cx.DriverError):
            driver.plan(old, new)
        image = driver.backup()
        image["active"] = 255
        with self.assertRaises(cx.DriverError):
            driver.restore(image)

    def test_readable_source_state_supplies_preserved_header_bytes(self):
        driver, config, mouse = connect()
        edited = config.copy()
        edited.profile().polling = 500
        driver.write(config, edited)
        self.assertTrue(mouse.writes)
        self.assertEqual(mouse.mem[0:2], bytes.fromhex("0253"))

    def test_raw_backup_is_inspectable_but_arbitrary_restore_is_refused(self):
        driver, config, mouse = connect()
        original = bytes(mouse.mem)
        image = json.loads(json.dumps(driver.backup()))
        self.assertEqual([bytes.fromhex(p) for p in image["profiles"]], [original] * 4)
        edited = config.copy()
        edited.profile().buttons["left"] = act.make("key", usage=0x04, mods=act.MOD_CTRL)
        edited.profile().dpi = DpiConfig([DpiStage(1200), DpiStage(2400)], 1)
        edited.macros[3] = Macro("x", [MacroEvent("key", 0x1B, True, 3),
                                       MacroEvent("key", 0x1B, False, 3)])
        driver.write(config, edited)
        self.assertNotEqual(bytes(mouse.mem), original)
        before = bytes(mouse.mem)
        with self.assertRaisesRegex(cx.NotSupported, "field-specific restore"):
            driver.restore(image)
        self.assertEqual(bytes(mouse.mem), before)


if __name__ == "__main__":
    unittest.main()
