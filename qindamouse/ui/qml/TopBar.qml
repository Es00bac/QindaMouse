// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Templates as T
import QindaTK as Tk

// Top bar: the device switcher, the profile switcher and the apply bar
// (staged count with the review popover, undo/redo, discard, apply).
Tk.Box {
    id: bar
    required property var host
    readonly property var device: host.device
    readonly property var staging: host.staging
    readonly property var profiles: backend.profiles
    readonly property var busy: backend.busy

    color: Tk.Theme.color.surface
    borderBottom: Tk.Theme.size.border
    borderColor: Tk.Theme.color.divider
    paddingLeft: Tk.Theme.space.lg
    paddingRight: Tk.Theme.space.lg
    paddingTop: Tk.Theme.space.sm
    paddingBottom: Tk.Theme.space.sm

    Tk.Flex {
        direction: Tk.Flex.Row
        align: Tk.Flex.Center
        gap: Tk.Theme.space.md

        // ---- app mark ----
        Rectangle {
            implicitWidth: Tk.Theme.size.controlLg + Tk.Theme.space.sm
            implicitHeight: implicitWidth
            radius: Tk.Theme.radius.md
            Tk.Flex.shrink: 0
            gradient: Gradient {
                GradientStop { position: 0.0; color: Tk.Theme.lighten(Tk.Theme.color.accent, 0.15) }
                GradientStop { position: 1.0; color: Tk.Theme.mix(Tk.Theme.color.accent, Tk.Theme.color.bg, 0.35) }
            }
            Accessible.role: Accessible.Graphic
            Accessible.name: "QindaMouse"
            Tk.Icon {
                anchors.centerIn: parent
                name: "mouse-pointer-2"
                size: Tk.Theme.size.iconXl
                color: Tk.Theme.color.accentContrast
            }
        }

        // ---- device switcher ----
        T.AbstractButton {
            id: switcher
            objectName: "deviceSwitcher"
            hoverEnabled: true
            focusPolicy: Qt.StrongFocus
            implicitWidth: switcherRow.implicitWidth + Tk.Theme.space.md * 2
            implicitHeight: Tk.Theme.size.action
            Tk.Flex.shrink: 0
            Accessible.role: Accessible.ButtonMenu
            Accessible.name: bar.device.connected ? "Mouse: " + bar.device.name : "Choose a mouse"
            onClicked: devices.open()
            background: Rectangle {
                radius: Tk.Theme.radius.md
                color: switcher.down ? Tk.Theme.color.pressed : switcher.hovered ? Tk.Theme.color.controlHoverBg : Tk.Theme.color.controlBg
                border.width: Tk.Theme.size.border
                border.color: switcher.hovered || devices.opened ? Tk.Theme.color.controlHoverBorder : Tk.Theme.color.controlBorder
                Behavior on color { ColorAnimation { duration: Tk.Theme.motion.fast } }
                Rectangle {
                    anchors.fill: parent
                    anchors.margins: -Tk.Theme.size.border
                    radius: parent.radius + Tk.Theme.size.border
                    color: "transparent"
                    border.width: Tk.Theme.size.focusRing
                    border.color: Tk.Theme.color.focus
                    visible: switcher.activeFocus
                }
            }
            contentItem: Item {
                Tk.Flex {
                    id: switcherRow
                    anchors.fill: parent
                    anchors.leftMargin: Tk.Theme.space.md
                    anchors.rightMargin: Tk.Theme.space.md
                    direction: Tk.Flex.Row
                    align: Tk.Flex.Center
                    gap: Tk.Theme.space.md
                    Rectangle {
                        objectName: "connectionLed"
                        implicitWidth: Tk.Theme.space.md
                        implicitHeight: implicitWidth
                        radius: width / 2
                        Tk.Flex.shrink: 0
                        color: !bar.device.connected ? Tk.Theme.color.textDisabled
                             : bar.device.demo ? Tk.Theme.color.info : Tk.Theme.color.success
                        Rectangle {
                            anchors.centerIn: parent
                            width: parent.width * 2.2; height: width; radius: width / 2
                            color: Tk.Theme.alpha(parent.color, 0.18)
                            visible: bar.device.connected
                        }
                    }
                    Tk.Flex {
                        direction: Tk.Flex.Column
                        Tk.Label {
                            objectName: "deviceName"
                            text: bar.device.connected ? bar.device.name : "No mouse"
                            font.pixelSize: Tk.Theme.font.medium
                            font.weight: Font.DemiBold
                        }
                        Tk.Caption {
                            text: !bar.device.connected ? "Choose a mouse or a demo"
                                : bar.device.vendor + " · " + bar.device.supportInfo.label + (bar.device.demo ? " · demo" : "")
                        }
                    }
                    Tk.Icon { name: "chevron-down"; size: Tk.Theme.size.icon; color: Tk.Theme.color.textMuted; Tk.Flex.shrink: 0 }
                }
            }
            DevicePopover {
                id: devices
                anchorItem: switcher
                host: bar.host
            }
        }

        // ---- profile switcher ----
        Tk.Divider { vertical: true; visible: profileBlock.visible; implicitHeight: Tk.Theme.size.controlLg }
        Tk.Flex {
            id: profileBlock
            objectName: "profileSwitcher"
            visible: bar.profiles.count > 1
            direction: Tk.Flex.Row
            align: Tk.Flex.Center
            gap: Tk.Theme.space.sm
            Tk.Flex.shrink: 0
            Tk.Overline { title: "Profile" }
            Tk.Segmented {
                objectName: "profileSegments"
                tooltip: "Profile to edit"
                currentIndex: bar.profiles.edit
                // The marker is the profile the mouse is using: live when the
                // driver reports it, else what was read at connect.
                readonly property int onMouse: backend.status.activeProfile !== undefined && backend.status.activeProfile >= 0
                                               ? backend.status.activeProfile : bar.profiles.deviceActive
                model: {
                    const out = []
                    for (let i = 0; i < bar.profiles.count; ++i)
                        out.push({ "text": String(i + 1),
                                   "iconName": i === onMouse ? "circle-dot" : "",
                                   "tooltip": "Edit profile " + (i + 1) + (i === onMouse ? " (active on the mouse)" : "") })
                    return out
                }
                onActivated: function(i) { backend.setEditProfile(i) }
            }
            Tk.IconButton {
                objectName: "makeActiveProfile"
                visible: bar.profiles.canSetActive === true
                iconName: "circle-dot"
                enabled: bar.profiles.edit !== bar.profiles.active
                tooltip: "Make profile " + (bar.profiles.edit + 1) + " the active profile on the mouse"
                onClicked: backend.setActiveProfile(bar.profiles.edit)
            }
        }

        Tk.Spacer {}

        // ---- progress while writing ----
        Tk.Flex {
            visible: bar.busy.active === true
            direction: Tk.Flex.Row
            align: Tk.Flex.Center
            gap: Tk.Theme.space.sm
            Tk.Spinner { running: parent.visible }
            Tk.Caption { text: bar.busy.text || ""; Tk.Flex.shrink: 0 }
            Tk.ProgressBar {
                implicitWidth: Tk.Theme.size.fieldWidth
                from: 0; to: Math.max(1, bar.busy.total || 0); value: bar.busy.value || 0
                indeterminate: !(bar.busy.total > 0)
            }
        }

        // ---- apply bar ----
        Tk.IconButton { objectName: "undoButton"; iconName: "undo-2"; tooltip: "Undo (Ctrl+Z)"; enabled: bar.staging.canUndo === true; onClicked: backend.undo() }
        Tk.IconButton { objectName: "redoButton"; iconName: "redo-2"; tooltip: "Redo (Ctrl+Shift+Z)"; enabled: bar.staging.canRedo === true; onClicked: backend.redo() }
        Tk.Chip {
            id: changesChip
            objectName: "changesChip"
            small: true
            iconName: bar.staging.blocked ? "triangle-alert" : bar.staging.hasChanges ? "list-checks" : "check-check"
            text: bar.staging.hasChanges ? bar.staging.count + " change" + (bar.staging.count === 1 ? "" : "s") : "Up to date"
            chevron: bar.staging.hasChanges === true
            emphasis: bar.staging.hasChanges ? "tinted" : "plain"
            enabled: bar.staging.hasChanges === true
            tooltip: bar.staging.blocked ? "This mouse cannot write one of the changes: " + bar.staging.planError
                   : "Review the staged changes and the write plan"
            Tk.Flex.shrink: 0
            onClicked: review.open()
            ReviewPopover {
                id: review
                anchorItem: changesChip
                host: bar.host
            }
        }
        Tk.Button {
            objectName: "discardButton"
            text: "Discard"
            variant: "ghost"
            enabled: bar.staging.hasChanges === true && !bar.busy.active
            tooltip: "Drop every staged change"
            onClicked: backend.discard()
        }
        Item {
            implicitWidth: applyButton.implicitWidth
            implicitHeight: applyButton.implicitHeight
            Tk.Flex.shrink: 0
            Rectangle {
                id: applyGlow
                anchors.fill: parent
                anchors.margins: -Tk.Theme.space.xs
                radius: Tk.Theme.radius.md
                color: "transparent"
                border.width: Tk.Theme.size.focusRing
                border.color: Tk.Theme.color.accent
                visible: applyButton.enabled
                opacity: 0.35
                SequentialAnimation on opacity {
                    running: applyGlow.visible && Tk.Theme.motion.slow > 0
                    loops: Animation.Infinite
                    NumberAnimation { to: 0.1; duration: Tk.Theme.motion.slow * 5; easing.type: Easing.InOutSine }
                    NumberAnimation { to: 0.45; duration: Tk.Theme.motion.slow * 5; easing.type: Easing.InOutSine }
                }
            }
            Tk.Button {
                id: applyButton
                objectName: "applyButton"
                anchors.fill: parent
                variant: "accent"
                iconName: bar.device.writable ? "check" : "lock"
                text: bar.staging.hasChanges ? "Apply " + bar.staging.count : "Apply"
                enabled: bar.staging.hasChanges === true && !bar.busy.active && !bar.staging.blocked
                         && bar.device.verificationPending !== true
                tooltip: bar.staging.blocked ? "Undo or change what this mouse cannot write; the review shows why"
                       : bar.device.verificationPending === true ? bar.device.verificationReason
                       : bar.device.writable ? "Write the staged changes to the mouse (Ctrl+Return)"
                       : "Writes to this mouse are experimental; Apply explains and asks first"
                onClicked: bar.host.requestApply()
            }
        }
    }
}
