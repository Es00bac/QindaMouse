// SPDX-License-Identifier: MIT
import QtQuick
import QindaTK as Tk

// The Performance page's stored settings besides DPI and polling: lift-off
// distance, debounce, angle snapping, sleep timers, wheel modes, grouped the
// way the spec groups them. On/off is a switch, up to four choices a
// segmented control, more choices a list, a range a number field.
Tk.Flex {
    id: section
    property var tuning: null
    readonly property var groups: tuning ? tuning.settings : []

    function choiceIndex(item) {
        for (let i = 0; i < item.choices.length; ++i) if (item.choices[i].value === item.value) return i
        return -1
    }

    direction: Tk.Flex.Column
    gap: Tk.Theme.space.lg

    Repeater {
        model: section.groups
        Tk.Flex {
            id: group
            required property var modelData
            direction: Tk.Flex.Column
            gap: Tk.Theme.space.sm
            Tk.Overline { title: group.modelData.group }
            Repeater {
                model: group.modelData.items
                Tk.PropertyRow {
                    id: row
                    required property var modelData
                    objectName: "setting_" + modelData.id
                    label: modelData.label
                    hint: [modelData.hint, modelData.known ? "" : "The mouse did not report this; its default is shown."]
                          .filter(function(t) { return t.length > 0 }).join(" ")
                    Tk.Flex {
                        direction: Tk.Flex.Row
                        align: Tk.Flex.Center
                        gap: Tk.Theme.space.sm
                        Tk.Switch {
                            visible: row.modelData.type === "bool"
                            checked: row.modelData.value === true
                            tooltip: row.modelData.label
                            onToggled: section.tuning.setSetting(row.modelData.id, checked)
                        }
                        Tk.Segmented {
                            visible: row.modelData.type === "choice" && row.modelData.choices.length <= 4
                            stretch: true
                            Tk.Flex.grow: 1
                            tooltip: row.modelData.label
                            model: row.modelData.choices
                            currentIndex: section.choiceIndex(row.modelData)
                            onActivated: function(i) { section.tuning.setSetting(row.modelData.id, row.modelData.choices[i].value) }
                        }
                        Tk.ComboBox {
                            visible: row.modelData.type === "choice" && row.modelData.choices.length > 4
                            Tk.Flex.grow: 1
                            model: row.modelData.choices
                            textRole: "text"
                            currentIndex: section.choiceIndex(row.modelData)
                            tooltip: row.modelData.label
                            onActivated: function(i) { section.tuning.setSetting(row.modelData.id, row.modelData.choices[i].value) }
                        }
                        Tk.NumberField {
                            visible: row.modelData.type === "range"
                            Tk.Flex.grow: 1
                            value: row.modelData.type === "range" ? row.modelData.value : 0
                            from: row.modelData.min; to: row.modelData.max; stepSize: row.modelData.step
                            scrub: false
                            suffix: row.modelData.unit ? " " + row.modelData.unit : ""
                            tooltip: row.modelData.label
                            onValueModified: function(v) { section.tuning.setSetting(row.modelData.id, v) }
                        }
                        Tk.TextField {
                            visible: row.modelData.type === "text"
                            Tk.Flex.grow: 1
                            objectName: "setting_" + row.modelData.id + "_text"
                            text: row.modelData.type === "text" ? row.modelData.value : ""
                            maximumLength: row.modelData.max || 0
                            placeholderText: row.modelData.max
                                                 ? "Up to " + row.modelData.max + " characters"
                                                 : ""
                            tooltip: row.modelData.label
                            onEditingFinished: section.tuning.setSetting(row.modelData.id, text)
                        }
                        Tk.Badge { visible: row.modelData.changed === true; text: "Staged"; variant: "warning" }
                    }
                }
            }
        }
    }
}
