// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Shapes
import QindaTK as Tk

// One art view (top, left, right) fitted into this item. The canvas holds
// the elements in SVG user units and is scaled as a whole, so hit-testing,
// callout anchors and strokes all share one transform: toItem() maps an SVG
// point to this item's coordinates.
Item {
    id: view
    property var viewData: null
    property var bindings: ({})
    property var zones: ({})                // zone id -> {mode, color, brightness, speed}
    property string selected: ""
    property string selectedZone: ""
    property string linked: ""              // the id whose callout is hovered
    property bool buttonsInteractive: true
    property bool zonesInteractive: false
    signal buttonClicked(string id)
    signal zoneClicked(string id)
    signal hovered(string id, bool on)

    readonly property var box: viewData ? viewData.box : [0, 0, 1, 1]
    readonly property real fit: Math.max(0.01, Math.min(width / box[2], height / box[3]))
    readonly property real originX: (width - box[2] * fit) / 2
    readonly property real originY: (height - box[3] * fit) / 2
    readonly property rect drawnRect: Qt.rect(originX, originY, box[2] * fit, box[3] * fit)

    function toItem(x, y) { return Qt.point(originX + (x - box[0]) * fit, originY + (y - box[1]) * fit) }
    function centerOf(bounds) {
        return bounds ? toItem(bounds[0] + bounds[2] / 2, bounds[1] + bounds[3] / 2) : Qt.point(0, 0)
    }
    function shapeFor(id) {
        for (let i = 0; i < parts.count; ++i) {
            const item = parts.itemAt(i)
            if (item && item.element.ref === id && item.element.role !== "shell") return item
        }
        return null
    }

    Connections {
        target: backend.buttonEditor
        function onPulsed(id) { const s = view.shapeFor(id); if (s) s.flash() }
    }

    // A soft floor shadow under the mouse.
    Shape {
        id: floor
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        // Seen from above the shadow spreads behind the shell; from the side
        // it is a floor shadow under it.
        readonly property bool above: view.viewData !== null && view.viewData.kind === "top"
        readonly property real cx: view.originX + view.box[2] * view.fit / 2
        readonly property real cy: view.originY + view.box[3] * view.fit * (above ? 0.56 : 0.93)
        readonly property real rx: view.box[2] * view.fit * (above ? 0.62 : 0.42)
        readonly property real ry: Math.max(Tk.Theme.space.md, view.box[3] * view.fit * (above ? 0.5 : 0.05))
        // A round gradient squashed into an ellipse: soft on every side.
        transform: Scale { origin.x: floor.cx; origin.y: floor.cy; yScale: floor.ry / Math.max(1, floor.rx) }
        ShapePath {
            strokeWidth: -1
            fillGradient: RadialGradient {
                centerX: floor.cx; centerY: floor.cy; centerRadius: floor.rx
                focalX: centerX; focalY: centerY
                GradientStop { position: 0.0; color: Tk.Theme.alpha(Tk.Theme.color.shadow, floor.above ? 0.5 : 0.65) }
                GradientStop { position: 1.0; color: "transparent" }
            }
            PathAngleArc {
                centerX: floor.cx; centerY: floor.cy
                radiusX: floor.rx; radiusY: floor.rx
                startAngle: 0; sweepAngle: 360
            }
        }
    }

    Item {
        id: canvas
        objectName: "artCanvas"
        x: view.originX
        y: view.originY
        width: view.box[2]
        height: view.box[3]
        scale: view.fit
        transformOrigin: Item.TopLeft
        Repeater {
            id: parts
            model: view.viewData ? view.viewData.elements : []
            ArtShape {
                required property var modelData
                element: modelData
                box: view.box
                px: 1 / view.fit
                interactive: element.role === "button" ? view.buttonsInteractive
                           : element.role === "zone" && view.zonesInteractive
                selected: element.role === "button" && view.buttonsInteractive && element.ref === view.selected
                zoneSelected: element.role === "zone" && view.zonesInteractive && element.ref === view.selectedZone
                linked: element.role !== "shell" && element.ref === view.linked
                changed: element.role === "button" && view.bindings[element.ref] !== undefined
                         && view.bindings[element.ref].changed === true
                zone: element.role === "zone" ? (view.zones[element.ref] || null) : null
                onActivated: element.role === "button" ? view.buttonClicked(element.ref) : view.zoneClicked(element.ref)
                onHoverChanged: function(on) { view.hovered(element.ref, on) }
            }
        }
    }
}
