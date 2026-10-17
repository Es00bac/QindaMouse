// SPDX-License-Identifier: MIT
import QtQuick
import QindaTK as Tk

// Review before Apply: every staged change, what Apply will do about the
// write gate and the backup, and the driver's write plan step by step.
Tk.Popover {
    id: popover
    objectName: "reviewPopover"
    required property var host
    readonly property var staging: host.staging
    readonly property var device: host.device
    placement: "bottom"

    Tk.Flex {
        direction: Tk.Flex.Column
        gap: Tk.Theme.space.sm
        implicitWidth: Tk.Theme.size.dialogWidth

        Tk.Flex {
            direction: Tk.Flex.Row
            align: Tk.Flex.Center
            Tk.Overline { title: "Staged changes"; Tk.Flex.grow: 1 }
            Tk.Badge { text: String(popover.staging.count || 0); variant: "accent" }
        }
        Repeater {
            model: popover.staging.changes || []
            Tk.Flex {
                required property var modelData
                objectName: "changeRow"
                direction: Tk.Flex.Row
                align: Tk.Flex.Center
                gap: Tk.Theme.space.sm
                Tk.Flex.shrink: 0
                Tk.Icon { name: modelData.icon; size: Tk.Theme.size.icon; color: Tk.Theme.color.accent; Tk.Flex.shrink: 0 }
                Tk.Label { text: modelData.text; Tk.Flex.grow: 1; Tk.Flex.basis: 0 }
            }
        }

        Tk.Notice {
            objectName: "reviewGateNotice"
            visible: popover.device.connected && !popover.device.writable
            variant: "info"
            iconName: "lock"
            text: popover.device.verificationPending === true
                  ? popover.device.verificationReason
                  : popover.device.name + " is " + String(popover.device.supportInfo.label || "").toLowerCase()
                  + ": its writes are not confirmed on hardware yet. Apply explains this and asks you to switch experimental writes on."
            Tk.Flex.shrink: 0
        }
        Tk.Notice {
            visible: popover.staging.backupFirst === true
            variant: "info"
            iconName: "archive"
            text: "Before the first write, QindaMouse saves a backup of the mouse's current settings."
            Tk.Flex.shrink: 0
        }
        Tk.Notice {
            visible: popover.staging.demo === true
            variant: "info"
            iconName: "gamepad-2"
            text: "Demo mouse: Apply updates the demo. Nothing is sent to hardware."
            Tk.Flex.shrink: 0
        }
        Repeater {
            model: popover.staging.warnings || []
            Tk.Notice {
                required property string modelData
                objectName: "reviewWarning"
                variant: "warning"
                iconName: "triangle-alert"
                title: "Before you apply"
                text: modelData
                Tk.Flex.shrink: 0
            }
        }
        Tk.Notice {
            visible: (popover.staging.planError || "").length > 0
            variant: "warning"
            title: "Cannot write this"
            text: (popover.staging.planError || "") + ". Undo it or pick another setting; Apply stays off until then."
            Tk.Flex.shrink: 0
        }

        Tk.Overline { title: "Write plan · " + (popover.staging.plan || []).length + " steps"; Tk.Flex.shrink: 0 }
        Tk.Box {
            color: Tk.Theme.color.inputBg
            borderWidth: Tk.Theme.size.border
            borderColor: Tk.Theme.color.inputBorder
            radius: Tk.Theme.radius.sm
            padding: Tk.Theme.space.sm
            Tk.Flex.shrink: 0
            Tk.Scroll {
                implicitHeight: Math.min(planColumn.implicitHeight, Tk.Theme.size.row * 7)
                Tk.Flex {
                    id: planColumn
                    objectName: "planSteps"
                    direction: Tk.Flex.Column
                    Repeater {
                        model: popover.staging.plan || []
                        Tk.Mono {
                            required property int index
                            required property string modelData
                            text: (index + 1) + "  " + modelData
                            wrapMode: Text.WrapAnywhere
                            elide: Text.ElideNone
                            color: Tk.Theme.color.textMuted
                        }
                    }
                }
            }
        }

        Tk.Flex {
            direction: Tk.Flex.Row
            gap: Tk.Theme.space.sm
            justify: Tk.Flex.End
            Tk.Button { text: "Discard"; variant: "ghost"; onClicked: { popover.close(); backend.discard() } }
            Tk.Button {
                objectName: "reviewApply"
                text: popover.device.writable ? "Apply" : "Apply…"
                iconName: popover.device.writable ? "check" : "lock"
                variant: "accent"
                enabled: popover.staging.hasChanges === true && !popover.staging.blocked
                         && popover.device.verificationPending !== true
                onClicked: { popover.close(); popover.host.requestApply() }
            }
        }
    }
}
