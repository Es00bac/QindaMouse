// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Templates as T
import QindaTK as Tk

// The page rail: one tall icon tab per page the connected spec supports.
// Up/Down move between pages; the lit tab carries an accent bar and glow.
Tk.Box {
    id: rail
    property var pages: []
    property string current: ""
    signal activated(string id)

    color: Tk.Theme.color.surface
    borderRight: Tk.Theme.size.border
    borderColor: Tk.Theme.color.divider
    implicitWidth: Tk.Theme.size.action * 2
    Accessible.role: Accessible.PageTabList
    Accessible.name: "Pages"

    function move(from, step) {
        const next = (from + step + pages.length) % pages.length
        rail.activated(pages[next].id)
        const item = tabs.itemAt(next)
        if (item) item.forceActiveFocus(Qt.TabFocusReason)
    }

    Tk.Flex {
        direction: Tk.Flex.Column
        align: Tk.Flex.Stretch
        gap: Tk.Theme.space.xs
        paddingTop: Tk.Theme.space.md
        Repeater {
            id: tabs
            model: rail.pages
            T.AbstractButton {
                id: tab
                required property var modelData
                required property int index
                readonly property bool lit: modelData.id === rail.current
                objectName: "page_" + modelData.id
                text: modelData.label
                hoverEnabled: true
                focusPolicy: Qt.TabFocus
                implicitHeight: Tk.Theme.size.action + Tk.Theme.size.row
                Accessible.role: Accessible.PageTab
                Accessible.name: modelData.label
                Accessible.selected: lit
                onClicked: rail.activated(modelData.id)
                Keys.onUpPressed: rail.move(index, -1)
                Keys.onDownPressed: rail.move(index, 1)
                Tk.ToolTip { text: tab.text + " (Ctrl+" + (["buttons", "performance", "lighting", "macros", "device"].indexOf(tab.modelData.id) + 1) + ")"; visible: tab.hovered }

                background: Item {
                    Rectangle {
                        anchors.fill: parent
                        anchors.leftMargin: Tk.Theme.space.sm
                        anchors.rightMargin: Tk.Theme.space.sm
                        radius: Tk.Theme.radius.lg
                        color: tab.lit ? Tk.Theme.color.accentSubtle
                             : tab.down ? Tk.Theme.color.pressed : tab.hovered ? Tk.Theme.color.hover : "transparent"
                        border.width: tab.activeFocus ? Tk.Theme.size.focusRing : (tab.lit ? Tk.Theme.size.border : 0)
                        border.color: tab.activeFocus ? Tk.Theme.color.focus : Tk.Theme.color.controlActiveBorder
                        Behavior on color { ColorAnimation { duration: Tk.Theme.motion.base } }
                    }
                    Rectangle {
                        objectName: "railMarker"
                        anchors.left: parent.left
                        anchors.verticalCenter: parent.verticalCenter
                        width: Tk.Theme.space.xs
                        height: tab.lit ? parent.height * 0.6 : 0
                        radius: width / 2
                        color: Tk.Theme.color.accent
                        Behavior on height { NumberAnimation { duration: Tk.Theme.motion.base; easing.type: Easing.OutCubic } }
                        Rectangle {
                            anchors.centerIn: parent
                            width: parent.width * 4; height: parent.height
                            radius: width / 2
                            color: Tk.Theme.alpha(Tk.Theme.color.accent, 0.18)
                        }
                    }
                }
                contentItem: Item {
                    Tk.Flex {
                        anchors.centerIn: parent
                        direction: Tk.Flex.Column
                        align: Tk.Flex.Center
                        gap: Tk.Theme.space.xs
                        Tk.Icon {
                            name: tab.modelData.icon
                            size: Tk.Theme.size.iconXl
                            color: tab.lit ? Tk.Theme.color.accent : tab.hovered ? Tk.Theme.color.text : Tk.Theme.color.textMuted
                        }
                        Tk.Caption {
                            text: tab.text
                            color: tab.lit ? Tk.Theme.color.text : Tk.Theme.color.textMuted
                            font.weight: tab.lit ? Font.DemiBold : Font.Normal
                        }
                    }
                }
            }
        }
    }
}
