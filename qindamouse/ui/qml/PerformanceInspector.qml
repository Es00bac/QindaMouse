// SPDX-License-Identifier: MIT
import QtQuick
import QindaTK as Tk

// Performance page: DPI stages (a visual ladder plus exact values, per-axis
// and stage colours where the mouse has them), the polling rate, and the
// mouse's other stored settings (SettingsSection).
Item {
    id: page
    property var host: null
    readonly property var tuning: backend.tuningEditor
    readonly property var dpi: tuning.dpi
    readonly property var polling: tuning.polling
    readonly property var stageColors: ["#ef4444", "#f97316", "#eab308", "#22c55e", "#06b6d4",
                                        "#3b82f6", "#8b5cf6", "#ec4899", "#ffffff"]   // user data, not chrome

    Tk.Scroll {
        anchors.fill: parent
        contentRightInset: Tk.Theme.size.scrollbar
        accessibleName: "Performance"
        Tk.Flex {
            direction: Tk.Flex.Column
            gap: Tk.Theme.space.lg
            padding: Tk.Theme.space.lg

            // ---- DPI ----
            Tk.Flex {
                visible: page.dpi.supported === true
                direction: Tk.Flex.Row
                align: Tk.Flex.Center
                gap: Tk.Theme.space.sm
                Tk.Overline { title: "DPI stages"; Tk.Flex.grow: 1 }
                Tk.Badge { visible: page.dpi.changed === true; text: "Staged"; variant: "warning" }
                Tk.Caption { text: "Stages" }
                Tk.NumberField {
                    objectName: "dpiStageCount"
                    value: page.dpi.enabledCount || 1
                    from: 1; to: page.dpi.maxStages || 1
                    scrub: false
                    implicitWidth: Tk.Theme.size.fieldWidth * 0.6
                    tooltip: "How many stages the DPI button steps through"
                    onValueModified: function(v) { page.tuning.setDpiCount(v) }
                }
            }
            Tk.Box {
                visible: page.dpi.supported === true
                color: Tk.Theme.color.panelAlt
                borderWidth: Tk.Theme.size.border
                borderColor: Tk.Theme.color.divider
                radius: Tk.Theme.radius.lg
                padding: Tk.Theme.space.md
                DpiLadder {
                    objectName: "dpiLadder"
                    dpi: page.dpi
                    onActivated: function(i) { page.tuning.setDpiActive(i) }
                    onCommitted: function(i, v) { page.tuning.setDpiValue(i, v) }
                }
            }
            Tk.Caption {
                visible: page.dpi.supported === true
                text: "Click a bar to make its stage active, drag it to change it. The DPI button steps through the enabled stages; "
                      + page.dpi.min + "–" + page.dpi.max + " DPI in steps of " + page.dpi.step + "."
                wrapMode: Text.Wrap
            }
            Repeater {
                model: page.dpi.supported ? page.dpi.stages : []
                Tk.Flex {
                    id: row
                    required property var modelData
                    required property int index
                    objectName: "dpiStage_" + index
                    direction: Tk.Flex.Row
                    align: Tk.Flex.Center
                    gap: Tk.Theme.space.sm
                    opacity: modelData.enabled ? 1 : Tk.Theme.opacity.muted
                    Tk.IconButton {
                        iconName: row.modelData.active ? "circle-dot" : "circle"
                        iconColor: row.modelData.active ? Tk.Theme.color.accent : Tk.Theme.color.textMuted
                        tooltip: row.modelData.active ? "Stage " + (row.index + 1) + " is active" : "Make stage " + (row.index + 1) + " active"
                        onClicked: page.tuning.setDpiActive(row.index)
                    }
                    Tk.Caption { text: "Stage " + (row.index + 1); Tk.Flex.shrink: 0; Tk.Flex.basis: Tk.Theme.size.labelWidth * 0.55 }
                    Tk.NumberField {
                        objectName: "dpiValue"
                        value: row.modelData.x
                        from: page.dpi.min; to: page.dpi.max; stepSize: page.dpi.step
                        scrub: false
                        label: page.dpi.perAxis ? "X" : ""
                        suffix: page.dpi.perAxis ? "" : " DPI"
                        tooltip: "DPI of stage " + (row.index + 1)
                        Tk.Flex.grow: 1
                        Tk.Flex.basis: 0
                        onValueModified: function(v) { page.tuning.setDpiValue(row.index, v) }
                    }
                    Tk.IconButton {
                        visible: page.dpi.perAxis === true
                        iconName: row.modelData.linked ? "link" : "unlink"
                        checkable: true
                        checked: row.modelData.linked
                        tooltip: row.modelData.linked ? "X and Y share one DPI; click to set Y separately" : "Use one DPI for X and Y"
                        onClicked: page.tuning.setDpiLinked(row.index, !row.modelData.linked)
                    }
                    Tk.NumberField {
                        visible: page.dpi.perAxis === true && !row.modelData.linked
                        value: row.modelData.y
                        from: page.dpi.min; to: page.dpi.max; stepSize: page.dpi.step
                        scrub: false
                        label: "Y"
                        tooltip: "Vertical DPI of stage " + (row.index + 1)
                        Tk.Flex.grow: 1
                        Tk.Flex.basis: 0
                        onValueModified: function(v) { page.tuning.setDpiY(row.index, v) }
                    }
                    Tk.ColorButton {
                        visible: page.dpi.stageColors === true
                        color: row.modelData.color.length > 0 ? row.modelData.color : Tk.Theme.color.accent
                        colors: page.stageColors
                        columns: 9
                        tooltip: "Indicator colour of stage " + (row.index + 1)
                        onColorSelected: function(c) { page.tuning.setDpiColor(row.index, c) }
                    }
                    Tk.Switch {
                        checked: row.modelData.enabled
                        tooltip: row.modelData.enabled ? "Skip this stage" : "Use this stage"
                        onToggled: page.tuning.setDpiEnabled(row.index, checked)
                    }
                }
            }

            Tk.Divider { visible: page.dpi.supported === true && page.polling.supported === true }

            // ---- polling ----
            Tk.Flex {
                visible: page.polling.supported === true
                direction: Tk.Flex.Row
                align: Tk.Flex.Center
                Tk.Overline { title: "Polling rate"; Tk.Flex.grow: 1 }
                Tk.Badge { visible: page.polling.changed === true; text: "Staged"; variant: "warning" }
            }
            Tk.Segmented {
                objectName: "pollingRates"
                visible: page.polling.supported === true
                stretch: true
                tooltip: "Polling rate"
                model: (page.polling.rates || []).map(function(r) { return { "text": r + " Hz", "value": r } })
                currentIndex: (page.polling.rates || []).indexOf(page.polling.current)
                onActivated: function(i) { page.tuning.setPolling(page.polling.rates[i]) }
            }
            Tk.Caption {
                visible: page.polling.supported === true && page.polling.known !== true
                text: "The mouse did not report its polling rate; pick one to set it."
                wrapMode: Text.Wrap
            }
            Tk.Caption {
                visible: page.polling.supported === true && page.polling.known === true
                text: "How often the mouse reports to the computer: " + page.polling.current + " Hz is every "
                      + (page.polling.current > 0 ? (1000 / page.polling.current).toFixed(page.polling.current > 500 ? 0 : 1) : "–")
                      + " ms. Higher rates feel smoother and cost a little more CPU and battery."
                wrapMode: Text.Wrap
            }

            Tk.Divider {
                visible: (page.dpi.supported === true || page.polling.supported === true)
                         && page.tuning.settings.length > 0
            }
            SettingsSection {
                objectName: "settingsSection"
                visible: page.tuning.settings.length > 0
                tuning: page.tuning
            }

            Tk.EmptyState {
                visible: page.dpi.supported !== true && page.polling.supported !== true
                         && page.tuning.settings.length === 0
                iconName: "gauge"
                title: "Nothing to tune"
                text: "This mouse has no DPI, polling or other settings QindaMouse can change."
            }
        }
    }
}
