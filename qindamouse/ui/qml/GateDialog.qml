// SPDX-License-Identifier: MIT
import QtQuick
import QindaTK as Tk

// Shown when Apply (or Restore) meets the write gate: the mouse's protocol
// is decoded or read-verified, so writes need the owner's opt-in. The core
// WriteGate refuses the write until then; this explains why, calmly, and
// offers the switch. Nothing is written unless the owner says so here.
Tk.Dialog {
    id: dialog
    readonly property var device: backend.device
    readonly property var info: device.supportInfo || ({})
    title: "Switch on experimental writes?"
    subtitle: (device.vendor || "") + " " + (device.name || "") + " · " + (info.label || "")
    primaryText: "Switch on and apply"
    secondaryText: "Not now"
    onAccepted: backend.enableExperimentalAndApply()

    Tk.Flex {
        direction: Tk.Flex.Column
        gap: Tk.Theme.space.md

        Tk.Flex {
            direction: Tk.Flex.Row
            gap: Tk.Theme.space.md
            align: Tk.Flex.Start
            Rectangle {
                implicitWidth: Tk.Theme.size.action
                implicitHeight: implicitWidth
                radius: Tk.Theme.radius.lg
                color: Tk.Theme.color.accentSubtle
                Tk.Flex.shrink: 0
                Tk.Icon { anchors.centerIn: parent; name: dialog.info.icon || "search"; size: Tk.Theme.size.iconXl; color: Tk.Theme.color.accent }
            }
            Tk.Label {
                objectName: "gateText"
                text: (dialog.info.detail || "") + " Your changes stay staged until you decide."
                wrapMode: Text.Wrap
                Tk.Flex.grow: 1
                Tk.Flex.basis: 0
            }
        }
        Tk.Notice {
            variant: "info"
            iconName: "archive"
            title: dialog.device.demo ? "With a real mouse" : "Backup first"
            text: dialog.device.demo
                  ? "QindaMouse saves a backup of the mouse's settings before the first write. This demo writes nothing and the switch lasts until you close the app."
                  : backend.options.experimentalText
        }
        Tk.Notice {
            objectName: "gateNotes"
            visible: (backend.deviceSpec.notes || "").length > 0
            variant: "warning"
            iconName: "info"
            title: "About this mouse"
            text: backend.deviceSpec.notes || ""
        }
        Tk.Caption {
            text: "The choice is remembered for this model; turn it off again on the Device page."
            visible: !dialog.device.demo
            wrapMode: Text.Wrap
        }
    }
}
