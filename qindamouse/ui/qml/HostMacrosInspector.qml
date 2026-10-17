// SPDX-License-Identifier: MIT
import QtQuick
import QindaTK as Tk

Item {
    id: page
    property var host: null
    readonly property var editor: backend.softwareEditor
    readonly property var state: editor.macroState
    readonly property var options: backend.options.host || ({})
    property int selectedRow: -1
    property int addKind: 0
    readonly property var kinds: [{text: "Key", value: "key"}, {text: "Mouse", value: "mouse"},
        {text: "Media", value: "consumer"}, {text: "Pause", value: "delay"}, {text: "Macro", value: "macro"}]
    readonly property string kindValue: kinds[addKind].value
    readonly property var targets: kindValue === "key" ? options.keys || []
        : kindValue === "mouse" ? backend.options.mouseCodes.map(function(m) { return {text: m.text, usage: m.code} })
        : kindValue === "consumer" ? options.media || []
        : kindValue === "macro" ? editor.library.filter(function(m) { return m.id !== page.state.id }).map(function(m) { return {text: m.text, usage: m.id} }) : []
    readonly property int selectedMacro: state.id
    onSelectedMacroChanged: selectedRow = -1
    function chooseEvent(row) {
        const event = editor.eventAt(row)
        selectedRow = row
        for (let i = 0; i < kinds.length; ++i) if (kinds[i].value === event.kind) addKind = i
        eventAction.currentIndex = event.down ? 1 : 2
        pause.value = event.delay
        Qt.callLater(function() {
            for (let i = 0; i < page.targets.length; ++i) if (page.targets[i].usage === event.code) target.currentIndex = i
        })
    }
    Tk.Scroll {
        anchors.fill: parent
        contentRightInset: Tk.Theme.size.scrollbar
        accessibleName: "Host macro library"
        Tk.Flex {
            direction: Tk.Flex.Column
            gap: Tk.Theme.space.md
            padding: Tk.Theme.space.lg
            Tk.Heading { level: 3; text: "Host macro library" }
            Tk.Caption { text: "Stored on this computer. Plays while the input service runs; events are not limited by onboard memory."; wrapMode: Text.Wrap }
            Tk.Flex {
                direction: Tk.Flex.Row
                gap: Tk.Theme.space.sm
                Tk.ComboBox {
                    objectName: "hostLibrarySelection"
                    model: page.editor.library
                    textRole: "text"
                    currentIndex: {
                        for (let i = 0; i < model.length; ++i) if (model[i].id === page.state.id) return i
                        return -1
                    }
                    Tk.Flex.grow: 1
                    onActivated: function(i) { page.editor.selectMacro(model[i].id) }
                }
                Tk.Button { objectName: "newHostMacro"; text: "New"; iconName: "plus"; onClicked: page.editor.newMacro() }
            }
            Tk.EmptyState { visible: !page.state.exists; iconName: "list-ordered"; title: "No host macros"; text: "Create a macro, add events, then assign it to a button." }
            Tk.Flex {
                visible: page.state.exists === true
                direction: Tk.Flex.Column
                gap: Tk.Theme.space.md
                Tk.PropertyRow {
                    label: "Name"
                    Tk.TextField { objectName: "hostMacroName"; text: page.state.name || ""; onEditingFinished: page.editor.setMacroName(text) }
                }
                Tk.Flex {
                    direction: Tk.Flex.Row
                    gap: Tk.Theme.space.sm
                    Tk.Caption { text: (page.state.count || 0) + " events · " + (page.state.totalMs || 0) + " ms"; Tk.Flex.grow: 1 }
                    Tk.Badge { visible: page.state.changed === true; text: "Staged"; variant: "warning" }
                }
                Tk.Caption {
                    text: (page.state.usedBy || []).length ? "Used by " + page.state.usedBy.join(", ") : "Assign this macro under Buttons → Run by QindaMouse."
                    wrapMode: Text.Wrap
                }
                Tk.Flex {
                    objectName: "hostMacroEvents"
                    direction: Tk.Flex.Column
                    Repeater {
                        model: page.editor.eventsModel
                        MacroEventRow {
                            objectName: "hostMacroEvent_" + index
                            editor: page.editor
                            selected: index === page.selectedRow
                            count: page.state.count || 0
                            onPicked: page.chooseEvent(index)
                        }
                    }
                }
                Tk.Box {
                    color: Tk.Theme.color.panelAlt
                    padding: Tk.Theme.space.md
                    radius: Tk.Theme.radius.md
                    Tk.Flex {
                        direction: Tk.Flex.Column
                        gap: Tk.Theme.space.sm
                        Tk.Overline { title: page.selectedRow >= 0 ? "Edit event " + (page.selectedRow + 1) : "Add event" }
                        Tk.ComboBox {
                            objectName: "hostEventKind"
                            model: page.kinds
                            textRole: "text"
                            currentIndex: page.addKind
                            onActivated: function(i) { page.addKind = i }
                        }
                        Tk.ComboBox { id: target; objectName: "hostEventTarget"; visible: page.kindValue !== "delay"; model: page.targets; textRole: "text" }
                        Tk.Segmented {
                            id: eventAction
                            objectName: "hostEventAction"
                            visible: page.kindValue !== "delay" && page.kindValue !== "macro"
                            model: [{text: "Tap", value: "tap"}, {text: "Press", value: "press"}, {text: "Release", value: "release"}]
                            stretch: true
                            onActivated: function(i) { currentIndex = i }
                        }
                        Tk.PropertyRow {
                            visible: page.kindValue !== "delay" && page.kindValue !== "macro" && eventAction.currentIndex === 0
                            label: "Held"
                            Tk.NumberField { id: hold; value: 30; from: 0; to: page.state.maxDelay || 3600000; suffix: " ms"; onValueModified: function(v) { value = v } }
                        }
                        Tk.PropertyRow {
                            label: page.kindValue === "delay" ? "Pause" : "Then"
                            Tk.NumberField { id: pause; objectName: "hostEventDelay"; value: 50; from: 0; to: page.state.maxDelay || 3600000; suffix: " ms"; onValueModified: function(v) { value = v } }
                        }
                        Tk.Flex {
                            direction: Tk.Flex.Row
                            gap: Tk.Theme.space.sm
                            Tk.Button {
                                objectName: "addHostEvent"
                                text: page.selectedRow >= 0 ? "Insert after" : "Add"
                                iconName: "plus"
                                enabled: page.kindValue === "delay" || target.currentIndex >= 0
                                onClicked: page.editor.addEvent(page.kindValue, page.kindValue === "delay" ? 0 : page.targets[target.currentIndex].usage,
                                    eventAction.model[eventAction.currentIndex].value, hold.value, pause.value, page.selectedRow >= 0 ? page.selectedRow + 1 : -1)
                            }
                            Tk.Button {
                                objectName: "replaceHostEvent"
                                visible: page.selectedRow >= 0
                                text: "Update event"
                                enabled: (page.kindValue === "delay" || target.currentIndex >= 0) && eventAction.currentIndex !== 0
                                onClicked: page.editor.replaceEvent(page.selectedRow, page.kindValue,
                                    page.kindValue === "delay" ? 0 : page.targets[target.currentIndex].usage, eventAction.currentIndex !== 2, pause.value)
                            }
                        }
                    }
                }
                Tk.Flex {
                    direction: Tk.Flex.Row
                    gap: Tk.Theme.space.sm
                    Tk.Button { text: "Clear events"; iconName: "eraser"; enabled: page.state.count > 0; onClicked: { page.selectedRow = -1; page.editor.clearMacro() } }
                    Tk.Button { objectName: "deleteHostMacro"; text: "Delete macro"; iconName: "trash-2"; enabled: (page.state.usedBy || []).length === 0; onClicked: page.editor.deleteMacro() }
                }
            }
        }
    }
}
