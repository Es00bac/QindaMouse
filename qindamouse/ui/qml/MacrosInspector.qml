// SPDX-License-Identifier: MIT
import QtQuick
import QindaTK as Tk

Item {
    id: page
    property var host: null
    property bool hostLibrary: !backend.deviceSpec.macros
    function showHostLibrary() { hostLibrary = true }
    onHostChanged: if (host && host.hostMacrosWanted) hostLibrary = true
    Tk.Flex {
        anchors.fill: parent
        direction: Tk.Flex.Column
        gap: Tk.Theme.space.sm
        Tk.Flex {
            visible: !!backend.deviceSpec.macros
            direction: Tk.Flex.Column
            padding: Tk.Theme.space.lg
            paddingBottom: 0
            Tk.Segmented {
                objectName: "macroLibraryTarget"
                model: [{text: "On the mouse", value: false}, {text: "Run by QindaMouse", value: true}]
                currentIndex: page.hostLibrary ? 1 : 0
                stretch: true
                onActivated: function(i) { page.hostLibrary = i === 1; if (page.host) page.host.hostMacrosWanted = page.hostLibrary }
            }
        }
        Loader {
            objectName: "macroInspectorLoader"
            Tk.Flex.grow: 1
            Tk.Flex.basis: 0
            source: page.hostLibrary ? "HostMacrosInspector.qml" : "OnboardMacrosInspector.qml"
            onLoaded: item.host = page.host
        }
    }
    Connections {
        target: page.host
        function onHostMacrosRequested() { page.hostLibrary = true }
    }
    Connections {
        target: backend
        function onDeviceChanged() { if (!backend.deviceSpec.macros) page.hostLibrary = true }
    }
}
