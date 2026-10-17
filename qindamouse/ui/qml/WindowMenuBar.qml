// SPDX-License-Identifier: MIT
import QtQuick
import QindaTK as Tk

// The in-window menu. GlobalMenuMirror.qml declares the same menu for the
// QindaQt panel; both route through the window's functions and the backend.
Tk.MenuBar {
    id: bar
    required property var host
    readonly property var device: host.device
    readonly property var staging: host.staging
    readonly property var views: backend.views

    Tk.Menu {
        title: "&File"
        Tk.MenuItem { text: "Rescan Devices"; shortcut: "F5"; iconName: "refresh-cw"; onTriggered: backend.scan() }
        Tk.MenuSeparator {}
        Tk.MenuItem { text: "Export Settings…"; iconName: "upload"; enabled: bar.device.connected; onTriggered: bar.host.exportSettings() }
        Tk.MenuItem { text: "Import Settings…"; iconName: "download"; enabled: bar.device.connected; onTriggered: bar.host.importSettings() }
        Tk.MenuSeparator {}
        Tk.MenuItem { text: "Quit"; shortcut: "Ctrl+Q"; onTriggered: Qt.quit() }
    }
    Tk.Menu {
        title: "&Edit"
        Tk.MenuItem { text: "Undo"; shortcut: "Ctrl+Z"; iconName: "undo-2"; enabled: bar.staging.canUndo === true; onTriggered: backend.undo() }
        Tk.MenuItem { text: "Redo"; shortcut: "Ctrl+Shift+Z"; iconName: "redo-2"; enabled: bar.staging.canRedo === true; onTriggered: backend.redo() }
        Tk.MenuSeparator {}
        Tk.MenuItem { text: "Apply Changes"; shortcut: "Ctrl+Return"; iconName: "check"; enabled: bar.staging.hasChanges === true; onTriggered: bar.host.requestApply() }
        Tk.MenuItem { text: "Discard Changes"; iconName: "rotate-ccw"; enabled: bar.staging.hasChanges === true; onTriggered: backend.discard() }
    }
    Tk.Menu {
        title: "&Device"
        Tk.Menu {
            title: "Switch Mouse"
            Repeater {
                model: backend.devices
                Tk.MenuItem {
                    required property var modelData
                    text: modelData.name + (modelData.demo ? " (demo)" : "")
                    checkable: true; radio: true
                    checked: modelData.current
                    onTriggered: bar.host.requestDevice(modelData.key)
                }
            }
        }
        Tk.MenuSeparator {}
        Tk.MenuItem {
            text: "Experimental Writes"
            checkable: true
            checked: bar.device.experimental === true
            enabled: bar.device.needsOptIn === true
            onTriggered: backend.setExperimental(!bar.device.experimental)
        }
        Tk.MenuItem { text: "Back Up Now"; iconName: "archive"; enabled: bar.device.connected && !bar.device.demo; onTriggered: backend.backupNow() }
        Tk.MenuSeparator {}
        Tk.MenuItem { text: "Device Page"; shortcut: "Ctrl+5"; iconName: "cpu"; onTriggered: bar.host.showPage("device") }
    }
    Tk.Menu {
        title: "&View"
        Repeater {
            model: bar.host.pages
            Tk.MenuItem {
                required property var modelData
                required property int index
                text: modelData.label
                iconName: modelData.icon
                shortcut: "Ctrl+" + (["buttons", "performance", "lighting", "macros", "device"].indexOf(modelData.id) + 1)
                checkable: true; radio: true
                checked: bar.host.currentPage === modelData.id
                onTriggered: bar.host.showPage(modelData.id)
            }
        }
        Tk.MenuSeparator {}
        Tk.Menu {
            title: "Mouse View"
            enabled: bar.views.length > 0
            Repeater {
                model: bar.views
                Tk.MenuItem {
                    required property var modelData
                    text: modelData.label
                    checkable: true; radio: true
                    checked: backend.buttonEditor.view === modelData.name
                    onTriggered: backend.buttonEditor.setView(modelData.name)
                }
            }
        }
        Tk.MenuItem { text: "Show Labels"; checkable: true; checked: bar.host.calloutsVisible; onTriggered: bar.host.calloutsVisible = !bar.host.calloutsVisible }
        Tk.MenuSeparator {}
        Tk.Menu {
            title: "Theme"
            Tk.MenuItem { text: "Sloom dark"; checkable: true; radio: true; checked: bar.host.themePreset === "sloom-dark"; onTriggered: bar.host.applyTheme("sloom-dark") }
            Tk.MenuItem { text: "Graphite"; checkable: true; radio: true; checked: bar.host.themePreset === "graphite"; onTriggered: bar.host.applyTheme("graphite") }
            Tk.MenuItem { text: "High contrast"; checkable: true; radio: true; checked: bar.host.themePreset === "high-contrast-dark"; onTriggered: bar.host.applyTheme("high-contrast-dark") }
            Tk.MenuItem { text: "Sloom light"; checkable: true; radio: true; checked: bar.host.themePreset === "sloom-light"; onTriggered: bar.host.applyTheme("sloom-light") }
            Tk.MenuItem { text: "QindaQt desktop"; checkable: true; radio: true; checked: bar.host.themePreset === "qindaqt"; enabled: bar.host.desktopThemeReady; onTriggered: bar.host.applyDesktopTheme() }
        }
        Tk.Menu {
            title: "Density"
            Tk.MenuItem { text: "Compact"; checkable: true; radio: true; checked: bar.host.densityName === "compact"; onTriggered: bar.host.applyDensity("compact") }
            Tk.MenuItem { text: "Comfortable"; checkable: true; radio: true; checked: bar.host.densityName === "comfortable"; onTriggered: bar.host.applyDensity("comfortable") }
            Tk.MenuItem { text: "Touch"; checkable: true; radio: true; checked: bar.host.densityName === "touch"; onTriggered: bar.host.applyDensity("touch") }
        }
        Tk.MenuSeparator {}
        Tk.MenuItem { text: "Menu In Window"; checkable: true; checked: bar.host.menuInWindow; onTriggered: bar.host.menuInWindow = !bar.host.menuInWindow }
        Tk.MenuItem { text: "Show Status Bar"; checkable: true; checked: bar.host.statusBarVisible; onTriggered: bar.host.statusBarVisible = !bar.host.statusBarVisible }
    }
    Tk.Menu {
        title: "&Help"
        Tk.MenuItem { text: "About QindaMouse"; iconName: "info"; onTriggered: bar.host.showAbout() }
    }
}
