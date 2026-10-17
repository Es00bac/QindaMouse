// SPDX-License-Identifier: MIT
import QtQuick
import QindaTK as Tk

// One macro event: #, what, press/release, the pause after it, reorder and
// delete. Rows edit in place (the model updates rows instead of resetting),
// so a focused delay field keeps its focus.
Tk.Box {
    id: rowBox
    required property int index
    required property var model
    property bool selected: false
    property bool delays: true
    property int count: 0
    property var editor: backend.macroEditor
    signal picked()

    objectName: "macroEvent_" + index
    implicitHeight: Tk.Theme.size.control + Tk.Theme.space.sm
    radius: Tk.Theme.radius.sm
    color: selected ? Tk.Theme.color.selection : hovered ? Tk.Theme.color.hover : "transparent"
    interactive: true
    tooltip: model.label + (model.kind === "delay" ? " " + model.delay + " ms" : model.down ? " pressed" : " released")
    onClicked: rowBox.picked()

    Tk.Flex {
        anchors.fill: parent
        anchors.leftMargin: Tk.Theme.space.sm
        anchors.rightMargin: Tk.Theme.space.xs
        direction: Tk.Flex.Row
        align: Tk.Flex.Center
        gap: Tk.Theme.space.sm
        Tk.Mono {
            text: rowBox.index + 1
            color: Tk.Theme.color.textMuted
            horizontalAlignment: Text.AlignRight
            Tk.Flex.basis: Tk.Theme.size.control
            Tk.Flex.shrink: 0
        }
        Tk.Icon {
            name: rowBox.model.icon
            size: Tk.Theme.size.icon
            color: rowBox.model.kind === "delay" ? Tk.Theme.color.textMuted : Tk.Theme.color.accent
            Tk.Flex.shrink: 0
        }
        Tk.Label { text: rowBox.model.label; Tk.Flex.grow: 1; Tk.Flex.basis: 0; Tk.Flex.minWidth: Tk.Theme.size.control }
        Tk.Badge {
            visible: rowBox.model.kind !== "delay" && rowBox.model.kind !== "macro"
            text: rowBox.model.down ? "Press" : "Release"
            variant: rowBox.model.down ? "accent" : "default"
        }
        Tk.NumberField {
            objectName: "delayField"
            visible: rowBox.delays
            value: rowBox.model.delay
            from: 0; to: rowBox.editor === backend.macroEditor ? 65535 : 3600000
            suffix: " ms"
            small: true
            scrub: false
            implicitWidth: Tk.Theme.size.fieldWidth * 0.75
            tooltip: rowBox.model.kind === "delay" ? "Length of this pause" : "Pause after this event"
            Tk.Flex.shrink: 0
            onValueModified: function(v) { rowBox.editor.setDelay(rowBox.index, v) }
        }
        Tk.IconButton {
            iconName: "chevron-up"; small: true; tooltip: "Move up"
            enabled: rowBox.index > 0
            onClicked: rowBox.editor.moveEvent(rowBox.index, -1)
        }
        Tk.IconButton {
            iconName: "chevron-down"; small: true; tooltip: "Move down"
            enabled: rowBox.index < rowBox.count - 1
            onClicked: rowBox.editor.moveEvent(rowBox.index, 1)
        }
        Tk.IconButton {
            iconName: "x"; small: true; danger: true; tooltip: "Delete event"
            onClicked: rowBox.editor.deleteEvent(rowBox.index)
        }
    }
}
