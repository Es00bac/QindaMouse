// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Templates as T
import QindaTK as Tk

// The parameters of the selected button's action. Every edit is staged
// immediately through backend.buttonEditor (one undo step each).
Tk.Flex {
    id: params
    property var host: null
    property var action: ({ "kind": "" })
    readonly property var editor: backend.buttonEditor
    readonly property var options: backend.options
    readonly property var spec: backend.deviceSpec
    readonly property string kind: action.kind || ""
    readonly property var info: options.kinds[kind] || ({ "hint": "", "label": "" })
    readonly property var macroSlots: backend.macroEditor.state.slots || []
    readonly property var sniperChoices: (options.limits["dpi.dpi"] || {}).choices || []

    function valueIndex(list, value) {
        for (let i = 0; i < list.length; ++i) if (list[i].value === value) return i
        return -1
    }
    function keyIndex(usage) {
        const keys = options.keys
        for (let i = 0; i < keys.length; ++i) if (keys[i].usage === usage) return i
        return -1
    }

    direction: Tk.Flex.Column
    gap: Tk.Theme.space.md
    Component.onDestruction: editor.endCapture()

    Tk.Overline { title: params.info.label + " settings"; visible: params.kind.length > 0 }
    Tk.Caption { text: params.info.hint; visible: params.info.hint.length > 0; wrapMode: Text.Wrap }

    // ---- mouse button / scroll ----
    Tk.Segmented {
        objectName: "mouseButtonChoice"
        visible: params.kind === "mouse"
        stretch: true
        tooltip: "Mouse button"
        model: params.options.mouseButtons
        currentIndex: params.valueIndex(params.options.mouseButtons, params.action.button)
        onActivated: function(i) { params.editor.setParam("button", params.options.mouseButtons[i].value) }
    }
    Tk.Segmented {
        visible: params.kind === "scroll"
        stretch: true
        tooltip: "Scroll direction"
        model: params.options.scrollDirs
        currentIndex: params.valueIndex(params.options.scrollDirs, params.action.dir)
        onActivated: function(i) { params.editor.setParam("dir", params.options.scrollDirs[i].value) }
    }

    // ---- rapid fire ----
    Tk.PropertyRow {
        visible: params.kind === "fire"
        label: "Interval"
        Tk.NumberField {
            value: params.action.interval_ms || 0; from: 1; to: 255; suffix: " ms"
            tooltip: "Time between clicks"
            onValueModified: function(v) { params.editor.setParam("interval_ms", v) }
        }
    }
    Tk.PropertyRow {
        visible: params.kind === "fire"
        label: "Clicks"
        Tk.NumberField {
            value: params.action.count || 0; from: 0; to: 255
            tooltip: "Clicks per press"
            onValueModified: function(v) { params.editor.setParam("count", v) }
        }
    }
    Tk.Segmented {
        objectName: "fireButtonChoice"
        visible: params.kind === "fire" && params.options.limits["fire.button"] !== undefined
        stretch: true
        tooltip: "What each press repeats"
        model: params.options.fireButtons
        currentIndex: params.valueIndex(params.options.fireButtons, params.action.button || "left")
        onActivated: function(i) { params.editor.setParam("button", params.options.fireButtons[i].value) }
    }
    Tk.PropertyRow {
        visible: params.kind === "fire" && params.action.button === "key"
        label: "Key"
        Tk.ComboBox {
            objectName: "fireKeyChoice"
            model: params.options.keys
            textRole: "text"
            currentIndex: params.keyIndex(params.action.usage)
            tooltip: "Key the button repeats"
            onActivated: function(i) { params.editor.setParam("usage", params.options.keys[i].usage) }
        }
    }

    // ---- repeated press (any button or a key) ----
    Tk.Segmented {
        objectName: "repeatButtonChoice"
        visible: params.kind === "repeat"
        stretch: true
        tooltip: "What each press repeats"
        model: params.options.repeatButtons
        currentIndex: params.valueIndex(params.options.repeatButtons, params.action.button)
        onActivated: function(i) { params.editor.setParam("button", params.options.repeatButtons[i].value) }
    }
    Tk.PropertyRow {
        visible: params.kind === "repeat" && params.action.button === "key"
        label: "Key"
        Tk.ComboBox {
            objectName: "repeatKeyChoice"
            model: params.options.keys
            textRole: "text"
            currentIndex: params.keyIndex(params.action.usage)
            tooltip: "The key each press repeats"
            onActivated: function(i) { params.editor.setParam("usage", params.options.keys[i].usage) }
        }
    }
    Tk.PropertyRow {
        visible: params.kind === "repeat"
        label: "Interval"
        Tk.NumberField {
            value: params.action.interval_ms || 0; from: 1; to: 255; suffix: " ms"
            tooltip: "Time between repeats"
            onValueModified: function(v) { params.editor.setParam("interval_ms", v) }
        }
    }
    Tk.PropertyRow {
        visible: params.kind === "repeat"
        label: "Repeats"
        Tk.NumberField {
            value: params.action.count || 0; from: 0; to: 255
            tooltip: "Repeats per press"
            onValueModified: function(v) { params.editor.setParam("count", v) }
        }
    }

    // ---- keyboard key ----
    T.AbstractButton {
        id: capture
        objectName: "keyCapture"
        visible: params.kind === "key"
        readonly property bool on: params.editor.capturing
        focusPolicy: Qt.StrongFocus
        hoverEnabled: true
        implicitHeight: Tk.Theme.size.chip + Tk.Theme.space.md
        implicitWidth: Tk.Theme.size.panelMinWidth
        Accessible.role: Accessible.Button
        Accessible.name: on ? "Capturing: press a key combination" : "Capture a key combination"
        onClicked: on ? params.editor.endCapture() : params.editor.beginCapture()
        onActiveFocusChanged: if (!activeFocus) params.editor.endCapture()
        background: Rectangle {
            radius: Tk.Theme.radius.md
            color: capture.on ? Tk.Theme.alpha(Tk.Theme.color.accent, 0.14)
                 : capture.hovered ? Tk.Theme.color.controlHoverBg : Tk.Theme.color.inputBg
            border.width: capture.on || capture.activeFocus ? Tk.Theme.size.focusRing : Tk.Theme.size.border
            border.color: capture.on ? Tk.Theme.color.accent : capture.activeFocus ? Tk.Theme.color.focus : Tk.Theme.color.inputBorder
            SequentialAnimation on opacity {
                running: capture.on && Tk.Theme.motion.slow > 0
                loops: Animation.Infinite
                onStopped: capture.background.opacity = 1
                NumberAnimation { to: 0.55; duration: Tk.Theme.motion.slow * 3 }
                NumberAnimation { to: 1; duration: Tk.Theme.motion.slow * 3 }
            }
        }
        contentItem: Item {
            Tk.Flex {
                anchors.fill: parent
                anchors.leftMargin: Tk.Theme.space.md
                anchors.rightMargin: Tk.Theme.space.md
                direction: Tk.Flex.Row
                align: Tk.Flex.Center
                gap: Tk.Theme.space.sm
                Tk.Icon { name: "keyboard"; size: Tk.Theme.size.iconLg; color: capture.on ? Tk.Theme.color.accent : Tk.Theme.color.textMuted }
                Tk.Label {
                    text: capture.on ? "Press a key or a combination…" : "Click here, then press keys"
                    color: capture.on ? Tk.Theme.color.accent : Tk.Theme.color.textMuted
                    Tk.Flex.grow: 1
                    Tk.Flex.basis: 0
                }
                Tk.Badge { visible: capture.on; text: "Recording"; variant: "accent" }
            }
        }
    }
    Tk.Caption {
        visible: params.kind === "key"
        text: "Modifiers held with a key are part of the binding. Press and release a modifier alone to bind that modifier key."
        wrapMode: Text.Wrap
    }
    Tk.Flex {
        objectName: "modifierChips"
        visible: params.kind === "key" || params.kind === "chord"
        direction: Tk.Flex.Row
        wrap: Tk.Flex.Wrap
        gap: Tk.Theme.space.xs
        Repeater {
            model: params.options.modifiers
            Tk.Chip {
                required property var modelData
                objectName: "mod_" + modelData.text
                small: true
                text: modelData.text
                active: ((params.action.mods || 0) & modelData.bit) !== 0
                tooltip: "Hold " + modelData.text + " with the key"
                onClicked: params.editor.toggleMod(modelData.bit)
            }
        }
    }
    Tk.PropertyRow {
        visible: params.kind === "key"
        label: "Key"
        Tk.ComboBox {
            objectName: "keyChoice"
            model: params.options.keys
            textRole: "text"
            currentIndex: params.keyIndex(params.action.usage)
            tooltip: "Pick a key from the list"
            onActivated: function(i) { params.editor.setParam("usage", params.options.keys[i].usage) }
        }
    }

    // ---- key chord (several keys together) ----
    Tk.Flex {
        objectName: "chordModifiers"
        visible: params.kind === "chord"
        direction: Tk.Flex.Row
        wrap: Tk.Flex.Wrap
        gap: Tk.Theme.space.xs
        Repeater {
            model: params.options.chordModifiers
            Tk.Chip {
                required property var modelData
                small: true
                text: modelData.text
                active: ((params.action.mods || 0) & modelData.bit) !== 0
                tooltip: "Hold " + modelData.text + " with the keys"
                onClicked: params.editor.toggleMod(modelData.bit)
            }
        }
    }
    Repeater {
        model: params.kind === "chord" ? ["usage", "usage2", "usage3"] : []
        Tk.PropertyRow {
            id: chordRow
            required property string modelData
            required property int index
            label: "Key " + (index + 1)
            readonly property var choices: index === 0 ? params.options.keys
                : [{ "usage": 0, "text": "None" }].concat(params.options.keys)
            Tk.ComboBox {
                objectName: "chordKey" + (chordRow.index + 1)
                model: chordRow.choices
                textRole: "text"
                currentIndex: {
                    const wanted = params.action[chordRow.modelData] || 0
                    for (let i = 0; i < chordRow.choices.length; ++i)
                        if (chordRow.choices[i].usage === wanted) return i
                    return -1
                }
                tooltip: "Key pressed together with the others"
                onActivated: function(i) { params.editor.setParam(chordRow.modelData, chordRow.choices[i].usage) }
            }
        }
    }

    // ---- media key ----
    Tk.Flex {
        objectName: "mediaKeys"
        visible: params.kind === "consumer"
        direction: Tk.Flex.Row
        wrap: Tk.Flex.Wrap
        gap: Tk.Theme.space.xs
        Repeater {
            model: params.options.media
            Tk.Chip {
                required property var modelData
                small: true
                text: modelData.text
                iconName: modelData.icon
                active: params.action.usage === modelData.usage
                tooltip: modelData.text
                onClicked: params.editor.setParam("usage", modelData.usage)
            }
        }
    }

    // ---- browser key (the host performs the function) ----
    Tk.Flex {
        objectName: "browserKeys"
        visible: params.kind === "browser"
        direction: Tk.Flex.Row
        wrap: Tk.Flex.Wrap
        gap: Tk.Theme.space.xs
        Repeater {
            model: params.options.browser
            Tk.Chip {
                required property var modelData
                small: true
                text: modelData.text
                iconName: modelData.icon
                active: params.action.op === modelData.op
                tooltip: modelData.text
                onClicked: params.editor.setParam("op", modelData.op)
            }
        }
    }

    // ---- macro ----
    Tk.PropertyRow {
        visible: (params.kind === "macro" || params.kind === "recoil")
        label: "Macro"
        Tk.ComboBox {
            objectName: "macroSlotChoice"
            model: params.macroSlots
            textRole: "text"
            currentIndex: params.action.slot !== undefined ? params.action.slot : -1
            tooltip: "Macro slot this button plays"
            onActivated: function(i) { params.editor.setParam("slot", i) }
        }
    }
    Tk.PropertyRow {
        visible: (params.kind === "macro" || params.kind === "recoil")
        label: "Play"
        Tk.Segmented {
            stretch: true
            tooltip: "How the macro plays"
            model: params.options.macroModes
            currentIndex: params.valueIndex(params.options.macroModes, params.action.mode)
            onActivated: function(i) { params.editor.setParam("mode", params.options.macroModes[i].value) }
        }
    }
    Tk.PropertyRow {
        visible: (params.kind === "macro" || params.kind === "recoil") && params.action.mode === "count"
        label: "Times"
        Tk.NumberField {
            value: params.action.count || 1; from: 1
            to: (params.options.limits[params.kind + ".count"] || {}).max || 255
            onValueModified: function(v) { params.editor.setParam("count", v) }
        }
    }
    Tk.Flex {
        visible: (params.kind === "macro" || params.kind === "recoil")
        direction: Tk.Flex.Row
        Tk.Button {
            text: "Edit macro " + ((params.action.slot || 0) + 1)
            iconName: "list-ordered"
            onClicked: {
                backend.macroEditor.selectSlot(params.action.slot || 0)
                if (params.host) params.host.showPage("macros")
            }
        }
    }

    // ---- DPI / profile buttons ----
    Tk.Segmented {
        visible: params.kind === "dpi"
        stretch: true
        tooltip: "What the button does to DPI"
        model: params.options.dpiOps
        currentIndex: params.valueIndex(params.options.dpiOps, params.action.op)
        onActivated: function(i) { params.editor.setParam("op", params.options.dpiOps[i].value) }
    }
    Tk.PropertyRow {
        visible: params.kind === "dpi" && params.action.op === "stage"
        label: "Stage"
        Tk.NumberField {
            value: (params.action.stage || 0) + 1; from: 1; to: params.spec.dpi ? params.spec.dpi.stages : 1
            onValueModified: function(v) { params.editor.setParam("stage", v - 1) }
        }
    }
    Tk.PropertyRow {
        visible: params.kind === "dpi" && (params.action.op === "shift" || params.action.op === "lock") && params.sniperChoices.length > 0
        label: params.action.op === "lock" ? "Locked DPI" : "Sniper DPI"
        hint: params.action.op === "lock" ? "The button fixes the sensor at this DPI."
            : "Held, the button switches to this DPI; released, it goes back."
        Tk.ComboBox {
            objectName: "sniperDpiChoice"
            model: params.sniperChoices.map(function(v) { return { "text": v + " DPI", "value": v } })
            textRole: "text"
            currentIndex: params.sniperChoices.indexOf(params.action.dpi)
            tooltip: "DPI while the button is held"
            onActivated: function(i) { params.editor.setParam("dpi", params.sniperChoices[i]) }
        }
    }
    Tk.PropertyRow {
        visible: params.kind === "dpi" && (params.action.op === "shift" || params.action.op === "lock") && params.sniperChoices.length === 0
        label: params.action.op === "lock" ? "Locked DPI" : "Sniper DPI"
        hint: params.action.op === "lock" ? "The button fixes the sensor at this DPI."
            : "Held, the button switches to this DPI; released, it goes back."
        Tk.NumberField {
            value: params.action.dpi || 400
            from: params.spec.dpi ? params.spec.dpi.min : 100
            to: params.spec.dpi ? params.spec.dpi.max : 60000
            stepSize: params.spec.dpi ? params.spec.dpi.step : 100
            suffix: " DPI"
            onValueModified: function(v) { params.editor.setParam("dpi", v) }
        }
    }
    Tk.PropertyRow {
        visible: params.kind === "dpi" && params.action.op === "lock"
        label: "Locked DPI"
        hint: "Pressed, the button holds this DPI; pressed again, it goes back."
        Tk.ComboBox {
            objectName: "dpiLockChoice"
            model: params.options.dpiLockValues
            textRole: "text"
            currentIndex: params.valueIndex(params.options.dpiLockValues, params.action.dpi)
            tooltip: "DPI the button locks"
            onActivated: function(i) { params.editor.setParam("dpi", params.options.dpiLockValues[i].value) }
        }
    }
    Tk.Segmented {
        visible: params.kind === "polling-step"
        stretch: true
        tooltip: "What the button does to the polling rate"
        model: params.options.pollingOps
        currentIndex: params.valueIndex(params.options.pollingOps, params.action.op)
        onActivated: function(i) { params.editor.setParam("op", params.options.pollingOps[i].value) }
    }
    Tk.Segmented {
        visible: params.kind === "lighting-toggle" && (params.options.lightToggles || []).length > 1
        stretch: true
        tooltip: "Which lights the button switches"
        model: params.options.lightToggles || []
        currentIndex: params.valueIndex(params.options.lightToggles || [], params.action.zone)
        onActivated: function(i) { params.editor.setParam("zone", params.options.lightToggles[i].value) }
    }
    Tk.Segmented {
        visible: params.kind === "profile"
        stretch: true
        tooltip: "What the button does to profiles"
        model: params.options.profileOps
        currentIndex: params.valueIndex(params.options.profileOps, params.action.op)
        onActivated: function(i) { params.editor.setParam("op", params.options.profileOps[i].value) }
    }
    Tk.PropertyRow {
        visible: params.kind === "profile" && params.action.op === "select"
        label: "Profile"
        Tk.NumberField {
            value: (params.action.profile || 0) + 1; from: 1; to: Math.max(1, params.spec.profiles || 1)
            onValueModified: function(v) { params.editor.setParam("profile", v - 1) }
        }
    }
}
