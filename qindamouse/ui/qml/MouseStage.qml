// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Shapes
import QindaTK as Tk

// The centre of the window: the interactive mouse on a lit stage, the
// callouts beside it, a HUD with the model and its live values, and the
// view switcher. Buttons are clickable on the Buttons page, lighting zones
// on the Lighting page; elsewhere the mouse is a live preview.
Item {
    id: stage
    property string page: "buttons"
    property var zonePreview: null
    property bool calloutsVisible: true
    property string selectedZone: ""
    property string hovered: ""
    signal openDemo()
    signal pageRequested(string id)
    signal calloutsToggled()
    signal zoneSelected(string id)

    readonly property var device: backend.device
    readonly property var editor: backend.buttonEditor
    readonly property var views: backend.views
    readonly property var viewData: {
        for (let i = 0; i < views.length; ++i) if (views[i].name === editor.view) return views[i]
        return views.length > 0 ? views[0] : null
    }
    readonly property bool showButtons: page === "buttons"
    readonly property bool showZones: page === "lighting"
    readonly property bool calloutsOn: calloutsVisible && (showButtons || showZones)
                                       && width > Tk.Theme.size.panelMinWidth * 3
    readonly property real cardWidth: Math.max(Tk.Theme.size.panelMinWidth * 0.72,
                                               Math.min(Tk.Theme.size.panelMinWidth, width * 0.19))
    readonly property real cardHeight: Tk.Theme.size.row * 2
    readonly property real cellWidth: Math.max(Tk.Theme.size.tableColumn,
                                               Math.min(Tk.Theme.size.tableColumn * 1.4, width * 0.11))
    readonly property real cellHeight: Tk.Theme.size.row * 2 - Tk.Theme.space.xs
    readonly property real lineRoom: Tk.Theme.space.xxxl * 1.5
    readonly property real leftReserve: reserve("left")
    readonly property real rightReserve: reserve("right")
    readonly property real topReserve: hud.implicitHeight + Tk.Theme.space.xl * 2
    readonly property real bottomReserve: viewIsland.implicitHeight + Tk.Theme.space.xl * 2
    readonly property var zoneMap: {
        const out = {}
        const zones = backend.tuningEditor.lighting.zones || []
        for (let i = 0; i < zones.length; ++i) {
            const z = Object.assign({}, zones[i])
            if (zonePreview && zonePreview.id === z.id) Object.assign(z, zonePreview)
            // A firmware-scaled brightness/speed the spec does not expose is
            // kept as read; the preview just shows full brightness, mid speed.
            if (!z.hasBrightness) z.brightness = 100
            if (!z.hasSpeed) z.speed = 50
            out[z.id] = z
        }
        return out
    }

    function centre(b) { return [b[0] + b[2] / 2, b[1] + b[3] / 2] }
    function clusters(values, tolerance) {
        const sorted = values.slice().sort(function(a, b) { return a - b })
        const out = []
        for (let i = 0; i < sorted.length; ++i)
            if (!out.length || sorted[i] - out[out.length - 1] > tolerance) out.push(sorted[i])
        return out
    }
    function nearest(list, value) {
        let best = 0
        for (let i = 1; i < list.length; ++i) if (Math.abs(list[i] - value) < Math.abs(list[best] - value)) best = i
        return best
    }
    function reserve(side) {
        let widest = 0
        for (let i = 0; i < calloutPlan.length; ++i)
            if (calloutPlan[i].side === side) widest = Math.max(widest, calloutPlan[i].width)
        return widest > 0 ? widest + lineRoom + Tk.Theme.space.xl : lineRoom
    }

    // Which callouts go where, in SVG units (independent of the stage size):
    // groups of four or more buttons become one keypad card on their side;
    // the other buttons (or zones) split evenly by x between the columns.
    readonly property var calloutPlan: {
        const v = viewData
        if (!v || !calloutsOn) return []
        const singles = [], groups = {}, out = []
        const bindings = editor.bindings
        const labels = backend.options.modeLabels
        for (let i = 0; i < v.elements.length; ++i) {
            const el = v.elements[i]
            if (!el.bounds) continue
            if (showButtons && el.role === "button" && bindings[el.ref] !== undefined) {
                const b = bindings[el.ref]
                const it = { "type": "single", "id": el.ref, "title": b.label, "text": b.text, "icon": b.icon,
                             "changed": b.changed, "swatch": "", "bounds": el.bounds }
                if (b.group) (groups[b.group] = groups[b.group] || []).push(it)
                else singles.push(it)
            } else if (showZones && el.role === "zone" && zoneMap[el.ref] !== undefined) {
                const z = zoneMap[el.ref]
                singles.push({ "type": "single", "id": el.ref, "title": z.label,
                               "text": (labels[z.mode] || z.mode) + (z.mode !== "off" && z.hasBrightness && z.brightness < 100 ? " · " + z.brightness + "%" : ""),
                               "icon": "sun", "changed": z.changed, "swatch": z.mode === "off" ? "" : z.color,
                               "bounds": el.bounds })
            }
        }
        const middle = v.box[0] + v.box[2] / 2
        for (const name in groups) {
            const cells = groups[name]
            if (cells.length < 4) { Array.prototype.push.apply(singles, cells); continue }
            const tolerance = Math.min.apply(null, cells.map(function(c) { return Math.min(c.bounds[2], c.bounds[3]) })) / 2
            const xs = clusters(cells.map(function(c) { return centre(c.bounds)[0] }), tolerance)
            const ys = clusters(cells.map(function(c) { return centre(c.bounds)[1] }), tolerance)
            let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity
            const placedCells = cells.map(function(c) {
                const p = centre(c.bounds)
                x0 = Math.min(x0, c.bounds[0]); y0 = Math.min(y0, c.bounds[1])
                x1 = Math.max(x1, c.bounds[0] + c.bounds[2]); y1 = Math.max(y1, c.bounds[1] + c.bounds[3])
                return Object.assign({}, c, { "col": nearest(xs, p[0]), "row": nearest(ys, p[1]) })
            })
            out.push({ "type": "group", "id": "group:" + name, "group": name,
                       "title": name.replace(/-/g, " "), "cells": placedCells, "bounds": [x0, y0, x1 - x0, y1 - y0],
                       "side": (x0 + x1) / 2 <= middle ? "left" : "right",
                       "cellWidth": cellWidth, "cellHeight": cellHeight,
                       "width": Tk.Theme.space.md * 2 + xs.length * cellWidth + (xs.length - 1) * Tk.Theme.space.sm,
                       "height": Tk.Theme.size.row + Tk.Theme.space.sm + ys.length * cellHeight
                                 + (ys.length - 1) * Tk.Theme.space.sm + Tk.Theme.space.md })
        }
        singles.sort(function(a, b) { return centre(a.bounds)[0] - centre(b.bounds)[0] || centre(a.bounds)[1] - centre(b.bounds)[1] })
        const half = Math.ceil(singles.length / 2)
        for (let i = 0; i < singles.length; ++i)
            out.push(Object.assign(singles[i], { "side": i < half ? "left" : "right",
                                                 "width": cardWidth, "height": cardHeight }))
        return out
    }
    // The plan placed on the stage: anchors in stage coordinates.
    readonly property var calloutItems: {
        const mx = mouseView.x, my = mouseView.y
        return calloutPlan.map(function(e) {
            const c = mouseView.centerOf(e.bounds)
            const it = Object.assign({}, e, { "ax": c.x + mx, "ay": c.y + my })
            if (e.type === "group") {
                const a = mouseView.toItem(e.bounds[0], e.bounds[1])
                const pad = Tk.Theme.space.sm
                it.box = Qt.rect(a.x + mx - pad, a.y + my - pad, e.bounds[2] * mouseView.fit + pad * 2,
                                 e.bounds[3] * mouseView.fit + pad * 2)
                it.cells = e.cells.map(function(cell) {
                    const p = mouseView.centerOf(cell.bounds)
                    return Object.assign({}, cell, { "ax": p.x + mx, "ay": p.y + my })
                })
            }
            return it
        })
    }
    readonly property var activeDpi: {
        const d = backend.tuningEditor.dpi
        if (!d.supported) return null
        return d.stages[d.active] || null
    }

    // ---- the stage itself ----
    Rectangle { anchors.fill: parent; color: Tk.Theme.color.canvas }

    Shape {                                  // spotlight behind the mouse
        id: spotlight
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        readonly property real cx: mouseView.x + mouseView.drawnRect.x + mouseView.drawnRect.width / 2
        readonly property real cy: mouseView.y + mouseView.drawnRect.y + mouseView.drawnRect.height / 2
        readonly property real r: Math.max(mouseView.drawnRect.width, mouseView.drawnRect.height) * 0.8
        ShapePath {
            strokeWidth: -1
            fillGradient: RadialGradient {
                centerX: spotlight.cx; centerY: spotlight.cy; centerRadius: Math.max(1, spotlight.r)
                focalX: spotlight.cx; focalY: spotlight.cy
                GradientStop { position: 0.0; color: Tk.Theme.alpha(Tk.Theme.color.accent, 0.11) }
                GradientStop { position: 0.45; color: Tk.Theme.alpha(Tk.Theme.color.accent, 0.035) }
                GradientStop { position: 1.0; color: "transparent" }
            }
            PathRectangle { x: 0; y: 0; width: spotlight.width; height: spotlight.height }
        }
    }

    Shape {                                  // HUD rings around the mouse
        id: rings
        anchors.fill: parent
        visible: stage.device.connected && stage.viewData !== null
        preferredRendererType: Shape.CurveRenderer
        readonly property real r: spotlight.r * 0.78
        ShapePath {
            fillColor: "transparent"
            strokeColor: Tk.Theme.alpha(Tk.Theme.color.accent, 0.08)
            strokeWidth: Tk.Theme.size.border
            PathAngleArc { centerX: spotlight.cx; centerY: spotlight.cy; radiusX: rings.r; radiusY: rings.r; startAngle: 0; sweepAngle: 360 }
        }
        ShapePath {
            fillColor: "transparent"
            strokeColor: Tk.Theme.alpha(Tk.Theme.color.accent, 0.14)
            strokeWidth: Tk.Theme.size.focusRing
            capStyle: ShapePath.RoundCap
            PathAngleArc { centerX: spotlight.cx; centerY: spotlight.cy; radiusX: rings.r; radiusY: rings.r; startAngle: rings.spin - 30; sweepAngle: 60 }
            PathMove { x: spotlight.cx + rings.r * Math.cos((rings.spin + 150) * Math.PI / 180); y: spotlight.cy + rings.r * Math.sin((rings.spin + 150) * Math.PI / 180) }
            PathAngleArc { centerX: spotlight.cx; centerY: spotlight.cy; radiusX: rings.r; radiusY: rings.r; startAngle: rings.spin + 150; sweepAngle: 60; moveToStart: false }
        }
        property real spin: 0
        NumberAnimation on spin {
            from: 0; to: 360
            loops: Animation.Infinite
            duration: Math.max(1, Tk.Theme.motion.slow * 120)
            running: rings.visible && Tk.Theme.motion.slow > 0
        }
    }

    Shape {                                  // corner brackets
        anchors.fill: parent
        ShapePath {
            fillColor: "transparent"
            strokeColor: Tk.Theme.alpha(Tk.Theme.color.accent, 0.28)
            strokeWidth: Tk.Theme.size.border
            PathMultiline {
                readonly property real w: stage.width
                readonly property real h: stage.height
                readonly property real m: Tk.Theme.space.lg
                readonly property real l: Tk.Theme.space.xxl
                paths: [
                    [Qt.point(m, m + l), Qt.point(m, m), Qt.point(m + l, m)],
                    [Qt.point(w - m - l, m), Qt.point(w - m, m), Qt.point(w - m, m + l)],
                    [Qt.point(m, h - m - l), Qt.point(m, h - m), Qt.point(m + l, h - m)],
                    [Qt.point(w - m - l, h - m), Qt.point(w - m, h - m), Qt.point(w - m, h - m - l)]
                ]
            }
        }
    }

    MouseView {
        id: mouseView
        objectName: "mouseView"
        visible: stage.device.connected
        x: stage.leftReserve
        y: stage.topReserve
        width: Math.max(0, stage.width - stage.leftReserve - stage.rightReserve)
        height: Math.max(0, stage.height - stage.topReserve - stage.bottomReserve)
        viewData: stage.viewData
        bindings: stage.editor.bindings
        zones: stage.zoneMap
        selected: stage.editor.selected
        selectedZone: stage.selectedZone
        linked: stage.hovered
        buttonsInteractive: stage.showButtons
        zonesInteractive: stage.showZones
        onButtonClicked: function(id) { stage.editor.select(id) }
        onZoneClicked: function(id) { stage.zoneSelected(id) }
        onHovered: function(id, on) { if (on) stage.hovered = id; else if (stage.hovered === id) stage.hovered = "" }
    }

    Callouts {
        id: callouts
        objectName: "callouts"
        anchors.fill: parent
        visible: stage.calloutsOn && stage.device.connected
        items: stage.calloutItems
        mouseRect: Qt.rect(mouseView.x + mouseView.drawnRect.x, mouseView.y + mouseView.drawnRect.y,
                           mouseView.drawnRect.width, mouseView.drawnRect.height)
        topReserve: stage.topReserve - Tk.Theme.space.xl
        bottomReserve: stage.bottomReserve - Tk.Theme.space.xl
        hovered: stage.hovered
        selected: stage.showButtons ? stage.editor.selected : stage.selectedZone
        onActivated: function(id) { if (stage.showButtons) stage.editor.select(id); else stage.zoneSelected(id) }
        onHoverChanged: function(id, on) { if (on) stage.hovered = id; else if (stage.hovered === id) stage.hovered = "" }
    }

    // ---- HUD: the model ----
    Tk.Flex {
        id: hud
        objectName: "stageHud"
        x: Tk.Theme.space.xl + Tk.Theme.space.md
        y: Tk.Theme.space.xl
        visible: stage.device.connected
        direction: Tk.Flex.Column
        gap: Tk.Theme.space.xs
        Tk.Overline { title: stage.device.vendor || ""; wide: true }
        Tk.Heading { objectName: "stageTitle"; level: 1; text: stage.device.name || "" }
        Tk.Flex {
            direction: Tk.Flex.Row
            align: Tk.Flex.Center
            gap: Tk.Theme.space.sm
            Tk.Badge {
                objectName: "supportBadge"
                text: stage.device.supportInfo ? stage.device.supportInfo.label || "" : ""
                variant: stage.device.supportInfo ? stage.device.supportInfo.variant || "default" : "default"
                tooltip: stage.device.supportInfo ? stage.device.supportInfo.summary || "" : ""
            }
            Tk.Badge { text: stage.device.demo ? "Demo" : "Connected"; variant: stage.device.demo ? "default" : "success" }
            Tk.Badge {
                visible: stage.device.needsOptIn === true
                text: stage.device.experimental ? "Experimental writes on" : "Writes off"
                variant: stage.device.experimental ? "accent" : "default"
            }
        }
    }

    // ---- HUD: live values ----
    Tk.Flex {
        objectName: "stageStats"
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.rightMargin: Tk.Theme.space.xl + Tk.Theme.space.md
        anchors.topMargin: Tk.Theme.space.xl
        visible: stage.device.connected
        direction: Tk.Flex.Row
        gap: Tk.Theme.space.sm
        StatChip {
            readonly property bool live: backend.status.dpi !== undefined && backend.status.dpi > 0
            visible: live || stage.activeDpi !== null
            iconName: "gauge"; label: "DPI"
            value: live ? String(backend.status.dpi) : stage.activeDpi ? String(stage.activeDpi.x) : ""
            tooltip: live ? "DPI the mouse is using now (stage " + (backend.status.dpiStage + 1) + ")"
                          : "Active DPI stage of the profile being edited"
            onClicked: stage.pageRequested("performance")
        }
        StatChip {
            visible: backend.tuningEditor.polling.supported === true && backend.tuningEditor.polling.known === true
            iconName: "activity"; label: "Polling"
            value: backend.tuningEditor.polling.current + " Hz"
            onClicked: stage.pageRequested("performance")
        }
        StatChip {
            readonly property bool live: backend.status.activeProfile !== undefined && backend.status.activeProfile >= 0
            visible: backend.profiles.count > 1
            iconName: "layers"; label: "Active profile"
            value: String((live ? backend.status.activeProfile : backend.profiles.deviceActive) + 1)
            tooltip: "The profile the mouse is using" + (live ? " now" : "")
        }
        StatChip {
            visible: backend.status.battery !== undefined && backend.status.battery >= 0
            iconName: "zap"; label: "Battery"
            value: backend.status.battery + "%"
        }
    }

    // ---- view switcher ----
    Tk.Island {
        id: viewIsland
        objectName: "viewIsland"
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: Tk.Theme.space.xl
        visible: stage.device.connected && stage.views.length > 0
        Tk.Segmented {
            objectName: "viewSwitcher"
            visible: stage.views.length > 1
            tooltip: "Mouse view"
            model: stage.views.map(function(v) { return { "text": v.label, "value": v.name } })
            currentIndex: stage.views.indexOf(stage.viewData)
            onActivated: function(i) { stage.editor.setView(stage.views[i].name) }
        }
        Tk.IconButton {
            objectName: "labelsToggle"
            visible: stage.showButtons || stage.showZones
            iconName: "tag"
            checkable: true
            checked: stage.calloutsVisible
            tooltip: stage.calloutsVisible ? "Hide labels" : "Show labels"
            onClicked: stage.calloutsToggled()
        }
        Tk.Caption {
            text: stage.showButtons ? "Click a button or a label to edit it"
                : stage.showZones ? "Effects preview live; Apply writes them" : ""
            visible: text.length > 0
        }
    }

    // ---- nothing connected ----
    Tk.EmptyState {
        objectName: "stageEmpty"
        anchors.centerIn: parent
        visible: !stage.device.connected
        iconName: "mouse-pointer-2"
        title: "No mouse connected"
        text: "Plug in a supported mouse by cable or receiver and it appears in the device menu on its own. Or try any model as a demo."
        Tk.Flex {
            direction: Tk.Flex.Row
            gap: Tk.Theme.space.sm
            justify: Tk.Flex.Center
            Tk.Button { text: "Try a demo mouse"; iconName: "gamepad-2"; variant: "accent"; onClicked: stage.openDemo() }
            Tk.Button { text: "Rescan"; iconName: "refresh-cw"; visible: !backend.demoOnly; onClicked: backend.scan() }
        }
    }
    Tk.EmptyState {
        anchors.centerIn: parent
        visible: stage.device.connected && stage.views.length === 0
        iconName: "image-off"
        title: "No illustration"
        text: "This model has no artwork yet. Pick its buttons in the inspector on the right."
    }

    component StatChip: Tk.Box {
        id: chip
        property string iconName: ""
        property string label: ""
        property string value: ""
        color: Tk.Theme.color.islandBg
        borderWidth: Tk.Theme.size.border
        borderColor: chip.hovered ? Tk.Theme.color.controlHoverBorder : Tk.Theme.color.islandBorder
        radius: Tk.Theme.radius.full
        paddingLeft: Tk.Theme.space.md
        paddingRight: Tk.Theme.space.md
        paddingTop: Tk.Theme.space.xs
        paddingBottom: Tk.Theme.space.xs
        interactive: true
        tooltip: label + " " + value
        Tk.Flex {
            direction: Tk.Flex.Row
            align: Tk.Flex.Center
            gap: Tk.Theme.space.sm
            Tk.Icon { name: chip.iconName; size: Tk.Theme.size.icon; color: Tk.Theme.color.accent }
            Tk.Caption { text: chip.label }
            Tk.Mono { text: chip.value; color: Tk.Theme.color.text; font.weight: Font.DemiBold }
        }
    }
}
