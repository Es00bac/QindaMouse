// SPDX-License-Identifier: MIT
import QtQuick
import QindaTK as Tk

Tk.Flex {
    id: panel
    readonly property var editor: backend.softwareEditor
    readonly property var service: editor.service || ({})
    direction: Tk.Flex.Column
    gap: Tk.Theme.space.sm
    Tk.Flex {
        direction: Tk.Flex.Row
        align: Tk.Flex.Center
        Tk.Overline { title: "Input service"; Tk.Flex.grow: 1 }
        Tk.IconButton { objectName: "refreshInputService"; iconName: "refresh-cw"; tooltip: "Refresh service and permission status"; onClicked: panel.editor.refreshService() }
    }
    Tk.Notice {
        objectName: "inputServiceStatus"
        title: panel.service.title || "Input service"
        variant: panel.service.variant || "info"
        iconName: panel.service.icon || "info"
        text: panel.service.text || "Run by QindaMouse bindings need the input service."
    }
    Tk.Caption { text: "The service runs host macros, types text, starts programs and follows application profiles. Onboard bindings remain in the mouse."; wrapMode: Text.Wrap }
    Tk.TextArea {
        objectName: "inputServiceStartCommand"
        visible: (panel.service.start || "").length > 0
        text: panel.service.start || ""
        rows: 1
        mono: true
        readOnly: true
        tooltip: "Command to enable the user service; copy it to your terminal"
    }
    Tk.Caption { objectName: "inputServiceFocus"; visible: (panel.service.focus || "").length > 0; text: panel.service.focus || ""; wrapMode: Text.Wrap }
    Repeater {
        model: panel.service.problems || []
        Tk.Notice {
            required property var modelData
            variant: "warning"
            text: modelData.text + (modelData.fix ? " " + modelData.fix : "")
        }
    }
}
