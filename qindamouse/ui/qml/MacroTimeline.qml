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

    readonly property real scale: (width - Tk.Theme.space.md * 2) / Math.max(1, totalMs)
    readonly property real laneHeight: Tk.Theme.size.controlSm
    implicitHeight: laneHeight * 3 + Tk.Theme.size.row + Tk.Theme.space.md * 2

    function lane(row) {
        // a press goes on the first lane whose last bar has ended
        const rows = model ? model.rows : []
        const ends = []
        for (let i = 0; i <= row && i < rows.length; ++i) {
            const r = rows[i]
            if (r.kind === "delay" || !r.down) continue
            let l = 0
            while (ends[l] !== undefined && ends[l] > r.start) ++l
            ends[l] = r.start + Math.max(r.hold, 1)
            if (i === row) return Math.min(l, 2)
        }
        return 0
    }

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
            visible: press || pause || strayRelease
            readonly property bool strayRelease: !model.down && model.kind !== "delay" && !hasPress
            readonly property bool hasPress: {
                const rows = strip.model ? strip.model.rows : []
                for (let i = model.row - 1; i >= 0; --i)
                    if (rows[i].kind === model.kind && rows[i].code === model.code) return rows[i].down
                return false
            }
            x: Tk.Theme.space.md + model.start * strip.scale
            y: Tk.Theme.space.md + (pause ? strip.laneHeight : strip.lane(model.row) * strip.laneHeight) + Tk.Theme.space.xs
            width: pause ? Math.max(Tk.Theme.space.xs, model.delay * strip.scale)
                 : press && model.hold >= 0 ? Math.max(Tk.Theme.space.xs, model.hold * strip.scale)
                 : Tk.Theme.size.border * 2
            height: strip.laneHeight - Tk.Theme.space.xs * 2

            Rectangle {
                anchors.fill: parent
                radius: Tk.Theme.radius.sm
                color: ev.pause ? Tk.Theme.alpha(Tk.Theme.color.textMuted, 0.12)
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
