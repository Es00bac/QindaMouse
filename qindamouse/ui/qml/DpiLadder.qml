// SPDX-License-Identifier: MIT
import QtQuick
import QindaTK as Tk

// The DPI stages as bars, tallest for the highest DPI. Click a bar to make
// its stage active; drag it up or down to change its DPI (staged on
// release). With focus, Up/Down step the DPI and Space/Return activate.
Item {
    id: ladder
    property var dpi: ({ "supported": false, "stages": [] })
    signal activated(int index)
    signal committed(int index, real value)

    readonly property var stages: dpi.stages || []
    readonly property real barArea: height - Tk.Theme.size.row * 2
    property int dragIndex: -1
    property real dragValue: 0

    implicitHeight: Tk.Theme.size.panelMinWidth * 0.8
    implicitWidth: Tk.Theme.size.panelMinWidth

    // A square-root scale keeps low stages (400, 800) visibly apart while
    // the top of the range still fits.
    function fraction(v) { return Math.max(0.04, Math.sqrt(Math.max(0, v - dpi.min) / Math.max(1, dpi.max - dpi.min))) }
    function valueAt(y) {
        const f = 1 - Math.max(0, Math.min(1, (y - Tk.Theme.size.row) / Math.max(1, barArea)))
        const raw = dpi.min + f * f * (dpi.max - dpi.min)
        return Math.round((raw - dpi.min) / dpi.step) * dpi.step + dpi.min
    }

    Rectangle {                              // the floor line
        x: 0; width: parent.width
        y: Tk.Theme.size.row + ladder.barArea
        height: Tk.Theme.size.border
        color: Tk.Theme.color.divider
    }

    Tk.Flex {
        anchors.fill: parent
        direction: Tk.Flex.Row
        gap: Tk.Theme.space.sm
        Repeater {
            model: ladder.stages
            Item {
                id: column
                required property var modelData
                required property int index
                readonly property bool dragging: ladder.dragIndex === index
                readonly property real value: dragging ? ladder.dragValue : modelData.x
                readonly property color tint: modelData.color.length > 0 ? modelData.color : Tk.Theme.color.accent
                objectName: "dpiBar_" + index
                Tk.Flex.flex: 1
                activeFocusOnTab: true
                opacity: modelData.enabled ? 1 : Tk.Theme.opacity.disabled
                Accessible.role: Accessible.Slider
                Accessible.name: "Stage " + (index + 1) + ": " + value + " DPI" + (modelData.active ? ", active" : "")
                Keys.onUpPressed: ladder.committed(index, modelData.x + ladder.dpi.step)
                Keys.onDownPressed: ladder.committed(index, modelData.x - ladder.dpi.step)
                Keys.onSpacePressed: ladder.activated(index)
                Keys.onReturnPressed: ladder.activated(index)

                Tk.Mono {
                    anchors.horizontalCenter: parent.horizontalCenter
                    y: bar.y - height - Tk.Theme.space.xs
                    text: column.value
                    color: column.modelData.active ? Tk.Theme.color.text : Tk.Theme.color.textMuted
                    font.weight: column.modelData.active ? Font.DemiBold : Font.Normal
                }
                Rectangle {                      // glow behind the active bar
                    anchors.fill: bar
                    anchors.margins: -Tk.Theme.space.xs
                    radius: Tk.Theme.radius.md
                    color: "transparent"
                    border.width: Tk.Theme.space.xs
                    border.color: Tk.Theme.alpha(column.tint, 0.25)
                    visible: column.modelData.active
                }
                Rectangle {
                    id: bar
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: Math.min(parent.width, Tk.Theme.size.chip)
                    height: ladder.barArea * ladder.fraction(column.value)
                    y: Tk.Theme.size.row + ladder.barArea - height
                    radius: Tk.Theme.radius.sm
                    border.width: column.activeFocus ? Tk.Theme.size.focusRing : 0
                    border.color: Tk.Theme.color.focus
                    gradient: Gradient {
                        GradientStop { position: 0.0; color: column.modelData.active ? Tk.Theme.lighten(column.tint, 0.2) : Tk.Theme.alpha(column.tint, 0.55) }
                        GradientStop { position: 1.0; color: column.modelData.active ? Tk.Theme.mix(column.tint, Tk.Theme.color.bg, 0.45) : Tk.Theme.alpha(column.tint, 0.12) }
                    }
                    Behavior on height { enabled: !column.dragging; NumberAnimation { duration: Tk.Theme.motion.base; easing.type: Easing.OutCubic } }
                }
                Tk.Caption {
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.bottom: parent.bottom
                    text: String(column.index + 1)
                    color: column.modelData.active ? Tk.Theme.color.accent : Tk.Theme.color.textMuted
                    font.weight: column.modelData.active ? Font.DemiBold : Font.Normal
                }
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.SizeVerCursor
                    property real startY: 0
                    onPressed: function(mouse) { startY = mouse.y; column.forceActiveFocus() }
                    onPositionChanged: function(mouse) {
                        if (!pressed || Math.abs(mouse.y - startY) < Tk.Theme.space.sm) return
                        ladder.dragIndex = column.index
                        ladder.dragValue = ladder.valueAt(mouse.y)
                    }
                    onReleased: {
                        if (ladder.dragIndex === column.index) {
                            const v = ladder.dragValue
                            ladder.dragIndex = -1
                            ladder.committed(column.index, v)
                        } else {
                            ladder.activated(column.index)
                        }
                    }
                }
                Tk.ToolTip { text: "Stage " + (column.index + 1) + ": click to make active, drag to change"; visible: hoverArea.hovered }
                HoverHandler { id: hoverArea }
            }
        }
    }
}
