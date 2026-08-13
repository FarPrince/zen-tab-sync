#!/usr/bin/env python3
"""Zen Tab Sync — sync Zen browser tab/workspace state between OSes via a
shared drive, with a native Material 3 Expressive-styled desktop GUI.

Copies Zen's own session-state files (not a reconstructed URL list) so
pinned tabs, nested folders, and workspaces survive exactly.

Run with no arguments to launch the native GUI window (Tkinter — no
browser involved, so it never reopens Zen). Run with --cli export|import
|status for headless/scripted use.

Portable: this file can be run in place from the shared Data drive on
whichever OS you're booted into — see README.md.
"""

import argparse
import configparser
import json
import os
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

# Where the running program itself lives, for the portable
# config/sync-folder-beside-the-program convention. For a normal script
# this is just the script's own directory. For a PyInstaller onefile exe,
# __file__ resolves inside a fresh, ephemeral per-launch temp extraction
# dir instead of the actual .exe's location (that temp dir is always
# writable and gets deleted on exit, which used to make Settings appear to
# save successfully and then silently vanish on the next launch) —
# sys.executable is the correct way to find the exe's real, durable path.
SCRIPT_DIR = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent
)


def _resource_dir() -> Path:
    """Where bundled read-only assets (icons) live. Safe to use PyInstaller's
    onefile extraction dir here — unlike CONFIG_PATH below, icons are only
    ever read, never written, so it doesn't matter that the dir is temporary."""
    return Path(getattr(sys, "_MEIPASS", None) or SCRIPT_DIR)


def _config_path() -> Path:
    """Config normally lives next to the script (portable: travels with it
    on the shared drive). When installed to a read-only system location
    (e.g. an RPM's /usr/share), fall back to a per-user config dir instead
    of failing to save settings."""
    beside_script = SCRIPT_DIR / "zen_tab_sync_config.json"
    if beside_script.exists():
        return beside_script
    try:
        probe = SCRIPT_DIR / f".zen_tab_sync_write_test_{os.getpid()}"
        probe.touch()
        probe.unlink()
        return beside_script
    except OSError:
        pass
    if platform.system() == "Windows":
        base = Path(os.environ.get("APPDATA", Path.home())) / "ZenTabSync"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "zen-tab-sync"
    # Don't create it here — this runs for read-only invocations too
    # (e.g. --cli status); only save_os_config actually needs it to exist.
    return base / "zen_tab_sync_config.json"


CONFIG_PATH = _config_path()

# Relative to the Zen profile directory.
SYNC_FILES = [
    "zen-sessions.jsonlz4",
    "zen-boosts.jsonlz4",
    "zen-live-folders.jsonlz4",
    "zen-space-routing.jsonlz4",
    "sessionCheckpoints.json",
    "sessionstore-backups/recovery.jsonlz4",
]


# ---------------------------------------------------------------------------
# mozLz4 decoding (read-only, used only for the human-readable summary)
# ---------------------------------------------------------------------------

def _lz4_block_decompress(data: bytes, out_size: int) -> bytes:
    out = bytearray()
    i = 0
    n = len(data)
    while i < n:
        token = data[i]
        i += 1
        lit_len = token >> 4
        if lit_len == 15:
            while True:
                b = data[i]
                i += 1
                lit_len += b
                if b != 255:
                    break
        out += data[i:i + lit_len]
        i += lit_len
        if i >= n:
            break
        offset = data[i] | (data[i + 1] << 8)
        i += 2
        match_len = token & 0x0F
        if match_len == 15:
            while True:
                b = data[i]
                i += 1
                match_len += b
                if b != 255:
                    break
        match_len += 4
        start = len(out) - offset
        for j in range(match_len):
            out.append(out[start + j])
    return bytes(out[:out_size])


def read_mozlz4(path: Path):
    raw = path.read_bytes()
    if raw[:8] != b"mozLz40\x00":
        raise ValueError(f"{path} is not a mozLz4 file")
    out_size = struct.unpack("<I", raw[8:12])[0]
    decompressed = _lz4_block_decompress(raw[12:], out_size)
    return json.loads(decompressed)


def read_summary(export_dir: Path):
    sessions_path = export_dir / "zen-sessions.jsonlz4"
    if not sessions_path.exists():
        return None
    try:
        data = read_mozlz4(sessions_path)
    except Exception:
        return None
    spaces = {s["uuid"]: s.get("name", "?") for s in data.get("spaces", [])}
    counts = Counter()
    pinned = 0
    for t in data.get("tabs", []):
        counts[spaces.get(t.get("zenWorkspace"), "(unknown workspace)")] += 1
        if t.get("pinned"):
            pinned += 1
    return {
        "total": sum(counts.values()),
        "pinned": pinned,
        "workspaces": counts.most_common(),
    }


# ---------------------------------------------------------------------------
# Config (kept next to the script, one section per OS so a single copy of
# this program — and a single config file — works whether it lives locally
# on each OS or is run in place from the shared drive)
# ---------------------------------------------------------------------------

def load_config() -> dict:
    if CONFIG_PATH.exists():
        try:
            return json.loads(CONFIG_PATH.read_text())
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def os_key() -> str:
    return platform.system()


def get_os_config(config: dict) -> dict:
    return config.get(os_key(), {})


def save_os_config(patch: dict) -> dict:
    config = load_config()
    section = config.setdefault(os_key(), {})
    section.update(patch)
    for k in list(section.keys()):
        if not section[k]:
            del section[k]
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(config, indent=2))
    return config


# ---------------------------------------------------------------------------
# Profile + sync-folder resolution
# ---------------------------------------------------------------------------

def _zen_base_dir_candidates():
    if platform.system() == "Windows":
        candidates = []
        appdata = os.environ.get("APPDATA")
        if appdata:
            candidates += [Path(appdata) / "zen", Path(appdata) / "Zen"]
        localappdata = os.environ.get("LOCALAPPDATA")
        if localappdata:
            candidates.append(Path(localappdata) / "zen")
        return candidates
    return [Path.home() / ".zen"]


def autodetect_profile_dir():
    for base in _zen_base_dir_candidates():
        ini_path = base / "profiles.ini"
        if not ini_path.exists():
            continue
        cp = configparser.ConfigParser()
        cp.read(ini_path, encoding="utf-8")

        default_path = None
        for section in cp.sections():
            if section.startswith("Install") and cp.has_option(section, "Default"):
                default_path = cp.get(section, "Default")
                break
        if default_path is None:
            for section in cp.sections():
                if section.startswith("Profile") and cp.get(section, "Default", fallback="0") == "1":
                    default_path = cp.get(section, "Path")
                    break
        if default_path is None:
            continue

        is_relative = True
        for section in cp.sections():
            if section.startswith("Profile") and cp.get(section, "Path", fallback=None) == default_path:
                is_relative = cp.get(section, "IsRelative", fallback="1") == "1"
                break

        profile_dir = (base / default_path) if is_relative else Path(default_path)
        if profile_dir.exists():
            return profile_dir
    return None


def find_profile_dir(config: dict) -> Path:
    override = get_os_config(config).get("profile_dir")
    if override:
        p = Path(override)
        if not p.exists():
            raise RuntimeError(f"Configured profile folder does not exist: {p}")
        return p
    auto = autodetect_profile_dir()
    if auto:
        return auto
    raise RuntimeError("Could not auto-detect the Zen profile folder. Set it in Settings.")


def default_sync_dir() -> Path:
    return SCRIPT_DIR / "sync"


def find_sync_dir(config: dict) -> Path:
    override = get_os_config(config).get("sync_dir")
    return Path(override) if override else default_sync_dir()


def _unmounted_ancestor(path: Path):
    """Detect the common footgun of writing into an empty, not-actually-
    mounted drive mountpoint (e.g. /mnt/Data before it's mounted), which
    would silently succeed on the root filesystem instead of the drive."""
    if platform.system() == "Windows":
        return None
    parts = path.parts
    if len(parts) < 3 or parts[1] not in ("mnt", "media", "run"):
        return None
    # Walk up through existing ancestors. If any of them is an actual
    # mount point, the drive is mounted and we're fine — this must check
    # every existing ancestor (not just a fixed prefix depth), since real
    # mount points land at varying depths: /mnt/<drive>, /media/<drive>,
    # /media/<user>/<drive>, /run/media/<user>/<drive>.
    p = path
    last_existing = None
    while len(p.parts) > 2:  # stop above e.g. '/mnt' — never itself a drive
        if p.exists():
            last_existing = last_existing or p
            if os.path.ismount(p):
                return None
        p = p.parent
    return last_existing


def ensure_sync_dir(sync_dir: Path):
    unmounted = _unmounted_ancestor(sync_dir)
    if unmounted:
        raise RuntimeError(f"{unmounted} does not look mounted. Mount the drive first, then retry.")
    try:
        sync_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise RuntimeError(f"Can't access sync folder {sync_dir}: {e}")


def is_zen_running() -> bool:
    try:
        if platform.system() == "Windows":
            out = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq zen.exe"],
                capture_output=True, text=True, check=False,
            ).stdout
            return "zen.exe" in out.lower()
        out = subprocess.run(
            ["pgrep", "-x", "zen"], capture_output=True, text=True, check=False
        ).stdout
        return bool(out.strip())
    except FileNotFoundError:
        return False


# ---------------------------------------------------------------------------
# Copying
# ---------------------------------------------------------------------------

def atomic_copy(src: Path, dst: Path):
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(dst.parent), prefix=f".{dst.name}.", suffix=".tmp")
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        shutil.copyfile(src, tmp_path)
        os.replace(tmp_path, dst)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def atomic_write_text(dst: Path, text: str):
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(dst.parent), prefix=f".{dst.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(tmp_path, dst)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


# ---------------------------------------------------------------------------
# Core operations (return dicts / raise RuntimeError — safe for both the
# CLI and the GUI to call)
# ---------------------------------------------------------------------------

def do_export(config: dict) -> dict:
    if is_zen_running():
        raise RuntimeError("Zen appears to be running. Quit Zen fully, then try again.")

    profile_dir = find_profile_dir(config)
    sync_dir = find_sync_dir(config)
    ensure_sync_dir(sync_dir)

    latest_dir = sync_dir / "latest"
    timestamp = time.strftime("%Y%m%d-%H%M%S")
    host_tag = f"{platform.node()}-{platform.system()}"
    history_dir = sync_dir / "history" / f"{timestamp}-{host_tag}"

    copied, missing = [], []
    for rel in SYNC_FILES:
        src = profile_dir / rel
        if not src.exists():
            missing.append(rel)
            continue
        atomic_copy(src, latest_dir / rel)
        atomic_copy(src, history_dir / rel)
        copied.append(rel)

    manifest = {
        "exported_at": timestamp,
        "host": platform.node(),
        "os": platform.system(),
        "profile_dir": str(profile_dir),
        "files": copied,
        "missing": missing,
    }
    manifest_json = json.dumps(manifest, indent=2)
    atomic_write_text(latest_dir / "manifest.json", manifest_json)
    atomic_write_text(history_dir / "manifest.json", manifest_json)
    return {"copied": copied, "missing": missing, "manifest": manifest}


def do_import(config: dict) -> dict:
    if is_zen_running():
        raise RuntimeError("Zen appears to be running. Quit Zen fully, then try again.")

    profile_dir = find_profile_dir(config)
    sync_dir = find_sync_dir(config)
    ensure_sync_dir(sync_dir)

    latest_dir = sync_dir / "latest"
    manifest_path = latest_dir / "manifest.json"
    if not manifest_path.exists():
        raise RuntimeError(f"No export found at {latest_dir}. Run Export on the other OS first.")
    try:
        manifest = json.loads(manifest_path.read_text())
        manifest_files = manifest["files"]
    except (json.JSONDecodeError, OSError, KeyError) as e:
        raise RuntimeError(f"Manifest at {manifest_path} is corrupt or invalid: {e}")

    backup_dir = profile_dir / "zen_tab_sync_backups" / time.strftime("%Y%m%d-%H%M%S")
    restored = []
    for rel in manifest_files:
        src = latest_dir / rel
        if not src.exists():
            continue
        dst = profile_dir / rel
        if dst.exists():
            atomic_copy(dst, backup_dir / rel)
        atomic_copy(src, dst)
        restored.append(rel)
    return {"restored": restored, "backup_dir": str(backup_dir), "manifest": manifest}


def get_state(config: dict) -> dict:
    state = {"os": platform.system(), "zen_running": is_zen_running()}

    try:
        profile_dir = find_profile_dir(config)
        state["profile_dir"] = str(profile_dir)
        state["profile_dir_error"] = None
    except RuntimeError as e:
        state["profile_dir"] = None
        state["profile_dir_error"] = str(e)

    sync_dir = find_sync_dir(config)
    state["sync_dir"] = str(sync_dir)
    try:
        ensure_sync_dir(sync_dir)
        state["sync_dir_error"] = None
    except RuntimeError as e:
        state["sync_dir_error"] = str(e)

    manifest = None
    manifest_path = sync_dir / "latest" / "manifest.json"
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text())
        except (json.JSONDecodeError, OSError):
            manifest = None
    state["latest_export"] = manifest
    state["summary"] = read_summary(sync_dir / "latest") if manifest else None

    osec = get_os_config(config)
    auto_profile = autodetect_profile_dir()
    state["settings"] = {
        "profile_dir_override": osec.get("profile_dir", ""),
        "sync_dir_override": osec.get("sync_dir", ""),
        "profile_dir_default": str(auto_profile) if auto_profile else "",
        "sync_dir_default": str(default_sync_dir()),
    }
    return state


# ---------------------------------------------------------------------------
# CLI printing (for --cli headless use)
# ---------------------------------------------------------------------------

def _print_state_cli(state: dict):
    print(f"OS: {state['os']}   Zen running: {'yes' if state['zen_running'] else 'no'}")
    print(f"Profile: {state['profile_dir'] or ('(not found: ' + str(state['profile_dir_error']) + ')')}")
    sync_line = f"Sync folder: {state['sync_dir']}"
    if state["sync_dir_error"]:
        sync_line += f"  (!) {state['sync_dir_error']}"
    print(sync_line)
    if state["latest_export"]:
        m = state["latest_export"]
        print(f"Latest export: {m['host']} ({m['os']}) at {m['exported_at']}")
    if state["summary"]:
        s = state["summary"]
        print(f"  {s['total']} tab(s), {s['pinned']} pinned, across {len(s['workspaces'])} workspace(s):")
        for name, n in s["workspaces"]:
            print(f"    {name}: {n}")


def run_cli(action: str):
    config = load_config()
    try:
        if action == "export":
            result = do_export(config)
            print(f"Exported {len(result['copied'])} file(s) to {find_sync_dir(config) / 'latest'}")
            if result["missing"]:
                print(f"  (not found, skipped: {', '.join(result['missing'])})")
        elif action == "import":
            result = do_import(config)
            print(f"Imported {len(result['restored'])} file(s). Backup at {result['backup_dir']}")
            print("Now launch Zen normally.")
        _print_state_cli(get_state(config))
    except RuntimeError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


# ---------------------------------------------------------------------------
# Native GUI (Tkinter — stdlib only, no browser involved, so it can never
# reopen Zen the way launching a browser tab would if Zen is the OS default)
# ---------------------------------------------------------------------------

LIGHT = dict(
    surface="#FFFBFE", on_surface="#1C1B1F",
    surface_container_low="#F7F2FA", surface_container="#F3EDF7",
    surface_container_high="#ECE6F0",
    on_surface_variant="#49454F", outline="#CAC4D0",
    primary="#6750A4", on_primary="#FFFFFF",
    primary_container="#EADDFF", on_primary_container="#21005D",
    tertiary_container="#FFD8E4", on_tertiary_container="#31111D",
    secondary_container="#E8DEF8", on_secondary_container="#1D192B",
    success_container="#C8E6C9", on_success_container="#0F2911", success_dot="#2E7D32",
    error_container="#F9DEDC", on_error_container="#410E0B",
    error="#B3261E",
)
DARK = dict(
    surface="#141218", on_surface="#E6E1E5",
    surface_container_low="#1D1B20", surface_container="#211F26",
    surface_container_high="#2B2930",
    on_surface_variant="#CAC4D0", outline="#49454F",
    primary="#D0BCFF", on_primary="#381E72",
    primary_container="#4F378B", on_primary_container="#EADDFF",
    tertiary_container="#633B48", on_tertiary_container="#FFD8E4",
    secondary_container="#4A4458", on_secondary_container="#E8DEF8",
    success_container="#1B3A1D", on_success_container="#C8E6C9", success_dot="#A5D6A7",
    error_container="#8C1D18", on_error_container="#F9DEDC",
    error="#F2B8B5",
)


def _shade(hex_color: str, factor: float) -> str:
    hex_color = hex_color.lstrip("#")
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (0, 2, 4))
    r, g, b = (max(0, min(255, int(c * factor))) for c in (r, g, b))
    return f"#{r:02x}{g:02x}{b:02x}"


def _rounded_rect(canvas, x1, y1, x2, y2, r, **kwargs):
    r = max(2, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    points = [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, **kwargs)


def launch_gui():
    import tkinter as tk
    from tkinter import font as tkfont

    PAD = 24  # outer margin — M3 Expressive favors generous breathing room

    class Card:
        """A rounded, clickable canvas 'button'. Self-sizing: it measures its
        own text after drawing and grows to fit, so it can never clip text
        regardless of font metrics / display scaling."""

        def __init__(self, parent, min_width, min_height, command=None, pill=False):
            self.canvas = tk.Canvas(parent, width=min_width, height=min_height,
                                     highlightthickness=0, bd=0,
                                     cursor="hand2" if command else "arrow")
            self.min_width, self.min_height = min_width, min_height
            self.width, self.height = min_width, min_height
            self.command = command
            self.pill = pill  # pill=True -> fully-rounded compact button (e.g. Save)
            self.base = self.fg = self.bg = "#000000"
            self.icon = self.title = self.desc = ""
            self._pressed = False
            if command:
                self.canvas.bind("<Enter>", self._on_enter)
                self.canvas.bind("<Leave>", self._on_leave)
                self.canvas.bind("<ButtonPress-1>", self._on_press)
                self.canvas.bind("<ButtonRelease-1>", self._on_release)
            self.canvas.bind("<Configure>", self._on_configure)

        def grid(self, **kw):
            self.canvas.grid(**kw)

        def pack(self, **kw):
            self.canvas.pack(**kw)

        def set(self, base, fg, bg, icon, title, desc):
            self.base, self.fg, self.bg = base, fg, bg
            self.icon, self.title, self.desc = icon, title, desc
            self._draw(self.base)

        def _on_configure(self, event):
            if not self.pill and event.width > 1:
                self.width = event.width
                self._draw(self._current_fill())

        def _current_fill(self):
            return _shade(self.base, 0.85) if self._pressed else self.base

        def _draw(self, fill):
            c = self.canvas
            c.delete("all")
            c.configure(bg=self.bg)

            if self.pill:
                title_id = c.create_text(0, 0, text=self.title, anchor="nw",
                                          font=("", 11, "bold"), fill=self.fg)
                bbox = c.bbox(title_id)
                text_w = bbox[2] - bbox[0]
                text_h = bbox[3] - bbox[1]
                self.width = max(self.min_width, text_w + 48)
                self.height = max(self.min_height, text_h + 24)
                c.configure(width=self.width, height=self.height)
                c.coords(title_id, self.width / 2, self.height / 2)
                c.itemconfig(title_id, anchor="center")
                rect = _rounded_rect(c, 1, 1, self.width - 1, self.height - 1,
                                      self.height / 2, fill=fill, outline="")
                c.tag_lower(rect)
                return

            x = 22
            y = 20
            if self.icon:
                icon_id = c.create_text(x, y, text=self.icon, anchor="nw",
                                         font=("", 22, "bold"), fill=self.fg)
                y = c.bbox(icon_id)[3] + 14
            title_id = c.create_text(x, y, text=self.title, anchor="nw",
                                      font=("", 15, "bold"), fill=self.fg)
            y = c.bbox(title_id)[3] + 6
            bottom = y
            if self.desc:
                desc_id = c.create_text(x, y, text=self.desc, anchor="nw",
                                         font=("", 10), fill=self.fg,
                                         width=max(self.width - 2 * x, 80))
                bottom = c.bbox(desc_id)[3]
            self.height = max(self.min_height, bottom + 18)
            c.configure(height=self.height)
            rect = _rounded_rect(c, 1, 1, self.width - 1, self.height - 1, 26,
                                  fill=fill, outline="")
            c.tag_lower(rect)

        def _on_enter(self, _e):
            self._draw(_shade(self.base, 0.94))

        def _on_leave(self, _e):
            self._pressed = False
            self._draw(self.base)

        def _on_press(self, _e):
            self._pressed = True
            self._draw(_shade(self.base, 0.85))

        def _on_release(self, e):
            was_pressed = self._pressed
            self._pressed = False
            self._draw(self.base)
            inside = 0 <= e.x <= self.width and 0 <= e.y <= self.height
            if was_pressed and inside and self.command:
                self.command()

    class Rounded:
        """Canvas-backed rounded container holding a real tk.Frame (`.inner`)
        so ordinary widgets inside get correct Tk-native text wrapping/sizing.
        Height auto-fits its content; call .sync() after changing children."""

        def __init__(self, parent, radius=20):
            self.radius = radius
            # The embedded frame is a plain rectangle — if it reaches all the
            # way to the canvas edge, its square corners poke out past the
            # rounded rect drawn behind it. Insetting by the corner radius
            # keeps the frame's corners inside the curve.
            self.margin = radius
            self.canvas = tk.Canvas(parent, highlightthickness=0, bd=0)
            self.inner = tk.Frame(self.canvas)
            self._win = self.canvas.create_window(self.margin, self.margin, anchor="nw", window=self.inner)
            self._fill = "#ffffff"
            self.canvas.bind("<Configure>", self._on_configure)

        def pack(self, **kw):
            self.canvas.pack(**kw)

        def _on_configure(self, event):
            if event.width > 2 * self.margin:
                self.canvas.itemconfig(self._win, width=event.width - 2 * self.margin)
                self.sync(width=event.width)

        def sync(self, width=None):
            self.inner.update_idletasks()
            h = self.inner.winfo_reqheight() + 2 * self.margin
            w = width if width else self.canvas.winfo_width()
            if w <= 1:
                w = self.inner.winfo_reqwidth() + 2 * self.margin
            self.canvas.configure(height=h)
            self.canvas.delete("bg")
            rect = _rounded_rect(self.canvas, 1, 1, max(w - 1, 3), h - 1,
                                  self.radius, fill=self._fill, outline="", tags="bg")
            self.canvas.tag_lower(rect)

        def set_bg(self, outside, fill):
            self._fill = fill
            self.canvas.configure(bg=outside)
            self.inner.configure(bg=fill)
            self._paint(self.inner, fill)
            self.sync()

        def _paint(self, widget, color):
            if isinstance(widget, tk.Entry):
                return  # entries get their own input-field colors, set separately
            try:
                widget.configure(bg=color)
            except tk.TclError:
                pass
            for c in widget.winfo_children():
                self._paint(c, color)

    class App:
        def __init__(self, root):
            self.root = root
            self.config = load_config()
            self.dark = bool(get_os_config(self.config).get("dark_mode", False))
            self.state = None
            self._snackbar_job = None
            self._build_ui()
            self._poll()  # refreshes immediately, then every 4s

        # -- theming: single source of truth, used for both the initial
        # build and every later toggle, so there's no path where a widget
        # is left with Tk's own (possibly system-dark) default colors.
        def theme(self):
            return DARK if self.dark else LIGHT

        @staticmethod
        def _select_all_entry(event):
            event.widget.select_range(0, "end")
            event.widget.icursor("end")
            return "break"  # suppress Tk's default Ctrl+A (move-to-start)

        def toggle_theme(self):
            self.dark = not self.dark
            self.config = save_os_config({"dark_mode": self.dark})
            self._apply_theme()

        def _apply_theme(self):
            t = self.theme()
            self.root.configure(bg=t["surface"])
            self.canvas.configure(bg=t["surface"])
            self.content.configure(bg=t["surface"])
            self.vbar.configure(bg=t["surface_container"], troughcolor=t["surface"],
                                 activebackground=t["outline"])
            for w in self._surface_widgets:
                w.configure(bg=t["surface"])
            for lbl, bg_key, fg_key in self._labels:
                lbl.configure(bg=t[bg_key], fg=t[fg_key])
            # snackbar: only reset when idle, so we don't stomp an
            # currently-shown success/error message's color mid-display
            if not self.snackbar_lbl.cget("text"):
                self.snackbar_lbl.configure(bg=t["surface"], fg=t["on_surface"])
            for entry in (self.profile_entry, self.sync_entry):
                entry.configure(bg=t["surface"], fg=t["on_surface"],
                                 insertbackground=t["on_surface"],
                                 highlightbackground=t["outline"], highlightcolor=t["primary"])
            # theme_pill is (re)drawn by _render below — toggle_theme is the
            # only caller, and by then self.state is always already set.
            if self.state:
                self._render(self.state)

        # -- layout ------------------------------------------------------
        def _build_ui(self):
            t = self.theme()
            self._surface_widgets = []
            self._labels = []

            self.root.configure(bg=t["surface"])

            # scrollable wrapper — guarantees every control stays reachable
            # no matter the font/DPI/content height.
            self.canvas = tk.Canvas(self.root, highlightthickness=0, bd=0, bg=t["surface"])
            self.vbar = tk.Scrollbar(self.root, orient="vertical", command=self.canvas.yview,
                                      bg=t["surface_container"], troughcolor=t["surface"],
                                      activebackground=t["outline"], bd=0,
                                      highlightthickness=0)
            vbar = self.vbar
            self.canvas.configure(yscrollcommand=vbar.set)
            self.canvas.pack(side="left", fill="both", expand=True)
            vbar.pack(side="right", fill="y")

            self.content = tk.Frame(self.canvas, bg=t["surface"])
            self._content_win = self.canvas.create_window((0, 0), anchor="nw", window=self.content)
            self.content.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
            self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfig(self._content_win, width=e.width))

            def _wheel(e):
                delta = e.delta
                if delta:
                    self.canvas.yview_scroll(-1 if delta > 0 else 1, "units")
            self.canvas.bind_all("<MouseWheel>", _wheel)
            self.canvas.bind_all("<Button-4>", lambda e: self.canvas.yview_scroll(-1, "units"))
            self.canvas.bind_all("<Button-5>", lambda e: self.canvas.yview_scroll(1, "units"))

            outer = tk.Frame(self.content, bg=t["surface"])
            outer.pack(fill="both", expand=True, padx=PAD, pady=PAD)
            self._surface_widgets.append(outer)

            # header
            header = tk.Frame(outer, bg=t["surface"])
            header.pack(fill="x")
            self._surface_widgets.append(header)
            header_lbl = tk.Label(header, text="🌀 Zen Tab Sync", bg=t["surface"],
                                   fg=t["on_surface"], font=("", 19, "bold"))
            header_lbl.pack(side="left")
            self._labels.append((header_lbl, "surface", "on_surface"))

            self.theme_pill = Card(header, 0, 34, self.toggle_theme, pill=True)
            self.theme_pill.pack(side="right")

            # status chip
            self.chip = Card(outer, 100, 38, command=None, pill=True)
            self.chip.pack(anchor="w", pady=(20, 18))

            # action cards
            cards = tk.Frame(outer, bg=t["surface"])
            cards.pack(fill="x")
            self._surface_widgets.append(cards)
            cards.columnconfigure(0, weight=1, uniform="cards")
            cards.columnconfigure(1, weight=1, uniform="cards")
            self.export_card = Card(cards, 100, 130, self.on_export)
            self.export_card.grid(row=0, column=0, padx=(0, 9), sticky="ew")
            self.import_card = Card(cards, 100, 130, self.on_import)
            self.import_card.grid(row=0, column=1, padx=(9, 0), sticky="ew")

            # summary card
            self.summary = Rounded(outer, radius=20)
            self.summary.pack(fill="x", pady=(20, 0))

            # sync settings card — always visible and always editable, no
            # hidden panel to discover.
            self.settings = Rounded(outer, radius=20)
            self.settings.pack(fill="x", pady=(16, 0))
            self._build_settings(self.settings.inner)

            # snackbar
            self.snackbar_lbl = tk.Label(outer, text="", bg=t["surface"], fg=t["on_surface"],
                                          font=("", 10, "bold"), anchor="w", justify="left",
                                          wraplength=640, padx=14, pady=10)
            self.snackbar_lbl.pack(fill="x", pady=(16, 0))

        def _build_settings(self, parent):
            t = self.theme()
            pad = dict(padx=4)
            title = tk.Label(parent, text=f"Sync settings — {platform.system()}", bg=t["surface_container_low"],
                              fg=t["on_surface"], font=("", 13, "bold"), anchor="w")
            title.pack(fill="x", **pad, pady=(18, 2))
            self._labels.append((title, "surface_container_low", "on_surface"))
            note = tk.Label(
                parent,
                text="Stored per OS in the same config file, so this OS's paths never overwrite the other's.",
                bg=t["surface_container_low"], fg=t["on_surface_variant"], font=("", 9),
                anchor="w", justify="left", wraplength=640,
            )
            note.pack(fill="x", **pad)
            self._labels.append((note, "surface_container_low", "on_surface_variant"))

            def field(label_text, hint_text):
                lbl = tk.Label(parent, text=label_text, bg=t["surface_container_low"],
                                fg=t["on_surface_variant"], font=("", 9, "bold"), anchor="w")
                lbl.pack(fill="x", **pad, pady=(16, 5))
                self._labels.append((lbl, "surface_container_low", "on_surface_variant"))
                entry = tk.Entry(parent, font=("", 10), relief="flat", highlightthickness=1,
                                  bg=t["surface"], fg=t["on_surface"], insertbackground=t["on_surface"],
                                  highlightbackground=t["outline"], highlightcolor=t["primary"])
                entry.pack(fill="x", padx=4, ipady=7)
                # Tk's default Ctrl+A is Emacs-style "move to line start", not
                # select-all — rebind to the conventional meaning.
                entry.bind("<Control-a>", self._select_all_entry)
                hint = tk.Label(parent, text=hint_text, bg=t["surface_container_low"],
                                 fg=t["on_surface_variant"], font=("", 9), anchor="w",
                                 justify="left", wraplength=640)
                hint.pack(fill="x", **pad, pady=(5, 0))
                self._labels.append((hint, "surface_container_low", "on_surface_variant"))
                return entry

            self.profile_entry = field(
                "ZEN PROFILE FOLDER",
                "Auto-detected via profiles.ini unless you type a path here. "
                "Find yours at Zen → about:support → Profile Folder.",
            )
            self.sync_entry = field(
                "SYNC FOLDER (the shared Data drive location)",
                'Defaults to a "sync" folder next to this program — works automatically if this '
                "program itself lives on the shared drive. Clear this field and Save to go back to that default.",
            )
            self.save_pill = Card(parent, 0, 40, self.on_save_settings, pill=True)
            self.save_pill.pack(anchor="w", padx=4, pady=(18, 20))

        # -- data / rendering ----------------------------------------------
        def refresh(self):
            self.state = get_state(self.config)
            self._render(self.state)

        def _poll(self):
            self.refresh()
            self.root.after(4000, self._poll)

        def _render(self, state):
            t = self.theme()

            if state["zen_running"]:
                fill, fg, dot = t["error_container"], t["on_error_container"], t["error"]
                text = "●  Zen is running — quit it before syncing"
            else:
                fill, fg, dot = t["success_container"], t["on_success_container"], t["success_dot"]
                text = "●  Zen is closed — ready to sync"
            self.chip.set(fill, fg, t["surface"], "", text, "")

            self.export_card.set(
                t["primary_container"], t["on_primary_container"], t["surface"],
                "↑", "Export", "Copy this Zen's tabs & workspaces to the shared drive",
            )
            self.import_card.set(
                t["tertiary_container"], t["on_tertiary_container"], t["surface"],
                "↓", "Import", "Restore tabs & workspaces from the shared drive",
            )
            self.save_pill.set(t["primary"], t["on_primary"], t["surface_container_low"],
                                "", "Save settings", "")
            self.theme_pill.set(t["surface_container_high"], t["on_surface"], t["surface"],
                                 "", "Dark mode" if not self.dark else "Light mode", "")

            # summary
            for w in self.summary.inner.winfo_children():
                w.destroy()
            pad = dict(padx=4)
            title = tk.Label(self.summary.inner, text="Last export", bg=t["surface_container_low"],
                              fg=t["on_surface"], font=("", 13, "bold"), anchor="w")
            title.pack(fill="x", **pad, pady=(18, 4))
            if state["latest_export"] and state["summary"]:
                m, s = state["latest_export"], state["summary"]
                sub = tk.Label(
                    self.summary.inner,
                    text=f"{m['host']} ({m['os']})  ·  {m['exported_at']}",
                    bg=t["surface_container_low"], fg=t["on_surface_variant"],
                    font=("", 9), anchor="w",
                )
                sub.pack(fill="x", **pad)
                totals = tk.Label(
                    self.summary.inner,
                    text=f"{s['total']} tabs   ·   {s['pinned']} pinned   ·   {len(s['workspaces'])} workspaces",
                    bg=t["surface_container_low"], fg=t["on_surface"],
                    font=("", 11, "bold"), anchor="w",
                )
                totals.pack(fill="x", **pad, pady=(8, 10))
                for name, n in s["workspaces"]:
                    row = tk.Frame(self.summary.inner, bg=t["surface_container"])
                    row.pack(fill="x", padx=4, pady=3)
                    tk.Label(row, text=name, bg=t["surface_container"], fg=t["on_surface"],
                             font=("", 10), anchor="w").pack(side="left", padx=12, pady=8)
                    tk.Label(row, text=str(n), bg=t["secondary_container"],
                             fg=t["on_secondary_container"], font=("", 9, "bold"),
                             padx=9, pady=2).pack(side="right", padx=12, pady=8)
                tk.Frame(self.summary.inner, bg=t["surface_container_low"], height=14).pack()
            else:
                empty = tk.Label(self.summary.inner, text="No export found yet on the shared drive.",
                                  bg=t["surface_container_low"], fg=t["on_surface_variant"],
                                  font=("", 10), anchor="w")
                empty.pack(fill="x", **pad, pady=(0, 18))
            self.summary.set_bg(t["surface"], t["surface_container_low"])

            # settings fields — only overwrite while the field isn't
            # focused, so we never clobber something the user is mid-typing
            focus = self.root.focus_get()
            if focus not in (self.profile_entry, self.sync_entry):
                self.profile_entry.delete(0, tk.END)
                self.profile_entry.insert(0, state["settings"]["profile_dir_override"]
                                           or state["settings"]["profile_dir_default"])
                self.sync_entry.delete(0, tk.END)
                self.sync_entry.insert(0, state["settings"]["sync_dir_override"]
                                        or state["settings"]["sync_dir_default"])
            self.settings.set_bg(t["surface"], t["surface_container_low"])
            for entry in (self.profile_entry, self.sync_entry):
                entry.configure(bg=t["surface"], fg=t["on_surface"],
                                 insertbackground=t["on_surface"],
                                 highlightbackground=t["outline"], highlightcolor=t["primary"])

        def snackbar(self, message, error=False):
            t = self.theme()
            self.snackbar_lbl.configure(
                text=message,
                fg=t["on_error_container"] if error else t["on_success_container"],
                bg=t["error_container"] if error else t["success_container"],
            )
            if self._snackbar_job:
                self.root.after_cancel(self._snackbar_job)
            self._snackbar_job = self.root.after(5000, self._clear_snackbar)

        def _clear_snackbar(self):
            t = self.theme()
            self.snackbar_lbl.configure(text="", bg=t["surface"])
            self._snackbar_job = None

        # -- actions ---------------------------------------------------
        def on_export(self):
            try:
                result = do_export(self.config)
                self.snackbar(f"Exported {len(result['copied'])} file(s).")
            except RuntimeError as e:
                self.snackbar(str(e), error=True)
            self.refresh()

        def on_import(self):
            try:
                result = do_import(self.config)
                self.snackbar(f"Imported {len(result['restored'])} file(s). Now launch Zen.")
            except RuntimeError as e:
                self.snackbar(str(e), error=True)
            self.refresh()

        def on_save_settings(self):
            profile_val = self.profile_entry.get().strip()
            sync_val = self.sync_entry.get().strip()
            # typing the shown default back in is equivalent to leaving it blank
            if profile_val == self.state["settings"]["profile_dir_default"]:
                profile_val = ""
            if sync_val == self.state["settings"]["sync_dir_default"]:
                sync_val = ""
            save_os_config({"profile_dir": profile_val, "sync_dir": sync_val})
            self.config = load_config()
            self.snackbar("Settings saved.")
            self.refresh()

    root = tk.Tk(className="zen-tab-sync")
    root.title("Zen Tab Sync")
    icon_dir = _resource_dir() / "assets" / "icons"
    icon_images = []
    for size in (16, 32, 48, 64, 128, 256):
        icon_path = icon_dir / f"zen-tab-sync-{size}.png"
        if icon_path.exists():
            try:
                icon_images.append(tk.PhotoImage(file=str(icon_path)))
            except tk.TclError:
                pass
    if icon_images:
        root.iconphoto(True, *icon_images)
        root._icon_images = icon_images  # keep references alive (Tk needs the objects to persist)
    root.geometry("760x860")
    root.minsize(600, 480)
    root.app = App(root)
    root.mainloop()


def main():
    parser = argparse.ArgumentParser(
        description="Zen Tab Sync — sync Zen tabs/workspaces between OSes via a shared drive."
    )
    parser.add_argument("--cli", choices=["export", "import", "status"], help="Run headless, no GUI.")
    args = parser.parse_args()

    if args.cli:
        run_cli(args.cli)
    else:
        launch_gui()


if __name__ == "__main__":
    main()
