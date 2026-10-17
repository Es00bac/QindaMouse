"""Offline checks of the QindaMouse core: specs, art, actions, session."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from qindamouse import actions as act
from qindamouse import art, registry
from qindamouse.driver import HidNode, WriteBlocked, WriteGate
from qindamouse.model import DpiConfig, DpiStage, ZoneState
from qindamouse.session import DeviceEntry, MouseSession, SessionError


class SpecTests(unittest.TestCase):
    def test_every_spec_loads_and_matches_its_art(self):
        specs = registry.load_specs()
        self.assertIn("utechsmart-venus-pro", specs)
        for spec in specs.values():
            with self.subTest(spec=spec.id):
                self.assertEqual(art.check_spec_art(spec), [])

    def test_bootloaders_are_never_matched_or_listed(self):
        import json
        from qindamouse.model import SpecError, spec_from_dict
        spec = registry.spec("utechsmart-venus-pro")
        boot = HidNode(b"/dev/hidraw8", 0x1532, 0x110E)
        data = json.loads((registry.DEVICES_DIR / "utechsmart-venus-pro.json").read_text())
        data["usb"] = [{"vid": "1532", "pid": "110e"}]
        rogue = spec_from_dict(data)
        self.assertEqual(registry.match([boot], {rogue.id: rogue}), [])
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, f"{rogue.id}.json").write_text(json.dumps(data))
            with self.assertRaises(SpecError):
                registry.load_specs(Path(tmp))
        self.assertTrue(spec.usb)

    def test_match_pairs_nodes_with_specs(self):
        node = HidNode(b"/dev/hidraw9", 0x04D9, 0xFC55, interface=2)
        found = registry.match([node])
        self.assertEqual([s.id for s, _ in found], ["utechsmart-venus-mmo"])

    def test_match_claims_the_config_interface_not_the_mouse(self):
        nodes = [HidNode(b"/dev/hidraw%d" % i, 0x25A7, 0xFA08, interface=i) for i in (0, 1)]
        found = registry.match(nodes)
        self.assertEqual([(s.id, n.interface) for s, n in found], [("utechsmart-venus-pro", 1)])

    def test_product_string_tells_rebrands_apart(self):
        import dataclasses
        from qindamouse.model import UsbMatch
        # Synthetic strings: no rebrand's real product string is known here.
        want = UsbMatch(0x25A7, 0xFA08, interface=1, product="Rebrand X")
        node = HidNode(b"/dev/hidraw3", 0x25A7, 0xFA08, interface=1,
                       product="ACME REBRAND X Mouse")
        self.assertTrue(want.matches(node))
        self.assertFalse(want.matches(dataclasses.replace(node, product="2.4G Dual Mode Mouse")))
        self.assertFalse(want.matches(dataclasses.replace(node, product="")))
        venus = registry.spec("utechsmart-venus-pro")
        rebrand = dataclasses.replace(venus, id="rebrand", usb=(want,))
        specs = {"utechsmart-venus-pro": venus, "rebrand": rebrand}
        self.assertEqual([s.id for s, _ in registry.match([node], specs)], ["rebrand"])
        other = dataclasses.replace(node, product="2.4G Dual Mode Mouse")
        self.assertEqual([s.id for s, _ in registry.match([other], specs)],
                         ["utechsmart-venus-pro"])


class ReceiverProbeTests(unittest.TestCase):
    def test_receiver_entries_are_narrowed_by_the_family_probe(self):
        import copy, json
        from qindamouse.driver import Driver, register
        from qindamouse.model import spec_from_dict
        from qindamouse.transport import RecordingTransport

        from qindamouse import driver as drivers_registry

        class PairedDriver(Driver):
            family = "test-receiver"
            asked = []

            @classmethod
            def probe(cls, node, transport, candidates):
                cls.asked.append(sorted(s.id for s in candidates))
                return [s for s in candidates if s.id == "mouse-b"]

        register(PairedDriver)
        self.addCleanup(drivers_registry._DRIVERS.pop, "test-receiver", None)

        base = json.loads((registry.DEVICES_DIR / "utechsmart-venus-pro.json").read_text())
        specs = {}
        for ident in ("mouse-a", "mouse-b"):
            data = copy.deepcopy(base)
            data.update(id=ident, family="test-receiver",
                        usb=[{"vid": "1234", "pid": "5678", "receiver": True}])
            specs[ident] = spec_from_dict(data)
        node = HidNode(b"/dev/hidraw5", 0x1234, 0x5678)
        found = registry.match([node], specs, opener=lambda n: RecordingTransport())
        self.assertEqual([s.id for s, _ in found], ["mouse-b"])
        self.assertEqual(PairedDriver.asked, [["mouse-a", "mouse-b"]])

        # A receiver that cannot be opened keeps every candidate.
        class Broken(RecordingTransport):
            def open(self):
                raise OSError("permission denied")
        found = registry.match([node], specs, opener=lambda n: Broken())
        self.assertEqual(sorted(s.id for s, _ in found), ["mouse-a", "mouse-b"])


class WarningTests(unittest.TestCase):
    def test_driver_warnings_reach_the_session_in_demo_too(self):
        spec = registry.spec("glorious-model-o")
        with tempfile.TemporaryDirectory() as tmp:
            session = MouseSession(Path(tmp) / "c", Path(tmp) / "d")
            session.connect(DeviceEntry(spec, None))
            self.assertEqual(session.warnings(), [])
            button = next(b for b in spec.buttons if b.default["kind"] == "mouse")
            session.set_binding(button.id, act.make("disabled"))
            warnings = session.warnings()
        self.assertEqual(len(warnings), 1)
        self.assertIn("every button", warnings[0])


class ParamLimitTests(unittest.TestCase):
    def test_limits_are_enforced_by_the_session_and_specs(self):
        from qindamouse.model import SpecError, check_action, spec_from_dict
        mmo = registry.spec("utechsmart-venus-mmo")
        self.assertIsNone(check_action(mmo, act.make("key", usage=4, mods=act.MOD_CTRL)))
        self.assertIn("bits 0x20", check_action(mmo, act.make("key", usage=4, mods=act.MOD_RSHIFT)))
        self.assertIsNotNone(check_action(mmo, act.make("dpi", op="cycle")))
        self.assertIsNotNone(check_action(mmo, act.make("macro", slot=0)))
        with tempfile.TemporaryDirectory() as tmp:
            session = MouseSession(Path(tmp) / "c", Path(tmp) / "d")
            session.connect(DeviceEntry(mmo, None))
            with self.assertRaises(SessionError):
                session.set_binding("side-1", act.make("key", usage=4, mods=act.MOD_RALT))
        import json
        data = json.loads((registry.DEVICES_DIR / "utechsmart-venus-mmo.json").read_text())
        data["params"]["dpi.op"] = {"choices": ["cycle"]}      # contradicts the dpi-up default
        with self.assertRaises(SpecError):
            spec_from_dict(data)
        data["params"] = {"dpi.speed": {"min": 1}}
        with self.assertRaises(SpecError):
            spec_from_dict(data)


class DriverContractTests(unittest.TestCase):
    def test_every_family_accepts_the_session_constructor(self):
        # MouseSession.connect builds drivers as (spec, transport, gate, node=...).
        from qindamouse.driver import driver_class, families
        from qindamouse.transport import RecordingTransport
        specs = registry.load_specs().values()
        for family in families():
            spec = next((s for s in specs if s.family == family),
                        registry.spec("utechsmart-venus-pro"))
            node = HidNode(b"/dev/hidraw9", 0x25A7, 0xFA07, interface=1)
            with self.subTest(family=family):
                driver = driver_class(family)(spec, RecordingTransport(), WriteGate(), node=node)
                self.assertIs(driver.node, node)


class ActionTests(unittest.TestCase):
    def test_make_fills_defaults_and_validates(self):
        self.assertEqual(act.make("key", usage=0x1E, mods=act.MOD_CTRL),
                         {"kind": "key", "usage": 0x1E, "mods": 1})
        with self.assertRaises(act.ActionError):
            act.make("mouse", button="sixth")
        with self.assertRaises(act.ActionError):
            act.validate({"kind": "key", "usage": 0x1E, "bogus": 1})

    def test_key_names(self):
        from qindamouse import keys
        self.assertEqual(act.describe(act.make("key", usage=0x1E, mods=act.MOD_CTRL),
                                      keys.key_name), "Ctrl+1")
        self.assertEqual(keys.usage_for("page up"), 0x4B)
        self.assertEqual(keys.consumer_name(0xCD), "Play/Pause")

    def test_describe(self):
        self.assertEqual(act.describe(act.make("key", usage=0x04, mods=3),
                                      key_name=lambda u: "A"), "Ctrl+Shift+A")
        self.assertEqual(act.describe(act.make("dpi", op="stage", stage=2)), "DPI stage 3")


class ArtTests(unittest.TestCase):
    def test_shapes_become_paths(self):
        views = art.load_art("mmo-12-side")
        top = views["top"]
        self.assertIn("left", top.ids("button"))
        self.assertIn("logo", top.ids("zone"))
        rect = next(e for e in top.elements if e.id == "btn-middle")
        self.assertTrue(rect.d.startswith("M ") and rect.d.endswith("Z"))

    def test_forbidden_markup_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "bad.svg").write_text(
                '<svg xmlns="http://www.w3.org/2000/svg"><g id="view-top" '
                'data-viewbox="0 0 10 10"><rect id="btn-a" transform="rotate(3)" '
                'width="1" height="1"/></g></svg>')
            with self.assertRaises(art.ArtError):
                art.load_art("bad", Path(tmp))


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.session = MouseSession(root / "config", root / "data")
        self.spec = registry.spec("utechsmart-venus-mmo")

    def tearDown(self):
        self.tmp.cleanup()

    def test_demo_stage_undo_commit(self):
        s = self.session
        s.connect(DeviceEntry(self.spec, None))
        s.set_binding("side-1", act.make("key", usage=0x04, mods=act.MOD_SHIFT))
        s.set_dpi(DpiConfig([DpiStage(800), DpiStage(1600)], 0))
        s.set_zone("logo", ZoneState("breathing", (255, 0, 0)))
        self.assertEqual([c.kind for c in s.changes()], ["button", "dpi", "zone"])
        self.assertTrue(s.undo())
        self.assertEqual(len(s.changes()), 2)
        self.assertTrue(s.redo())
        steps = s.commit()
        self.assertEqual(len(steps), 3)
        self.assertEqual(s.changes(), [])
        self.assertEqual(s.driver.read().profile().buttons["side-1"]["mods"], act.MOD_SHIFT)

    def test_rejects_what_the_spec_cannot_do(self):
        s = self.session
        s.connect(DeviceEntry(self.spec, None))
        with self.assertRaises(SessionError):
            s.set_binding("side-1", act.make("macro", slot=0))
        with self.assertRaises(SessionError):
            s.set_dpi(DpiConfig([DpiStage(250)], 0))
        with self.assertRaises(SessionError):
            s.set_polling(333)

    def test_gate_blocks_decoded_until_opted_in(self):
        gate = WriteGate()
        self.assertFalse(gate.allowed(self.spec))
        with self.assertRaises(WriteBlocked):
            gate.check(self.spec)
        self.session.set_experimental(self.spec.id, True)
        self.assertTrue(MouseSession(self.session.config_dir).gate.allowed(self.spec))
        self.assertTrue(gate.allowed(registry.spec("utechsmart-venus-pro")))

    def test_export_import_round_trip(self):
        s = self.session
        s.connect(DeviceEntry(self.spec, None))
        s.set_binding("side-2", act.make("mouse", button="back"))
        path = Path(self.tmp.name) / "export.json"
        s.export_config(path)
        s.discard()
        s.import_config(path)
        self.assertEqual(s.staged.profile().buttons["side-2"]["button"], "back")


if __name__ == "__main__":
    unittest.main()
