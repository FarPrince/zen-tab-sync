#!/usr/bin/env python3
"""Zen Tab Sync — sync Zen browser tab/workspace state between OSes via a
shared drive, with a Material 3 Expressive desktop GUI (PySide6 + Qt Quick).

Copies Zen's own session-state files (not a reconstructed URL list) so
pinned tabs, nested folders, and workspaces survive exactly.

Run with no arguments to launch the GUI window (Qt Quick, in
zen_tab_sync_qt.py and qml/; no browser involved, so it never reopens Zen).
Run with --cli export|import|status for headless/scripted use: the CLI
needs only the standard library.

Portable: this file can be run in place from the shared Data drive on
whichever OS you're booted into — see README.md.
"""

import argparse
import configparser
import hashlib
import json
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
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
#
# ZEN_TAB_SYNC_HOME overrides it: the Windows launcher exe (see
# packaging/windows) runs this script from its own app folder and sets it
# to the exe's folder, so config and sync/ stay beside the exe as in 1.x.
SCRIPT_DIR = (
    Path(os.environ["ZEN_TAB_SYNC_HOME"]).resolve()
    if os.environ.get("ZEN_TAB_SYNC_HOME")
    else Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent
)

APP_VERSION = "2.0.1"


def _resource_dir() -> Path:
    """Where bundled read-only assets (icons, qml/) live. Safe to use PyInstaller's
    onefile extraction dir here — unlike CONFIG_PATH below, icons are only
    ever read, never written, so it doesn't matter that the dir is temporary."""
    return Path(getattr(sys, "_MEIPASS", None) or Path(__file__).resolve().parent)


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
        if offset == 0 or start < 0:
            raise ValueError("corrupt LZ4 block")
        if offset >= match_len:
            out += out[start:start + match_len]
        else:  # the match overlaps what it writes: it repeats the last [offset] bytes
            reps, rest = divmod(match_len, offset)
            chunk = out[start:]
            out += chunk * reps + chunk[:rest]
    return bytes(out[:out_size])


def read_mozlz4(path: Path):
    raw = path.read_bytes()
    if raw[:8] != b"mozLz40\x00":
        raise ValueError(f"{path} is not a mozLz4 file")
    out_size = struct.unpack("<I", raw[8:12])[0]
    decompressed = _lz4_block_decompress(raw[12:], out_size)
    return json.loads(decompressed)


class _FileCache:
    """Results computed from a file, reused while its size and mtime don't
    change. The window polls get_state every few seconds from more than one
    worker thread, so this is locked."""

    def __init__(self, fn, limit=64):
        self._fn, self._limit, self._data = fn, limit, {}
        self._lock = threading.Lock()

    def __call__(self, path: Path):
        try:
            st = path.stat()
        except OSError:
            return None
        key = (str(path), st.st_mtime_ns, st.st_size)
        with self._lock:
            if key in self._data:
                return self._data[key]
        value = self._fn(path)
        with self._lock:
            if len(self._data) >= self._limit:
                self._data.clear()
            self._data[key] = value
        return value


def _summarize_sessions(sessions_path: Path):
    try:
        return _summarize_session_data(read_mozlz4(sessions_path))
    except Exception:
        return None


_summary_cache = _FileCache(_summarize_sessions)


def read_summary(export_dir: Path):
    """Tab counts from a folder's zen-sessions.jsonlz4 (a profile, an export
    or a backup), or None. [workspaces] is (name, tabs) by size, as 1.x
    printed it; [spaces] is every workspace in Zen's own order, with its
    icon (an emoji, a chrome://…/name.svg, or None) and tab count.
    Decoding a big session is slow, so results are cached by file mtime."""
    return _summary_cache(Path(export_dir) / "zen-sessions.jsonlz4")


def _summarize_session_data(data):
    spaces = {s["uuid"]: s.get("name", "?") for s in data.get("spaces", []) if "uuid" in s}
    counts = Counter()
    pinned = 0
    for t in data.get("tabs", []):
        counts[spaces.get(t.get("zenWorkspace"), "(unknown workspace)")] += 1
        if t.get("pinned"):
            pinned += 1
    ordered = []
    for s in data.get("spaces", []):
        name = s.get("name", "?")
        if name not in (o["name"] for o in ordered):
            ordered.append({"name": name, "icon": s.get("icon"), "tabs": counts.get(name, 0)})
    if counts.get("(unknown workspace)"):
        ordered.append({"name": "(unknown workspace)", "icon": None, "tabs": counts["(unknown workspace)"]})
    return {
        "total": sum(counts.values()),
        "pinned": pinned,
        "workspaces": counts.most_common(),
        "spaces": ordered,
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
    if not config and CONFIG_PATH.exists() and CONFIG_PATH.stat().st_size:
        # Unreadable (cut short by a crash?): keep it aside rather than
        # overwrite the other OS's section with nothing.
        shutil.copyfile(CONFIG_PATH, CONFIG_PATH.with_name(CONFIG_PATH.name + ".bad"))
    section = config.setdefault(os_key(), {})
    section.update(patch)
    if patch.get("theme") in ("light", "dark"):
        section["dark_mode"] = patch["theme"] == "dark"  # what 1.x reads
    # An empty path means "use the default": drop it. False and 0 are real
    # values (unlike in 1.x, which only stored paths and dark_mode).
    for k in list(section.keys()):
        if section[k] is None or section[k] == "":
            del section[k]
    # Atomic: the file is shared by both OSes, so a half-written one would lose both.
    atomic_write_text(CONFIG_PATH, json.dumps(config, indent=2))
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
# Small helpers shared by the core, the CLI and the GUI
# ---------------------------------------------------------------------------

STAMP_FORMAT = "%Y%m%d-%H%M%S"
# history/<stamp>-<host>-<OS> and zen_tab_sync_backups/<stamp>[-n]: only
# folders named like this are ever listed, restored from or pruned.
_STAMPED_DIR = re.compile(r"^\d{8}-\d{6}(?:-|$)")

DEFAULT_SETTINGS = {
    "keep_history": True,
    "history_keep": 20,
    "open_zen_after_import": False,
    "theme": "system",       # system | light | dark
    "accent": "violet",      # desktop | violet | teal | amber | rose
}


def get_setting(config: dict, key: str):
    osec = get_os_config(config)
    if key == "theme" and "theme" not in osec and "dark_mode" in osec:
        # 1.x saved a dark/light toggle; carry it over until the user picks a theme.
        return "dark" if osec["dark_mode"] else "light"
    value = osec.get(key)
    return DEFAULT_SETTINGS[key] if value is None or value == "" else value


def parse_stamp(stamp: str):
    """Seconds since the epoch for a "YYYYmmdd-HHMMSS" stamp (local time of
    the PC that wrote it), or None."""
    try:
        return time.mktime(time.strptime(stamp[:15], STAMP_FORMAT))
    except (TypeError, ValueError, OverflowError):
        return None


def human_when(epoch, now=None) -> str:
    """"today, 14:12", "yesterday, 22:40", "Sunday, Nov 8" or "Nov 8, 2025"."""
    if epoch is None:
        return ""
    now = time.time() if now is None else now
    t = time.localtime(epoch)
    today = time.localtime(now)
    day = (time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1)),
           time.mktime((today.tm_year, today.tm_mon, today.tm_mday, 0, 0, 0, 0, 0, -1)))
    days_ago = round((day[1] - day[0]) / 86400)
    hm = time.strftime("%H:%M", t)
    if days_ago == 0:
        return f"today, {hm}"
    if days_ago == 1:
        return f"yesterday, {hm}"
    if 1 < days_ago < 7:
        return time.strftime("%A, %b ", t) + str(t.tm_mday) + f", {hm}"
    if t.tm_year == today.tm_year:
        return time.strftime("%b ", t) + str(t.tm_mday) + f", {hm}"
    return time.strftime("%b ", t) + str(t.tm_mday) + time.strftime(", %Y", t)


def os_label(os_name: str = None) -> str:
    """"Fedora" rather than "Linux" where the distro is known."""
    os_name = os_name or platform.system()
    if os_name == "Linux" and os_name == platform.system():
        try:
            for line in Path("/etc/os-release").read_text().splitlines():
                if line.startswith("NAME="):
                    name = line.split("=", 1)[1].strip().strip('"')
                    return name.removesuffix(" Linux") or "Linux"
        except OSError:
            pass
    return {"Darwin": "macOS"}.get(os_name, os_name)


def _sha256(path: Path):
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


_file_digest = _FileCache(_sha256)  # get_state compares sessions on every poll


def same_content(a: Path, b: Path) -> bool:
    try:
        if a.stat().st_size != b.stat().st_size:
            return False
    except OSError:
        return False
    da = _file_digest(a)
    return da is not None and da == _file_digest(b)


def mount_point(path: Path):
    """The mount point a folder lives on ("/mnt/Data", "D:\\"), or None when
    that is just the root filesystem."""
    if platform.system() == "Windows":
        return path.anchor or None
    if len(path.parts) < 3 or path.parts[1] not in ("mnt", "media", "run"):
        return None
    p = path
    while not p.exists() and p != p.parent:
        p = p.parent
    while p != p.parent:
        if os.path.ismount(p):
            return str(p)
        p = p.parent
    return None


def find_zen_executable():
    """A command that starts Zen, or None."""
    if platform.system() == "Windows":
        roots = [os.environ.get(k) for k in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")]
        for root in filter(None, roots):
            for rel in ("Zen Browser\\zen.exe", "Zen\\zen.exe", "Programs\\Zen Browser\\zen.exe"):
                exe = Path(root) / rel
                if exe.exists():
                    return [str(exe)]
        found = shutil.which("zen")
        return [found] if found else None
    for name in ("zen", "zen-browser", "zen-bin"):
        found = shutil.which(name)
        if found:
            return [found]
    flatpak = shutil.which("flatpak")
    if flatpak:
        for app in ("app.zen_browser.zen", "io.github.zen_browser.zen"):
            if subprocess.run([flatpak, "info", app], capture_output=True, check=False).returncode == 0:
                return [flatpak, "run", app]
    return None


def open_zen():
    cmd = find_zen_executable()
    if not cmd:
        raise RuntimeError("Couldn't find Zen to start it. Open it from your app menu.")
    kwargs = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if platform.system() == "Windows":
        kwargs["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen(cmd, **kwargs)


# ---------------------------------------------------------------------------
# Core operations (return dicts / raise RuntimeError — safe for both the
# CLI and the GUI to call)
# ---------------------------------------------------------------------------

def _refuse_if_zen_running():
    if is_zen_running():
        raise RuntimeError("Zen appears to be running. Quit Zen fully, then try again.")


def prune_history(sync_dir: Path, keep: int) -> list:
    """Delete all but the newest [keep] exports in sync/history. Only folders
    that look like exports (stamped name and a manifest.json) are touched."""
    history = sync_dir / "history"
    if keep <= 0 or not history.is_dir():
        return []
    exports = sorted(
        (d for d in history.iterdir()
         if d.is_dir() and _STAMPED_DIR.match(d.name) and (d / "manifest.json").exists()),
        key=lambda d: d.name, reverse=True,
    )
    removed = []
    for d in exports[keep:]:
        try:
            shutil.rmtree(d)
            removed.append(d.name)
        except OSError:
            pass  # a locked or read-only folder stays; the next export tries again
    return removed


def do_export(config: dict) -> dict:
    _refuse_if_zen_running()

    profile_dir = find_profile_dir(config)
    sync_dir = find_sync_dir(config)
    ensure_sync_dir(sync_dir)

    latest_dir = sync_dir / "latest"
    timestamp = time.strftime(STAMP_FORMAT)
    host_tag = f"{platform.node()}-{platform.system()}"
    keep_history = bool(get_setting(config, "keep_history"))
    history_dir = sync_dir / "history" / f"{timestamp}-{host_tag}"

    # Take the old manifest away first: if the copy fails partway, the drive
    # then holds no export rather than new files under the old manifest,
    # which the other OS would import as a mismatched set.
    (latest_dir / "manifest.json").unlink(missing_ok=True)
    copied, missing = [], []
    for rel in SYNC_FILES:
        src = profile_dir / rel
        if not src.exists():
            missing.append(rel)
            (latest_dir / rel).unlink(missing_ok=True)  # a stale copy from an older export
            continue
        atomic_copy(src, latest_dir / rel)
        if keep_history:
            atomic_copy(src, history_dir / rel)
        copied.append(rel)

    # Keys up to "missing" are the 1.x manifest, which 1.x reads; the rest
    # are extras it ignores.
    manifest = {
        "exported_at": timestamp,
        "host": platform.node(),
        "os": platform.system(),
        "profile_dir": str(profile_dir),
        "files": copied,
        "missing": missing,
        "app_version": APP_VERSION,
        "exported_epoch": time.time(),
        "os_label": os_label(),
        "summary": read_summary(latest_dir),
    }
    manifest_json = json.dumps(manifest, indent=2)
    atomic_write_text(latest_dir / "manifest.json", manifest_json)
    pruned = []
    if keep_history:
        atomic_write_text(history_dir / "manifest.json", manifest_json)
        pruned = prune_history(sync_dir, int(get_setting(config, "history_keep")))
    return {"copied": copied, "missing": missing, "manifest": manifest, "pruned": pruned}


def _new_backup_dir(profile_dir: Path) -> Path:
    base = profile_dir / "zen_tab_sync_backups" / time.strftime(STAMP_FORMAT)
    d, n = base, 1
    while d.exists():
        d = base.with_name(f"{base.name}-{n}")
        n += 1
    return d


def _restore_into_profile(config: dict, src_dir: Path, files: list, reason: str, source: dict,
                          remove: list = ()) -> dict:
    """Copy [files] from [src_dir] over the Zen profile, after backing up
    what's there now. [remove] lists profile files to delete (backed up too),
    so undoing an import also takes away files the import had added."""
    _refuse_if_zen_running()
    profile_dir = find_profile_dir(config)
    backup_dir = _new_backup_dir(profile_dir)
    summary_before = read_summary(profile_dir)

    to_copy = [rel for rel in files if (src_dir / rel).exists()]
    to_remove = [rel for rel in remove if rel not in to_copy and (profile_dir / rel).exists()]

    # Back up everything and record it before the profile is touched, so a
    # failure partway can still be undone exactly from this backup.
    backed_up, absent_before = [], []
    for rel in to_copy + to_remove:
        dst = profile_dir / rel
        if dst.exists():
            atomic_copy(dst, backup_dir / rel)
            backed_up.append(rel)
        else:
            absent_before.append(rel)
    info = {
        "created_at": backup_dir.name[:15],
        "created_epoch": time.time(),
        "reason": reason,
        "source": source,
        "files": backed_up,
        "absent_before": absent_before,
        "summary": summary_before,
        "app_version": APP_VERSION,
    }
    if backed_up or absent_before:
        atomic_write_text(backup_dir / "backup.json", json.dumps(info, indent=2))

    restored, removed = [], []
    for rel in to_copy:
        atomic_copy(src_dir / rel, profile_dir / rel)
        restored.append(rel)
    for rel in to_remove:
        (profile_dir / rel).unlink()
        removed.append(rel)
    return {"restored": restored, "removed": removed, "backup_dir": str(backup_dir)}


def _read_manifest(folder: Path) -> dict:
    manifest_path = folder / "manifest.json"
    if not manifest_path.exists():
        raise RuntimeError(f"No export found at {folder}. Run Export on the other OS first.")
    try:
        manifest = json.loads(manifest_path.read_text())
        manifest["files"]  # noqa: B018 — validates the one key import relies on
    except (json.JSONDecodeError, OSError, KeyError, TypeError) as e:
        raise RuntimeError(f"Manifest at {manifest_path} is corrupt or invalid: {e}")
    return manifest


def do_import(config: dict) -> dict:
    _refuse_if_zen_running()
    find_profile_dir(config)
    sync_dir = find_sync_dir(config)
    ensure_sync_dir(sync_dir)

    latest_dir = sync_dir / "latest"
    manifest = _read_manifest(latest_dir)
    source = {k: manifest.get(k) for k in ("exported_at", "host", "os", "os_label")}
    result = _restore_into_profile(config, latest_dir, manifest["files"], "import", source)
    result["manifest"] = manifest
    return result


def restore_export(config: dict, name: str) -> dict:
    """Put an export from sync/history back into Zen (backing up first)."""
    sync_dir = find_sync_dir(config)
    ensure_sync_dir(sync_dir)
    if not _STAMPED_DIR.match(name) or "/" in name or "\\" in name:
        raise RuntimeError(f"Not an export: {name}")
    folder = sync_dir / "history" / name
    manifest = _read_manifest(folder)
    source = {k: manifest.get(k) for k in ("exported_at", "host", "os", "os_label")}
    return _restore_into_profile(config, folder, manifest["files"], "restore-export", source)


def restore_backup(config: dict, name: str) -> dict:
    """Put a backup from zen_tab_sync_backups back into Zen (backing up first)."""
    profile_dir = find_profile_dir(config)
    if not _STAMPED_DIR.match(name) or "/" in name or "\\" in name:
        raise RuntimeError(f"Not a backup: {name}")
    folder = profile_dir / "zen_tab_sync_backups" / name
    if not folder.is_dir():
        raise RuntimeError(f"Backup {name} no longer exists.")
    info = _read_backup_info(folder)
    files = [rel for rel in SYNC_FILES if (folder / rel).exists()]
    return _restore_into_profile(config, folder, files, "restore-backup", {"backup": name},
                                 remove=info.get("absent_before", []))


def _read_backup_info(folder: Path) -> dict:
    try:
        info = json.loads((folder / "backup.json").read_text())
        return info if isinstance(info, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def list_exports(config: dict) -> list:
    """Exports kept in sync/history, newest first. [summary] is None for
    1.x exports, whose manifest has none: see summarize_folder."""
    history = find_sync_dir(config) / "history"
    out = []
    if not history.is_dir():
        return out
    for d in sorted(history.iterdir(), key=lambda d: d.name, reverse=True):
        if not (d.is_dir() and _STAMPED_DIR.match(d.name)):
            continue
        try:
            m = json.loads((d / "manifest.json").read_text())
        except (OSError, json.JSONDecodeError):
            continue
        epoch = m.get("exported_epoch") or parse_stamp(m.get("exported_at") or d.name)
        out.append({
            "name": d.name, "path": str(d), "epoch": epoch,
            "host": m.get("host", "?"), "os": m.get("os", "?"),
            "os_label": m.get("os_label") or m.get("os", "?"),
            "summary": m.get("summary"),
        })
    return out


def list_backups(config: dict) -> list:
    """Backups in the profile's zen_tab_sync_backups, newest first. 1.x
    backups have no backup.json, so their reason and summary are unknown."""
    root = find_profile_dir(config) / "zen_tab_sync_backups"
    out = []
    if not root.is_dir():
        return out
    for d in sorted(root.iterdir(), key=lambda d: d.name, reverse=True):
        if not (d.is_dir() and _STAMPED_DIR.match(d.name)):
            continue
        info = _read_backup_info(d)
        out.append({
            "name": d.name, "path": str(d),
            "epoch": info.get("created_epoch") or parse_stamp(d.name),
            "reason": info.get("reason", "import"),
            "source": info.get("source") or {},
            "summary": info.get("summary"),
        })
    return out


def summarize_folder(folder: Path):
    """read_summary for a history export or backup folder (slow on a big
    session: run it off the UI thread)."""
    return read_summary(Path(folder))


def get_state(config: dict) -> dict:
    state = {"os": platform.system(), "os_label": os_label(), "zen_running": is_zen_running()}

    profile_dir = None
    try:
        profile_dir = find_profile_dir(config)
        state["profile_dir"] = str(profile_dir)
        state["profile_dir_error"] = None
    except RuntimeError as e:
        state["profile_dir"] = None
        state["profile_dir_error"] = str(e)

    sync_dir = find_sync_dir(config)
    state["sync_dir"] = str(sync_dir)
    state["unmounted"] = None
    try:
        ensure_sync_dir(sync_dir)
        state["sync_dir_error"] = None
    except RuntimeError as e:
        state["sync_dir_error"] = str(e)
        unmounted = _unmounted_ancestor(sync_dir)
        state["unmounted"] = str(unmounted) if unmounted else None
    state["mount_point"] = mount_point(sync_dir) if not state["sync_dir_error"] else None

    manifest = None
    manifest_path = sync_dir / "latest" / "manifest.json"
    if not state["sync_dir_error"] and manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text())
        except (json.JSONDecodeError, OSError):
            manifest = None
    state["latest_export"] = manifest
    state["summary"] = read_summary(sync_dir / "latest") if manifest else None
    state["latest_epoch"] = (manifest.get("exported_epoch") or parse_stamp(manifest.get("exported_at"))) if manifest else None

    # This PC's side: what Zen has now, and when it last wrote it
    local_sessions = profile_dir / "zen-sessions.jsonlz4" if profile_dir else None
    state["local_summary"] = read_summary(profile_dir) if profile_dir else None
    try:
        state["local_mtime"] = local_sessions.stat().st_mtime if local_sessions else None
    except OSError:
        state["local_mtime"] = None
    state["in_sync"] = bool(
        manifest and local_sessions
        and same_content(local_sessions, sync_dir / "latest" / "zen-sessions.jsonlz4")
    )
    from_here = bool(manifest and manifest.get("os") == platform.system() and manifest.get("host") == platform.node())
    state["latest_from_here"] = from_here
    state["drive_newer"] = bool(
        manifest and not from_here and not state["in_sync"]
        and state["latest_epoch"] and state["local_mtime"]
        and state["latest_epoch"] > state["local_mtime"]
    )

    osec = get_os_config(config)
    auto_profile = autodetect_profile_dir()
    state["settings"] = {
        "profile_dir_override": osec.get("profile_dir", ""),
        "sync_dir_override": osec.get("sync_dir", ""),
        "profile_dir_default": str(auto_profile) if auto_profile else "",
        "sync_dir_default": str(default_sync_dir()),
        **{k: get_setting(config, k) for k in DEFAULT_SETTINGS},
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
            if result["pruned"]:
                print(f"  (removed {len(result['pruned'])} old export(s) from history)")
        elif action == "import":
            result = do_import(config)
            print(f"Imported {len(result['restored'])} file(s). Backup at {result['backup_dir']}")
            print("Now launch Zen normally.")
        _print_state_cli(get_state(config))
    except RuntimeError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


# ---------------------------------------------------------------------------
# GUI (PySide6 + Qt Quick, in zen_tab_sync_qt.py and qml/). Imported only
# when needed, so --cli works without Qt installed.
# ---------------------------------------------------------------------------

MIN_PYSIDE6 = (6, 9)
PYSIDE6_PIP = "PySide6-Essentials>=6.9"


def pyside6_version():
    """PySide6's version as a tuple, or None if it's missing or can't load."""
    try:
        import PySide6
        return tuple(int(x) for x in PySide6.__version__.split(".")[:2])
    except Exception:
        return None


def _missing_qt_message(found) -> str:
    have = f"PySide6 {found[0]}.{found[1]} is too old" if found else "PySide6 isn't installed"
    if platform.system() == "Windows":
        how = f'  py -m pip install --user "{PYSIDE6_PIP}"'
    elif Path("/etc/fedora-release").exists():
        how = "  sudo dnf install python3-pyside6"
    else:
        how = f'  python3 -m pip install --user "{PYSIDE6_PIP}"'
    return (f"Zen Tab Sync's window needs PySide6 6.9 or newer, and {have}.\n"
            f"Install it with:\n{how}\n"
            "The command line still works without it: zen_tab_sync.py --cli status")


def launch_gui():
    found = pyside6_version()
    if not found or found < MIN_PYSIDE6:
        print(_missing_qt_message(found), file=sys.stderr)
        sys.exit(2)
    sys.path.insert(0, str(_resource_dir()))
    import zen_tab_sync_qt
    sys.exit(zen_tab_sync_qt.run(sys.modules[__name__]))


def main():
    parser = argparse.ArgumentParser(
        description="Zen Tab Sync — sync Zen tabs/workspaces between OSes via a shared drive."
    )
    parser.add_argument("--cli", choices=["export", "import", "status"], help="Run headless, no GUI.")
    parser.add_argument("--version", action="version", version=f"Zen Tab Sync {APP_VERSION}")
    args = parser.parse_args()

    if args.cli:
        run_cli(args.cli)
    else:
        launch_gui()


if __name__ == "__main__":
    main()
