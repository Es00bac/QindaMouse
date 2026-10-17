// SPDX-License-Identifier: MIT
import QtQuick
import QindaTK as Tk

// Lighting page: per zone the effect, colour, brightness and speed. Drags
// (the colour field, the sliders) preview live on the stage through
// host.zonePreview and are staged once, on release.
Item {
    id: page
    property var host: null
    readonly property var tuning: backend.tuningEditor
    readonly property var zones: tuning.lighting.zones || []
    readonly property var zone: {
        const wanted = host ? host.currentZone : ""
        for (let i = 0; i < zones.length; ++i) if (zones[i].id === wanted) return zones[i]
        return zones.length > 0 ? zones[0] : null
    }
    readonly property bool hueCycling: zone !== null && ["cycle", "wave", "neon"].indexOf(zone.mode) >= 0
                                       && zone.maxColors <= 1
    readonly property var quickPicks: ["#ff1f3d", "#ff7a00", "#ffd400", "#3dff6e", "#00e5ff",
                                       "#2f6bff", "#8f3dff", "#ff2fd0", "#ffffff"]   // user data, not chrome

    function preview(fields) { if (host && zone) host.zonePreview = Object.assign({ "id": zone.id }, fields) }
    function endPreview() { if (host) host.zonePreview = null }
    function modeIndex() {
        if (!zone) return -1
        for (let i = 0; i < zone.modes.length; ++i) if (zone.modes[i].value === zone.mode) return i
        return -1
    }
    Component.onDestruction: endPreview()

    Tk.Scroll {
        anchors.fill: parent
        contentRightInset: Tk.Theme.size.scrollbar
        accessibleName: "Lighting"
        Tk.Flex {
            direction: Tk.Flex.Column
            gap: Tk.Theme.space.lg
            padding: Tk.Theme.space.lg

            Tk.Flex {
                direction: Tk.Flex.Row
                align: Tk.Flex.Center
                Tk.Overline { title: "Lighting"; Tk.Flex.grow: 1 }
                Tk.Badge { visible: page.zone !== null && page.zone.changed === true; text: "Staged"; variant: "warning" }
            }
            Tk.Segmented {
                objectName: "zoneSwitcher"
                visible: page.zones.length > 1
                stretch: true
                tooltip: "Lighting zone"
                model: page.zones.map(function(z) { return { "text": z.label, "value": z.id } })
                currentIndex: page.zones.indexOf(page.zone)
                onActivated: function(i) { if (page.host) page.host.currentZone = page.zones[i].id }
            }

            // ---- the zone at a glance ----
            Tk.Card {
                visible: page.zone !== null
                Tk.Flex {
                    direction: Tk.Flex.Row
                    align: Tk.Flex.Center
                    gap: Tk.Theme.space.md
                    Rectangle {
                        implicitWidth: Tk.Theme.size.action
                        implicitHeight: implicitWidth
                        radius: width / 2
                        Tk.Flex.shrink: 0
                        color: !page.zone || page.zone.mode === "off" ? Tk.Theme.color.panelAlt : page.zone.color
                        border.width: Tk.Theme.size.border
                        border.color: Tk.Theme.color.borderStrong
                        Rectangle {
                            anchors.centerIn: parent
                            width: parent.width + Tk.Theme.space.md; height: width; radius: width / 2
                            color: "transparent"
                            border.width: Tk.Theme.space.xs
                            border.color: Tk.Theme.alpha(parent.color, 0.35)
                            visible: page.zone !== null && page.zone.mode !== "off"
                        }
                    }
                    Tk.Flex {
                        direction: Tk.Flex.Column
                        Tk.Flex.grow: 1
                        Tk.Flex.basis: 0
                        Tk.Heading { level: 3; text: page.zone ? page.zone.label : "" }
                        Tk.Caption {
                            text: page.zone ? (backend.options.modeLabels[page.zone.mode] || page.zone.mode)
                                  + (page.zone.mode !== "off" && !page.hueCycling && page.zone.hasColor ? " · " + page.zone.color : "")
                                  + (page.zone.mode !== "off" && page.zone.hasBrightness ? " · " + page.zone.brightness + "%" : "") : ""
                        }
                    }
                }
            }

            // ---- effect ----
            Tk.Overline { title: "Effect"; visible: page.zone !== null }
            Tk.Flex {
                objectName: "lightingModes"
                visible: page.zone !== null
                direction: Tk.Flex.Row
                wrap: Tk.Flex.Wrap
                gap: Tk.Theme.space.xs
                Repeater {
                    model: page.zone ? page.zone.modes : []
                    Tk.Chip {
                        required property var modelData
                        objectName: "mode_" + modelData.value
                        small: true
                        text: modelData.text
                        iconName: modelData.iconName
                        active: page.zone.mode === modelData.value
                        tooltip: modelData.text
                        onClicked: page.tuning.setZoneMode(page.zone.id, modelData.value)
                    }
                }
            }

            // ---- colour ----
            Tk.Flex {
                visible: page.zone !== null && page.zone.hasColor && page.zone.mode !== "off" && !page.hueCycling
                direction: Tk.Flex.Column
                gap: Tk.Theme.space.md
                Tk.Overline { title: "Colour" }
                Tk.ColorPicker {
                    objectName: "zoneColorPicker"
                    color: page.zone ? page.zone.color : "black"
                    alphaEnabled: false
                    tooltip: "Lighting colour"
                    onPreviewRequested: function(c) { page.preview({ "color": c.toString() }) }
                    onEditFinished: function(c) { page.tuning.setZoneColor(page.zone.id, c); page.endPreview() }
                    onEditCanceled: page.endPreview()
                }
                Tk.ColorSwatches {
                    objectName: "zoneQuickPicks"
                    colors: page.quickPicks
                    current: page.zone ? page.zone.color : "transparent"
                    columns: 9
                    customButton: false
                    onSelected: function(c) { page.tuning.setZoneColor(page.zone.id, c) }
                }
                Tk.PropertyRow {
                    label: "Hex"
                    Tk.ColorField {
                        color: page.zone ? page.zone.color : "black"
                        tooltip: "Colour as hex"
                        onColorEdited: function(c) { page.tuning.setZoneColor(page.zone.id, c) }
                    }
                }
            }
            Tk.PropertyRow {
                objectName: "zoneExtraColors"
                visible: page.zone !== null && page.zone.maxColors > 1 && page.zone.animated && !page.hueCycling
                label: "More colours"
                hint: "Effects that blend or alternate use these after the main colour."
                Tk.Flex {
                    direction: Tk.Flex.Row
                    gap: Tk.Theme.space.xs
                    Repeater {
                        model: page.zone ? page.zone.maxColors - 1 : 0
                        Tk.ColorButton {
                            required property int index
                            color: page.zone && index < page.zone.colors.length ? page.zone.colors[index] : (page.zone ? page.zone.color : "black")
                            colors: page.quickPicks
                            columns: 9
                            tooltip: "Colour " + (index + 2)
                            onColorSelected: function(c) { page.tuning.setZoneExtraColor(page.zone.id, index, c) }
                        }
                    }
                }
            }
            Tk.Notice {
                visible: page.hueCycling
                variant: "info"
                iconName: "palette"
                text: (page.zone ? backend.options.modeLabels[page.zone.mode] : "") + " runs through every colour on its own."
            }

            // ---- brightness and speed ----
            Tk.PropertyRow {
                visible: page.zone !== null && page.zone.hasBrightness && page.zone.mode !== "off"
                label: "Brightness"
                Tk.Slider {
                    objectName: "zoneBrightness"
                    from: 0; to: 100; stepSize: 1
                    showValue: true; suffix: "%"
                    tooltip: "Brightness"
                    value: page.zone ? page.zone.brightness : 0
                    onValueModified: function(v) {
                        if (pressed) page.preview({ "brightness": Math.round(v) })
                        else page.tuning.setZoneBrightness(page.zone.id, Math.round(v))
                    }
                    onPressedChanged: if (!pressed && page.zone) { page.tuning.setZoneBrightness(page.zone.id, Math.round(value)); page.endPreview() }
                }
            }
            Tk.PropertyRow {
                visible: page.zone !== null && page.zone.hasSpeed && page.zone.animated
                label: "Speed"
                hint: "Slow on the left, fast on the right."
                Tk.Slider {
                    objectName: "zoneSpeed"
                    from: 0; to: 100; stepSize: 1
                    showValue: true; suffix: "%"
                    tooltip: "Effect speed"
                    value: page.zone ? page.zone.speed : 0
                    onValueModified: function(v) {
                        if (pressed) page.preview({ "speed": Math.round(v) })
                        else page.tuning.setZoneSpeed(page.zone.id, Math.round(v))
                    }
                    onPressedChanged: if (!pressed && page.zone) { page.tuning.setZoneSpeed(page.zone.id, Math.round(value)); page.endPreview() }
                }
            }
            Tk.PropertyRow {
                visible: page.zone !== null && page.zone.directions.length > 0 && page.zone.animated
                label: "Direction"
                Tk.Segmented {
                    objectName: "zoneDirection"
                    stretch: true
                    tooltip: "Which way the effect runs"
                    model: page.zone ? page.zone.directions : []
                    currentIndex: {
                        if (!page.zone) return -1
                        for (let i = 0; i < page.zone.directions.length; ++i)
                            if (page.zone.directions[i].value === page.zone.direction) return i
                        return -1
                    }
                    onActivated: function(i) { page.tuning.setZoneDirection(page.zone.id, page.zone.directions[i].value) }
                }
            }
            Tk.Caption {
                visible: page.zone !== null
                text: "The mouse on the left previews the effect as you edit. Apply writes it."
                wrapMode: Text.Wrap
            }
            Tk.EmptyState {
                visible: page.zone === null
                iconName: "palette"
                title: "No lighting"
                text: "This mouse has no lighting zones QindaMouse can set."
            }
        }
    }
}
