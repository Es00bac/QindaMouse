"""Host-source Razer checks; no updater/image oracle or device is used."""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
import unittest

from qindamouse import registry, parity
from qindamouse.driver import DriverError, HidNode, NotSupported, WriteStep, WriteGate
from qindamouse.drivers.razer import RazerDriver, polling_report
from qindamouse.transport import RecordingTransport

NAGA = registry.spec("razer-naga-pro")
FEATURE_DESCRIPTOR = bytes.fromhex("05010902a1010600ff09017508955ab102c0")
CABLE = HidNode(b"/dev/hidraw3", 0x1532, 0x008F, interface=0, usages=((1, 2),),
                report_descriptor=FEATURE_DESCRIPTOR,physical_id='/usb/cable')
RECEIVER = HidNode(b"/dev/hidraw4", 0x1532, 0x0090, interface=0, usages=((1, 2),),
                   report_descriptor=FEATURE_DESCRIPTOR,physical_id='/usb/receiver')
ROOT = Path(__file__).resolve().parent.parent


class HostMouse:
    """Independent host-source reply model; no hardware and no vendor code."""
    def __init__(self, interval=2):
        self.interval = interval
        self.request = None
        self.mutate = lambda reply: reply

    def __call__(self, op, arg, length):
        if op == "feature":
            self.request = bytes(arg)
            if arg[7:9] == b"\0\x05":
                self.interval = arg[9]
        elif op == "get-feature":
            from functools import reduce
            from operator import xor
            reply = bytearray(self.request)
            reply[1] = 2
            reply[9] = self.interval
            reply[89] = reduce(xor, reply[3:89], 0)
            return self.mutate(reply)
        return b""


def unknown_state(spec=NAGA):
    return RazerDriver(spec, RecordingTransport()).read()


class HostPollingTests(unittest.TestCase):
    def test_complete_buffers_match_genuine_native_reference_fixtures(self):
        """These are captured vendor instructions, not a test-side encoder."""
        driver = RazerDriver(NAGA, RecordingTransport(), node=CABLE)
        old = unknown_state()
        for hz in (125, 250, 500, 1000):
            with self.subTest(hz=hz):
                fixture = json.loads((ROOT / "tests/fixtures/razer" /
                                      f"naga-pro-polling-{hz}.json").read_text())
                self.assertEqual(fixture["oracle"]["kind"], "ghidra-pcode-host")
                self.assertEqual(fixture["oracle"]["inputs"]["polling_hz"], hz)
                self.assertEqual(fixture["oracle"]["entry"], "0x10021ec0")
                report = bytes.fromhex(fixture["reports"][0]["data"])
                self.assertEqual(len(report), 91)
                self.assertEqual(polling_report(hz), report)
                if hz in NAGA.polling:
                    new = old.copy()
                    new.profile().polling = hz
                    self.assertEqual([step.data for step in driver.plan(old, new)], [report])
        self.assertEqual(driver.transport.sent, [])

    def test_preview_is_limited_to_proved_sender_and_ui_choices(self):
        for spec, node, hz in ((NAGA, RECEIVER, 500), (NAGA, None, 500),
                               (NAGA, CABLE, 250),
                               (registry.spec("razer-naga-v2-pro"), CABLE, 500)):
            driver = RazerDriver(spec, RecordingTransport(), node=node)
            old = unknown_state(spec)
            new = old.copy()
            new.profile().polling = hz
            with self.subTest(model=spec.id, node=node, hz=hz), self.assertRaises(NotSupported):
                driver.plan(old, new)
            self.assertEqual(driver.transport.sent, [])
        for hz in (True, 0, 200, 8000):
            with self.subTest(invalid_hz=hz), self.assertRaises(NotSupported):
                polling_report(hz)


class VerificationTests(unittest.TestCase):
    def test_all_models_read_unknown_state_and_status_without_traffic(self):
        specs = [s for s in registry.load_specs().values() if s.family == "razer"]
        self.assertEqual(len(specs), 5)
        for spec in specs:
            with self.subTest(model=spec.id):
                transport = RecordingTransport()
                driver = RazerDriver(spec, transport, WriteGate({spec.id}))
                config = driver.read()
                self.assertIn("unavailable", config.info)
                self.assertIsNone(config.profile().dpi)
                self.assertIsNone(config.profile().polling)
                self.assertTrue(all(a == {"kind": "default"} for a in config.profile().buttons.values()))
                self.assertEqual(driver.status(), {})
                self.assertEqual(driver.plan(config, config.copy()), [])
                with self.assertRaisesRegex(NotSupported, "configuration channel"):
                    driver.execute([])
                self.assertEqual(transport.sent, [])
                self.assertIn("battery", parity.gaps(spec))
                self.assertTrue(set(spec.driver["write_verification"]["pending"]).issubset(
                    parity.gaps(spec)))

    def test_wired_polling_read_and_write_work_without_hardware_opt_in(self):
        mouse = HostMouse()
        transport = RecordingTransport(mouse)
        driver = RazerDriver(NAGA, transport, WriteGate(), CABLE)
        old = driver.read()
        self.assertEqual(old.profile().polling, 500)
        request = next(data for op, data in transport.sent if op == "feature")
        self.assertEqual(request, bytes.fromhex("00001f00000001008500") + bytes(79) + b"\x84\0")
        changed = old.copy()
        changed.profile().polling = 1000
        driver.write(old, changed)
        self.assertEqual(driver.read().profile().polling, 1000)

    def test_bad_or_busy_replies_never_resend_a_mutating_request(self):
        def corrupt(index, value):
            def mutate(reply):
                reply[index] = value
                return reply
            return mutate
        for mutate in (lambda r: r[:-1], corrupt(0, 9), corrupt(2, 0x9F), corrupt(8, 0x85),
                       corrupt(1, 3), corrupt(1, 1), corrupt(89, 0xFF), corrupt(6, 2)):
            with self.subTest(mutate=mutate):
                mouse = HostMouse()
                mouse.mutate = mutate
                transport = RecordingTransport(mouse)
                driver = RazerDriver(NAGA, transport, WriteGate(), CABLE)
                with self.assertRaises(DriverError):
                    driver.execute([WriteStep("feature", polling_report(1000))])
                self.assertEqual([data for op, data in transport.sent if op == "feature"],
                                 [polling_report(1000)])

    def test_missing_or_wrong_feature_descriptor_never_sends_a_request(self):
        for descriptor in (b"", bytes.fromhex("75089559b102"), b"\x75"):
            transport = RecordingTransport()
            driver = RazerDriver(NAGA, transport, node=replace(CABLE, report_descriptor=descriptor))
            self.assertIn("unavailable", driver.read().info)
            with self.assertRaises(NotSupported):
                driver.execute([WriteStep("feature", polling_report(1000))])
            self.assertEqual(transport.sent, [])

    def test_exact_model_audit_preserves_windows_controls_and_conditions(self):
        audit = json.loads((ROOT / "docs/verification/razer-windows-audit.json").read_text())
        for model, facts in audit.items():
            spec = registry.spec(model)
            with self.subTest(model=model):
                self.assertEqual(list(spec.windows), facts["windows"])
                self.assertIn("RAZER HYPERSHIFT", facts["assignment_functions"])
                self.assertIn("action:text", spec.windows)
                self.assertIn("app-profiles", spec.windows)
                self.assertIn("setting:asymmetric-cutoff", spec.windows)
                self.assertFalse(any("updater" in source.lower() for source in spec.sources))
        for model in ("razer-naga-v2-hyperspeed", "razer-deathadder-v3-pro"):
            self.assertNotIn("lighting", registry.spec(model).windows)
        self.assertNotIn("setting:scroll-tension", registry.spec("razer-naga-v2-hyperspeed").windows)
        self.assertIn("setting:scroll-custom-curve", registry.spec("razer-naga-v2-pro").windows)
        self.assertIn("macros", registry.spec("razer-basilisk-v3-pro").windows)


class MatchTests(unittest.TestCase):
    def test_all_audited_razer_models_choose_the_configuration_capability(self):
        from dataclasses import replace
        for spec in registry.load_specs().values():
            if spec.vendor!='Razer':continue
            for usb in spec.usb:
                config=replace(CABLE,vid=usb.vid,pid=usb.pid,interface=7,
                               usages=((0x0c,1),),report_descriptor=FEATURE_DESCRIPTOR)
                mouse=replace(config,path=b'/dev/hidraw1',interface=0,
                              usages=((1,2),),report_descriptor=b'\x75\x08\x95\x08\x81\x02')
                with self.subTest(model=spec.id,pid=usb.pid):
                    self.assertEqual(registry.match([mouse,config],{spec.id:spec}),[(spec,config)])
                    preferred=replace(config,path=b'/dev/preferred',interface=usb.preferred_interface)
                    self.assertEqual(registry.match([config,preferred],{spec.id:spec}),[(spec,preferred)])

    def test_runtime_feature_capability_selects_collection_and_known_exclusion(self):
        other_interface = replace(RECEIVER, path=b"/dev/hidraw6", interface=2,
                                  usages=((1, 6), (1, 2), (0x0C, 1)))
        found = registry.match([CABLE, RECEIVER, other_interface])
        self.assertEqual([(s.id, n.interface, n.pid) for s, n in found],
                         [(NAGA.id, 0, 0x008F), (NAGA.id, 0, 0x0090)])
        moved = replace(CABLE, interface=3)
        self.assertEqual(registry.match([moved]), [(NAGA, moved)])
        self.assertEqual(registry.match([replace(CABLE, report_descriptor=b"")]), [])
        excluded = replace(CABLE, path=b"/dev/hidraw7", pid=0x110E)
        self.assertEqual(registry.match([excluded]), [])


if __name__ == "__main__":
    unittest.main()
