import QtQuick
import M3E

// The Sync page: a hero card that says what to do (Export is always the default), status chips, and a comparison
// of this PC and the shared drive, workspace by workspace.
PageScroll {
    id: p
    readonly property var st: Backend.state
    readonly property var phase: Backend.phase
    readonly property string busy: Backend.busy
    readonly property var local: st.local || null
    readonly property var drive: st.drive || null
    readonly property bool loaded: st.checkedAt !== undefined
    readonly property bool zenOpen: !!st.zen_running
    readonly property string syncError: st.sync_dir_error || ""
    readonly property string unmounted: st.unmounted || ""
    readonly property string profileError: st.profile_dir_error || ""
    readonly property bool driveOk: loaded && syncError === ""
    readonly property bool inSync: !!st.in_sync
    property string diffDir: "export"
    readonly property var cs: Theme.scheme

    function n(x, word) { return x + " " + word + (x === 1 ? "" : "s") }
    function tabs(x) { return n(x, "tab") }

    // ── what the hero says and offers ──
    readonly property var hero: {
        const L = local, D = drive, ph = phase || {}
        const exp = { id: "export", kind: "filled", size: "lg", icon: Icons.upload, text: "Export " + (L ? tabs(L.tabs) : ""), isDefault: true }
        const imp = { id: "import", kind: "tonal", size: "lg", icon: Icons.download, text: "Import " + (D ? tabs(D.tabs) : "") }
        if (!loaded)
            return { tone: "busy", h: "Checking…", p: "Looking at Zen and the shared drive.", acts: [] }
        if (busy !== "") {
            const from = D ? D.osLabel : "the drive"
            const h = busy === "export" ? "Exporting to the shared drive…"
                    : busy === "import" ? "Importing from " + from + "…"
                    : busy === "undo" ? "Putting back the tabs from before…" : "Restoring…"
            const t = busy === "export" ? "Copying Zen's session files to the drive" + (p.app.settings.keep_history ? " and saving a copy in History." : ".")
                    : "Backing up the session files here first, then copying the new ones in."
            return { tone: "busy", h: h, p: t, acts: [] }
        }
        if (ph.kind === "export")
            return { tone: "success", shape: "flower", icon: Icons.check, h: "The drive is up to date",
                     p: (ph.skipped ? "Mods and settings were not exported. " : "") + "It now holds the " + tabs(ph.tabs) + " from this PC. Next time you're on " + p.app.otherOs + ", open Zen Tab Sync there and click Import.",
                     acts: [{ id: "export", kind: "outlined", icon: Icons.upload, text: "Export again" }] }
        if (ph.kind === "import" || ph.kind === "restore-export" || ph.kind === "restore-backup")
            return { tone: "success", shape: "flower", icon: Icons.check,
                     h: ph.kind === "import" ? tabs(L ? L.tabs : ph.tabs) + " imported from " + ph.from : "Tabs restored",
                     p: "Open Zen to pick up where you left off. The " + tabs(ph.before) + " that were here before are saved as a backup.",
                     acts: [{ id: "openzen", kind: "filled", icon: Icons.openInNew, text: "Open Zen" },
                            { id: "undo", kind: "tonal", icon: Icons.undo, text: ph.kind === "import" ? "Undo import" : "Undo restore" }] }
        if (zenOpen)
            return { tone: "error", shape: "clover", icon: Icons.pause, h: "Quit Zen to sync",
                     p: "Zen rewrites its session files while it runs, so a copy taken now could be half-written. This page checks again every 4 seconds and updates when Zen is closed.",
                     acts: [{ id: "export", kind: "tonal", icon: Icons.upload, text: "Export" },
                            { id: "import", kind: "tonal", icon: Icons.download, text: "Import" }] }
        if (unmounted !== "")
            return { tone: "error", shape: "clover", icon: Icons.storage, h: "The shared drive isn't mounted",
                     p: unmounted + " is an empty folder on this disk right now. Anything written there would never reach " + p.app.otherOs + ". Mount the drive, then check again.",
                     cmd: "sudo mount " + unmounted,
                     acts: [{ id: "recheck", kind: "filled", icon: Icons.refresh, text: "Check again" },
                            { id: "settings", kind: "tonal", icon: Icons.folderOpen, text: "Change sync folder" }] }
        if (syncError !== "")
            return { tone: "error", shape: "clover", icon: Icons.storage, h: "Can't reach the sync folder", p: syncError,
                     acts: [{ id: "recheck", kind: "filled", icon: Icons.refresh, text: "Check again" },
                            { id: "settings", kind: "tonal", icon: Icons.folderOpen, text: "Change sync folder" }] }
        if (profileError !== "" || !L)
            return { tone: "error", shape: "clover", icon: Icons.folder, h: "Couldn't find Zen's profile",
                     p: (profileError || "Zen's session file isn't in the profile folder.") + " In Zen, about:support shows it under Profile Folder.",
                     acts: [{ id: "settings", kind: "filled", icon: Icons.settings, text: "Open Settings" }] }
        if (!D)
            return { tone: "tertiary", shape: "penta", icon: Icons.flag, h: "Make your first export",
                     p: "Nothing is on the shared drive yet. Export the " + tabs(L.tabs) + " here, then boot " + p.app.otherOs + " and click Import there.",
                     acts: [exp] }
        if (inSync)
            return { tone: "success", shape: "flower", icon: Icons.check, h: "Zen here matches the drive",
                     p: "Both have the same " + tabs(L.tabs) + ", exported " + D.whenShort + " from " + (D.fromHere ? "this PC" : D.osLabel) + ".",
                     acts: [{ id: "export", kind: "outlined", icon: Icons.upload, text: "Export again", isDefault: true }] }
        if (st.settings_pending)
            return { tone: "primary", shape: "sunny", icon: Icons.download, h: "The drive has settings to import",
                     p: "The tabs match, but this Zen doesn't have the mods and settings exported " + D.whenShort + " from " + (D.fromHere ? "this PC" : D.osLabel) + ". Import to get them, or export to replace them with what's here.",
                     acts: [exp, imp] }
        if (st.drive_newer)
            return { tone: "primary", shape: "sunny", icon: Icons.upload, h: "Export to the shared drive",
                     p: "Heads up: " + D.osLabel + " exported " + tabs(D.tabs) + " " + D.whenShort + ", after Zen last saved here. Exporting replaces them on the drive (they stay in History). To pick up " + D.osLabel + "'s tabs, import instead.",
                     acts: [exp, imp] }
        return { tone: "primary", shape: "sunny", icon: Icons.upload, h: "Export to the shared drive",
                 p: D.fromHere ? "The drive has this PC's export from " + D.whenShort + ". Zen has changed since, so export to bring it up to date."
                               : "Zen here changed after the last export from " + D.osLabel + " (" + D.whenShort + "). Export so " + p.app.otherOs + " gets these " + tabs(L.tabs) + ".",
                 acts: [exp, imp] }
    }

    function runDefault() {
        for (const a of hero.acts) if (a.isDefault) { act(a.id); return }
    }
    function act(id) {
        if (id === "export") Backend.exportNow()
        else if (id === "import") confirmImport()
        else if (id === "openzen") Backend.openZen()
        else if (id === "undo") Backend.undoLast()
        else if (id === "recheck") Backend.refresh()
        else if (id === "settings") p.app.go("settings")
    }
    function confirmImport() {
        // Zen open or the drive missing: let the core refuse with its own message
        if (zenOpen || !drive || !local) { Backend.importNow(); return }
        const gone = rows("import").filter(r => r.cls === "gone")
        const items = [{ icon: Icons.archive, text: "The " + tabs(local.tabs) + " here are backed up first. You can undo from the message that follows, or from History." }]
        if (drive.settings)
            items.push({ icon: Icons.settings, text: "Mods and settings here are replaced too, and backed up: " + drive.settings + "." })
        for (const g of gone) items.push({ icon: Icons.warning, bad: true, text: g.name + " (" + tabs(g.here) + ") isn't in the export, so it won't be in Zen afterwards." })
        p.app.confirm({ icon: Icons.download, headline: "Replace the tabs in this Zen?",
                        text: "Zen here gets the " + tabs(drive.tabs) + " " + (drive.fromHere ? "this PC" : drive.osLabel) + " exported " + drive.whenShort + ".",
                        items: items, ok: "Import " + tabs(drive.tabs), okIcon: Icons.download, onOk: () => Backend.importNow() })
    }

    // ── the workspace table: one row per workspace on either side ──
    function rows(dir) {
        if (!local || !drive) return []
        const here = {}, there = {}, names = [], icons = {}
        for (const s of local.spaces) { here[s.name] = s.tabs; icons[s.name] = s; if (names.indexOf(s.name) < 0) names.push(s.name) }
        for (const s of drive.spaces) { there[s.name] = s.tabs; if (!icons[s.name]) icons[s.name] = s; if (names.indexOf(s.name) < 0) names.push(s.name) }
        return names.map(nm => {
            const h = here[nm], d = there[nm]
            let cls = "same", txt = "No change"
            const delta = (x) => (x > 0 ? "+" : "−") + Math.abs(x) + (Math.abs(x) === 1 ? " tab" : " tabs")
            if (dir === "import") {
                if (h === undefined) { cls = "new"; txt = "New here" }
                else if (d === undefined) { cls = "gone"; txt = "Removed here" }
                else if (d !== h) { cls = d > h ? "up" : "down"; txt = delta(d - h) }
            } else if (dir === "export") {
                if (d === undefined) { cls = "new"; txt = "New on drive" }
                else if (h === undefined) { cls = "gone"; txt = "Removed on drive" }
                else if (d !== h) { cls = h > d ? "up" : "down"; txt = delta(h - d) }
            }
            return { name: nm, iconKind: icons[nm].iconKind, icon: icons[nm].icon,
                     here: h === undefined ? null : h, there: d === undefined ? null : d, cls: cls, txt: txt }
        })
    }
    readonly property bool canPreview: driveOk && !!local && !!drive && !inSync && busy === "" && !phase.kind
    readonly property string dir: canPreview ? diffDir : "same"
    readonly property var tableRows: driveOk ? rows(dir) : []

    // ── hero ──
    Rectangle {
        id: heroCard
        objectName: "hero"
        readonly property string tone: p.hero.tone
        readonly property color bg: tone === "primary" ? p.cs.primaryContainer : tone === "tertiary" ? p.cs.tertiaryContainer
                                  : tone === "error" ? p.cs.errorContainer : tone === "success" ? p.cs.successContainer : p.cs.surfaceContainerHigh
        readonly property color fg: tone === "primary" ? p.cs.fgPrimaryContainer : tone === "tertiary" ? p.cs.fgTertiaryContainer
                                  : tone === "error" ? p.cs.fgErrorContainer : tone === "success" ? p.cs.fgSuccessContainer : p.cs.fgSurface
        readonly property color shapeColor: tone === "tertiary" ? p.cs.tertiary : tone === "error" ? p.cs.error : tone === "success" ? p.cs.success : p.cs.primary
        readonly property color shapeFg: tone === "tertiary" ? p.cs.fgTertiary : tone === "error" ? p.cs.fgError : tone === "success" ? p.cs.successContainer : p.cs.fgPrimary
        readonly property bool stacked: width < 520
        width: parent.width
        height: stacked ? heroBody.y + heroBody.implicitHeight + 24 : Math.max(heroBody.implicitHeight + 56, 176)
        radius: p.app.narrow ? Theme.xl : Theme.xxl
        color: bg
        Behavior on color { ColorAnimation { duration: Theme.effects } }
        Behavior on height { NumberAnimation { duration: Theme.spatial; easing.type: Easing.OutBack; easing.overshoot: Theme.overshoot } }
        transform: Translate { id: shakeX }
        SequentialAnimation {
            id: shake
            NumberAnimation { target: shakeX; property: "x"; to: -8; duration: 60 }
            NumberAnimation { target: shakeX; property: "x"; to: 8; duration: 90 }
            NumberAnimation { target: shakeX; property: "x"; to: -5; duration: 90 }
            NumberAnimation { target: shakeX; property: "x"; to: 3; duration: 80 }
            NumberAnimation { target: shakeX; property: "x"; to: 0; duration: 100 }
        }
        Connections { target: p.app; function onRefused() { if (p.visible) shake.restart() } }

        Item {
            id: badge
            width: heroCard.stacked ? 88 : 120; height: width
            x: heroCard.stacked ? 24 : 28
            y: heroCard.stacked ? 24 : (heroCard.height - height) / 2
            ShapeBadge {
                anchors.fill: parent
                size: parent.width
                visible: p.hero.tone !== "busy"
                shape: p.hero.shape || "cookie8"
                icon: p.hero.icon || ""
                color: heroCard.shapeColor
                iconColor: heroCard.shapeFg
            }
            LoadingShape { anchors.centerIn: parent; size: parent.width * .8; visible: p.hero.tone === "busy" }
        }
        Column {
            id: heroBody
            x: heroCard.stacked ? 24 : badge.x + badge.width + 28
            y: heroCard.stacked ? badge.y + badge.height + 16 : 28
            width: heroCard.width - x - (heroCard.stacked ? 24 : 32)
            spacing: 8
            Text {
                width: parent.width
                text: p.hero.h
                color: heroCard.fg
                wrapMode: Text.Wrap
                font.pixelSize: heroCard.stacked ? 24 : 30
                font.weight: Font.ExtraBold
                font.letterSpacing: -0.5
                lineHeight: 1.1
            }
            Text {
                width: Math.min(parent.width, 520)
                text: p.hero.p
                color: heroCard.fg
                opacity: .92
                wrapMode: Text.Wrap
                font.pixelSize: 15
                lineHeight: 1.2
            }
            Rectangle { // a command to copy (mount the drive)
                visible: !!p.hero.cmd
                width: Math.min(parent.width, cmdText.implicitWidth + 14 + 44)
                height: 44
                radius: Theme.md
                color: Theme.alpha(heroCard.fg, .09)
                Text {
                    id: cmdText
                    x: 14; anchors.verticalCenter: parent.verticalCenter
                    width: parent.width - 14 - 44
                    elide: Text.ElideRight
                    text: p.hero.cmd || ""
                    color: heroCard.fg
                    font.family: "monospace"; font.pixelSize: 13
                }
                IconButton {
                    anchors.right: parent.right; anchors.rightMargin: 4; anchors.verticalCenter: parent.verticalCenter
                    w: 36; h: 36; icon: Icons.contentCopy; iconSize: 18; fg: heroCard.fg; tip: "Copy command"
                    onClicked: Backend.copyText(p.hero.cmd)
                }
            }
            Item { width: 1; height: 12; visible: p.hero.acts.length > 0 }
            Flow {
                width: parent.width
                spacing: 10
                visible: p.hero.acts.length > 0
                Repeater {
                    model: p.hero.acts
                    delegate: PillButton {
                        required property var modelData
                        objectName: "act-" + modelData.id
                        kind: modelData.kind
                        size: modelData.size || "md"
                        icon: modelData.icon
                        text: modelData.text
                        // on a colored hero, tonal buttons take the hero's own color; filled ones its accent
                        bg: kind === "tonal" ? Theme.alpha(heroCard.fg, .10)
                          : kind === "filled" ? (heroCard.tone === "error" ? p.cs.error : heroCard.tone === "success" ? p.cs.success : p.cs.primary)
                          : "transparent"
                        fg: kind === "tonal" || kind === "outlined" ? heroCard.fg
                          : heroCard.tone === "error" ? p.cs.fgError : heroCard.tone === "success" ? p.cs.successContainer : p.cs.fgPrimary
                        onClicked: p.act(modelData.id)
                    }
                }
            }
        }
    }

    // ── status chips ──
    Item { width: 1; height: 14 }
    Flow {
        width: parent.width
        spacing: 8
        visible: p.loaded
        Chip {
            tone: p.zenOpen ? "error" : "success"
            pulse: p.zenOpen
            icon: Icons.checkCircle
            text: p.zenOpen ? "Zen is open" : "Zen is closed"
        }
        Chip {
            tone: p.syncError !== "" ? "error" : "plain"
            icon: p.syncError !== "" ? Icons.error : Icons.storage
            text: p.unmounted !== "" ? p.unmounted + " not mounted"
                : p.syncError !== "" ? "Sync folder unavailable"
                : p.st.mount_point ? p.st.mount_point + " mounted" : "Sync folder ready"
        }
        Chip {
            id: checked
            property int ago: 0
            text: ago < 2 ? "Checked just now" : "Checked " + ago + " s ago"
            Timer {
                interval: 1000; repeat: true; running: p.visible
                onTriggered: checked.ago = Math.round(Date.now() / 1000 - (Backend.checkedAt || 0))
            }
            Connections { target: Backend; function onCheckedChanged() { checked.ago = 0 } }
        }
    }

    // ── compare card ──
    Item { width: 1; height: 16 }
    Rectangle {
        id: card
        visible: p.loaded && !!p.local
        width: parent.width
        height: cardCol.implicitHeight + 44
        radius: Theme.xl
        color: p.cs.surfaceContainerLow
        Column {
            id: cardCol
            x: p.app.narrow ? 16 : 24; y: 22
            width: card.width - 2 * x
            spacing: 14
            Item {
                width: parent.width; height: 32
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: "What's on each side"
                    color: p.cs.fgSurface
                    font.pixelSize: 16; font.weight: Font.Bold
                }
                ConnectedButtonGroup {
                    visible: p.canPreview
                    anchors.right: parent.right
                    h: 32
                    segments: [{ value: "export", label: "Export", icon: Icons.upload }, { value: "import", label: "Import", icon: Icons.download }]
                    selected: p.diffDir
                    onChanged: (v) => p.diffDir = v
                }
            }
            Grid {
                id: cmp
                width: parent.width
                columns: p.app.narrow ? 1 : 3
                columnSpacing: 12
                rowSpacing: 8
                readonly property real sideW: p.app.narrow ? width : (width - flow.width - 2 * columnSpacing) / 2
                readonly property real sideH: p.app.narrow ? -1 : Math.max(sideHere.implicitHeight, sideDrive.implicitHeight, 132)
                Side {
                    id: sideHere
                    width: cmp.sideW; height: cmp.sideH < 0 ? implicitHeight : cmp.sideH
                    cs: p.cs
                    narrow: p.app.narrow
                    icon: p.st.os === "Windows" ? Icons.desktopWindows : Icons.computer
                    who: "This PC · " + Backend.osLabel
                    data_: p.local
                    dest: p.dir === "import"
                }
                Item {
                    id: flow
                    width: p.app.narrow ? cmp.width : 48; height: p.app.narrow ? 40 : cmp.sideH
                    Rectangle {
                        anchors.centerIn: parent
                        width: p.app.narrow ? 40 : 48; height: width; radius: width / 2
                        color: p.dir === "same" ? p.cs.surfaceContainerHigh : p.cs.secondaryContainer
                        Icon {
                            anchors.centerIn: parent
                            icon: p.dir === "import" ? Icons.arrowBack : p.dir === "export" ? Icons.arrowForward : Icons.syncAlt
                            size: p.app.narrow ? 22 : 26
                            rotation: p.app.narrow && p.dir !== "same" ? 90 : 0
                            color: p.dir === "same" ? p.cs.fgSurfaceVariant : p.cs.fgSecondaryContainer
                        }
                    }
                }
                Side {
                    id: sideDrive
                    width: cmp.sideW; height: cmp.sideH < 0 ? implicitHeight : cmp.sideH
                    cs: p.cs
                    narrow: p.app.narrow
                    icon: Icons.storage
                    who: p.drive ? "Shared drive · from " + (p.drive.fromHere ? "this PC" : p.drive.osLabel) : "Shared drive"
                    data_: p.driveOk ? p.drive : null
                    empty: !p.driveOk ? (p.unmounted !== "" ? "Not mounted" : "Unavailable") : !p.drive ? "Empty" : ""
                    emptyNote: !p.driveOk || !p.drive ? (!p.driveOk ? p.st.sync_dir || "" : "No export in " + (p.st.sync_dir || "") + " yet") : ""
                    dest: p.dir === "export"
                }
            }

            // workspaces
            Column {
                id: table
                visible: p.tableRows.length > 0
                width: parent.width
                readonly property real numW: p.app.narrow ? 36 : 56
                readonly property real deltaW: p.app.narrow ? 104 : 128
                readonly property real gap: 12
                Item { width: 1; height: 4 }
                Item {
                    width: parent.width; height: 24
                    Repeater {
                        model: [
                            { t: "Workspace", x: 0, w: table.width - 2 * table.numW - table.deltaW - 3 * table.gap, a: Text.AlignLeft },
                            { t: "Here", x: table.width - table.deltaW - 2 * table.numW - 2 * table.gap, w: table.numW, a: Text.AlignRight },
                            { t: "Drive", x: table.width - table.deltaW - table.numW - table.gap, w: table.numW, a: Text.AlignRight },
                            { t: p.dir === "import" ? "If you import" : p.dir === "export" ? "If you export" : "Compared", x: table.width - table.deltaW, w: table.deltaW, a: Text.AlignRight }
                        ]
                        delegate: Text {
                            required property var modelData
                            x: modelData.x; width: modelData.w
                            text: modelData.t.toUpperCase()
                            horizontalAlignment: modelData.a
                            elide: Text.ElideRight
                            color: p.cs.fgSurfaceVariant
                            font.pixelSize: 11; font.weight: Font.Bold; font.letterSpacing: 0.8
                        }
                    }
                }
                Repeater {
                    model: p.tableRows
                    delegate: Item {
                        id: wsRow
                        required property var modelData
                        width: table.width; height: 50
                        Rectangle { width: parent.width; height: 1; color: p.cs.outlineVariant }
                        Row {
                            anchors.verticalCenter: parent.verticalCenter
                            width: table.width - 2 * table.numW - table.deltaW - 3 * table.gap
                            spacing: 10
                            Rectangle {
                                width: 30; height: 30; radius: Theme.sm
                                color: p.cs.surfaceContainerHigh
                                Text {
                                    anchors.centerIn: parent
                                    visible: wsRow.modelData.iconKind !== "glyph"
                                    text: wsRow.modelData.icon
                                    color: p.cs.fgSurfaceVariant
                                    font.pixelSize: wsRow.modelData.iconKind === "emoji" ? 16 : 13
                                    font.weight: Font.Bold
                                }
                                Icon {
                                    anchors.centerIn: parent
                                    visible: wsRow.modelData.iconKind === "glyph"
                                    icon: wsRow.modelData.icon; size: 18; color: p.cs.fgSurfaceVariant
                                }
                            }
                            Text {
                                width: parent.width - 40
                                anchors.verticalCenter: parent.verticalCenter
                                text: wsRow.modelData.name
                                elide: Text.ElideRight
                                color: p.cs.fgSurface
                                font.pixelSize: 14; font.weight: Font.DemiBold
                            }
                        }
                        Text {
                            x: table.width - table.deltaW - 2 * table.numW - 2 * table.gap; width: table.numW
                            anchors.verticalCenter: parent.verticalCenter
                            horizontalAlignment: Text.AlignRight
                            text: wsRow.modelData.here === null ? "–" : wsRow.modelData.here
                            color: wsRow.modelData.here === null ? p.cs.fgSurfaceVariant : p.cs.fgSurface
                            font.pixelSize: 14; font.features: { "tnum": 1 }
                        }
                        Text {
                            x: table.width - table.deltaW - table.numW - table.gap; width: table.numW
                            anchors.verticalCenter: parent.verticalCenter
                            horizontalAlignment: Text.AlignRight
                            text: wsRow.modelData.there === null ? "–" : wsRow.modelData.there
                            color: wsRow.modelData.there === null ? p.cs.fgSurfaceVariant : p.cs.fgSurface
                            font.pixelSize: 14; font.features: { "tnum": 1 }
                        }
                        Rectangle {
                            readonly property string cls: wsRow.modelData.cls
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            width: Math.min(table.deltaW, deltaText.implicitWidth + 18); height: 24; radius: 12
                            color: cls === "up" ? p.cs.primaryContainer : cls === "down" ? p.cs.secondaryContainer
                                 : cls === "new" ? p.cs.tertiaryContainer : cls === "gone" ? p.cs.errorContainer : "transparent"
                            Text {
                                id: deltaText
                                anchors.centerIn: parent
                                width: Math.min(implicitWidth, table.deltaW - 18)
                                elide: Text.ElideRight
                                text: wsRow.modelData.txt
                                color: parent.cls === "up" ? p.cs.fgPrimaryContainer : parent.cls === "down" ? p.cs.fgSecondaryContainer
                                     : parent.cls === "new" ? p.cs.fgTertiaryContainer : parent.cls === "gone" ? p.cs.fgErrorContainer : p.cs.fgSurfaceVariant
                                font.pixelSize: 12; font.weight: Font.Bold
                            }
                        }
                    }
                }
            }
            Rectangle { // what an import would drop
                readonly property var gone: p.dir === "import" ? p.tableRows.filter(r => r.cls === "gone") : []
                visible: gone.length > 0
                width: parent.width
                height: warnRow.implicitHeight + 24
                radius: Theme.lg
                color: p.cs.errorContainer
                Row {
                    id: warnRow
                    x: 14; y: 12; width: parent.width - 28
                    spacing: 10
                    Icon { icon: Icons.warning; size: 20; color: p.cs.fgErrorContainer }
                    Text {
                        width: parent.width - 30
                        wrapMode: Text.Wrap
                        textFormat: Text.StyledText
                        color: p.cs.fgErrorContainer
                        font.pixelSize: 13
                        text: {
                            const g = parent.parent.gone
                            const names = g.map(r => "<b>" + r.name.replace(/&/g, "&amp;").replace(/</g, "&lt;") + "</b>").join(", ")
                            const total = g.reduce((s, r) => s + (r.here || 0), 0)
                            return names + " (" + p.tabs(total) + ") only " + (g.length === 1 ? "exists" : "exist") + " here and won't be in Zen after the import. " + (g.length === 1 ? "It stays" : "They stay") + " in the backup."
                        }
                    }
                }
            }
        }
    }
}
