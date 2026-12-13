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
import sqlite3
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

APP_VERSION = "2.1.1"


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
    "sync_settings": True,   # mods, preferences and extension settings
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
# Settings: Zen mods, preferences and extension settings. Never cookies, saved
# logins, history or the extensions themselves (Firefox Sync installs those).
# In an export they sit in latest/settings/, described by its settings.json.
# Only the latest export carries them: history/ stays tabs-only, since this is
# far bigger than a session.
# ---------------------------------------------------------------------------

SETTINGS_DIR = "settings"
SETTINGS_FILES = [  # copied whole
    "zen-themes.json",
    "zen-keyboard-shortcuts.json",
    "customKeys.json",
]
OVERRIDES = "extension-settings.json"  # new tab, search… merged extension by extension
STATE_FILE = "zen_tab_sync_state.json"  # in the profile: whose settings Zen holds
SETTINGS_TREES = ["chrome"]  # mods, userChrome.css, userContent.css
PREF_FILES = ["prefs.js", "user.js"]  # merged preference by preference
SYNC_DB = "storage-sync-v2.sqlite"    # storage.sync, merged extension by extension
EXT_PREFS = "extension-preferences.json"  # granted permissions, merged likewise
UUIDS_PREF = "extensions.webextensions.uuids"
BACKUPS_WITH_SETTINGS = 5

# Password managers and VPNs keep sign-in tokens or vaults in their extension
# storage, which must not land unencrypted on a shared drive. Override with
# "extension_skip" (a list of add-on ids) in the config.
SKIP_EXTENSIONS = [
    "{446900e4-71c2-419f-a6a7-df9c091e268b}",          # Bitwarden
    "{d634138d-c276-4fc8-924b-40a0ea21d284}",          # 1Password
    "78272b6fa58f4a1abaac99321d503a20@proton.me",      # Proton Pass
    "vpn@proton.ch",                                   # Proton VPN
    "keepassxc-browser@keepassxc.org",
    "support@lastpass.com",
]

# Preferences that describe this machine, this install or this account rather
# than a choice the user made.
SKIP_PREF_PREFIXES = (
    "app.installation", "app.normandy.", "app.update.", "browser.backup.",
    "browser.contextual-services.", "browser.download.", "browser.engagement.",
    "browser.laterrun.", "browser.launcherProcess.", "browser.migration.",
    "browser.newtabpage.activity-stream.impressionId", "browser.region.",
    "browser.safebrowsing.provider.", "browser.sessionstore.upgradeBackup.",
    "browser.shell.", "browser.startup.homepage_override.", "captchadetection.",
    "datareporting.", "devtools.aboutdebugging.", "distribution.", "doh-rollout.",
    "dom.push.", "extensions.blocklist.", "extensions.databaseSchema",
    "extensions.getAddons.", "extensions.lastApp", "extensions.lastPlatformVersion",
    "extensions.pendingOperations", "extensions.signatureCheckpoint",
    "extensions.systemAddon", "gfx-shader-check.", "gfx.", "identity.fxaccounts.",
    "idle.", "media.gmp", "media.hardware-video-decoding", "messaging-system.",
    "nimbus.", "places.database.", "print.", "print_printer", "privacy.sanitize.",
    "sanity-test.", "security.sandbox.", "services.", "storage.vacuum.",
    "toolkit.profiles.", "toolkit.startup.", "toolkit.telemetry.", "ui.osk.", "widget.",
)
_PREF_LINE = re.compile(r'^user_pref\("((?:[^"\\]|\\.)*)",\s*(.*)\);\s*$')
_PATH_VALUE = re.compile(r'^"(?:/|file:|[A-Za-z]:\\\\)|/home/|[A-Za-z]:\\\\\\\\Users')


def skipped_extensions(config: dict) -> set:
    value = get_os_config(config).get("extension_skip")
    return set(value if isinstance(value, list) else SKIP_EXTENSIONS)


def _long(path: Path) -> str:
    """Extension storage nests deep enough to pass Windows' 260 characters."""
    text = os.path.abspath(path)
    if platform.system() != "Windows" or text.startswith("\\\\?\\"):
        return text
    return "\\\\?\\UNC\\" + text[2:] if text.startswith("\\\\") else "\\\\?\\" + text


def _remove_path(path: Path):
    if os.path.islink(_long(path)) or os.path.isfile(_long(path)):
        os.unlink(_long(path))
    elif os.path.isdir(_long(path)):
        shutil.rmtree(_long(path))


def _not_copied(folder: str, names: list) -> list:
    """For copytree: version control, and links that point at nothing."""
    return [n for n in names if n == ".git" or not os.path.exists(os.path.join(folder, n))]


def _kept_elsewhere(folder: str) -> bool:
    """Is this folder a link, under git, or holding links (dotfiles)?"""
    if os.path.islink(folder) or getattr(os.path, "isjunction", lambda _: False)(folder):
        return True
    try:
        with os.scandir(folder) as entries:
            return any(e.name == ".git" or e.is_symlink() for e in entries)
    except OSError:
        return False


def _replace_path(src: Path, dst: Path):
    """Make [dst] a copy of [src], a file or a folder. A folder is copied
    beside [dst] first and swapped in, so a failed copy leaves [dst] alone. A
    linked file keeps its link, and a linked or versioned folder is only copied
    over: nothing in it is deleted."""
    if not os.path.isdir(_long(src)):
        target = os.path.realpath(dst) if os.path.islink(_long(dst)) else _long(dst)
        atomic_copy(Path(_long(src)), Path(target))
        return
    # copyfile, not copy2: NTFS mounts refuse some of copy2's metadata
    how = {"copy_function": shutil.copyfile, "ignore": _not_copied}
    if _kept_elsewhere(_long(dst)):
        shutil.copytree(_long(src), _long(dst), dirs_exist_ok=True, **how)
        return
    os.makedirs(_long(dst.parent), exist_ok=True)
    staged = dst.parent / f".{dst.name[:40]}.{os.getpid()}.tmp"
    _remove_path(staged)
    try:
        shutil.copytree(_long(src), _long(staged), **how)
        _remove_path(dst)
        os.replace(_long(staged), _long(dst))
    finally:
        _remove_path(staged)


def _pref_lines(path: Path) -> list:
    try:
        return path.read_text(encoding="utf-8", errors="surrogateescape").split("\n")
    except FileNotFoundError:
        return []


def _read_prefs(path: Path) -> dict:
    """{name: value as written in the file} from a prefs.js or user.js."""
    matches = (_PREF_LINE.match(line) for line in _pref_lines(path))
    return {m.group(1): m.group(2) for m in matches if m}


def _write_prefs(path: Path, changes: dict, base: Path = None):
    """Write [path]: [base]'s lines, if any, with [changes] applied. Lines that
    aren't changed, comments included, stay as they are."""
    lines = _pref_lines(base) if base else []
    while lines and not lines[-1]:
        lines.pop()
    left = dict(changes)
    for i, line in enumerate(lines):
        m = _PREF_LINE.match(line)
        if m and m.group(1) in changes:
            lines[i] = f'user_pref("{m.group(1)}", {changes[m.group(1)]});'
            left.pop(m.group(1), None)
    lines += [f'user_pref("{name}", {value});' for name, value in left.items()]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(line + "\n" for line in lines), encoding="utf-8", errors="surrogateescape")


def _portable_pref(name: str, value: str, skip: set) -> bool:
    if name == UUIDS_PREF or name.startswith(SKIP_PREF_PREFIXES) or _PATH_VALUE.search(value):
        return False
    return not any(name.endswith("." + ext_id) for ext_id in skip)


def _uuid_map(prefs: dict) -> dict:
    try:
        value = json.loads(json.loads(prefs[UUIDS_PREF]))
        return value if isinstance(value, dict) else {}
    except (KeyError, TypeError, ValueError):
        return {}


def _read_json(path: Path, default):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    return value if isinstance(value, type(default)) else default


def _safe_name(name) -> bool:
    return isinstance(name, str) and name not in ("", ".", "..") and "/" not in name and "\\" not in name


def _installed_extensions(profile_dir: Path):
    """Ids of the add-ons installed in this profile, or None if unknown."""
    addons = _read_json(profile_dir / "extensions.json", {}).get("addons")
    if not isinstance(addons, list):
        return None
    return {a.get("id") for a in addons
            if isinstance(a, dict) and a.get("type") == "extension" and a.get("location") == "app-profile"}


def _storage_dirs(root: Path) -> dict:
    """{extension uuid: its storage/default folders, one per container}."""
    try:
        names = os.listdir(_long(root / "storage" / "default"))
    except OSError:
        return {}
    out = {}
    for name in sorted(names):
        if name.startswith("moz-extension+++"):
            out.setdefault(name[len("moz-extension+++"):].split("^")[0], []).append(name)
    return out


def _override_entries(overrides: dict):
    """(kind, name, entry) for each setting in an extension-settings.json."""
    for kind, names in overrides.items():
        if isinstance(names, dict):
            for name, entry in names.items():
                if isinstance(entry, dict) and isinstance(entry.get("precedenceList"), list):
                    yield kind, name, entry


def _overrides_of(overrides: dict, ids) -> dict:
    """Only what the extensions in [ids] set."""
    out = {}
    for kind, name, entry in _override_entries(overrides):
        items = [i for i in entry["precedenceList"] if isinstance(i, dict) and i.get("id") in ids]
        if items:
            out.setdefault(kind, {})[name] = {**entry, "precedenceList": items}
    if out and "version" in overrides:
        out["version"] = overrides["version"]
    return out


def _merge_overrides(dest: dict, incoming: dict) -> dict:
    """[dest] with each incoming extension's entry put in place of its own.
    Other extensions' entries stay, newest first as Zen keeps them."""
    out = json.loads(json.dumps(dest))
    if "version" in incoming:
        out.setdefault("version", incoming["version"])
    for kind, name, entry in _override_entries(incoming):
        target = out.setdefault(kind, {}).setdefault(name, {**entry, "precedenceList": []})
        ids = {i.get("id") for i in entry["precedenceList"]}
        items = [i for i in target.get("precedenceList", []) if i.get("id") not in ids]
        target["precedenceList"] = sorted(items + entry["precedenceList"],
                                          key=lambda i: i.get("installDate", 0), reverse=True)
    return out


def _repoint(text: str, remap: dict) -> str:
    """moz-extension:// links, moved to the ids extensions have here."""
    for old, new in remap.items():
        text = text.replace(f"moz-extension://{old}", f"moz-extension://{new}")
    return text


def _private_copy(db: Path, folder: Path) -> Path:
    """A copy of a SQLite file and its write-ahead log, safe to open: opening
    the original would write to it."""
    folder.mkdir(parents=True, exist_ok=True)
    copy = folder / db.name
    for suffix in ("", "-wal"):
        src = db.with_name(db.name + suffix)
        if src.exists():
            shutil.copyfile(src, copy.with_name(copy.name + suffix))
    return copy


def _finish_db(con):
    con.commit()
    con.execute("PRAGMA journal_mode=DELETE")  # one self-contained file
    con.execute("VACUUM")  # deleted rows must not linger in free pages


def _export_sync_db(src: Path, dst: Path, skip: set):
    with tempfile.TemporaryDirectory() as tmp:
        copy = _private_copy(src, Path(tmp))
        con = sqlite3.connect(copy)
        try:
            # The mirror is Firefox Sync's copy of the same data (skipped
            # extensions included) and meta its bookkeeping: neither travels.
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            for table in tables & {"storage_sync_mirror", "meta"}:
                con.execute(f"DELETE FROM {table}")
            con.executemany("DELETE FROM storage_sync_data WHERE ext_id = ?", [(i,) for i in skip])
            con.execute("UPDATE storage_sync_data SET sync_change_counter = 1")
            _finish_db(con)
        finally:
            con.close()
        atomic_copy(copy, dst)


def _merge_sync_db(dest: Path, src: Path, work: Path, skip: set) -> Path:
    """The profile's storage.sync with the export's extensions laid over it."""
    if not dest.exists():
        return src
    merged = _private_copy(dest, work / "db")
    source = _private_copy(src, work / "db-src")
    con, other = sqlite3.connect(merged), sqlite3.connect(source)
    try:
        rows = other.execute("SELECT ext_id, data FROM storage_sync_data").fetchall()
        # A change counter above 0 makes Firefox Sync upload these rather
        # than overwrite them with what it last saw.
        con.executemany(
            "INSERT OR REPLACE INTO storage_sync_data (ext_id, data, sync_change_counter) VALUES (?, ?, 1)",
            [r for r in rows if r[0] not in skip])
        _finish_db(con)
    finally:
        con.close()
        other.close()
    return merged


def export_settings(profile_dir: Path, dest: Path, skip: set) -> dict:
    """Write this profile's mods, preferences and extension settings to [dest]."""
    info = {"extensions": [], "uuids": {}, "travel": {}, "prefs": 0, "mods": 0}
    for rel in SETTINGS_FILES + SETTINGS_TREES:
        if (profile_dir / rel).exists():
            _replace_path(profile_dir / rel, dest / rel)
    info["mods"] = len(_read_json(profile_dir / "zen-themes.json", {}))

    names, uuids = set(), {}
    for rel in PREF_FILES:
        if not (profile_dir / rel).exists():
            continue
        prefs = _read_prefs(profile_dir / rel)
        if rel == "prefs.js":
            uuids = _uuid_map(prefs)
        kept = {k: v for k, v in prefs.items() if _portable_pref(k, v, skip)}
        _write_prefs(dest / rel, kept)
        names.update(kept)
    info["prefs"] = len(names)

    installed = _installed_extensions(profile_dir)
    storage = _storage_dirs(profile_dir)
    for ext_id, uuid in uuids.items():
        if (not _safe_name(ext_id) or not _safe_name(uuid) or ext_id in skip
                or ext_id.endswith(("@mozilla.org", "@mozilla.com", "@search.mozilla.org"))
                or (installed is not None and ext_id not in installed)):
            continue
        info["travel"][ext_id] = uuid
        dirs = storage.get(uuid, [])
        for name in dirs:
            _replace_path(profile_dir / "storage" / "default" / name, dest / "storage" / "default" / name)
        data = profile_dir / "browser-extension-data" / ext_id
        if data.is_dir():
            _replace_path(data, dest / "browser-extension-data" / ext_id)
        if dirs:
            info["uuids"][ext_id] = uuid
        if dirs or data.is_dir():
            info["extensions"].append(ext_id)

    overrides = _overrides_of(_read_json(profile_dir / OVERRIDES, {}), info["travel"])
    if overrides:
        atomic_write_text(dest / OVERRIDES, json.dumps(overrides))
    permissions = _read_json(profile_dir / EXT_PREFS, {})
    if permissions:
        atomic_write_text(dest / EXT_PREFS,
                          json.dumps({k: v for k, v in permissions.items() if k not in skip}))
    if (profile_dir / SYNC_DB).exists():
        try:
            _export_sync_db(profile_dir / SYNC_DB, dest / SYNC_DB, skip)
        except sqlite3.Error as e:
            raise RuntimeError(f"Can't read extension sync storage: {e}")

    atomic_write_text(dest / "settings.json", json.dumps(info, indent=2))
    return info


def plan_settings_import(profile_dir: Path, src: Path, work: Path, skip: set) -> list:
    """What importing [src] changes: [(path in the profile, what to put there
    or None to delete it)]. Merged files are prepared in [work]; the profile is
    only read."""
    info = _read_json(src / "settings.json", {})
    if not info:
        raise RuntimeError("The settings on the drive are missing or damaged, so nothing was changed. Export "
                           "again on the other PC, or turn off Sync mods and settings to import tabs only.")
    plan = [(rel, src / rel) for rel in SETTINGS_FILES + SETTINGS_TREES if (src / rel).exists()]

    dest_prefs = _read_prefs(profile_dir / "prefs.js")
    uuids = _uuid_map(dest_prefs)
    new_uuids = dict(uuids)
    src_uuids = info.get("uuids") or {}
    here, there = _storage_dirs(profile_dir), _storage_dirs(src)
    for ext_id in info.get("extensions") or []:
        if not _safe_name(ext_id) or ext_id in skip:
            continue
        data = src / "browser-extension-data" / ext_id
        if data.is_dir():
            plan.append((f"browser-extension-data/{ext_id}", data))
        uuid = src_uuids.get(ext_id)
        if not _safe_name(uuid):
            continue
        # The storage folders are named after the other PC's internal id, so
        # this profile takes that id over and drops its own folders.
        new_uuids[ext_id] = uuid
        incoming = there.get(uuid, [])
        plan += [(f"storage/default/{n}", src / "storage" / "default" / n) for n in incoming]
        stale = {n for u in (uuid, uuids.get(ext_id)) if _safe_name(u) for n in here.get(u, [])}
        plan += [(f"storage/default/{n}", None) for n in sorted(stale - set(incoming))]

    # Extensions with no data to bring: keep the id they have here, or take
    # the other PC's if they have none, and repoint its links to match.
    travel = {i: u for i, u in (info.get("travel") or src_uuids).items()
              if _safe_name(i) and _safe_name(u) and i not in skip}
    for ext_id, uuid in travel.items():
        new_uuids.setdefault(ext_id, uuid)
    remap = {u: new_uuids[i] for i, u in travel.items() if new_uuids[i] != u}

    incoming_overrides = _overrides_of(_read_json(src / OVERRIDES, {}), set(travel))
    if incoming_overrides:
        incoming_overrides = json.loads(_repoint(json.dumps(incoming_overrides), remap))
        merged = _merge_overrides(_read_json(profile_dir / OVERRIDES, {}), incoming_overrides)
        atomic_write_text(work / OVERRIDES, json.dumps(merged))
        plan.append((OVERRIDES, work / OVERRIDES))

    for rel in PREF_FILES:
        changes = {k: _repoint(v, remap) for k, v in _read_prefs(src / rel).items()
                   if _portable_pref(k, v, skip)}
        if rel == "prefs.js" and new_uuids != uuids:
            changes[UUIDS_PREF] = json.dumps(json.dumps(new_uuids, separators=(",", ":")))
        if changes:
            _write_prefs(work / rel, changes, base=profile_dir / rel)
            plan.append((rel, work / rel))

    granted = {k: v for k, v in _read_json(src / EXT_PREFS, {}).items() if k not in skip}
    if granted:
        merged = {**_read_json(profile_dir / EXT_PREFS, {}), **granted}
        atomic_write_text(work / EXT_PREFS, json.dumps(merged))
        plan.append((EXT_PREFS, work / EXT_PREFS))

    if (src / SYNC_DB).exists():
        try:
            plan.append((SYNC_DB, _merge_sync_db(profile_dir / SYNC_DB, src / SYNC_DB, work, skip)))
        except sqlite3.Error as e:
            raise RuntimeError(f"Can't merge extension sync storage: {e}")
        plan += [(SYNC_DB + "-wal", None), (SYNC_DB + "-shm", None)]
    return plan


def _prune_backup_settings(profile_dir: Path):
    """Old backups keep their tabs but give up their (large) settings copy."""
    root = profile_dir / "zen_tab_sync_backups"
    with_settings = sorted(
        (d for d in root.iterdir() if _STAMPED_DIR.match(d.name) and (d / SETTINGS_DIR).is_dir()),
        key=lambda d: d.name, reverse=True)
    for d in with_settings[BACKUPS_WITH_SETTINGS:]:
        info = _read_backup_info(d)
        info.pop("settings_files", None)
        info.pop("settings_absent", None)
        try:
            atomic_write_text(d / "backup.json", json.dumps(info, indent=2))
            _remove_path(d / SETTINGS_DIR)
        except OSError:
            pass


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


def _short_error(e: Exception) -> str:
    """One line of an error: copytree's lists every file that failed."""
    if isinstance(e, shutil.Error) and e.args and e.args[0]:
        src, _dst, why = e.args[0][0]
        return f"{src}: {why}"
    return str(e)


def _note_settings(profile_dir: Path, epoch):
    """Remember which export's settings Zen here holds (None: no longer known)."""
    try:
        if epoch is None:
            (profile_dir / STATE_FILE).unlink(missing_ok=True)
        else:
            atomic_write_text(profile_dir / STATE_FILE, json.dumps({"settings_export": epoch}))
    except OSError:
        pass  # only the window's "matches the drive" depends on it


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
    settings_info, settings_error = None, None
    try:
        _remove_path(latest_dir / SETTINGS_DIR)  # never leave an older export's behind
        if get_setting(config, "sync_settings"):
            settings_info = export_settings(profile_dir, latest_dir / SETTINGS_DIR, skipped_extensions(config))
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as e:
        settings_error = _short_error(e)  # the tabs still go
        shutil.rmtree(_long(latest_dir / SETTINGS_DIR), ignore_errors=True)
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
    if settings_info:
        manifest["settings"] = {"mods": settings_info["mods"], "prefs": settings_info["prefs"],
                                "extensions": len(settings_info["extensions"])}
    atomic_write_text(latest_dir / "manifest.json", json.dumps(manifest, indent=2))
    pruned = []
    if keep_history:
        tabs_only = {k: v for k, v in manifest.items() if k != "settings"}  # history holds no settings
        atomic_write_text(history_dir / "manifest.json", json.dumps(tabs_only, indent=2))
        pruned = prune_history(sync_dir, int(get_setting(config, "history_keep")))
    if settings_info:
        _note_settings(profile_dir, manifest["exported_epoch"])
    return {"copied": copied, "missing": missing, "manifest": manifest, "pruned": pruned,
            "settings_error": settings_error}


def _new_backup_dir(profile_dir: Path) -> Path:
    base = profile_dir / "zen_tab_sync_backups" / time.strftime(STAMP_FORMAT)
    d, n = base, 1
    while d.exists():
        d = base.with_name(f"{base.name}-{n}")
        n += 1
    return d


def _backup_path(backup_dir: Path, rel: str) -> Path:
    """Where a backup keeps [rel]. 1.x and 2.0 restore whatever "files" and
    "absent_before" list and can't handle folders, so settings are kept apart."""
    return backup_dir / rel if rel in SYNC_FILES else backup_dir / SETTINGS_DIR / rel


def _restore_into_profile(config: dict, reason: str, source: dict, make_plan) -> dict:
    """Change the Zen profile after backing up what's there now. [make_plan] is
    called with the profile and a scratch folder and returns [(path in the
    profile, what to put there or None to delete it)]. Paths that didn't exist
    are recorded too, so undoing an import takes away what it added."""
    _refuse_if_zen_running()
    profile_dir = find_profile_dir(config)
    backup_dir = _new_backup_dir(profile_dir)
    summary_before = read_summary(profile_dir)

    with tempfile.TemporaryDirectory() as work:
        # Back up everything and record it before the profile is touched, so a
        # failure partway can still be undone exactly from this backup.
        try:
            plan = make_plan(profile_dir, Path(work))
            saved, absent = [], []
            for rel, src in plan:
                if os.path.exists(_long(profile_dir / rel)):
                    _replace_path(profile_dir / rel, _backup_path(backup_dir, rel))
                    saved.append(rel)
                elif src is not None:
                    absent.append(rel)
        except BaseException as e:
            shutil.rmtree(_long(backup_dir), ignore_errors=True)  # nothing to restore from it
            if isinstance(e, OSError):
                raise RuntimeError(f"Couldn't back up what's there now, so nothing was changed: {_short_error(e)}")
            raise
        info = {
            "created_at": backup_dir.name[:15],
            "created_epoch": time.time(),
            "reason": reason,
            "source": source,
            "files": [r for r in saved if r in SYNC_FILES],
            "absent_before": [r for r in absent if r in SYNC_FILES],
            "summary": summary_before,
            "app_version": APP_VERSION,
        }
        settings = [r for r, _src in plan if r not in SYNC_FILES]
        if settings:
            info["settings_files"] = [r for r in saved if r not in SYNC_FILES]
            info["settings_absent"] = [r for r in absent if r not in SYNC_FILES]
        if saved or absent:
            atomic_write_text(backup_dir / "backup.json", json.dumps(info, indent=2))

        try:
            for rel, src in plan:
                if src is None:
                    _remove_path(profile_dir / rel)
                else:
                    _replace_path(src, profile_dir / rel)
        except OSError as e:
            raise RuntimeError(f"Couldn't finish copying ({e}). Restore the newest backup in History "
                               "to put back what was there.")
    if settings:
        _prune_backup_settings(profile_dir)
    return {"restored": [r for r, src in plan if src is not None and r in SYNC_FILES],
            "removed": [r for r, src in plan if src is None and r in SYNC_FILES and r in saved],
            "backup_dir": str(backup_dir),
            "settings": sum(1 for r, src in plan if src is not None and r not in SYNC_FILES)}


def _session_plan(folder: Path, files: list) -> list:
    return [(rel, folder / rel) for rel in files if (folder / rel).exists()]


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

    def make_plan(profile_dir, work):
        plan = _session_plan(latest_dir, manifest["files"])
        if _settings_to_import(config, manifest):
            plan += plan_settings_import(profile_dir, latest_dir / SETTINGS_DIR, work, skipped_extensions(config))
        return plan

    result = _restore_into_profile(config, "import", source, make_plan)
    if _settings_to_import(config, manifest):
        _note_settings(find_profile_dir(config), manifest.get("exported_epoch"))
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
    return _restore_into_profile(config, "restore-export", source,
                                 lambda _profile, _work: _session_plan(folder, manifest["files"]))


def restore_backup(config: dict, name: str, with_settings: bool = True) -> dict:
    """Put a backup from zen_tab_sync_backups back into Zen (backing up first).
    Undo takes everything back; History can ask for the tabs alone."""
    profile_dir = find_profile_dir(config)
    if not _STAMPED_DIR.match(name) or "/" in name or "\\" in name:
        raise RuntimeError(f"Not a backup: {name}")
    folder = profile_dir / "zen_tab_sync_backups" / name
    if not folder.is_dir():
        raise RuntimeError(f"Backup {name} no longer exists.")
    info = _read_backup_info(folder)
    settings = info.get("settings_files", []), info.get("settings_absent", [])
    if not with_settings:
        settings = [], []
    saved = [rel for rel in SYNC_FILES if (folder / rel).exists()] + settings[0]
    absent = info.get("absent_before", []) + settings[1]
    plan = [(rel, _backup_path(folder, rel) if rel in saved else None)
            for rel in saved + [r for r in absent if r not in saved]
            if isinstance(rel, str) and not Path(rel).is_absolute() and ".." not in Path(rel).parts]
    result = _restore_into_profile(config, "restore-backup", {"backup": name}, lambda _profile, _work: plan)
    if any(settings):
        _note_settings(profile_dir, None)
    return result


def _read_backup_info(folder: Path) -> dict:
    return _read_json(folder / "backup.json", {})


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
            "has_settings": bool(info.get("settings_files") or info.get("settings_absent")),
        })
    return out


def summarize_folder(folder: Path):
    """read_summary for a history export or backup folder (slow on a big
    session: run it off the UI thread)."""
    return read_summary(Path(folder))


def _settings_to_import(config: dict, manifest) -> dict:
    """Counts of the settings an import of [manifest] brings, or None."""
    return (manifest or {}).get("settings") if get_setting(config, "sync_settings") else None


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
    settings = _settings_to_import(config, manifest)
    state["import_settings"] = settings_text(settings) if settings else ""
    state["summary"] = read_summary(sync_dir / "latest") if manifest else None
    state["latest_epoch"] = (manifest.get("exported_epoch") or parse_stamp(manifest.get("exported_at"))) if manifest else None

    # This PC's side: what Zen has now, and when it last wrote it
    local_sessions = profile_dir / "zen-sessions.jsonlz4" if profile_dir else None
    state["local_summary"] = read_summary(profile_dir) if profile_dir else None
    try:
        state["local_mtime"] = local_sessions.stat().st_mtime if local_sessions else None
    except OSError:
        state["local_mtime"] = None
    tabs_match = bool(
        manifest and local_sessions
        and same_content(local_sessions, sync_dir / "latest" / "zen-sessions.jsonlz4")
    )
    state["settings_pending"] = bool(
        tabs_match and state["import_settings"]
        and _read_json(profile_dir / STATE_FILE, {}).get("settings_export") != manifest.get("exported_epoch")
    )
    state["in_sync"] = tabs_match and not state["settings_pending"]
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

def plural(value: int, word: str) -> str:
    return f"{value} {word}" + ("" if value == 1 else "s")


def settings_text(counts: dict) -> str:
    """"3 mods, 120 preferences, settings of 8 extensions"."""
    return (f"{plural(counts.get('mods', 0), 'mod')}, {plural(counts.get('prefs', 0), 'preference')}, "
            f"settings of {plural(counts.get('extensions', 0), 'extension')}")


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
            if result["manifest"].get("settings"):
                print("  with " + settings_text(result["manifest"]["settings"]))
            if result["settings_error"]:
                print(f"  (!) settings were not exported: {result['settings_error']}")
        elif action == "import":
            result = do_import(config)
            print(f"Imported {len(result['restored'])} file(s). Backup at {result['backup_dir']}")
            if result["settings"]:
                print("  with " + settings_text(result["manifest"]["settings"]))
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
