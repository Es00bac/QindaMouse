// SPDX-License-Identifier: MIT
import QtQuick
import Qt.labs.platform as Platform

// The application menu as a platform menu bar. Qt exports it as a
// com.canonical.dbusmenu endpoint and announces it per window (the
// `qindaqt` platform theme creates the D-Bus menu bar while the desktop's
// registrar is on the bus), which is how the QindaQt panel's global menu
// shows it. Items route through the same functions as WindowMenuBar.qml.
Platform.MenuBar {
    id: mirror
    required property var host
    window: mirror.host

    Platform.Menu {
        title: "&File"
        Platform.MenuItem { text: "Rescan Devices"; shortcut: "F5"; onTriggered: backend.scan() }
        Platform.MenuSeparator {}
        Platform.MenuItem { text: "Export Settings…"; enabled: mirror.host.device.connected; onTriggered: mirror.host.exportSettings() }
        Platform.MenuItem { text: "Import Settings…"; enabled: mirror.host.device.connected; onTriggered: mirror.host.importSettings() }
        Platform.MenuSeparator {}
        Platform.MenuItem { text: "Quit"; shortcut: "Ctrl+Q"; role: Platform.MenuItem.QuitRole; onTriggered: Qt.quit() }
    }
    Platform.Menu {
        title: "&Edit"
        Platform.MenuItem { text: "Undo"; shortcut: "Ctrl+Z"; enabled: mirror.host.staging.canUndo === true; onTriggered: backend.undo() }
        Platform.MenuItem { text: "Redo"; shortcut: "Ctrl+Shift+Z"; enabled: mirror.host.staging.canRedo === true; onTriggered: backend.redo() }
        Platform.MenuSeparator {}
        Platform.MenuItem { text: "Apply Changes"; shortcut: "Ctrl+Return"; enabled: mirror.host.staging.hasChanges === true; onTriggered: mirror.host.requestApply() }
        Platform.MenuItem { text: "Discard Changes"; enabled: mirror.host.staging.hasChanges === true; onTriggered: backend.discard() }
    }
    Platform.Menu {
        title: "&Device"
        Platform.Menu {
            id: switchMenu
            title: "Switch Mouse"
            Instantiator {
                model: backend.devices
                delegate: Platform.MenuItem {
                    required property var modelData
                    text: modelData.name + (modelData.demo ? " (demo)" : "")
                    checkable: true
                    checked: modelData.current
                    onTriggered: mirror.host.requestDevice(modelData.key)
                }
                onObjectAdded: function(index, object) { switchMenu.insertItem(index, object) }
                onObjectRemoved: function(index, object) { switchMenu.removeItem(object) }
            }
        }
        Platform.MenuSeparator {}
        Platform.MenuItem {
            text: "Experimental Writes"
            checkable: true
            checked: mirror.host.device.experimental === true
            enabled: mirror.host.device.needsOptIn === true
            onTriggered: backend.setExperimental(!mirror.host.device.experimental)
        }
        Platform.MenuItem { text: "Back Up Now"; enabled: mirror.host.device.connected && !mirror.host.device.demo; onTriggered: backend.backupNow() }
        Platform.MenuSeparator {}
        Platform.MenuItem { text: "Device Page"; shortcut: "Ctrl+5"; onTriggered: mirror.host.showPage("device") }
    }
    Platform.Menu {
        id: viewMenu
        title: "&View"
        Platform.MenuItem { text: "Buttons"; shortcut: "Ctrl+1"; checkable: true; checked: mirror.host.currentPage === "buttons"; onTriggered: mirror.host.showPage("buttons") }
        Platform.MenuItem { text: "Performance"; shortcut: "Ctrl+2"; visible: mirror.host.hasPage("performance"); checkable: true; checked: mirror.host.currentPage === "performance"; onTriggered: mirror.host.showPage("performance") }
        Platform.MenuItem { text: "Lighting"; shortcut: "Ctrl+3"; visible: mirror.host.hasPage("lighting"); checkable: true; checked: mirror.host.currentPage === "lighting"; onTriggered: mirror.host.showPage("lighting") }
        Platform.MenuItem { text: "Macros"; shortcut: "Ctrl+4"; visible: mirror.host.hasPage("macros"); checkable: true; checked: mirror.host.currentPage === "macros"; onTriggered: mirror.host.showPage("macros") }
        Platform.MenuItem { text: "Device"; shortcut: "Ctrl+5"; checkable: true; checked: mirror.host.currentPage === "device"; onTriggered: mirror.host.showPage("device") }
        Platform.MenuSeparator {}
        Platform.MenuItem { text: "Show Labels"; checkable: true; checked: mirror.host.calloutsVisible; onTriggered: mirror.host.calloutsVisible = !mirror.host.calloutsVisible }
        Platform.Menu {
            title: "Theme"
            Platform.MenuItem { text: "Sloom dark"; checkable: true; checked: mirror.host.themePreset === "sloom-dark"; onTriggered: mirror.host.applyTheme("sloom-dark") }
            Platform.MenuItem { text: "Graphite"; checkable: true; checked: mirror.host.themePreset === "graphite"; onTriggered: mirror.host.applyTheme("graphite") }
            Platform.MenuItem { text: "High contrast"; checkable: true; checked: mirror.host.themePreset === "high-contrast-dark"; onTriggered: mirror.host.applyTheme("high-contrast-dark") }
            Platform.MenuItem { text: "Sloom light"; checkable: true; checked: mirror.host.themePreset === "sloom-light"; onTriggered: mirror.host.applyTheme("sloom-light") }
            Platform.MenuItem { text: "QindaQt desktop"; checkable: true; checked: mirror.host.themePreset === "qindaqt"; enabled: mirror.host.desktopThemeReady; onTriggered: mirror.host.applyDesktopTheme() }
        }
        Platform.Menu {
            title: "Density"
            Platform.MenuItem { text: "Compact"; checkable: true; checked: mirror.host.densityName === "compact"; onTriggered: mirror.host.applyDensity("compact") }
            Platform.MenuItem { text: "Comfortable"; checkable: true; checked: mirror.host.densityName === "comfortable"; onTriggered: mirror.host.applyDensity("comfortable") }
            Platform.MenuItem { text: "Touch"; checkable: true; checked: mirror.host.densityName === "touch"; onTriggered: mirror.host.applyDensity("touch") }
        }
        Platform.MenuSeparator {}
        Platform.MenuItem { text: "Menu In Window"; checkable: true; checked: mirror.host.menuInWindow; onTriggered: mirror.host.menuInWindow = !mirror.host.menuInWindow }
        Platform.MenuItem { text: "Show Status Bar"; checkable: true; checked: mirror.host.statusBarVisible; onTriggered: mirror.host.statusBarVisible = !mirror.host.statusBarVisible }
    }
    Platform.Menu {
        title: "&Help"
        Platform.MenuItem { text: "About QindaMouse"; role: Platform.MenuItem.AboutRole; onTriggered: mirror.host.showAbout() }
    }
}
