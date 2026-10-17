"""Offline checks of the Corsair driver against emulated NXP and Bragi mice.

Expected bytes are written out from the decode in docs/protocols/corsair.md
(iCUE 4.33.138 LegacyProtocols.dll / iCUE.dll addresses given there), not
produced by the driver under test.
"""
from __future__ import annotations

import unittest
import json
from collections import deque
from dataclasses import replace
from pathlib import Path

from qindamouse import actions as act
from qindamouse import registry
from qindamouse.driver import (DriverError, HidNode, NotSupported, WriteBlocked, WriteGate,
                               driver_class)
from qindamouse.drivers.corsair import CorsairDriver, nxp_message, bragi_exchange
from qindamouse.model import DpiConfig, DpiStage, ZoneState
from qindamouse.transport import RecordingTransport

SCIMITAR = registry.spec("corsair-scimitar")
SCIMITAR_PRO = registry.spec("corsair-scimitar-pro-rgb")
KATAR_ELITE = registry.spec("corsair-katar-elite-wireless")
KATAR_PRO = registry.spec("corsair-katar-pro")


def simulation_spec(spec):
    """Avoid the branch's legacy support-label gate in offline protocol tests.

    Root integration removes that gate. No real registry trace gate is
    cleared here; supported bytes are established by vendor static source.
    """
    return replace(spec, support="verified")


def gated_simulation_spec(spec, gate):
    synthetic = simulation_spec(spec)
    if gate is not None:
        synthetic = replace(synthetic, driver={**synthetic.driver,
            "write_verification": {"pending": ["polling"],
                                   "reason": "Synthetic polling command is incorrect."}})
    return synthetic


def message(*data: int) -> bytes:
    return bytes(data).ljust(64, b"\x00")


def frame(*data: int) -> bytes:
    """A 64-byte message as hidraw carries it: report number 0, then the message."""
    return b"\x00" + message(*data)


def u32(value: int) -> bytes:
    return value.to_bytes(4, "little")


def command_descriptor(input_size=64, output_size=64, numbered=False):
    # Literal HID collection: byte fields, input report1/output report2 if numbered.
    return (bytes.fromhex("0642ff0901a1017508") +
            (b"\x85\x01" if numbered else b"") + bytes((0x95, input_size, 0x81, 2)) +
            (b"\x85\x02" if numbered else b"") + bytes((0x95, output_size, 0x91, 2, 0xC0)))


def bragi_transport(device, version="BP00"):
    transport = RecordingTransport(device)
    transport.get_string_descriptor = lambda index, expected=None: version
    return transport


# --- NXP ------------------------------------------------------------------------

class NxpMouse:
    """The 0xffc2 collection of an NXP mouse: 07 sets, 0e gets (P00 or P04)."""

    def __init__(self, firmware: int = 0x0305, bootloader: int = 0x0110, legacy: int = 0):
        self.firmware, self.bootloader = firmware, bootloader
        self.legacy = legacy
        self.reply = b""
        self.sets: list[bytes] = []
        self.dpi: dict[int, bytes] = {}
        self.stored: dict[int, bytes] = {}

    def answer(self, request: bytes) -> bytes:
        reply = bytearray(request)
        if request[1] == 0x01:                       # GetDeviceInfo
            reply[6:8] = self.legacy.to_bytes(2, "little")
            reply[8:10] = self.firmware.to_bytes(2, "little")
            reply[10:12] = self.bootloader.to_bytes(2, "little")
        return bytes(reply)

    def __call__(self, op, arg, length):
        if op == "get-feature":
            assert arg == 0, arg                 # unnumbered feature report
            return b"\x00" + self.reply
        if op == "read":
            return self.reply
        if op in ("feature", "output"):
            assert len(arg) == 65 and arg[0] == 0, arg
            report = bytes(arg[1:])
            if report[0] == 0x0E:
                self.reply = self.answer(report)
            elif report[0] == 0x07:
                self.sets.append(report)
                if report[1] == 0x13 and 0xD0 <= report[2] <= 0xD5:
                    self.dpi[report[2]] = report[3:12]
                elif report[1] == 0x13:
                    self.stored[report[2]] = report[3:8]
        return b""


def nxp_driver(spec=SCIMITAR, node=None, gate=None, mouse=None):
    mouse = mouse or NxpMouse()
    transport = RecordingTransport(mouse)
    transport.get_string_descriptor = lambda index, expected=None: (
        "P04" if node is not None and (0xFFC2, 4) in node.usages else "P00")
    driver = CorsairDriver(gated_simulation_spec(spec, gate), transport,
                           gate or WriteGate({spec.id}), node=node)
    driver.open()
    config = driver.read()
    # Explicit authoritative input supplied by this simulator, never an NXP
    # read result or a factory-default inference in the production driver.
    config.info["nxp_dpi_state"] = {"sniper_enabled": True, "independent_xy": [False] * 5}
    return driver, config, mouse, transport


def _with(config, **changes):
    new = config.copy()
    for key, value in changes.items():
        setattr(new.profile(), key, value)
    return new


class NxpReadTests(unittest.TestCase):
    def test_protocol_string_overrides_collection_inference(self):
        mouse = NxpMouse()
        transport = RecordingTransport(mouse)
        asked = []
        transport.get_string_descriptor = lambda index, expected=None: asked.append(index) or "P00"
        node = HidNode(b"/synthetic/hidraw", 0x1B1C, 0x1B1E, usages=((0xFFC2, 4),))
        driver = CorsairDriver(simulation_spec(SCIMITAR), transport, node=node)
        driver.read()
        self.assertEqual(asked, [4])
        self.assertEqual(transport.sent[0][0], "feature")
        for version in ("P01", "P03", "P06", "BP00", ""):
            transport = RecordingTransport(mouse)
            transport.get_string_descriptor = lambda index, expected=None: version
            with self.subTest(version=version), self.assertRaises(NotSupported):
                CorsairDriver(simulation_spec(SCIMITAR), transport).read()
            self.assertFalse(transport.sent)

    def test_single_version_words_are_the_second_result(self):
        for firmware, bootloader, legacy in ((0x0305, 0, 0), (0, 0x0305, 0), (0, 0, 0x0305)):
            with self.subTest(words=(firmware, bootloader, legacy)):
                _, config, _, _ = nxp_driver(mouse=NxpMouse(firmware, bootloader, legacy))
                self.assertNotIn("firmware", config.info)
                self.assertEqual(config.info["bootloader"], "3.05")

    def test_read_reports_firmware_and_the_factory_settings(self):
        driver, config, _, transport = nxp_driver()
        self.assertEqual(transport.sent[:2], [("feature", frame(0x0E, 0x01)),
                                              ("get-feature", bytes([0]))])
        self.assertEqual(config.info["firmware"], "3.05")
        self.assertEqual(config.info["bootloader"], "1.10")
        self.assertIn("factory", config.info["assumed"])
        profile = config.profile()
        # Scimitar manifest Performances.defaultDpi: 800/1500/3000/6000/9000, Dpi2 active.
        self.assertEqual([s.x for s in profile.dpi.stages], [800, 1500, 3000, 6000, 9000])
        self.assertEqual(profile.dpi.stages[0].color, (0xFF, 0, 0))
        self.assertEqual(profile.dpi.active, 1)
        self.assertIsNone(profile.polling)           # the mouse cannot report it
        self.assertEqual(profile.lighting, {})      # no invented white factory colour
        self.assertTrue(all(a == {"kind": "default"} for a in profile.buttons.values()))

    def test_p04_firmware_uses_output_reports_and_checks_the_echo(self):
        node = HidNode(b"/dev/hidraw3", 0x1B1C, 0x1B1E, usages=((0xFFC2, 3), (0xFFC2, 4)))
        driver, config, _, transport = nxp_driver(node=node)
        self.assertEqual(transport.sent[0], ("output", frame(0x0E, 0x01)))
        self.assertEqual(config.info["firmware"], "3.05")
        steps = driver.plan(config, _with(config, polling=500))
        self.assertEqual([(s.op, s.data) for s in steps if s.op != "delay"],
                         [("output", frame(0x07, 0x0A, 0, 0, 2))])


class VerificationTests(unittest.TestCase):
    def test_model_specific_host_controls_remain_visible_gaps(self):
        from qindamouse.parity import gaps
        for model, feature in (("m55-rgb-pro", "handedness"),
                               ("nightsword-rgb", "weight-tuning"),
                               ("glaive-rgb", "dpi-brightness"),
                               ("glaive-rgb", "button-response-optimization"),
                               ("m65-rgb-elite", "debounce"),
                               ("m65-rgb-elite-ig", "debounce")):
            with self.subTest(model=model, feature=feature):
                self.assertIn("setting:" + feature, gaps(registry.spec("corsair-" + model)))

    def test_selectable_dpi_and_side_accent_leds_remain_lighting_gaps(self):
        from qindamouse.parity import gaps
        for model in ("dark-core-rgb-pro", "dark-core-rgb-pro-se"):
            missing = gaps(registry.spec("corsair-" + model))
            for n in range(1, 7):
                self.assertIn(f"zone:side-accent{n}", missing)
        for model in ("harpoon-rgb", "harpoon-rgb-pro", "katar-pro-xt"):
            missing = gaps(registry.spec("corsair-" + model))
            self.assertIn("lighting", missing)
            self.assertIn("zone:dpi", missing)
            self.assertIn("lighting:rainbow", missing)

    def test_unknown_protocol_refuses_io_without_inventing_a_transport(self):
        specs = [s for s in registry.load_specs().values() if s.family == "corsair"]
        for spec in specs:
            with self.subTest(model=spec.id):
                transport = RecordingTransport()
                driver = CorsairDriver(spec, transport, WriteGate({spec.id}))
                with self.assertRaisesRegex(NotSupported, "select .* transport"):
                    driver.read()
                self.assertEqual(transport.sent, [])

    def test_nxp_templates_match_native_constructor_records(self):
        """The traced constructor covers only the 64-byte empty message."""
        fixtures = Path(__file__).with_name("fixtures") / "corsair"
        for name in ("get-info", "set-polling", "set-performance"):
            with self.subTest(template=name):
                trace = json.loads((fixtures / f"nxp-message-{name}.json").read_text())
                inputs = trace["oracle"]["inputs"]
                self.assertEqual(trace["reports"], [])
                record = trace["observations"][0]
                self.assertEqual(record["kind"], "record")
                self.assertEqual(nxp_message(inputs["message_kind"], inputs["command"]),
                                 bytes.fromhex(record["data"]))

    def test_registry_models_have_no_trace_only_gate(self):
        from qindamouse import parity
        from qindamouse.verification import pending_features
        specs = [s for s in registry.load_specs().values() if s.family == "corsair"]
        self.assertEqual(len(specs), 33)
        for spec in specs:
            with self.subTest(model=spec.id):
                self.assertIn("buttons", spec.windows)
                self.assertEqual(pending_features(spec), ())
                self.assertNotIn("read_verification", spec.driver)
                self.assertIn("buttons", parity.gaps(spec))
                self.assertIn("software-macros", parity.gaps(spec))
                self.assertIn("app-profiles", parity.gaps(spec))
                WriteGate({spec.id}).check(spec)  # legacy gate compatibility; root removes opt-in


class NxpPlanTests(unittest.TestCase):
    def test_production_stage_edit_preserves_unknown_mask_and_other_records(self):
        driver, config, mouse, transport = nxp_driver()
        config.info.pop("nxp_dpi_state")
        changed = config.copy()
        changed.profile().dpi.stages[1] = DpiStage(1600, 3200, (0x11, 0x22, 0x33))
        steps = driver.plan(config, changed)
        self.assertEqual([s.data for s in steps if s.op != "delay"],
                         [frame(7, 0x13, 0xD2, 1, 1, 0x40, 6, 0x80, 12, 0x11, 0x22, 0x33)])
        driver.execute(steps)
        self.assertEqual(set(mouse.dpi), {0xD2})
        self.assertNotIn(5, mouse.stored)   # unknown sniper mask bit is never rewritten
        changed.profile().dpi.stages[0].enabled = False
        transport.sent.clear()
        with self.assertRaisesRegex(NotSupported, "enabled-stage mask"):
            driver.write(config, changed)
        self.assertEqual(transport.sent, [])

    def test_dpi_requires_current_hidden_state_and_preserves_it(self):
        driver, config, _, _ = nxp_driver()
        new = _with(config, dpi=DpiConfig([DpiStage(800)], 0))
        config.info.pop("nxp_dpi_state")
        with self.assertRaisesRegex(NotSupported, "sniper"):
            driver.plan(config, new)
        config.info["nxp_dpi_state"] = {"sniper_enabled": False, "independent_xy": [True]}
        reports = [s.data for s in driver.plan(config, new) if s.op != "delay"]
        self.assertEqual(reports[0][5], 1)            # independent even when X equals Y
        self.assertEqual(reports[1], frame(0x07, 0x13, 0x05, 0x01, 0x02))  # sniper stays off

    def test_dpi_limits_and_command_intervals(self):
        driver, config, _, transport = nxp_driver()
        for value in (0, 14000, True):
            with self.subTest(dpi=value), self.assertRaises(DriverError):
                driver.plan(config, _with(config, dpi=DpiConfig([DpiStage(value)], 0)))
        steps = driver.plan(config, _with(config, polling=500))
        self.assertEqual([(s.op, s.ms) for s in steps], [("feature", 0), ("delay", 10)])
        transport.sent.clear()
        driver.execute(steps)
        self.assertEqual(transport.sent[-1], ("delay", (10).to_bytes(4, "little")))

    def test_dpi_writes_every_stage_the_mask_and_the_current_stage(self):
        driver, config, mouse, _ = nxp_driver()
        stages = [DpiStage(400, color=(0, 0, 0xFF)), DpiStage(1600, 3200, (0x11, 0x22, 0x33)),
                  DpiStage(3000, enabled=False)]
        new = _with(config, dpi=DpiConfig(stages, 1))
        steps = driver.plan(config, new)
        self.assertEqual([s.data for s in steps if s.op != "delay"], [
            frame(0x07, 0x13, 0xD1, 0x01, 0, 0x90, 0x01, 0x90, 0x01, 0, 0, 0xFF),
            frame(0x07, 0x13, 0xD2, 0x01, 1, 0x40, 0x06, 0x80, 0x0C, 0x11, 0x22, 0x33),
            frame(0x07, 0x13, 0xD3, 0x01, 0, 0xB8, 0x0B, 0xB8, 0x0B, 0, 0, 0),
            frame(0x07, 0x13, 0x05, 0x01, 0b00000111),
            frame(0x07, 0x13, 0x02, 0x01, 2),
        ])
        self.assertEqual(len(driver.warnings(config, new)), 1)
        driver.execute(steps)
        self.assertEqual(mouse.dpi[0xD2], bytes((1, 1, 0x40, 0x06, 0x80, 0x0C, 0x11, 0x22, 0x33)))
        # The sniper record (d0) is never written; mask bit 0 (sniper) stays set.
        self.assertNotIn(0xD0, mouse.dpi)

    def test_polling_and_stored_logo_colour(self):
        driver, config, _, _ = nxp_driver()
        new = _with(config, polling=125)
        new.profile().lighting["logo"] = ZoneState("steady", (10, 20, 30), 100, 50)
        self.assertEqual([s.data for s in driver.plan(config, new) if s.op != "delay"], [
            frame(0x07, 0x0A, 0, 0, 8),
            frame(0x07, 0x13, 0x11, 0x01, 10, 20, 30),
        ])
        self.assertEqual(driver.warnings(config, new), [])
        off = _with(config)
        off.profile().lighting["logo"] = ZoneState("off", (10, 20, 30), 100, 50)
        self.assertEqual([s.data for s in driver.plan(config, off) if s.op != "delay"],
                         [frame(0x07, 0x13, 0x11, 0x01, 0, 0, 0)])

    def test_firmware_buttons_are_refused(self):
        driver, config, _, _ = nxp_driver()
        new = config.copy()
        new.profile().buttons["side-1"] = act.make("key", usage=0x1E)
        with self.assertRaises(NotSupported):
            driver.plan(config, new)

    def test_hardware_profile_models_offer_polling_only(self):
        driver, config, _, _ = nxp_driver(SCIMITAR_PRO)
        self.assertEqual(config.info["firmware"], "3.05")
        self.assertIsNone(config.profile().dpi)
        self.assertEqual(config.profile().lighting, {})
        steps = driver.plan(config, _with(config, polling=1000))
        self.assertEqual([s.data for s in steps if s.op != "delay"],
                         [frame(0x07, 0x0A, 0, 0, 1)])

    def test_incorrect_polling_operation_is_refused(self):
        driver, config, mouse, transport = nxp_driver(gate=WriteGate())
        steps = driver.plan(config, _with(config, polling=250))
        transport.sent.clear()
        with self.assertRaises(WriteBlocked):
            driver.execute(steps)
        self.assertEqual((transport.sent, mouse.sets), ([], []))


# --- Bragi ----------------------------------------------------------------------

class BragiDevice:
    """A Bragi command channel (usage page ff42, usage 1): properties per address.

    Requests: report 0, then 08|address, command, property id (LE), value.
    Answers: address|error<<4, command, status, value (GetProperty).
    """

    def __init__(self, devices: dict[int, dict[int, bytes]], *, numbered=False, extended=False,
                 input_size=64, output_size=64):
        self.devices = devices
        self.replies: deque[bytes] = deque()
        self.sets: list[tuple[int, int, bytes]] = []
        self.refuse: dict[int, int] = {}            # property -> status for SetProperty
        self.get_refuse: dict[int, int] = {}
        self.numbered, self.extended = numbered, extended
        self.input_size, self.output_size = input_size, output_size

    def __call__(self, op, arg, length):
        if op == "read":
            return self.replies.popleft() if self.replies else b""
        if op != "output":
            raise AssertionError(f"Bragi uses output and input reports only, not {op}")
        assert len(arg) == self.output_size + 1 and arg[0] == (2 if self.numbered else 0), arg
        msg = bytes(arg[1:])
        header = 3 if self.extended else 2
        if self.extended:
            assert msg[1] == 1
            address, command = msg[0], msg[2]
        else:
            assert msg[0] & 0xF8 == 0x08, msg[:2]
            address, command = msg[0] & 0x07, msg[1]
        prop = int.from_bytes(msg[header:header + 2], "little")
        props = self.devices.get(address)
        data = b""
        if props is None:
            status = 6                               # InvalidDeviceAddress
        elif command == 0x02:
            status, data = (0, props[prop]) if prop in props else (5, b"")
            status = self.get_refuse.get(prop, status)
        elif command == 0x01:
            status = self.refuse.get(prop, 0)
            if not status:
                props[prop] = msg[header + 2:header + 6]
                self.sets.append((address, prop, props[prop]))
        else:
            status = 4                               # CommandNotSupported
        reply = bytes((address, 0, command, status)) if self.extended else bytes((address, command, status))
        self.replies.append((b"\x01" if self.numbered else b"") +
                            (reply + data).ljust(self.input_size, b"\x00"))
        return b""


def katar_elite() -> dict[int, bytes]:
    props = {
        0x13: bytes((2, 5, 0x10, 0)),               # firmware 2.5.16
        0x01: u32(4),                                # polling: 4th rate, 1000 Hz
        0x1F: u32(0x8000001F),                       # stages 1-5 and the sniper enabled
        0x1E: u32(1),                                # stage 2 current
        0x0F: u32(865),                              # battery 86.5 %
    }
    for n, (x, y, bgr) in enumerate([(400, 400, (0, 0, 0xFF)), (800, 900, (0xFF, 0xFF, 0xFF)),
                                     (1200, 1200, (0, 0xFF, 0)), (1600, 1600, (0, 0xFF, 0xFF)),
                                     (3200, 3200, (0xFF, 0xBF, 0))]):
        props[0x23 + 2 * n] = u32(x)
        props[0x24 + 2 * n] = u32(y)
        props[0x2F + n] = bytes((*bgr, 0))
    return props


def bragi_driver(spec=KATAR_ELITE, devices=None, node=None, gate=None):
    device = BragiDevice(devices if devices is not None else {0: katar_elite()})
    transport = bragi_transport(device)
    node = node or HidNode(b"/synthetic/hidraw", 0x1B1C, 0x1BBA,
                           report_descriptor=command_descriptor())
    driver = CorsairDriver(gated_simulation_spec(spec, gate), transport,
                           gate or WriteGate({spec.id}), node=node)
    driver.open()
    return driver, driver.read(), device, transport


def receiver_node(pid=0x1BA6):
    return HidNode(b"/dev/hidraw7", 0x1B1C, pid, usages=((0xFF42, 1),),
                   report_descriptor=command_descriptor())


class BragiReadTests(unittest.TestCase):
    def test_invalid_active_stage_and_optional_hardware_error_are_not_hidden(self):
        props = katar_elite()
        props[0x1E] = u32(255)
        with self.assertRaisesRegex(DriverError, "invalid current DPI stage"):
            bragi_driver(devices={0: props})
        device = BragiDevice({0: katar_elite()})
        device.get_refuse[0x0F] = 7
        driver = CorsairDriver(simulation_spec(KATAR_ELITE), bragi_transport(device),
                               node=HidNode(b"/synthetic/hidraw", 0x1B1C, 0x1BBA,
                                            report_descriptor=command_descriptor()))
        with self.assertRaisesRegex(DriverError, "hardware error"):
            driver.read()

    def test_read_reports_the_stored_properties(self):
        driver, config, _, transport = bragi_driver()
        self.assertEqual(transport.sent[0], ("output", frame(0x08, 0x02, 0x13, 0x00)))
        self.assertEqual(config.info["firmware"], "2.5.16")
        self.assertEqual(config.info["battery"], 86)
        profile = config.profile()
        self.assertEqual([(s.x, s.y) for s in profile.dpi.stages],
                         [(400, None), (800, 900), (1200, None), (1600, None), (3200, None)])
        self.assertEqual(profile.dpi.stages[0].color, (0xFF, 0, 0))     # B,G,R on the wire
        self.assertEqual(profile.dpi.stages[4].color, (0, 0xBF, 0xFF))
        self.assertTrue(all(s.enabled for s in profile.dpi.stages))
        self.assertEqual(profile.dpi.active, 1)
        self.assertEqual(profile.polling, 1000)
        sent = {s[1] for s in transport.sent}
        self.assertTrue(all(m[1] == 0x08 and m[2] == 0x02 for m in sent))  # only GetProperty

    def test_single_value_models_read_one_property_per_stage(self):
        props = {0x18: u32(800), 0x19: u32(1600), 0x1A: u32(3200), 0x1F: u32(0b011),
                 0x1E: u32(0), 0x01: u32(3), 0x13: bytes((1, 2, 3, 0))}
        _, config, _, transport = bragi_driver(KATAR_PRO, {0: props})
        dpi = config.profile().dpi
        self.assertEqual([(s.x, s.enabled, s.color) for s in dpi.stages],
                         [(800, True, None), (1600, True, None), (3200, False, None)])
        self.assertEqual(config.profile().polling, 500)
        asked = [int.from_bytes(m[3:5], "little") for _, m in transport.sent]
        self.assertNotIn(0x23, asked)

    def test_status_reports_battery_and_stage(self):
        driver, _, device, _ = bragi_driver()
        device.devices[0][0x1E] = u32(3)
        self.assertEqual(driver.status(), {"battery": 86, "dpi_stage": 3})


class BragiPlanTests(unittest.TestCase):
    def test_coarse_dpi_models_reject_intermediate_values(self):
        for model in ("harpoon-rgb-wireless", "katar-pro", "katar-pro-wireless", "m55-rgb-pro"):
            spec = registry.spec("corsair-" + model)
            props = {0x13: bytes((1, 2, 3, 0)), 0x1F: u32(7), 0x1E: u32(0), 0x01: u32(4)}
            for n in range(spec.dpi.stages):
                props[0x18 + n] = u32(800)
            driver, config, _, _ = bragi_driver(spec, {0: props})
            changed = config.copy()
            changed.profile().dpi.stages[0].x = 201
            with self.subTest(model=model), self.assertRaisesRegex(DriverError, "steps of"):
                driver.plan(config, changed)
            with self.assertRaisesRegex(NotSupported, "DPI is outside model limits"):
                driver.restore({"protocol": "bragi", "properties": {"18": "c9000000"}})

    def test_restricted_m65_ultra_models_require_equal_paired_axes(self):
        for model in ("m65-rgb-ultra", "m65-rgb-ultra-wireless", "m65-rgb-ultra-wireless-white"):
            props = katar_elite()
            for n in range(5):
                props[0x24 + 2 * n] = props[0x23 + 2 * n]
            spec = registry.spec("corsair-" + model)
            driver, config, _, _ = bragi_driver(spec, {0: props})
            changed = config.copy()
            changed.profile().dpi.stages[0] = DpiStage(800, 1600, config.profile().dpi.stages[0].color)
            with self.subTest(model=model), self.assertRaisesRegex(NotSupported, "equal X and Y"):
                driver.plan(config, changed)
            changed.profile().dpi.stages[0].y = 800
            steps = driver.plan(config, changed)
            self.assertEqual([s.data for s in steps], [
                frame(0x08, 0x01, 0x23, 0, 0x20, 0x03, 0, 0),
                frame(0x08, 0x01, 0x24, 0, 0x20, 0x03, 0, 0)])
            for values in ({"24": "20030000"}, {"23": "20030000", "24": "40060000"}):
                with self.assertRaisesRegex(NotSupported, "equal paired"):
                    driver.restore({"protocol": "bragi", "properties": values})

    def test_restore_orders_each_stage_before_the_next(self):
        driver, _, device, _ = bragi_driver()
        order = [0x23, 0x24, 0x2F, 0x25, 0x26, 0x30, 0x1F, 0x1E, 0x01]
        image = {"protocol": "bragi", "properties": {
            f"{p:02x}": device.devices[0][p].hex() for p in reversed(order)}}
        driver.restore(image)
        self.assertEqual([p for _, p, _ in device.sets], order)

    def test_unsupported_colour_property_cannot_be_planned_or_restored(self):
        props = {0x18: u32(800), 0x19: u32(1600), 0x1A: u32(3200), 0x1F: u32(7),
                 0x1E: u32(0), 0x01: u32(4)}
        driver, config, _, transport = bragi_driver(KATAR_PRO, {0: props})
        changed = config.copy()
        changed.profile().dpi.stages[0].color = (0x12, 0x34, 0x56)
        with self.assertRaisesRegex(NotSupported, "not successfully read"):
            driver.plan(config, changed)
        transport.sent.clear()
        with self.assertRaises(NotSupported):
            driver.restore({"protocol": "bragi", "properties": {"2f": "56341200"}})
        self.assertEqual(transport.sent, [])

    def test_only_changed_properties_are_set(self):
        driver, config, device, _ = bragi_driver()
        new = config.copy()
        stages = new.profile().dpi.stages
        stages[1] = DpiStage(1000, 1100, stages[1].color)
        stages[0] = DpiStage(400, None, (0x12, 0x34, 0x56))
        stages[2].enabled = False
        new.profile().dpi.active = 3
        new.profile().polling = 500
        steps = driver.plan(config, new)
        self.assertEqual([s.data for s in steps], [
            frame(0x08, 0x01, 0x2F, 0x00, 0x56, 0x34, 0x12, 0x00),     # stage 1 colour B,G,R
            frame(0x08, 0x01, 0x25, 0x00, 0xE8, 0x03, 0x00, 0x00),     # stage 2 X 1000
            frame(0x08, 0x01, 0x26, 0x00, 0x4C, 0x04, 0x00, 0x00),     # stage 2 Y 1100
            frame(0x08, 0x01, 0x1F, 0x00, 0x1B, 0x00, 0x00, 0x80),     # mask, sniper kept
            frame(0x08, 0x01, 0x1E, 0x00, 0x03, 0x00, 0x00, 0x00),     # stage 4 current
            frame(0x08, 0x01, 0x01, 0x00, 0x03, 0x00, 0x00, 0x00),     # 500 Hz
        ])
        driver.execute(steps)
        self.assertEqual(len(device.sets), 6)
        self.assertEqual(device.devices[0][0x1F], u32(0x8000001B))
        self.assertEqual(driver.plan(new, new), [])

    def test_single_value_models_set_one_property(self):
        props = {0x18: u32(800), 0x19: u32(1600), 0x1A: u32(3200), 0x1F: u32(0b111),
                 0x1E: u32(0), 0x01: u32(4)}
        driver, config, _, _ = bragi_driver(KATAR_PRO, {0: props})
        new = config.copy()
        new.profile().dpi.stages[2] = DpiStage(2400)
        self.assertEqual([s.data for s in driver.plan(config, new)],
                         [frame(0x08, 0x01, 0x1A, 0x00, 0x60, 0x09, 0x00, 0x00)])
        new.profile().dpi.stages[2] = DpiStage(2400, 1200)
        with self.assertRaises(NotSupported):
            driver.plan(config, new)

    def test_a_refused_property_stops_the_write(self):
        driver, config, device, _ = bragi_driver()
        device.refuse[0x01] = 3                       # InvalidState
        with self.assertRaisesRegex(DriverError, "invalid state"):
            driver.write(config, _with(config, polling=125))

    def test_lighting_and_buttons_are_refused(self):
        driver, config, _, _ = bragi_driver()
        new = config.copy()
        new.profile().buttons["dpi"] = act.make("disabled")
        with self.assertRaises(NotSupported):
            driver.plan(config, new)

    def test_incorrect_polling_operation_is_refused(self):
        driver, config, device, transport = bragi_driver(gate=WriteGate())
        steps = driver.plan(config, _with(config, polling=250))
        transport.sent.clear()
        with self.assertRaises(WriteBlocked):
            driver.execute(steps)
        self.assertEqual((transport.sent, device.sets), ([], []))

    def test_backup_and_restore_round_trip(self):
        driver, config, device, _ = bragi_driver()
        image = driver.backup()
        self.assertEqual(image["properties"]["1f"], "1f000080")
        self.assertNotIn("13", image["properties"])           # firmware is not restorable
        driver.write(config, _with(config, polling=125))
        driver.restore(image)
        self.assertEqual(device.devices[0][0x01], u32(4))


class BragiReceiverTests(unittest.TestCase):
    def test_extended_receiver_identifies_address_eight_without_bitmap_offset_guess(self):
        device = BragiDevice({0: {0x36: u32(1)}, 8: {**katar_elite(), 0x12: u32(0x1BBA)}},
                             numbered=True, extended=True, input_size=48, output_size=32)
        transport = bragi_transport(device, "BP04+RH")
        node = replace(receiver_node(), report_descriptor=command_descriptor(48, 32, True))
        driver = CorsairDriver(simulation_spec(KATAR_ELITE), transport, node=node)
        config = driver.read()
        self.assertEqual(config.info["receiver"], "subdevice 8")
        steps = driver.plan(config, _with(config, polling=500))
        self.assertEqual(steps[0].data[:10], b"\x02\x08\x01\x01\x01\x00\x03\x00\x00\x00")
        driver.execute(steps)
        self.assertEqual(device.sets, [(8, 1, u32(3))])

    def devices(self, pid=0x1BBA):
        return {0: {0x36: u32(0b1)}, 1: {**katar_elite(), 0x12: u32(pid)}}

    def test_probe_names_the_paired_mouse(self):
        node = receiver_node()
        found = registry.match([node], opener=lambda n: bragi_transport(
            BragiDevice(self.devices())))
        self.assertEqual([spec.id for spec, _ in found], [KATAR_ELITE.id])
        nothing = registry.match([node], opener=lambda n: bragi_transport(
            BragiDevice({0: {0x36: u32(0)}})))
        self.assertEqual(nothing, [])

    def test_probe_sends_identification_requests_only(self):
        transport = bragi_transport(BragiDevice(self.devices()))
        cls = driver_class("corsair")
        synthetic = [simulation_spec(s) for s in (KATAR_ELITE, KATAR_PRO)]
        present = cls.probe(receiver_node(), transport, synthetic)
        self.assertEqual(present, synthetic[:1])
        self.assertEqual([m for _, m in transport.sent],
                         [frame(0x08, 0x02, 0x36, 0)] +
                         [frame(8 | address, 2, 0x12, 0) for address in range(1, 8)])

    def test_a_mouse_behind_the_receiver_is_addressed_as_its_subdevice(self):
        driver, config, device, transport = bragi_driver(
            devices=self.devices(), node=receiver_node())
        self.assertEqual(config.info["receiver"], "subdevice 1")
        self.assertEqual(config.profile().polling, 1000)
        steps = driver.plan(config, _with(config, polling=2000))
        self.assertEqual([s.data for s in steps],
                         [frame(0x09, 0x01, 0x01, 0x00, 0x05, 0x00, 0x00, 0x00)])
        driver.execute(steps)
        self.assertEqual(device.sets, [(1, 0x01, u32(5))])

    def test_an_unpaired_receiver_is_reported(self):
        with self.assertRaisesRegex(DriverError, "not connected"):
            bragi_driver(devices=self.devices(pid=0x1B98), node=receiver_node())


class BragiTransportTests(unittest.TestCase):
    def test_vendor_protocol_flags_select_ids_header_and_descriptor_lengths(self):
        for numbered, extended in ((False, False), (True, False), (False, True), (True, True)):
            with self.subTest(numbered=numbered, extended=extended):
                version = "BP04" + ("+" + ("R" if numbered else "") + ("H" if extended else "")
                                     if numbered or extended else "")
                device = BragiDevice({0: katar_elite()}, numbered=numbered, extended=extended,
                                     input_size=48, output_size=32)
                transport = bragi_transport(device, version)
                node = HidNode(b"/synthetic/hidraw", 0x1B1C, 0x1BBA,
                               report_descriptor=command_descriptor(48, 32, numbered))
                driver = CorsairDriver(simulation_spec(KATAR_ELITE), transport, node=node)
                config = driver.read()
                self.assertEqual(config.info["battery"], 86)
                expected = (bytes((2 if numbered else 0,)) +
                            (b"\x00\x01\x02" if extended else b"\x08\x02") + b"\x13\x00")
                self.assertEqual(transport.sent[0], ("output", expected.ljust(33, b"\x00")))
                steps = driver.plan(config, _with(config, polling=500))
                prefix = (bytes((2 if numbered else 0,)) +
                          (b"\x00\x01\x01" if extended else b"\x08\x01") +
                          b"\x01\x00\x03\x00\x00\x00")
                self.assertEqual(steps[0].data, prefix.ljust(33, b"\x00"))
                driver.execute(steps)
                self.assertEqual(device.sets, [(0, 1, u32(3))])

    def test_protocol_descriptor_disagreement_stops_before_command_io(self):
        node = HidNode(b"/synthetic/hidraw", 0x1B1C, 0x1BBA,
                       report_descriptor=command_descriptor())
        for version in ("BP00+R", "BP04+X", "P00", ""):
            transport = bragi_transport(BragiDevice({0: katar_elite()}), version)
            with self.subTest(version=version), self.assertRaises(NotSupported):
                CorsairDriver(simulation_spec(KATAR_ELITE), transport, node=node).read()
            self.assertEqual(transport.sent, [])

    def test_timeout_and_header_errors(self):
        request = frame(0x08, 0x02, 0x01, 0x00)
        with self.assertRaisesRegex(DriverError, "no answer"):
            bragi_exchange(RecordingTransport(lambda *args: b""), request)
        for error, label in ((1, "device is busy"), (15, "malformed report")):
            def answer(op, data, length):
                return message(error << 4, 0x02, 0) if op == "read" else b""
            with self.subTest(error=error), self.assertRaisesRegex(DriverError, label):
                bragi_exchange(RecordingTransport(answer), request)


if __name__ == "__main__":
    unittest.main()
