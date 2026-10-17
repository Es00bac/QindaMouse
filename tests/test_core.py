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
        self.assertIsNotNone(check_action(mmo, act.make("dpi", op="shift")))
        self.assertIsNotNone(check_action(mmo, act.make("macro", slot=15)))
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
        self.spec = _mmo_with()       # synthetic policy fixture; real proof gate is tested separately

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
            s.set_binding("side-1", act.make("macro", slot=15))
        with self.assertRaises(SessionError):
            s.set_dpi(DpiConfig([DpiStage(250)], 0))
        with self.assertRaises(SessionError):
            s.set_polling(333)

    def test_support_labels_do_not_require_hardware_confirmation_or_opt_in(self):
        gate = WriteGate()
        for level in ("decoded", "read-verified", "verified"):
            spec = _mmo_with(support=level)
            self.assertTrue(gate.allowed(spec))
            self.assertFalse(spec.writes_need_opt_in)
            gate.check(spec)
        self.assertTrue(MouseSession(self.session.config_dir).gate.allowed(self.spec))

    def test_export_import_round_trip(self):
        s = self.session
        s.connect(DeviceEntry(self.spec, None))
        s.set_binding("side-2", act.make("mouse", button="back"))
        path = Path(self.tmp.name) / "export.json"
        s.export_config(path)
        s.discard()
        s.import_config(path)
        self.assertEqual(s.staged.profile().buttons["side-2"]["button"], "back")

    def test_no_registered_model_requires_physical_confirmation_opt_in(self):
        for spec in registry.load_specs().values():
            with self.subTest(model=spec.id):
                self.assertFalse(spec.writes_need_opt_in)



def _mmo_with(**extra):
    """The Venus MMO spec plus parity fields, validated like a spec file."""
    import json
    from qindamouse.model import spec_from_dict
    data = json.loads((registry.DEVICES_DIR / "utechsmart-venus-mmo.json").read_text())
    data.get("driver", {}).pop("write_verification", None)
    data["windows"] = []              # synthetic contract, independent of the current model audit
    data.update(extra)
    return spec_from_dict(data)


SETTINGS = [
    {"id": "lod", "label": "Lift-off distance", "type": "choice",
     "choices": [[1, "1 mm"], [2, "2 mm"]], "default": 1},
    {"id": "angle-snapping", "label": "Angle snapping", "type": "bool", "default": False},
    {"id": "debounce", "label": "Debounce", "type": "range", "min": 0, "max": 30, "step": 2,
     "unit": "ms", "default": 4, "scope": "profile"},
]


class ParityContractTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.session = MouseSession(root / "config", root / "data")

    def tearDown(self):
        self.tmp.cleanup()

    def test_settings_are_validated_staged_and_exported(self):
        from qindamouse.model import SpecError
        spec = _mmo_with(settings=SETTINGS)
        s = self.session
        s.connect(DeviceEntry(spec, None))
        self.assertEqual(s.staged.settings, {"lod": 1, "angle-snapping": False})
        self.assertEqual(s.staged.profile(2).settings, {"debounce": 4})
        s.set_setting("lod", 2)
        s.set_setting("debounce", 8, profile=2)
        for setting_id, bad in (("lod", 3), ("debounce", 5), ("angle-snapping", "yes"),
                                ("telepathy", 1)):
            with self.assertRaises(SessionError):
                s.set_setting(setting_id, bad)
        self.assertEqual([(c.kind, c.profile, c.describe(spec)) for c in s.changes()],
                         [("setting", 2, "profile 3: Debounce: 8 ms"),
                          ("setting", -1, "Lift-off distance: 2 mm")])
        path = Path(self.tmp.name) / "export.json"
        s.export_config(path)
        s.discard()
        s.import_config(path)
        self.assertEqual((s.staged.settings["lod"], s.staged.profile(2).settings["debounce"]),
                         (2, 8))
        for broken in ([dict(SETTINGS[0], default=3)], [SETTINGS[1], SETTINGS[1]],
                       [dict(SETTINGS[2], type="slider")], [dict(SETTINGS[2], default=5)]):
            with self.assertRaises(SpecError):
                _mmo_with(settings=broken)

    def test_lighting_directions_and_extra_colours_follow_the_zone(self):
        from qindamouse.model import SpecError
        import json
        data = json.loads((registry.DEVICES_DIR / "utechsmart-venus-mmo.json").read_text())
        zones = data["lighting"]["zones"]
        zones[0] = dict(zones[0], colors=2, directions=["left", "right"])
        spec = _mmo_with(lighting={"zones": zones})
        s = self.session
        s.connect(DeviceEntry(spec, None))
        zone = spec.zones[0]
        s.set_zone(zone.id, ZoneState(zone.modes[-1], (255, 0, 0), colors=((0, 0, 255),),
                                      direction="right"))
        with self.assertRaises(SessionError):
            s.set_zone(zone.id, ZoneState(zone.modes[-1], direction="up"))
        with self.assertRaises(SessionError):
            s.set_zone(zone.id, ZoneState(zone.modes[-1], colors=((1, 2, 3), (4, 5, 6))))
        zones[0]["directions"] = ["sideways"]
        with self.assertRaises(SpecError):
            _mmo_with(lighting={"zones": zones})

    def test_windows_gaps_name_what_is_still_missing(self):
        from qindamouse import parity
        from qindamouse.model import SpecError
        plain = _mmo_with()
        self.assertIsNone(parity.gaps(plain))           # not audited
        spec = _mmo_with(family="test-parity-contract", settings=SETTINGS, windows=[
            "buttons", "action:key", "action:layer-shift", "setting:lod", "setting:motion-sync",
            "pairing", "polling", "zone:logo"])
        self.assertEqual(parity.gaps(spec), ["action:layer-shift", "setting:motion-sync", "pairing"])
        self.assertEqual([parity.label(spec, f) for f in parity.gaps(spec)],
                         ["Shift layer bindings", "Motion sync", "Receiver pairing"])
        for bad in (["telepathy"], ["setting:"], ["sound:loud"]):
            with self.assertRaises(SpecError):
                _mmo_with(windows=bad)

    def test_host_side_features_count_as_provided(self):
        from dataclasses import replace
        from qindamouse import parity
        spec = _mmo_with(windows=["buttons", "software-macros", "app-profiles",
                                  "action:text", "action:command", "action:host-macro",
                                  "action:macro"])
        spec = replace(spec, family="test-host-features",
                       actions=tuple(kind for kind in spec.actions if kind != "macro"))
        # The input service performs these on the computer, like the vendors'
        # Windows software; only the firmware macro binding is still missing.
        self.assertEqual(parity.gaps(spec), ["action:macro"])
        have = parity.provided(spec)
        for feature in ("software-macros", "app-profiles", "action:text",
                        "action:command", "action:host-macro"):
            self.assertIn(feature, have)
        self.assertNotIn("action:macro", have)

    def test_layer_bindings_live_beside_the_base_bindings(self):
        from qindamouse import parity
        from qindamouse.model import SpecError
        import json
        data = json.loads((registry.DEVICES_DIR / "utechsmart-venus-mmo.json").read_text())
        data["buttons"][3]["layer_defaults"] = {"shift": {"kind": "disabled"}}
        spec = _mmo_with(family="test-parity-contract",
                         layers=[{"id": "shift", "label": "Shift"}], buttons=data["buttons"],
                         windows=["buttons", "layers"])
        side = data["buttons"][3]["id"]
        s = self.session
        s.connect(DeviceEntry(spec, None))
        buttons = s.staged.profile().buttons
        self.assertEqual(buttons[f"{side}@shift"], {"kind": "disabled"})
        self.assertEqual(len(buttons), 2 * len(spec.buttons))
        s.set_binding(f"{side}@shift", act.make("key", usage=0x05))
        with self.assertRaises(KeyError):
            s.set_binding(f"{side}@fn", act.make("key", usage=0x05))
        change = s.changes()[0]
        self.assertEqual(change.key, f"{side}@shift")
        self.assertIn(spec.binding_label(f"{side}@shift"), change.describe(spec))
        self.assertTrue(spec.binding_label(f"{side}@shift").endswith(" (Shift)"))
        self.assertEqual(parity.gaps(spec), [])
        with self.assertRaises(SpecError):
            _mmo_with(layers=[{"id": "a@b", "label": "Bad"}])

    def test_factory_values_drive_defaults_and_reset(self):
        from qindamouse.model import SpecError
        factory = {"dpi": {"stages": [{"x": 800}, {"x": 1600}], "active": 1}, "polling": 500,
                   "lighting": {"logo": {"mode": "steady", "color": [255, 0, 0]}}}
        spec = _mmo_with(factory=factory, settings=SETTINGS, family="test-factory-contract")
        s = self.session
        s.connect(DeviceEntry(spec, None))
        self.assertEqual([st.x for st in s.staged.profile().dpi.stages], [800, 1600])
        self.assertEqual(s.staged.profile().polling, 500)
        s.set_dpi(DpiConfig([DpiStage(400)], 0))
        s.set_setting("lod", 2)
        s.stage_factory_defaults()
        self.assertEqual([st.x for st in s.staged.profile().dpi.stages], [800, 1600])
        self.assertEqual(s.staged.settings["lod"], 1)
        self.assertEqual(s.changes(), [])             # the demo started at factory values
        for bad in ({"dpi": {"stages": [{"x": 99999}]}}, {"polling": 333}, {"colour": 1}):
            with self.assertRaises(SpecError):
                _mmo_with(factory=bad)

    def test_operations_run_behind_the_gate_with_a_backup(self):
        import dataclasses
        from qindamouse.driver import _DRIVERS, Driver, Operation, WriteStep, register
        from qindamouse.model import default_config
        from qindamouse.transport import RecordingTransport

        @register
        class PairingDriver(Driver):
            family = "test-pairing"
            features = frozenset({"pairing"})

            def read(self):
                return default_config(self.spec)

            def plan(self, old, new):
                return []

            def operations(self):
                return [Operation("pair", "Pair receiver", confirm="Turn the mouse on.")]

            def operation_steps(self, op_id):
                return [WriteStep("feature", b"\x08\x0a", "start pairing")]

        self.addCleanup(_DRIVERS.pop, "test-pairing")
        spec = dataclasses.replace(_mmo_with(), id="test-pairing-mmo",
                                   family="test-pairing", support="decoded",
                                   windows=("pairing",))
        from qindamouse import parity
        self.assertEqual(parity.gaps(spec), [])
        s = self.session
        transport = RecordingTransport()
        s.entry = DeviceEntry(spec, HidNode(b"/dev/hidraw-test", 0x04D9, 0xFC55))
        s.driver = PairingDriver(spec, transport, s.gate)
        s._set_device_config(s.driver.read())
        self.assertEqual([op.id for op in s.operations()], ["pair"])
        self.assertEqual(transport.sent, [])
        s.set_polling(spec.polling[0])
        with self.assertRaises(SessionError):          # staged edits come first
            s.run_operation("pair")
        s.discard()
        self.assertEqual(s.run_operation("pair"), "Pair receiver: done")
        self.assertEqual(transport.sent, [("feature", b"\x08\x0a")])
        self.assertEqual(len(s.backups()), 1)


class ProtocolVerificationTests(unittest.TestCase):
    def pending_spec(self):
        return _mmo_with(windows=["buttons", "dpi"], driver={
            "write_verification": {"pending": ["buttons"],
                                   "reason": "The button-report checksum is incorrect for this revision."}})

    def test_experimental_opt_in_cannot_bypass_missing_protocol_proof(self):
        from dataclasses import replace
        from qindamouse.driver import Driver, WriteStep
        from qindamouse.transport import RecordingTransport
        spec = self.pending_spec()
        gate = WriteGate({spec.id})
        transport = RecordingTransport()
        driver = Driver(spec, transport, gate)
        self.assertFalse(gate.allowed(spec))
        with self.assertRaisesRegex(WriteBlocked, "pending protocol verification"):
            driver.execute([WriteStep("feature", b"\x01\x02")])
        self.assertEqual(transport.sent, [])
        self.assertFalse(gate.allowed(replace(spec, support="verified")))
        cleared = replace(spec, driver={"write_verification": {"pending": []}})
        self.assertTrue(gate.allowed(cleared))
        Driver(cleared, transport, gate).execute([WriteStep("feature", b"\x01\x02")])
        self.assertEqual(transport.sent, [("feature", b"\x01\x02")])

    def test_unresolved_buttons_do_not_block_polling_and_scope_does_not_leak(self):
        from qindamouse.driver import Driver, WriteStep
        from qindamouse.model import default_config
        from qindamouse.transport import RecordingTransport

        class PartialDriver(Driver):
            def plan(self, old, new):
                return [WriteStep("feature", b"\x08\x04")]

        spec = self.pending_spec()
        transport = RecordingTransport()
        driver = PartialDriver(spec, transport)
        before = default_config(spec)
        after = before.copy()
        after.profile().polling = next(rate for rate in spec.polling
                                       if rate != before.profile().polling)
        driver.write(before, after)
        self.assertEqual(transport.sent, [("feature", b"\x08\x04")])
        after.profile().buttons["side-1"] = act.make("key", usage=4)
        with self.assertRaises(WriteBlocked):
            driver.write(before, after)
        with self.assertRaises(WriteBlocked):
            driver.execute([WriteStep("feature", b"\x08\x07")])
        self.assertEqual(transport.sent, [("feature", b"\x08\x04")])

    def test_failed_write_restores_unscoped_restrictions(self):
        from qindamouse.driver import Driver, WriteStep
        from qindamouse.model import default_config
        from qindamouse.transport import RecordingTransport

        class FailingDriver(Driver):
            def plan(self, old, new):
                raise ValueError("cannot encode this setting")

        spec = self.pending_spec()
        driver = FailingDriver(spec, RecordingTransport())
        before = default_config(spec)
        after = before.copy()
        after.profile().polling = next(rate for rate in spec.polling
                                       if rate != before.profile().polling)
        with self.assertRaisesRegex(ValueError, "cannot encode"):
            driver.write(before, after)
        with self.assertRaises(WriteBlocked):
            driver.execute([WriteStep("feature", b"\x08\x07")])
        self.assertEqual(driver.transport.sent, [])

    def test_unresolved_buttons_do_not_block_a_supported_pairing_operation(self):
        from qindamouse.driver import Driver, Operation, WriteStep
        from qindamouse.transport import RecordingTransport

        class PairDriver(Driver):
            def operations(self):
                return [Operation("pair", "Pair")]

            def operation_steps(self, op_id):
                return [WriteStep("feature", b"\x08\x05")]

        driver = PairDriver(self.pending_spec(), RecordingTransport())
        self.assertEqual(driver.run_operation("pair"), "Pair: done")
        self.assertEqual(driver.transport.sent, [("feature", b"\x08\x05")])
        with self.assertRaises(WriteBlocked):
            driver.execute([WriteStep("feature", b"\x08\x07")])

    def test_pending_features_are_gaps_and_hardware_ui_explains_the_block(self):
        from qindamouse import parity
        from qindamouse.ui import present
        spec = self.pending_spec()
        self.assertEqual(parity.gaps(spec), ["buttons"])
        node = HidNode(b"/synthetic/hidraw", 0x04D9, 0xFC55)
        hardware = present.device_map(DeviceEntry(spec, node), None, True, False)
        self.assertTrue(hardware["verificationPending"])
        self.assertIn("checksum", hardware["verificationReason"])
        self.assertIn("unavailable", hardware["supportInfo"]["detail"])
        demo = present.device_map(DeviceEntry(spec, None), None, True, True)
        self.assertFalse(demo["verificationPending"])
        self.assertTrue(demo["writable"])
        with tempfile.TemporaryDirectory() as tmp:
            session = MouseSession(Path(tmp) / "config", Path(tmp) / "data")
            session.connect(DeviceEntry(spec, None))
            session.set_binding("side-1", act.make("key", usage=4))
            self.assertTrue(session.plan())
            session.commit()
            self.assertEqual(session.driver.read().profile().buttons["side-1"],
                             act.make("key", usage=4))
            session.disconnect()

    def test_invalid_verification_metadata_is_rejected(self):
        from qindamouse.model import SpecError
        for proof in (None, {}, {"pending": "buttons"}, {"pending": ["buttons"]},
                      {"pending": ["telepathy"], "reason": "missing"},
                      {"pending": ["buttons", "buttons"], "reason": "missing"}):
            with self.subTest(proof=proof), self.assertRaises(SpecError):
                _mmo_with(windows=["buttons"], driver={"write_verification": proof})


if __name__ == "__main__":
    unittest.main()
