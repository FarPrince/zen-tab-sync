# Zen Tab Sync

Carries your open Zen tabs, pinned folders, and workspaces between a Fedora
and a Windows install that dual-boot the same machine, using a shared Data
drive as the go-between. One program, one file (`zen_tab_sync.py`), with a
native Material 3 Expressive-styled desktop window — no browser involved,
so running it never reopens Zen (which would happen if it launched your
default browser and Zen is set as that).

It works by copying Zen's own session-state files (`zen-sessions.jsonlz4`
and friends) rather than reopening a list of URLs, so pinned tabs, nested
folders, and workspace names/icons come back exactly as they were — nothing
is reconstructed.

Not synced: cookies, saved logins, history, extensions. Only tab/workspace
state moves.

## Requirements

- Python 3.7+ with Tkinter, on both OSes. Tkinter ships with the standard
  python.org Windows installer by default. On Fedora it's a separate
  package if it's ever missing: `sudo dnf install python3-tkinter`
  (already present on this machine — confirmed while building this).
  No `pip install` needed either way.

## Running it

```bash
python3 zen_tab_sync.py
```

Opens a small native window — a real desktop app, not a browser tab.
Closing the window (or Ctrl+C in the terminal) stops it. Buttons:
**Export** (copy this OS's tabs to the shared drive) and **Import**
(restore tabs from the shared drive into this OS). The status chip at the
top warns when Zen is still running — Zen has to be closed first, since it
rewrites these files while open; clicking anyway just reports that back
rather than doing something unsafe.

The **Zen profile folder** and **Sync folder** fields lower in the window
are always visible and editable — pre-filled with the auto-detected path,
or your override if you've set one. Edit and hit **Save settings** if
auto-detection ever guesses wrong. Settings are stored per OS in the same
config file, so Linux and Windows keep separate paths without clobbering
each other.

For scripting/headless use, the old CLI is still there:

```bash
python3 zen_tab_sync.py --cli export   # or import / status
```

## Can I just copy this whole folder onto the Data drive and run it from there on whichever OS?

**Yes — and that's now the easiest setup.** A few things make that work:

- It's a single, dependency-free `.py` file. Python doesn't care what
  drive/filesystem a script lives on, or which OS wrote it — reading and
  running it from an NTFS-mounted drive works identically to running it
  from a local disk, on both Fedora and Windows.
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
  stays local to each OS as before — only this program and the small
  tab/workspace snapshots it writes live on the shared drive.

To set it up this way: move this whole folder onto the Data drive (e.g.
`/mnt/Data/Zen Tab Sync` on Fedora, which shows up as
`D:\Zen Tab Sync` on Windows), and run `python3 zen_tab_sync.py` from
there on whichever OS you're booted into. On Fedora, make sure the drive
is mounted first (`sudo mount /mnt/Data` if it's not already, per
`/etc/fstab`). On Windows, just confirm Python is installed
(`python --version` in a terminal) and note the actual drive letter,
which may not be `D:`.

If you'd rather keep separate local copies of the program on each OS and
only sync the *data*, that still works — just set the sync-folder override
in Settings to the shared drive's path on each OS (`/mnt/Data/ZenTabSync`
on Fedora, `D:\ZenTabSync` on Windows, or wherever you'd like).

## Safety notes

- Both Export and Import refuse to run while Zen is open.
- Import always backs up the profile's current state files first, into
  `<profile>/zen_tab_sync_backups/<timestamp>/`, so a bad import can be
  undone by copying them back manually.
- Every export also writes a timestamped snapshot under
  `<sync folder>/history/`, in case you need to roll back further than
  the last one.
- The app guards against a specific footgun: if the sync folder resolves
  to somewhere like `/mnt/Data` while that drive isn't actually mounted,
  it refuses instead of silently writing into the empty mountpoint
  directory on your root filesystem (which would look like it worked but
  never actually reach the other OS).

## A more elegant alternative (not this tool)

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
