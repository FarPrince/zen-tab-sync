<h1 align="center">Zen Tab Sync</h1>

<p align="center">
  <b>Carry your Zen browser tabs, pinned folders and workspaces between Fedora and Windows.</b><br>
  For dual-boot machines, using a shared drive as the go-between. Material 3 Expressive window (PySide6 + Qt Quick).
</p>

<p align="center">
  <img src="docs/images/sync.png" width="760" alt="The Sync page, comparing this PC's tabs with the shared drive workspace by workspace, with Export and Import buttons">
</p>

<p align="center">
  <img src="docs/images/history.png" width="760" alt="The History page, listing past exports on the drive with their PC, tab counts and a Restore button">
</p>

<p align="center">
  <img src="docs/images/settings.png" width="760" alt="The Settings page, with the profile and sync folders, theme and accent colour">
</p>

## Why it's different

It copies Zen's own session-state files (`zen-sessions.jsonlz4` and friends) instead of reopening a list of URLs, so pinned tabs, nested folders and workspace names and icons come back exactly as they were. Nothing is reconstructed. There's no browser involved, so running it never reopens Zen.

## Features

- **Export and Import** with one click. Export is the default (Enter runs it), and a card compares this PC with the drive workspace by workspace.
- **Mods and settings travel too:** Zen mods, `chrome/` customisations, shortcuts, preferences and extension settings.
- **Undo and history.** Every import is backed up first and can be undone. The newest 20 exports are kept on the drive.
- **Safe.** Both Export and Import refuse to run while Zen is open.
- **Follows your desktop:** System, Light or Dark, or **KDE accent** (the Windows accent on Windows).
- **Headless too:** `python3 zen_tab_sync.py --cli export` (or `import` / `status`).

Not synced: cookies, saved logins, history and the extensions themselves. Firefox Sync can install extensions and carry bookmarks, history and passwords.

## Quick start

```bash
python3 zen_tab_sync.py
```

You need Python 3.9+ and PySide6 6.9+ for the window (Fedora: `sudo dnf install python3-pyside6`; the RPM installs it for you). On Windows, `ZenTabSync.exe` checks for it on start and offers to install it. The `--cli` mode needs only Python's standard library.

**Easiest setup:** put this whole folder on your shared Data drive and run it from there on whichever OS you booted. The sync data lives in `sync/` beside the script, so it travels with it, and one config file holds separate settings for Linux and Windows.

<details>
<summary><h2>Mods, settings and extension settings</h2></summary>

Export writes these to `latest/settings/`, and Import on the other OS puts
them in place. Turn it off with **Sync mods and settings** in Settings (each
OS has its own switch).

- **Zen mods and looks:** `zen-themes.json`, the `chrome/` folder (mods,
  `userChrome.css`, `userContent.css`) and keyboard shortcuts.
- **Preferences:** `prefs.js` and `user.js`, merged one preference at a time.
  Anything that belongs to the machine or account stays put (file paths,
  updates, printing, graphics, telemetry, Sync sign-in). A preference you
  reset to its default on one OS is not reset on the other.
- **Extension settings:** each installed extension's stored data and granted
  permissions. An extension has to be installed on the other OS to use them
  (install it, or let Firefox Sync do it).

**Password managers and VPNs are left out** (Bitwarden, 1Password, Proton
Pass, Proton VPN, KeePassXC, LastPass), since their storage holds vaults and
sign-in tokens. To choose your own list, set `"extension_skip"` (add-on ids,
from `about:support`) under your OS in `zen_tab_sync_config.json`. The rest
is **not encrypted**, and an extension may keep a token or personal data in
its settings, so treat the sync folder as private.

Only the latest export holds settings: History's exports restore tabs only.
Before an import, what it replaces is backed up with the tabs, so Undo reverses
both. Restoring a backup from History brings back the tabs alone unless you
switch on its settings; the newest 5 backups keep them. Keep Zen at the same
version on both OSes.

If `chrome/` is a link, is under git or holds links (dotfiles), an import copies
over it and deletes nothing, so files it added stay after an Undo. A `.git`
folder is never copied to the drive.

</details>

## Requirements

- Python 3.9+ on both OSes.
- For the window: PySide6 6.9 or newer.
  - Fedora: `sudo dnf install python3-pyside6` (the RPM installs it for you).
  - Windows: `ZenTabSync.exe` checks for it on start and offers to install
    it with pip, for your user only (about 100 MB). If Python itself is
    missing it offers to install that too, through winget. By hand:
    `py -m pip install --user "PySide6-Essentials>=6.9"`.
- The command line (`--cli`) needs only Python's standard library.

## Running it

```bash
python3 zen_tab_sync.py
```

The window has three pages:

- **Sync** says what to do next. Export is always the main button (Enter
  runs it), with Import beside it. When the drive holds tabs the other OS
  exported after Zen last saved here, it says so before you overwrite them.
  Below, a card compares this PC and the drive workspace by workspace, as
  "if you export" or "if you import", and warns about workspaces an import
  would drop. Zen must be closed: the page checks every 4 seconds, and the
  buttons explain why they can't run while it's open.
- **History** lists the exports kept on the drive and the backups taken on
  this PC before each import. Any of them can be restored (after a fresh
  backup of what's in Zen now). After an import or restore, **Undo** puts
  back what was there before.
- **Settings** has this OS's Zen profile folder and sync folder (both
  auto-detected; change them if detection guesses wrong), System / Light /
  Dark theme and color: four built-in schemes, or **KDE accent**, which
  builds the scheme from the accent color in Plasma's System Settings and
  follows it live when you change it (on Windows, the Windows accent), whether to open Zen after importing, and how
  many exports to keep (20 by default; older ones are deleted from the
  drive after each export). Settings are stored per OS in the same config
  file, so Linux and Windows keep separate paths without clobbering each
  other.

For scripting/headless use, the CLI is still there, unchanged:

```bash
python3 zen_tab_sync.py --cli export   # or import / status
```

On Windows, `ZenTabSync.exe` is a small launcher: it finds your Python,
installs PySide6 if needed, and runs the app. `ZenTabSync.exe --cli status`
works too. Build it with `packaging\windows\build.bat`.

<details>
<summary><h2>Upgrading from 1.x</h2></summary>

2.0 reads and writes the same sync folder (`latest/`, `history/`,
`manifest.json`), the same backups folder and the same config file, so you
can upgrade one OS at a time: 1.x and 2.0 import each other's exports.
New manifest and config keys are extras that 1.x ignores. Two differences:

- 2.0 keeps the newest 20 exports in `history/` and deletes older ones,
  including ones 1.x wrote. Change the number, or turn history off, in
  Settings.
- The window needs PySide6 (above); the CLI doesn't.

</details>

<details>
<summary><h2>Can I just copy this whole folder onto the Data drive and run it from there on whichever OS?</h2></summary>

**Yes — and that's now the easiest setup.** A few things make that work:

- It's plain Python and QML files. Python doesn't care what
  drive/filesystem a script lives on, or which OS wrote it — reading and
  running it from an NTFS-mounted drive works identically to running it
  from a local disk, on both Fedora and Windows. Each OS needs its own
  PySide6 installed locally (see Requirements); put `ZenTabSync.exe` in the
  same folder and it uses the files beside it.
- By default, the sync data folder is just `sync/` **next to the script
  itself**, not a hardcoded `/mnt/Data` or `D:\` path. If the program lives
  on the Data drive, that folder naturally lives on the Data drive too —
  no path configuration needed at all.
- Settings are stored in `zen_tab_sync_config.json`, also next to the
  script. It's keyed by OS internally (`"Linux"` / `"Windows"` sections),
  so the same single config file — sitting on the shared drive alongside
  the program — correctly holds separate overrides for each OS without
  them clobbering each other. You never have to think about this; the
  Settings panel just shows "this OS's" values.
- The Zen *profile* itself (cookies, history, the actual browser install)
  stays local to each OS as before — only this program and the snapshots it
  writes (tabs, mods and settings) live on the shared drive.

To set it up this way: move this whole folder onto the Data drive (e.g.
`/mnt/Data/Zen Tab Sync` on Fedora, which shows up as
`D:\Zen Tab Sync` on Windows), and run `python3 zen_tab_sync.py` from
there on whichever OS you're booted into. On Fedora, make sure the drive
is mounted first (`sudo mount /mnt/Data` if it's not already, per
`/etc/fstab`). On Windows, run `ZenTabSync.exe` from there (or
`py zen_tab_sync.py` once PySide6 is installed), and note the actual drive
letter, which may not be `D:`.

If you'd rather keep separate local copies of the program on each OS and
only sync the *data*, that still works — just set the sync-folder override
in Settings to the shared drive's path on each OS (`/mnt/Data/ZenTabSync`
on Fedora, `D:\ZenTabSync` on Windows, or wherever you'd like).

</details>

<details>
<summary><h2>Safety notes</h2></summary>

- Both Export and Import refuse to run while Zen is open.
- Import (and Restore) always backs up the profile's current state files
  first, into `<profile>/zen_tab_sync_backups/<timestamp>/`, so it can be
  undone: from the Undo button, from History, or by copying them back by
  hand.
- Every export also writes a timestamped snapshot under
  `<sync folder>/history/`, in case you need to roll back further than
  the last one. The newest 20 are kept (see Settings).
- The app guards against a specific footgun: if the sync folder resolves
  to somewhere like `/mnt/Data` while that drive isn't actually mounted,
  it refuses instead of silently writing into the empty mountpoint
  directory on your root filesystem (which would look like it worked but
  never actually reach the other OS).

</details>

<details>
<summary><h2>A more elegant alternative (not this tool)</h2></summary>

Since dual-boot means only one OS runs at a time anyway, you could instead
relocate your whole Zen *profile* onto the Data drive and point both OS
installs at that same profile path via `profiles.ini`. That gives you
continuous, automatic sync of everything (including logins/history, not
just tabs) with no export/import step at all. The tradeoff: Firefox-family
profiles do heavy SQLite I/O, and running that live off NTFS via the Linux
`ntfs3` driver carries more corruption risk on an unclean shutdown than a
native filesystem does. It's a bigger, harder-to-reverse change than this
tool makes, so it's not what's implemented here — but worth considering
later if the manual Export/Import click gets old.

</details>

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
