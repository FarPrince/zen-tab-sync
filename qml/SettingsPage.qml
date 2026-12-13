import QtQuick
import QtQuick.Dialogs
import M3E

// Settings: this OS's folders (each OS keeps its own in the shared config), the theme and color, safety and history,
// and about. Switches and the slider save as they change; the folders save with the Save button.
PageScroll {
    id: p
    readonly property var cs: Theme.scheme
    readonly property var st: Backend.state
    readonly property var s: p.app.settings
    readonly property var paths: st.settings || ({})
    property bool dirty: false
    property string fieldError: ""

    // fill the fields from the saved settings until the user starts typing
    function resetFields() {
        profileField.text = paths.profile_dir_override || paths.profile_dir_default || ""
        syncField.text = paths.sync_dir_override || paths.sync_dir_default || ""
        profileField.cursorPosition = 0   // show where the path starts, not its tail
        syncField.cursorPosition = 0
        dirty = false
        fieldError = ""
    }
    Connections { target: Backend; function onStateChanged() { if (!p.dirty) p.resetFields() } }
    Component.onCompleted: resetFields()
    function save() {
        // a field left at the auto-detected value is saved as "use the default", so it keeps following it
        const prof = profileField.text.trim() === (paths.profile_dir_default || "") ? "" : profileField.text
        const sync = syncField.text.trim() === (paths.sync_dir_default || "") ? "" : syncField.text
        const err = Backend.saveFolders(prof, sync)
        fieldError = err
        if (err === "") dirty = false
    }

    FolderDialog {
        id: picker
        property var field: null
        onAccepted: {
            field.text = Backend.urlToPath(selectedFolder.toString())
            p.dirty = true
        }
    }
    function pick(field, title) {
        picker.field = field
        picker.title = title
        picker.currentFolder = Backend.pathToUrl(field.text)
        picker.open()
    }

    component Group: Rectangle {
        id: g
        property string icon: ""
        property string title: ""
        default property alias body: inner.data
        width: parent ? parent.width : 0
        height: inner.implicitHeight + 64 + 8
        radius: Theme.xl
        color: p.cs.surfaceContainerLow
        Row {
            x: 24; y: 22
            spacing: 10
            Icon { icon: g.icon; size: 20; color: p.cs.primary; anchors.verticalCenter: parent.verticalCenter }
            Text { text: g.title; color: p.cs.fgSurface; font.pixelSize: 16; font.weight: Font.Bold; anchors.verticalCenter: parent.verticalCenter }
        }
        Column { id: inner; x: p.app.narrow ? 16 : 24; y: 64; width: g.width - 2 * x; spacing: 0 }
    }
    component SettingRow: Item {
        id: r
        property string title: ""
        property string note: ""
        default property alias trailing: tail.data
        width: parent ? parent.width : 0
        height: Math.max(60, texts.implicitHeight + 20)
        Column {
            id: texts
            anchors.left: parent.left; anchors.right: tail.left; anchors.rightMargin: 16
            anchors.verticalCenter: parent.verticalCenter
            spacing: 2
            Text { width: parent.width; text: r.title; wrapMode: Text.Wrap; color: p.cs.fgSurface; font.pixelSize: 15; font.weight: Font.DemiBold }
            Text { width: parent.width; visible: r.note !== ""; text: r.note; wrapMode: Text.Wrap; color: p.cs.fgSurfaceVariant; font.pixelSize: 13 }
        }
        Row { id: tail; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; spacing: 12 }
    }
    component Support: Row {
        id: sup
        property bool ok: true
        property string status: ""
        property string hint: ""
        width: parent ? parent.width : 0
        spacing: 12
        topPadding: 6; bottomPadding: 14
        Row {
            spacing: 4
            visible: sup.status !== ""
            Icon { icon: sup.ok ? Icons.checkCircle : Icons.error; size: 16; color: sup.ok ? p.cs.success : p.cs.error }
            Text { text: sup.status; color: sup.ok ? p.cs.success : p.cs.error; font.pixelSize: 13; font.weight: Font.DemiBold }
        }
        Text {
            width: parent.width - (sup.status !== "" ? parent.children[0].implicitWidth + 12 : 0)
            text: sup.hint; wrapMode: Text.Wrap; color: p.cs.fgSurfaceVariant; font.pixelSize: 13
        }
    }

    Text { text: "Settings"; color: p.cs.fgSurface; font.pixelSize: 32; font.weight: Font.ExtraBold; font.letterSpacing: -0.5 }
    Text {
        width: parent.width
        topPadding: 4; bottomPadding: 22
        wrapMode: Text.Wrap
        text: "Fedora and Windows each keep their own folders in the same config file."
        color: p.cs.fgSurfaceVariant
        font.pixelSize: 14
    }

    Group {
        icon: Icons.folder
        title: "Folders on " + Backend.osLabel
        Item { width: 1; height: 8 }
        OutlinedField {
            id: profileField
            objectName: "profileField"
            width: parent.width
            label: "Zen profile folder"
            fieldBackground: p.cs.surfaceContainerLow
            error: !!p.st.profile_dir_error && !p.dirty
            trailing: Icons.folderOpen; trailingTip: "Choose folder"
            onEdited: p.dirty = true
            onTrailingClicked: p.pick(profileField, "Zen profile folder")
        }
        Support {
            ok: !p.st.profile_dir_error
            status: p.dirty ? "" : p.st.profile_dir_error ? "Not found" : p.paths.profile_dir_override ? "Folder found" : "Found from profiles.ini"
            hint: "In Zen: about:support, then Profile Folder."
        }
        Item { width: 1; height: 8 }
        OutlinedField {
            id: syncField
            objectName: "syncField"
            width: parent.width
            label: "Sync folder on the shared drive"
            fieldBackground: p.cs.surfaceContainerLow
            error: !!p.st.sync_dir_error && !p.dirty
            trailing: Icons.folderOpen; trailingTip: "Choose folder"
            onEdited: p.dirty = true
            onTrailingClicked: p.pick(syncField, "Sync folder")
        }
        Support {
            ok: !p.st.sync_dir_error
            status: p.dirty ? "" : p.st.unmounted ? p.st.unmounted + " isn't mounted" : p.st.sync_dir_error ? "Can't use this folder"
                  : p.st.mount_point ? "Drive mounted" : "Folder ready"
            hint: p.st.unmounted ? "Mount it first, or pick a folder on a drive that is."
                : "Leave it as is to use the sync folder next to this program."
        }
        Text {
            visible: p.fieldError !== ""
            width: parent.width
            wrapMode: Text.Wrap
            text: p.fieldError
            color: p.cs.error
            font.pixelSize: 13
            bottomPadding: 8
        }
        Item {
            width: parent.width; height: 48
            Row {
                anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                spacing: 8
                PillButton {
                    kind: "text"; text: "Use auto-detected"
                    onClicked: {
                        profileField.text = p.paths.profile_dir_default || ""
                        syncField.text = p.paths.sync_dir_default || ""
                        p.dirty = true
                    }
                }
                PillButton { objectName: "saveFolders"; kind: "filled"; icon: Icons.check; text: "Save"; enabled_: p.dirty; onClicked: p.save() }
            }
        }
    }

    Item { width: 1; height: 16 }
    Group {
        icon: Icons.palette
        title: "Appearance"
        Item { width: 1; height: 4 }
        Text { text: "Theme"; color: p.cs.fgSurface; font.pixelSize: 15; font.weight: Font.DemiBold; bottomPadding: 10 }
        ConnectedButtonGroup {
            objectName: "themeGroup"
            h: 40
            segments: [{ value: "system", label: "System", icon: Icons.brightnessAuto },
                       { value: "light", label: "Light", icon: Icons.lightMode },
                       { value: "dark", label: "Dark", icon: Icons.darkMode }]
            selected: p.s.theme || "system"
            onChanged: (v) => Backend.saveSetting("theme", v)
        }
        Item { width: 1; height: 20 }
        Text { text: "Color"; color: p.cs.fgSurface; font.pixelSize: 15; font.weight: Font.DemiBold }
        Text {
            width: parent.width
            text: Backend.accent.label === "KDE accent"
                  ? "KDE accent uses the accent color from System Settings, and follows it when you change it."
                  : Backend.accent.label + " uses your desktop's accent color."
            wrapMode: Text.Wrap; color: p.cs.fgSurfaceVariant; font.pixelSize: 13; bottomPadding: 10
        }
        Row {
            spacing: 10
            bottomPadding: 10
            Repeater {
                model: [{ k: "desktop", name: Backend.accent.label, c: Backend.accent.color }, { k: "violet", name: "Violet", c: "#6f19ff" },
                        { k: "teal", name: "Teal", c: "#00696e" }, { k: "amber", name: "Amber", c: "#805600" }, { k: "rose", name: "Rose", c: "#bb0055" }]
                delegate: Item {
                    id: sw
                    required property var modelData
                    readonly property bool on: (p.s.accent || "violet") === modelData.k
                    width: 44; height: 44
                    activeFocusOnTab: true
                    Accessible.role: Accessible.RadioButton
                    Accessible.name: modelData.name
                    Accessible.checked: on
                    Keys.onPressed: (e) => { if (e.key === Qt.Key_Space || e.key === Qt.Key_Return) { Backend.saveSetting("accent", modelData.k); e.accepted = true } }
                    Rectangle {
                        anchors.fill: parent
                        radius: sw.on ? Theme.md : width / 2
                        Behavior on radius { NumberAnimation { duration: Theme.fastSpatial; easing.type: Easing.OutBack; easing.overshoot: Theme.fastOvershoot } }
                        color: sw.modelData.c !== "" ? sw.modelData.c : "transparent"
                        // the accent swatch is marked with the desktop icon, so it reads as "follow the desktop"
                        Icon {
                            anchors.centerIn: parent
                            visible: sw.on || sw.modelData.k === "desktop"
                            icon: sw.on ? Icons.check : Icons.computer
                            size: 22
                            color: Qt.colorEqual(sw.modelData.c, "transparent") ? "white"
                                 : (Qt.color(sw.modelData.c).hslLightness > .6 ? "#1d1b20" : "white")
                        }
                    }
                    Rectangle {
                        anchors.fill: parent; anchors.margins: -4
                        radius: sw.on ? Theme.md + 4 : width / 2
                        color: "transparent"; border.width: 2
                        border.color: sw.activeFocus ? p.cs.secondary : sw.on ? p.cs.fgSurface : "transparent"
                    }
                    MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: Backend.saveSetting("accent", sw.modelData.k) }
                }
            }
        }
        Text {
            readonly property string k: p.s.accent || "violet"
            text: k === "desktop" ? Backend.accent.label + " · " + Backend.accent.color
                : k.charAt(0).toUpperCase() + k.slice(1)
            color: p.cs.fgSurfaceVariant
            font.pixelSize: 13
            bottomPadding: 16
        }
    }

    Item { width: 1; height: 16 }
    Group {
        icon: Icons.security
        title: "Safety and history"
        SettingRow {
            title: "Back up before every import"
            note: "Saved in the profile folder under zen_tab_sync_backups."
            Row {
                spacing: 6
                anchors.verticalCenter: parent.verticalCenter
                Icon { icon: Icons.lock; size: 16; color: p.cs.fgSurfaceVariant; anchors.verticalCenter: parent.verticalCenter }
                Text { text: "Always on"; color: p.cs.fgSurfaceVariant; font.pixelSize: 13; font.weight: Font.DemiBold; anchors.verticalCenter: parent.verticalCenter }
            }
            MSwitch { checked: true; enabled_: false; anchors.verticalCenter: parent.verticalCenter }
        }
        SettingRow {
            title: "Open Zen after importing"
            note: "Starts Zen as soon as the files are in place."
            MSwitch {
                objectName: "openAfter"
                checked: !!p.s.open_zen_after_import
                anchors.verticalCenter: parent.verticalCenter
                onToggled: (on) => Backend.saveSetting("open_zen_after_import", on)
            }
        }
        SettingRow {
            title: "Sync mods and settings"
            note: "Zen mods, preferences and extension settings. Password managers and VPNs are left out. Only the latest export holds them, not history."
            MSwitch {
                objectName: "syncSettings"
                checked: p.s.sync_settings !== false
                anchors.verticalCenter: parent.verticalCenter
                onToggled: (on) => Backend.saveSetting("sync_settings", on)
            }
        }
        SettingRow {
            title: "Keep export history"
            note: "Each export is also copied to the drive's history folder."
            MSwitch {
                checked: p.s.keep_history !== false
                anchors.verticalCenter: parent.verticalCenter
                onToggled: (on) => Backend.saveSetting("keep_history", on)
            }
        }
        Item {
            visible: p.s.keep_history !== false
            width: parent.width
            height: keepCol.implicitHeight + 24
            Column {
                id: keepCol
                y: 8
                width: parent.width
                spacing: 8
                Item {
                    width: parent.width; height: Math.max(keepTexts.implicitHeight, 36)
                    Column {
                        id: keepTexts
                        anchors.left: parent.left; anchors.right: valPill.left; anchors.rightMargin: 16
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: 2
                        Text { text: "Exports to keep"; color: p.cs.fgSurface; font.pixelSize: 15; font.weight: Font.DemiBold }
                        Text { width: parent.width; wrapMode: Text.Wrap; text: "Older ones are deleted from the drive after each export."; color: p.cs.fgSurfaceVariant; font.pixelSize: 13 }
                    }
                    Rectangle { // the value, dark on tonal and large enough to read
                        id: valPill
                        objectName: "keepValue"
                        anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                        width: Math.max(56, valText.implicitWidth + 28); height: 36; radius: 18
                        color: p.cs.primaryContainer
                        Text {
                            id: valText
                            anchors.centerIn: parent
                            text: keep.value
                            color: p.cs.fgPrimaryContainer
                            font.pixelSize: 16; font.weight: Font.Bold; font.features: { "tnum": 1 }
                        }
                    }
                }
                MSlider {
                    id: keep
                    width: parent.width
                    from: 5; to: 100; stepSize: 5
                    value: p.s.history_keep || 20
                    Accessible.name: "Exports to keep"
                    onMoved: (v) => { value = v; saveKeep.restart() }
                    Timer { id: saveKeep; interval: 450; onTriggered: Backend.saveSetting("history_keep", keep.value) }
                }
            }
        }
    }

    Item { width: 1; height: 16 }
    Group {
        icon: Icons.info
        title: "About"
        SettingRow {
            title: "Zen Tab Sync " + Backend.version
            note: "Copies Zen's tabs, mods and settings between Fedora and Windows through a shared drive. Cookies, logins, history and the extensions themselves are not synced."
        }
        Text { text: "Command line"; color: p.cs.fgSurface; font.pixelSize: 15; font.weight: Font.DemiBold; topPadding: 6 }
        Text { text: "Same Export and Import, for scripts."; color: p.cs.fgSurfaceVariant; font.pixelSize: 13; bottomPadding: 10 }
        Rectangle {
            width: Math.min(parent.width, cli.implicitWidth + 14 + 44)
            height: 44
            radius: Theme.md
            color: p.cs.surfaceContainerHigh
            Text {
                id: cli
                x: 14; anchors.verticalCenter: parent.verticalCenter
                width: parent.width - 14 - 44
                elide: Text.ElideMiddle
                text: Backend.cliCommand
                color: p.cs.fgSurface
                font.family: "monospace"; font.pixelSize: 13
            }
            IconButton {
                anchors.right: parent.right; anchors.rightMargin: 4; anchors.verticalCenter: parent.verticalCenter
                w: 36; h: 36; icon: Icons.contentCopy; iconSize: 18; tip: "Copy command"
                onClicked: Backend.copyText(Backend.cliCommand)
            }
        }
        Item { width: 1; height: 8 }
    }
}
