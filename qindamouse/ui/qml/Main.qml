// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Dialogs as Dialogs
import QtQuick.Templates as T
import QindaTK as Tk

// QindaMouse. The Python side (qindamouse/ui/app.py) exposes `backend`
// (MouseBackend) and `globalMenuHost`. The window builds itself from the
// connected mouse's spec: pages it does not support are not shown.
Tk.AppWindow {
    id: window
    objectName: "mainWindow"
    width: 1280
    height: 820
    minimumWidth: 980
    minimumHeight: 640
    title: backend.windowTitle

    property string currentPage: "buttons"
    // The in-window menu bar is one of two hosts for the same menu; the
    // other is GlobalMenuMirror (the QindaQt panel). It hides only once the
    // shell acknowledges hosting it (ADR-0077), or never when asked to stay.
    property bool menuInWindow: false
    // A lighting edit being dragged (colour picker, sliders) before it is
    // staged: {id, color, brightness, speed}. The stage paints it live.
    property var zonePreview: null
    property bool calloutsVisible: true
    property string currentZone: ""          // the lighting zone being edited
    property bool hostMacrosWanted: false
    signal hostMacrosRequested()
    readonly property bool menuHosted: globalMenuHost.hosted
    readonly property var device: backend.device
    readonly property var staging: backend.staging
    readonly property var pages: backend.deviceSpec.pages !== undefined ? backend.deviceSpec.pages
        : [{ "id": "buttons", "label": "Buttons", "icon": "mouse-pointer-2" },
           { "id": "device", "label": "Device", "icon": "cpu" }]
    readonly property string themePreset: Tk.Theme.preset
    readonly property string densityName: Tk.Density.modeName
    readonly property bool desktopThemeReady: desktopTheme.status === Loader.Ready

    function hasPage(id) {
        for (let i = 0; i < pages.length; ++i) if (pages[i].id === id) return true
        return false
    }
    function showPage(id) { if (hasPage(id)) currentPage = id }
    function applyTheme(preset) { desktopTheme.active = false; Tk.Theme.applyPreset(preset) }
    function applyDesktopTheme() { desktopTheme.active = false; desktopTheme.active = true }
    function applyDensity(mode) { Tk.Density.modeName = mode }
    function requestApply() {
        contentItem.forceActiveFocus(Qt.OtherFocusReason)
        if (staging.hasChanges && !backend.busy.active) backend.apply()
    }
    function showHostMacros() { hostMacrosWanted = true; showPage("macros"); hostMacrosRequested() }
    function requestDevice(key) {
        if (key === backend.currentKey) return
        if (staging.hasChanges) { switchConfirm.pendingKey = key; switchConfirm.open() }
        else backend.connectDevice(key)
    }
    function exportSettings() { if (device.connected) exportDialog.open() }
    function importSettings() { if (device.connected) importDialog.open() }
    function showAbout() { aboutDialog.open() }
    function confirmRestore(path, name) { restoreConfirm.path = path; restoreConfirm.name = name; restoreConfirm.open() }
    function confirmOperation(id, label, text) {
        operationConfirm.opId = id
        operationConfirm.title = label + "?"
        operationConfirm.text = text
        operationConfirm.open()
    }

    onPagesChanged: if (!hasPage(currentPage)) currentPage = "buttons"
    Component.onCompleted: {
        if (backend.themePreset.length > 0) Tk.Theme.applyPreset(backend.themePreset)
        if (backend.densityMode.length > 0) Tk.Density.modeName = backend.densityMode
    }

    Connections {
        target: backend
        function onMessage(kind, title, text) {
            messageDialog.variant = kind === "error" ? "danger" : kind
            messageDialog.title = title
            messageDialog.text = text
            messageDialog.open()
        }
        function onNotified(variant, title, text) {
            toast.variant = variant
            toast.title = title
            toast.message = text
            toast.show()
        }
        function onGateRequested() { gateDialog.open() }
        function onWarningsRequested() { warningsDialog.open() }
    }

    Shortcut { sequences: [StandardKey.Undo]; onActivated: backend.undo() }
    Shortcut { sequences: [StandardKey.Redo]; onActivated: backend.redo() }
    Shortcut { sequence: "Ctrl+Return"; onActivated: window.requestApply() }
    Shortcut { sequence: "F5"; onActivated: backend.scan() }
    Shortcut { sequences: [StandardKey.Quit]; onActivated: Qt.quit() }
    Shortcut { sequence: "Ctrl+1"; onActivated: window.showPage("buttons") }
    Shortcut { sequence: "Ctrl+2"; onActivated: window.showPage("performance") }
    Shortcut { sequence: "Ctrl+3"; onActivated: window.showPage("lighting") }
    Shortcut { sequence: "Ctrl+4"; onActivated: window.showPage("macros") }
    Shortcut { sequence: "Ctrl+5"; onActivated: window.showPage("device") }

    menuBar: WindowMenuBar {
        objectName: "menuBar"
        host: window
        visible: window.menuInWindow || !window.menuHosted
    }

    toolBars: [
        TopBar { objectName: "topBar"; host: window }
    ]

    statusBar: Tk.StatusBar {
        objectName: "statusBar"
        Tk.StatusField {
            iconName: window.device.connected ? "link" : "unlink"
            text: !window.device.connected ? "No mouse connected"
                : window.device.vendor + " " + window.device.name + (window.device.demo ? " · demo" : " · " + window.device.path)
            muted: !window.device.connected
            actionable: false
        }
        Tk.StatusField {
            objectName: "statusStaged"
            iconName: "list"
            text: window.staging.hasChanges ? window.staging.count + " staged change" + (window.staging.count === 1 ? "" : "s") : "No staged changes"
            actionable: false
        }
        Tk.Spacer {}
        Tk.StatusField {
            objectName: "statusWrites"
            visible: window.device.connected
            iconName: !window.device.needsOptIn ? "circle-check" : window.device.experimental ? "lock-open" : "lock"
            text: !window.device.needsOptIn ? "Writes verified"
                : window.device.experimental ? "Experimental writes on" : "Writes off until you opt in"
            tooltip: "Open the Device page"
            onClicked: window.showPage("device")
        }
        Tk.StatusField {
            visible: backend.status.battery !== undefined && backend.status.battery >= 0
            iconName: "zap"
            text: "Battery " + backend.status.battery + "%" + (backend.status.charging ? " (charging)" : "")
            actionable: false
        }
        Tk.StatusField {
            iconName: "panel-top"; text: "Menu in panel"; visible: window.menuHosted
            tooltip: "The QindaQt shell hosts this window's menu in its global menu applet"
            actionable: false
        }
    }

    Tk.Flex {
        objectName: "content"
        anchors.fill: parent
        direction: Tk.Flex.Row

        PageRail {
            objectName: "pageRail"
            pages: window.pages
            current: window.currentPage
            onActivated: function(id) { window.currentPage = id }
        }

        Tk.Splitter {
            objectName: "mainSplit"
            Tk.Flex.grow: 1
            Tk.Flex.basis: 0
            MouseStage {
                id: stage
                objectName: "stage"
                page: window.currentPage
                zonePreview: window.zonePreview
                calloutsVisible: window.calloutsVisible
                selectedZone: window.currentZone
                onZoneSelected: function(id) { window.currentZone = id }
                onCalloutsToggled: window.calloutsVisible = !window.calloutsVisible
                T.SplitView.fillWidth: true
                T.SplitView.minimumWidth: Tk.Theme.size.panelMinWidth * 2
                onOpenDemo: devicePicker.openDemo()
                onPageRequested: function(id) { window.showPage(id) }
            }
            Tk.Box {
                objectName: "inspector"
                color: Tk.Theme.color.panel
                fill: false
                T.SplitView.preferredWidth: Tk.Theme.size.dialogWidth
                T.SplitView.minimumWidth: Tk.Theme.size.panelMinWidth + Tk.Theme.size.labelWidth + Tk.Theme.space.xxl
                Loader {
                    anchors.fill: parent
                    active: window.currentPage === "buttons"
                    source: "ButtonsInspector.qml"
                    onLoaded: item.host = window
                }
                Loader {
                    anchors.fill: parent
                    active: window.currentPage === "performance"
                    source: "PerformanceInspector.qml"
                    onLoaded: item.host = window
                }
                Loader {
                    anchors.fill: parent
                    active: window.currentPage === "lighting"
                    source: "LightingInspector.qml"
                    onLoaded: item.host = window
                }
                Loader {
                    anchors.fill: parent
                    active: window.currentPage === "macros"
                    source: "MacrosInspector.qml"
                    onLoaded: item.host = window
                }
                Loader {
                    anchors.fill: parent
                    active: window.currentPage === "device"
                    source: "DeviceInspector.qml"
                    onLoaded: item.host = window
                }
            }
        }
    }

    Loader {
        id: desktopTheme
        visible: false
        active: backend.themePreset.length === 0
        source: "DesktopThemeBridge.qml"
    }

    // The same menu, exported to the QindaQt panel's global menu.
    GlobalMenuMirror { host: window }

    // A helper the stage's empty state and the menu use to open the picker.
    QtObject {
        id: devicePicker
        function openDemo() {
            for (let i = 0; i < backend.devices.length; ++i)
                if (backend.devices[i].demo) { window.requestDevice(backend.devices[i].key); return }
        }
    }

    // Toasts float over the stage's lower left, which the mouse leaves free.
    Rectangle {
        anchors.fill: toast
        visible: toast.visible
        radius: Tk.Theme.radius.md
        color: Tk.Theme.color.popoverBg
        border.width: Tk.Theme.size.border
        border.color: Tk.Theme.color.popoverBorder
        z: 9
    }
    Tk.Toast {
        id: toast
        objectName: "toast"
        anchors.left: parent.left
        anchors.bottom: parent.bottom
        anchors.leftMargin: Tk.Theme.size.action * 2 + Tk.Theme.space.xl
        anchors.bottomMargin: Tk.Theme.space.xl
        z: 10
    }

    GateDialog { id: gateDialog; objectName: "gateDialog" }
    WarningsDialog { id: warningsDialog }
    Tk.MessageDialog {
        id: aboutDialog
        title: "QindaMouse"
        variant: "info"
        text: "One configuration utility for many gaming and MMO mice, built on QindaTK " + Tk.Theme.name
              + ". Every protocol is implemented in QindaMouse itself; writes to mice that are not verified on hardware stay off until you switch them on."
        primaryText: "OK"
        secondaryText: ""
    }

    Tk.MessageDialog {
        id: messageDialog
        objectName: "messageDialog"
        primaryText: "OK"
        secondaryText: ""
    }
    Tk.MessageDialog {
        id: switchConfirm
        objectName: "switchConfirm"
        property string pendingKey: ""
        title: "Switch mouse?"
        variant: "question"
        text: "You have " + window.staging.count + " staged change" + (window.staging.count === 1 ? "" : "s")
              + " that are not written yet. Switching mice drops them."
        primaryText: "Switch"
        secondaryText: "Stay"
        onAccepted: backend.connectDevice(pendingKey)
    }
    Tk.MessageDialog {
        id: restoreConfirm
        objectName: "restoreConfirm"
        property string path: ""
        property string name: ""
        title: "Restore backup?"
        variant: "question"
        text: "Write " + name + " back to the mouse? Its current settings are replaced by the ones in the backup."
        primaryText: "Restore"
        secondaryText: "Cancel"
        onAccepted: backend.restoreBackup(path)
    }
    Tk.MessageDialog {
        id: operationConfirm
        objectName: "operationConfirm"
        property string opId: ""
        variant: "question"
        primaryText: "Run"
        secondaryText: "Cancel"
        onAccepted: backend.runOperation(opId)
    }
    Dialogs.FileDialog {
        id: exportDialog
        title: "Export settings"
        fileMode: Dialogs.FileDialog.SaveFile
        nameFilters: ["QindaMouse settings (*.json)"]
        defaultSuffix: "json"
        onAccepted: backend.exportConfig(selectedFile)
    }
    Dialogs.FileDialog {
        id: importDialog
        title: "Import settings"
        fileMode: Dialogs.FileDialog.OpenFile
        nameFilters: ["QindaMouse settings (*.json)"]
        onAccepted: backend.importConfig(selectedFile)
    }
}
