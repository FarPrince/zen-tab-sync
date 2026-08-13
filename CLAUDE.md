# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A single-file, dependency-free Python program (`zen_tab_sync.py`) that copies Zen
browser's tab/workspace state between a Fedora and a Windows install (dual-boot,
same machine) via a shared drive. It works by copying Zen's own session-state
files byte-for-byte (`zen-sessions.jsonlz4` and friends) rather than reopening a
list of URLs, so pinned tabs, nested folders, and workspace structure survive
exactly instead of being flattened.

## Commands

```bash
python3 zen_tab_sync.py                    # launch the native Tkinter GUI
python3 zen_tab_sync.py --cli export       # headless: copy local Zen state to the sync folder
python3 zen_tab_sync.py --cli import       # headless: restore Zen state from the sync folder
python3 zen_tab_sync.py --cli status       # headless: print current state, no changes
python3 -m py_compile zen_tab_sync.py      # syntax check (there is no test suite or linter)
```

There are no external dependencies (stdlib only — including Tkinter), no build
step, and no automated tests. Verification during development has been done by
running the script directly and with small throwaway diagnostic scripts that
import `zen_tab_sync` and introspect live Tk widget state (e.g. walking the
widget tree to check `cget('bg')`/`cget('fg')` after a theme toggle, or checking
`canvas.bbox()` against a card's allocated size to catch text-clipping bugs).
This is the pattern to reach for when changing GUI code — screenshots aren't
reliably capturable in all environments this runs in, but widget introspection is.

## Architecture

**Core logic is presentation-agnostic.** `do_export`, `do_import`, and
`get_state` (all near the top of the file) contain all the actual behavior —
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
(`/usr/share/...` for the RPM) or isn't durable (PyInstaller onefile's
ephemeral temp extraction dir for the exe — see `SCRIPT_DIR`'s
frozen-detection above `_config_path`). If you run both the portable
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
byte-for-byte (`atomic_copy`, write-to-temp-then-rename). `SYNC_FILES`
lists exactly which files under the Zen profile directory get copied.

**Safety checks live in the core functions, not the UI.** Both
`do_export`/`do_import` independently call `is_zen_running()` and refuse to
proceed if Zen is open (Zen periodically rewrites these files while
running). `do_import` always backs up the destination profile's current
files before overwriting them. The GUI's Export/Import buttons are never
truly disabled — clicking always calls the real function and reports
whatever it returns, so the GUI can't get out of sync with the actual
safety check.

**The GUI is Tkinter only** (`launch_gui`, imported lazily so `--cli` mode
works without Tkinter installed), styled by hand as "Material 3
Expressive" since Tkinter has no such theme built in:
- `Card` is a self-sizing rounded canvas button (used for the Export/Import
  buttons, and, in `pill=True` mode, for compact pill buttons like the
  theme toggle and status chip). It measures its own text via
  `canvas.bbox()` after drawing and grows to fit — this was a real bug
  source early on (fixed-pixel card heights clipped text at different
  font/DPI scales).
- `Rounded` is a canvas-backed container that embeds a real `tk.Frame`
  (`.inner`) via `create_window`, so ordinary child widgets get correct
  Tk-native text wrapping instead of manually positioned canvas text. The
  embedded frame is inset by the full corner radius on all sides
  (`self.margin = radius`) — insetting by less than the radius lets the
  frame's square corners poke out past the rounded rect drawn behind it,
  which was also a real bug.
- Theming (`LIGHT/DARK` dicts, `App._apply_theme`) is applied through a
  single method used both at initial build and on every toggle. Every
  themed label is tracked as `(widget, bg_key, fg_key)` in `self._labels`
  so both colors are always reapplied together — a previous version only
  reapplied foreground on toggle, silently leaving some backgrounds stuck
  in the old theme. Any new static label needs to be added to this list
  the same way; anything living inside a `Rounded` container gets
  repainted automatically via `Rounded.set_bg`'s recursive walk instead
  (which explicitly skips `tk.Entry` widgets, since inputs need their own
  distinct color from the surrounding container).
