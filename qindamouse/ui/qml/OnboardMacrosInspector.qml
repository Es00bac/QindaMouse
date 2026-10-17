// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Templates as T
import QindaTK as Tk

// Macros page: the slots, then the selected slot's events as a timeline
// and a list (record, add, reorder, delays, delete), its capacity against
// the firmware's limit, and which buttons play it.
Item {
    id: page
    property var host: null
    readonly property var macros: backend.macroEditor
    readonly property var st: macros.state
    readonly property var options: backend.options
    readonly property var buttons: backend.deviceSpec.buttons || []
    property int selectedRow: -1
    property int addKind: 0                 // index into kinds
    readonly property var kinds: [
        { "text": "Key", "value": "key" }, { "text": "Mouse", "value": "mouse" },
        { "text": "Media", "value": "consumer" }]
        .concat(st.scroll === true ? [{ "text": "Scroll", "value": "scroll" }] : [])
        .concat(st.moves === true ? [{ "text": "Move", "value": "move" }] : [])
        .concat([{ "text": "Pause", "value": "delay" }])
    readonly property string kindValue: kinds[Math.min(addKind, kinds.length - 1)].value
    readonly property bool steps: kindValue === "delay" || kindValue === "move" || kindValue === "scroll"
    readonly property var targets: kindValue === "key" ? options.keys
        : kindValue === "mouse" ? options.mouseCodes.map(function(m) { return { "text": m.text, "usage": m.code } })
        : kindValue === "consumer" ? options.media
        : kindValue === "scroll" ? [{ "text": "Wheel up", "usage": 1 }, { "text": "Wheel down", "usage": -1 }] : []

    Component.onDestruction: macros.stopRecording()

    Tk.Scroll {
        anchors.fill: parent
        contentRightInset: Tk.Theme.size.scrollbar
        accessibleName: "Macros"
        Tk.Flex {
            direction: Tk.Flex.Column
            gap: Tk.Theme.space.lg
            padding: Tk.Theme.space.lg

            Tk.Flex {
                direction: Tk.Flex.Row
                align: Tk.Flex.Center
                Tk.Overline { title: "Macro slots"; Tk.Flex.grow: 1 }
                Tk.Caption { text: (page.st.slots || []).filter(function(s) { return s.used }).length + " of " + (page.st.slots || []).length + " used" }
            }
            Tk.Grid {
                objectName: "macroSlots"
                columns: "repeat(4, minmax(0, 1fr))"
                gap: Tk.Theme.space.xs
                Repeater {
                    model: page.st.slots || []
                    T.AbstractButton {
                        id: slotCell
                        required property var modelData
                        readonly property bool current: modelData.slot === page.st.slot
                        objectName: "macroSlot_" + modelData.slot
                        hoverEnabled: true
                        focusPolicy: Qt.TabFocus
                        implicitHeight: Tk.Theme.size.row * 2
                        Accessible.role: Accessible.Button
                        Accessible.name: "Macro " + modelData.number + (modelData.name ? ", " + modelData.name : "") + (modelData.used ? "" : ", empty")
                        onClicked: { page.selectedRow = -1; page.macros.selectSlot(modelData.slot) }
                        background: Rectangle {
                            radius: Tk.Theme.radius.md
                            color: slotCell.current ? Tk.Theme.color.accentSubtle : slotCell.hovered ? Tk.Theme.color.controlHoverBg : Tk.Theme.color.panelAlt
                            border.width: slotCell.activeFocus ? Tk.Theme.size.focusRing : Tk.Theme.size.border
                            border.color: slotCell.activeFocus ? Tk.Theme.color.focus : slotCell.current ? Tk.Theme.color.accent : Tk.Theme.color.divider
                        }
                        contentItem: Item {
                            Tk.Flex {
                                anchors.fill: parent
                                anchors.margins: Tk.Theme.space.sm
                                direction: Tk.Flex.Column
                                Tk.Flex {
                                    direction: Tk.Flex.Row
                                    align: Tk.Flex.Center
                                    gap: Tk.Theme.space.xs
                                    Tk.Mono {
                                        text: slotCell.modelData.number
                                        color: slotCell.current ? Tk.Theme.color.accent : Tk.Theme.color.text
                                        font.weight: Font.DemiBold
                                        Tk.Flex.grow: 1
                                    }
                                    Rectangle {
                                        implicitWidth: Tk.Theme.space.sm; implicitHeight: implicitWidth; radius: width / 2
                                        color: slotCell.modelData.changed ? Tk.Theme.color.warning : Tk.Theme.color.success
                                        visible: slotCell.modelData.used || slotCell.modelData.changed
                                    }
                                }
                                Tk.Caption {
                                    text: slotCell.modelData.used ? (slotCell.modelData.name || slotCell.modelData.count + " events") : "Empty"
                                    elide: Text.ElideRight
                                }
                            }
                        }
                    }
                }
            }

            Tk.Divider {}

            // ---- the selected slot ----
            Tk.Flex {
                direction: Tk.Flex.Row
                align: Tk.Flex.Center
                gap: Tk.Theme.space.sm
                Tk.Heading { level: 3; text: "Macro " + ((page.st.slot || 0) + 1); Tk.Flex.grow: 1 }
                Tk.Badge { visible: page.st.changed === true; text: "Staged"; variant: "warning" }
            }
            Tk.Caption {
                text: (page.st.boundTo || []).length > 0 ? "Played by " + page.st.boundTo.join(", ")
                      : "No button plays this macro yet; assign one below."
                wrapMode: Text.Wrap
            }
            Tk.PropertyRow {
                visible: (page.st.nameLength || 0) > 0
                label: "Name"
                Tk.TextField {
                    objectName: "macroName"
                    text: page.st.name || ""
                    maximumLength: page.st.nameLength || 0
                    placeholderText: "Up to " + page.st.nameLength + " characters"
                    tooltip: "Name stored on the mouse"
                    onEditingFinished: page.macros.setName(text)
                }
            }
            Tk.Flex {
                direction: Tk.Flex.Row
                align: Tk.Flex.Center
                gap: Tk.Theme.space.sm
                Tk.ProgressBar {
                    objectName: "macroCapacity"
                    from: 0; to: Math.max(1, page.st.capacity || 1); value: page.st.count || 0
                    tooltip: "Events used of the slot's capacity"
                    Tk.Flex.grow: 1
                    Tk.Flex.basis: 0
                }
                Tk.Caption {
                    text: (page.st.count || 0) + " / " + (page.st.capacity || 0) + " events · " + (page.st.totalMs || 0) + " ms"
                    color: (page.st.count || 0) >= (page.st.capacity || 1) ? Tk.Theme.color.warning : Tk.Theme.color.textMuted
                    Tk.Flex.shrink: 0
                }
            }
            Tk.Flex {
                direction: Tk.Flex.Row
                align: Tk.Flex.Center
                gap: Tk.Theme.space.sm
                Tk.Button {
                    objectName: "recordButton"
                    text: page.macros.recording ? "Stop recording" : "Record"
                    iconName: page.macros.recording ? "square" : "circle-dot"
                    variant: page.macros.recording ? "danger" : "accent"
                    tooltip: "Record key presses and releases with their timing"
                    onClicked: page.macros.toggleRecording()
                }
                Tk.Button {
                    text: "Clear"
                    iconName: "eraser"
                    variant: "ghost"
                    enabled: (page.st.count || 0) > 0 && !page.macros.recording
                    onClicked: { page.selectedRow = -1; page.macros.clear() }
                }
            }
            Tk.Notice {
                visible: page.macros.recording
                variant: "info"
                iconName: "keyboard"
                title: "Recording"
                text: "Press keys now; their timing is kept. Shortcuts are paused until you stop."
            }
            MacroTimeline {
                objectName: "macroTimeline"
                visible: (page.st.count || 0) > 0
                model: page.macros.eventsModel
                totalMs: page.st.totalMs || 0
                selectedRow: page.selectedRow
                onPicked: function(row) { page.selectedRow = row }
            }
            Tk.Flex {
                objectName: "macroEvents"
                direction: Tk.Flex.Column
                Repeater {
                    model: page.macros.eventsModel
                    MacroEventRow {
                        selected: index === page.selectedRow
                        delays: page.st.delays === true
                        count: page.st.count || 0
                        onPicked: page.selectedRow = index
                    }
                }
            }
            Tk.EmptyState {
                visible: (page.st.count || 0) === 0 && !page.macros.recording
                iconName: "list-ordered"
                title: "Empty macro"
                text: "Record keys, or add presses, clicks and pauses below."
            }

            // ---- add an event ----
            Tk.Box {
                color: Tk.Theme.color.panelAlt
                borderWidth: Tk.Theme.size.border
                borderColor: Tk.Theme.color.divider
                radius: Tk.Theme.radius.md
                padding: Tk.Theme.space.md
                Tk.Flex {
                    direction: Tk.Flex.Column
                    gap: Tk.Theme.space.sm
                    Tk.Overline { title: "Add event" + (page.selectedRow >= 0 ? " after #" + (page.selectedRow + 1) : "") }
                    Tk.Segmented {
                        stretch: true
                        tooltip: "Event type"
                        model: page.kinds
                        currentIndex: page.addKind
                        onActivated: function(i) { page.addKind = i }
                    }
                    Tk.Flex {
                        direction: Tk.Flex.Row
                        align: Tk.Flex.Center
                        gap: Tk.Theme.space.sm
                        visible: page.kindValue === "move"
                        Tk.NumberField {
                            id: moveX
                            objectName: "moveX"
                            value: 10; from: -127; to: 127; label: "X"; scrub: false
                            tooltip: "Pointer move to the right (negative: left)"
                            onValueModified: function(v) { value = v }
                        }
                        Tk.NumberField {
                            id: moveY
                            objectName: "moveY"
                            value: 0; from: -127; to: 127; label: "Y"; scrub: false
                            tooltip: "Pointer move down (negative: up)"
                            onValueModified: function(v) { value = v }
                        }
                    }
                    Tk.ComboBox {
                        id: target
                        objectName: "addTarget"
                        visible: page.kindValue !== "delay" && page.kindValue !== "move"
                        model: page.targets
                        textRole: "text"
                        tooltip: "Key, button or media key"
                    }
                    Tk.Segmented {
                        id: addAction
                        visible: !page.steps
                        stretch: true
                        tooltip: "Press and release, or one of them"
                        model: [{ "text": "Tap", "value": "tap" }, { "text": "Press", "value": "press" }, { "text": "Release", "value": "release" }]
                        onActivated: function(i) { currentIndex = i }
                    }
                    Tk.Flex {
                        direction: Tk.Flex.Row
                        align: Tk.Flex.Center
                        gap: Tk.Theme.space.sm
                        Tk.NumberField {
                            id: hold
                            visible: !page.steps && addAction.currentIndex === 0 && page.st.delays === true
                            value: 30; from: 0; to: 65535; label: "Held"; suffix: " ms"; scrub: false
                            onValueModified: function(v) { value = v }
                        }
                        Tk.NumberField {
                            id: pause
                            visible: page.st.delays === true
                            value: page.kindValue === "delay" ? 100 : 50; from: 0; to: 65535
                            label: page.kindValue === "delay" ? "Pause" : "Then"; suffix: " ms"; scrub: false
                            onValueModified: function(v) { value = v }
                        }
                        Tk.Spacer {}
                        Tk.Button {
                            objectName: "addEvent"
                            text: "Add"
                            iconName: "plus"
                            variant: "accent"
                            enabled: !page.macros.recording && (page.kindValue === "delay" || page.kindValue === "move" || target.currentIndex >= 0)
                            onClicked: {
                                const at = page.selectedRow >= 0 ? page.selectedRow + 1 : -1
                                if (page.kindValue === "move") {
                                    page.macros.addMove(moveX.value, moveY.value, pause.value, at)
                                    return
                                }
                                const code = page.kindValue === "delay" ? 0 : page.targets[target.currentIndex].usage
                                page.macros.addEvent(page.kindValue, code, addAction.model[addAction.currentIndex].value,
                                                     hold.value, pause.value, at)
                            }
                        }
                    }
                }
            }

            // ---- which button plays it ----
            Tk.Flex {
                direction: Tk.Flex.Row
                align: Tk.Flex.Center
                gap: Tk.Theme.space.sm
                visible: (backend.deviceSpec.actions || []).indexOf("macro") >= 0
                Tk.Caption { text: "Play on"; Tk.Flex.shrink: 0 }
                Tk.ComboBox {
                    id: assignButton
                    objectName: "assignButton"
                    model: page.buttons
                    textRole: "label"
                    tooltip: "Button that plays this macro"
                    Tk.Flex.grow: 1
                    Tk.Flex.basis: 0
                }
                Tk.Button {
                    text: "Assign"
                    iconName: "link"
                    enabled: assignButton.currentIndex >= 0
                    tooltip: "Bind the button to this macro (played once per press)"
                    onClicked: backend.buttonEditor.assignMacro(page.buttons[assignButton.currentIndex].id, page.st.slot, "once")
                }
            }
        }
    }
}
