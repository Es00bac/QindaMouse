// SPDX-License-Identifier: MIT
import QtQuick
import QindaTK as Tk

// The device list: connected mice first (with their node), then the demo
// mice. The list is dynamic; F5 or the refresh button rescans.
Tk.Popover {
    id: popover
    objectName: "devicePopover"
    required property var host
    placement: "bottom"
    readonly property var connected: backend.devices.filter(function(d) { return !d.demo })
    readonly property var demos: backend.devices.filter(function(d) { return d.demo })

    function pick(key) {
        popover.close()
        popover.host.requestDevice(key)
    }

    Tk.Flex {
        direction: Tk.Flex.Column
        gap: Tk.Theme.space.xs
        implicitWidth: Tk.Theme.size.dialogWidth - Tk.Theme.space.xxxl

        Tk.Flex {
            direction: Tk.Flex.Row
            align: Tk.Flex.Center
            visible: !backend.demoOnly
            Tk.Overline { title: "Connected"; Tk.Flex.grow: 1 }
            Tk.IconButton { iconName: "refresh-cw"; tooltip: "Rescan for mice (F5)"; onClicked: backend.scan() }
        }
        Tk.Caption {
            visible: !backend.demoOnly && popover.connected.length === 0
            text: "No supported mouse is plugged in. Connect it by cable or receiver; it shows up here on its own."
            wrapMode: Text.Wrap
            Tk.Flex.shrink: 0
        }
        Repeater {
            model: popover.connected
            DeviceRow { required property var modelData; entry: modelData; onPicked: popover.pick(modelData.key) }
        }
        Tk.Divider { visible: !backend.demoOnly; Tk.Flex.shrink: 0 }
        Tk.Overline { title: "Demo mice"; Tk.Flex.shrink: 0 }
        Tk.Caption {
            text: "Try any supported model without hardware. Demo writes stay in memory."
            wrapMode: Text.Wrap
            Tk.Flex.shrink: 0
        }
        Tk.Scroll {
            implicitHeight: Math.min(demoColumn.implicitHeight, Tk.Theme.size.rowLg * 8)
            Tk.Flex.shrink: 0
            Tk.Flex {
                id: demoColumn
                direction: Tk.Flex.Column
                Repeater {
                    model: popover.demos
                    DeviceRow { required property var modelData; entry: modelData; onPicked: popover.pick(modelData.key) }
                }
            }
        }
    }

    component DeviceRow: Tk.ListRow {
        id: row
        property var entry: ({})
        signal picked()
        objectName: "deviceRow_" + entry.key
        text: entry.name
        secondaryText: entry.state === "error" ? entry.error : entry.vendor + " · " + entry.detail
        iconName: entry.demo ? "gamepad-2" : entry.state === "error" ? "triangle-alert" : "mouse-pointer-2"
        selected: entry.current
        active: entry.current
        tooltip: entry.vendor + " " + entry.name + ", " + entry.supportLabel
        Tk.Flex.shrink: 0
        onClicked: row.picked()
        trailing: Tk.Badge {
            text: row.entry.supportLabel
            variant: row.entry.supportVariant
        }
    }
}
