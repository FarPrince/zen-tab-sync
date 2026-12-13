# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A Python program (`zen_tab_sync.py`, the core and CLI) with a Qt Quick
window (`zen_tab_sync_qt.py` + `qml/`) that copies Zen browser's
tab/workspace state between a Fedora and a Windows install (dual-boot,
same machine) via a shared drive. It works by copying Zen's own
session-state files byte-for-byte (`zen-sessions.jsonlz4` and friends)
rather than reopening a list of URLs, so pinned tabs, nested folders, and
workspace structure survive exactly instead of being flattened.

## Commands

```bash
python3 zen_tab_sync.py                    # launch the Qt Quick window (needs PySide6 6.9+)
python3 zen_tab_sync.py --cli export       # headless: copy local Zen state to the sync folder
python3 zen_tab_sync.py --cli import       # headless: restore Zen state from the sync folder
python3 zen_tab_sync.py --cli status       # headless: print current state, no changes
python3 -m py_compile zen_tab_sync.py zen_tab_sync_qt.py packaging/windows/launcher.py
/usr/lib64/qt6/bin/qmllint -I qml qml/*.qml  # QML syntax/type check
```

The core and CLI are stdlib only; the window needs PySide6 (Fedora:
`python3-pyside6`). There is no test suite. Verify core changes with a
throwaway script that sets `ZEN_TAB_SYNC_HOME` to a scratch folder (so
`CONFIG_PATH` and `sync/` land there, never beside the real script),
points `profile_dir` at a scratch copy of a profile, and monkeypatches
`is_zen_running` (Zen is usually running on the dev machine).

Verify the window off-screen, never against the real profile: build the
same sandbox, then create `QGuiApplication`, `Backend(core, app)` and a
`QQmlApplicationEngine` as `zen_tab_sync_qt.run` does, with
`QT_QPA_PLATFORM=offscreen`, step through states with `QTimer`s (call
`Backend` slots, or invoke page functions such as `syncPage.confirmImport`
through `QMetaObject.invokeMethod`; find items with
`engine.rootObjects()[0].findChild(QObject, "<objectName>")`) and save
`QQuickWindow.grabWindow()` images. The root object comes back as a
`QWindow`: wrap it with `shiboken6.wrapInstance(..., QQuickWindow)` to grab.
Watch `engine.warnings` for QML errors. Synthetic sessions are easy to
make: a mozLz4 file whose LZ4 block is a single literal run is valid.

## Architecture

**Core logic is presentation-agnostic.** `do_export`, `do_import`,
`restore_export`, `restore_backup`, `list_exports`, `list_backups` and
`get_state` contain all the actual behavior —
they return plain dicts on success and raise `RuntimeError` with a
user-facing message on failure. Both the CLI (`run_cli`) and the GUI
(`launch_gui`) are thin wrappers that call these same functions and format
the result differently. When changing behavior, change it once in these
functions; don't duplicate logic into the GUI or CLI layers.

**Config is keyed by OS, in one shared file.** `zen_tab_sync_config.json`
lives next to the script and has top-level sections per `platform.system()`
(`"Linux"` / `"Windows"`). This matters because the whole folder — script,
config, and synced data — is designed to be run in place from the shared
drive on whichever OS is currently booted, so a single config file has to
hold non-conflicting overrides for both OSes at once. See
`get_os_config`/`save_os_config`.

Note this single-file guarantee holds *within one install method*, not
across them: the packaged installs (the RPM, the Windows exe) resolve
`CONFIG_PATH` to a per-user config directory instead of beside the
program, because their own directory either isn't user-writable
(`/usr/share/...` for the RPM) or isn't durable (the Windows launcher's
unpacked app copy in `%LOCALAPPDATA%`, or PyInstaller onefile's temp
extraction dir: that's why the launcher sets `ZEN_TAB_SYNC_HOME` to the
exe's folder — see `SCRIPT_DIR`). If you run both the portable
script from the shared drive *and* an installed copy on the same OS,
they read/write two different config files. This is an accepted
consequence of supporting installed builds, not a bug to "fix" by
unifying them — there's no durable, writable location a packaged build
can assume without knowing where the user put the shared drive.

**The sync folder defaults to `SCRIPT_DIR / "sync"`, not a fixed drive
path.** This is intentional: if the script itself lives on the shared
drive, the data folder naturally travels with it with zero configuration.
`find_sync_dir` only falls back to an absolute path if the user explicitly
overrides it in settings. `_unmounted_ancestor`/`ensure_sync_dir` guard
against a specific footgun: resolving to somewhere like `/mnt/Data` while
that drive isn't actually mounted, which would otherwise silently write
into the empty mountpoint directory on the root filesystem instead of the
real drive.

**Zen's session format is read via a hand-rolled mozLz4/LZ4-block
decoder** (`_lz4_block_decompress`, `read_mozlz4`) instead of the `lz4` pip
package, to keep the whole program dependency-free. This decoder is only
ever used for *reading* (to build the human-readable workspace/tab-count
summary shown in the GUI and `--cli status`) — the actual sync mechanism
never parses or rewrites Zen's session files, it only copies them
byte-for-byte (`atomic_copy`, write-to-temp-then-rename). `read_summary`
and the session digests behind `in_sync` are cached by file mtime and size
(`_FileCache`, thread-safe), since the window polls `get_state` every 4 s. `SYNC_FILES`
lists exactly which files under the Zen profile directory get copied.

**Settings travel beside the tabs, not inside `SYNC_FILES`.**
`export_settings` / `plan_settings_import` handle mods, preferences and
extension data under `latest/settings/`; the manifest's `settings` key is
what says they belong to that export (1.x and 2.0 ignore it and may leave a
stale folder behind). Preferences are merged by name, never copied as a file.
Extension storage folders are named after a per-profile internal id, so an
import carries `extensions.webextensions.uuids` entries over with them.
Never add cookies, logins or `key4.db`; `SKIP_EXTENSIONS` keeps password
managers and VPNs off the drive. `zen_tab_sync_state.json` in the profile
records which export's settings Zen there holds, so `in_sync` covers them.

**Safety checks live in the core functions, not the UI.** Both
`do_export`/`do_import` independently call `is_zen_running()` and refuse to
proceed if Zen is open (Zen periodically rewrites these files while
running). Every write into the profile goes through
`_restore_into_profile`, which backs up the current files first (and
records in `backup.json`, before touching the profile, which files didn't
exist, so restoring that backup removes them: that's how Undo reverses an
import exactly, even one that failed partway). `do_export` deletes
`latest/manifest.json` before copying, so a failed export leaves no export
rather than new files under the old manifest. The GUI's Export/Import buttons are never
truly disabled — clicking always calls the real function and reports
whatever it returns, so the GUI can't get out of sync with the actual
safety check.

**The window is Qt Quick, styled with Material 3 Expressive.**
`launch_gui` checks for PySide6 6.9+ and imports `zen_tab_sync_qt` lazily,
so `--cli` works without Qt. Layers:
- `zen_tab_sync_qt.Backend` is the only bridge. It runs core calls on a
  one-thread pool (results come back through a queued signal), polls
  `get_state` every 4 s (emitting `stateChanged` only when the state differs;
  `checkedAt` ticks on every poll), and adds display fields in `_decorate` (`local`,
  `drive`, `when` strings, workspace icons mapped from Zen's
  `chrome://…/selectable/<name>.svg` to Material code points in
  `ZEN_ICONS`). QML never touches the disk.
- `qml/M3E/` is a vendored copy of the material-3-expressive-qt guideline's
  components, extended here (success roles in `Scheme`, sizes/focus/
  disabled states, and new `ShapeBadge`, `NavDestination`, `OutlinedField`,
  `Chip`, `Snackbar`, `MDialog`). `Icons.qml` code points must exist in the
  bundled `fonts/MaterialIconsRound-Regular.otf` (v4: no `dark_mode`,
  `shield`, `inventory_2`…): a missing glyph draws nothing, silently. Check
  with `fc-query --format '%{charset}'`.
- `qml/Main.qml` (window, rail ↔ bottom bar under 600 dp, snackbar, the
  shared confirm dialog), `SyncPage.qml` (the hero's states live in one
  `hero` binding; Export is always the default and Enter runs it),
  `HistoryPage.qml`, `SettingsPage.qml`. Colors come from `qml/schemes.js`
  (four seeds, light/dark) through `Theme.schemeJson`.
- The "desktop" accent setting is the real desktop accent, not a preset:
  `Backend.accent` reads Plasma's `kdeglobals` `[General] AccentColor`
  (else Qt's `QPalette.Accent`, which is Windows' accent) and builds light
  and dark schemes with `scheme_from_accent` (CIELAB tones, the accent's
  own hue and chroma, within ΔE ~5 of scheme-gen for the four seeds). A
  `QFileSystemWatcher` on `kdeglobals` and its folder (KConfig replaces the
  file) updates it live.
- Font pixel sizes must be whole numbers (`font.pixelSize: 12.5` fails to
  load the component).

**Windows: `ZenTabSync.exe` is a launcher, not a bundle.**
`packaging/windows/launcher.py` (stdlib only, frozen by `build.bat`)
carries the app files, finds a Python 3.9+, offers to `pip install --user
PySide6-Essentials` (or Python via winget) when missing, and runs the app
with `pythonw`. It sets `ZEN_TAB_SYNC_HOME` to the exe's folder, which
`SCRIPT_DIR` honors, so the config and `sync/` stay beside the exe as with
1.x's one-file exe. App files beside the exe win over the bundled copy.

**Compatibility with 1.x.** The sync folder layout, the manifest's
original keys and the config file are unchanged; additions (`summary`,
`exported_epoch`, `os_label` in manifests; `backup.json` in backups;
`keep_history`, `history_keep`, `theme`, `accent`… in config) are extras
1.x ignores. Keep it that way: 1.x and 2.x may run on the two OSes at
once. `save_os_config` mirrors `theme` into 1.x's `dark_mode`, and drops
only empty values (1.x dropped all falsy ones). `prune_history` only
deletes folders named like exports that contain a `manifest.json`.
