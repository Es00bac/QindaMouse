// SPDX-License-Identifier: MIT
import QtQuick
import QindaTK as Tk

// Device page: how far this model's support goes, in plain words, and what
// its Windows software can do that QindaMouse cannot yet; the
// experimental-write switch; backups with Restore; factory settings and the
// model's tools (pairing, calibration); export/import; what the mouse
// reports about itself; and the session log.
Item {
    id: page
    property var host: null
    readonly property var device: backend.device
    readonly property var info: device.supportInfo || ({})
    readonly property var parity: device.parity || ({})

    Tk.Scroll {
        anchors.fill: parent
        contentRightInset: Tk.Theme.size.scrollbar
        accessibleName: "Device"
        Tk.Flex {
            direction: Tk.Flex.Column
            gap: Tk.Theme.space.lg
            padding: Tk.Theme.space.lg

            Tk.EmptyState {
                visible: !page.device.connected
                iconName: "cpu"
                title: "No mouse"
                text: "Connect a mouse or open a demo to see its details."
            }

            // ---- support level ----
            Tk.Overline { title: "Support"; visible: page.device.connected }
            Tk.Card {
                objectName: "supportCard"
                visible: page.device.connected
                Tk.Flex {
                    direction: Tk.Flex.Column
                    gap: Tk.Theme.space.sm
                    Tk.Flex {
                        direction: Tk.Flex.Row
                        align: Tk.Flex.Center
                        gap: Tk.Theme.space.md
                        Rectangle {
                            implicitWidth: Tk.Theme.size.action
                            implicitHeight: implicitWidth
                            radius: Tk.Theme.radius.lg
                            color: page.info.variant === "success" ? Tk.Theme.alpha(Tk.Theme.color.success, 0.15) : Tk.Theme.color.accentSubtle
                            Tk.Flex.shrink: 0
                            Tk.Icon {
                                anchors.centerIn: parent
                                name: page.info.icon || "info"
                                size: Tk.Theme.size.iconXl
                                color: page.info.variant === "success" ? Tk.Theme.color.success : Tk.Theme.color.accent
                            }
                        }
                        Tk.Flex {
                            direction: Tk.Flex.Column
                            Tk.Flex.grow: 1
                            Tk.Flex.basis: 0
                            Tk.Heading { level: 3; text: page.info.summary || "" }
                            Tk.Flex {
                                direction: Tk.Flex.Row
                                gap: Tk.Theme.space.xs
                                Tk.Badge { text: page.info.label || ""; variant: page.info.variant || "default" }
                                Tk.Badge { text: page.device.demo ? "Demo" : "Connected"; variant: page.device.demo ? "default" : "success" }
                            }
                        }
                    }
                    Tk.Label { objectName: "supportDetail"; text: page.info.detail || ""; wrapMode: Text.Wrap }
                    Tk.Caption {
                        visible: (page.device.notes || "").length > 0
                        text: page.device.notes || ""
                        wrapMode: Text.Wrap
                    }
                    Repeater {
                        model: page.device.sources || []
                        Tk.Caption { required property string modelData; text: "Source: " + modelData; wrapMode: Text.Wrap }
                    }
                }
            }

            // ---- compared with the vendor's Windows software ----
            Tk.Notice {
                objectName: "parityNotice"
                visible: page.device.connected
                variant: page.parity.audited !== true ? "info" : page.parity.complete ? "success" : "warning"
                iconName: page.parity.audited !== true ? "search" : page.parity.complete ? "circle-check" : "list-todo"
                text: page.parity.audited !== true
                      ? "This mouse has not been compared with its Windows software feature by feature yet."
                      : page.parity.complete
                      ? "Everything the vendor's Windows software does with this mouse works here too."
                      : "From the vendor's Windows software, not here yet: " + (page.parity.missing || []).join(", ") + "."
            }

            InputServiceStatus { visible: page.device.connected }
            ApplicationProfiles { visible: page.device.connected }

            // ---- experimental writes ----
            Tk.Flex {
                objectName: "experimentalBlock"
                visible: page.device.connected && page.device.needsOptIn === true
                         && page.device.verificationPending !== true
                direction: Tk.Flex.Column
                gap: Tk.Theme.space.sm
                Tk.Overline { title: "Writes" }
                Tk.Switch {
                    objectName: "experimentalSwitch"
                    text: "Allow experimental writes to " + (page.device.name || "this mouse")
                    checked: page.device.experimental === true
                    tooltip: "Writes use the decoded protocol, not yet confirmed on this hardware"
                    onToggled: backend.setExperimental(checked)
                }
                Tk.Notice {
                    variant: "info"
                    iconName: "archive"
                    text: page.device.demo
                          ? "With a real mouse, QindaMouse saves a backup of its settings before the first write. A demo writes nothing; this switch lasts until you close the app."
                          : backend.options.experimentalText
                }
            }
            Tk.Notice {
                objectName: "protocolVerificationNotice"
                visible: page.device.connected && page.device.verificationPending === true
                variant: "warning"
                iconName: "lock"
                text: page.device.verificationReason || "Writes are unavailable pending protocol verification."
            }
            Tk.Notice {
                visible: page.device.connected && page.device.needsOptIn !== true
                         && page.device.verificationPending !== true
                variant: "success"
                text: "Writes to this mouse are verified on hardware; Apply writes directly."
            }

            // ---- backups ----
            Tk.Flex {
                visible: page.device.connected
                direction: Tk.Flex.Row
                align: Tk.Flex.Center
                gap: Tk.Theme.space.sm
                Tk.Overline { title: "Backups"; Tk.Flex.grow: 1 }
                Tk.Button {
                    objectName: "backupNow"
                    small: true
                    text: "Back up now"
                    iconName: "archive"
                    enabled: !page.device.demo
                    tooltip: page.device.demo ? "A demo mouse has nothing to back up" : "Save the mouse's current settings"
                    onClicked: backend.backupNow()
                }
            }
            Tk.Caption {
                visible: page.device.connected && backend.backups.length === 0
                text: page.device.demo ? "Demo mice keep no backups."
                    : page.device.needsOptIn ? "None yet. The first write of a session saves one automatically."
                    : "None yet. Back up before big changes if you like."
                wrapMode: Text.Wrap
            }
            Repeater {
                model: backend.backups
                Tk.ListRow {
                    required property var modelData
                    objectName: "backupRow"
                    text: modelData.date
                    secondaryText: modelData.name + (modelData.partial ? " · Partial fields" : "")
                    iconName: "archive-restore"
                    tooltip: modelData.path
                    trailing: Tk.Button {
                        objectName: "restoreBackupButton"
                        small: true
                        text: "Restore"
                        iconName: "history"
                        enabled: modelData.restoreSupported !== false
                        tooltip: modelData.restoreReason || "Restore the saved settings"
                        onClicked: page.host.confirmRestore(modelData.path, modelData.name)
                    }
                }
            }

            // ---- tools: factory settings and the model's operations ----
            Tk.Overline { title: "Tools"; visible: page.device.connected && (page.device.hasFactory === true || backend.operations.length > 0) }
            Tk.ListRow {
                objectName: "factoryRow"
                visible: page.device.connected && page.device.hasFactory === true
                text: "Restore factory settings"
                secondaryText: "Stages the factory values for review; Apply writes them."
                iconName: "rotate-ccw"
                trailing: Tk.Button {
                    small: true
                    text: "Stage"
                    iconName: "rotate-ccw"
                    tooltip: "Stage the factory settings"
                    onClicked: backend.stageFactoryDefaults()
                }
            }
            Repeater {
                model: backend.operations
                Tk.ListRow {
                    required property var modelData
                    objectName: "operation_" + modelData.id
                    text: modelData.label
                    secondaryText: modelData.description
                    iconName: modelData.icon
                    trailing: Tk.Button {
                        small: true
                        text: "Run"
                        iconName: "play"
                        enabled: !backend.busy.active
                        tooltip: modelData.label
                        onClicked: modelData.confirm.length > 0
                                   ? page.host.confirmOperation(modelData.id, modelData.label, modelData.confirm)
                                   : backend.runOperation(modelData.id)
                    }
                }
            }

            // ---- settings file ----
            Tk.Overline { title: "Settings file"; visible: page.device.connected }
            Tk.Flex {
                visible: page.device.connected
                direction: Tk.Flex.Row
                gap: Tk.Theme.space.sm
                Tk.Button { text: "Export…"; iconName: "upload"; tooltip: "Save the staged settings as JSON"; onClicked: page.host.exportSettings() }
                Tk.Button { text: "Import…"; iconName: "download"; tooltip: "Load settings from JSON (staged; review and Apply)"; onClicked: page.host.importSettings() }
            }

            // ---- what the mouse reports ----
            Tk.Overline { title: "Device"; visible: page.device.connected }
            Tk.Flex {
                visible: page.device.connected
                direction: Tk.Flex.Column
                Repeater {
                    model: page.device.info || []
                    Tk.KeyValue { required property var modelData; key: modelData.key; value: modelData.value }
                }
            }

            // ---- log ----
            Tk.Flex {
                direction: Tk.Flex.Row
                align: Tk.Flex.Center
                Tk.Overline { title: "Log"; Tk.Flex.grow: 1 }
                Tk.IconButton { iconName: "trash-2"; tooltip: "Clear the log"; onClicked: backend.clearLog() }
            }
            Tk.Box {
                color: Tk.Theme.color.inputBg
                borderWidth: Tk.Theme.size.border
                borderColor: Tk.Theme.color.inputBorder
                radius: Tk.Theme.radius.sm
                padding: Tk.Theme.space.sm
                implicitHeight: Tk.Theme.size.panelMinWidth
                ListView {
                    id: logView
                    objectName: "logView"
                    clip: true
                    model: backend.logModel
                    delegate: Tk.Mono {
                        required property var model
                        width: ListView.view.width
                        text: model.text
                        wrapMode: Text.WrapAnywhere
                        elide: Text.ElideNone
                        color: model.kind === "error" ? Tk.Theme.color.danger
                             : model.kind === "plan" ? Tk.Theme.color.textMuted : Tk.Theme.color.text
                    }
                    onCountChanged: Qt.callLater(function() { logView.positionViewAtEnd() })
                }
            }
        }
    }
}
