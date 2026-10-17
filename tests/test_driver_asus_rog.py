"""Offline checks of the asus-rog driver against emulated mice.

rog64: an emulated Gladius II generation mouse on its vendor interface. Output
reports are answered by input reports that echo the command (Protocol.
InterruptTransfer_Read_CBFunc dispatches on those two bytes), with a key-state
report (12 01) slipped in now and then as the real mouse sends one. The
expected packets are the layouts the vendor's Protocol methods build
(GladiusII.dll ChangeKey, SetPerformance, SetEffct, SetCalibration, SetPower,
ChangeProfile, SaveProfile) for the values its pages pass; each expectation
names the method and the page code that supplies the values.

spatha: an emulated Spatha memory behind feature reports 0x0C and 0x10,
loaded with the factory profile the vendor tool ships
(SPATHALib.Properties.Resources._277; ``spatha_profile`` rebuilds its
profiles from those bytes). Expected bytes are SPATHALib.Lib.WriteData's
ProfileData updates for the same choice (with Functions.GetButtonFWKeyCode for
button records and Functions.loadmacrofile for macros).
"""
from __future__ import annotations

import json
import unittest
from collections import deque
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from qindamouse import actions as act
from qindamouse import registry
from qindamouse.driver import DriverError, HidNode, NotSupported, WriteGate
from qindamouse.driver import WriteStep
from qindamouse.drivers.asus_rog import (AsusRogDriver, Rog64Driver, SpathaDriver, rog_packet,
                                         sp_command, sp_macro_image)
from qindamouse.model import DpiConfig, DpiStage, Macro, MacroEvent, ZoneState, default_config
from qindamouse.transport import RecordingTransport

GLADIUS = registry.spec("asus-rog-gladius-ii")
PUGIO = registry.spec("asus-rog-pugio")
PUGIO2 = registry.spec("asus-rog-pugio-ii")
PNK = registry.spec("asus-rog-gladius-ii-origin-pnk")
G2W = registry.spec("asus-rog-gladius-ii-wireless")
CARRY = registry.spec("asus-rog-strix-carry")
SPATHA = registry.spec("asus-rog-spatha")
SPATHA_RF = registry.spec("asus-rog-spatha-wireless")


# --- rog64 -------------------------------------------------------------------

def factory_pages(spec) -> dict[int, list[int]]:
    """Spec-derived simulator setup, not independent vendor-table evidence."""
    pages: dict[int, list[int]] = {}
    for b in spec.buttons:
        keys = pages.setdefault(b.driver.get("page", 0), [0] * 11)
        keys[b.driver["slot"]] = int(b.driver["code"], 16)
    return pages


class RogMouse:
    """The vendor interface of a Gladius II generation mouse: three profiles,
    each with key pages, performance items, lighting areas, calibration and
    power bytes, answering every request with a report that echoes it."""

    def __init__(self, spec=GLADIUS, effects=((3, 4), (2, 4), (5, 4))):
        self.spec = spec
        self.wide = spec.driver.get("lighting", {}).get("format") == "pnk"
        self.factory = factory_pages(spec)
        self.profiles = []
        for effect, brightness in effects:         # Lighting.LoadDefault per profile
            size = 9 if self.wide else 5
            area = [effect, brightness] + ([0, 0xFF, 0, 0, 0, 0, 0] if self.wide
                                            else [0xFF, 0x00, 0x00])
            self.profiles.append({
                "pages": {p: list(k) for p, k in self.factory.items()},
                "perf": [15, 3, 2, 2, 0, 0, 0, 0, 0],
                "zones": [list(area[:size]) for _ in range(3)],
                "tail": [0, 0, 0x64],
                "calibration": [0, 0xFF, 0xFF, 1],   # disabled, distance 1
                "power": [3, 2, 1, 0, 0, 0]})          # battery, sleep ... per model
        self.active = 0
        self.saved = 0
        self.keylog = None
        self.pending: deque[bytes] = deque()
        self.requests: list[bytes] = []
        self.silent = False

    def reply(self, head: bytes, payload: bytes = b"") -> None:
        self.pending.append((head[:4] + payload).ljust(64, b"\x00"))

    def __call__(self, op, arg, length):
        if op == "read":
            return self.pending.popleft() if self.pending else b""
        if op != "output" or self.silent:
            return b""
        assert arg[0] == 0 and len(arg) == 65, "unnumbered 64-byte output report"
        packet = arg[1:]
        self.requests.append(packet)
        p = self.profiles[self.active]
        command = packet[0], packet[1]
        if command == (0x12, 0x00):
            self.reply(packet, b"0195" + bytes((3, 6, self.active, 1, 15)))
        elif command == (0x12, 0x03):        # areas, then direction at 0x14 / 0x20
            body = bytearray(0x1C if self.wide else 0x10)
            size = 9 if self.wide else 5
            for area, zone in enumerate(p["zones"]):
                body[size * area:size * area + size] = bytes(zone)
            body += bytes(p["tail"])
            self.reply(packet, bytes(body))
        elif command == (0x12, 0x04):
            self.reply(packet, b"".join(v.to_bytes(2, "little") for v in p["perf"]))
        elif command == (0x12, 0x05):
            keys = p["pages"][packet[2]]
            self.reply(packet, b"".join(k.to_bytes(2, "little") for k in keys))
        elif command == (0x12, 0x06):
            self.reply(packet, bytes(p["calibration"]))
        elif command == (0x12, 0x07):
            self.reply(packet, bytes(p["power"]))
        elif command == (0x50, 0x02):
            self.active = packet[2]
            self.pending.append(bytes((0x12, 0x01)).ljust(64, b"\x00"))   # key state report
            self.reply(packet)
        elif command == (0x50, 0x03):
            self.saved += 1
            self.reply(packet)
        elif command == (0x51, 0x21):
            source = packet[4] | packet[5] << 8
            for page, factory in self.factory.items():
                if source in factory:
                    p["pages"][page][factory.index(source)] = packet[6] | packet[7] << 8
            self.reply(packet)
        elif command == (0x51, 0x28):
            areas = range(3) if packet[2] == 3 else [packet[2]]
            size = 9 if self.wide else 5
            for area in areas:
                p["zones"][area] = list(packet[4:4 + size])
            p["tail"] = list(packet[4 + size:7 + size])
            self.reply(packet)
        elif command == (0x51, 0x31):
            p["perf"][packet[2]] = packet[4] | packet[5] << 8
            self.reply(packet)
        elif command == (0x51, 0x35):
            if self.spec.driver.get("calibration", {}).get("form") == "distance":
                p["calibration"][0] = packet[4]
            else:
                p["calibration"] = [0 if packet[2] == 0xFF else 1, packet[2], packet[4],
                                    packet[5]]
            self.reply(packet)
        elif command == (0x51, 0x36):
            self.keylog = bytes(packet[4:6])
            self.reply(packet)
        elif command == (0x51, 0x37):
            power = self.spec.driver["power"]
            for item, value in zip(power["set"], packet[4:]):
                if isinstance(item, str):
                    p["power"][power["get"][item] - 4] = value
            self.reply(packet)
        else:
            raise AssertionError(f"unexpected request {packet[:4].hex()}")
        return b""


def rog_driver(spec=GLADIUS, mouse=None, gate=None):
    spec = replace(spec, driver={**spec.driver, "write_verification": {"pending": []}})
    mouse = mouse or RogMouse(spec)
    transport = RecordingTransport(mouse)
    driver = AsusRogDriver(spec, transport, gate or WriteGate({spec.id}))
    driver.timeout_ms = 300
    driver.calibration_ms = 300
    driver.open()
    config = driver.read()
    return driver, config, mouse


def packets(steps) -> list[str]:
    return [s.data[1:13].hex(" ") for s in steps if s.op == "output"]


SAVE = "50 03 00 00 00 00 00 00 00 00 00 00"


class Rog64ReadTests(unittest.TestCase):
    def test_carry_retry_is_explicit_and_waits_500ms(self):
        spec = CARRY
        now = [0.0]
        sends = []
        def responder(op, arg, length):
            if op == "output":
                sends.append(now[0])
            elif op == "read":
                if len(sends) == 2:
                    return bytes.fromhex("12050000").ljust(64, b"\x00")
                now[0] += .25
            return b""
        node = HidNode(b"synthetic", 0x0b05, 0x18b4,
                       report_descriptor=bytes.fromhex("7508954091028102"))
        driver = AsusRogDriver(spec, RecordingTransport(responder), node=node)
        with patch("qindamouse.drivers.asus_rog.time.monotonic", lambda: now[0]):
            driver._request(rog_packet(0x12, 5), timeout_ms=1000)
        self.assertEqual(sends, [0, .5])
        self.assertEqual(AsusRogDriver(spec, RecordingTransport()).resend_ms, 0)

    def test_reads_every_profile_and_restores_the_active_one(self):
        mouse = RogMouse()
        mouse.active = 1
        driver, config, _ = rog_driver(mouse=mouse)
        self.assertIsInstance(driver, Rog64Driver)
        self.assertEqual(mouse.active, 1)
        self.assertEqual(config.active_profile, 1)
        self.assertEqual([r[:3].hex() for r in mouse.requests if r[0] == 0x50],
                         ["500200", "500202", "500201"])
        defaults = {b.id: act.normalize(b.default) for b in GLADIUS.buttons}
        for profile in config.profiles:
            self.assertEqual(profile.buttons, defaults)
            self.assertEqual(profile.dpi.stages, [DpiStage(1600), DpiStage(400)])
            self.assertEqual(profile.polling, 500)
            # Performance.LoadPerformanceSettings: stored 2 = UI 0 = 12 ms; 12 06 disabled
            self.assertEqual(profile.settings, {
                "debounce": 12, "angle-snapping": False, "acceleration": 0,
                "deceleration": 0, "surface": "off", "lod": "middle"})
        self.assertEqual(config.profiles[1].dpi.active, 1)        # device info byte 11
        wave = config.profiles[0].lighting
        self.assertEqual(set(wave), {"logo", "wheel", "underglow"})
        self.assertEqual(wave["wheel"], ZoneState("wave", (0xFF, 0, 0), 100, 50, (),
                                                  "clockwise"))
        self.assertEqual(config.profiles[1].lighting["logo"].mode, "cycle")
        self.assertEqual(config.profiles[2].lighting["logo"].mode, "comet")
        self.assertEqual(config.info["firmware"], "0195")
        self.assertEqual(driver.status(), {"active_profile": 1, "dpi_stage": 1})

    def test_pugio_right_side_codes(self):
        driver, config, mouse = rog_driver(PUGIO)
        self.assertEqual(config.profiles[0].buttons["back-right"], act.make("mouse", button="back"))
        self.assertEqual(config.profiles[0].settings["lod"], "low")    # 12 06 distance 1
        new = config.copy()
        new.profiles[0].buttons["back-right"] = act.make("mouse", button="forward")
        new.profiles[0].buttons["forward-right"] = act.make("disabled")
        new.profiles[0].buttons["back"] = act.make("mouse", button="back")      # unchanged
        self.assertEqual(packets(driver.plan(config, new)),
                         ["51 21 00 00 e1 01 e5 01 00 00 00 00",
                          "51 21 00 00 e2 01 ff 01 00 00 00 00", SAVE])
        driver.write(config, new)
        back = config.copy()
        back.profiles[0].buttons["back-right"] = act.make("mouse", button="back")
        self.assertIn("51 21 00 00 e1 01 e1 01 00 00 00 00", packets(driver.plan(new, back)))
        self.assertEqual(driver.read().profiles[0].buttons["forward-right"],
                         act.make("disabled"))


class Rog64PlanTests(unittest.TestCase):
    def test_buttons_on_the_active_and_another_profile(self):
        driver, config, mouse = rog_driver()
        new = config.copy()
        new.profiles[0].buttons["back"] = act.make("key", usage=0x04)
        new.profiles[0].buttons["dpi-target"] = act.make("disabled")
        new.profiles[0].buttons["forward"] = act.make("consumer", usage=0xCD)
        new.profiles[2].buttons["dpi"] = act.make("scroll", dir="down")
        self.assertEqual(packets(driver.plan(config, new)), [
            "51 21 00 00 e4 01 04 00 00 00 00 00",     # ChangeKey(0x1e4, 'A')
            "51 21 00 00 e5 01 f0 00 00 00 00 00",     # MULTIMEDIA_KEY_CODE play/pause
            "51 21 00 00 e7 01 ff 01 00 00 00 00",     # MOUSE_KEY_CODE disable
            SAVE,                                      # SaveProfile
            "50 02 02 00 00 00 00 00 00 00 00 00",     # ChangeProfile(2)
            "51 21 00 00 e6 01 e9 01 00 00 00 00",
            SAVE,
            "50 02 00 00 00 00 00 00 00 00 00 00"])    # back to the active profile
        driver.write(config, new)
        self.assertEqual(mouse.active, 0)
        self.assertEqual(driver.read(), new)
        shift = config.copy()
        shift.profiles[0].buttons["back"] = act.make("dpi", op="shift", dpi=400)   # = DPI 2
        self.assertIn("51 21 00 00 e4 01 e7 01 00 00 00 00", packets(driver.plan(config, shift)))
        shift.profiles[0].buttons["back"] = act.make("dpi", op="shift", dpi=800)
        with self.assertRaisesRegex(NotSupported, "preset 2"):
            driver.plan(config, shift)
        with self.assertRaisesRegex(NotSupported, "without modifiers"):
            bad = config.copy()
            bad.profiles[0].buttons["back"] = act.make("key", usage=0x04, mods=act.MOD_CTRL)
            driver.plan(config, bad)
        with self.assertRaisesRegex(NotSupported, "cannot store"):
            bad = config.copy()
            bad.macros[0] = object()
            driver.plan(config, bad)

    def test_dpi_and_polling(self):
        driver, config, _ = rog_driver()
        new = config.copy()
        new.profiles[0].dpi = DpiConfig([DpiStage(3200), DpiStage(400)], 0)
        new.profiles[0].polling = 1000
        self.assertEqual(packets(driver.plan(config, new)), [
            "51 31 00 00 1f 00 00 00 00 00 00 00",     # SetPerformance(DPI1, 31): 3200 DPI
            "51 31 02 00 03 00 00 00 00 00 00 00",     # SetPerformance(polling, 3): 1000 Hz
            SAVE])
        pugio, pconfig, _ = rog_driver(PUGIO)
        new = pconfig.copy()
        self.assertEqual(pconfig.profiles[0].dpi.stages, [DpiStage(800), DpiStage(200)])
        new.profiles[0].dpi = DpiConfig([DpiStage(800), DpiStage(7200)], 0)
        self.assertEqual(packets(pugio.plan(pconfig, new))[0],
                         "51 31 01 00 8f 00 00 00 00 00 00 00")     # 7200 / 50 - 1
        for stages in ([DpiStage(1650), DpiStage(400)], [DpiStage(1600)]):
            bad = config.copy()
            bad.profiles[0].dpi = DpiConfig(stages, 0)
            with self.assertRaises((DriverError, NotSupported)):
                driver.plan(config, bad)

    def test_performance_settings(self):
        """Performance.SaveChanged: SetPerformance(3, UI + 2) for the button
        response (12-32 ms), (4, 0 curve / 1 straight), (5, accel), (6, decel)."""
        driver, config, mouse = rog_driver()
        new = config.copy()
        new.profiles[0].settings.update({"debounce": 32, "angle-snapping": True,
                                         "acceleration": 9, "deceleration": 4})
        self.assertEqual(packets(driver.plan(config, new)), [
            "51 31 03 00 07 00 00 00 00 00 00 00",     # 32 ms: UI 5 + 2
            "51 31 04 00 01 00 00 00 00 00 00 00",     # straight
            "51 31 05 00 09 00 00 00 00 00 00 00",
            "51 31 06 00 04 00 00 00 00 00 00 00", SAVE])
        driver.write(config, new)
        self.assertEqual(driver.read().profiles[0].settings, new.profiles[0].settings)
        bad = config.copy()
        bad.profiles[0].settings["debounce"] = 14
        with self.assertRaisesRegex(NotSupported, "12-32 ms in steps of 4"):
            driver.plan(config, bad)
        # Gladius II Wireless angle tuning: SetPerformance(7, -10) as a 16-bit value
        g2w, wconfig, _ = rog_driver(G2W, RogMouse(G2W))
        tuned = wconfig.copy()
        tuned.profiles[1].settings["angle-tuning"] = -10
        self.assertEqual(packets(g2w.plan(wconfig, tuned))[1],
                         "51 31 07 00 f6 ff 00 00 00 00 00 00")
        g2w.write(wconfig, tuned)
        self.assertEqual(g2w.read().profiles[1].settings["angle-tuning"], -10)

    def test_calibration_settings(self):
        """Calibration.SaveChanged: SetCalibration(0, surface, distance) for a
        preset, (0xff, 0xff, 1) when off; the lift-off distance needs a surface."""
        driver, config, mouse = rog_driver()
        new = config.copy()
        new.profiles[0].settings.update({"surface": "balteus-qi", "lod": "high"})
        self.assertEqual(packets(driver.plan(config, new)), [
            "51 35 00 00 0a 02 00 00 00 00 00 00", SAVE])     # Balteus Qi = 0x0a, high = 2
        driver.write(config, new)
        self.assertEqual(driver.read().profiles[0].settings["surface"], "balteus-qi")
        off = new.copy()
        off.profiles[0].settings.update({"surface": "off", "lod": "middle"})
        self.assertEqual(packets(driver.plan(new, off))[0], "51 35 ff 00 ff 01 00 00 00 00 00 00")
        off.profiles[0].settings["lod"] = "high"
        with self.assertRaisesRegex(NotSupported, "choose a surface"):
            driver.plan(new, off)
        manual = config.copy()
        manual.profiles[0].settings["surface"] = "manual"
        with self.assertRaisesRegex(NotSupported, "operation"):
            driver.plan(config, manual)
        # Pugio: surface codes 9/0x0a and distances 1-3 (Pugio.Calibration.SaveChanged)
        pugio, pconfig, _ = rog_driver(PUGIO)
        new = pconfig.copy()
        new.profiles[0].settings.update({"surface": "balteus", "lod": "middle"})
        self.assertEqual(packets(pugio.plan(pconfig, new))[0],
                         "51 35 00 00 0a 02 00 00 00 00 00 00")
        # Pugio II: SetCalibration(distance) = 51 35 00 00 dd
        p2, p2config, _ = rog_driver(PUGIO2, RogMouse(PUGIO2))
        new = p2config.copy()
        new.profiles[0].settings["lod"] = "high"
        self.assertEqual(packets(p2.plan(p2config, new))[0],
                         "51 35 00 00 01 00 00 00 00 00 00 00")

    def test_power_settings(self):
        """Protocol.SetPower: 51 37 00 00 then each model's layout of sleep (0-4,
        ff never), power saving and the battery warning (0-4 for 0-100 %)."""
        p2, config, mouse = rog_driver(PUGIO2, RogMouse(PUGIO2))
        self.assertEqual(config.profiles[0].settings["sleep"], 3)        # 12 07 byte 5 = 2
        self.assertEqual(config.profiles[0].settings["battery-alert"], 25)
        new = config.copy()
        new.profiles[0].settings.update({"sleep": 0, "battery-alert": 50})
        self.assertEqual(packets(p2.plan(config, new))[0],
                         "51 37 00 00 ff 00 02 00 00 00 00 00")      # sleep, saving 0, blink
        p2.write(config, new)
        self.assertEqual(p2.read().profiles[0].settings["sleep"], 0)
        self.assertEqual(p2.status()["battery"], 75)                    # 12 07 byte 4 = 3
        mouse = RogMouse(G2W)
        for p in mouse.profiles:
            p["power"] = [3, 2, 0, 1, 0, 0]          # battery, sleep, pairing, blink
        g2w, wconfig, _ = rog_driver(G2W, mouse)
        new = wconfig.copy()
        new.profiles[0].settings["sleep"] = 10
        self.assertEqual(packets(g2w.plan(wconfig, new))[0],
                         "51 37 00 00 04 00 00 01 00 00 00 00")      # sleep saving 00 blink
        carry, cconfig, _ = rog_driver(CARRY, RogMouse(CARRY))
        new = cconfig.copy()
        self.assertEqual(cconfig.profiles[0].settings["sleep"], 5)       # 12 07 byte 4 = 3
        new.profiles[0].settings["sleep"] = 1
        self.assertEqual(packets(carry.plan(cconfig, new))[0],
                         "51 37 00 00 00 00 00 00 00 00 00 00")

    def test_lighting(self):
        driver, config, mouse = rog_driver()
        new = config.copy()
        new.profiles[1].lighting["logo"] = ZoneState("steady", (0, 0, 0xFF), 75, 50)
        new.profiles[0].lighting = {z: ZoneState("breathing", (1, 2, 3), 100, 50)
                                    for z in ("logo", "wheel", "underglow")}
        new.profiles[2].lighting = {z: ZoneState("wave", (1, 2, 3), 50, 100, (),
                                                 "counterclockwise")
                                    for z in ("logo", "wheel", "underglow")}
        self.assertEqual(packets(driver.plan(config, new)), [
            "51 28 03 00 00 00 01 02 03 00 00 00",     # leaving wave: every area static, off
            "51 28 00 00 01 04 01 02 03 00 00 00",     # each area breathing
            "51 28 01 00 01 04 01 02 03 00 00 00",
            "51 28 02 00 01 04 01 02 03 00 00 00",
            SAVE,
            "50 02 01 00 00 00 00 00 00 00 00 00",
            "51 28 00 00 00 03 00 00 ff 00 00 00",     # logo static 75 %
            SAVE,
            "50 02 02 00 00 00 00 00 00 00 00 00",
            "51 28 03 00 00 00 01 02 03 00 00 00",     # comet -> wave also darkens first
            # wave on area 3 (sync), profile 3's fixed blue, anticlockwise, fast 0x3f
            "51 28 03 00 03 02 00 00 ff 01 00 3f",
            SAVE,
            "50 02 00 00 00 00 00 00 00 00 00 00"])
        driver.write(config, new)
        self.assertEqual(mouse.profiles[0]["zones"][1], [1, 4, 1, 2, 3])
        self.assertEqual(driver.read().profiles[2].lighting["logo"],
                         ZoneState("wave", (0, 0, 0xFF), 50, 100, (), "counterclockwise"))
        comet = driver.read()
        random = comet.copy()
        random.profiles[0].lighting = {z: ZoneState("comet-random", (9, 9, 9), 100, 50, (),
                                                    "clockwise")
                                       for z in ("logo", "wheel", "underglow")}
        self.assertEqual(packets(driver.plan(comet, random))[0],
                         "51 28 03 00 05 04 09 09 09 00 01 00")     # SetEffct(... bRandom)
        driver.write(comet, random)
        self.assertEqual(driver.read().profiles[0].lighting["wheel"].mode, "comet-random")
        mixed = random.copy()
        mixed.profiles[0].lighting["logo"] = ZoneState("comet", (9, 9, 9), 100, 50, (),
                                                       "clockwise")
        with self.assertRaisesRegex(NotSupported, "every zone"):
            driver.plan(random, mixed)
        off = driver.read()
        dark = off.copy()
        dark.profiles[1].lighting["logo"] = ZoneState("off", (1, 2, 3), 100, 50)
        self.assertEqual(packets(driver.plan(off, dark))[1], "51 28 00 00 00 00 01 02 03 00 00 00")

    def test_wide_lighting_and_battery_mode(self):
        """PNK LTD: 9-byte areas with a second breathing colour (SetEffct with
        iNumber 1); Pugio II battery mode is effect 6 with black."""
        pnk, config, mouse = rog_driver(PNK, RogMouse(PNK))
        self.assertEqual(set(config.profiles[0].lighting), {"wheel", "underglow"})
        new = config.copy()
        new.profiles[1].lighting["wheel"] = ZoneState("breathing", (1, 2, 3), 100, 50,
                                                      ((4, 5, 6),))
        self.assertEqual([s.data[1:20].hex(" ") for s in pnk.plan(config, new)
                          if s.op == "output" and s.data[1] == 0x51][0],
                         "51 28 01 00 01 04 01 01 02 03 04 05 06 00 00 00 00 00 00")
        pnk.write(config, new)
        self.assertEqual(pnk.read().profiles[1].lighting["wheel"].colors, ((4, 5, 6),))
        p2, p2config, _ = rog_driver(PUGIO2, RogMouse(PUGIO2, effects=((6, 4), (2, 4),
                                                                       (5, 4))))
        self.assertEqual(p2config.profiles[0].lighting["logo"].mode, "battery")
        new = p2config.copy()
        new.profiles[1].lighting = {z: ZoneState("wave", (1, 1, 1), 100, 0)
                                    for z in ("logo", "wheel", "base")}
        self.assertEqual(packets(p2.plan(p2config, new))[1],
                         "51 28 03 00 03 04 ff 00 ff 00 00 09")      # slow = 9


class Rog64OperationTests(unittest.TestCase):
    def test_manual_calibration(self):
        """Calibration.SetCalibrationThreadProc: 51 35 01 00 ff <distance>, then
        SaveProfile; the mouse answers when calibration is done."""
        driver, config, mouse = rog_driver()
        self.assertEqual([op.id for op in driver.operations()], ["calibrate"])
        count = len(mouse.requests)
        mouse.profiles[0]["calibration"] = [1, 0, 0x0A, 2]       # Balteus Qi, high
        driver.run_operation("calibrate")
        self.assertEqual([r[:6].hex(" ") for r in mouse.requests[count:]],
                         ["12 06 00 00 00 00", "51 35 01 00 ff 02", "50 03 00 00 00 00"])
        self.assertEqual(driver.read().profiles[0].settings["surface"], "manual")
        p2, _, _ = rog_driver(PUGIO2, RogMouse(PUGIO2))
        self.assertEqual(p2.operations(), [])

    def test_host_mode_hooks(self):
        """Protocol.LoadMacroSetting turns key-state reports on (SetKeyLog(0, 1));
        InterruptTransfer_Read_CBFunc reads one byte per button and the wheel."""
        driver, config, mouse = rog_driver()
        self.assertEqual(packets(driver.software_steps(True)),
                         ["51 36 00 00 01 00 00 00 00 00 00 00"])
        self.assertEqual(driver.software_steps(False), [])
        driver.execute(driver.software_steps(True))
        self.assertEqual(mouse.keylog, bytes((1, 0)))
        report = bytearray(64)
        report[:2] = b"\x12\x01"
        report[7] = report[10] = 1                    # back, DPI target
        report[11] = 2                                # wheel down
        state = driver.parse_input(bytes(report))
        self.assertTrue(state["back"] and state["dpi-target"] and state["wheel-down"])
        self.assertFalse(state["left"] or state["forward"] or state["wheel-up"])
        self.assertIsNone(driver.parse_input(bytes(64)))
        pugio, _, _ = rog_driver(PUGIO)
        report = bytearray(64)
        report[:2] = b"\x12\x01"
        report[13] = 1                                # right-side forward (Button 10)
        self.assertTrue(pugio.parse_input(bytes(report))["forward-right"])


class Rog64ModelTests(unittest.TestCase):
    """Every rog64 spec against a spec-derived mouse: round-trip coverage only."""

    def test_every_model_reads_its_defaults_and_rebinds(self):
        for spec in registry.load_specs().values():
            if spec.family != "asus-rog" or spec.driver.get("protocol") != "rog64":
                continue
            with self.subTest(spec=spec.id):
                mouse = RogMouse(spec)
                for p in mouse.profiles:
                    p["perf"] = [3, 7, 15, 31, 3, 2, 0, 0, 0]
                driver, config, _ = rog_driver(spec, mouse)
                self.assertEqual(len(config.profiles), spec.profiles)
                defaults = {b.id: act.normalize(b.default) for b in spec.buttons}
                for action in defaults.values():
                    if action["kind"] == "dpi" and action["op"] == "shift":
                        action["dpi"] = config.profiles[0].dpi.stages[1].x   # DPI preset 2
                self.assertEqual(config.profiles[0].buttons, defaults)
                last = spec.buttons[-1]
                new = config.copy()
                new.profiles[0].buttons[last.id] = act.make("key", usage=0x2C)
                code = int(last.driver["code"], 16)
                self.assertEqual(packets(driver.plan(config, new))[0],
                                 f"51 21 00 00 {code & 0xFF:02x} {code >> 8:02x} 2c 00 00 00 00 00")
                driver.write(config, new)
                self.assertEqual(driver.read().profiles[0].buttons[last.id],
                                 act.make("key", usage=0x2C))

    def test_every_model_writes_its_factory_values(self):
        """Restore factory settings: the spec's factory values plan and write
        cleanly and read back unchanged."""
        for spec in registry.load_specs().values():
            if spec.family != "asus-rog" or spec.driver.get("protocol") != "rog64":
                continue
            with self.subTest(spec=spec.id):
                mouse = RogMouse(spec, effects=((0, 1), (0, 1), (0, 1)))
                driver, config, _ = rog_driver(spec, mouse)
                factory = driver.factory_config()
                factory.info = config.info
                factory.active_profile = config.active_profile
                for p in factory.profiles:
                    if p.dpi:
                        p.dpi.active = 0
                driver.write(config, factory)
                again = driver.read()
                for a, b in zip(again.profiles, factory.profiles):
                    self.assertEqual(a.settings, b.settings)
                    self.assertEqual(a.dpi.stages if a.dpi else None,
                                     b.dpi.stages if b.dpi else None)
                    self.assertEqual(a.polling, b.polling)
                    self.assertEqual({z: s.mode for z, s in a.lighting.items()},
                                     {z: s.mode for z, s in b.lighting.items()})

    def test_model_slots_match_static_vendor_callbacks(self):
        # Independent literal maps from each Protocol.GetKeyInfo_CBFunc and
        # Buttons.ResetKeyChange (M5 uses its ordinary key table/SaveChanged
        # because its reset helper has a separate DPI-code anomaly). Values are
        # page/slot -> factory code. These
        # assertions do not use factory_pages or the spec to build expectations.
        common = {(0, 0): 0x1f0, (0, 1): 0x1f1, (0, 2): 0x1f2,
                  (0, 3): 0x1e4, (0, 4): 0x1e5, (0, 5): 0x1e6}
        compact = {**common, (0, 6): 0x1e8, (0, 7): 0x1e9}
        origin = {**common, (0, 7): 0x1e8, (0, 8): 0x1e9}
        vectors = {
            "asus-rog-gladius-ii": {**origin, (0, 6): 0x1e7},
            "asus-rog-gladius-ii-origin": origin,
            "asus-rog-gladius-ii-origin-cod": origin,
            "asus-rog-gladius-ii-origin-pnk": origin,
            "asus-rog-pugio": {**origin, (0, 9): 0x1e1, (0, 10): 0x1e2},
            "asus-rog-pugio-ii": {**{k: v for k, v in compact.items() if k != (0, 5)},
                                  (1, 0): 0x1e1, (1, 1): 0x1e2},
            "asus-rog-gladius-ii-core": compact,
            "asus-rog-gladius-ii-wireless": compact,
            "asus-rog-strix-impact-ii": {k: v for k, v in compact.items() if k != (0, 5)},
            "asus-rog-strix-carry": compact,
            "asus-tuf-gaming-m5": compact,
            "asus-tuf-gaming-m3": {**common, (0, 6): 0x1e7, (0, 7): 0x1e8, (0, 8): 0x1e9},
        }
        for model, expected in vectors.items():
            with self.subTest(model=model):
                self.assertEqual({(b.driver.get("page", 0), b.driver["slot"]):
                                  int(b.driver["code"], 16) for b in registry.spec(model).buttons},
                                 expected)

    def test_exposed_ui_reset_callchain_operands(self):
        # Literal complete packets from exposed Default/Save handlers. Six use
        # LoadDefaultUI -> SetEffect; Pugio invokes LoadDefault directly. These
        # are static CIL comparisons, not managed execution observations.
        vectors = {
            "asus-rog-gladius-ii": ("9e38", [
                "512803000304ff0000000064", "512803000204ff00ff000000", "5128030005040000ff000000"]),
            "asus-rog-gladius-ii-origin": ("97fc", [
                "512803000304ff0000000064", "512803000204ff00ff000000", "5128030005040000ff000000"]),
            "asus-rog-gladius-ii-origin-cod": ("14030", [
                "512803000104ff6900000000", "512803000204ff00ff000000", "5128030005040000ff010000"]),
            "asus-rog-gladius-ii-origin-pnk": ("14004", [
                "51280300010401d2482d788287000000", "51280300020400ff00ff000000000000", "512803000504000000ff000000010000"]),
            "asus-rog-pugio": ("19c84", [
                "512803000304000000000078", "512803000204000000000000", "5128030005040000ff000000"]),
            "asus-rog-pugio-ii": ("146e4", [
                "512803000304ff0000000007", "512803000204ff00ff000000", "5128030005040000ff000007"]),
            "asus-rog-gladius-ii-wireless": ("14dc4", [
                "512803000204ff0000000000", "512803000104ff00ff000000", "512803000404ff0000000000"]),
        }
        for model, (rva, expected) in vectors.items():
            with self.subTest(model=model, load_default=rva):
                spec = registry.spec(model)
                driver, config, _ = rog_driver(spec, RogMouse(spec, effects=((0, 1),) * 3))
                factory = driver.factory_config()
                for index, packet in enumerate(expected):
                    actual = driver._light_packets(index, config.profiles[index].lighting,
                                                   factory.profiles[index].lighting)
                    self.assertEqual([x[0] for x in actual],
                                     [bytes.fromhex(packet).ljust(64, b"\x00")])
        # Pugio Performance.LoadDefault RVA2796c writes raw0f/03, scale50+50.
        driver, config, _ = rog_driver(PUGIO, RogMouse(PUGIO))
        self.assertEqual([s.x for s in driver.factory_config().profiles[0].dpi.stages], [800, 200])
        changed = DpiConfig([DpiStage(1600), DpiStage(400)])
        self.assertEqual([p for p, _ in driver._dpi_packets(0, changed,
                         driver.factory_config().profiles[0].dpi)],
                         [bytes.fromhex("513100000f00").ljust(64, b"\x00"),
                          bytes.fromhex("513101000300").ljust(64, b"\x00")])
        m5 = registry.spec("asus-tuf-gaming-m5")
        driver, _, _ = rog_driver(m5, RogMouse(m5))
        self.assertEqual(driver._area_packet(0, 0, ZoneState("cycle", (255, 0, 0), 100)),
                         bytes.fromhex("512800000204000000000000").ljust(64, b"\x00"))

    def test_reset_path_retains_seteffect_darkening_except_direct_pugio(self):
        driver, config, _ = rog_driver(GLADIUS)
        factory = driver.factory_config().profiles[0].lighting
        steps = driver._light_packets(0, config.profiles[0].lighting, factory)
        # The live UI first darkens the previous group, then sends its default.
        self.assertEqual([p for p, _ in steps], [
            bytes.fromhex("512803000000ff0000000000").ljust(64, b"\x00"),
            bytes.fromhex("512803000304ff0000000064").ljust(64, b"\x00")])
        driver, config, _ = rog_driver(PUGIO)
        factory = driver.factory_config().profiles[0].lighting
        self.assertTrue(all(state.mode == "custom" for state in factory.values()))
        self.assertEqual([p for p, _ in driver._light_packets(0, config.profiles[0].lighting, factory)],
                         [bytes.fromhex("512803000304000000000078").ljust(64, b"\x00")])
        p2, config, _ = rog_driver(PUGIO2)
        self.assertTrue(all(state.mode == "comet" for state in
                            p2.factory_config().profiles[2].lighting.values()))

    def test_pugio_ii_comet_speed_and_unsupported_choices(self):
        driver, _, _ = rog_driver(PUGIO2, RogMouse(PUGIO2))
        # Lighting.SetEffect RVA1a92c tests Fast twice: low remains0.
        for percent, raw in [(0, 0), (50, 7), (100, 5)]:
            self.assertEqual(driver._area_packet(0, 3, ZoneState("comet", (1, 2, 3), 100, percent)),
                             bytes.fromhex("5128030005040102030000") + bytes([raw]) + bytes(52))
        self.assertNotIn("dpi", PUGIO2.actions)
        self.assertTrue(all("comet-random" not in z.modes for z in PUGIO2.zones))
        self.assertTrue(all("wave" not in z.modes and "comet" not in z.modes for z in G2W.zones))
        with self.assertRaises(NotSupported):
            rog_driver(G2W, RogMouse(G2W))[0]._area_packet(0, 3, ZoneState("comet", (1, 2, 3)))

    def test_tuf_m3_dpi_table(self):
        spec = registry.spec("asus-tuf-gaming-m3")
        driver, config, mouse = rog_driver(spec, RogMouse(spec))
        new = config.copy()
        new.profiles[0].dpi = DpiConfig([DpiStage(5000), DpiStage(6000), DpiStage(7000),
                                         DpiStage(200)], 0)
        self.assertEqual(packets(driver.plan(config, new))[:4], [
            "51 31 00 00 30 00 00 00 00 00 00 00", "51 31 01 00 31 00 00 00 00 00 00 00",
            "51 31 02 00 32 00 00 00 00 00 00 00", "51 31 03 00 00 00 00 00 00 00 00 00"])
        new.profiles[0].dpi.stages[0] = DpiStage(5500)
        with self.assertRaisesRegex(DriverError, "5500"):
            driver.plan(config, new)


class Rog64RecordTests(unittest.TestCase):
    def test_unknown_codes_round_trip(self):
        mouse = RogMouse()
        mouse.profiles[0]["pages"][0][3] = 0x0123              # back: a code no table names
        driver, config, _ = rog_driver(mouse=mouse)
        self.assertEqual(config.profiles[0].buttons["back"], {"kind": "default"})
        new = config.copy()
        new.profiles[0].buttons["forward"] = act.make("mouse", button="left")
        driver.write(config, new)
        self.assertEqual(mouse.profiles[0]["pages"][0][3], 0x0123)
        claimed = new.copy()
        claimed.profiles[0].buttons["back"] = act.make("mouse", button="back")
        self.assertIn("51 21 00 00 e4 01 23 01 00 00 00 00", packets(driver.plan(claimed, new)))

    def test_writes_require_acknowledgements(self):
        driver, config, mouse = rog_driver()
        new = config.copy()
        new.profiles[0].buttons["back"] = act.make("disabled")
        count = len(mouse.requests)
        mouse.silent = True
        with self.assertRaisesRegex(DriverError, "no answer"):
            driver.write(config, new)


# --- spatha ------------------------------------------------------------------

FACTORY_COLORS = ("ff0000", "ff00ff", "0000ff", "00ff00", "ff9600")
PALETTE = bytes.fromhex("ff0000b200438000804300b20000ff0043b200808000b24300ff0043b200"
                        "808000b24300")


def spatha_profile(index: int = 0) -> bytes:
    """Profile ``index`` of SPATHALib.Properties.Resources._277 (the factory image)."""
    block = bytearray(b"\xff" * 0x100)
    block[0x00:0x10] = bytes.fromhex("02008b20202008083232808000000000")
    if index < 5:
        zone = bytes.fromhex("0a7e") + bytes.fromhex(FACTORY_COLORS[index]) * 12
    else:
        zone = bytes.fromhex("057e") + PALETTE
    for at in (0x11, 0x37, 0x5D):
        block[at:at + 38] = zone
    block[0x83:0xC9] = bytes.fromhex(
        "0101000000" "0102000000" "0104000000" "0108000000" "0110000000" "0b00000000"
        "0200260000" "02002e0000" "0200250000" "02002d0000" "0200240000" "0200270000"
        "0000000000" "0001270000")
    block[0xC9:0xD1] = bytes.fromhex("180a1102ffffffff")
    name = f"Profile{index + 1}" if index < 5 else "Default"
    block[0xD1] = 2 * len(name)
    block[0xD2:0xD2 + 2 * len(name)] = name.encode("utf-16-le")
    return bytes(block)


class SpathaMouse:
    """Interface 1, collection 3 of a Spatha: 0x0C commands, 0x10 read data."""

    def __init__(self, active=0):
        self.mem = bytearray(b"\xff" * 0xC000)
        for p in range(6):
            self.mem[0x100 + 0x100 * p:0x200 + 0x100 * p] = spatha_profile(p)
        self.mem[0x19] = 0x60 | active
        self.status = bytes(9)
        self.data = bytes(33)
        self.controls: list[bytes] = []
        self.writes = 0

    def __call__(self, op, arg, length):
        if op == "get-feature":
            return (self.status if arg == 0x0C else self.data)[:length]
        if op != "feature":
            return b""
        assert len(arg) == 9 and arg[0] == 0x0C, "0x0C carries 8 bytes"
        command, address = arg[1], arg[2] | arg[3] << 8
        if command == 0xDB:
            self.data = bytes((0xB0, arg[2], arg[3], 20)) + bytes(self.mem[address:address + 20])
            self.data = self.data.ljust(33, b"\x00")
        elif command == 0xDE:
            self.mem[address] = arg[4]
            self.writes += 1
            self.status = bytes((0xB0,)).ljust(9, b"\x00")
        elif command == 0xDF:
            self.status = bytes((0xB0, 0xC0, arg[2], 0, self.mem[address])).ljust(9, b"\x00")
        elif command == 0xC4:
            self.controls.append(bytes(arg[1:6]))
            self.status = bytes((0xB0, 0, 0, 0, 85)).ljust(9, b"\x00")
        else:
            raise AssertionError(f"unexpected command {arg.hex()}")
        return b""


def spatha_driver(spec=SPATHA, mouse=None, gate=None, node=None):
    spec = replace(spec, driver={**spec.driver, "write_verification": {"pending": []}})
    mouse = mouse or SpathaMouse()
    transport = RecordingTransport(mouse)
    driver = AsusRogDriver(spec, transport, gate or WriteGate({spec.id}), node=node)
    driver.open()
    return driver, driver.read(), mouse, transport


def writes(steps) -> list[tuple[int, int]]:
    return [(s.data[2] | s.data[3] << 8, s.data[4]) for s in steps
            if s.op == "feature" and s.data[1] == 0xDE]


def record(profile: int, index: int) -> int:
    return 0x100 * (profile + 1) + 0x83 + 5 * index


class SpathaTests(unittest.TestCase):
    def test_real_specs_read_without_historical_transport_freeze(self):
        for spec in registry.load_specs().values():
            if spec.family != "asus-rog":
                continue
            with self.subTest(model=spec.id):
                mouse = SpathaMouse() if spec.driver["protocol"] == "spatha" else RogMouse(spec)
                transport = RecordingTransport(mouse)
                driver = AsusRogDriver(spec, transport)
                driver.open()
                self.assertTrue(driver.read().profiles)
                driver.close()
                self.assertNotIn("hardware_transport_pending", spec.driver)
                self.assertNotIn("communication is disabled", spec.notes)

    def test_record_transition_preserves_vendor_unused_slots(self):
        # SPATHALib.Lib.WriteData case43 IL25c7/2654 leaves these slots alone.
        previous = bytes.fromhex("0401020a0a")
        vectors = [
            (act.make("mouse", button="left"), "010100000a"),
            (act.make("consumer", usage=0xcd), "03cd00000a"),
            (act.make("key", usage=4, mods=1), "020104000a"),
            (act.make("key", usage=4, mods=3), "0203040a0a"),
            (act.make("key", usage=4), "0200040000"),
            (act.make("double-click"), "0401020a0a"),
        ]
        for action, expected in vectors:
            with self.subTest(action=action):
                self.assertEqual(SpathaDriver._patch_record(action, previous), bytes.fromhex(expected))
        driver, old, _, _ = spatha_driver()
        image = bytearray(driver.image);image[0x83:0x88] = previous;driver.image = bytes(image)
        old.profiles[0].buttons["left"] = act.make("double-click")
        new = old.copy();new.profiles[0].buttons["left"] = act.make("mouse", button="left")
        self.assertEqual(writes(driver.plan(old, new)), [(0x183, 1), (0x185, 0), (0x186, 0)])

    def test_five_minute_sleep_is_refused_due_to_vendor_inconsistency(self):
        driver, old, _, _ = spatha_driver()
        new = old.copy();new.profiles[0].settings["sleep"] = 5
        with self.assertRaises(NotSupported):
            driver.plan(old, new)

    def test_battery_uses_its_own_host_length_and_delay(self):
        driver, _, _, transport = spatha_driver(SPATHA_RF)
        lengths = []
        original = transport._fn
        def responder(op, arg, length):
            if op == "get-feature":
                lengths.append(length)
            return original(op, arg, length)
        transport._fn = responder;transport.sent.clear()
        self.assertEqual(driver.status()["battery"], 85)
        self.assertEqual(lengths, [33, 9])
        self.assertEqual([int.from_bytes(v, "little") for op, v in transport.sent if op == "delay"],
                         [30, 50])

    def test_pending_metadata_names_actual_unsupported_choice_only(self):
        from qindamouse.verification import pending_features
        from qindamouse.parity import gaps
        for spec in registry.load_specs().values():
            if spec.family != "asus-rog":
                continue
            with self.subTest(model=spec.id):
                expected = ("setting:sleep-5m",) if spec.driver["protocol"] == "spatha" else ()
                self.assertEqual(pending_features(spec), expected)
                self.assertIn("setting:profile-name", gaps(spec))

    def test_static_factory_resource_matches_all_six_profiles(self):
        fixture = json.loads((Path(__file__).parent / "fixtures/asus-rog/spatha-factory-profiles.json").read_text())
        self.assertEqual(fixture["kind"], "static-resource-excerpt")
        for index, expected in enumerate(fixture["profiles"]):
            with self.subTest(profile=index):
                self.assertEqual(spatha_profile(index), bytes.fromhex(expected))
        for spec in (SPATHA, SPATHA_RF):
            driver, _, _, _ = spatha_driver(spec)
            for index, profile in enumerate(driver.factory_config().profiles):
                raw = bytes.fromhex(fixture["profiles"][index])
                for zone, offset in [("side", 0x11), ("wheel", 0x37), ("logo", 0x5D)]:
                    state = driver._decode_zone(index, zone, raw[offset:offset + 38])
                    self.assertEqual(profile.lighting[zone], state)

    def test_macro_alias_conflicts_and_opaque_events(self):
        driver, config, mouse, _ = spatha_driver()
        new = config.copy()
        new.macros = {0: Macro("A", [MacroEvent("key", 4)]),
                      1: Macro("B", [MacroEvent("key", 5)])}
        new.profiles[0].buttons["wheel-up"] = act.make("macro", slot=0)
        new.profiles[1].buttons["left"] = act.make("macro", slot=1)
        with self.assertRaisesRegex(NotSupported, "overlaps.*0x2000"):
            driver.plan(config, new)
        self.assertEqual(mouse.writes, 0)
        new.profiles[1].buttons["left"] = act.make("macro", slot=0)
        steps = writes(driver.plan(config, new))
        addresses = [a for a, _ in steps if 0x2000 <= a < 0x2200]
        self.assertEqual(len(addresses), len(set(addresses)))
        driver.write(config, new)
        again = driver.read()
        edit = again.copy()
        edit.macros[0].events = [MacroEvent("key", 6)]
        driver.plan(again, edit)             # equal aliases change together
        edit.profiles[1].buttons["left"] = act.make("macro", slot=1)
        edit.macros[1] = Macro("Other", [MacroEvent("key", 7)])
        with self.assertRaisesRegex(NotSupported, "overlaps"):
            driver.plan(again, edit)
        for usage in [0x32]:
            with self.assertRaises(NotSupported):
                sp_macro_image(Macro("unsupported", [MacroEvent("key", usage)]), 0)
        # ff is a file sentinel with unproved playback semantics; 32/b2 are
        # absent in Macro.GetKeyScanCode. Both remain raw rather than editable.
        for repeat, event in [(0xff, 4), (0, 0x32)]:
            raw = bytearray(sp_macro_image(Macro("raw", [MacroEvent("key", 4)]), repeat))
            raw[40] = event
            mouse = SpathaMouse()
            mouse.mem[0x83 + 0x100:0x88 + 0x100] = b"\x06\x00\x00\x00\x00"
            mouse.mem[0x800:0x800 + len(raw)] = raw
            d, c, _, _ = spatha_driver(mouse=mouse)
            self.assertEqual(c.profiles[0].buttons["left"], {"kind": "default"})
            self.assertEqual(d.macro_data[0x800], bytes(raw))
            c2 = c.copy();c2.profiles[0].buttons["right"] = act.make("disabled")
            self.assertFalse(any(0x800 <= a < 0xa00 for a, _ in writes(d.plan(c, c2))))

    def test_three_input_limit_and_fresh_calibration_profile(self):
        driver, config, mouse, transport = spatha_driver()
        for action in [act.make("chord", usage=4, usage2=5, usage3=6, mods=1),
                       act.make("key", usage=4, mods=7)]:
            with self.assertRaisesRegex(NotSupported, "three inputs"):
                driver._encode_record(action)
        new = config.copy();new.active_profile = 3
        steps = driver.plan(config, new)
        self.assertEqual([(s.op, s.ms) for s in steps],
                         [("feature", 0), ("delay", 50), ("feature", 0), ("delay", 50)])
        transport.sent.clear()
        driver.write(config, new)
        self.assertEqual(driver.active, 3)
        self.assertEqual([int.from_bytes(data, "little") for op, data in transport.sent if op == "delay"],
                         [30, 50, 50, 50])
        driver.run_operation("calibrate")
        self.assertEqual((mouse.mem[0x4d0], mouse.mem[0x402]), (0, 0x89))
        self.assertEqual(mouse.mem[0x1d0], 0xff)
        mouse.mem[0x19] = 0x65             # profile changed outside the app
        driver.run_operation("calibrate")
        self.assertEqual((mouse.mem[0x6d0], mouse.mem[0x602]), (0, 0x89))

    def test_truncated_memory_and_register_replies_fail_bounded(self):
        # A B0 acknowledgement with matching address but no payload must not
        # turn _read's progress loop into an endless sequence of empty chunks.
        def responder(op, arg, length):
            return bytes.fromhex("b00001") if op == "get-feature" else b""
        spec = replace(SPATHA, driver={**SPATHA.driver, "write_verification": {"pending": []}})
        transport = RecordingTransport(responder)
        driver = AsusRogDriver(spec, transport, WriteGate({spec.id}))
        with self.assertRaisesRegex(DriverError, "not completed"):
            driver._read(0x100, 20)
        self.assertEqual(sum(op == "feature" for op, _ in transport.sent), driver.attempts)
        transport._fn = lambda op, arg, length: bytes.fromhex("b0c019") if op == "get-feature" else b""
        with self.assertRaisesRegex(DriverError, "not completed"):
            driver._register(0x19)

    def test_command_busy_retry_is_bounded(self):
        replies = iter([bytes([0xb1]), bytes([0xb0])])
        lengths = []
        def responder(op, arg, length):
            if op == "get-feature":
                lengths.append(length)
                return next(replies)
            return b""
        driver = AsusRogDriver(replace(SPATHA, driver={**SPATHA.driver, "write_verification": {"pending": []}}),
                               RecordingTransport(responder), WriteGate({SPATHA.id}))
        driver._command(sp_command(0xde, 0, 1, 2))
        self.assertEqual(lengths, [33, 33])  # observed host GetFeature API length
        driver.transport = RecordingTransport(lambda op, arg, length: b"\xb1")
        with self.assertRaisesRegex(DriverError, "not completed"):
            driver._command(sp_command(0xde, 0, 1, 2))
        self.assertEqual(sum(op == "feature" for op, _ in driver.transport.sent), driver.attempts)

    def test_reads_the_factory_profiles(self):
        driver, config, mouse, transport = spatha_driver(mouse=SpathaMouse(active=2))
        self.assertIsInstance(driver, SpathaDriver)
        self.assertEqual(config.active_profile, 2)
        defaults = {b.id: act.normalize(b.default) for b in SPATHA.buttons}
        for index, profile in enumerate(config.profiles):
            self.assertEqual(profile.buttons, defaults)   # wheel down: 00 01 27 00 00
            self.assertEqual(profile.dpi, DpiConfig([DpiStage(1600), DpiStage(400)], 0))
            self.assertEqual(profile.polling, 500)
            # GetbytePerformanceInfo / GetbyteCalibrationInfo / GetbytePowerInfo
            self.assertEqual(profile.settings, {
                "angle-snapping": 0, "surface": "off", "lod": 1, "debounce": 12,
                "acceleration": 0, "deceleration": 0, "sleep": 10, "battery-alert": 20})
        self.assertEqual(config.profiles[0].lighting["logo"],
                         ZoneState("breathing", (0xFF, 0, 0), 100, 50, ((0xFF, 0, 0),)))
        cycle = config.profiles[5].lighting["side"]
        self.assertEqual((cycle.mode, cycle.color, len(cycle.colors)), ("cycle", (255, 0, 0), 11))
        self.assertEqual(mouse.controls[0][:4], bytes((0xC4, 0x14, 0x00, 0x02)))  # session start
        self.assertEqual(mouse.controls[-1][:4], bytes((0xC4, 0x14, 0x00, 0x01)))  # session end
        reads = [d for op, d in transport.sent if op == "feature" and d[1] == 0xDB]
        self.assertEqual((len(reads), reads[0][2:4], reads[-1][2:4]),
                         (77, b"\x00\x01", b"\xf0\x06"))       # 0x0100-0x0703, as the vendor
        _, wireless, _, _ = spatha_driver(SPATHA_RF)
        self.assertEqual(wireless.profiles[0].lighting["logo"].brightness, 50)    # high nibble 7
        self.assertEqual(driver.status(), {"active_profile": 2})

    def test_wheel_records(self):
        """Buttons.SaveChanged binds scroll up (0x1e8) to record 12 and scroll
        down (0x1e9) to record 13; GetButtonFWKeyCode gives 00 00 and 00 01."""
        driver, config, mouse, _ = spatha_driver()
        self.assertEqual(config.profiles[0].buttons["wheel-down"], act.make("scroll", dir="down"))
        new = config.copy()
        new.profiles[0].buttons["wheel-down"] = act.make("key", usage=0x04)
        new.profiles[0].buttons["wheel-up"] = act.make("scroll", dir="down")
        steps = driver.plan(config, new)
        self.assertEqual(writes(steps), [(record(0, 12) + 1, 0x01),
                                         (record(0, 13), 0x02), (record(0, 13) + 1, 0x00),
                                         (record(0, 13) + 2, 0x04)])
        driver.write(config, new)
        self.assertEqual(driver.read(), new)

    def test_button_records(self):
        driver, config, mouse, _ = spatha_driver()
        new = config.copy()
        new.profiles[0].buttons["side-3"] = act.make("key", usage=0x04, mods=act.MOD_CTRL)
        new.profiles[0].buttons["side-1"] = act.make("consumer", usage=0xCD)
        new.profiles[1].buttons["dpi"] = act.make("double-click")
        new.profiles[1].buttons["side-5"] = act.make("chord", usage=0x1E, usage2=0x1F,
                                                     mods=act.MOD_SHIFT)
        steps = driver.plan(config, new)
        rec6, rec4 = record(0, 6), record(0, 4)
        rec5, rec8 = record(1, 5), record(1, 8)
        self.assertEqual(writes(steps), [
            (rec4, 0x03), (rec4 + 1, 0xCD),                 # 03 cd: play/pause (code 0xf0)
            (rec6 + 1, 0x01), (rec6 + 2, 0x04),             # 02 01 04: Ctrl+A
            (0x19, 0x61),                                  # select profile 2 before commit
            (rec5, 0x04), (rec5 + 1, 0x01), (rec5 + 2, 0x02), (rec5 + 3, 0x0A),
            (rec5 + 4, 0x0A),                               # 04 01 02 0a 0a: double click
            (rec8 + 1, 0x02), (rec8 + 2, 0x1E), (rec8 + 3, 0x1F), (0x19, 0x60)])   # 02 02 1e 1f 00
        self.assertEqual([s.data[1:3].hex() for s in steps if s.op == "feature"].count("c400"),
                         4)                   # ENSPATHASetting
        driver.write(config, new)
        self.assertEqual(driver.read(), new)

    def test_dpi_polling_and_lighting(self):
        driver, config, mouse, _ = spatha_driver()
        new = config.copy()
        new.profiles[0].dpi = DpiConfig([DpiStage(3200, 1600), DpiStage(400)], 0)
        new.profiles[0].polling = 2000
        new.profiles[0].lighting["logo"] = ZoneState("steady", (0, 0, 0xFF), 50, 50)
        new.profiles[0].lighting["side"] = ZoneState("random", (0, 0, 0), 25, 50)
        self.assertEqual(writes(driver.plan(config, new)), [
            (0x100, 0x00),                                  # wired polling 2000 Hz
            (0x104, 0x40),                                  # DPI 1 X = 3200 / 50; Y stays
            (0x111, 0x06), (0x112, 0x73),                   # side: random, wired nibble 3
            (0x15D, 0x01), (0x15E, 0x77),                   # logo: static, wired nibble 7
            (0x15F, 0x00), (0x161, 0xFF)])                  # colour 00 00 ff
        rf, rconfig, _, _ = spatha_driver(SPATHA_RF)
        new = rconfig.copy()
        new.profiles[0].polling = 1000
        new.profiles[0].lighting["logo"] = ZoneState("breathing", (0xFF, 0, 0), 100, 50,
                                                     ((0, 0, 0xFF),))
        self.assertEqual(writes(rf.plan(rconfig, new)), [
            (0x15E, 0xEE),                                  # wireless nibble 14
            (0x162, 0x00), (0x164, 0xFF),                   # second breathing colour
            (0x1CC, 0x01)])
        new.profiles[0].polling = 2000
        with self.assertRaisesRegex(NotSupported, "2000 Hz"):
            rf.plan(rconfig, new)
        palette = config.copy()                             # colour cycle: 12 custom colours
        palette.profiles[5].lighting["wheel"] = ZoneState(
            "cycle", (1, 2, 3), 100, 50, tuple((i, i, i) for i in range(11)))
        self.assertEqual(writes(driver.plan(config, palette))[:5],
                         [(0x19, 0x65), (0x639, 0x01), (0x63A, 0x02), (0x63B, 0x03), (0x63C, 0x00)])

    def test_settings(self):
        """Lib.WriteData: 0x11 angle snapping 0x80 + n, 0x13 acceleration low
        nibble / deceleration high nibble, 0x14 response 0x10 + 8 n, 0x30 sleep
        minutes and warning percent, 0x50 surface code + 2 with 0x89 + 3 n."""
        driver, config, mouse, _ = spatha_driver()
        new = config.copy()
        new.profiles[0].settings.update({
            "angle-snapping": 5, "debounce": 32, "acceleration": 3, "deceleration": 7,
            "sleep": 3, "battery-alert": 30, "surface": "balteus-qi", "lod": 8})
        self.assertEqual(writes(driver.plan(config, new)), [
            (0x101, 0x85), (0x102, 0x9F),                   # angle 5; lift-off 8 = 0x89 + 22
            (0x10C, 0x73), (0x1C9, 0x40), (0x1CA, 0x03), (0x1CB, 0x1E),
            (0x1D0, 0x0B)])                                 # Balteus Qi = 9, stored + 2
        driver.write(config, new)
        self.assertEqual(driver.read().profiles[0].settings, new.profiles[0].settings)
        off = new.copy()
        off.profiles[0].settings.update({"surface": "off", "lod": 0})
        self.assertEqual(writes(driver.plan(new, off)), [(0x102, 0x89), (0x1D0, 0xFF)])
        off.profiles[0].settings["lod"] = 3
        with self.assertRaisesRegex(NotSupported, "choose a surface"):
            driver.plan(new, off)

    def test_macros(self):
        """Lib.setMacro: record 06 00 00 00, then the area at 0x0800 + 0x1800 p +
        0x200 r: 00 repeat 00, length, the name 'Macro', events (usage, | 0x80
        released; 01 lo hi delays; modifiers 0x70 + bit)."""
        driver, config, mouse, _ = spatha_driver()
        macro = Macro("Combo", [MacroEvent("key", 0xE1, True), MacroEvent("key", 0x04, True, 20),
                                MacroEvent("key", 0x04, False),
                                MacroEvent("key", 0xE1, False)])
        image = sp_macro_image(macro, 2)
        self.assertEqual(image.hex(), "000200" + "0700" + "0a" +
                         "Macro".encode("utf-16-le").hex() + "00" * 24 +
                         "710401140084f1")
        new = config.copy()
        new.macros[0] = macro
        new.profiles[1].buttons["side-2"] = act.make("macro", slot=0, mode="count", count=3)
        steps = driver.plan(config, new)
        area = 0x0800 + 0x1800 * 1 + 0x200 * 3
        self.assertEqual(writes(steps)[:len(image)], [(area + i, b) for i, b in enumerate(image)])
        self.assertEqual(writes(steps)[len(image):], [(0x19, 0x61), (record(1, 3), 0x06), (record(1, 3) + 1, 0), (0x19, 0x60)])
        driver.write(config, new)
        again = driver.read()
        self.assertEqual(again.profiles[1].buttons["side-2"],
                         act.make("macro", slot=0, mode="count", count=3))
        self.assertEqual([(e.kind, e.code, e.down, e.delay_ms) for e in again.macros[0].events],
                         [(e.kind, e.code, e.down, e.delay_ms) for e in macro.events])
        toggle = again.copy()
        toggle.profiles[1].buttons["side-2"] = act.make("macro", slot=0, mode="toggle")
        with self.assertRaisesRegex(NotSupported, "toggle"):
            driver.plan(again, toggle)
        count = again.copy()
        count.profiles[1].buttons["side-2"] = act.make("macro", slot=0, mode="count", count=255)
        self.assertEqual(writes(driver.plan(again, count)), [(area + 1, 0xFE), (0x19, 0x61), (0x19, 0x60)])
        hold = again.copy()
        hold.profiles[1].buttons["side-2"] = act.make("macro", slot=0, mode="hold")
        with self.assertRaisesRegex(NotSupported, "play once"):
            driver.plan(again, hold)

    def test_calibration_operation(self):
        driver, config, mouse, transport = spatha_driver()
        self.assertEqual([op.id for op in driver.operations()], ["calibrate"])
        driver.run_operation("calibrate")
        self.assertEqual(mouse.controls[-4:], [bytes((0xC4, 4, 0, 0, 0)),
                                               bytes((0xC4, 0, 0, 0, 0)),
                                               bytes((0xC4, 0, 0, 0, 0)),
                                               bytes((0xC4, 4, 1, 0, 0))])
        self.assertEqual((mouse.mem[0x1D0], mouse.mem[0x102]), (0x00, 0x89))
        self.assertEqual(driver.read().profiles[0].settings["surface"], "manual")

    def test_unknown_records_and_profiles(self):
        mouse = SpathaMouse()
        rec7 = record(0, 7)
        mouse.mem[rec7:rec7 + 5] = bytes((0x09, 0, 0, 0, 0x05))     # a record no table names
        driver, config, _, _ = spatha_driver(mouse=mouse)
        self.assertEqual(config.profiles[0].buttons["side-4"], {"kind": "default"})
        new = config.copy()
        new.profiles[0].buttons["side-3"] = act.make("disabled")
        driver.write(config, new)
        self.assertEqual(bytes(mouse.mem[rec7:rec7 + 5]), bytes((0x09, 0, 0, 0, 0x05)))
        claimed = new.copy()                    # the mouse still holds the read record,
        claimed.profiles[0].buttons["side-4"] = act.make("disabled")   # so nothing to write
        self.assertEqual(writes(driver.plan(claimed, new)), [])
        rebound = new.copy()
        rebound.profiles[0].buttons["side-4"] = act.make("disabled")
        driver.write(new, rebound)
        self.assertEqual(bytes(mouse.mem[rec7:rec7 + 5]), bytes((0xFF, 0, 0, 0, 0)))
        self.assertEqual(writes(driver.plan(rebound, new)),       # factory record (key =)
                         [(rec7, 0x02), (rec7 + 2, 0x2E)])
        switch = rebound.copy()
        switch.active_profile = 3
        steps = driver.plan(rebound, switch)
        self.assertEqual([s.data[1:5].hex() for s in steps if s.op == "feature"],
                         ["de190063", "c4070300"])           # Functions.ChangeProfile

    def test_gate_bootloader_and_backup(self):
        node = HidNode(b"/dev/hidraw9", 0x0B05, 0x181C, interface=1, release=0xD000)
        with self.assertRaisesRegex(NotSupported, "bootloader"):
            spatha_driver(node=node)
        driver, config, mouse, transport = spatha_driver()
        original = bytes(mouse.mem[0x100:0x700])
        backup = json.loads(json.dumps(driver.backup()))
        new = config.copy()
        new.profiles[5].buttons["side-8"] = act.make("mouse", button="left")
        driver.write(config, new)
        self.assertNotEqual(bytes(mouse.mem[0x100:0x700]), original)
        driver.restore(backup)
        self.assertEqual(bytes(mouse.mem[0x100:0x700]), original)

    def test_factory_values(self):
        """Restore factory settings writes the image's values back (profile 6:
        colour cycle through the vendor palette)."""
        driver, config, mouse, _ = spatha_driver()
        factory = driver.factory_config()
        self.assertEqual(factory.profiles[5].lighting["logo"].colors[-1], (0xB2, 0x43, 0))
        self.assertEqual(default_config(SPATHA).profiles[1].lighting["side"].color,
                         (0xFF, 0, 0xFF))
        changed = config.copy()
        changed.profiles[0].lighting["logo"] = ZoneState("steady", (1, 1, 1), 25, 50)
        driver.write(config, changed)
        factory.active_profile = changed.active_profile
        steps = driver.plan(changed, factory)
        self.assertIn((0x15D, 0x0A), writes(steps))
        driver.write(changed, factory)
        self.assertEqual(bytes(mouse.mem[0x15D:0x15D + 38]),
                         bytes.fromhex("0a7e") + bytes.fromhex("ff0000") * 2 +
                         bytes(mouse.mem[0x165:0x15D + 38]))

    def test_backup_restores_macro_storage_as_well_as_profile_records(self):
        # Lib.setMacro 0x29464 writes events at 0x0800 + 0x1800*p + 0x200*r,
        # beyond the 0x0100-0x06ff profile image. Include an unknown, unbound
        # record at the far end so a backup cannot silently miss that storage.
        mouse = SpathaMouse()
        mouse.mem[0x9BFD:0x9C00] = bytes.fromhex("102030")
        driver, config, mouse, _ = spatha_driver(mouse=mouse)
        before = bytes(mouse.mem[0x800:0x9C00])
        backup = json.loads(json.dumps(driver.backup()))
        new = config.copy()
        new.macros[0] = Macro("A", [MacroEvent("key", 4, True, 25),
                                     MacroEvent("key", 4, False)])
        new.profiles[0].buttons["side-1"] = act.make("macro", slot=0, mode="once")
        driver.write(config, new)
        self.assertNotEqual(bytes(mouse.mem[0x800:0x9C00]), before)
        driver.restore(backup)
        self.assertEqual(bytes(mouse.mem[0x800:0x9C00]), before)
        self.assertEqual(bytes(mouse.mem[record(0, 4):record(0, 4) + 5]),
                         bytes.fromhex("0110000000"))


class SourceTransportTests(unittest.TestCase):
    def test_rog_uses_descriptor_ids_for_output_and_input_independently(self):
        descriptor = bytes.fromhex("0601ff0901a101850775089540910285098102c0")
        node = HidNode(b"synthetic", 0x0b05, 0x1845, report_ids=(7, 9),
                       report_descriptor=descriptor)
        queue = []
        def responder(op, arg, length):
            if op == "output":
                self.assertEqual((arg[0], len(arg)), (7, 65))
                packet = arg[1:]
                reply = (packet[:4] + b"0195" + bytes((3, 6, 1, 0, 15))).ljust(64, b"\x00")
                queue.extend([bytes((7,)) + reply, bytes((9,)) + reply])
            if op == "read":
                return queue.pop(0) if queue else b""
            return b""
        driver = AsusRogDriver(GLADIUS, RecordingTransport(responder), node=node)
        self.assertEqual(driver.device_info()["active_profile"], 1)
        state = bytes.fromhex("1201000001010101").ljust(64, b"\x00")
        self.assertIsNotNone(driver.parse_input(bytes((9,)) + state))
        self.assertIsNone(driver.parse_input(bytes((7,)) + state))
        ambiguous = replace(node, report_descriptor=b"")
        with self.assertRaisesRegex(NotSupported, "report descriptor"):
            AsusRogDriver(GLADIUS, RecordingTransport(), node=ambiguous).open()

    def test_rog_unnumbered_descriptor_retains_linux_input_body(self):
        node = HidNode(b"synthetic", 0x0b05, 0x1845,
                       report_descriptor=bytes.fromhex("7508954091028102"))
        driver = AsusRogDriver(GLADIUS, RecordingTransport(), node=node)
        self.assertEqual((driver.report_id, driver.input_report_id), (0, 0))
        self.assertEqual(len(driver._frame(rog_packet(0x12, 0))), 65)
        with self.assertRaisesRegex(NotSupported, "unambiguous"):
            AsusRogDriver(GLADIUS, RecordingTransport(),
                          node=replace(node, report_descriptor=bytes.fromhex("7508950891028102")))

    def test_spatha_control_padding_uses_descriptor_not_unsafe_api_length(self):
        node = HidNode(b"synthetic", 0x0b05, 0x181c, interface=1,
                       report_descriptor=bytes.fromhex("850c75089520b1028510b102"))
        transport = RecordingTransport(lambda op, arg, length:
                                       bytes.fromhex("b0c0190060").ljust(length, b"\x00")
                                       if op == "get-feature" else b"")
        driver = AsusRogDriver(SPATHA, transport, node=node)
        driver._session(2, 0)
        packet = next(data for op, data in transport.sent if op == "feature")
        self.assertEqual(packet, bytes.fromhex("0cc414000200").ljust(33, b"\x00"))
        # GetFeature0x20208 returns the host API buffer verbatim, B0 at byte0.
        self.assertEqual(driver._register(0x19), 0x60)
        invalid = replace(node, report_descriptor=bytes.fromhex("850175089520b102"))
        with self.assertRaisesRegex(NotSupported, "0x0c and 0x10"):
            AsusRogDriver(SPATHA, RecordingTransport(), node=invalid)

    def test_selectors_follow_host_lookup_without_inherited_filters(self):
        for spec in registry.load_specs().values():
            if spec.family != "asus-rog":
                continue
            for usb in spec.usb:
                with self.subTest(model=spec.id, pid=usb.pid):
                    if spec.driver["protocol"] == "spatha":
                        self.assertEqual(usb.interface, 1)
                        self.assertIsNone(usb.usage_page)
                    else:
                        self.assertIsNone(usb.interface)
                        self.assertIn(usb.usage_page, (0xff01, 0xff13))
                        self.assertEqual(usb.usage, 1)

    def test_spatha_refreshes_and_selects_each_written_profile(self):
        class ProfileMouse(SpathaMouse):
            def __init__(self):
                super().__init__()
                self.applied = []
            def __call__(self, op, arg, length):
                if op == "feature":
                    if arg[1] == 0xde:
                        address = arg[2] | arg[3] << 8
                        if 0x100 <= address < 0x700:
                            assert (address // 0x100 - 1) == (self.mem[0x19] & 15)
                    if arg[1:3] == b"\xc4\x00":
                        self.applied.append(self.mem[0x19] & 15)
                return super().__call__(op, arg, length)
        mouse = ProfileMouse()
        driver, config, _, transport = spatha_driver(mouse=mouse)
        self.assertEqual(mouse.writes, 0)  # observational load preserves settings
        mouse.mem[0x19] = 0x64            # profile changed outside QindaMouse
        new = config.copy()
        new.profiles[2].polling = 1000
        driver.write(config, new)
        self.assertEqual(mouse.applied, [2, 2])
        self.assertEqual(mouse.mem[0x19], 0x60)
        self.assertEqual(mouse.mem[0x300], 1)
        backup = driver.backup()
        mouse.mem[0x400] = 1
        mouse.applied.clear()
        driver.restore(backup)
        self.assertEqual(mouse.applied, [3, 3])
        self.assertEqual(mouse.mem[0x400], 2)
        self.assertEqual(mouse.mem[0x19], 0x60)


if __name__ == "__main__":
    unittest.main()
