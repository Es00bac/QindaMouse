"""Offline checks of the asus-rog driver against emulated mice.

rog64: an emulated Gladius II / Pugio on its vendor interface. Output reports
are answered by input reports that echo the command (Protocol.
InterruptTransfer_Read_CBFunc dispatches on those two bytes), with a key-state
report (12 01) slipped in now and then as the real mouse sends one. The
expected packets are the layouts the vendor's Protocol methods build
(GladiusII.dll ChangeKey, SetPerformance, SetEffct, ChangeProfile, SaveProfile)
for the values its pages pass.

spatha: an emulated Spatha memory behind feature reports 0x0C and 0x10,
loaded with the factory profile the vendor tool ships
(SPATHALib.Properties.Resources._277; ``spatha_profile`` rebuilds its first
profile from those bytes). Expected button records are
Functions.GetButtonFWKeyCode's output for the same choice.
"""
from __future__ import annotations

import json
import unittest
from collections import deque

from qindamouse import actions as act
from qindamouse import registry
from qindamouse.driver import DriverError, HidNode, NotSupported, WriteBlocked, WriteGate
from qindamouse.drivers.asus_rog import (AsusRogDriver, Rog64Driver, SpathaDriver, rog_packet,
                                         sp_command)
from qindamouse.model import DpiConfig, DpiStage, ZoneState
from qindamouse.transport import RecordingTransport

GLADIUS = registry.spec("asus-rog-gladius-ii")
PUGIO = registry.spec("asus-rog-pugio")
SPATHA = registry.spec("asus-rog-spatha")
SPATHA_RF = registry.spec("asus-rog-spatha-wireless")


# --- rog64 -------------------------------------------------------------------

# Factory codes per reply slot (Buttons.ResetKeyChange with GetKeyInfo_CBFunc's offsets).
GLADIUS_KEYS = [0x1F0, 0x1F1, 0x1F2, 0x1E4, 0x1E5, 0x1E6, 0x1E7, 0x1E8, 0x1E9]
PUGIO_KEYS = [0x1F0, 0x1F1, 0x1F2, 0x1E4, 0x1E5, 0x1E6, 0x0000, 0x1E8, 0x1E9, 0x1E1, 0x1E2]


class RogMouse:
    """Vendor interface of a Gladius II generation mouse with three profiles."""

    def __init__(self, keys, effects=((3, 4), (2, 4), (5, 4))):
        self.factory = list(keys)
        self.profiles = []
        for effect, brightness in effects:         # Lighting.LoadDefault per profile
            zones = [[effect, brightness, 0xFF, 0x00, 0x00] for _ in range(3)]
            self.profiles.append({"keys": list(keys), "perf": [15, 3, 2, 2, 0, 0, 0],
                                  "zones": zones, "tail": [0, 0, 0, 0x64]})
        self.active = 0
        self.saved = 0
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
        elif command == (0x12, 0x03):
            body = bytearray(19)
            for area, zone in enumerate(p["zones"]):
                body[5 * area:5 * area + 5] = bytes(zone)
            body[15:19] = bytes(p["tail"])
            self.reply(packet, bytes(body))
        elif command == (0x12, 0x04):
            self.reply(packet, b"".join(v.to_bytes(2, "little") for v in p["perf"]))
        elif command == (0x12, 0x05):
            self.reply(packet, b"".join(v.to_bytes(2, "little") for v in p["keys"]))
        elif command == (0x50, 0x02):
            self.active = packet[2]
            self.pending.append(bytes((0x12, 0x01)).ljust(64, b"\x00"))   # key state report
            self.reply(packet)
        elif command == (0x50, 0x03):
            self.saved += 1
            self.reply(packet)
        elif command == (0x51, 0x21):
            source = packet[4] | packet[5] << 8
            p["keys"][self.factory.index(source)] = packet[6] | packet[7] << 8
            self.reply(packet)
        elif command == (0x51, 0x28):
            areas = range(3) if packet[2] == 3 else [packet[2]]
            for area in areas:
                p["zones"][area] = list(packet[4:9])
            p["tail"][1:4] = packet[9:12]
            self.reply(packet)
        elif command == (0x51, 0x31):
            p["perf"][packet[2]] = packet[4] | packet[5] << 8
            self.reply(packet)
        else:
            raise AssertionError(f"unexpected request {packet[:4].hex()}")
        return b""


def rog_driver(spec=GLADIUS, mouse=None, gate=None):
    mouse = mouse or RogMouse(GLADIUS_KEYS if spec is GLADIUS else PUGIO_KEYS)
    transport = RecordingTransport(mouse)
    driver = AsusRogDriver(spec, transport, gate or WriteGate({spec.id}))
    driver.timeout_ms = 300
    driver.open()
    config = driver.read()
    return driver, config, mouse


def packets(steps) -> list[str]:
    return [s.data[1:12].hex(" ") for s in steps if s.op == "output"]


class Rog64ReadTests(unittest.TestCase):
    def test_reads_every_profile_and_restores_the_active_one(self):
        mouse = RogMouse(GLADIUS_KEYS)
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
        self.assertEqual(config.profiles[1].dpi.active, 1)        # device info byte 11
        self.assertEqual(config.profiles[0].lighting["logo"],
                         ZoneState("wave", (0xFF, 0, 0), 100, 50))
        self.assertEqual(config.profiles[1].lighting["logo"].mode, "cycle")
        self.assertEqual(config.profiles[2].lighting["logo"].mode, "custom")    # comet
        self.assertEqual(config.info["firmware"], "0195")
        self.assertEqual(driver.status(), {"active_profile": 1, "dpi_stage": 1})

    def test_pugio_right_side_codes(self):
        driver, config, mouse = rog_driver(PUGIO)
        self.assertEqual(config.profiles[0].buttons["back-right"], act.make("mouse", button="back"))
        new = config.copy()
        new.profiles[0].buttons["back-right"] = act.make("mouse", button="forward")
        new.profiles[0].buttons["forward-right"] = act.make("disabled")
        new.profiles[0].buttons["back"] = act.make("mouse", button="back")      # unchanged
        self.assertEqual(packets(driver.plan(config, new)),
                         ["51 21 00 00 e1 01 e5 01 00 00 00", "51 21 00 00 e2 01 ff 01 00 00 00",
                          "50 03 00 00 00 00 00 00 00 00 00"])
        driver.write(config, new)
        back = config.copy()
        back.profiles[0].buttons["back-right"] = act.make("mouse", button="back")
        self.assertIn("51 21 00 00 e1 01 e1 01 00 00 00", packets(driver.plan(new, back)))
        self.assertEqual(driver.read().profiles[0].buttons["forward-right"],
                         act.make("disabled"))


class Rog64PlanTests(unittest.TestCase):
    def test_buttons_on_the_active_and_another_profile(self):
        driver, config, mouse = rog_driver()
        new = config.copy()
        new.profiles[0].buttons["back"] = act.make("key", usage=0x04)
        new.profiles[0].buttons["sniper"] = act.make("disabled")
        new.profiles[0].buttons["forward"] = act.make("consumer", usage=0xCD)
        new.profiles[2].buttons["dpi-up"] = act.make("scroll", dir="down")
        self.assertEqual(packets(driver.plan(config, new)), [
            "51 21 00 00 e4 01 04 00 00 00 00",     # ChangeKey(0x1e4, 'A')
            "51 21 00 00 e5 01 f0 00 00 00 00",     # MULTIMEDIA_KEY_CODE play/pause
            "51 21 00 00 e7 01 ff 01 00 00 00",     # MOUSE_KEY_CODE disable
            "50 03 00 00 00 00 00 00 00 00 00",     # SaveProfile
            "50 02 02 00 00 00 00 00 00 00 00",     # ChangeProfile(2)
            "51 21 00 00 e6 01 e9 01 00 00 00",
            "50 03 00 00 00 00 00 00 00 00 00",
            "50 02 00 00 00 00 00 00 00 00 00"])    # back to the active profile
        driver.write(config, new)
        self.assertEqual(mouse.active, 0)
        self.assertEqual(driver.read(), new)
        shift = config.copy()
        shift.profiles[0].buttons["back"] = act.make("dpi", op="shift", dpi=400)   # = DPI 2
        self.assertIn("51 21 00 00 e4 01 e7 01 00 00 00", packets(driver.plan(config, shift)))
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
            "51 31 00 00 1f 00 00 00 00 00 00",     # SetPerformance(DPI1, 31): 3200 DPI
            "51 31 02 00 03 00 00 00 00 00 00",     # SetPerformance(polling, 3): 1000 Hz
            "50 03 00 00 00 00 00 00 00 00 00"])
        pugio, pconfig, _ = rog_driver(PUGIO)
        new = pconfig.copy()
        self.assertEqual(pconfig.profiles[0].dpi.stages, [DpiStage(800), DpiStage(200)])
        new.profiles[0].dpi = DpiConfig([DpiStage(800), DpiStage(7200)], 0)
        self.assertEqual(packets(pugio.plan(pconfig, new))[0],
                         "51 31 01 00 8f 00 00 00 00 00 00")     # 7200 / 50 - 1
        for stages in ([DpiStage(1650), DpiStage(400)], [DpiStage(1600)]):
            bad = config.copy()
            bad.profiles[0].dpi = DpiConfig(stages, 0)
            with self.assertRaises((DriverError, NotSupported)):
                driver.plan(config, bad)

    def test_lighting(self):
        driver, config, mouse = rog_driver()
        new = config.copy()
        new.profiles[1].lighting["logo"] = ZoneState("steady", (0, 0, 0xFF), 75, 50)
        new.profiles[0].lighting["logo"] = ZoneState("breathing", (1, 2, 3), 100, 50)
        new.profiles[2].lighting["logo"] = ZoneState("wave", (1, 2, 3), 50, 100)
        self.assertEqual(packets(driver.plan(config, new)), [
            "51 28 03 00 00 00 01 02 03 00 00",     # leaving wave: every area static, off
            "51 28 00 00 01 04 01 02 03 00 00",     # logo breathing
            "50 03 00 00 00 00 00 00 00 00 00",
            "50 02 01 00 00 00 00 00 00 00 00",
            "51 28 00 00 00 03 00 00 ff 00 00",     # logo static 75 %
            "50 03 00 00 00 00 00 00 00 00 00",
            "50 02 02 00 00 00 00 00 00 00 00",
            "51 28 03 00 03 02 01 02 03 00 00",     # wave needs area 3 (sync)
            "50 03 00 00 00 00 00 00 00 00 00",
            "50 02 00 00 00 00 00 00 00 00 00"])
        steps = driver.plan(config, new)
        self.assertEqual(steps[7].data[12], 0x3F)   # fast wave (RBtnWaveSpeed_High)
        driver.write(config, new)
        self.assertEqual(mouse.profiles[0]["zones"][1], [0, 0, 1, 2, 3])
        self.assertEqual(driver.read().profiles[2].lighting["logo"],
                         ZoneState("wave", (1, 2, 3), 50, 100))
        off = driver.read()
        dark = off.copy()
        dark.profiles[0].lighting["logo"] = ZoneState("off", (1, 2, 3), 100, 50)
        self.assertEqual(packets(driver.plan(off, dark))[0], "51 28 00 00 00 00 01 02 03 00 00")


class Rog64ModelTests(unittest.TestCase):
    """Every rog64 spec against a mouse holding its factory codes."""

    def test_every_model_reads_its_defaults_and_rebinds(self):
        for spec in registry.load_specs().values():
            if spec.family != "asus-rog" or spec.driver.get("protocol") != "rog64":
                continue
            with self.subTest(spec=spec.id):
                pages = {}
                for b in spec.buttons:
                    keys = pages.setdefault(b.driver.get("page", 0), [0] * 11)
                    keys[b.driver["slot"]] = int(b.driver["code"], 16)
                mouse = PagedMouse(pages)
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
                                 f"51 21 00 00 {code & 0xFF:02x} {code >> 8:02x} 2c 00 00 00 00")
                driver.write(config, new)
                self.assertEqual(driver.read().profiles[0].buttons[last.id],
                                 act.make("key", usage=0x2C))

    def test_tuf_m3_dpi_table(self):
        spec = registry.spec("asus-tuf-gaming-m3")
        driver, config, mouse = rog_driver(spec, PagedMouse({0: [0x1F0, 0x1F1, 0x1F2, 0x1E4, 0x1E5,
                                                                  0x1E6, 0x1E7, 0x1E8, 0x1E9]}))
        new = config.copy()
        new.profiles[0].dpi = DpiConfig([DpiStage(5000), DpiStage(6000), DpiStage(7000),
                                         DpiStage(200)], 0)
        self.assertEqual(packets(driver.plan(config, new))[:4], [
            "51 31 00 00 30 00 00 00 00 00 00", "51 31 01 00 31 00 00 00 00 00 00",
            "51 31 02 00 32 00 00 00 00 00 00", "51 31 03 00 00 00 00 00 00 00 00"])
        new.profiles[0].dpi.stages[0] = DpiStage(5500)
        with self.assertRaisesRegex(DriverError, "5500"):
            driver.plan(config, new)


class PagedMouse(RogMouse):
    """A rog64 mouse whose key info comes in pages (12 05 <page>; Pugio II, Chakram)."""

    def __init__(self, pages):
        super().__init__(pages[0])
        self.factory_pages = {page: list(keys) for page, keys in pages.items()}
        self.pages = [{page: list(keys) for page, keys in pages.items()} for _ in range(3)]
        for p in self.profiles:
            p["perf"] = [3, 7, 15, 31, 3, 2, 0, 0, 0]

    def __call__(self, op, arg, length):
        command = arg[1:3] if op == "output" else b""
        if command == bytes((0x12, 0x05)):
            keys = self.pages[self.active][arg[3]]
        elif command == bytes((0x51, 0x21)):
            source, keys = arg[5] | arg[6] << 8, None
            for page, factory in self.factory_pages.items():
                if source in factory:
                    self.pages[self.active][page][factory.index(source)] = arg[7] | arg[8] << 8
        else:
            return super().__call__(op, arg, length)
        self.requests.append(arg[1:])
        payload = b"".join(k.to_bytes(2, "little") for k in keys) if keys is not None else b""
        self.reply(arg[1:5], payload)
        return b""


class Rog64RecordTests(unittest.TestCase):
    def test_unknown_codes_round_trip(self):
        mouse = RogMouse(GLADIUS_KEYS)
        mouse.profiles[0]["keys"][3] = 0x0123              # back: a code no table names
        driver, config, _ = rog_driver(mouse=mouse)
        self.assertEqual(config.profiles[0].buttons["back"], {"kind": "default"})
        new = config.copy()
        new.profiles[0].buttons["forward"] = act.make("mouse", button="left")
        driver.write(config, new)
        self.assertEqual(mouse.profiles[0]["keys"][3], 0x0123)
        claimed = new.copy()
        claimed.profiles[0].buttons["back"] = act.make("mouse", button="back")
        self.assertIn("51 21 00 00 e4 01 23 01 00 00 00", packets(driver.plan(claimed, new)))

    def test_writes_need_the_opt_in_and_acknowledgements(self):
        driver, config, mouse = rog_driver(gate=WriteGate())
        new = config.copy()
        new.profiles[0].buttons["back"] = act.make("disabled")
        count = len(mouse.requests)
        with self.assertRaises(WriteBlocked):
            driver.write(config, new)
        self.assertEqual(len(mouse.requests), count)
        driver.gate.experimental.add(GLADIUS.id)
        mouse.silent = True
        with self.assertRaisesRegex(DriverError, "no answer"):
            driver.write(config, new)


# --- spatha ------------------------------------------------------------------

def spatha_profile(name: str = "Profile1") -> bytes:
    """Profile 1 of SPATHALib.Properties.Resources._277 (the factory image)."""
    block = bytearray(b"\xff" * 0x100)
    block[0x00:0x10] = bytes.fromhex("02008b20202008083232808000000000")
    zone = bytes.fromhex("0a7e") + bytes.fromhex("ff0000") * 12
    for at in (0x11, 0x37, 0x5D):
        block[at:at + 38] = zone
    block[0x83:0xC9] = bytes.fromhex(
        "0101000000" "0102000000" "0104000000" "0108000000" "0110000000" "0b00000000"
        "0200260000" "02002e0000" "0200250000" "02002d0000" "0200240000" "0200270000"
        "0000000000" "0001270000")
    block[0xC9:0xD1] = bytes.fromhex("180a1102ffffffff")
    block[0xD1] = 2 * len(name)
    block[0xD2:0xD2 + 2 * len(name)] = name.encode("utf-16-le")
    return bytes(block)


class SpathaMouse:
    """Interface 1, collection 3 of a Spatha: 0x0C commands, 0x10 read data."""

    def __init__(self, active=0):
        self.mem = bytearray(b"\xff" * 0x2000)
        for p in range(6):
            self.mem[0x100 + 0x100 * p:0x200 + 0x100 * p] = spatha_profile(f"Profile{p + 1}")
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
            self.controls.append(bytes(arg[1:5]))
            self.status = bytes((0xB0, 0, 0, 0, 85)).ljust(9, b"\x00")
        else:
            raise AssertionError(f"unexpected command {arg.hex()}")
        return b""


def spatha_driver(spec=SPATHA, mouse=None, gate=None, node=None):
    mouse = mouse or SpathaMouse()
    transport = RecordingTransport(mouse)
    driver = AsusRogDriver(spec, transport, gate or WriteGate({spec.id}), node=node)
    driver.open()
    return driver, driver.read(), mouse, transport


def writes(steps) -> list[tuple[int, int]]:
    return [(s.data[2] | s.data[3] << 8, s.data[4]) for s in steps
            if s.op == "feature" and s.data[1] == 0xDE]


class SpathaTests(unittest.TestCase):
    def test_reads_the_factory_profiles(self):
        driver, config, mouse, transport = spatha_driver(mouse=SpathaMouse(active=2))
        self.assertIsInstance(driver, SpathaDriver)
        self.assertEqual(config.active_profile, 2)
        defaults = {b.id: act.normalize(b.default) for b in SPATHA.buttons}
        for profile in config.profiles:
            self.assertEqual(profile.buttons, defaults)
            self.assertEqual(profile.dpi, DpiConfig([DpiStage(1600), DpiStage(400)], 0))
            self.assertEqual(profile.polling, 500)
            self.assertEqual(profile.lighting["logo"],
                             ZoneState("breathing", (0xFF, 0, 0), 100, 50))
        self.assertEqual(mouse.controls[0], bytes((0xC4, 0x14, 0x00, 0x02)))   # session start
        self.assertEqual(mouse.controls[-1], bytes((0xC4, 0x14, 0x00, 0x01)))  # session end
        reads = [d for op, d in transport.sent if op == "feature" and d[1] == 0xDB]
        self.assertEqual((len(reads), reads[0][2:4], reads[-1][2:4]),
                         (77, b"\x00\x01", b"\xf0\x06"))       # 0x0100-0x0703, as the vendor
        _, wireless, _, _ = spatha_driver(SPATHA_RF)
        self.assertEqual(wireless.profiles[0].lighting["logo"].brightness, 50)    # high nibble 7
        self.assertEqual(driver.status(), {"active_profile": 2})

    def test_button_records(self):
        driver, config, mouse, _ = spatha_driver()
        new = config.copy()
        new.profiles[0].buttons["side-4"] = act.make("key", usage=0x04, mods=act.MOD_CTRL)
        new.profiles[0].buttons["side-1"] = act.make("consumer", usage=0xCD)
        new.profiles[1].buttons["dpi-up"] = act.make("double-click")
        steps = driver.plan(config, new)
        rec6, rec4 = 0x100 + 0x83 + 5 * 6, 0x100 + 0x83 + 5 * 4
        rec5 = 0x200 + 0x83 + 5 * 5
        self.assertEqual(writes(steps), [
            (rec4, 0x03), (rec4 + 1, 0xCD),                 # 03 cd: play/pause (code 0xf0)
            (rec6 + 1, 0x01), (rec6 + 2, 0x04),             # 02 01 04: Ctrl+A
            (rec5, 0x04), (rec5 + 1, 0x01), (rec5 + 2, 0x02), (rec5 + 3, 0x0A),
            (rec5 + 4, 0x0A)])                              # 04 01 02 0a 0a: double click
        self.assertEqual([s.data[1:3].hex() for s in steps if s.op == "feature"][-2:],
                         ["c400", "c400"])                   # ENSPATHASetting
        driver.write(config, new)
        self.assertEqual(driver.read(), new)

    def test_dpi_polling_and_lighting(self):
        driver, config, mouse, _ = spatha_driver()
        new = config.copy()
        new.profiles[0].dpi = DpiConfig([DpiStage(3200, 1600), DpiStage(400)], 0)
        new.profiles[0].polling = 2000
        new.profiles[0].lighting["logo"] = ZoneState("steady", (0, 0, 0xFF), 50, 50)
        self.assertEqual(writes(driver.plan(config, new)), [
            (0x100, 0x00),                                  # wired polling 2000 Hz
            (0x104, 0x40),                                  # DPI 1 X = 3200 / 50; Y stays
            (0x15D, 0x01), (0x15E, 0x77),                   # static, wired nibble 7 (50 %)
            (0x15F, 0x00), (0x161, 0xFF)])                  # colour 00 00 ff
        rf, rconfig, _, _ = spatha_driver(SPATHA_RF)
        new = rconfig.copy()
        new.profiles[0].polling = 1000
        new.profiles[0].lighting["logo"] = ZoneState("breathing", (0xFF, 0, 0), 100, 50)
        self.assertEqual(writes(rf.plan(rconfig, new)), [(0x15E, 0xEE), (0x1CC, 0x01)])
        new.profiles[0].polling = 2000
        with self.assertRaisesRegex(NotSupported, "2000 Hz"):
            rf.plan(rconfig, new)

    def test_unknown_records_and_profiles(self):
        mouse = SpathaMouse()
        rec7 = 0x100 + 0x83 + 5 * 7
        mouse.mem[rec7:rec7 + 5] = bytes((0x06, 0, 0, 0, 0x05))     # a macro record
        driver, config, _, _ = spatha_driver(mouse=mouse)
        self.assertEqual(config.profiles[0].buttons["side-5"], {"kind": "default"})
        new = config.copy()
        new.profiles[0].buttons["side-4"] = act.make("disabled")
        driver.write(config, new)
        self.assertEqual(bytes(mouse.mem[rec7:rec7 + 5]), bytes((0x06, 0, 0, 0, 0x05)))
        claimed = new.copy()                    # the mouse still holds the read record,
        claimed.profiles[0].buttons["side-5"] = act.make("disabled")   # so nothing to write
        self.assertEqual(writes(driver.plan(claimed, new)), [])
        rebound = new.copy()
        rebound.profiles[0].buttons["side-5"] = act.make("disabled")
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
        driver, config, mouse, transport = spatha_driver(gate=WriteGate())
        original = bytes(mouse.mem[0x100:0x700])
        backup = json.loads(json.dumps(driver.backup()))
        new = config.copy()
        new.profiles[5].buttons["side-11"] = act.make("mouse", button="left")
        with self.assertRaises(WriteBlocked):
            driver.write(config, new)
        self.assertEqual(mouse.writes, 0)
        driver.gate.experimental.add(SPATHA.id)
        driver.write(config, new)
        self.assertNotEqual(bytes(mouse.mem[0x100:0x700]), original)
        driver.restore(backup)
        self.assertEqual(bytes(mouse.mem[0x100:0x700]), original)


if __name__ == "__main__":
    unittest.main()
