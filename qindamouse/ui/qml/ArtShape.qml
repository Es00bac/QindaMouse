// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Shapes
import QindaTK as Tk

// One element of a mouse illustration (qindamouse/art.py): a shell part
// coloured by its tone, a bindable button, or a lighting zone. It sits in
// SVG user units inside MouseView's scaled canvas; `px` is one screen pixel
// in those units, so strokes and glows keep their on-screen width.
//
// AGENT-NOTE: hit-testing follows the outline (containsMode FillContains):
// the HoverHandler and TapHandler are the Shape's own, and pointer delivery
// asks Shape.contains(), which tests the path fill, not the bounding box.
// The glow is stroked under the fill, so only its outer half shows, which
// reads as light around the part on both the software and GPU renderers.
Shape {
    id: shape
    required property var element          // {id, role, ref, d, tone, stroke, bounds}
    property var box: [0, 0, 1, 1]
    property real px: 1
    property bool interactive: false
    property bool selected: false
    property bool linked: false             // its callout is hovered
    property bool changed: false
    property var zone: null                 // {mode, color, brightness, speed}
    property bool zoneSelected: false
    signal activated()
    signal hoverChanged(bool hovered)

    readonly property bool isButton: element.role === "button"
    readonly property bool isZone: element.role === "zone"
    readonly property bool hot: interactive && (hover.hovered || linked)
    readonly property var b: element.bounds || [0, 0, 0, 0]
    readonly property color accent: Tk.Theme.color.accent

    function flash() { pulseAnim.restart() }

    objectName: element.id.length > 0 ? element.id : "shell"
    x: -box[0]
    y: -box[1]
    width: box[0] + box[2]
    height: box[1] + box[3]
    containsMode: Shape.FillContains
    preferredRendererType: Shape.CurveRenderer
    antialiasing: true
    z: selected || zoneSelected ? 3 : hot ? 2 : isZone ? 1 : 0

    HoverHandler {
        id: hover
        enabled: shape.interactive
        cursorShape: Qt.PointingHandCursor
        onHoveredChanged: shape.hoverChanged(hovered)
    }
    TapHandler {
        enabled: shape.interactive
        onTapped: shape.activated()
    }

    // ---- tone colours, derived from theme roles ----
    readonly property color toneFill: {
        switch (element.tone) {
        case "body": return Tk.Theme.mix(Tk.Theme.color.panel, Tk.Theme.color.surface, 0.35)
        case "dark": return Tk.Theme.mix(Tk.Theme.color.bg, Tk.Theme.color.panel, 0.3)
        case "accent": return Tk.Theme.alpha(accent, 0.28)
        case "glass": return Tk.Theme.alpha(Tk.Theme.color.text, 0.06)
        case "line": return Tk.Theme.mix(Tk.Theme.color.border, Tk.Theme.color.text, 0.22)
        default: return Tk.Theme.mix(Tk.Theme.color.panel, Tk.Theme.color.text, 0.06)   // panel
        }
    }
    readonly property color restStroke: Tk.Theme.mix(Tk.Theme.color.border, Tk.Theme.color.text, 0.14)

    // ---- lighting ----
    readonly property string mode: zone ? zone.mode : "off"
    readonly property bool animated: isZone && ["breathing", "cycle", "wave", "reactive", "neon", "flash"].indexOf(mode) >= 0
    readonly property real period: Tk.Theme.motion.slow * (4 + (100 - (zone ? zone.speed : 50)) * 0.2)
    property real phase: 0
    NumberAnimation on phase {
        from: 0; to: 1
        loops: Animation.Infinite
        duration: Math.max(1, shape.period)
        running: shape.animated && shape.period > 0
    }
    readonly property real level: {
        if (!isZone || mode === "off") return 0
        const k = Math.max(0.1, (zone.brightness === undefined ? 100 : zone.brightness) / 100)
        const p = animated && period > 0 ? phase : 0.5
        switch (mode) {
        case "breathing": return k * (0.12 + 0.88 * (0.5 - 0.5 * Math.cos(2 * Math.PI * p)))
        case "flash": return k * (p < 0.18 ? 1 : 0.1)
        case "reactive": return k * (0.15 + 0.85 * Math.max(0, 1 - p * 2.5))
        default: return k
        }
    }
    readonly property color lightColor: {
        if (!isZone || !zone) return accent
        if (mode === "cycle" || mode === "neon" || mode === "wave") return Qt.hsva(phase, 0.85, 1, 1)
        return zone.color
    }
    readonly property color unlit: Tk.Theme.mix(Tk.Theme.color.bg, Tk.Theme.color.panel, 0.4)

    // ---- what each layer paints ----
    readonly property color fill: {
        if (isZone) return Tk.Theme.mix(unlit, lightColor, level)
        if (!isButton) return toneFill
        if (element.overlay) return Tk.Theme.alpha(accent, selected ? 0.24 : hot ? 0.14 : 0)
        return Tk.Theme.mix(toneFill, accent, selected ? 0.24 : hot ? 0.16 : 0)
    }
    readonly property color outline: {
        if (!element.stroke) return "transparent"
        if (isZone) return zoneSelected || hot ? accent : Tk.Theme.mix(restStroke, lightColor, level * 0.8)
        if (!isButton) return restStroke
        if (selected) return accent
        if (hot) return Tk.Theme.alpha(accent, 0.8)
        if (changed) return Tk.Theme.alpha(Tk.Theme.color.warning, 0.7)
        if (element.overlay) return "transparent"
        return restStroke
    }
    readonly property color glowColor: isZone ? lightColor : accent
    property real breathe: 0
    SequentialAnimation on breathe {
        running: (shape.selected || shape.zoneSelected) && Tk.Theme.motion.slow > 0
        loops: Animation.Infinite
        NumberAnimation { from: 0; to: 1; duration: Tk.Theme.motion.slow * 6; easing.type: Easing.InOutSine }
        NumberAnimation { from: 1; to: 0; duration: Tk.Theme.motion.slow * 6; easing.type: Easing.InOutSine }
    }
    readonly property real glow: {
        if (isZone) return Math.max(level * 0.9, zoneSelected ? 0.35 + 0.25 * breathe : hot ? 0.4 : 0)
        if (selected) return 0.55 + 0.45 * breathe
        return hot ? 0.6 : 0
    }

    LinearGradient {
        id: bodyGradient
        x1: shape.b[0]; y1: shape.b[1]
        x2: shape.b[0] + shape.b[2] * 0.25; y2: shape.b[1] + shape.b[3]
        GradientStop { position: 0.0; color: Tk.Theme.mix(shape.toneFill, Tk.Theme.color.text, 0.07) }
        GradientStop { position: 0.55; color: shape.toneFill }
        GradientStop { position: 1.0; color: Tk.Theme.mix(shape.toneFill, Tk.Theme.color.bg, 0.55) }
    }
    LinearGradient {
        id: waveGradient
        x1: shape.b[0]; y1: shape.b[1]
        x2: shape.b[0] + shape.b[2]; y2: shape.b[1] + shape.b[3]
        GradientStop { position: 0.0; color: Tk.Theme.mix(shape.unlit, Qt.hsva(shape.phase, 0.85, 1, 1), shape.level) }
        GradientStop { position: 0.5; color: Tk.Theme.mix(shape.unlit, Qt.hsva((shape.phase + 0.33) % 1, 0.85, 1, 1), shape.level) }
        GradientStop { position: 1.0; color: Tk.Theme.mix(shape.unlit, Qt.hsva((shape.phase + 0.66) % 1, 0.85, 1, 1), shape.level) }
    }

    ShapePath {                          // outer glow
        fillColor: "transparent"
        strokeColor: Tk.Theme.alpha(shape.glowColor, 0.16 * shape.glow)
        strokeWidth: shape.glow > 0 ? Tk.Theme.space.xl * 1.25 * shape.px : -1
        joinStyle: ShapePath.RoundJoin
        PathSvg { path: shape.element.d }
    }
    ShapePath {                          // inner glow
        fillColor: "transparent"
        strokeColor: Tk.Theme.alpha(shape.glowColor, 0.34 * shape.glow)
        strokeWidth: shape.glow > 0 ? Tk.Theme.space.md * 0.85 * shape.px : -1
        joinStyle: ShapePath.RoundJoin
        PathSvg { path: shape.element.d }
    }
    ShapePath {                          // the part itself
        fillColor: shape.fill
        fillGradient: shape.isZone && shape.mode === "wave" && shape.level > 0 ? waveGradient
                    : shape.element.tone === "body" && !shape.isZone ? bodyGradient : null
        strokeColor: shape.outline
        strokeWidth: (shape.selected || shape.zoneSelected ? Tk.Theme.size.focusRing
                      : shape.hot ? Tk.Theme.size.border * 1.5 : Tk.Theme.size.border * 1.1) * shape.px
        joinStyle: ShapePath.RoundJoin
        PathSvg { path: shape.element.d }
    }
    ShapePath {                          // a binding just changed: one expanding ring
        fillColor: "transparent"
        strokeColor: Tk.Theme.alpha(shape.accent, 0.85 * (1 - shape.pulse))
        strokeWidth: pulseAnim.running ? (Tk.Theme.size.focusRing + Tk.Theme.space.xxl * shape.pulse) * shape.px : -1
        joinStyle: ShapePath.RoundJoin
        PathSvg { path: shape.element.d }
    }
    property real pulse: 0
    NumberAnimation {
        id: pulseAnim
        target: shape
        property: "pulse"
        from: 0; to: 1
        duration: Math.max(1, Tk.Theme.motion.slow * 3)
        easing.type: Easing.OutCubic
    }

    // Staged but not applied: a small marker on the part's corner.
    Rectangle {
        objectName: "changedMarker"
        visible: shape.changed && shape.isButton
        width: Tk.Theme.space.md * shape.px
        height: width
        radius: width / 2
        x: shape.b[0] + shape.b[2] - width * 0.35
        y: shape.b[1] - width * 0.65
        color: Tk.Theme.color.warning
        border.width: Tk.Theme.size.border * 1.5 * shape.px
        border.color: Tk.Theme.color.canvas
    }
}
