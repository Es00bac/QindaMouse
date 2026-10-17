// SPDX-License-Identifier: MIT
import QtQuick
import QindaTK as Tk

// The macro on a time axis: each press is a bar as long as the key is held,
// pauses are dimmed blocks, releases without a press are ticks. Lanes keep
// overlapping presses (a modifier held under a key) apart.
Item {
    id: strip
    property var model: null          // the events DictListModel
    property int totalMs: 0
    property int selectedRow: -1
    signal picked(int row)

    readonly property real pxPerMs: (width - Tk.Theme.space.md * 2) / Math.max(1, totalMs)
    readonly property real laneHeight: Tk.Theme.size.controlSm
    implicitHeight: laneHeight * 3 + Tk.Theme.size.row + Tk.Theme.space.md * 2

    Rectangle {
        anchors.fill: parent
        radius: Tk.Theme.radius.md
        color: Tk.Theme.color.inputBg
        border.width: Tk.Theme.size.border
        border.color: Tk.Theme.color.inputBorder
    }
    Repeater {                                    // lane guides
        model: 3
        Rectangle {
            required property int index
            x: Tk.Theme.space.md
            width: strip.width - Tk.Theme.space.md * 2
            y: Tk.Theme.space.md + index * strip.laneHeight + strip.laneHeight / 2
            height: Tk.Theme.size.border
            color: Tk.Theme.alpha(Tk.Theme.color.divider, 0.5)
        }
    }
    Repeater {
        model: strip.model
        Item {
            id: ev
            required property var model
            readonly property bool press: model.kind !== "delay" && model.down
            readonly property bool pause: model.kind === "delay"
            visible: press || pause || model.stray
            x: Tk.Theme.space.md + model.start * strip.pxPerMs
            // a pause is a time region behind the bars, the full height of the lanes
            z: pause ? -1 : 0
            y: Tk.Theme.space.md + (pause ? 0 : model.lane * strip.laneHeight) + Tk.Theme.space.xs
            width: pause ? Math.max(Tk.Theme.space.xs, model.delay * strip.pxPerMs)
                 : press && model.hold >= 0 ? Math.max(Tk.Theme.space.xs, model.hold * strip.pxPerMs)
                 : Tk.Theme.size.border * 2
            height: (pause ? strip.laneHeight * 3 : strip.laneHeight) - Tk.Theme.space.xs * 2

            Rectangle {
                anchors.fill: parent
                radius: Tk.Theme.radius.sm
                color: ev.pause ? Tk.Theme.alpha(Tk.Theme.color.textMuted, 0.08)
                     : ev.model.row === strip.selectedRow ? Tk.Theme.color.accent
                     : ev.model.icon === "command" ? Tk.Theme.alpha(Tk.Theme.color.info, 0.45)
                     : Tk.Theme.alpha(Tk.Theme.color.accent, 0.55)
                border.width: ev.pause ? Tk.Theme.size.border : 0
                border.color: Tk.Theme.alpha(Tk.Theme.color.textMuted, 0.3)
            }
            Tk.Caption {
                anchors.left: parent.left
                anchors.leftMargin: Tk.Theme.space.xs
                anchors.verticalCenter: parent.verticalCenter
                width: parent.width - Tk.Theme.space.xs * 2
                visible: ev.press && parent.width > Tk.Theme.size.control
                text: ev.model.label
                color: Tk.Theme.color.accentContrast
                elide: Text.ElideRight
            }
            TapHandler { onTapped: strip.picked(ev.model.row) }
        }
    }
    Tk.Mono {
        x: Tk.Theme.space.md
        anchors.bottom: parent.bottom
        anchors.bottomMargin: Tk.Theme.space.xs
        text: "0 ms"
        color: Tk.Theme.color.textMuted
    }
    Tk.Mono {
        anchors.right: parent.right
        anchors.rightMargin: Tk.Theme.space.md
        anchors.bottom: parent.bottom
        anchors.bottomMargin: Tk.Theme.space.xs
        text: strip.totalMs + " ms"
        color: Tk.Theme.color.textMuted
    }
}
