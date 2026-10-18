"""Headless checks of the QindaMouse window (qindamouse/ui) on demo mice.

Offscreen platform, software renderer, demo devices only: nothing here
opens a hidraw node. Skips where PyQt6's QtQuick or the QindaTK QML module
is missing.
"""
from __future__ import annotations

import dataclasses
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

try:
    from PyQt6 import QtCore, QtGui, QtQml, QtQuick  # noqa: F401
    from PyQt6.QtWidgets import QApplication
except ImportError:  # pragma: no cover - minimal test hosts
    QtCore = None

from qindamouse import registry  # noqa: E402
from qindamouse.session import MouseSession  # noqa: E402


_APP = None


def _qindatk_available() -> bool:
    global _APP
    if QtCore is None:
        return False
    _APP = QApplication.instance() or QApplication([])    # kept alive for the module
    engine = QtQml.QQmlEngine()
    paths = list(engine.importPathList())
    del engine
    return any((Path(p) / "QindaTK" / "qmldir").exists() for p in paths)


@unittest.skipIf(QtCore is None, "PyQt6 QtQuick is not installed")
@unittest.skipUnless(_qindatk_available(), "the QindaTK QML module is not installed")
class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        mmo = registry.spec("utechsmart-venus-mmo")
        cls.decoded = dataclasses.replace(mmo, id="test-decoded-mmo", name="Decoded MMO",
                                          support="decoded", driver={k: v for k, v in mmo.driver.items()
                                                                     if k != "write_verification"})
        import json
        from qindamouse.model import spec_from_dict
        data = json.loads((registry.DEVICES_DIR / "utechsmart-venus-pro.json").read_text())
        data.get("driver", {}).pop("write_verification", None)  # synthetic UI contract fixture
        data.update(id="test-parity-pro", name="Parity Pro", windows=[
            "buttons", "setting:lod", "pairing", "battery"], layers=[
            {"id": "shift", "label": "Shift"}], settings=[
            {"id": "lod", "label": "Lift-off distance", "type": "choice",
             "choices": [[1, "1 mm"], [2, "2 mm"]], "default": 1},
            {"id": "sleep", "label": "Sleep after", "type": "range", "min": 1, "max": 30,
             "unit": "min", "default": 10, "group": "Power"}],
            factory={"polling": data["polling"][-1]})
        cls.parity = spec_from_dict(data)
        cls.no_macros = dataclasses.replace(registry.spec("utechsmart-venus-mmo"),
                                            id="test-no-onboard-macros", macros=None)

    def setUp(self):
        from qindamouse.ui import app as ui_app
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        session = MouseSession(root / "config", root / "data")
        specs = list(registry.load_specs().values()) + [self.decoded, self.parity, self.no_macros]
        args = ui_app.parse_args(["--demo"])
        _, self.engine, self.window, self.backend = ui_app.build(
            args, session=session, demo_specs=specs, global_menu=False)
        self.window.setWidth(1280)
        self.window.setHeight(820)
        self.connect("utechsmart-venus-pro")

    def tearDown(self):
        self.backend.shutdown()
        del self.engine
        self.spin()
        self.tmp.cleanup()

    # -- helpers ---------------------------------------------------------------
    def spin(self, times: int = 6):
        for _ in range(times):
            self.app.processEvents()
            # A manual processEvents loop does not deliver DeferredDelete
            # like the application's normal event loop. Drain it explicitly
            # so delegates replaced across the model sweep and old engines
            # from tearDown do not accumulate between assertions/tests.
            self.app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)

    def connect(self, device_id: str):
        self.assertTrue(self.backend.connectDevice(f"demo:{device_id}"))
        self.spin()

    def items(self, root=None):
        root = root or self.window.contentItem()
        for child in root.childItems():
            yield child
            yield from self.items(child)

    def item(self, name: str):
        found = [i for i in self.items() if i.objectName() == name and i.isVisible()]
        self.assertTrue(found, f"no visible item {name!r}")
        return found[0]

    def click(self, item, point: QtCore.QPointF | None = None):
        local = point or QtCore.QPointF(item.width() / 2, item.height() / 2)
        pos = item.mapToScene(local)
        for kind, buttons in ((QtCore.QEvent.Type.MouseButtonPress, QtCore.Qt.MouseButton.LeftButton),
                              (QtCore.QEvent.Type.MouseButtonRelease, QtCore.Qt.MouseButton.NoButton)):
            event = QtGui.QMouseEvent(kind, pos, pos, QtCore.Qt.MouseButton.LeftButton, buttons,
                                      QtCore.Qt.KeyboardModifier.NoModifier)
            self.app.sendEvent(self.window, event)
        self.spin()

    def inside(self, shape, bounds, want=True):
        """A point of ``bounds`` (SVG units) that the shape's outline does or does not contain."""
        x, y, w, h = bounds
        for fy in (0.5, 0.3, 0.7, 0.1, 0.9, 0.05):
            for fx in (0.5, 0.3, 0.7, 0.1, 0.9, 0.05):
                p = QtCore.QPointF(x + w * fx, y + h * fy)
                if shape.contains(p) == want:
                    return p
        self.fail("no such point")

    def view(self, name: str):
        return next(v for v in self.backend.views if v["name"] == name)

    # -- tests -------------------------------------------------------------------
    def test_pending_protocol_proof_has_no_experimental_opt_in_flow(self):
        from qindamouse.driver import HidNode
        from qindamouse.session import DeviceEntry
        self.connect("test-decoded-mmo")
        session = self.backend.session
        pending = dataclasses.replace(self.decoded, windows=("buttons",), driver={
            **self.decoded.driver, "write_verification": {
                "pending": ["buttons"], "reason": "The vendor report checksum is incorrect."}})
        # Keep the in-memory demo driver; only the entry is synthetic hardware.
        # Any attempted driver write would therefore still be device-free.
        session.entry = DeviceEntry(pending, HidNode(b"/synthetic/hidraw", 0x04D9, 0xFC55))
        session.gate.experimental.add(pending.id)
        session.set_binding("side-1", {"kind": "key", "usage": 4, "mods": 0})
        requested, messages = [], []
        self.backend.gateRequested.connect(lambda: requested.append(True))
        self.backend.message.connect(lambda *args: messages.append(args))
        self.backend.after_edit()
        self.assertFalse(self.backend._gate_allows())
        self.backend.apply()
        self.assertEqual(requested, [])
        self.assertTrue(any("protocol verification" in str(m).lower() for m in messages))
        self.window.setProperty("currentPage", "device")
        self.backend.deviceChanged.emit()
        self.spin()
        self.assertIn("checksum", self.item("protocolVerificationNotice").property("text"))
        self.assertFalse(any(i.objectName() == "experimentalSwitch" and i.isVisible()
                             for i in self.items()))

    def test_every_spec_loads_in_demo(self):
        for spec in list(registry.load_specs().values()) + [self.decoded]:
            with self.subTest(spec=spec.id):
                self.connect(spec.id)
                self.assertIn(spec.name, self.window.title())
                self.assertEqual(self.item("stageTitle").property("text"), spec.name)
                for page in self.backend.deviceSpec["pages"]:
                    self.window.setProperty("currentPage", page["id"])
                    self.spin()
                    self.assertFalse(self.window.grabWindow().isNull())
                for name in self.view("top")["buttons"]:
                    self.backend.buttons.setView("top")
                    self.spin()
                    self.item(f"btn-{name}")

    def test_driver_warnings_need_confirmation_before_apply(self):
        self.connect("glorious-model-o")
        asked = []
        self.backend.warningsRequested.connect(lambda: asked.append(True))
        spec = registry.spec("glorious-model-o")
        button = next(b for b in spec.buttons if b.default["kind"] == "mouse")
        self.backend.session.set_binding(button.id, {"kind": "disabled"})
        self.backend.after_edit()
        self.backend.setExperimental(True)
        self.backend.apply()
        self.spin()
        self.assertEqual(asked, [True])
        self.assertTrue(self.backend.staging["hasChanges"])      # nothing written yet
        self.backend.confirmWarningsAndApply()
        self.spin()
        self.assertFalse(self.backend.staging["hasChanges"])

    def test_read_only_mouse_explains_instead_of_offering_actions(self):
        self.connect("razer-naga-pro")
        self.backend.buttons.select("left")
        self.spin()
        self.assertTrue(self.item("readOnlyButtons").property("visible"))
        self.connect("utechsmart-venus-pro")
        self.backend.buttons.select("left")
        self.spin()
        self.assertEqual([i for i in self.items()
                          if i.objectName() == "readOnlyButtons" and i.isVisible()], [])

    def test_clicking_a_button_shape_selects_it_by_its_outline(self):
        top = self.view("top")
        element = next(e for e in top["elements"] if e["id"] == "btn-left")
        shape = self.item("btn-left")
        # A corner of the bounding box outside the curved outline is not the button
        # (another button, e.g. a fire key, may sit there in some shells).
        self.backend.buttons.select("right")
        self.click(shape, self.inside(shape, element["bounds"], want=False))
        self.assertNotEqual(self.backend.buttons.selected, "left")
        self.click(shape, self.inside(shape, element["bounds"]))
        self.assertEqual(self.backend.buttons.selected, "left")

        self.backend.buttons.setView("left")
        self.spin()
        side = next(e for e in self.view("left")["elements"] if e["id"] == "btn-side-5")
        shape = self.item("btn-side-5")
        self.click(shape, self.inside(shape, side["bounds"]))
        self.assertEqual(self.backend.buttons.selected, "side-5")

    def test_clicking_a_callout_selects_its_button(self):
        self.click(self.item("callout_right"))
        self.assertEqual(self.backend.buttons.selected, "right")
        self.backend.buttons.setView("left")
        self.spin()
        self.item("groupCallout_side-panel")
        self.click(self.item("callout_side-7"))
        self.assertEqual(self.backend.buttons.selected, "side-7")

    def test_alternate_shell_views_keep_the_selected_physical_layout(self):
        self.connect('delux-m800-m900-pro-3395')
        for view_name,button in [('m900','right'),('m900-thumb','forward')]:
            self.backend.buttons.setView(view_name)
            self.spin()
            element=next(e for e in self.view(view_name)['elements'] if e['id']=='btn-'+button)
            shape=self.item('btn-'+button)
            self.click(shape,self.inside(shape,element['bounds']))
            self.assertEqual(self.backend.buttons.selected,button)
            self.assertEqual(self.backend.buttons.view,view_name)

    def test_binding_changes_are_staged_and_counted(self):
        editor = self.backend.buttons
        editor.select("side-1")
        editor.setKind("mouse")
        editor.setParam("button", "back")
        self.spin()
        self.assertEqual(self.backend.staging["count"], 1)
        self.assertEqual(self.item("applyButton").property("text"), "Apply 1")
        self.assertEqual(self.item("changesChip").property("text"), "1 change")
        self.assertEqual(editor.bindings["side-1"]["text"], "Back click")
        self.assertTrue(editor.bindings["side-1"]["changed"])

        # Key capture with modifiers: one combination, then capture ends.
        editor.select("side-2")
        editor.setKind("key")
        editor.beginCapture()
        press = QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, QtCore.Qt.Key.Key_F7,
                                QtCore.Qt.KeyboardModifier.ControlModifier
                                | QtCore.Qt.KeyboardModifier.ShiftModifier)
        self.app.sendEvent(self.window, press)
        self.spin()
        self.assertFalse(editor.capturing)
        self.assertEqual(editor.selection["text"], "Ctrl+Shift+F7")
        self.assertEqual(self.backend.staging["count"], 2)

        self.backend.undo()
        self.backend.undo()
        self.backend.undo()
        self.spin()
        self.assertEqual(self.backend.staging["count"], 0)
        self.assertEqual(self.item("applyButton").property("text"), "Apply")

    def test_pages_follow_the_spec(self):
        pages = [p["id"] for p in self.backend.deviceSpec["pages"]]
        self.assertEqual(pages, ["buttons", "performance", "lighting", "macros", "device"])
        self.item("page_macros")
        self.connect("test-no-onboard-macros")
        self.assertIn("macros", [p["id"] for p in self.backend.deviceSpec["pages"]])
        self.click(self.item("page_macros"))
        self.item("hostLibrarySelection")
        self.item("profileSwitcher")               # five profiles

    def test_decoded_spec_applies_without_hardware_opt_in(self):
        self.connect(self.decoded.id)
        self.assertTrue(self.backend.device["writable"])
        self.backend.buttons.select("side-3")
        self.backend.buttons.setKind("disabled")
        self.spin()
        self.click(self.item("applyButton"))
        dialog = self.window.findChild(QtCore.QObject, "gateDialog")
        self.assertFalse(dialog.property("visible"))
        self.assertFalse(self.backend.device["experimental"])

        self.assertEqual(self.backend.staging["count"], 0)
        self.assertEqual(self.backend.session.driver.read().profile().buttons["side-3"]["kind"],
                         "disabled")

    def test_partial_field_snapshot_disables_restore_and_never_calls_the_driver(self):
        import json
        from unittest.mock import patch
        from qindamouse.driver import HidNode
        from qindamouse.session import DeviceEntry, SessionError
        self.connect("redragon-m908-impact")
        session = self.backend.session
        session.entry = DeviceEntry(session.spec, HidNode(b"/synthetic/hidraw", 0x04D9, 0xFC55))
        session.backups_dir().mkdir(parents=True, exist_ok=True)
        path = session.backups_dir() / f"{session.spec.id}-partial.json"
        path.write_text(json.dumps({"device": session.spec.id,
            "image": {"family": "holtek-redragon", "partial": True,
                      "restore_supported": False, "fields": {}}}))
        self.backend._rebuild_backups()
        self.window.setProperty("currentPage", "device")
        self.backend.deviceChanged.emit()
        self.spin()
        self.assertFalse(self.backend.backups[0]["restoreSupported"])
        self.assertFalse(self.item("restoreBackupButton").property("enabled"))
        with patch.object(session.driver, "restore") as restore:
            with self.assertRaisesRegex(SessionError, "snapshot cannot be restored"):
                session.restore_backup(path)
            restore.assert_not_called()

    def test_layer_switch_edits_the_shift_bindings(self):
        self.connect(self.parity.id)
        button = self.parity.buttons[3].id
        self.backend.buttons.select(button)
        self.spin()
        switch = self.item("layerSwitch")
        self.assertEqual(switch.property("currentIndex"), 0)
        self.backend.buttons.setLayer("shift")
        self.backend.buttons.setKind("disabled")
        self.spin()
        self.assertEqual(self.backend.session.staged.profile().buttons[f"{button}@shift"],
                         {"kind": "disabled"})
        self.assertNotEqual(self.backend.session.staged.profile().buttons[button],
                            {"kind": "disabled"})
        self.assertIn("(Shift)", self.backend.staging["changes"][0]["text"])
        self.assertEqual(switch.property("currentIndex"), 1)

    def test_logitech_profile_name_text_setting_stages(self):
        self.connect("logitech-g502-hero")
        self.window.setProperty("currentPage", "performance")
        self.spin()
        field = self.item("setting_profile-name_text")
        self.assertEqual(field.property("maximumLength"), 23)
        field.setProperty("text", "Sniper")
        field.editingFinished.emit()
        self.spin()
        self.assertEqual(self.backend.session.staged.profile().settings["profile-name"],
                         "Sniper")
        self.assertEqual(self.backend.staging["count"], 1)

    def test_settings_parity_and_factory_reset_on_the_pages(self):
        self.connect(self.parity.id)
        self.window.setProperty("currentPage", "performance")
        self.spin()
        self.item("settingsSection")
        self.item("setting_sleep")
        self.backend.tuning.setSetting("lod", 2)
        self.spin()
        self.assertEqual(self.backend.staging["count"], 1)
        self.assertEqual(self.backend.staging["changes"][0]["text"], "Lift-off distance: 2 mm")
        self.window.setProperty("currentPage", "device")
        self.spin()
        self.assertEqual(self.item("parityNotice").property("text"),
                         "From the vendor's Windows software, not here yet: Receiver pairing.")
        self.item("factoryRow")
        self.backend.stageFactoryDefaults()
        self.spin()
        self.assertEqual(self.backend.staging["count"], 0)


if __name__ == "__main__":
    unittest.main()
