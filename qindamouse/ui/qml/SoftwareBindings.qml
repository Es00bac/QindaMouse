// SPDX-License-Identifier: MIT
import QtQuick
import QindaTK as Tk

Tk.Flex {
    id: panel
    property var host: null
    readonly property var editor: backend.softwareEditor
    readonly property var selection: editor.selection
    readonly property var action: selection.action || ({kind: ""})
    readonly property var options: backend.options.host || ({})
    readonly property string kind: action.kind || ""
    function valueIndex(list, value, field) {
        for (let i = 0; i < list.length; ++i) if (list[i][field || "value"] === value) return i
        return -1
    }
    direction: Tk.Flex.Column
    gap: Tk.Theme.space.md
    Component.onDestruction: backend.buttonEditor.endCapture()

    Tk.Heading { level: 3; text: "Run by QindaMouse" }
    Tk.Caption { text: panel.options.note || ""; wrapMode: Text.Wrap }
    Tk.PropertyRow {
        label: "Application"
        Tk.ComboBox {
            objectName: "hostScope"
            model: panel.editor.scopes
            textRole: "text"
            currentIndex: panel.valueIndex(model, panel.editor.scope)
            tooltip: "Apply this binding everywhere, or override it in one application"
            onActivated: function(i) { panel.editor.setScope(model[i].value) }
        }
    }
    Tk.Caption {
        objectName: "hostBindingText"
        text: panel.selection.bound ? panel.selection.text : panel.selection.inherited
              ? "Uses all-applications binding: " + panel.selection.inherited
              : "Uses the mouse's onboard binding."
        wrapMode: Text.Wrap
    }
    Repeater {
        model: panel.editor.groups
        Tk.Flex {
            required property var modelData
            direction: Tk.Flex.Row
            wrap: Tk.Flex.Wrap
            gap: Tk.Theme.space.xs
            Repeater {
                model: modelData.kinds
                Tk.Chip {
                    required property var modelData
                    objectName: "hostKind_" + modelData.kind
                    small: true
                    text: modelData.label
                    iconName: modelData.icon
                    active: panel.kind === modelData.kind
                    tooltip: modelData.hint || modelData.label
                    onClicked: panel.editor.setKind(modelData.kind)
                }
            }
        }
    }
    Tk.Flex {
        visible: panel.kind === "key"
        direction: Tk.Flex.Column
        gap: Tk.Theme.space.sm
        Tk.Button {
            objectName: "hostKeyCapture"
            text: backend.buttonEditor.capturing ? "Press a key combination…" : "Capture key combination"
            iconName: "keyboard"
            onClicked: backend.buttonEditor.capturing ? backend.buttonEditor.endCapture() : backend.buttonEditor.beginHostCapture()
        }
        Tk.ComboBox {
            objectName: "hostKeyChoice"
            model: panel.options.keys || []
            textRole: "text"
            currentIndex: panel.valueIndex(model, panel.action.usage, "usage")
            tooltip: "Key to send"
            onActivated: function(i) { panel.editor.setParam("usage", model[i].usage) }
        }
        Tk.Flex {
            direction: Tk.Flex.Row
            wrap: Tk.Flex.Wrap
            gap: Tk.Theme.space.xs
            Repeater {
                model: panel.options.modifiers || []
                Tk.Chip {
                    required property var modelData
                    small: true
                    text: modelData.text
                    active: ((panel.action.mods || 0) & modelData.bit) !== 0
                    onClicked: panel.editor.toggleMod(modelData.bit)
                }
            }
        }
    }
    Tk.TextArea {
        objectName: "hostText"
        visible: panel.kind === "text"
        text: panel.kind === "text" ? panel.action.text || "" : ""
        rows: 3
        placeholderText: "Text to type"
        tooltip: "Text typed by the input service (US keyboard layout characters)"
        onTextChanged: if (activeFocus && panel.kind === "text") panel.editor.setText(text)
        onActiveFocusChanged: if (!activeFocus && panel.kind === "text") panel.editor.setText(text)
    }
    Tk.Caption {
        visible: panel.kind === "text"
        text: "Text is typed using the US keyboard layout."
        wrapMode: Text.Wrap
    }
    Tk.TextField {
        objectName: "hostCommand"
        visible: panel.kind === "command"
        text: panel.kind === "command" ? panel.editor.commandLine() : ""
        placeholderText: "Program and arguments, for example: firefox https://example.com"
        tooltip: "Program and arguments; quote paths with spaces. Shell operators are not interpreted."
        onEditingFinished: panel.editor.setCommand(text)
    }
    Tk.ComboBox {
        objectName: "hostMouseChoice"
        visible: panel.kind === "mouse"
        model: panel.options.mouseButtons || []
        textRole: "text"
        currentIndex: panel.valueIndex(model, panel.action.button)
        onActivated: function(i) { panel.editor.setParam("button", model[i].value) }
    }
    Tk.ComboBox {
        objectName: "hostMediaChoice"
        visible: panel.kind === "consumer"
        model: panel.options.media || []
        textRole: "text"
        currentIndex: panel.valueIndex(model, panel.action.usage, "usage")
        onActivated: function(i) { panel.editor.setParam("usage", model[i].usage) }
    }
    Tk.Segmented {
        visible: panel.kind === "scroll"
        model: panel.options.scrollDirs || []
        currentIndex: panel.valueIndex(model, panel.action.dir)
        stretch: true
        onActivated: function(i) { panel.editor.setParam("dir", model[i].value) }
    }
    Tk.PropertyRow {
        visible: panel.kind === "fire"
        label: "Interval"
        Tk.NumberField { value: panel.action.interval_ms || 40; from: 2; to: 255; suffix: " ms"; onValueModified: function(v) { panel.editor.setParam("interval_ms", v) } }
    }
    Tk.PropertyRow {
        visible: panel.kind === "fire"
        label: "Clicks"
        Tk.NumberField { value: panel.action.count || 0; from: 0; to: 255; tooltip: "0 repeats while held"; onValueModified: function(v) { panel.editor.setParam("count", v) } }
    }
    Tk.PropertyRow {
        visible: panel.kind === "host-macro"
        label: "Macro"
        Tk.ComboBox {
            objectName: "hostMacroChoice"
            model: panel.editor.library
            textRole: "text"
            currentIndex: panel.valueIndex(model, panel.action.macro, "id")
            onActivated: function(i) { panel.editor.setParam("macro", model[i].id) }
        }
    }
    Tk.Segmented {
        objectName: "hostMacroMode"
        visible: panel.kind === "host-macro"
        model: panel.options.macroModes || []
        currentIndex: panel.valueIndex(model, panel.action.mode)
        stretch: true
        onActivated: function(i) { panel.editor.setParam("mode", model[i].value) }
    }
    Tk.PropertyRow {
        visible: panel.kind === "host-macro" && panel.action.mode === "count"
        label: "Times"
        Tk.NumberField { objectName: "hostMacroRepeats"; value: panel.action.count || 1; from: 1; to: 10000; onValueModified: function(v) { panel.editor.setParam("count", v) } }
    }
    Tk.Button {
        objectName: "editHostMacro"
        visible: panel.kind === "host-macro"
        text: "Edit host macro"
        iconName: "list-ordered"
        onClicked: {
            panel.editor.selectMacro(panel.action.macro)
            panel.host.showHostMacros()
        }
    }
    Tk.Notice {
        objectName: "hostTriggerNotice"
        visible: panel.selection.gap === true || (panel.selection.assigned || "").length > 0
        variant: panel.selection.gap ? "warning" : "info"
        text: panel.selection.gap ? "This button needs a recognizable onboard binding before the service can use it."
              : "The mouse sends " + panel.selection.assigned + " so the input service can recognize this button. Review that onboard change before Apply."
    }
    Tk.Flex {
        direction: Tk.Flex.Row
        gap: Tk.Theme.space.sm
        Tk.Button {
            objectName: "clearHostBinding"
            text: panel.editor.scope ? "Remove override" : "Use onboard binding"
            iconName: "rotate-ccw"
            enabled: panel.selection.bound === true
            onClicked: panel.editor.clear()
        }
        Tk.Button { text: "Application profiles"; variant: "ghost"; onClicked: panel.host.showPage("device") }
    }
}
