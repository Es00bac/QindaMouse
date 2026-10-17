"""Offline checks of the Beken driver (Mad Catz M.M.O. 7+, Attack Shark R1 and X3).

An emulated BK3633 mouse answers feature reports the way the vendor libraries
expect (docs/protocols/beken.md): ``A0`` prepares a record, feature ``A0``
reads back ready, the record id returns it; writes are single or chunked
records checked against their 16-bit sum and acknowledged with ``03 00 50 00``.
Expected bytes are built from the vendor's own factory tables
(mcz.allinone.devices ``Constant``) and the record layouts the vendor code
builds (hiddriver.dll ``Send*``, AttackShark.exe), cited at each test.
"""
from __future__ import annotations

import json
import unittest

from qindamouse import actions as act
from qindamouse import registry
from qindamouse.driver import WriteBlocked, WriteGate
from qindamouse.drivers import beken as bk
from qindamouse.model import DpiConfig, DpiStage, Macro, MacroEvent, ZoneState
from qindamouse.transport import RecordingTransport


class BekenMouse:
    """The feature and notification side of a BK3633 mouse.

    ``records`` maps ``(id, head)`` to the full report the mouse returns for
    that record; ``split`` maps a record id to the size of its chunk reports.
    """

    def __init__(self, records: dict, split: dict[int, int], nak: set | None = None):
        self.records = {key: bytearray(value) for key, value in records.items()}
        self.split = split
        self.nak = set(nak or ())         # record ids to reject once
        self.prepared: tuple[int, int, int] | None = None
        self.pending: dict[tuple[int, int], dict[int, bytes]] = {}
        self.notices: list[bytes] = []
        self.writes: list[bytes] = []

    def __call__(self, op, arg, length):
        if op == "read":
            return self.notices.pop(0) if self.notices else b""
        if op == "get-feature":
            if arg == bk.REQUEST:
                return bytes((bk.REQUEST, 1 if self.prepared else 0)).ljust(length, b"\0")
            report_id, size, head = self.prepared
            self.prepared = None
            if report_id != arg:
                return b""
            stored = self.records.get((report_id, head))
            return bytes(stored[:length]).ljust(length, b"\0") if stored else bytes(length)
        if op != "feature":
            return b""
        data = bytes(arg)
        if data[0] == bk.REQUEST:
            self.prepared = (data[1], data[2], data[4])
            return b""
        self.writes.append(data)
        report_id, head = data[0], data[2]
        if report_id in self.split:
            parts = self.pending.setdefault((report_id, head), {})
            parts[data[3]] = data[4:data[1]]
            payload = b"".join(parts[i] for i in sorted(parts))
            complete = data[1] < 4 + bk.CHUNK or len(parts) * bk.CHUNK >= self._payload(report_id)
            if not complete:
                return b""
            del self.pending[(report_id, head)]
            body, total = payload[:-2], payload[-2:]
            full = bytes((report_id, 0, head)) + payload
        else:
            body, total = data[3:data[1] - 2], b""
            full = data
        if total and bk.checksum(body) != total:
            self.notices.append(bytes((bk.NOTICE, 0, bk.T_ACK, 1, 0)))
            return b""
        if report_id in self.nak:
            self.nak.discard(report_id)
            self.notices.append(bytes((bk.NOTICE, 0, bk.T_ACK, 2, 0)))
            return b""
        self.records[(report_id, head)] = bytearray(full)
        self.notices.append(bytes((bk.NOTICE, 0, bk.T_ACK, 0, 0)))
        return b""

    def _payload(self, report_id: int) -> int:
        return {0x08: 92, 0x18: 92, 0x09: 128}.get(report_id, 10 ** 6)


class FramingTests(unittest.TestCase):
    def test_record_and_checksum_match_the_factory_sensor_record(self):
        # mcz.allinone.devices Constant.SENSOR_DEFAULT, framed as SendSensorSetting builds it.
        default = bytes.fromhex("0100000f000004081020000000000408102000000000"
                                "02ff0000ff4000ffff0000ff0000ffffff000000ff000000ff03")
        report = bk.record(bk.SENSOR, 0x38, default[0], default[1:])
        self.assertEqual(len(report), 0x38)
        self.assertEqual(report[:3], bytes((0x04, 0x38, 0x01)))
        self.assertEqual(report[50:52], bytes((0x0A, 0xC2)))
        self.assertEqual(report[52:], bytes(4))

    def test_split_matches_the_vendor_chunking(self):
        payload = bytes(range(92))
        first, second = bk.split(bk.KEYS, 3, payload, 95)
        self.assertEqual(first[:4], bytes((0x08, 0x40, 3, 0)))
        self.assertEqual(second[:4], bytes((0x08, 0x24, 3, 1)))
        self.assertEqual(first[4:64] + second[4:36], payload)
        self.assertEqual((len(first), len(second)), (95, 95))
        chunks = bk.split(bk.MACRO, 2, bytes(128), 64)
        self.assertEqual([c[1] for c in chunks], [0x40, 0x40, 0x0C])
        self.assertEqual([c[1] for c in bk.split(bk.MACRO, 2, bytes(128), 64, full_last=True)],
                         [0x40, 0x40, 0x40])

    def test_complement_records(self):
        self.assertEqual(bk.complement(1, 3), bytes((1, 0xFE, 3, 0xFC)))
        self.assertEqual(bk.request(bk.KEYS, 0x5D, 2), bytes.fromhex("a0085d0002000000"))

    def test_key_records_round_trip(self):
        mcz, shark = {"disabled": 0x00}, {"disabled": 0x01, "windows_key": True}
        for dialect, record in ((mcz, (0x02, 0, 0)), (mcz, (0x11, 0x03, 0x04)),
                                (mcz, (0x10, 0, 7)), (mcz, (0x10, 1, 200)), (mcz, (0x1B, 0, 0)),
                                (mcz, (0x34, 0, 0)), (mcz, (0x00, 0, 0)), (shark, (0x01, 0, 0)),
                                (shark, (0x14, 0, 0)), (shark, (0x28, 0, 0))):
            with self.subTest(record=record):
                action = bk.decode_action(*record, dialect)
                self.assertIsNotNone(action)
                self.assertEqual(bk.encode_action(action, dialect), record)
        # H.U.D. SetKeyAssignItem: 50s up to 12750, then 100s with b1 = 1
        self.assertEqual(bk.decode_action(0x10, 0, 7, mcz)["dpi"], 350)
        self.assertEqual(bk.decode_action(0x10, 1, 200, mcz)["dpi"], 20000)
        for unknown in ((0x3D, 0, 0), (0x27, 0, 0), (0x02, 1, 0), (0x14, 0, 0)):
            self.assertIsNone(bk.decode_action(*unknown, mcz))

# --- Mad Catz M.M.O. 7+ ---------------------------------------------------------------------

MMO = registry.spec("madcatz-mmo-7-plus")
# mcz.allinone.devices Constant .cctor (the records Device.ResetToFactory sends)
KEYS_DEFAULT = bytes.fromhex(
    "01020000030000040000000000000000340000" "3d00003e00000d0000270000110022060000"
    "05000011002311002411002011001f11001e11002110000700000011002711002511002600"
    "00000000000b00000c00000a0000090000")
SENSOR_DEFAULT = bytes.fromhex("0100000f000004081020000000000408102000000000"
                               "02ff0000ff4000ffff0000ff0000ffffff000000ff000000ff03")
LIGHT_DEFAULT = bytes.fromhex("01220208ff00000204")
OPTED_IN = WriteGate({MMO.id})


def mmo_records(version=(0x01, 0x18), active=1) -> dict:
    """The factory state of all five profiles, as the mouse returns each record."""
    records = {(bk.VERSION, 0): bytes((0x0B, 8, *version)).ljust(8, b"\0"),
               (bk.PROFILE, 0): bytes((0x0C, 10, active, 5)).ljust(10, b"\0"),
               (bk.WAKE, 0): bytes.fromhex("070801fe01fe0000")}
    for p in range(1, 6):
        keys = KEYS_DEFAULT[1:]
        records[(bk.KEYS, p)] = (bytes((0x08, 0x5D, p)) + keys + bk.checksum(keys))
        records[(bk.KEYS_FN, p)] = (bytes((0x18, 0x5D, p)) + keys + bk.checksum(keys))
        records[(bk.SENSOR, p)] = bk.record(bk.SENSOR, 0x38, p, SENSOR_DEFAULT[1:])
        records[(bk.LIGHT, p)] = bk.record(bk.LIGHT, 0x0F, p, LIGHT_DEFAULT[1:])
        records[(bk.RATE, p)] = bytes((0x06, 9, p, 1, 0xFE)).ljust(9, b"\0")
    return records


class MadCatzMouse(BekenMouse):
    """An M.M.O. 7+: chunked key tables and macros; firmware 1.19+ also answers 0a."""

    def __init__(self, records=None, nak=None):
        super().__init__(records or mmo_records(), {0x08: 95, 0x18: 95, 0x09: 64}, nak)

    def __call__(self, op, arg, length):
        if op == "get-feature" and arg == bk.PROFILE_DATA and self.prepared:
            head = self.prepared[2]
            self.prepared = None
            return self.combined(head)
        return super().__call__(op, arg, length)

    def combined(self, head: int) -> bytes:
        """Record 0a laid out where H.U.D. Device.LoadProfileData reads it."""
        out = bytearray(255)
        out[0:3] = (0x0A, 0xFF, head)
        rate = self.records[(bk.RATE, head)]
        out[3:5] = rate[3:5]
        out[5:52] = self.records[(bk.SENSOR, head)][3:50]
        out[55:63] = self.records[(bk.LIGHT, head)][3:11]
        out[65:155] = self.records[(bk.KEYS, head)][3:93]
        out[157:247] = self.records[(bk.KEYS_FN, head)][3:93]
        return bytes(out)


def mmo(records=None, gate=OPTED_IN, nak=None):
    mouse = MadCatzMouse(records, nak)
    transport = RecordingTransport(mouse)
    driver = bk.BekenDriver(MMO, transport, gate)
    return driver, mouse, transport


def sent_features(transport) -> list[bytes]:
    return [data for op, data in transport.sent if op == "feature"]


class MadCatzReadTests(unittest.TestCase):
    def check_factory(self, config):
        for profile in config.profiles:
            self.assertEqual(profile.buttons,
                             {b.id: act.normalize(b.default) for b in MMO.buttons})
            self.assertEqual([(s.x, s.enabled) for s in profile.dpi.stages],
                             [(800, True), (1600, True), (3200, True), (6400, True)])
            self.assertEqual(profile.dpi.active, 1)       # level 2, as the Quick Start Guide says
            self.assertEqual(profile.polling, 1000)
            # LIGHT_DEFAULT: mode 0x22 (low nibble 2), speed 2 (shown as 4), brightness 8
            self.assertEqual(profile.lighting["logo"],
                             ZoneState("breathing", (255, 0, 0), 100, 75))
        self.assertEqual(config.active_profile, 0)

    def test_factory_records_read_as_the_spec_defaults(self):
        driver, _, transport = mmo()
        config = driver.read()
        self.check_factory(config)
        self.assertEqual(config.info["firmware"], "1.18")
        # hiddriver.dll QueryKeys: a0 08 5d 00 p, then feature a0 and feature 08
        self.assertIn(("feature", bk.request(bk.KEYS, 0x5D, 3)), transport.sent)
        self.assertIn(("get-feature", bytes((bk.KEYS,))), transport.sent)
        self.assertNotIn(("feature", bk.request(bk.PROFILE_DATA, 0xFF, 1)), transport.sent)

    def test_firmware_from_1_19_reads_one_record_per_profile(self):
        driver, _, transport = mmo(mmo_records(version=(0x01, 0x22)))
        config = driver.read()
        self.check_factory(config)
        self.assertEqual(config.info["firmware"], "1.22")
        requests = [d for op, d in transport.sent if op == "feature" and d[0] == bk.REQUEST]
        self.assertEqual({d[1] for d in requests},
                         {bk.VERSION, bk.PROFILE, bk.PROFILE_DATA, bk.WAKE})

    def test_unknown_keys_read_as_default_and_are_kept(self):
        records = mmo_records()
        keys = bytearray(KEYS_DEFAULT[1:])
        keys[3 * 15:3 * 15 + 3] = (0x08, 0x01, 0x02)      # a fire button the tool never writes
        records[(bk.KEYS, 2)] = bytes((0x08, 0x5D, 2)) + bytes(keys) + bk.checksum(bytes(keys))
        driver, mouse, transport = mmo(records)
        config = driver.read()
        profile = config.profiles[1]
        self.assertEqual(profile.buttons["side-4"], {"kind": "default"})
        # LeftActive (3d) has no action kind either; its spec default restores 3d 00 00
        self.assertEqual(profile.buttons["dpi-down"], {"kind": "default"})
        edited = config.copy()
        edited.profiles[1].buttons["left"] = act.make("mouse", button="right")
        driver.write(config, edited)
        stored = mouse.records[(bk.KEYS, 2)][3:93]
        self.assertEqual(stored[45:48], bytes((0x08, 0x01, 0x02)))
        self.assertEqual(stored[18:21], bytes((0x3D, 0, 0)))
        self.assertEqual(stored[0:3], bytes((0x03, 0, 0)))


class MadCatzPlanTests(unittest.TestCase):
    """Each plan is checked against records built from the vendor's own layouts."""

    def plan(self, edit, records=None):
        driver, mouse, transport = mmo(records)
        old = driver.read()
        new = old.copy()
        edit(new)
        transport.sent.clear()
        steps = driver.plan(old, new)
        self.assertEqual(transport.sent, [], "plan must not do I/O")
        return driver, old, new, steps, mouse

    def test_key_table_goes_in_two_chunks_twice(self):
        action = act.make("key", usage=0x04, mods=act.MOD_CTRL | act.MOD_SHIFT)
        _, _, _, steps, _ = self.plan(
            lambda c: c.profiles[2].buttons.__setitem__("side-10", action))
        keys = bytearray(KEYS_DEFAULT[1:])
        keys[30:33] = (0x11, 0x03, 0x04)                 # slot 10: shortcut Ctrl+Shift+A
        payload = bytes(keys) + bk.checksum(bytes(keys))
        first = bytes((0x08, 0x40, 3, 0)) + payload[:60]
        second = bytes((0x08, 0x24, 3, 1)) + payload[60:]
        expected = [first.ljust(95, b"\0"), second.ljust(95, b"\0")] * 2
        self.assertEqual([s.data for s in steps if s.op == "feature"], expected)
        self.assertEqual([s.ms for s in steps if s.op == "delay"], [400, 400, 200] * 2)

    def test_dpi_record(self):
        stages = [DpiStage(400), DpiStage(800, 1000), DpiStage(1600),
                  DpiStage(6400, enabled=False)]
        _, _, _, steps, _ = self.plan(
            lambda c: setattr(c.profiles[0], "dpi", DpiConfig(stages, 2)))
        body = bytearray(SENSOR_DEFAULT[1:])
        body[2] = 0x07                                   # DpiFlag (1 << 3) - 1
        body[5:9] = (2, 4, 8, 0x20)                      # DpiX in 200s
        body[13:17] = (2, 5, 8, 0x20)                    # DpiY
        body[21] = 3                                     # current level, 1-based
        self.assertEqual([s.data for s in steps if s.op == "feature"],
                         [bk.record(bk.SENSOR, 0x38, 1, bytes(body))])

    def test_dpi_stages_must_be_enabled_in_order(self):
        driver, _, _ = mmo()
        old = driver.read()
        new = old.copy()
        new.profiles[0].dpi.stages[1].enabled = False
        with self.assertRaises(bk.DriverError):
            driver.plan(old, new)

    def test_polling_lighting_and_active_profile(self):
        def edit(c):
            c.profiles[4].polling = 500
            c.profiles[4].lighting["logo"] = ZoneState("steady", (0, 255, 0), 50, 50)
            c.active_profile = 2
        _, _, _, steps, _ = self.plan(edit)
        light = bytes((0x01, 0x03, 0x04, 0x00, 0xFF, 0x00, 0x02, 0x04))
        self.assertEqual([s.data for s in steps if s.op == "feature"], [
            bk.record(bk.LIGHT, 0x0F, 5, light),
            bytes.fromhex("06090502fd000000" "00"),         # SendPRate: 500 Hz is code 2
            bytes.fromhex("0c0a03fc05fa00000000"),          # SendProfileId: id 3 of 5
        ])

    def test_macro_record_before_the_keys(self):
        macro = Macro("Hi", [MacroEvent("key", 0x0B, True, 30), MacroEvent("key", 0x0B, False, 0),
                             MacroEvent("mouse", 0x01, True, 0), MacroEvent("mouse", 0x01, False)])

        def edit(c):
            c.macros[0] = macro
            c.profiles[0].buttons["side-7"] = act.make("macro", slot=0, mode="toggle")
        _, _, _, steps, mouse = self.plan(edit)
        body = bytes((1, 0, 0, 0, 1)) + b"Hi".ljust(20, b"\0") + bytes((5,)) + bytes(
            (0x01, 0x0B, 1, 1, 0x81, 0x0B, 0x01, 0xF0, 0x81, 0xF0)).ljust(100, b"\0")
        payload = body + bk.checksum(body)
        expected = [(bytes((0x09, 4 + len(payload[i:i + 60]), 1, i // 60)) + payload[i:i + 60])
                    .ljust(64, b"\0") for i in range(0, 128, 60)]
        features = [s.data for s in steps if s.op == "feature"]
        self.assertEqual(features[:3], expected)
        self.assertEqual([d[:4] for d in features[3:]], [bytes((0x08, 0x40, 1, 0)),
                                                          bytes((0x08, 0x24, 1, 1))] * 2)
        self.assertEqual(features[4][4 + 18:4 + 21], bytes((0x12, 0, 1)))   # slot 26

    def test_macro_reads_back_with_its_binding(self):
        driver, mouse, _ = mmo()
        config = driver.read()
        edited = config.copy()
        edited.macros[4] = Macro("x", [MacroEvent("key", 0x04, True, 500),
                                       MacroEvent("key", 0x04, False, 25)])
        edited.profiles[0].buttons["side-3"] = act.make("macro", slot=4, mode="count", count=3)
        driver.write(config, edited)
        again = bk.BekenDriver(MMO, RecordingTransport(mouse), OPTED_IN).read()
        self.assertEqual(again.macros, {4: edited.macros[4]})
        self.assertEqual(again.profiles[0].buttons["side-3"],
                         act.make("macro", slot=4, mode="count", count=3))


class MadCatzSettingTests(unittest.TestCase):
    def test_settings_read_and_write(self):
        driver, mouse, transport = mmo(mmo_records(version=(0x01, 0x22)))
        config = driver.read()
        # SENSOR_DEFAULT: lift 0, angle snap 00 (off), CenterOffset 0; KEYS_DEFAULT slot 9 27 00
        self.assertEqual(config.profiles[0].settings, {"lod": 0, "angle-snapping": False,
                                                       "rotation": 0, "shift-mode": 0})
        self.assertEqual(config.settings, {"wake": 1})
        new = config.copy()
        new.profiles[1].settings.update({"lod": 1, "angle-snapping": True, "shift-mode": 90})
        new.settings["wake"] = 0
        sent = [s.data for s in driver.plan(config, new) if s.op == "feature"]
        body = bytearray(SENSOR_DEFAULT[1:])
        body[0], body[1] = 1, 0x11                   # 2 mm; angle snapping on (11)
        keys = bytearray(KEYS_DEFAULT[1:])
        keys[28] = 0x5A                              # slot 9: 27 5a 00, press to toggle
        payload = bytes(keys) + bk.checksum(bytes(keys))
        chunks = [(bytes((0x08, 0x40, 2, 0)) + payload[:60]).ljust(95, b"\0"),
                  (bytes((0x08, 0x24, 2, 1)) + payload[60:]).ljust(95, b"\0")]
        shift = [bytes((0x18,)) + c[1:] for c in chunks]
        self.assertEqual(sent, chunks * 2 + shift + [bk.record(bk.SENSOR, 0x38, 2, bytes(body)),
                                                     bytes.fromhex("070800ff01fe0000")])

    def test_factory_values_come_from_the_vendor_reset(self):
        driver, _, _ = mmo()
        factory = driver.factory_config()
        profile = factory.profiles[4]
        self.assertEqual([s.x for s in profile.dpi.stages], [800, 1600, 3200, 6400])
        self.assertEqual(profile.dpi.active, 1)
        self.assertEqual(profile.polling, 1000)
        self.assertEqual(profile.lighting["logo"], ZoneState("breathing", (255, 0, 0), 100, 75))
        self.assertEqual(profile.settings["rotation"], 2)
        self.assertEqual(factory.settings, {"wake": 1})


class MadCatzWriteTests(unittest.TestCase):
    def test_source_derived_writes_do_not_need_hardware_opt_in(self):
        driver, _, transport = mmo(gate=WriteGate())
        old = driver.read()
        new = old.copy()
        new.profiles[0].polling = 125
        transport.sent.clear()
        driver.write(old, new)
        self.assertTrue(sent_features(transport))
        self.assertEqual(driver.read().profiles[0].polling, 125)

    def test_a_rejected_record_is_sent_again(self):
        driver, mouse, transport = mmo(nak={bk.SENSOR})
        old = driver.read()
        new = old.copy()
        new.profiles[0].dpi.active = 0
        transport.sent.clear()
        driver.write(old, new)
        self.assertEqual(len([d for d in sent_features(transport) if d[0] == bk.SENSOR]), 2)
        self.assertEqual(mouse.records[(bk.SENSOR, 1)][24], 1)

    def test_backup_restore_round_trip(self):
        driver, mouse, _ = mmo()
        config = driver.read()
        image = json.loads(json.dumps(driver.backup()))
        before = {k: bytes(v) for k, v in mouse.records.items()}
        edited = config.copy()
        edited.profiles[1].buttons["right"] = act.make("disabled")
        edited.profiles[3].polling = 125
        edited.profiles[0].lighting["logo"] = ZoneState("off", (1, 2, 3), 50, 50)
        driver.write(config, edited)
        self.assertNotEqual({k: bytes(v) for k, v in mouse.records.items()}, before)
        driver.restore(image)
        self.assertEqual(driver.read(), config)


# --- Attack Shark R1 and X3 --------------------------------------------------------------

R1 = registry.spec("attackshark-r1")
X3 = registry.spec("attackshark-x3")
# Records the Attack Shark tools build for a new profile (AttackShark.exe 0x49a380 R1,
# 0x48f380 X3; sums as sent)
R1_SENSOR = bytes.fromhex("04380100013f20201225384b75d30000000000000000000002ff000000ff000000"
                          "ffffff0000ffffff00ffff4000ffffff020fb900000000")
X3_SENSOR = bytes.fromhex("04380100013f00010f1f2f3f63070000000000000002000002ff000000ff000000"
                          "ffffff0000ffffff00ffff4000ffffff010e7f00000000")
SHARK_LIGHT = bytes.fromhex("050f010003a800ff00010401af0000")
R1_KEYS = bytes.fromhex("083b010200000300000400000d00003c00000f00000600000500000100000100"
                        "000100000100000100000100000100000100000900000a00000087")


class SharkMouse(BekenMouse):
    """An Attack Shark mouse on the cable (no acknowledgements) or the receiver."""

    def __init__(self, model_id: int, sensor: bytes, receiver=False, readable=True,
                 notices=()):
        keys = R1_KEYS if model_id == 0x10 else bk.record(
            0x08, 0x3B, 1, bytes.fromhex(X3.driver["factory"]["keys"]))
        records = {(bk.VERSION, 0): bytes((0x0B, 8, model_id, 0x05)).ljust(8, b"\0"),
                   (bk.KEYS, 1): keys, (bk.SENSOR, 1): sensor, (bk.LIGHT, 1): SHARK_LIGHT,
                   (bk.RATE, 1): bytes.fromhex("0609010100fe000000")}
        super().__init__(records, {0x09: 64})
        self.receiver, self.readable = receiver, readable
        self.notices = [bytes(n) for n in notices]

    def __call__(self, op, arg, length):
        if op == "get-feature" and arg == bk.REQUEST and not self.readable:
            return bytes(length)
        result = super().__call__(op, arg, length)
        if op == "feature" and not self.receiver:     # no acks on the cable
            self.notices = [n for n in self.notices if bk.acknowledgement(n) is None]
        return result


# The notification and feature collections share one interface (AttackShark.exe 0x4130c0)
VENDOR_COLLECTIONS = ((0x000A, 0), (0x000B, 0))


def shark(spec, mouse, pid=None):
    from qindamouse.driver import HidNode
    node = HidNode(b"/dev/hidraw5", 0x1D57, pid or spec.usb[0].pid, interface=1,
                   usage_page=0x000A, usage=0, usages=VENDOR_COLLECTIONS)
    transport = RecordingTransport(mouse)
    return bk.BekenDriver(spec, transport, WriteGate({spec.id}), node=node), transport


def features(steps):
    return [s.data for s in steps if s.op == "feature"]


class AttackSharkTests(unittest.TestCase):
    def test_r1_reads_the_factory_records(self):
        driver, transport = shark(R1, SharkMouse(0x10, R1_SENSOR))
        config = driver.read()
        profile = config.profile()
        self.assertEqual(profile.buttons, {b.id: act.normalize(b.default) for b in R1.buttons})
        self.assertEqual([s.x for s in profile.dpi.stages], [800, 1600, 2400, 3200, 5000, 18000])
        self.assertEqual(profile.dpi.active, 1)
        self.assertEqual(profile.dpi.stages[6 - 1].color, (255, 0, 255))
        self.assertEqual(profile.polling, 1000)
        # 05 record: mode 0 (off), 9 - speed = 3, brightness slot 8, colour 00 ff 00
        self.assertEqual(profile.lighting["logo"], ZoneState("off", (0, 255, 0), 100, 50))
        self.assertEqual(config.info["firmware"], "10.05")
        # the R1 page reads keys with a0 08 3b 00 01 (AttackShark.exe 0x4989f0)
        self.assertIn(("feature", bk.request(bk.KEYS, 0x3B, 1)), transport.sent)

    def test_r1_dpi_uses_the_paw3311_tables(self):
        driver, transport = shark(R1, SharkMouse(0x10, R1_SENSOR))
        old = driver.read()
        new = old.copy()
        new.profile().dpi.stages[5].x = 10100       # v 201: code 76 with the stage flag
        steps = driver.plan(old, new)
        body = bytearray(R1_SENSOR[3:50])
        body[3] = body[4] = 0x00                     # stage 6 is no longer 221 or more
        body[5 + 5], body[13 + 5] = 0x76, 0x01
        self.assertEqual(features(steps), [bk.record(bk.SENSOR, 0x38, 1, bytes(body))])
        self.assertEqual([s.ms for s in steps if s.op == "delay"], [200])

    def test_x3_dpi_is_one_less_than_the_50s_count(self):
        driver, _ = shark(X3, SharkMouse(0x4D, X3_SENSOR))
        old = driver.read()
        new = old.copy()
        new.profile().dpi.stages[0].x = 26000        # v 520: 519 = 0x207
        new.profile().dpi.active = 3
        body = bytearray(X3_SENSOR[3:50])
        body[5], body[13], body[21] = 0x07, 0x02, 4
        self.assertEqual(features(driver.plan(old, new)),
                         [bk.record(bk.SENSOR, 0x38, 1, bytes(body))])

    def test_key_table_is_one_59_byte_record(self):
        driver, _ = shark(R1, SharkMouse(0x10, R1_SENSOR))
        old = driver.read()
        new = old.copy()
        new.profile().buttons["back"] = act.make("key", usage=0x06, mods=act.MOD_CTRL)
        body = bytearray(R1_KEYS[3:57])
        body[21:24] = (0x11, 0x01, 0x06)              # the picker's "Copy" (slot 7)
        self.assertEqual(features(driver.plan(old, new)),
                         [bk.record(bk.KEYS, 0x3B, 1, bytes(body))])

    def test_each_button_plays_its_own_macro(self):
        driver, _ = shark(R1, SharkMouse(0x10, R1_SENSOR))
        old = driver.read()
        new = old.copy()
        new.macros[6] = Macro("", [MacroEvent("key", 0x04, True, 50),
                                   MacroEvent("key", 0x04, False, 1500)])
        new.profile().buttons["forward"] = act.make("macro", slot=6, mode="hold")
        sent = features(driver.plan(old, new))
        self.assertEqual(sent[0][21:24], bytes((0x12, 0, 7)))           # keys first
        # entries: (50 / 10 | 1, a), (1500 % 200 / 10 | 1 | 80, a), (1400 / 200, unit 200)
        body = bytes((2, 0, 0, 0, 1)) + bytes(20) + bytes((3,)) + bytes(
            (0x05, 0x04, 0x8B, 0x04, 0x07, 0x03)).ljust(100, b"\0")
        payload = body + bk.checksum(body)
        self.assertEqual(sent[1:], [(bytes((0x09, 0x40, 7, i)) + payload[60 * i:60 * i + 60])
                                    .ljust(64, b"\0") for i in range(3)])
        wrong = old.copy()
        wrong.macros[0] = new.macros[6]
        wrong.profile().buttons["forward"] = act.make("macro", slot=0)
        with self.assertRaises(bk.NotSupported):
            driver.plan(old, wrong)

    def test_lighting_keeps_the_sleep_timer_nibbles(self):
        driver, _ = shark(R1, SharkMouse(0x10, R1_SENSOR))
        old = driver.read()
        new = old.copy()
        new.profile().lighting["logo"] = ZoneState("steady", (255, 0, 0), 50, 50)
        light = bytes((0x10, 0x03, 0xA4, 0xFF, 0x00, 0x00, 0x01, 0x04))
        self.assertEqual(features(driver.plan(old, new)),
                         [bk.record(bk.LIGHT, 0x0F, 1, light)])

    def test_r1_power_and_sensor_settings(self):
        driver, _ = shark(R1, SharkMouse(0x10, R1_SENSOR))
        config = driver.read()
        self.assertEqual(config.profile().settings, {"angle-snapping": False,
                                                     "ripple-control": True, "debounce": 4,
                                                     "sleep": 1, "deep-sleep": 10})
        new = config.copy()
        new.profile().settings.update({"deep-sleep": 25, "sleep": 30, "debounce": 10,
                                       "angle-snapping": True})
        light = bytes((0x00, 0x13, 0x98, 0x00, 0xFF, 0x00, 30, 10))   # 25 = 0x19 in nibbles
        sensor = bytearray(R1_SENSOR[3:50])
        sensor[0] = 1
        self.assertEqual(features(driver.plan(config, new)),
                         [bk.record(bk.SENSOR, 0x38, 1, bytes(sensor)),
                          bk.record(bk.LIGHT, 0x0F, 1, light)])
        new.profile().settings["sleep"] = 61
        with self.assertRaises(bk.DriverError):
            driver.plan(config, new)

    def test_x3_lift_off_and_motion_sync_follow_x3_exe(self):
        driver, _ = shark(X3, SharkMouse(0x4D, X3_SENSOR))
        config = driver.read()
        self.assertEqual(config.profile().settings["motion-sync"], True)
        new = config.copy()
        new.profile().settings.update({"lod": 1, "motion-sync": False})
        sensor = bytearray(X3_SENSOR[3:50])
        sensor[0], sensor[4] = 1, 0
        self.assertEqual(features(driver.plan(config, new)),
                         [bk.record(bk.SENSOR, 0x38, 1, bytes(sensor))])

    def test_receiver_writes_wait_for_the_acknowledgement(self):
        mouse = SharkMouse(0x10, R1_SENSOR, receiver=True)
        driver, transport = shark(R1, mouse, pid=0xFA60)
        old = driver.read()
        new = old.copy()
        new.profile().polling = 250
        steps = driver.plan(old, new)
        self.assertEqual(features(steps), [bytes.fromhex("06090104fb00000000")])
        self.assertEqual([s.ms for s in steps if s.op == "delay"], [300])
        driver.write(old, new)
        self.assertEqual(mouse.records[(bk.RATE, 1)][3], 0x04)

    def test_probe_names_the_mouse_behind_the_receiver(self):
        from qindamouse.driver import HidNode
        node = HidNode(b"/dev/hidraw5", 0x1D57, 0xFA60, interface=1,
                       usage_page=0x000A, usage=0, usages=VENDOR_COLLECTIONS)
        battery = bytes((0x03, 0x4D, 0x40, 0x00, 0x08))
        found = registry.match([node], opener=lambda n: RecordingTransport(
            SharkMouse(0x4D, X3_SENSOR, receiver=True, notices=[battery])))
        self.assertEqual([s.id for s, _ in found], ["attackshark-x3"])
        found = registry.match([node], opener=lambda n: RecordingTransport(
            SharkMouse(0x10, R1_SENSOR, receiver=True)))
        self.assertEqual([s.id for s, _ in found], ["attackshark-r1"])
        silent = registry.match([node], opener=lambda n: RecordingTransport(
            SharkMouse(0x10, R1_SENSOR, receiver=True, readable=False)))
        self.assertEqual(sorted(s.id for s, _ in silent), ["attackshark-r1", "attackshark-x3"])

    def test_r1_refuses_a_mouse_reporting_another_model(self):
        driver, _ = shark(R1, SharkMouse(0x4D, X3_SENSOR))      # an old X3 on 1d57:fa61
        with self.assertRaises(bk.NotSupported):
            driver.read()

    def test_x3_that_does_not_answer_starts_from_the_factory_records(self):
        mouse = SharkMouse(0x4D, X3_SENSOR, readable=False)
        driver, transport = shark(X3, mouse)
        config = driver.read()
        self.assertIn("state", config.info)
        self.assertEqual([s.x for s in config.profile().dpi.stages][-1], 26000)
        self.assertEqual(config.profile().buttons["forward"], act.make("mouse", button="forward"))
        self.assertIsNone(driver.backup())
        new = config.copy()
        new.profile().polling = 500
        driver.write(config, new)
        self.assertEqual(mouse.writes, [bytes.fromhex("06090102fd00000000")])


if __name__ == "__main__":
    unittest.main()
