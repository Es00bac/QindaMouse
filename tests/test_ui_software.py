"""Focused offscreen workflows for host bindings, profiles and the macro library."""
from __future__ import annotations

import dataclasses
import json
import unittest
from unittest import mock

from tests import test_ui as ui
from qindamouse.driver import HidNode
from qindamouse.model import MacroEvent
from qindamouse.session import DeviceEntry
from qindamouse import software as sw
from qindamouse import actions as act


@unittest.skipIf(ui.QtCore is None, "PyQt6 QtQuick is not installed")
@unittest.skipUnless(ui._qindatk_available(), "QindaTK is not installed")
class SoftwareWindowTests(unittest.TestCase):
    setUpClass = classmethod(ui.WindowTests.setUpClass.__func__)
    setUp = ui.WindowTests.setUp
    tearDown = ui.WindowTests.tearDown
    spin = ui.WindowTests.spin
    connect = ui.WindowTests.connect
    items = ui.WindowTests.items
    item = ui.WindowTests.item
    click = ui.WindowTests.click

    def activate(self, name, index):
        ui.QtCore.QMetaObject.invokeMethod(self.item(name), "activated", ui.QtCore.Q_ARG(int, index))
        self.spin()

    def invoke(self, name, signal="clicked"):
        ui.QtCore.QMetaObject.invokeMethod(self.item(name), signal)
        self.spin()

    def test_host_binding_scope_text_program_and_host_only_apply(self):
        self.backend.buttons.select("side-1")
        self.activate("bindingTarget", 1)
        self.item("softwareBindings")
        self.invoke("hostKind_key")
        self.backend.software.setParam("usage", 0x05)
        self.assertEqual(self.backend.software.selection["action"]["kind"], "key")
        self.item("hostKeyCapture")
        self.invoke("hostKind_text")
        field = self.item("hostText")
        field.forceActiveFocus()
        field.setProperty("text", "Hello from QindaMouse")
        self.spin()
        self.assertEqual(self.backend.session.software.bindings["side-1"]["text"], "Hello from QindaMouse")
        self.assertEqual(self.backend.staging["firmware"], 0)

        session = self.backend.session
        pending = dataclasses.replace(session.spec, windows=("buttons",), driver={
            **session.spec.driver, "write_verification": {
                "pending": ["buttons"], "reason": "Independent reference traces pending."}})
        session.entry = DeviceEntry(pending, HidNode(b"/synthetic/hidraw", 1, 2))
        requests = []
        self.backend.gateRequested.connect(lambda: requests.append(True))
        self.backend.after_edit()
        self.backend.apply()
        self.spin()
        self.assertFalse(requests)
        saved = json.loads(sw.path(session.config_dir, pending.id).read_text())
        self.assertEqual(saved["bindings"]["side-1"]["text"], "Hello from QindaMouse")

        self.invoke("hostKind_command")
        command = self.item("hostCommand")
        command.setProperty("text", 'example-program "argument with spaces"')
        self.invoke("hostCommand", "editingFinished")
        self.assertEqual(session.software.bindings["side-1"]["argv"], ["example-program", "argument with spaces"])

        self.window.setProperty("currentPage", "device")
        self.spin()
        self.item("newAppId").setProperty("text", "org.example.Game*")
        self.item("newAppName").setProperty("text", "Game")
        self.invoke("addApplicationProfile")
        self.assertEqual(self.backend.software.scope, "org.example.Game*")
        self.assertEqual(len(session.software.apps), 1)
        self.item("inputServiceStatus")
        self.window.setProperty("currentPage", "buttons")
        self.spin()
        self.activate("bindingTarget", 1)
        self.invoke("hostKind_disabled")
        self.assertEqual(session.software.apps[0].bindings["side-1"], {"kind": "disabled"})
        self.invoke("clearHostBinding")
        self.assertNotIn("side-1", session.software.apps[0].bindings)
        self.assertTrue(self.backend.software.selection["inherited"])

    def test_command_arguments_are_validated_inside_the_slot(self):
        editor = self.backend.software
        self.backend.buttons.select("side-1")
        editor._set(act.make("command", argv=["program"]))
        reports = []

        def report(title, exc):
            reports.append((title, str(exc)))

        with mock.patch.object(self.backend, "report", report), \
                mock.patch("sys.excepthook", lambda *args: reports.append(("excepthook", args))):
            for line in ("program " + " ".join(f"arg{i}" for i in range(65)),
                         "program bad\0argument"):
                ui.QtCore.QMetaObject.invokeMethod(editor, "setCommand",
                                                   ui.QtCore.Q_ARG(str, line))
                self.spin()
        self.assertEqual(self.backend.session.software.bindings["side-1"],
                         {"kind": "command", "argv": ["program"]})   # unchanged
        self.assertEqual([title for title, _ in reports], ["Software binding"] * 2)
        self.assertIn("command.argv", reports[0][1])                  # a real message

    def test_invalid_kinds_and_numeric_values_stay_inside_the_slot(self):
        editor = self.backend.software
        self.backend.buttons.select("side-1")
        initial = act.make("key", usage=4, mods=0)
        editor._set(initial)
        reports = []
        with mock.patch.object(self.backend, "report", lambda title, exc: reports.append(title)), \
                mock.patch("sys.excepthook", lambda *args: reports.append("excepthook")):
            ui.QtCore.QMetaObject.invokeMethod(editor, "setKind", ui.QtCore.Q_ARG(str, "unknown"))
            for value in ("bad", None, float("inf"), float("nan")):
                ui.QtCore.QMetaObject.invokeMethod(editor, "setParam", ui.QtCore.Q_ARG(str, "usage"),
                                                   ui.QtCore.Q_ARG("QVariant", value))
                self.spin()
        self.assertEqual(self.backend.session.software.bindings["side-1"], initial)
        self.assertEqual(reports, ["Software binding"] * 5)

    def test_host_macro_library_edits_events_and_assigns_modes(self):
        self.window.setProperty("currentPage", "macros")
        self.spin()
        self.activate("macroLibraryTarget", 1)
        self.invoke("newHostMacro")
        editor = self.backend.software
        macro_id = editor.macroState["id"]
        self.item("hostMacroName").setProperty("text", "Example")
        self.invoke("hostMacroName", "editingFinished")
        self.invoke("addHostEvent")
        self.assertEqual(len(self.backend.session.software.macros[macro_id].events), 2)
        editor.replaceEvent(0, "key", 4, True, 30)
        editor.setDelay(1, 50)
        editor.moveEvent(1, -1)
        self.spin()
        self.assertEqual(editor.eventAt(0)["delay"], 50)
        editor.deleteEvent(0)
        editor.newMacro()
        called_id = editor.macroState["id"]
        editor.addEvent("delay", 0, "press", 0, 125, -1)
        editor.selectMacro(macro_id)
        editor.addEvent("macro", called_id, "press", 0, 0, -1)
        self.assertEqual(self.backend.session.software.macros[macro_id].events[-1], MacroEvent("macro", called_id))
        editor.selectMacro(called_id)
        editor.addEvent("macro", macro_id, "press", 0, 0, -1)
        self.assertEqual(len(self.backend.session.software.macros[called_id].events), 1)  # cycle refused

        self.window.setProperty("currentPage", "buttons")
        self.spin()
        self.backend.buttons.select("side-1")
        self.activate("bindingTarget", 1)
        self.invoke("hostKind_host-macro")
        editor.setParam("macro", macro_id)
        editor.setParam("mode", "count")
        editor.setParam("count", 3)
        self.spin()
        self.item("hostMacroRepeats")
        self.invoke("editHostMacro")
        self.assertEqual(self.window.property("currentPage"), "macros")
        self.item("hostLibrarySelection")
        self.assertEqual(editor.macroState["id"], macro_id)
        self.assertFalse(self.item("deleteHostMacro").isEnabled())

    def test_host_text_tracks_the_selected_button_before_editing(self):
        editor = self.backend.software
        for button, text in (("side-1", "FIRST"), ("side-2", "SECOND")):
            self.backend.buttons.select(button)
            editor.setKind("text")
            editor.setText(text)
        self.backend.buttons.select("side-1")
        self.activate("bindingTarget", 1)
        self.assertEqual(self.item("hostText").property("text"), "FIRST")
        self.backend.buttons.select("side-2")
        self.spin()
        field = self.item("hostText")
        self.assertEqual(field.property("text"), "SECOND")
        field.forceActiveFocus()
        field.setProperty("text", "SECOND edited")
        self.spin()
        self.assertEqual(self.backend.session.software.bindings["side-1"]["text"], "FIRST")
        self.assertEqual(self.backend.session.software.bindings["side-2"]["text"], "SECOND edited")
        self.backend.buttons.select("side-1")
        self.spin()
        self.assertEqual(self.item("hostText").property("text"), "FIRST")

    def test_command_field_tracks_scope_button_and_undo(self):
        editor = self.backend.software
        self.backend.buttons.select("side-1")
        editor._set(act.make("command", argv=["first-program", "--one"]))
        editor.addApp("org.example.Commands", "Commands")
        editor._set(act.make("command", argv=["second-program", "two words"]))
        self.activate("bindingTarget", 1)
        self.assertEqual(self.item("hostCommand").property("text"), "second-program 'two words'")
        editor.setScope("")
        self.spin()
        field = self.item("hostCommand")
        self.assertEqual(field.property("text"), "first-program --one")
        field.setProperty("text", "first-program --edited")
        self.invoke("hostCommand", "editingFinished")
        self.backend.undo()
        self.spin()
        self.assertEqual(self.item("hostCommand").property("text"), "first-program --one")
        editor.setScope("org.example.Commands")
        self.spin()
        self.assertEqual(self.item("hostCommand").property("text"), "second-program 'two words'")
        editor.setScope("")
        self.backend.buttons.select("side-2")
        editor._set(act.make("command", argv=["third-program"]))
        self.spin()
        self.assertEqual(self.item("hostCommand").property("text"), "third-program")
        self.backend.buttons.select("side-1")
        self.spin()
        self.assertEqual(self.item("hostCommand").property("text"), "first-program --one")

    def test_host_library_is_available_without_onboard_macros(self):
        self.connect("asus-rog-gladius-ii-core")
        self.assertIsNone(self.backend.spec.macros)
        self.window.setProperty("currentPage", "macros")
        self.spin()
        self.item("hostLibrarySelection")
        self.invoke("newHostMacro")
        self.invoke("addHostEvent")
        self.assertEqual(self.backend.software.macroState["count"], 2)

    def test_host_bindings_do_not_overlay_or_edit_shift_layers(self):
        self.connect(self.parity.id)
        button = self.parity.buttons[3].id
        self.backend.buttons.select(button)
        self.backend.software.setKind("key")
        self.backend.software.setParam("usage", 4)
        self.assertTrue(self.backend.buttons.bindings[button]["host"])
        saved = self.backend.session.software.copy()
        self.backend.buttons.setLayer("shift")
        self.spin()
        self.assertFalse(self.backend.buttons.bindings[button]["host"])
        self.assertFalse(self.item("bindingTarget").isEnabled())
        self.backend.software.setKind("text")
        self.assertEqual(self.backend.session.software, saved)

    def test_application_management_and_service_diagnostics(self):
        from qindamouse.ui import software as editor_module
        self.connect("redragon-m908-impact")
        self.backend.software.addApp("org.example.Game", "Game")
        self.window.setProperty("currentPage", "device")
        self.spin()
        self.assertTrue(self.item("appOnboardProfile").isEnabled())
        self.activate("appOnboardProfile", 2)
        self.assertEqual(self.backend.session.software.apps[0].profile, 1)
        self.activate("appOnboardProfile", 0)
        self.assertIsNone(self.backend.session.software.apps[0].profile)
        self.item("applicationPattern").setProperty("text", "org.example.Game*")
        self.invoke("applicationPattern", "editingFinished")
        self.assertEqual(self.backend.software.scope, "org.example.Game*")
        self.item("applicationLabel").setProperty("text", "All games")
        self.invoke("applicationLabel", "editingFinished")
        self.assertEqual(self.backend.session.software.apps[0].name, "All games")
        with mock.patch.object(editor_module.status, "read", return_value={}), \
             mock.patch.object(editor_module.status, "alive", return_value=False), \
             mock.patch.object(editor_module.status, "uinput_access", return_value="missing"):
            self.invoke("refreshInputService")
        self.assertEqual(self.item("inputServiceStatus").property("title"), "Input service not running")
        self.assertTrue(self.item("inputServiceStartCommand").property("readOnly"))
        self.assertIn("/dev/uinput missing", self.backend.software.service["problems"][0]["text"])
        self.invoke("removeApplicationProfile")
        self.assertFalse(self.backend.session.software.apps)


if __name__ == "__main__":
    unittest.main()
