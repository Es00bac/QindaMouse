// SPDX-License-Identifier: MIT
import QtQuick
import QindaTK as Tk

Tk.Flex {
    id: panel
    readonly property var editor: backend.softwareEditor
    direction: Tk.Flex.Column
    gap: Tk.Theme.space.md
    Tk.Heading { level: 3; text: "Application profiles" }
    Tk.Caption {
        text: "Overrides follow the focused application's Wayland app ID or X11 window class. Use * or ? to match several IDs. Configure each button under Buttons → Run by QindaMouse."
        wrapMode: Text.Wrap
    }
    Tk.TextField { id: appId; objectName: "newAppId"; placeholderText: "Application ID, for example: org.mozilla.firefox"; tooltip: "Application ID or window class pattern" }
    Tk.Flex {
        direction: Tk.Flex.Row
        gap: Tk.Theme.space.sm
        Tk.TextField { id: appName; objectName: "newAppName"; placeholderText: "Profile label (optional)"; Tk.Flex.grow: 1 }
        Tk.Button {
            objectName: "addApplicationProfile"
            text: "Add profile"
            iconName: "plus"
            enabled: appId.text.trim().length > 0
            onClicked: { panel.editor.addApp(appId.text, appName.text); appId.text = ""; appName.text = "" }
        }
    }
    Repeater {
        model: panel.editor.apps
        Tk.Card {
            required property var modelData
            objectName: "applicationProfile_" + modelData.app
            Tk.Flex {
                direction: Tk.Flex.Column
                gap: Tk.Theme.space.sm
                Tk.Flex {
                    direction: Tk.Flex.Row
                    align: Tk.Flex.Center
                    gap: Tk.Theme.space.sm
                    Tk.Label { text: modelData.name; Tk.Flex.grow: 1; wrapMode: Text.Wrap }
                    Tk.Badge { visible: modelData.changed; text: "Staged"; variant: "warning" }
                    Tk.IconButton { objectName: "removeApplicationProfile"; iconName: "trash-2"; tooltip: "Remove this application profile"; onClicked: panel.editor.removeApp(modelData.app) }
                }
                Tk.PropertyRow {
                    label: "Application ID"
                    Tk.TextField { objectName: "applicationPattern"; text: modelData.app; onEditingFinished: panel.editor.renameApp(modelData.app, text) }
                }
                Tk.PropertyRow {
                    label: "Label"
                    Tk.TextField { objectName: "applicationLabel"; text: modelData.label; onEditingFinished: panel.editor.setAppName(modelData.app, text) }
                }
                Tk.PropertyRow {
                    label: "Onboard profile"
                    Tk.ComboBox {
                        objectName: "appOnboardProfile"
                        model: panel.editor.profileChoices
                        textRole: "text"
                        enabled: panel.editor.canSelectProfile
                        currentIndex: modelData.profile + 1
                        tooltip: panel.editor.canSelectProfile ? "Select this onboard profile while the application is focused" : "This mouse cannot select its onboard profile from software"
                        onActivated: function(i) { panel.editor.setAppProfile(modelData.app, model[i].value) }
                    }
                }
                Tk.Caption { text: modelData.count + " button override" + (modelData.count === 1 ? "" : "s") }
            }
        }
    }
}
