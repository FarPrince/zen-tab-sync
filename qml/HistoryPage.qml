import QtQuick
import M3E

// History: the exports kept on the drive, and the backups taken on this PC before each import or restore. Any of
// them can be put back into Zen (after a fresh backup of what's there now).
PageScroll {
    id: p
    readonly property var cs: Theme.scheme
    readonly property var st: Backend.state
    property string tab: "exports"
    readonly property bool showExports: tab === "exports"
    readonly property var items: showExports ? Backend.exports : Backend.backups
    readonly property bool driveOk: !st.sync_dir_error

    function n(x, word) { return x + " " + word + (x === 1 ? "" : "s") }
    function dayOf(epoch) {
        const d = new Date(epoch * 1000), now = new Date()
        const start = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime()
        const days = Math.round((start(now) - start(d)) / 86400000)
        if (days === 0) return "Today"
        if (days === 1) return "Yesterday"
        if (days > 1 && days < 7) return Qt.formatDate(d, "dddd, MMM d")
        return Qt.formatDate(d, d.getFullYear() === now.getFullYear() ? "dddd, MMM d" : "MMM d, yyyy")
    }
    function timeOf(epoch) { return Qt.formatTime(new Date(epoch * 1000), "HH:mm") }
    function sourceName(src) { return src.os_label || src.os || "" }
    function title(it) {
        if (showExports) return (it.os_label || it.os) + " · " + it.host
        if (it.reason === "restore-export") return "Before restoring an export"
        if (it.reason === "restore-backup") return "Before restoring a backup"
        return sourceName(it.source) ? "Before importing from " + sourceName(it.source) : "Before an import"
    }
    function subtitle(it) {
        const s = it.summary
        if (!s) return "Counting tabs…"
        const base = n(s.tabs, "tab") + " · " + (showExports ? s.pinned + " pinned · " : "") + n(s.workspaces, "workspace")
        return showExports ? base : base + (it.has_settings ? " · with settings" : "") + " · zen_tab_sync_backups"
    }
    function restore(it) {
        const s = it.summary
        const tabs = s ? "the " + n(s.tabs, "tab") : "the tabs"
        const when = dayOf(it.epoch)
        const whenText = (when === "Today" || when === "Yesterday" ? when.toLowerCase() : "on " + when) + " at " + timeOf(it.epoch)
        const what = showExports ? tabs + " " + (it.os_label || it.os) + " exported " + whenText
                                 : tabs + " that were here " + (it.reason === "import" ? "before the import " : "") + whenText
        const name = it.name, exp = showExports
        p.app.confirm({ icon: Icons.restore, headline: "Restore this set of tabs?",
                        text: "Zen here gets " + what + ".",
                        items: [{ icon: Icons.archive, text: "The tabs in Zen right now are backed up first." }],
                        option: !exp && it.has_settings ? "Also put back the mods and settings from then" : "",
                        ok: "Restore", okIcon: Icons.restore,
                        onOk: (withSettings) => exp ? Backend.restoreExport(name) : Backend.restoreBackup(name, withSettings) })
    }
    // the export that's in sync/latest: same stamp, host and OS as latest/manifest.json
    function isLatest(it) {
        const m = st.latest_export
        return !!m && it.name.indexOf(m.exported_at) === 0 && it.host === m.host && it.os === m.os
    }
    // [{day, rows: [...]}] for the list
    readonly property var groups: {
        const out = []
        for (let i = 0; i < items.length; i++) {
            const it = items[i], day = dayOf(it.epoch)
            if (!out.length || out[out.length - 1].day !== day) out.push({ day: day, rows: [] })
            out[out.length - 1].rows.push(Object.assign({ latest: showExports && isLatest(it) }, it))
        }
        return out
    }

    Text {
        text: "History"
        color: p.cs.fgSurface
        font.pixelSize: 32; font.weight: Font.ExtraBold; font.letterSpacing: -0.5
    }
    Text {
        width: parent.width
        topPadding: 4; bottomPadding: 22
        wrapMode: Text.Wrap
        text: p.showExports ? "Every export is also saved on the drive with its date and the PC it came from."
                            : "Before each import or restore, the tabs that were in Zen here are saved first."
        color: p.cs.fgSurfaceVariant
        font.pixelSize: 14
    }
    Flow {
        width: parent.width
        spacing: 12
        ConnectedButtonGroup {
            h: 40
            segments: [{ value: "exports", label: "Exports on the drive", icon: Icons.storage },
                       { value: "backups", label: "Backups on this PC", icon: Icons.archive }]
            selected: p.tab
            onChanged: (v) => p.tab = v
        }
        Row {
            height: 40
            spacing: 6
            Icon { icon: Icons.info; size: 16; color: p.cs.fgSurfaceVariant; anchors.verticalCenter: parent.verticalCenter }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                text: !p.showExports ? "Kept until you delete them"
                    : p.app.settings.keep_history ? "Keeping the last " + p.app.settings.history_keep
                    : "History is off in Settings"
                color: p.cs.fgSurfaceVariant
                font.pixelSize: 13
            }
        }
    }
    Item { width: 1; height: 8 }

    // empty states
    Rectangle {
        readonly property string msg: p.showExports && !p.driveOk ? "The shared drive isn't available."
                                    : p.items.length === 0 ? (p.showExports ? "No exports yet." : "No backups yet.") : ""
        visible: msg !== ""
        width: parent.width
        height: emptyCol.implicitHeight + 44
        radius: Theme.xl
        color: p.cs.surfaceContainerLow
        Column {
            id: emptyCol
            x: 24; y: 22; width: parent.width - 48
            spacing: 6
            Text { text: parent.parent.msg; color: p.cs.fgSurface; font.pixelSize: 15; font.weight: Font.Bold }
            Text {
                width: parent.width
                wrapMode: Text.Wrap
                color: p.cs.fgSurfaceVariant
                font.pixelSize: 14
                text: p.showExports && !p.driveOk ? "Exports live on the drive, so they show up here once " + (p.st.unmounted || "it") + " is mounted."
                    : p.showExports ? "Each export is kept here, newest first, so you can go back to an earlier set of tabs."
                    : "Each import makes one, so an import can always be undone."
            }
        }
    }

    Repeater {
        model: p.groups
        delegate: Column {
            id: grp
            required property var modelData
            width: parent ? parent.width : 0
            Text {
                text: grp.modelData.day
                color: p.cs.fgSurfaceVariant
                font.pixelSize: 13; font.weight: Font.Bold
                leftPadding: 4; topPadding: 18; bottomPadding: 8
            }
            Column {
                width: parent.width
                spacing: 3
                Repeater {
                    model: grp.modelData.rows
                    delegate: Rectangle {
                        id: row
                        required property var modelData
                        required property int index
                        readonly property bool first: index === 0
                        readonly property bool last: index === grp.modelData.rows.length - 1
                        width: parent.width
                        height: p.app.narrow ? 72 : 68
                        topLeftRadius: first ? Theme.lgPlus : Theme.xs
                        topRightRadius: topLeftRadius
                        bottomLeftRadius: last ? Theme.lgPlus : Theme.xs
                        bottomRightRadius: bottomLeftRadius
                        color: p.cs.surfaceContainerLow
                        Rectangle {
                            id: av
                            x: 16; anchors.verticalCenter: parent.verticalCenter
                            width: 40; height: 40; radius: 20
                            color: !p.showExports ? p.cs.tertiaryContainer : row.modelData.os === "Windows" ? p.cs.secondaryContainer : p.cs.primaryContainer
                            Icon {
                                anchors.centerIn: parent
                                icon: !p.showExports ? Icons.archive : row.modelData.os === "Windows" ? Icons.desktopWindows : Icons.computer
                                size: 22
                                color: !p.showExports ? p.cs.fgTertiaryContainer : row.modelData.os === "Windows" ? p.cs.fgSecondaryContainer : p.cs.fgPrimaryContainer
                            }
                        }
                        Column {
                            anchors.left: av.right; anchors.leftMargin: 16
                            anchors.right: tm.left; anchors.rightMargin: 12
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 2
                            Row {
                                width: parent.width
                                spacing: 8
                                Text {
                                    width: Math.min(implicitWidth, parent.width - (pill.visible ? pill.width + 8 : 0))
                                    text: p.title(row.modelData)
                                    elide: Text.ElideRight
                                    color: p.cs.fgSurface
                                    font.pixelSize: 15; font.weight: Font.DemiBold
                                }
                                Rectangle {
                                    id: pill
                                    visible: row.modelData.latest
                                    width: pillText.implicitWidth + 16; height: 20; radius: 10
                                    color: p.cs.primary
                                    anchors.verticalCenter: parent.verticalCenter
                                    Text { id: pillText; anchors.centerIn: parent; text: "Latest"; color: p.cs.fgPrimary; font.pixelSize: 11; font.weight: Font.Bold }
                                }
                            }
                            Text {
                                width: parent.width
                                text: p.subtitle(row.modelData)
                                elide: Text.ElideRight
                                color: p.cs.fgSurfaceVariant
                                font.pixelSize: 13
                            }
                        }
                        Text {
                            id: tm
                            anchors.right: restoreBtn.left; anchors.rightMargin: 8
                            anchors.verticalCenter: parent.verticalCenter
                            text: p.timeOf(row.modelData.epoch)
                            color: p.cs.fgSurfaceVariant
                            font.pixelSize: 13; font.features: { "tnum": 1 }
                        }
                        Item {
                            id: restoreBtn
                            anchors.right: parent.right; anchors.rightMargin: 8
                            anchors.verticalCenter: parent.verticalCenter
                            width: p.app.narrow ? 40 : full.implicitWidth
                            height: 40
                            PillButton { id: full; visible: !p.app.narrow; kind: "text"; icon: Icons.restore; text: "Restore"; onClicked: p.restore(row.modelData) }
                            IconButton { visible: p.app.narrow; icon: Icons.restore; tip: "Restore"; fg: p.cs.primary; onClicked: p.restore(row.modelData) }
                        }
                    }
                }
            }
        }
    }
}
