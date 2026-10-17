// SPDX-License-Identifier: MIT
import QtQuick
import QindaTK as Tk

// Buttons page inspector: the selected button, its binding, the action
// picker (actions.CATEGORIES limited to what this mouse's firmware can
// encode) and the editor for the chosen action's parameters.
Item {
    id: page
    property var host: null
    readonly property var editor: backend.buttonEditor
    readonly property var sel: editor.selection
    readonly property var spec: backend.deviceSpec
    readonly property var action: sel.action || ({ "kind": "" })
    readonly property var buttons: spec.buttons || []
    property bool editingHost: false

    function buttonIndex(id) {
        for (let i = 0; i < buttons.length; ++i) if (buttons[i].id === id) return i
        return -1
    }

    Tk.Scroll {
        anchors.fill: parent
        contentRightInset: Tk.Theme.size.scrollbar
        accessibleName: "Button inspector"
        Tk.Flex {
            direction: Tk.Flex.Column
            gap: Tk.Theme.space.lg
            padding: Tk.Theme.space.lg

            Tk.EmptyState {
                visible: !backend.device.connected
                iconName: "mouse-pointer-2"
                title: "No mouse"
                text: "Connect a mouse or open a demo to edit its buttons."
            }

            // ---- which button ----
            Tk.Flex {
                visible: page.sel.id !== ""
                direction: Tk.Flex.Row
                align: Tk.Flex.Center
                gap: Tk.Theme.space.sm
                Tk.Overline { title: "Button"; Tk.Flex.shrink: 0 }
                Tk.ComboBox {
                    objectName: "buttonPicker"
                    model: page.buttons
                    textRole: "label"
                    currentIndex: page.buttonIndex(page.editor.selected)
                    tooltip: "Button to edit"
                    Tk.Flex.grow: 1
                    onActivated: function(i) { page.editor.select(page.buttons[i].id) }
                }
            }
            Tk.Segmented {
                objectName: "layerSwitch"
                visible: page.sel.id !== "" && !page.editingHost && (page.spec.layers || []).length > 0
                stretch: true
                tooltip: "Edit the normal bindings, or what each button does while the shift button is held"
                model: [{ "text": "Normal", "value": "" }].concat((page.spec.layers || []).map(function(l) { return { "text": l.label, "value": l.id } }))
                currentIndex: {
                    const layers = page.spec.layers || []
                    for (let i = 0; i < layers.length; ++i) if (layers[i].id === page.editor.layer) return i + 1
                    return 0
                }
                onActivated: function(i) { page.editor.setLayer(i === 0 ? "" : page.spec.layers[i - 1].id) }
            }

            Tk.Segmented {
                objectName: "bindingTarget"
                visible: page.sel.id !== ""
                enabled: page.editor.layer === ""
                stretch: true
                model: [{text: "On the mouse", value: false}, {text: "Run by QindaMouse", value: true}]
                currentIndex: page.editingHost ? 1 : 0
                onActivated: function(i) { backend.buttonEditor.endCapture(); page.editingHost = i === 1 }
            }
            SoftwareBindings {
                objectName: "softwareBindings"
                visible: page.sel.id !== "" && page.editingHost && page.editor.layer === ""
                host: page.host
            }
            Tk.Caption {
                visible: page.editor.layer !== ""
                text: "Run by QindaMouse bindings use the Normal layer. Select Normal to edit them."
                wrapMode: Text.Wrap
            }

            // ---- the binding ----
            Tk.Card {
                objectName: "bindingCard"
                visible: page.sel.id !== "" && !page.editingHost
                Tk.Flex {
                    direction: Tk.Flex.Column
                    gap: Tk.Theme.space.md
                    Tk.Flex {
                        direction: Tk.Flex.Row
                        align: Tk.Flex.Center
                        gap: Tk.Theme.space.md
                        Rectangle {
                            implicitWidth: Tk.Theme.size.action
                            implicitHeight: implicitWidth
                            radius: Tk.Theme.radius.lg
                            color: Tk.Theme.color.accentSubtle
                            border.width: Tk.Theme.size.border
                            border.color: Tk.Theme.color.controlActiveBorder
                            Tk.Flex.shrink: 0
                            Tk.Icon { anchors.centerIn: parent; name: page.sel.icon || "circle"; size: Tk.Theme.size.iconXl; color: Tk.Theme.color.accent }
                        }
                        Tk.Flex {
                            direction: Tk.Flex.Column
                            Tk.Flex.grow: 1
                            Tk.Flex.basis: 0
                            Tk.Heading { objectName: "selectedLabel"; level: 3; text: page.sel.label || "" }
                            Tk.Caption {
                                text: (page.sel.view ? page.sel.view.charAt(0).toUpperCase() + page.sel.view.slice(1) + " view" : "")
                                      + (page.sel.group ? " · " + page.sel.group.replace("-", " ") : "")
                            }
                        }
                        Tk.Badge { visible: page.sel.changed === true; text: "Staged"; variant: "warning"; tooltip: "Changed here, not written yet" }
                    }
                    Tk.Divider {}
                    Tk.Flex {
                        direction: Tk.Flex.Row
                        align: Tk.Flex.Center
                        gap: Tk.Theme.space.xs
                        visible: page.sel.host !== true && (page.sel.keys || []).length > 0
                        Repeater {
                            model: page.sel.keys || []
                            Tk.Flex {
                                required property int index
                                required property string modelData
                                direction: Tk.Flex.Row
                                align: Tk.Flex.Center
                                gap: Tk.Theme.space.xs
                                Tk.Label { visible: index > 0; text: "+"; muted: true }
                                KeyCapChip { text: modelData }
                            }
                        }
                    }
                    Tk.Label {
                        objectName: "bindingText"
                        visible: page.sel.host === true || (page.sel.keys || []).length === 0
                        text: page.sel.firmwareText || page.sel.text || ""
                        font.pixelSize: Tk.Theme.font.title
                        font.weight: Font.DemiBold
                        color: page.sel.changed ? Tk.Theme.color.warning : Tk.Theme.color.text
                    }
                    Tk.Flex {
                        direction: Tk.Flex.Row
                        align: Tk.Flex.Center
                        gap: Tk.Theme.space.sm
                        Tk.Caption { text: "Default: " + (page.sel.defaultText || ""); Tk.Flex.grow: 1; Tk.Flex.basis: 0 }
                        Tk.Button {
                            objectName: "resetBinding"
                            small: true
                            variant: "ghost"
                            text: "Reset"
                            iconName: "rotate-ccw"
                            visible: page.sel.isDefault === false
                            tooltip: "Bind this button to its default action again"
                            onClicked: page.editor.reset()
                        }
                    }
                }
            }

            // ---- read-only mice: no picker, say why ----
            Tk.Flex {
                objectName: "readOnlyButtons"
                visible: page.sel.id !== "" && !page.editingHost && page.spec.remappable === false
                direction: Tk.Flex.Column
                gap: Tk.Theme.space.sm
                Tk.Overline { title: "Action" }
                Tk.Label {
                    text: "QindaMouse can read this mouse but cannot remap its buttons yet."
                    wrapMode: Text.Wrap
                }
                Tk.Caption {
                    text: page.spec.notes || ""
                    visible: text.length > 0
                    wrapMode: Text.Wrap
                }
            }

            // ---- action picker ----
            Tk.Flex {
                visible: page.sel.id !== "" && !page.editingHost && page.spec.remappable !== false
                direction: Tk.Flex.Column
                gap: Tk.Theme.space.md
                Tk.Overline { title: "Action" }
                Repeater {
                    model: page.spec.actionGroups || []
                    Tk.Flex {
                        required property var modelData
                        direction: Tk.Flex.Column
                        gap: Tk.Theme.space.xs
                        Tk.Caption { text: modelData.category }
                        Tk.Flex {
                            direction: Tk.Flex.Row
                            wrap: Tk.Flex.Wrap
                            gap: Tk.Theme.space.xs
                            Repeater {
                                model: modelData.kinds
                                Tk.Chip {
                                    required property var modelData
                                    objectName: "kind_" + modelData.kind
                                    small: true
                                    text: modelData.label
                                    iconName: modelData.icon
                                    active: page.action.kind === modelData.kind
                                    tooltip: modelData.hint.length > 0 ? modelData.hint : modelData.label
                                    onClicked: page.editor.setKind(modelData.kind)
                                }
                            }
                        }
                    }
                }
            }

            // ---- parameters of the chosen action ----
            ActionParams {
                visible: page.sel.id !== "" && !page.editingHost && page.spec.remappable !== false
                host: page.host
                action: page.action
            }
        }
    }

    Connections {
        target: page.editor
        function onChanged() { if (page.editor.layer !== "") page.editingHost = false }
    }

    component KeyCapChip: Rectangle {
        property alias text: capText.text
        implicitWidth: Math.max(Tk.Theme.size.controlLg, capText.implicitWidth + Tk.Theme.space.md * 2)
        implicitHeight: Tk.Theme.size.controlLg + Tk.Theme.space.xs
        radius: Tk.Theme.radius.sm
        color: Tk.Theme.color.controlBg
        border.width: Tk.Theme.size.border
        border.color: Tk.Theme.color.controlActiveBorder
        Rectangle {                 // the cap's lower edge
            anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
            anchors.margins: Tk.Theme.size.border
            height: Tk.Theme.space.xs
            radius: Tk.Theme.radius.sm
            color: Tk.Theme.alpha(Tk.Theme.color.accent, 0.25)
        }
        Tk.Mono {
            id: capText
            anchors.centerIn: parent
            anchors.verticalCenterOffset: -Tk.Theme.space.xs / 2
            color: Tk.Theme.color.text
            font.pixelSize: Tk.Theme.font.medium
            font.weight: Font.DemiBold
        }
    }
}
