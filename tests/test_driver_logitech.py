"""Offline checks of the Logitech drivers against emulated mice.

``HidppMouse`` answers the subset of HID++ 2.0 the driver uses: Root,
FeatureSet, 0x0003, 0x0005, 0x1004, 0x2201 and 0x8100 with onboard-profile
memory whose sectors carry their CRC, replying in long (0x11) reports the
way G mice do. ``Receiver`` adds the HID++ 1.0 pairing register and routes
device index 1 to a mouse. ``G600Mouse`` holds the G600's feature reports.
Expected bytes follow docs/protocols/logitech.md (Logitech's documents and
the record encoders in Logitech's Onboard Memory Manager and LGS).
"""
from __future__ import annotations

import binascii
import json
import unittest
from dataclasses import replace
from pathlib import Path

from qindamouse import actions as act
from qindamouse import registry
from qindamouse.driver import HidNode, NotSupported, WriteGate, WriteStep
from qindamouse.drivers import hidpp
from qindamouse.drivers.hidpp import HidppDriver, crc16, seal, sealed
from qindamouse.drivers.logitech_g600 import G600Driver
from qindamouse.model import DpiConfig, DpiStage, ZoneState
from qindamouse.transport import RecordingTransport

G502 = registry.spec("logitech-g502-hero")
GPW = registry.spec("logitech-g-pro-wireless")
G305 = registry.spec("logitech-g305")
G600 = registry.spec("logitech-g600")
SECTOR = 255                    # not a multiple of 16: the last read overlaps
FEATURES = [0x0000, 0x0001, 0x0003, 0x0005, 0x1004, 0x2201, 0x8070, 0x8100]
NAME = b"G502 HERO"
# 0x8070 effect information the emulated mouse advertises: (id, caps, period).
ZONE_EFFECTS = {0: [(1, 0x0005, 0), (3, 0x8005, 25), (10, 0x8005, 50)],
                1: [(1, 0x0005, 0), (3, 0x8005, 25), (10, 0x8005, 50)]}
# 0x8071 clusters; effect 4 (colour wave) takes a 16-bit period of quantum 4.
CLUSTER_EFFECTS = {0: [(0, 0x0005, 0), (1, 0x0005, 0), (3, 0x8005, 25), (4, 0x8031, 4),
                       (10, 0x8005, 50)],
                   1: [(0, 0x0005, 0), (1, 0x0005, 0), (3, 0x8005, 25), (4, 0x8031, 4),
                       (10, 0x8005, 50)]}


def record(*b):
    return bytes(b)


def reference_seal(data):
    """Independent stdlib CCITT-FALSE oracle; never use the driver to build
    the sectors the emulated device returns or to accept its writes."""
    return bytes(data[:-2]) + binascii.crc_hqx(data[:-2], 0xFFFF).to_bytes(2, "big")


def reference_sealed(data):
    return len(data) >= 2 and reference_seal(data) == bytes(data)


PROFILE_1 = [record(0x80, 1, 0, 0x01), record(0x80, 1, 0, 0x02), record(0x80, 1, 0, 0x04),
             record(0x80, 1, 0, 0x08), record(0x80, 1, 0, 0x10), record(0x90, 7, 0xFF, 0xFF),
             record(0x90, 4, 0xFF, 0xFF), record(0x90, 3, 0xFF, 0xFF), record(0x90, 0x0A, 0xFF, 0xFF),
             record(0x90, 2, 0xFF, 0xFF), record(0x90, 1, 0xFF, 0xFF)]
PROFILE_2 = list(PROFILE_1)
PROFILE_2[3] = record(0x80, 2, 0x01, 0x04)        # Ctrl+A
PROFILE_2[4] = record(0x80, 3, 0x0C, 0xE9)        # Volume Up: page 0x0C (x8070/x0000)
PROFILE_2[8] = record(0x00, 0x03, 0x00, 0x40)     # a macro at sector 3, offset 0x40


def profile_sector(buttons, rate=1, dpis=(400, 800, 1600, 3200), default=1, name="Profile"):
    data = bytearray(b"\xff" * SECTOR)
    data[0] = rate
    data[1], data[2] = default, 0
    table = b"".join(d.to_bytes(2, "little") for d in dpis).ljust(10, b"\x00")
    data[3:13] = table
    data[0x0D:0x10] = b"\x00\x00\xff"
    data[0x10], data[0x11] = 0, 0
    for n in range(16):
        data[0x20 + 4 * n:0x24 + 4 * n] = buttons[n] if n < len(buttons) else b"\xff" * 4
        data[0x60 + 4 * n:0x64 + 4 * n] = record(0x80, 2, 0, 0x04 + n)   # G-shift layer
    data[0xA0:0xD0] = name.encode("utf-16-le").ljust(0x30, b"\x00")
    data[0xD0:0xDB] = bytes((1, 0xFF, 0, 0, 2, 0, 0, 0, 0, 0, 0))              # logo: red
    data[0xDB:0xE6] = bytes((10, 0, 0xFF, 0, 0x13, 0x88, 0, 0x64, 0, 0, 0))    # breathing
    return reference_seal(bytes(data))


def directory(sectors):
    data = bytearray(b"\xff" * SECTOR)
    for n, sector in enumerate(sectors):
        data[4 * n:4 * n + 4] = bytes((sector >> 8, sector & 0xFF, 1, 0))
    return reference_seal(bytes(data))


def memory(factory=False):
    sectors = {0x0101: profile_sector(PROFILE_1, name="ROM 1"),
               0x0102: profile_sector(PROFILE_1, name="ROM 2"),
               0x0103: profile_sector(PROFILE_1, name="ROM 3")}
    if factory:
        sectors[0x0000] = b"\xff" * SECTOR
    else:
        sectors.update({0x0000: directory([1, 2]), 0x0001: profile_sector(PROFILE_1),
                        0x0002: profile_sector(PROFILE_2, rate=2, dpis=(800, 1600))})
    return sectors


class HidppMouse:
    """A HID++ 2.0 G mouse behind ``RecordingTransport``."""

    def __init__(self, sectors=None, device=0xFF, features=FEATURES, profile_format=2,
                 feature_types=None, sensor_caps=0x03, zone_effects=None, cluster_effects=None):
        self.device = device
        self.features = list(features)
        self.feature_types = dict(feature_types or {})
        self.profile_format = profile_format
        self.sectors = {k: bytearray(v) for k, v in (sectors or memory()).items()}
        self.active = 0x0001 if 0x0001 in self.sectors else 0x0101
        for sector in range(1, 6):
            self.sectors.setdefault(sector, bytearray(b"\xff" * SECTOR))
        self.mode = 1
        self.dpi_index = 1
        self.sensor_caps = sensor_caps       # 0x2202 flags: Y-DPI | LOD by default
        self.zone_effects = zone_effects if zone_effects is not None else ZONE_EFFECTS
        self.cluster_effects = cluster_effects if cluster_effects is not None \
            else CLUSTER_EFFECTS
        self.queue: list[bytes] = []
        self.writing: tuple[int, int, int, bytearray] | None = None
        self.requests: list[bytes] = []

    def __call__(self, op, arg, length):
        if op == "output":
            self.requests.append(bytes(arg))
            reply = self.handle(bytes(arg))
            if reply is not None:
                self.queue.append(reply)
            return b""
        if op == "read":
            return self.queue.pop(0) if self.queue else b""
        raise AssertionError(f"unexpected {op}")

    def handle(self, req: bytes) -> bytes | None:
        if req[1] != self.device:
            return None
        feature, function = req[2], req[3] >> 4
        params = req[4:]

        def ok(payload=b""):
            return bytes((0x11, req[1], req[2], req[3])) + bytes(payload).ljust(16, b"\x00")

        def error(code):
            return bytes((0x11, req[1], 0xFF, req[2], req[3], code)).ljust(20, b"\x00")

        if feature >= len(self.features):
            return error(6)
        fid = self.features[feature]
        if fid == 0x0000:
            if function == 0:
                wanted = params[0] << 8 | params[1]
                return ok(bytes((self.features.index(wanted) if wanted in self.features else 0,
                                 0, 0)))
            return ok(bytes((4, 2, params[2])))                      # HID++ 4.2, echo ping
        if fid == 0x0001:
            if function == 0:
                return ok(bytes((len(self.features) - 1,)))
            fid_n = self.features[params[0]]
            # getFeatureID replies the feature type byte [x0001]: hidden 0x40,
            # engineering 0x20.
            return ok(bytes((fid_n >> 8, fid_n & 0xFF,
                             self.feature_types.get(fid_n, 0), 0)))
        if fid == 0x0003:
            if function == 0:
                return ok(bytes((1, 1, 2, 3, 4, 0, 0x0C, 0xC0, 0x8B, 0, 0, 0, 0, 0, 0)))
            return ok(b"\x00HER\x01\x02\x00\x14\x01\xc0\x8b")
        if fid == 0x0005:
            if function == 0:
                return ok(bytes((len(NAME),)))
            return ok(NAME[params[0]:params[0] + 16])
        if fid == 0x1004:
            return ok(bytes((76, 4, 0, 0, 0, 0)))
        if fid == 0x2201:
            if function == 1:
                return ok(b"\x00\x00\x64\xe0\x32\x64\x00\x00\x00")    # 100-25600 step 50
            return ok(b"\x00\x03\x20\x03\x20")
        if fid == 0x2202:
            return self.extended_dpi(function, params, ok)
        if fid == 0x8061:
            if function in (0, 1):
                return ok(bytes.fromhex("007f"))
            if function == 2:
                return ok(bytes([3]))
            return ok()
        if fid == 0x8070:
            return self.color_effects(function, params, ok, error)
        if fid == 0x8071:
            return self.rgb_effects(function, params, ok, error)
        if fid == 0x8100:
            return self.onboard(function, params, ok, error)
        return error(7)

    def extended_dpi(self, function, p, ok):
        """x2202: fn 1 capabilities, fn 2 the X/Y ranges (Table 5's 13 list
        bytes per reply, 0x0000 ends the list)."""
        if function == 1:
            return ok(bytes((0, 5, self.sensor_caps)))
        if function == 2:
            ranges = {0: [0x0064, 0xE032, 0x6400], 1: [0x0064, 0xE032, 0x6400]}
            data = b"".join(w.to_bytes(2, "big") for w in ranges.get(p[1], ())) + b"\x00\x00"
            chunk = data[p[2] * 13:p[2] * 13 + 13]
            return ok(bytes((0, p[1], p[2])) + chunk.ljust(13, b"\x00"))
        return ok(bytes((0, 5)) + b"\x00\x03\x20\x00\x03\x20\x00\x00\x00\x00\x00\x00\x00\x00")

    @staticmethod
    def _effect_reply(ok, a, b, effects):
        table = effects.get(a, ())
        if b >= len(table):
            return ok(bytes((a, b, 0xFF, 0xFF, 0, 0, 0, 0)))
        effect, caps, period = table[b]
        return ok(bytes((a, b)) + effect.to_bytes(2, "big") + caps.to_bytes(2, "big") +
                  period.to_bytes(2, "big"))

    def color_effects(self, function, p, ok, error):
        """x8070: fn 0 zone count, fn 1 zone info (effectsNumber byte 3),
        fn 2 effect info (id, caps, period in bytes 2-7)."""
        if function == 0:
            return ok(bytes((max(self.zone_effects) + 1, 0, 0)))
        if function == 1:
            return ok(bytes((p[0], 2, 0, len(self.zone_effects.get(p[0], ())), 0)))
        if function == 2:
            return self._effect_reply(ok, p[0], p[1], self.zone_effects)
        return error(7)

    def rgb_effects(self, function, p, ok, error):
        """x8071 getInfo: (FF, FF, 0) the device (cluster count byte 2),
        (cluster, FF, 0) the cluster (effectsNumber byte 4), (cluster, effect, 0)
        the effect (id, caps, period in bytes 2-7)."""
        if function != 0:
            return error(7)
        if p[0] == 0xFF and p[1] == 0xFF:
            return ok(bytes((0xFF, 0xFF, max(self.cluster_effects) + 1, 0, 0, 0, 0, 0)))
        if p[1] == 0xFF:
            return ok(bytes((p[0], 0xFF, 2, 0, len(self.cluster_effects.get(p[0], ())),
                             0, 0, 0)))
        return self._effect_reply(ok, p[0], p[1], self.cluster_effects)

    def onboard(self, function, p, ok, error):
        if function == 0:
            return ok(bytes((1, self.profile_format, 1, 5, 3, 11, 16, 0, SECTOR, 0, 0x02, 0, 0)))
        if function == 1:
            self.mode = p[0]
            return ok(p[:1])
        if function == 2:
            return ok(bytes((self.mode,)))
        if function == 3:
            self.active = p[0] << 8 | p[1]
            return ok(p[:2])
        if function == 4:
            return ok(self.active.to_bytes(2, "big"))
        if function == 5:
            sector, offset = p[0] << 8 | p[1], p[2] << 8 | p[3]
            if sector not in self.sectors or offset + 16 > SECTOR:
                return error(2)
            return ok(self.sectors[sector][offset:offset + 16])
        if function == 6:
            sector, offset, count = p[0] << 8 | p[1], p[2] << 8 | p[3], p[4] << 8 | p[5]
            if sector >= 0x0100 or offset + count > SECTOR:
                return error(2)
            self.writing = (sector, offset, count, bytearray())
            return ok()
        if function == 7:
            self.writing[3].extend(p[:16])
            return ok()
        if function == 8:
            sector, offset, count, data = self.writing
            self.writing = None
            data = bytes(data[:count])
            if not reference_sealed(data):
                return error(4)
            target = self.sectors.setdefault(sector, bytearray(b"\xff" * SECTOR))
            target[offset:offset + count] = data
            return ok()
        if function == 0x0B:
            return ok(bytes((self.dpi_index,)))
        return error(7)


class Receiver:
    """A LIGHTSPEED receiver: pairing register 0xB5 and device index 1 routed on."""

    def __init__(self, wpid: int, mouse: HidppMouse | None = None):
        self.wpid = wpid
        self.mouse = mouse or HidppMouse(device=1)
        self.queue: list[bytes] = []

    def __call__(self, op, arg, length):
        if op == "read":
            return self.queue.pop(0) if self.queue else self.mouse(op, arg, length)
        req = bytes(arg)
        if req[1] == 0xFF and req[2] == 0x83 and req[3] == 0xB5:
            slot = req[4] - 0x20
            if slot == 0:
                self.queue.append(bytes((0x11, 0xFF, 0x83, 0xB5, req[4], 0x47, 8,
                                         self.wpid >> 8, self.wpid & 0xFF, 0, 0, 2)).ljust(20, b"\x00"))
            else:
                self.queue.append(bytes((0x10, 0xFF, 0x8F, 0x83, 0xB5, 3, 0)))
            return b""
        return self.mouse(op, arg, length)


def connect(mouse=None, gate=WriteGate({G502.id}), spec=G502, node=None):
    spec = replace(spec, driver={**spec.driver, "write_verification": {"pending": []}})
    mouse = mouse or HidppMouse()
    transport = RecordingTransport(mouse)
    driver = HidppDriver(spec, transport, gate, node)
    driver.open()
    return driver, driver.read(), mouse, transport


def outputs(steps):
    return [s.data for s in steps if s.op == "output"]


def written_sector(steps):
    """The bytes a planned sector write carries (start, data chunks, end)."""
    chunks = [s.data for s in steps if s.op == "output" and s.data[3] >> 4 == 7]
    start = next(s.data for s in steps if s.op == "output" and s.data[3] >> 4 == 6)
    length = start[8] << 8 | start[9]
    return start[4] << 8 | start[5], b"".join(c[4:20] for c in chunks)[:length]


def write_groups(steps):
    """(sector, data) of every sector write in a plan, in order."""
    groups, current = [], []
    for step in steps:
        if step.op == "output" and step.data[3] >> 4 == 6:
            if current:
                groups.append(written_sector(current))
            current = [step]
        elif current:
            current.append(step)
    if current:
        groups.append(written_sector(current))
    return groups


class FramingTests(unittest.TestCase):
    def test_button_records_match_executed_native_vendor_encoder(self):
        # Genuine p-code output, not a handcrafted expected-byte table. These
        # observations prove records only; transport/save paths have static source proof.
        root = Path(__file__).parent / "fixtures/logitech"
        cases = {"key-left-ctrl-a": act.make("key", usage=4, mods=1),
                 "consumer-play-pause": act.make("consumer", usage=0xCD),
                 "gshift-function": act.make("layer-shift"),
                 "disabled-function": act.make("disabled")}
        for case, action in cases.items():
            with self.subTest(case=case):
                fixture = json.loads((root / f"{case}.json").read_text())
                self.assertEqual(fixture["oracle"]["kind"], "ghidra-pcode-host")
                self.assertEqual(hidpp.encode_button(action),
                                 bytes.fromhex(fixture["observations"][0]["data"]))

    def test_real_specs_have_no_hardware_transport_freeze(self):
        for spec in registry.load_specs().values():
            if spec.family.startswith("logitech"):
                with self.subTest(model=spec.id):
                    self.assertNotIn("hardware_transport_pending", spec.driver)
                    self.assertNotIn("writes remain unavailable", spec.notes)
                    self.assertNotIn("communication is disabled", spec.notes)

    def test_short_long_and_very_long_requests(self):
        self.assertEqual(hidpp.frame(0xFF, 0, 1, b"\x00\x00\x5a"),
                         bytes.fromhex("10ff001d00005a"))
        self.assertEqual(len(hidpp.frame(1, 9, 7, bytes(16))), 20)
        self.assertEqual(hidpp.frame(1, 9, 7, b"", report_ids=(0x11,))[:4], bytes.fromhex("1101097d"))
        self.assertEqual(len(hidpp.frame(1, 9, 7, bytes(20), report_ids=(0x10, 0x11, 0x12))), 64)

    def test_replies_and_both_error_formats(self):
        request = hidpp.frame(0xFF, 5, 3, b"\x01")
        self.assertEqual(hidpp.reply_to(request, bytes.fromhex("11ff053d") + b"\x07" * 16)[:1], b"\x07")
        self.assertIsNone(hidpp.reply_to(request, bytes.fromhex("11ff0500") + bytes(16)))  # event
        with self.assertRaises(hidpp.HidppError) as caught:
            hidpp.reply_to(request, bytes.fromhex("11ffff053d02") + bytes(14))
        self.assertEqual((caught.exception.code, caught.exception.version), (2, 20))
        register = hidpp.register_request(0xFF, 0x83, 0xB5, b"\x21")
        with self.assertRaises(hidpp.HidppError) as caught:
            hidpp.reply_to(register, bytes.fromhex("10ff8f83b50300"))
        self.assertEqual((caught.exception.code, caught.exception.version), (3, 10))

    def test_crc_is_ccitt_false_big_endian_at_the_end(self):
        self.assertEqual(crc16(b"123456789"), 0x29B1)
        data = seal(b"\x01\x02\x03\x00\x00")
        self.assertEqual(data[-2:], bytes.fromhex("adad"))  # independent CCITT-FALSE vector
        self.assertTrue(reference_sealed(data))
        self.assertFalse(sealed(data[:-1] + b"\x00"))

    def test_dpi_list_and_battery_tables(self):
        self.assertEqual(hidpp.dpi_values([0x0064, 0xE032, 0x6400, 0]), ([], [(100, 50, 25600)]))
        self.assertEqual(hidpp.dpi_values([400, 800, 0, 1600]), ([400, 800], []))
        self.assertEqual(hidpp.voltage_percent(4186), 100)
        self.assertEqual(hidpp.voltage_percent(3811), 50)
        self.assertEqual(hidpp.voltage_percent(3400), 0)


class ReadTests(unittest.TestCase):
    def test_discovery_identity_and_battery(self):
        driver, config, mouse, _ = connect()
        self.assertEqual(driver.state.features[0x8100], 7)
        self.assertEqual(config.info["device_name"], "G502 HERO")
        self.assertEqual(config.info["firmware"], "HER01.02 B0014")
        self.assertEqual(config.info["sensor_dpi"], "100-25600 step 50")
        self.assertEqual(driver.status(), {"battery": 76, "charging": False,
                                           "active_profile": 0, "dpi_stage": 1})

    def test_profiles_decode(self):
        _, config, _, _ = connect()
        self.assertEqual(len(config.profiles), 2)
        one, two = config.profiles
        self.assertEqual(one.buttons["left"], act.make("mouse", button="left"))
        self.assertEqual(one.buttons["sniper"]["op"], "shift")
        self.assertEqual(one.buttons["sniper"]["dpi"], 400)          # the shift stage's DPI
        self.assertEqual(one.buttons["tilt-left"], act.make("scroll", dir="left"))
        self.assertEqual(one.buttons["profile"], act.make("profile", op="cycle"))
        self.assertEqual([s.x for s in one.dpi.stages if s.enabled], [400, 800, 1600, 3200])
        self.assertEqual((one.dpi.active, one.polling), (1, 1000))
        self.assertEqual(one.lighting["logo"], ZoneState("steady", (255, 0, 0), 100, 50))
        self.assertEqual(one.lighting["strip"].mode, "breathing")
        self.assertEqual(two.buttons["back"], act.make("key", usage=0x04, mods=act.MOD_CTRL))
        self.assertEqual(two.buttons["forward"], act.make("consumer", usage=0xE9))
        self.assertEqual(two.buttons["profile"], {"kind": "default"})     # a macro, kept raw
        self.assertEqual((two.polling, [s.x for s in two.dpi.stages if s.enabled]), (500, [800, 1600]))

    def test_last_chunk_reads_the_sector_tail(self):
        _, _, mouse, _ = connect()
        index = mouse.features.index(0x8100)
        reads = [r for r in mouse.requests if r[2] == index and r[3] >> 4 == 5
                 and r[4:6] == b"\x00\x01"]
        self.assertEqual([r[6] << 8 | r[7] for r in reads][-2:], [224, 239])
        self.assertEqual(reads[0][8], 0x10)

    def test_factory_fresh_mouse_reads_its_rom_profiles(self):
        driver, config, _, _ = connect(HidppMouse(memory(factory=True)))
        self.assertEqual([s.sector for s in driver.state.slots], [0x0101, 0x0102, 0x0103])
        self.assertEqual(config.active_profile, 0)
        self.assertIn("ROM", config.info["profiles"])


class PlanTests(unittest.TestCase):
    def plan(self, edit, mouse=None):
        driver, config, mouse, transport = connect(mouse)
        new = config.copy()
        edit(new)
        sent = len(transport.sent)
        steps = driver.plan(config, new)
        self.assertEqual(len(transport.sent), sent, "plan must not do I/O")
        return driver, config, new, steps, mouse

    def test_button_edit_rewrites_its_profile_sector(self):
        driver, _, _, steps, _ = self.plan(
            lambda c: c.profiles[0].buttons.__setitem__("back", act.make("key", usage=0x1E,
                                                                          mods=act.MOD_SHIFT)))
        start = outputs(steps)[0]
        self.assertEqual(start[:4], bytes((0x11, 0xFF, 7, 0x6D)))        # 0x8100 fn 6, swid 0xD
        self.assertEqual(start[4:10], bytes.fromhex("0001 0000 00ff"))
        self.assertEqual(outputs(steps)[-1][:4], bytes((0x10, 0xFF, 7, 0x8D)))   # end write
        self.assertEqual(len(outputs(steps)), 1 + 16 + 1)
        sector, data = written_sector(steps)
        self.assertEqual(sector, 1)
        self.assertEqual(data[0x2C:0x30], bytes.fromhex("8002021e"))
        self.assertTrue(reference_sealed(data))
        original = bytearray(driver.state.slots[0].data)
        original[0x2C:0x30] = data[0x2C:0x30]
        self.assertEqual(data[:-2], bytes(original[:-2]))               # nothing else changed

    def test_dpi_polling_and_lighting_edits(self):
        def edit(c):
            c.profiles[0].dpi = DpiConfig([DpiStage(1200), DpiStage(2400), DpiStage(4800)], 2)
            c.profiles[0].buttons["sniper"] = act.make("dpi", op="shift", dpi=1200)
            c.profiles[0].polling = 250
            c.profiles[0].lighting["logo"] = ZoneState("cycle", (0, 0, 0), 80, 50)
        _, _, _, steps, _ = self.plan(edit)
        _, data = written_sector(steps)
        self.assertEqual(data[0], 4)                                   # 4 ms
        self.assertEqual(data[1], 2)                                   # default stage 3
        self.assertEqual(data[3:13], bytes.fromhex("b004 6009 c012 0000 0000"))
        self.assertEqual(data[0xD0], 3)                                # colour cycle
        # speed 50 is 10596 ms by QindaMouse's scale, snapped onto the 25 ms
        # effectPeriod the mouse reports (x8070 getZoneEffectInfo, Table 7).
        self.assertEqual(data[0xD6] << 8 | data[0xD7], 10600)
        self.assertEqual(data[0xD8], 80)

    def test_active_profile_and_mode(self):
        driver, _, _, steps, _ = self.plan(lambda c: setattr(c, "active_profile", 1))
        self.assertEqual(outputs(steps), [bytes.fromhex("10ff073d000200")])

    def test_unknown_records_and_unsupported_edits(self):
        driver, config, _, _ = connect()
        new = config.copy()
        new.profiles[1].buttons["left"] = act.make("mouse", button="right")
        _, data = written_sector(driver.plan(config, new))
        self.assertEqual(data[0x40:0x44], PROFILE_2[8])                # the macro stays
        self.assertEqual(data[0x60:0x64], record(0x80, 2, 0, 0x04))    # G-shift layer stays
        new = config.copy()
        new.profiles[0].buttons["left"] = act.make("double-click")
        with self.assertRaises(hidpp.NotSupported):
            driver.plan(config, new)

    def test_g_shift_layer_and_function_records(self):
        # OMM HIDProfile.populateFields/OnAssignmentChanged selects the
        # separate G-shift component at 0x60. Native codec 0x18006d280 stores
        # behavior 0x90 + FUNCTION_OPCODES; bytes 2-3 remain ff.
        driver, config, _, _ = connect()
        self.assertEqual(config.profiles[0].buttons["left@shift"],
                         act.make("key", usage=4))
        new = config.copy()
        new.profiles[0].buttons["left@shift"] = act.make("key", usage=0x05, mods=2)
        new.profiles[0].buttons["back"] = act.make("layer-shift")
        new.profiles[0].buttons["dpi-up"] = act.make("dpi", op="default")
        _, data = written_sector(driver.plan(config, new))
        self.assertEqual(data[0x60:0x64], bytes.fromhex("80020205"))
        self.assertEqual(data[0x2C:0x30], bytes.fromhex("900bffff"))
        self.assertEqual(data[0x3C:0x40], bytes.fromhex("9006ffff"))
        self.assertEqual(data[0x20:0x24], bytes.fromhex("80010001"))

    def test_media_and_no_action_follow_omm_assignment_encoding(self):
        # OMM Assignment.onKeyPressCallback IL_0251-025f combines page 0x0c
        # and usage before native encoder 0x18006d280 writes the word BE.
        _, _, _, steps, _ = self.plan(
            lambda c: c.profiles[0].buttons.update({
                "back": act.make("consumer", usage=0xCD),
                "forward": act.make("disabled")}))
        _, data = written_sector(steps)
        self.assertEqual(data[0x2C:0x34], bytes.fromhex("80030ccd9000ffff"))

    def test_disabling_profiles_keeps_one_enabled_and_writes_directory(self):
        driver, config, _, _ = connect()
        new = config.copy()
        new.profiles[1].settings["profile-enabled"] = False
        sector, data = written_sector(driver.plan(config, new))
        self.assertEqual(sector, 0)
        self.assertEqual(data[:8], bytes.fromhex("0001010000020000"))
        new.profiles[0].settings["profile-enabled"] = False
        with self.assertRaisesRegex(NotSupported, "at least one"):
            driver.plan(config, new)

    def test_angle_snapping_edits_its_stored_component(self):
        # OMM component table 0x1800ea2b0: format 1-5 ANGLE_SNAPPING
        # follows POWER_MODE at 0x11 and is a single boolean byte.
        spec = registry.spec("logitech-g403")
        driver, config, _, _ = connect(spec=spec, gate=WriteGate({spec.id}))
        self.assertIs(config.profiles[0].settings["angle-snapping"], False)
        new = config.copy()
        new.profiles[0].settings["angle-snapping"] = True
        _, data = written_sector(driver.plan(config, new))
        self.assertEqual(data[0x11], 1)
        self.assertEqual(data[0x10], config.profiles[0].settings.get("power-mode", 0))

    def test_rom_profile_edit_takes_a_free_user_sector(self):
        # A factory-fresh mouse: every slot is ROM-backed, so no user sector
        # is occupied and the edit takes the lowest one, then rewrites the
        # directory to it (the vendor write path: sector + ProfileDirectory).
        _, _, _, steps, _ = self.plan(
            lambda c: c.profiles[1].buttons.__setitem__("left", act.make("disabled")),
            HidppMouse(memory(factory=True)))
        starts = [s.data[4:6] for s in steps if s.op == "output" and s.data[3] >> 4 == 6]
        self.assertEqual(starts, [b"\x00\x01", b"\x00\x00"])            # user sector 1, directory


class WriteTests(unittest.TestCase):
    def test_supported_plan_is_available_for_decoded_logitech_mice(self):
        driver, config, _, _ = connect(gate=WriteGate())
        new = config.copy()
        new.profiles[0].polling = 500
        self.assertTrue(driver.plan(config, new))

    def test_write_lands_in_memory_and_reads_back(self):
        driver, config, mouse, _ = connect()
        new = config.copy()
        new.profiles[0].buttons["dpi-up"] = act.make("consumer", usage=0xCD)
        new.profiles[0].polling = 125
        new.active_profile = 1
        driver.write(config, new)
        self.assertTrue(reference_sealed(bytes(mouse.sectors[1])))
        self.assertEqual(mouse.active, 2)
        again = HidppDriver(driver.spec, RecordingTransport(mouse), WriteGate({G502.id}))
        again.open()
        self.assertEqual(again.read().profiles[0].buttons["dpi-up"], act.make("consumer", usage=0xCD))
        self.assertEqual(driver.plan(new, new), [])

    def test_factory_mouse_write_and_backup(self):
        driver, config, mouse, _ = connect(HidppMouse(memory(factory=True)))
        backup = driver.backup()
        self.assertEqual(sorted(backup["sectors"]), ["0101", "0102", "0103"])
        new = config.copy()
        new.profiles[0].polling = 500
        driver.write(config, new)
        self.assertEqual(hidpp.parse_directory(bytes(mouse.sectors[0]))[0][0], 1)
        self.assertEqual(mouse.sectors[1][0], 2)
        self.assertEqual(driver.state.slots[0].sector, 1)


    def test_firmware_update_is_never_sent(self):
        driver, _, _, transport = connect(HidppMouse(features=FEATURES + [0x00C0, 0x00D0]))
        dfu = driver.state.features[0x00D0]
        sent = len(transport.sent)
        with self.assertRaises(NotSupported):
            driver._call(0x00C0, 0)
        with self.assertRaises(NotSupported):
            driver.execute([WriteStep("output", hidpp.frame(0xFF, dfu, 0), "firmware")])
        self.assertEqual(len(transport.sent), sent)
        # A G502 HERO or G203 in its bootloader is never matched.
        nodes = [HidNode(b"/dev/hidraw3", 0x046D, pid) for pid in (0xAAE6, 0xAAC7)]
        self.assertEqual(registry.match(nodes), [])


class ExtendedProfileTests(unittest.TestCase):
    def test_format_seven_dpi_lod_rates_and_bunny_hopping(self):
        # Native component builder 0x1800ea780: X/Y/LOD entries start at 4,
        # wireless/wired rate indexes are 0/1, and format7 adds bunny at0x25.
        # OMM InitializeDPI and set_BunnyHopping specify LOD1-3 and 10ms units.
        raw = bytearray(b"\xff" * SECTOR)
        raw[0:4] = bytes((3, 2, 1, 0))
        raw[4:29] = bytes.fromhex("9001200301 2003400602") + bytes(15)
        raw[0x21:0x27] = bytes.fromhex("000000000005")
        raw[0x25] = 20
        raw[0x30:0x34] = bytes.fromhex("80010001")
        raw[0x70:0x74] = bytes.fromhex("80020004")
        sectors = {0: directory([1]), 1: reference_seal(bytes(raw))}
        mouse = HidppMouse(sectors, profile_format=7,
                           features=FEATURES + [0x8061, 0x2202], sensor_caps=0x03)
        spec = registry.spec("logitech-pro-x-superlight-2")
        driver, config, _, _ = connect(mouse, WriteGate({spec.id}), spec)
        p = config.profiles[0]
        self.assertEqual([s for s in p.dpi.stages if s.enabled], [DpiStage(400, 800), DpiStage(800, 1600)])
        self.assertEqual((p.polling, p.settings["polling-wired"], p.settings["lod"],
                          p.settings["lod-shift"], p.settings["bunny-hopping"]),
                         (1000, 500, 2, 1, 200))
        new = config.copy()
        new.profiles[0].polling = 2000
        new.profiles[0].settings.update({"polling-wired": 250, "lod": 3,
                                         "lod-shift": 2, "bunny-hopping": 300})
        _, data = written_sector(driver.plan(config, new))
        self.assertEqual(data[:2], bytes((4, 1)))
        self.assertEqual(data[4:14], bytes.fromhex("9001200302 2003400603"))
        self.assertEqual(data[0x25], 30)
        self.assertEqual(data[0x70:0x74], bytes.fromhex("80020004"))

    def test_mode_masks_and_host_button_spy(self):
        class ModeMouse(HidppMouse):
            def handle(self, req):
                if req[2] < len(self.features) and self.features[req[2]] == 0x8090:
                    return bytes((0x11, req[1], req[2], req[3], 0, 5)).ljust(20, b"\x00")
                return super().handle(req)
        mouse = ModeMouse(features=FEATURES + [0x8090, 0x8110])
        spec = registry.spec("logitech-pro-x-superlight-2")
        driver, config, _, _ = connect(mouse, WriteGate({spec.id}), spec)
        self.assertEqual(config.settings["lightforce-mode"], "hybrid")
        self.assertEqual(config.settings["surface-mode"], "off")
        new = config.copy()
        new.settings.update({"lightforce-mode": "optical", "surface-mode": "on"})
        reports = outputs(driver.plan(config, new))
        self.assertEqual([r[:8].hex() for r in reports],
                         ["11ff081d00000001", "11ff081d00020006"])
        # G HUB startSpy/stopSpy builders0x141da3390/0x141866e60; OMM
        # mouse-button status decoder0x18018b38f uses a big-endian mask.
        self.assertEqual([s.data.hex() for s in driver.software_steps(True)],
                         ["10ff071d020000", "10ff091d000000"])
        self.assertEqual([s.data.hex() for s in driver.software_steps(False)],
                         ["10ff092d000000", "10ff071d010000"])
        state = driver.parse_input(bytes.fromhex("11ff09000009") + bytes(14))
        self.assertTrue(state["left"])
        self.assertTrue(state["back"])
        self.assertFalse(state["right"])


class ReceiverTests(unittest.TestCase):
    NODE = HidNode(b"/dev/hidraw7", 0x046D, 0xC539, interface=2,
                   usages=((0xFF00, 0x01), (0xFF00, 0x02)), report_ids=(0x10, 0x11))

    def test_real_spec_reads_vendor_reference_simulator_without_freeze(self):
        transport = RecordingTransport(HidppMouse())
        driver = HidppDriver(G502, transport)
        driver.open()
        self.assertTrue(transport.opened)
        self.assertEqual(driver.read().info["device_name"], "G502 HERO")
        driver.close()
        transport = RecordingTransport(G600Mouse())
        driver = G600Driver(G600, transport)
        driver.open()
        self.assertEqual(len(driver.read().profiles), 3)
        driver.close()

    def test_probe_returns_the_paired_model_only(self):
        specs = {s.id: s for s in (G305, GPW, G502)}
        found = registry.match([self.NODE], specs,
                               opener=lambda node: RecordingTransport(Receiver(0x4079)))
        self.assertEqual([s.id for s, _ in found], [GPW.id])

    def test_open_addresses_the_paired_device_index(self):
        driver, config, mouse, _ = connect(Receiver(0x4079), WriteGate({GPW.id}), GPW, self.NODE)
        self.assertEqual(driver.channel.device, 1)
        self.assertEqual(config.info["device_name"], "G502 HERO")
        with self.assertRaises(hidpp.DriverError):
            connect(Receiver(0x4074), WriteGate(), GPW, self.NODE)


def g600_profile(n: int) -> bytes:
    data = bytearray(153)
    data[0:3] = (0xFF, 0x00, 0x00) if n == 0 else (0x00, 0xFF, 0x00)
    data[3], data[4] = 0, 0
    data[10] = 1                               # 500 Hz
    data[11] = 8                               # DPI shift 400
    data[12] = 2                               # default stage 2
    data[13:17] = (24, 48, 0, 0)               # 1200, 2400
    buttons = [(1, 0, 0), (2, 0, 0), (3, 0, 0), (4, 0, 0), (5, 0, 0), (0x17, 0, 0),
               (0, 2, 0x05), (0x14, 0, 0)] + [(0, 0, 0x1E + i) for i in range(10)] + \
        [(0, 0, 0x2D), (0x15, 0, 0)]
    for i, rec in enumerate(buttons):
        data[30 + 3 * i:33 + 3 * i] = rec
        data[93 + 3 * i:96 + 3 * i] = (0, 1, 0x1E + i % 10)            # G-shift: Ctrl+digits
    data[90:93] = data[0:3]
    return bytes(data)


class G600Mouse:
    def __init__(self):
        self.profiles = [bytearray(g600_profile(n)) for n in range(3)]
        self.status = 0x08 | 1 << 1                # writable, profile 2 active
        self.writes: list[bytes] = []

    def __call__(self, op, arg, length):
        if op == "get-feature":
            if arg == 0xF0:
                return bytes((0xF0, self.status, 0, 0))[:length]
            if 0xF3 <= arg <= 0xF5:
                return bytes((arg,)) + bytes(self.profiles[arg - 0xF3])
            raise AssertionError(hex(arg))
        if op == "feature":
            self.writes.append(arg)
            if arg[0] == 0xF0:
                self.status = (self.status & ~0x06) | (arg[1] & 0x06)
            else:
                self.profiles[arg[0] - 0xF3][:] = arg[1:154]
        return b""


class G600Tests(unittest.TestCase):
    def connect(self, gate=WriteGate({G600.id})):
        mouse = G600Mouse()
        spec = replace(G600, driver={**G600.driver, "write_verification": {"pending": []}})
        driver = G600Driver(spec, RecordingTransport(mouse), gate)
        driver.open()
        return driver, driver.read(), mouse

    def test_read(self):
        _, config, _ = self.connect()
        one = config.profiles[0]
        self.assertEqual(config.active_profile, 1)
        self.assertEqual(one.buttons["tilt-left"], act.make("mouse", button="back"))
        self.assertEqual(one.buttons["dpi"], act.make("key", usage=0x05, mods=act.MOD_SHIFT))
        self.assertEqual(one.buttons["profile"], act.make("profile", op="cycle"))
        self.assertEqual(one.buttons["g-shift"], act.make("layer-shift"))
        self.assertEqual(one.buttons["side-1@shift"], act.make("key", usage=0x26, mods=1))
        self.assertEqual(one.buttons["side-12"], act.make("dpi", op="shift", dpi=400))
        self.assertEqual(([s.x for s in one.dpi.stages], one.dpi.active), ([1200, 2400], 1))
        self.assertEqual(one.polling, 500)
        self.assertEqual(one.lighting["side"].color, (255, 0, 0))

    def test_plan_writes_the_whole_profile_report_after_the_status_check(self):
        driver, config, _ = self.connect()
        new = config.copy()
        new.profiles[0].buttons["side-1"] = act.make("key", usage=0x14, mods=act.MOD_CTRL)
        new.profiles[0].lighting["side"] = ZoneState("breathing", (0, 0, 255), 100,
                                                     config.profiles[0].lighting["side"].speed)
        steps = driver.plan(config, new)
        self.assertEqual([s.op for s in steps], ["get-feature", "feature", "delay"])
        report = steps[1].data
        self.assertEqual((report[0], len(report)), (0xF3, 154))
        self.assertEqual(report[1 + 54:1 + 57], bytes((0, 1, 0x14)))   # side-1 record
        self.assertEqual(report[1:5], bytes((0, 0, 255, 1)))           # colour, breathing
        self.assertEqual(report[1 + 90:1 + 93], bytes((0, 0, 255)))    # G-shift colour follows
        self.assertEqual(report[1 + 93:], bytes(g600_profile(0)[93:]))  # G-shift layer kept

    def test_write_active_profile_and_specific_unsupported_setting(self):
        driver, config, mouse = self.connect()
        new = config.copy()
        new.active_profile = 2
        new.profiles[2].dpi = DpiConfig([DpiStage(800)], 0)
        driver.write(config, new)
        self.assertEqual(mouse.writes[-1], bytes((0xF0, 0x44, 0, 0)))
        self.assertEqual(mouse.profiles[2][12:17], bytes((1, 16, 0, 0, 0)))
        new = config.copy()
        new.profiles[0].settings["onboard-mode"] = True
        with self.assertRaisesRegex(NotSupported, "no setting"):
            driver.plan(config, new)

    def test_g_shift_layer_edits_use_the_second_button_table(self):
        # LCore 0x140613de0 selects profile bytes 93-152 for the second layer;
        # the first layer at 30-89 must remain unchanged.
        driver, config, _ = self.connect()
        new = config.copy()
        new.profiles[0].buttons["side-1@shift"] = act.make("key", usage=0x14, mods=2)
        report = driver.plan(config, new)[1].data
        self.assertEqual(report[1 + 117:1 + 120], bytes.fromhex("000214"))
        self.assertEqual(report[1 + 30:1 + 90], g600_profile(0)[30:90])
        driver.write(config, new)
        self.assertEqual(driver.read().profiles[0].buttons["side-1@shift"],
                         act.make("key", usage=0x14, mods=2))

    def test_unknown_lighting_rate_is_preserved_and_cannot_be_guessed(self):
        driver, _, mouse = self.connect()
        mouse.profiles[0][4] = 0xBC
        config = driver.read()
        self.assertNotIn("lighting-speed", config.profiles[0].settings)  # 0xBC > the control's 100
        new = config.copy()
        new.profiles[0].lighting["side"].color = (1, 2, 3)
        self.assertEqual(driver.plan(config, new)[1].data[1 + 4], 0xBC)
        new.profiles[0].lighting["side"].speed = 25
        with self.assertRaisesRegex(NotSupported, "lighting-speed setting"):
            driver.plan(config, new)

    def test_lighting_speed_setting_is_the_lgs_speed_byte(self):
        # LCore passes the speed byte through unconverted (0x140618d10/
        # 0x140618bd0); its control maximum is 100 (0x14060bb4d) and the
        # restore-defaults animated value is 63 (0x140617f3c).
        driver, config, mouse = self.connect()
        self.assertEqual(config.profiles[0].settings["lighting-speed"], 0)
        new = config.copy()
        new.profiles[0].settings["lighting-speed"] = 63
        driver.plan(config, new)
        report = driver.plan(config, new)[1].data
        self.assertEqual(report[1 + 4], 63)
        driver.write(config, new)
        self.assertEqual(mouse.profiles[0][4], 63)
        self.assertEqual(driver.read().profiles[0].settings["lighting-speed"], 63)
        self.assertEqual(driver.factory_config().profiles[0].polling, 1000)  # onboard default




class ReviewRegressionTests(unittest.TestCase):
    def test_published_adjacent_dpi_ranges_share_endpoint(self):
        # x2202_extendedadjustabledpi_v0 example uses1000 as both range ends.
        self.assertEqual(hidpp.dpi_values([0x0064, 0xe001, 0x03e8, 0xe064, 0x7d00, 0]),
                         ([], [(100, 1, 1000), (1000, 100, 32000)]))

    def test_direct_dpi_has_four_parameters_and_long_report(self):
        driver, config, _, _ = connect()
        driver.state.info = None
        driver.state.features[0x2201] = 5
        new = config.copy();new.profiles[0].dpi = DpiConfig([DpiStage(800)])
        # DLL0x18012213c-17d: sensor0, DPI0320, trailing00 => long HID++ report.
        self.assertEqual(outputs(driver.plan(config, new)),
                         [bytes.fromhex("11ff053d00032000" + "00" * 12)])

    def test_disabling_dpi_keeps_physical_lod_shift_and_default(self):
        driver, _, _, _ = connect()
        data = bytearray(255)
        data[0:4] = bytes.fromhex("03020202")
        data[4:29] = bytes.fromhex("9001900101 2003200302 4006400603 0000000001 0000000001")
        # OMM UpdateDpiAdvancedTable uses Order, not compacted enabled order.
        dpi = DpiConfig([DpiStage(400, enabled=False), DpiStage(800), DpiStage(1600)], 2)
        driver._put_dpi(data, hidpp.LAYOUTS[7], dpi)
        self.assertEqual(data[2:19], bytes.fromhex("0202 0000000001 2003200302 4006400603"))
        decoded = driver._decode_profile(0, bytes(data), hidpp.LAYOUTS[7]).dpi
        self.assertEqual([s.enabled for s in decoded.stages], [False, True, True, False, False])
        self.assertEqual(decoded.active, 2)

    def test_disabling_assigned_shift_stage_requires_new_target(self):
        driver, config, _, _ = connect()
        new = config.copy();new.profiles[0].dpi.stages[0].enabled = False
        with self.assertRaisesRegex(NotSupported, "enabled stage"):
            driver.plan(config, new)
        new.profiles[0].buttons["sniper"] = act.make("dpi", op="shift", dpi=1600)
        _, data = written_sector(driver.plan(config, new))
        self.assertEqual(data[2], 2)

    def test_wireless_rate_preserves_wired_and_intersects_capabilities(self):
        spec = registry.spec("logitech-pro-x-superlight-2")
        driver, _, _, _ = connect(spec=spec)
        driver.state.info = hidpp.OnboardInfo(1, 7, 1, 5, 3, 11, 16, 255, 0)
        driver.state.features[0x8061] = 7
        driver.state.rate_capabilities = {0: 0x0f, 1: 0x7f}
        driver.state.actual_rates = 0x7f
        data = bytearray(255);data[:2] = bytes.fromhex("0302")
        driver._put_polling(data, hidpp.LAYOUTS[7], 8000)
        self.assertEqual(data[:2], bytes.fromhex("0602"))
        driver.state.actual_rates = 0x0f
        with self.assertRaisesRegex(NotSupported, "current connection"):
            driver._put_polling(data, hidpp.LAYOUTS[7], 8000)
        self.assertEqual(data[:2], bytes.fromhex("0602"))
        driver.state.actual_rates = 0x7f
        with self.assertRaises(NotSupported):
            driver._put_setting(data, hidpp.LAYOUTS[7], "polling-wired", 8000)

    def test_colour_edit_preserves_exact_period_waveform_and_passive(self):
        driver, _, _, _ = connect()
        data = bytearray(255)
        data[0xd0:0xdb] = bytes.fromhex("0aff000013880264000000")
        data[0xe6:0xf1] = bytes.fromhex("0a7f000013880232000000")
        state = hidpp.decode_effect(data[0xd0:0xdb]);state.color = (0, 0, 255)
        driver._put_zone(data, hidpp.LAYOUTS[5], 0, "logo", state)
        self.assertEqual(data[0xd0:0xdb], bytes.fromhex("0a0000ff13880264000000"))
        self.assertEqual(data[0xe6:0xf1], bytes.fromhex("0a00007f13880232000000"))
        self.assertEqual(hidpp.idle_effect(bytes.fromhex("0aff000013880064000000")),
                         bytes.fromhex("0aff000013880032000000"))
        self.assertEqual(hidpp.idle_effect(bytes.fromhex("0aff000013880064000000"), color_edit=True),
                         bytes.fromhex("0a7f000013880032000000"))

    def test_x_plus_wave_writes_both_clusters_and_multi_flags(self):
        spec = registry.spec("logitech-g502-x-plus")
        driver, _, _, _ = connect(spec=spec)
        # Formats 5+ hold 0x8071 cluster effects: the wave's period grid comes
        # from that feature's effect information (here 4 ms, so 10596 stands).
        driver.state.effect_info[hidpp.RGB_EFFECTS] = {(0, 4): (0x8031, 4), (1, 4): (0x8031, 4)}
        data = bytearray(255)
        driver._put_zone(data, hidpp.LAYOUTS[5], 0, "strip", ZoneState("wave", (255, 255, 255), 100, 50, (), "right"))
        # OMM SetGenericEffectColorWave0xa440 and SetLightingFlag0xa19c.
        expected = bytes.fromhex("0400000000000064016429")  # period10596=2964
        self.assertEqual(data[0xd0:0xdb], expected)
        self.assertEqual(data[0xdb:0xe6], expected)
        self.assertEqual(data[0xfc], 3)
        self.assertEqual(data[0xe6 + 9], 50)
        self.assertEqual(data[0xf1 + 9], 50)
        driver._put_zone(data, hidpp.LAYOUTS[5], 0, "strip", ZoneState("steady", (1, 2, 3)))
        self.assertEqual(data[0xfc], 0)
        driver.state.effect_info[hidpp.RGB_EFFECTS][1, 4] = (0x8001, 4)
        with self.assertRaisesRegex(NotSupported, "wave direction"):
            driver._put_zone(data, hidpp.LAYOUTS[5], 0, "strip",
                             ZoneState("wave", (255, 255, 255), 100, 50, (), "right"))

    def test_ls2_pairing_and_unproved_slot_edits_are_unavailable(self):
        for model in ["logitech-g502-x-plus", "logitech-pro-x-superlight", "logitech-pro-x-superlight-2"]:
            spec = registry.spec(model)
            driver, _, _, transport = connect(spec=spec)
            self.assertFalse({"pair", "unpair"} & {op.id for op in driver.operations()})
            sent = list(transport.sent)
            with self.assertRaises(NotSupported):
                driver.run_operation("pair")
            self.assertEqual(transport.sent, sent)
        driver, config, _, _ = connect(spec=GPW)
        for key in ["back-right", "forward-right", "dpi"]:
            self.assertEqual(config.profiles[0].buttons[key], {"kind": "default"})
            new = config.copy();new.profiles[0].buttons[key] = act.make("disabled")
            with self.assertRaisesRegex(NotSupported, "no slot"):
                driver.plan(config, new)

    def test_unverified_binding_offsets_do_not_name_host_spy_events(self):
        driver, _, _, _ = connect(spec=GPW)
        driver.state.features[hidpp.BUTTON_SPY] = 9      # index of 0x8110 here
        held = driver.parse_input(bytes.fromhex("11ff0900ffff") + bytes(14))
        self.assertTrue(held["left"])
        self.assertFalse(set(GPW.driver["unverified_buttons"]) & held.keys())

    def test_restore_uses_directory_sectors_and_vendor_fallback(self):
        driver, _, _, _ = connect()
        driver.state.slots[0].sector, driver.state.slots[1].sector = 3, 1
        driver.rom_sectors = {0x101: profile_sector(PROFILE_1, name="ROM ONE"),
                              0x102: profile_sector(PROFILE_1, name="ROM TWO"),
                              0x103: profile_sector(PROFILE_1, name="ROM THREE")}
        steps = driver.operation_steps("restore-profiles")
        groups = [];current=[]
        for step in steps:
            if step.op == "output" and step.data[3] >> 4 == hidpp.OP_WRITE_START:
                if current:groups.append(current)
                current=[]
            current.append(step)
        if current:groups.append(current)
        self.assertEqual(written_sector(groups[0]), (3, driver.rom_sectors[0x103]))
        self.assertEqual(written_sector(groups[1]), (1, driver.rom_sectors[0x101]))
        driver.state.slots[0].sector = 4
        self.assertEqual(written_sector(driver.operation_steps("restore-profiles"))[0], 4)
        driver.state.slots[0].sector = 0x101
        with self.assertRaisesRegex(NotSupported, "ROM-backed"):
            driver.operation_steps("restore-profiles")

    def test_restore_preserves_enabled_flags_and_enables_one_when_none(self):
        # ProfileDirectory.Write IL_0062-0073 enables only the first entry when
        # no entry is enabled; LoadOOBProfile leaves every entry as it was.
        driver, _, _, _ = connect()
        driver.state.slots[0].sector, driver.state.slots[1].sector = 3, 1
        driver.state.slots[1] = replace(driver.state.slots[1], enabled=False)
        driver.rom_sectors = {0x101: profile_sector(PROFILE_1, name="ROM ONE"),
                              0x103: profile_sector(PROFILE_1, name="ROM THREE")}
        directory = write_groups(driver.operation_steps("restore-profiles"))[-1][1]
        self.assertEqual(hidpp.parse_directory(directory),
                         [(3, True, bytes((0, 3, 1, 0))), (1, False, bytes((0, 1, 0, 0)))])
        driver.state.slots[0] = replace(driver.state.slots[0], enabled=False)
        directory = write_groups(driver.operation_steps("restore-profiles"))[-1][1]
        self.assertEqual(hidpp.parse_directory(directory),
                         [(3, True, bytes((0, 3, 1, 0))), (1, False, bytes((0, 1, 0, 0)))])

    def test_surface_setters_do_not_retry_timeouts(self):
        spec = replace(G502, driver={**G502.driver, "write_verification": {"pending": []}})
        transport = RecordingTransport(lambda op, arg, length: b"")
        driver = HidppDriver(spec, transport, WriteGate({spec.id}))
        driver.state.features[hidpp.SURFACE_TUNING] = 3
        with self.assertRaises(hidpp.HidppError):
            driver.run_operation("surface-tuning")
        self.assertEqual([data for op, data in transport.sent if op == "output"],
                         [bytes.fromhex("10ff032d000000"), bytes.fromhex("10ff036d000000")])

    def test_g600_rates_and_profile_specific_defaults(self):
        from qindamouse.drivers.logitech_g600 import rate_hz, rate_code
        for code, hz in enumerate([1000, 500, 333, 250, 200, 166, 142, 125]):
            self.assertEqual(rate_hz(code), hz)
            self.assertEqual(rate_code(hz), code)
        driver, config, _ = G600Tests().connect()
        # manifest_G600 Button9 profile2=NUM1, not profile1 ordinary1.
        new = config.copy();new.profiles[1].buttons["side-1"] = {"kind": "default"}
        data = driver._edited(config, new)[1]
        self.assertEqual(data[54:57], bytes.fromhex("000059"))
        new = config.copy();new.profiles[2].buttons["side-7"] = {"kind": "default"}
        self.assertEqual(driver._edited(config, new)[2][72:75], bytes.fromhex("110000"))
        fixture = json.loads((Path(__file__).parent / "fixtures/logitech/g600-default-records.json").read_text())
        self.assertEqual(G600.driver["profile_defaults"], fixture["records"])
        self.assertEqual(driver.factory_config().profiles[1].buttons["side-1"], act.make("key", usage=0x59))
        self.assertNotIn("side-1@shift", fixture["records"][2])

    def test_missing_depot_defaults_and_voltage_curves_are_not_substituted(self):
        driver, _, _, _ = connect(spec=GPW)
        with self.assertRaisesRegex(NotSupported, "static factory defaults are unverified"):
            driver.factory_config()
        self.assertTrue(GPW.driver["unverified_battery_curve"])
        self.assertNotIn("battery_mv", GPW.driver)
        self.assertIn("setting:onboard-mode", G600.windows)

    def test_semantic_noop_default_does_not_write_sector(self):
        # Default on a binding whose raw record is preserved just writes those
        # bytes back: no sector changes, no write steps.
        driver, config, _, _ = connect()
        new = config.copy();new.profiles[1].buttons["profile"] = {"kind": "default"}
        self.assertEqual(driver.plan(config, new), [])


class R2RegressionTests(unittest.TestCase):
    """The second Astra review's critical and major findings, as behaviour."""

    def test_mutating_requests_do_not_retry_a_busy_reply(self):
        # [spec2012] only says Busy means "cannot answer now"; it does not
        # establish that the request left nothing behind, so a write is never
        # resent (reads keep their retry).
        class BusyOnce(HidppMouse):
            busy = False

            def handle(self, req):
                if not self.busy and req[2] == self.features.index(0x8100) and \
                        req[3] >> 4 == hidpp.OP_WRITE_START:
                    self.busy = True
                    return bytes((0x11, req[1], 0xFF, req[2], req[3], 8)).ljust(20, b"\x00")
                return super().handle(req)

        mouse = BusyOnce()
        driver, config, _, _ = connect(mouse)
        new = config.copy()
        new.profiles[0].polling = 500
        with self.assertRaises(hidpp.HidppError):
            driver.write(config, new)
        starts = [r for r in mouse.requests if r[2] == mouse.features.index(0x8100)
                  and r[3] >> 4 == hidpp.OP_WRITE_START]
        self.assertEqual(len(starts), 1)

    def test_reads_still_retry_a_busy_reply(self):
        class BusyList(HidppMouse):
            busy = False

            def handle(self, req):
                if not self.busy and req[2] == self.features.index(0x2201) and \
                        req[3] >> 4 == 1:
                    self.busy = True
                    return bytes((0x11, req[1], 0xFF, req[2], req[3], 8)).ljust(20, b"\x00")
                return super().handle(req)

        mouse = BusyList()
        _, config, _, _ = connect(mouse)
        self.assertIn("sensor_dpi", config.info)
        asked = [r for r in mouse.requests if r[2] == mouse.features.index(0x2201)
                 and r[3] >> 4 == 1]
        self.assertEqual(len(asked), 2)

    def test_hidden_feature_types_are_not_configuration_paths(self):
        # x0000 Table 2 / x0001: hidden (0x40) and engineering (0x20) features
        # are not for end-user configuration software (OMM Add8070Options
        # IL_0022-0030 skips the hidden bit).
        mouse = HidppMouse(features=FEATURES + [0x8090],
                           feature_types={0x8090: 0x40})
        driver, _, _, _ = connect(mouse)
        self.assertIn(0x8090, driver.state.features)
        self.assertIsNone(driver._feature(0x8090))
        with self.assertRaisesRegex(NotSupported, r"no HID\+\+ feature"):
            driver._call(0x8090, 0)

    def test_hidden_button_spy_notifications_do_not_expose_bindings(self):
        driver, _, _, _ = connect(HidppMouse(features=FEATURES + [hidpp.BUTTON_SPY],
                                            feature_types={hidpp.BUTTON_SPY: 0x40}))
        index = driver.state.features[hidpp.BUTTON_SPY]
        self.assertIsNone(driver.parse_input(bytes((0x11, 0xff, index, 0, 0, 1))))

    def test_page_zero_consumer_records_stay_opaque(self):
        # OMM combines page << 8 | usage before the native encoder stores the
        # word big-endian; only page 0x0C is a consumer usage, so a record
        # with any other page byte (here 0x00) is unknown and kept raw.
        profile = list(PROFILE_1)
        profile[4] = record(0x80, 3, 0x00, 0xE9)
        sectors = {0: directory([1, 2]), 1: profile_sector(PROFILE_1),
                   2: profile_sector(profile), 0x0101: profile_sector(PROFILE_1)}
        driver, config, _, _ = connect(HidppMouse(sectors))
        self.assertEqual(config.profiles[1].buttons["forward"], {"kind": "default"})
        new = config.copy()
        new.profiles[1].buttons["dpi-up"] = act.make("disabled")
        _, data = written_sector(driver.plan(config, new))
        self.assertEqual(data[0x30:0x34], record(0x80, 3, 0x00, 0xE9))

    def test_dpi_edits_follow_the_advertised_sensor_ranges(self):
        driver, config, _, _ = connect()
        new = config.copy()
        new.profiles[0].dpi = DpiConfig([DpiStage(1234)], 0)
        new.profiles[0].buttons["sniper"] = act.make("dpi", op="shift", dpi=1234)
        with self.assertRaisesRegex(NotSupported, "not a resolution the sensor offers"):
            driver.plan(config, new)
        new.profiles[0].dpi = DpiConfig([DpiStage(1250)], 0)          # 100-25600 step 50
        new.profiles[0].buttons["sniper"] = act.make("dpi", op="shift", dpi=1250)
        sector, _ = written_sector(driver.plan(config, new))
        self.assertEqual(sector, 1)
        # Asymmetric Y needs the sensor's own x2202 capability and Y range.
        with self.assertRaisesRegex(NotSupported, "Y-DPI support"):
            driver._check_sensor_dpi(DpiConfig([DpiStage(800, 1600)], 0))
        advanced, _, _, _ = connect(HidppMouse(features=FEATURES + [0x2202],
                                               sensor_caps=0x03))
        advanced._check_sensor_dpi(DpiConfig([DpiStage(800, 1600)], 0))
        with self.assertRaisesRegex(NotSupported, "not a Y resolution"):
            advanced._check_sensor_dpi(DpiConfig([DpiStage(800, 1234)], 0))

    def test_lod_edits_require_the_sensor_capability(self):
        # OMM get_SupportsAdvancedDPI (0x8a88) checks x2202's LOD flag; a
        # layout that can store LOD bytes does not prove the sensor has any.
        spec = registry.spec("logitech-pro-x-superlight-2")
        driver, config, _, _ = connect(spec=spec)
        new = config.copy()
        new.profiles[0].settings["lod"] = 2
        with self.assertRaisesRegex(NotSupported, "lift-off distance support"):
            driver.plan(config, new)

    def test_lighting_periods_need_the_reported_effect_capabilities(self):
        # Without 0x8070's getZoneEffectInfo there is no period capability or
        # increment to write against: mode/speed edits are refused and colour
        # edits keep the stored bytes.
        bare = HidppMouse(features=[f for f in FEATURES if f != 0x8070])
        driver, config, _, _ = connect(bare)
        new = config.copy()
        new.profiles[0].lighting["logo"] = ZoneState("cycle", (0, 0, 0), 80, 50)
        with self.assertRaisesRegex(NotSupported, "capabilities have not been read"):
            driver.plan(config, new)
        new = config.copy()
        new.profiles[0].lighting["logo"] = ZoneState("steady", (9, 9, 9), 100, 50)
        _, data = written_sector(driver.plan(config, new))
        self.assertEqual(data[0xD0], 1)                               # steady still works
        # An effect whose capabilities lack the 16-bit period bit stores an
        # 8-bit speed instead (x8070 Table 7); QindaMouse cannot write that.
        speedless = HidppMouse(zone_effects={0: [(1, 0x0005, 0), (3, 0x0005, 0)],
                                             1: [(1, 0x0005, 0), (3, 0x0005, 0)]})
        driver, config, _, _ = connect(speedless)
        new = config.copy()
        new.profiles[0].lighting["logo"] = ZoneState("cycle", (0, 0, 0), 80, 50)
        with self.assertRaisesRegex(NotSupported, "8-bit speed"):
            driver.plan(config, new)

    def test_period_snapping_follows_the_reported_quantum(self):
        self.assertEqual(hidpp.snap_period(10596, 25), 10600)
        self.assertEqual(hidpp.snap_period(10, 25), 25)
        self.assertEqual(hidpp.snap_period(50, 25), 50)
        driver, _, _, _ = connect()
        before = driver.state.effect_info[hidpp.COLOR_LED_EFFECTS]
        self.assertEqual(dict(before)[0, 3], (0x8005, 25))

    def test_effect_capabilities_are_per_zone_and_require_valid_bit(self):
        effects = {0: [(3, 0x8004, 25)], 1: [(3, 0x8005, 50)]}
        driver, config, _, _ = connect(HidppMouse(zone_effects=effects))
        new = config.copy()
        new.profiles[0].lighting["logo"] = ZoneState("cycle", (0, 0, 0), 80, 50)
        with self.assertRaisesRegex(NotSupported, "8-bit speed"):
            driver.plan(config, new)
        # The other zone's valid period flag must not authorize this one.
        self.assertEqual(driver.state.effect_info[hidpp.COLOR_LED_EFFECTS][0, 3],
                         (0x8004, 25))
        driver.state.effect_info[hidpp.COLOR_LED_EFFECTS][0, 3] = (0x8005, 25)
        self.assertEqual(driver._effect_capabilities(hidpp.LAYOUTS[2], 3, [0, 1]),
                         (0x8005, 50))
        del driver.state.effect_info[hidpp.COLOR_LED_EFFECTS][0, 3]
        with self.assertRaisesRegex(NotSupported, "capabilities have not been read"):
            driver.plan(config, new)
        # Every selected grid must have a representable 16-bit period.
        self.assertEqual(hidpp.snap_period(20000, 60000), 60000)
        with self.assertRaises(NotSupported):
            hidpp.snap_period(20000, 65536)

    def test_extended_dpi_range_word_spans_reply_pages(self):
        # x2202 Table 5's literal two-page example (byte 15 / byte 3).
        class PagedMouse(HidppMouse):
            def extended_dpi(self, function, p, ok):
                if function == 2:
                    stream = bytes.fromhex("0064e00100c8e00201f4e00503e8e00a07d0e01413880000")
                    chunk = stream[p[2] * 13:p[2] * 13 + 13]
                    return ok(bytes((0, p[1], p[2])) + chunk.ljust(13, b"\x00"))
                return super().extended_dpi(function, p, ok)
        driver, _, _, _ = connect(PagedMouse(features=FEATURES + [0x2202]))
        self.assertEqual(driver.state.sensor_dpi[0][1],
                         [(100, 1, 200), (200, 2, 500), (500, 5, 1000),
                          (1000, 10, 2000), (2000, 20, 5000)])

    def test_rom_backed_edits_never_take_an_occupied_sector(self):
        # The review's case: directory [0x0101, 0x0001]; editing the
        # ROM-backed first profile must not touch profile 2's sector 1.
        sectors = {0: directory([0x0101, 0x0001]), 0x0001: profile_sector(PROFILE_1),
                   0x0002: profile_sector(PROFILE_2),
                   0x0101: profile_sector(PROFILE_1, name="ROM 1"),
                   0x0102: profile_sector(PROFILE_1, name="ROM 2")}
        mouse = HidppMouse(sectors)
        driver, config, _, _ = connect(mouse)
        new = config.copy()
        new.profiles[0].polling = 500
        driver.plan(config, new)
        starts = [s.data[4:6] for s in driver.plan(config, new)
                  if s.op == "output" and s.data[3] >> 4 == hidpp.OP_WRITE_START]
        self.assertEqual(starts, [b"\x00\x03", b"\x00\x00"])           # blank sector 3; 2 has opaque data
        steps = driver.plan(config, new)
        driver.write(config, new)
        self.assertEqual(hidpp.parse_directory(bytes(mouse.sectors[0])),
                         [(3, True, bytes((0, 3, 1, 0))), (1, True, bytes((0, 1, 1, 0)))])

        class TwoSectorMouse(HidppMouse):
            def onboard(self, function, p, ok, error):
                if function == 0:
                    return ok(bytes((1, self.profile_format, 1, 5, 3, 11, 2, 0, 255, 0,
                                     0x02, 0, 0)))
                return super().onboard(function, p, ok, error)

        driver, config, _, _ = connect(TwoSectorMouse(sectors))
        with self.assertRaisesRegex(NotSupported, "no verified blank user sector left"):
            driver.plan(config, new)

    def test_damaged_user_sector_keeps_its_writable_target(self):
        damaged = bytearray(profile_sector(PROFILE_1))
        damaged[-2:] = b"\x00\x00"                    # the CRC no longer matches
        sectors = {0: directory([1, 2]), 1: bytes(damaged),
                   2: profile_sector(PROFILE_2),
                   0x0101: profile_sector(PROFILE_1, name="ROM 1")}
        mouse = HidppMouse(sectors)
        driver, config, _, _ = connect(mouse)
        self.assertIn("failed its CRC", config.info["profile_1"])
        self.assertEqual(driver.state.slots[0].sector, 1)
        new = config.copy()
        new.profiles[0].polling = 500
        sector, _ = written_sector(driver.plan(config, new))
        self.assertEqual(sector, 1)                   # repaired in place, not relocated

    def test_profile_edit_does_not_switch_onboard_mode(self):
        # OMM's write path sends the sector and the directory only
        # (HIDProfile.Write 0x1cca4); host mode changes only explicitly.
        mouse = HidppMouse()
        mouse.mode = hidpp.MODE_HOST
        driver, config, _, _ = connect(mouse)
        self.assertEqual(driver.state.mode, hidpp.MODE_HOST)
        new = config.copy()
        new.profiles[0].polling = 500
        steps = driver.plan(config, new)
        self.assertFalse([s for s in steps if s.op == "output" and
                          s.data[3] >> 4 == hidpp.OP_SET_MODE])

    def test_gshift_locked_row_rejects_shifted_edits(self):
        # OMM OnAssignmentChanged IL_0191-01e7 disables a G-shift button's
        # shifted row and gives it the same G-shift action.
        driver, config, _, _ = connect()
        new = config.copy()
        new.profiles[0].buttons["back"] = act.make("layer-shift")
        _, data = written_sector(driver.plan(config, new))
        at = driver._binding_slot(hidpp.LAYOUTS[2], "back@shift")
        self.assertEqual(data[at:at + 4], bytes.fromhex("900bffff"))   # mirrored
        edited = config.copy()
        edited.profiles[0].buttons["back"] = act.make("layer-shift")
        edited.profiles[0].buttons["back@shift"] = act.make("key", usage=0x06)
        with self.assertRaisesRegex(NotSupported, "locked to G-shift"):
            driver.plan(config, edited)

    def test_default_needs_provenance_or_a_preserved_record(self):
        # A known binding's factory default is unavailable while the model's
        # defaults are pending; only a preserved raw record can be restored.
        driver, config, _, _ = connect()
        self.assertTrue(driver.spec.driver.get("factory_defaults_pending"))
        new = config.copy()
        new.profiles[0].buttons["left"] = {"kind": "default"}
        with self.assertRaisesRegex(NotSupported, "factory default is unverified"):
            driver.plan(config, new)
        new = config.copy()
        new.profiles[1].buttons["profile"] = {"kind": "default"}       # raw macro kept
        self.assertEqual(driver.plan(config, new), [])

    def test_profile_names_round_trip(self):
        driver, config, _, _ = connect()
        self.assertEqual(config.profiles[0].settings["profile-name"], "Profile")
        new = config.copy()
        new.profiles[0].settings["profile-name"] = "Sniper"
        _, data = written_sector(driver.plan(config, new))
        field = "Sniper".encode("utf-16-le").ljust(48, b"\x00")
        self.assertEqual(data[0xA0:0xA0 + 48], field)
        # The native getter reads 0xFFFF in the first unit as unset and stops
        # at the first NUL unit (dll 0x18006cc00); the setter NUL-pads the
        # 24-unit field and leaves 23 usable units (dll 0x18006dd50).
        self.assertEqual(hidpp.decode_name(b"\xff\xff" + b"\x00" * 46), "")
        self.assertEqual(hidpp.decode_name("Sniper".encode("utf-16-le")), "Sniper")
        self.assertEqual(hidpp.decode_name(b"\x00" * 48), "")
        self.assertEqual(hidpp.encode_name("Sniper")[44:], b"\x00\x00\x00\x00")
        self.assertEqual(len(hidpp.encode_name("x" * 40)), 48)
        problem = G502.setting("profile-name").problem
        self.assertIsNone(problem("Sniper"))
        self.assertIsNotNone(problem("x" * 24))
        self.assertIsNone(problem("x" * 23))

    def test_g600_speed_byte_bounds_come_from_lgs(self):
        from qindamouse.drivers.logitech_g600 import SPEED_DEFAULT, SPEED_MAX
        self.assertEqual((SPEED_DEFAULT, SPEED_MAX), (63, 100))
        setting = G600.setting("lighting-speed")
        self.assertEqual(setting.max, 100)
        self.assertEqual(setting.default, 63)

    def test_pending_lists_name_only_unresolved_encodings(self):
        from qindamouse import parity
        from qindamouse.verification import pending_features
        macros = {"macros", "action:macro"}
        expected = {
            "logitech-g203": macros | {"lighting:decomposition"},
            "logitech-g305": set(macros),
            "logitech-g403": macros | {"battery"},
            "logitech-g502-hero": set(macros),
            "logitech-g502-lightspeed": macros | {"battery"},
            "logitech-g-pro-wireless": macros | {"zone:dpi", "battery"},
            "logitech-g502-x": macros | {"buttons", "layers"} |
                {f"action:{k}" for k in ("mouse", "key", "consumer", "disabled", "dpi",
                                         "layer-shift", "scroll", "profile", "wheel-up-down")},
            "logitech-g502-x-plus": macros | {"buttons", "layers"} |
                {f"action:{k}" for k in ("mouse", "key", "consumer", "disabled", "dpi",
                                         "layer-shift", "scroll", "profile",
                                         "battery-check", "wheel-up-down")} |
                {"lighting:signature", "lighting:per-led-animation", "pairing"},
            "logitech-g703": macros | {"battery"},
            "logitech-g903": macros | {"zone:dpi", "battery"},
            "logitech-pro-x-superlight": macros | {"pairing"},
            "logitech-pro-x-superlight-2": macros | {"pairing"},
            "logitech-g600": {"setting:onboard-mode"},
        }
        specs = {s.id: s for s in registry.load_specs().values()
                 if s.family.startswith("logitech")}
        self.assertEqual(set(specs), set(expected))
        for sid, want in expected.items():
            spec = specs[sid]
            with self.subTest(model=sid):
                self.assertEqual(set(pending_features(spec)), want)
                for feature in pending_features(spec):
                    self.assertIn(feature, spec.windows)      # the gate's own rule
                if want:
                    self.assertTrue(spec.driver["write_verification"]["reason"].strip())
                    self.assertIn(feature, parity.gaps(spec))

    def test_new_windows_items_close_or_record_their_gaps(self):
        from qindamouse import parity
        for spec in registry.load_specs().values():
            if not spec.family.startswith("logitech-hidpp"):
                continue
            with self.subTest(model=spec.id):
                self.assertIn("setting:profile-name", spec.windows)
                self.assertNotIn("setting:profile-name", parity.gaps(spec))
        for sid in ("logitech-g502-x-plus", "logitech-pro-x-superlight-2"):
            spec = registry.spec(sid)
            self.assertIn("dpi-calibration", spec.windows)     # the host tuning path
            self.assertIn("dpi-calibration", parity.gaps(spec))
        g600 = registry.spec("logitech-g600")
        self.assertNotIn("setting:lighting-speed", parity.gaps(g600))
        self.assertIn("setting:onboard-mode", parity.gaps(g600))


if __name__ == "__main__":
    unittest.main()
