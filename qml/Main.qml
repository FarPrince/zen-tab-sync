import QtQuick
import QtQuick.Window
import QtQuick.Controls.Basic
import M3E
import "schemes.js" as Schemes

// Zen Tab Sync's window: a navigation rail (a bottom bar below 600 dp) and three pages, Sync, History and Settings.
// Everything it shows comes from Backend (zen_tab_sync_qt.py); everything it does goes back through it.
Window {
    id: win
    width: 980
    height: 800
    minimumWidth: 360
    minimumHeight: 520
    visible: true
    title: "Zen Tab Sync"
    color: Theme.scheme.surfaceContainer

    readonly property var st: Backend.state
    readonly property var settings: st.settings || Backend.initialSettings
    readonly property bool narrow: width < 600
    readonly property bool dark: settings.theme === "dark"
                                 || (settings.theme !== "light" && Qt.styleHints.colorScheme === Qt.ColorScheme.Dark)
    // "desktop" is the desktop's own accent (KDE's from kdeglobals, or Windows'), turned into a scheme by the backend
    readonly property bool desktopAccent: settings.accent === "desktop"
    readonly property string accent: settings.accent || "violet"
    readonly property string otherOs: st.os === "Windows" ? "Fedora" : "Windows"
    property string page: "sync"

    Binding {
        target: Theme; property: "schemeJson"
        value: win.desktopAccent ? (win.dark ? Backend.accent.dark : Backend.accent.light) : Schemes.json(win.accent, win.dark)
    }
    Component.onCompleted: Theme.iconSource = IconFontUrl

    function go(p) {
        page = p
        if (p === "history") Backend.loadHistory()
    }

    // Confirmation dialog, shared by import and restore: confirm({icon, headline, text, items, option, ok, okIcon, onOk}).
    // [option] adds a switch, off at first; onOk gets whether it was turned on.
    property var pendingOk: null
    function confirm(o) {
        dlg.icon = o.icon; dlg.headline = o.headline; dlg.okText = o.ok; dlg.okIcon = o.okIcon || ""
        dlgText.text = o.text; dlgItems.model = o.items || []
        dlgOptionText.text = o.option || ""; dlgSwitch.checked = false
        pendingOk = o.onOk
        dlg.open()
    }

    // The core refuses with a message when Zen is open; the hero shakes along with it.
    signal refused()
    Connections {
        target: Backend
        function onToast(message, isError, action) {
            snack.show(message, isError, action === "history" ? "History" : action === "undo" ? "Undo" : "")
            snack.pendingAction = action
            if (isError) win.refused()
        }
    }

    // Enter runs the Sync page's default action (Export), unless a button or field has the keyboard
    Shortcut {
        sequences: ["Return", "Enter"]
        enabled: win.page === "sync" && !dlg.visible && !(win.activeFocusItem && win.activeFocusItem.activeFocusOnTab)
        onActivated: syncPage.runDefault()
    }

    // ── navigation ──
    Item {
        id: rail
        visible: !win.narrow
        width: 88
        anchors.top: parent.top; anchors.bottom: parent.bottom
        Column {
            anchors.horizontalCenter: parent.horizontalCenter
            y: 16
            spacing: 6
            Image {
                source: "../assets/icons/zen-tab-sync-128.png"
                width: 44; height: 44; sourceSize: Qt.size(88, 88)
                anchors.horizontalCenter: parent.horizontalCenter
                smooth: true; mipmap: true
            }
            Item { width: 1; height: 18 }
            Repeater {
                model: nav.model
                delegate: NavDestination {
                    required property var modelData
                    icon: modelData.icon; label: modelData.label
                    selected: win.page === modelData.page
                    badge: modelData.page === "sync" && (!!win.st.zen_running || !!win.st.sync_dir_error)
                    onClicked: win.go(modelData.page)
                }
            }
        }
        Column {
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom; anchors.bottomMargin: 16
            spacing: 4
            Rectangle {
                width: 40; height: 40; radius: Theme.md
                color: Theme.scheme.surfaceContainerHighest
                anchors.horizontalCenter: parent.horizontalCenter
                Icon { anchors.centerIn: parent; icon: win.st.os === "Windows" ? Icons.desktopWindows : Icons.computer; color: Theme.scheme.fgSurface }
            }
            Text {
                text: Backend.osLabel
                color: Theme.scheme.fgSurfaceVariant
                font.pixelSize: 11; font.weight: Font.Bold
                anchors.horizontalCenter: parent.horizontalCenter
            }
        }
    }
    QtObject {
        id: nav
        readonly property var model: [
            { page: "sync", icon: Icons.sync, label: "Sync" },
            { page: "history", icon: Icons.history, label: "History" },
            { page: "settings", icon: Icons.settings, label: "Settings" }
        ]
    }
    Rectangle {
        id: bottomBar
        visible: win.narrow
        height: 80
        anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
        color: Theme.scheme.surfaceContainer
        Row {
            anchors.centerIn: parent
            spacing: Math.max(0, (win.width - 3 * 80) / 4)
            Repeater {
                model: nav.model
                delegate: NavDestination {
                    required property var modelData
                    icon: modelData.icon; label: modelData.label
                    selected: win.page === modelData.page
                    badge: modelData.page === "sync" && (!!win.st.zen_running || !!win.st.sync_dir_error)
                    onClicked: win.go(modelData.page)
                }
            }
        }
    }

    // ── pages ──
    Rectangle {
        id: pages
        anchors.left: win.narrow ? parent.left : rail.right
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.bottom: win.narrow ? bottomBar.top : parent.bottom
        anchors.margins: win.narrow ? 0 : 8
        anchors.leftMargin: 0
        radius: win.narrow ? 0 : Theme.xl
        color: Theme.scheme.surface
        clip: true

        Item {
            id: host
            anchors.fill: parent
            transform: Translate { y: fade.lift }
            SyncPage { id: syncPage; objectName: "syncPage"; anchors.fill: parent; visible: fade.shown === "sync"; app: win }
            HistoryPage { anchors.fill: parent; visible: fade.shown === "history"; app: win }
            SettingsPage { objectName: "settingsPage"; anchors.fill: parent; visible: fade.shown === "settings"; app: win }
        }
        FadeThrough { id: fade; target: host; key: win.page }
    }

    Snackbar {
        id: snack
        objectName: "snackbar"
        property string pendingAction: ""
        z: 10
        anchors.bottomMargin: 0
        y: parent.height - (win.narrow ? bottomBar.height : 0) - (shown ? height + 16 : -8)
        onAction: {
            if (pendingAction === "history") win.go("history")
            else if (pendingAction === "undo") Backend.undoLast()
        }
    }

    MDialog {
        id: dlg
        objectName: "confirmDialog"
        parent: Overlay.overlay
        onAccepted: if (win.pendingOk) win.pendingOk(dlgSwitch.checked)
        Text {
            id: dlgText
            width: parent.width
            wrapMode: Text.Wrap
            color: Theme.scheme.fgSurfaceVariant
            font.pixelSize: 14
            lineHeight: 1.2
        }
        Repeater {
            id: dlgItems
            delegate: Row {
                required property var modelData
                width: parent ? parent.width : 0
                spacing: 12
                Icon { icon: modelData.icon; size: 20; color: modelData.bad ? Theme.scheme.error : Theme.scheme.fgSurfaceVariant }
                Text {
                    width: parent.width - 32
                    text: modelData.text
                    wrapMode: Text.Wrap
                    color: modelData.bad ? Theme.scheme.error : Theme.scheme.fgSurface
                    font.pixelSize: 14
                    lineHeight: 1.15
                }
            }
        }
        Row {
            visible: dlgOptionText.text !== ""
            width: parent.width
            spacing: 12
            Text {
                id: dlgOptionText
                width: parent.width - dlgSwitch.width - 12
                wrapMode: Text.Wrap
                color: Theme.scheme.fgSurface
                font.pixelSize: 14
                anchors.verticalCenter: parent.verticalCenter
            }
            MSwitch {
                id: dlgSwitch
                objectName: "confirmOption"
                anchors.verticalCenter: parent.verticalCenter
                onToggled: (on) => checked = on
                Accessible.name: dlgOptionText.text
            }
        }
    }
}
