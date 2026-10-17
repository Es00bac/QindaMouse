"""Host-source Razer checks; no updater/image oracle or device is used."""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
import unittest

from qindamouse import registry, parity
from qindamouse.driver import HidNode, NotSupported, WriteBlocked, WriteGate
from qindamouse.drivers.razer import RazerDriver, polling_report
from qindamouse.transport import RecordingTransport

NAGA = registry.spec("razer-naga-pro")
CABLE = HidNode(b"/dev/hidraw3", 0x1532, 0x008F, interface=0, usages=((1, 2),))
RECEIVER = HidNode(b"/dev/hidraw4", 0x1532, 0x0090, interface=0, usages=((1, 2),))
ROOT = Path(__file__).resolve().parent.parent


class HostPollingTests(unittest.TestCase):
    def test_complete_buffers_match_genuine_native_reference_fixtures(self):
        """These are captured vendor instructions, not a test-side encoder."""
        driver = RazerDriver(NAGA, RecordingTransport(), node=CABLE)
        old = driver.read()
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
            old = driver.read()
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
                with self.assertRaisesRegex(WriteBlocked, "pending protocol verification"):
                    driver.execute([])
                self.assertEqual(transport.sent, [])
                self.assertIn("battery", parity.gaps(spec))
                self.assertEqual(parity.gaps(spec), list(spec.windows))

    def test_even_a_synthetic_opt_in_cannot_execute_a_sender_only_preview(self):
        synthetic = replace(NAGA, driver={**NAGA.driver, "write_verification": {"pending": []}})
        transport = RecordingTransport()
        driver = RazerDriver(synthetic, transport, WriteGate({NAGA.id}), CABLE)
        old = driver.read()
        changed = old.copy()
        changed.profile().polling = 500
        steps = driver.plan(old, changed)
        with self.assertRaisesRegex(NotSupported, "reply handling"):
            driver.execute(steps)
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
    def test_retained_conservative_collection_filter_and_known_exclusion(self):
        other_interface = replace(RECEIVER, path=b"/dev/hidraw6", interface=2,
                                  usages=((1, 6), (1, 2), (0x0C, 1)))
        found = registry.match([CABLE, RECEIVER, other_interface])
        self.assertEqual([(s.id, n.interface, n.pid) for s, n in found],
                         [(NAGA.id, 0, 0x008F), (NAGA.id, 0, 0x0090)])
        excluded = replace(CABLE, path=b"/dev/hidraw7", pid=0x110E)
        self.assertEqual(registry.match([excluded]), [])


if __name__ == "__main__":
    unittest.main()
