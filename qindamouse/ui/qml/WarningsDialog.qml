// SPDX-License-Identifier: MIT
import QtQuick
import QindaTK as Tk

// Shown when Apply meets driver warnings: consequences of this exact write
// the owner should know first (e.g. a firmware that can only rewrite every
// button). Confirming applies; any further edit asks again.
Tk.Dialog {
    id: dialog
    objectName: "warningsDialog"
    readonly property var warnings: backend.staging.warnings || []
    title: "Before you apply"
    subtitle: (backend.device.vendor || "") + " " + (backend.device.name || "")
    primaryText: "Apply anyway"
    secondaryText: "Not now"
    onAccepted: backend.confirmWarningsAndApply()

    Tk.Flex {
        direction: Tk.Flex.Column
        gap: Tk.Theme.space.md
        Repeater {
            model: dialog.warnings
            Tk.Notice {
                required property string modelData
                variant: "warning"
                iconName: "triangle-alert"
                text: modelData
            }
        }
        Tk.Caption {
            text: "Your changes stay staged if you choose Not now."
            wrapMode: Text.Wrap
        }
    }
}
