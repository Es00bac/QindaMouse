// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Shapes
import QtQuick.Templates as T
import QindaTK as Tk

// Callout labels beside the mouse. A single button (or lighting zone) gets
// a card linked to its part by a leader line; a group of buttons (an MMO
// side panel) gets one magnified keypad card linked to the group, laid out
// in the group's own rows and columns, so lines never cross the grid.
// Every card and keypad cell is a tab stop.
//
// Each entry arrives with its side ("left"/"right"), size and anchors in
// this item's coordinates (MouseStage computes them); a side's entries are
// sorted by anchor y and pushed apart so they never overlap.
Item {
    id: root
    property var items: []
    property rect mouseRect: Qt.rect(0, 0, 0, 0)
    property string hovered: ""
    property string selected: ""
    property real topReserve: 0
    property real bottomReserve: 0
    signal activated(string id)
    signal hoverChanged(string id, bool on)

    readonly property real gap: Tk.Theme.space.sm
    readonly property real margin: Tk.Theme.space.xl
    readonly property var placed: layout(items, width, height)

    function column(list, side, w, h) {
        list.sort(function(a, b) { return a.ay - b.ay })
        const top = topReserve + margin, bottom = h - bottomReserve - margin
        const ys = list.map(function(it) { return it.ay - it.height / 2 })
        for (let i = 0; i < ys.length; ++i)
            ys[i] = Math.max(ys[i], i > 0 ? ys[i - 1] + list[i - 1].height + gap : top)
        const n = ys.length
        if (n > 0 && ys[n - 1] + list[n - 1].height > bottom) {
            ys[n - 1] = bottom - list[n - 1].height
            for (let i = n - 2; i >= 0; --i) ys[i] = Math.min(ys[i], ys[i + 1] - list[i].height - gap)
            let floor = top
            for (let i = 0; i < n; ++i) { ys[i] = Math.max(ys[i], floor); floor = ys[i] + list[i].height + gap }
        }
        return list.map(function(it, i) {
            const x = side === "left" ? margin : w - margin - it.width
            const edge = side === "left" ? x + it.width : x
            const cy = ys[i] + it.height / 2
            // Groups link to the near edge of their outline, singles to their part.
            const tx = it.type === "group" ? (side === "left" ? it.box.x : it.box.x + it.box.width) : it.ax
            const ty = it.type === "group" ? Math.max(it.box.y, Math.min(cy, it.box.y + it.box.height)) : it.ay
            const elbow = side === "left"
                ? Math.max(edge + gap, Math.min(tx - gap, mouseRect.x - gap))
                : Math.min(edge - gap, Math.max(tx + gap, mouseRect.x + mouseRect.width + gap))
            return Object.assign({}, it, { "x": x, "y": ys[i],
                                           "line": [Qt.point(edge, cy), Qt.point(elbow, cy), Qt.point(tx, ty)] })
        })
    }
    function layout(list, w, h) {
        return column(list.filter(function(it) { return it.side === "left" }), "left", w, h)
            .concat(column(list.filter(function(it) { return it.side === "right" }), "right", w, h))
    }
    function lit(id) { return id === hovered || id === selected }

    Repeater {
        model: root.placed
        Item {
            id: callout
            required property var modelData
            readonly property bool isGroup: modelData.type === "group"
            readonly property bool lit: isGroup ? modelData.cells.some(function(c) { return root.lit(c.id) })
                                                : root.lit(modelData.id)
            anchors.fill: parent

            Shape {
                anchors.fill: parent
                preferredRendererType: Shape.CurveRenderer
                ShapePath {
                    fillColor: "transparent"
                    strokeColor: callout.lit ? Tk.Theme.color.accent : Tk.Theme.alpha(Tk.Theme.color.textMuted, 0.45)
                    strokeWidth: callout.lit ? Tk.Theme.size.border * 1.5 : Tk.Theme.size.border
                    joinStyle: ShapePath.RoundJoin
                    PathPolyline { path: callout.modelData.line }
                }
                ShapePath {                      // the group's outline on the mouse
                    fillColor: "transparent"
                    strokeColor: callout.isGroup ? Tk.Theme.alpha(Tk.Theme.color.accent, callout.lit ? 0.7 : 0.35) : "transparent"
                    strokeWidth: callout.isGroup ? Tk.Theme.size.border : -1
                    strokeStyle: ShapePath.DashLine
                    dashPattern: [Tk.Theme.space.xs, Tk.Theme.space.xs]
                    PathRectangle {
                        x: callout.isGroup ? callout.modelData.box.x : 0
                        y: callout.isGroup ? callout.modelData.box.y : 0
                        width: callout.isGroup ? callout.modelData.box.width : 0
                        height: callout.isGroup ? callout.modelData.box.height : 0
                        radius: Tk.Theme.radius.md
                    }
                }
            }
            Rectangle {                          // the anchor dot
                visible: !callout.isGroup
                x: callout.modelData.ax - width / 2
                y: callout.modelData.ay - height / 2
                width: callout.lit ? Tk.Theme.space.md : Tk.Theme.space.sm + Tk.Theme.space.xs
                height: width
                radius: width / 2
                color: callout.lit ? Tk.Theme.color.accent : Tk.Theme.color.textMuted
                border.width: Tk.Theme.size.border
                border.color: Tk.Theme.color.canvas
            }

            CalloutCard {                        // a single button or zone
                visible: !callout.isGroup
                x: callout.modelData.x
                y: callout.modelData.y
                width: callout.modelData.width
                height: callout.modelData.height
                entry: callout.modelData
                side: callout.modelData.side
            }

            Rectangle {                          // a group: the magnified keypad
                objectName: callout.isGroup ? "groupCallout_" + callout.modelData.group : ""
                visible: callout.isGroup
                x: callout.modelData.x
                y: callout.modelData.y
                width: callout.modelData.width
                height: callout.modelData.height
                radius: Tk.Theme.radius.lg
                color: Tk.Theme.alpha(Tk.Theme.color.panel, 0.94)
                border.width: Tk.Theme.size.border
                border.color: callout.lit ? Tk.Theme.color.controlActiveBorder : Tk.Theme.color.controlBorder
                Tk.Overline {
                    x: Tk.Theme.space.md
                    y: Tk.Theme.space.sm
                    title: callout.isGroup ? callout.modelData.title : ""
                }
                Repeater {
                    model: callout.isGroup ? callout.modelData.cells : []
                    CalloutCard {
                        required property var modelData
                        compact: true
                        entry: modelData
                        side: callout.modelData.side
                        x: Tk.Theme.space.md + modelData.col * (callout.modelData.cellWidth + root.gap)
                        y: Tk.Theme.size.row + Tk.Theme.space.sm + modelData.row * (callout.modelData.cellHeight + root.gap)
                        width: callout.modelData.cellWidth
                        height: callout.modelData.cellHeight
                    }
                }
            }
        }
    }

    component CalloutCard: T.AbstractButton {
        id: card
        property var entry: ({})
        property string side: "left"
        property bool compact: false
        readonly property bool lit: root.lit(entry.id) || hovered
        objectName: "callout_" + entry.id
        hoverEnabled: true
        focusPolicy: Qt.TabFocus
        Accessible.role: Accessible.Button
        Accessible.name: (entry.title || "") + ": " + (entry.text || "")
        onClicked: root.activated(entry.id)
        onHoveredChanged: root.hoverChanged(entry.id, hovered)
        Keys.onReturnPressed: root.activated(entry.id)
        Keys.onEnterPressed: root.activated(entry.id)

        background: Item {
            Rectangle {                          // glow
                anchors.fill: parent
                anchors.margins: -Tk.Theme.space.xs
                radius: Tk.Theme.radius.md + Tk.Theme.space.xs
                color: "transparent"
                border.width: Tk.Theme.space.xs
                border.color: Tk.Theme.alpha(Tk.Theme.color.accent, 0.16)
                visible: card.lit
            }
            Rectangle {
                anchors.fill: parent
                radius: Tk.Theme.radius.md
                color: card.lit ? Tk.Theme.mix(Tk.Theme.color.panel, Tk.Theme.color.accent, 0.14)
                                : card.compact ? Tk.Theme.color.panelAlt : Tk.Theme.alpha(Tk.Theme.color.panel, 0.92)
                border.width: card.activeFocus ? Tk.Theme.size.focusRing : Tk.Theme.size.border
                border.color: card.activeFocus ? Tk.Theme.color.focus
                            : card.lit ? Tk.Theme.color.accent : Tk.Theme.color.controlBorder
                Behavior on color { ColorAnimation { duration: Tk.Theme.motion.fast } }
            }
            Rectangle {                          // staged marker / lit strip
                width: card.compact ? parent.width - Tk.Theme.space.md * 2 : Tk.Theme.space.xs
                height: card.compact ? Tk.Theme.space.xs : parent.height - Tk.Theme.space.md * 2
                radius: Tk.Theme.space.xs / 2
                x: card.compact ? Tk.Theme.space.md : (card.side === "left" ? parent.width - width - Tk.Theme.space.xs : Tk.Theme.space.xs)
                y: card.compact ? parent.height - height - Tk.Theme.size.border : (parent.height - height) / 2
                color: card.entry.changed ? Tk.Theme.color.warning : card.lit ? Tk.Theme.color.accent : "transparent"
            }
        }
        contentItem: Item {
            Tk.Flex {
                anchors.fill: parent
                anchors.leftMargin: card.compact ? Tk.Theme.space.sm : Tk.Theme.space.md
                anchors.rightMargin: card.compact ? Tk.Theme.space.sm : Tk.Theme.space.md
                direction: Tk.Flex.Row
                align: Tk.Flex.Center
                gap: Tk.Theme.space.sm
                Rectangle {
                    visible: !card.compact
                    implicitWidth: Tk.Theme.size.control
                    implicitHeight: implicitWidth
                    radius: Tk.Theme.radius.sm
                    Tk.Flex.shrink: 0
                    color: card.entry.swatch ? card.entry.swatch
                         : Tk.Theme.alpha(Tk.Theme.color.accent, card.lit ? 0.24 : 0.1)
                    border.width: card.entry.swatch ? Tk.Theme.size.border : 0
                    border.color: Tk.Theme.color.borderStrong
                    Tk.Icon {
                        anchors.centerIn: parent
                        visible: !card.entry.swatch
                        name: card.entry.icon || "circle"
                        size: Tk.Theme.size.icon
                        color: card.lit ? Tk.Theme.color.accent : Tk.Theme.color.textMuted
                    }
                }
                Tk.Flex {
                    direction: Tk.Flex.Column
                    Tk.Flex.grow: 1
                    Tk.Flex.basis: 0
                    Tk.Caption { text: card.entry.title || ""; elide: Text.ElideRight }
                    Tk.Label {
                        objectName: "calloutText"
                        text: card.entry.text || ""
                        font.weight: Font.DemiBold
                        color: card.entry.changed ? Tk.Theme.color.warning : Tk.Theme.color.text
                        elide: Text.ElideRight
                    }
                }
            }
        }
        Tk.ToolTip {
            text: (card.entry.title || "") + ": " + (card.entry.text || "") + (card.entry.changed ? " (staged)" : "")
            visible: card.hovered
        }
    }
}
