"""Zen Tab Sync's window: PySide6 + Qt Quick, styled with Material 3
Expressive (qml/M3E). This is only the bridge between the core in
zen_tab_sync.py and the QML in qml/: every export, import and restore goes
through the core's own functions, which keep their safety checks (Zen must
be closed, a backup is made before anything is overwritten).

Work that touches the disk runs on a worker thread; results come back to
the UI thread through Qt's queued signals.
"""

import configparser
import json
import math
import os
import platform
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import Property, QFileSystemWatcher, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication, QIcon, QPalette
from PySide6.QtQml import QQmlApplicationEngine

POLL_SECONDS = 4

# Zen's built-in workspace icons (chrome://browser/skin/zen-icons/selectable/
# <name>.svg) mapped to Material Icons code points that the bundled font has.
ZEN_ICONS = {
    "airplane": 0xe539, "basket": 0xe8cb, "bed": 0xe53a, "bell": 0xe7f4, "book": 0xea19,
    "bookmark": 0xe866, "briefcase": 0xe8f9, "brush": 0xe3ae, "bug": 0xe868, "build": 0xe869,
    "calendar": 0xe878, "camera": 0xe412, "car": 0xe531, "chat": 0xe0b7, "chart": 0xe24b,
    "code": 0xe86f, "coffee": 0xe541, "cloud": 0xe2bd, "credit-card": 0xe870, "flask": 0xea4b,
    "folder": 0xe2c7, "globe": 0xe80b, "heart": 0xe87d, "home": 0xe88a, "inbox": 0xe156,
    "layers": 0xe53b, "leaf": 0xea35, "logo-usd": 0xe227, "dollar": 0xe227, "music": 0xe405,
    "mail": 0xe0be, "map": 0xe55b, "moon": 0xe3a8, "palette": 0xe40a, "people": 0xe7fb,
    "pet": 0xe91d, "paw": 0xe91d, "planet": 0xe80b, "plant": 0xe545, "school": 0xe80c,
    "search": 0xe8b6, "settings": 0xe8b8, "star": 0xe838, "sun": 0xe430, "terminal": 0xe86f,
    "ticket": 0xe638, "trash": 0xe872, "video": 0xe04b, "weight": 0xeb43, "wrench": 0xe869,
    "game": 0xea28, "gamepad": 0xea28, "gift": 0xe8f6, "shopping": 0xe8cc, "cart": 0xe8cc,
    "news": 0xef42, "film": 0xe02c, "movie": 0xe02c, "image": 0xe3f4, "photo": 0xe3f4,
    "language": 0xe894, "mic": 0xe029, "person": 0xe7fd, "user": 0xe7fd, "lock": 0xe897,
    "flag": 0xe153, "explore": 0xe87a, "compass": 0xe87a, "cake": 0xe7e9, "trophy": 0xea23,
    "restaurant": 0xe56c, "food": 0xe56c, "hospital": 0xe548, "spa": 0xeb4c, "puzzle": 0xe87b,
}

# ---- a Material scheme from the desktop's accent color --------------------------
# The built-in schemes (qml/schemes.js) come from the M3E guideline's scheme-gen
# (Rust). For the accent, the same roles are built here at Material's tones,
# in CIELAB (Material's "tone" is L*), keeping the accent's own hue and chroma
# for the primary palette as scheme-gen does, so a gray accent gives a gray
# scheme rather than an invented color. No dependencies, so it works on
# Windows too.

def _srgb_to_lab(rgb):
    def lin(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(c) for c in rgb)
    x = (0.4124564 * r + 0.3575761 * g + 0.1804375 * b) / 0.95047
    y = 0.2126729 * r + 0.7151522 * g + 0.0721750 * b
    z = (0.0193339 * r + 0.1191920 * g + 0.9503041 * b) / 1.08883
    f = lambda t: t ** (1 / 3) if t > 216 / 24389 else (24389 / 27 * t + 16) / 116
    return 116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z))


def _lch_to_srgb(l, c, h):
    """sRGB 0..255 floats (may fall outside the gamut) for CIELAB L*, C*, h°."""
    a, b = c * math.cos(math.radians(h)), c * math.sin(math.radians(h))
    fy = (l + 16) / 116
    fx, fz = fy + a / 500, fy - b / 200
    inv = lambda t: t ** 3 if t ** 3 > 216 / 24389 else (116 * t - 16) / (24389 / 27)
    x, y, z = inv(fx) * 0.95047, inv(fy), inv(fz) * 1.08883
    r = 3.2404542 * x - 1.5371385 * y - 0.4985314 * z
    g = -0.9692660 * x + 1.8760108 * y + 0.0415560 * z
    bl = 0.0556434 * x - 0.2040259 * y + 1.0572252 * z
    enc = lambda u: 12.92 * u if u <= 0.0031308 else 1.055 * (u ** (1 / 2.4) if u > 0 else 0) - 0.055
    return [enc(u) * 255 for u in (r, g, bl)]


def _tone(hue, chroma, tone):
    """The color at Material tone [tone] (L*) with [hue], and as much of [chroma] as sRGB allows."""
    lo, hi = 0.0, chroma
    best = _lch_to_srgb(tone, 0, hue)
    for _ in range(18):
        mid = (lo + hi) / 2
        rgb = _lch_to_srgb(tone, mid, hue)
        if all(-0.5 <= v <= 255.5 for v in rgb):
            lo, best = mid, rgb
        else:
            hi = mid
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(v))) for v in best)


def scheme_from_accent(rgb, dark):
    l, a, b = _srgb_to_lab(rgb)
    hue = math.degrees(math.atan2(b, a)) % 360
    chroma = math.hypot(a, b)
    pal = {  # (hue, chroma) per palette, scaled down with a low-chroma (grayish) accent
        # the primary keeps the accent itself at tone 40 and, like scheme-gen, more chroma at the other tones
        "p40": (hue, chroma),
        "p": (hue, max(chroma, min(chroma * 2.2, 70))),
        "s": (hue + 25, min(22, max(4, chroma * .45))),
        "t": (hue + 60, min(32, max(6, chroma * .65))),
        "n": (hue, min(5, chroma * .12)),
        "nv": (hue, min(8, chroma * .2)),
    }
    t = lambda p, tone: _tone(pal[p][0], pal[p][1], tone)
    if not dark:
        roles = {
            "primary": t("p40", 40), "onPrimary": t("p", 100), "primaryContainer": t("p", 90), "onPrimaryContainer": t("p", 30),
            "inversePrimary": t("p", 80),
            "secondary": t("s", 40), "onSecondary": t("s", 100), "secondaryContainer": t("s", 90), "onSecondaryContainer": t("s", 30),
            "tertiary": t("t", 40), "onTertiary": t("t", 100), "tertiaryContainer": t("t", 90), "onTertiaryContainer": t("t", 30),
            "error": "#ba1a1a", "onError": "#ffffff", "errorContainer": "#ffdad6", "onErrorContainer": "#93000a",
            "surface": t("n", 98), "onSurface": t("n", 10), "onSurfaceVariant": t("nv", 30),
            "surfaceContainerLowest": t("n", 100), "surfaceContainerLow": t("n", 96), "surfaceContainer": t("n", 94),
            "surfaceContainerHigh": t("n", 92), "surfaceContainerHighest": t("n", 90),
            "inverseSurface": t("n", 20), "onInverseSurface": t("n", 95), "outline": t("nv", 50), "outlineVariant": t("nv", 80),
            "success": "#2a6a3c", "successContainer": "#b4f1c0", "onSuccessContainer": "#00391a",
        }
    else:
        roles = {
            "primary": t("p", 80), "onPrimary": t("p", 20), "primaryContainer": t("p", 30), "onPrimaryContainer": t("p", 90),
            "inversePrimary": t("p40", 40),
            "secondary": t("s", 80), "onSecondary": t("s", 20), "secondaryContainer": t("s", 30), "onSecondaryContainer": t("s", 90),
            "tertiary": t("t", 80), "onTertiary": t("t", 20), "tertiaryContainer": t("t", 30), "onTertiaryContainer": t("t", 90),
            "error": "#ffb4ab", "onError": "#690005", "errorContainer": "#93000a", "onErrorContainer": "#ffdad6",
            "surface": t("n", 6), "onSurface": t("n", 90), "onSurfaceVariant": t("nv", 80),
            "surfaceContainerLowest": t("n", 4), "surfaceContainerLow": t("n", 10), "surfaceContainer": t("n", 12),
            "surfaceContainerHigh": t("n", 17), "surfaceContainerHighest": t("n", 22),
            "inverseSurface": t("n", 90), "onInverseSurface": t("n", 20), "outline": t("nv", 60), "outlineVariant": t("nv", 30),
            "success": "#99d6a4", "successContainer": "#13512b", "onSuccessContainer": "#b4f1c0",
        }
    return roles


def kde_accent():
    """Plasma's accent color from kdeglobals ([General] AccentColor=r,g,b), or None."""
    path = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "kdeglobals"
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        cp.read(path, encoding="utf-8")
        value = cp.get("General", "AccentColor", fallback="")
        rgb = tuple(int(x) for x in value.split(",")[:3])
        return rgb if len(rgb) == 3 and all(0 <= v <= 255 for v in rgb) else None
    except (OSError, ValueError, configparser.Error):
        return None


def _space_icon(icon):
    """{kind, text} for a workspace icon: an emoji as itself, a Zen icon as a
    Material glyph, anything else as the workspace's first letter."""
    if isinstance(icon, str) and icon:
        if icon.startswith("chrome://") or icon.endswith(".svg"):
            name = icon.rsplit("/", 1)[-1].removesuffix(".svg")
            if name in ZEN_ICONS:
                return {"kind": "glyph", "text": chr(ZEN_ICONS[name])}
            for key, cp in ZEN_ICONS.items():
                if key in name:
                    return {"kind": "glyph", "text": chr(cp)}
            return {"kind": "letter", "text": ""}
        if len(icon) <= 8:
            return {"kind": "emoji", "text": icon}
    return {"kind": "letter", "text": ""}


def _side(summary):
    if not summary:
        return None
    spaces = []
    for s in summary.get("spaces") or [{"name": n, "icon": None, "tabs": c} for n, c in summary.get("workspaces", [])]:
        icon = _space_icon(s.get("icon"))
        if icon["kind"] == "letter":
            icon["text"] = (s.get("name") or "?").strip("()")[:1].upper()
        spaces.append({"name": s.get("name") or "?", "tabs": s.get("tabs", 0), "iconKind": icon["kind"], "icon": icon["text"]})
    return {"tabs": summary.get("total", 0), "pinned": summary.get("pinned", 0),
            "workspaces": len([s for s in spaces if s["name"] != "(unknown workspace)"]) or len(spaces),
            "spaces": spaces}


def _ago(epoch, now):
    if not epoch:
        return ""
    s = max(0, now - epoch)
    if s < 90:
        return "just now"
    if s < 3600:
        return f"{round(s / 60)} min ago"
    if s < 86400:
        return f"{round(s / 3600)} h ago"
    return ""


class _Results(QObject):
    """Lives on the UI thread; workers emit on it, so slots run on the UI thread."""
    done = Signal(str, object, object)  # kind, result, error message


class Backend(QObject):
    stateChanged = Signal()
    busyChanged = Signal()
    phaseChanged = Signal()
    historyChanged = Signal()
    accentChanged = Signal()
    checkedChanged = Signal()
    toast = Signal(str, bool, str)  # message, is error, action ("" / "history" / "undo" / "openzen")

    def __init__(self, core, app):
        super().__init__()
        self.core = core
        self.app = app
        self._state = {}
        self._checked_at = 0.0
        self._busy = ""
        self._phase = {}
        self._exports = []
        self._backups = []
        self._summaries = {}  # history/backup folder path -> summary, filled in lazily
        self._refreshing = False
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="zts-op")
        self._slow = ThreadPoolExecutor(max_workers=1, thread_name_prefix="zts-summary")
        self._results = _Results()
        self._results.done.connect(self._on_done)

        self._timer = QTimer(self)
        self._timer.setInterval(POLL_SECONDS * 1000)
        self._timer.timeout.connect(self.refresh)
        self._timer.start()
        self._accent_src = self._accent()  # re-read only when kdeglobals or the palette changes
        self._accent_cache = {}
        app.paletteChanged.connect(lambda *_: self._check_accent())
        self._watch_kdeglobals()

    # ---- properties -------------------------------------------------------

    @Property("QVariantMap", notify=stateChanged)
    def state(self):
        return self._state

    @Property(float, notify=checkedChanged)
    def checkedAt(self):
        """When the last poll finished (it emits even when the state is unchanged)."""
        return self._checked_at

    @Property(str, notify=busyChanged)
    def busy(self):
        return self._busy

    @Property("QVariantMap", notify=phaseChanged)
    def phase(self):
        return self._phase

    @Property("QVariantList", notify=historyChanged)
    def exports(self):
        return [dict(e, summary=_side(e["summary"] or self._summaries.get(e["path"]))) for e in self._exports]

    @Property("QVariantList", notify=historyChanged)
    def backups(self):
        return [dict(b, summary=_side(b["summary"] or self._summaries.get(b["path"]))) for b in self._backups]

    def _accent(self):
        """(r, g, b) and where it came from: Plasma's kdeglobals, else Qt's accent role (Windows' accent color)."""
        if platform.system() == "Linux":
            rgb = kde_accent()
            if rgb:
                return rgb, "KDE accent"
        c = self.app.palette().color(getattr(QPalette.ColorRole, "Accent", QPalette.ColorRole.Highlight))
        return (c.red(), c.green(), c.blue()), "Windows accent" if platform.system() == "Windows" else "Desktop accent"

    @Property("QVariantMap", notify=accentChanged)
    def accent(self):
        """The desktop accent and a light and dark scheme made from it."""
        rgb, label = self._accent_src
        if self._accent_cache.get("key") != (rgb, label):
            self._accent_cache = {"key": (rgb, label), "value": {
                "color": "#%02x%02x%02x" % rgb, "label": label,
                "light": json.dumps(scheme_from_accent(rgb, False)),
                "dark": json.dumps(scheme_from_accent(rgb, True)),
            }}
        return self._accent_cache["value"]

    def _watch_kdeglobals(self):
        """Follow accent changes in System Settings: KConfig replaces kdeglobals, so watch its folder too."""
        path = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "kdeglobals"
        if platform.system() != "Linux" or not path.parent.is_dir():
            return
        self._watcher = QFileSystemWatcher(self)
        self._watcher.addPath(str(path.parent))
        if path.exists():
            self._watcher.addPath(str(path))
        self._accent_debounce = QTimer(self, singleShot=True, interval=300)

        def changed(*_):
            if path.exists() and str(path) not in self._watcher.files():
                self._watcher.addPath(str(path))
            self._accent_debounce.start()
        self._accent_debounce.timeout.connect(self._check_accent)
        self._watcher.fileChanged.connect(changed)
        self._watcher.directoryChanged.connect(changed)

    def _check_accent(self):
        src = self._accent()
        if src != self._accent_src:
            self._accent_src = src
            self.accentChanged.emit()

    @Property("QVariantMap", constant=True)
    def initialSettings(self):
        """Settings read at startup, so the first frame has the right theme."""
        cfg = self.core.load_config()
        return {k: self.core.get_setting(cfg, k) for k in self.core.DEFAULT_SETTINGS}

    @Property(str, constant=True)
    def osLabel(self):
        return self.core.os_label()

    @Property(str, constant=True)
    def version(self):
        return self.core.APP_VERSION

    @Property(str, constant=True)
    def cliCommand(self):
        if os.environ.get("ZEN_TAB_SYNC_LAUNCHER"):
            return "ZenTabSync.exe --cli status"
        if Path(self.core.__file__).resolve().parent == Path("/usr/share/zen-tab-sync"):
            return "zen-tab-sync --cli status"
        return f"python3 {Path(self.core.__file__).name} --cli status"

    # ---- work on a thread ---------------------------------------------------

    def _submit(self, kind, fn, pool=None):
        def job():
            try:
                self._results.done.emit(kind, fn(), None)
            except RuntimeError as e:
                self._results.done.emit(kind, None, str(e))
            except Exception as e:  # keep the window alive; show what went wrong
                self._results.done.emit(kind, None, f"{type(e).__name__}: {e}")
        (pool or self._pool).submit(job)

    def _start(self, kind, fn):
        if self._busy:
            return False
        self._busy = kind
        self.busyChanged.emit()
        self._submit(kind, fn)
        return True

    @Slot()
    def refresh(self):
        if self._refreshing:
            return
        self._refreshing = True
        self._submit("state", lambda: self.core.get_state(self.core.load_config()))

    @Slot()
    def loadHistory(self):
        def load():
            cfg = self.core.load_config()
            try:
                exports = self.core.list_exports(cfg)
            except Exception:
                exports = []
            try:
                backups = self.core.list_backups(cfg)
            except Exception:
                backups = []
            return exports, backups
        self._submit("history", load, self._slow)

    def _fill_summaries(self):
        todo = [e["path"] for e in self._exports + self._backups
                if not e["summary"] and e["path"] not in self._summaries]
        if todo:
            def summarize():
                return {p: self.core.summarize_folder(p) for p in todo}
            self._submit("summaries", summarize, self._slow)

    def _on_done(self, kind, result, error):
        if kind == "state":
            self._refreshing = False
            if result is not None:
                if self._phase and result.get("zen_running"):
                    self._phase = {}  # Zen opened since: what we just did is old news
                    self.phaseChanged.emit()
                new = self._decorate(result)
                # Every poll makes a new map; only re-run the QML's bindings when something in it changed
                if {**new, "checkedAt": None} != {**self._state, "checkedAt": None}:
                    self._state = new
                    self.stateChanged.emit()
                self._checked_at = new["checkedAt"]
                self.checkedChanged.emit()
            return
        if kind == "history":
            self._exports, self._backups = result
            self.historyChanged.emit()
            self._fill_summaries()
            return
        if kind == "summaries":
            self._summaries.update({k: v for k, v in result.items() if v})
            self.historyChanged.emit()
            return

        self._busy = ""
        self.busyChanged.emit()
        if error:
            self.toast.emit(error, True, "")
        else:
            self._finish(kind, result)
        self.refresh()
        self.loadHistory()

    def _finish(self, kind, result):
        cfg = self.core.load_config()
        n_files = len(result.get("restored") or result.get("copied") or [])
        files = self.core.plural(n_files, "file")
        if result["manifest"].get("settings") if kind == "export" else result.get("settings"):
            files += " and your settings"
        if kind == "export":
            m = result["manifest"]
            side = _side(m.get("summary"))
            error = result.get("settings_error")
            self._phase = {"kind": "export", "tabs": side["tabs"] if side else 0, "skipped": bool(error)}
            if error:
                self.toast.emit(f"Exported {files}, but not your settings: {error}", True, "")
            else:
                self.toast.emit(f"Exported {files} to the shared drive.", False, "history")
        elif kind in ("import", "restore-export", "restore-backup"):
            backup = Path(result["backup_dir"]).name
            before = (self._state.get("local") or {}).get("tabs", 0)
            self._phase = {"kind": kind, "backup": backup, "before": before}
            if kind == "import":
                m = result["manifest"]
                self._phase["from"] = m.get("os_label") or m.get("os", "the other PC")
                self._phase["tabs"] = (_side(self._state.get("summary")) or {}).get("tabs", 0)
            opened = False
            if self.core.get_setting(cfg, "open_zen_after_import") and kind == "import":
                try:
                    self.core.open_zen()
                    opened = True
                except RuntimeError:
                    pass
            what = "Imported" if kind == "import" else "Restored"
            tail = "Opening Zen…" if opened else "Open Zen to see them."
            self.toast.emit(f"{what} {files}. {tail}", False, "undo")
        elif kind == "undo":
            self._phase = {}
            what = "tabs and settings" if result.get("settings") else "tabs"
            self.toast.emit(f"Put back the {what} from before.", False, "")
        self.phaseChanged.emit()

    def _decorate(self, st):
        """Add what the QML shows, so it doesn't have to know the core's shapes."""
        now = time.time()
        st = dict(st)
        local = _side(st.get("local_summary"))
        if local:
            if st.get("zen_running"):
                local["when"] = "Zen is running now"
            elif st.get("local_mtime"):
                ago = _ago(st["local_mtime"], now)
                local["when"] = "Zen last saved " + self.core.human_when(st["local_mtime"], now) + (f" ({ago})" if ago else "")
            else:
                local["when"] = ""
        st["local"] = local
        drive = _side(st.get("summary")) if st.get("latest_export") else None
        if st.get("latest_export"):
            m = st["latest_export"]
            drive = drive or {"tabs": 0, "pinned": 0, "workspaces": 0, "spaces": [], "unknown": True}
            drive["os"] = m.get("os", "?")
            drive["osLabel"] = m.get("os_label") or m.get("os", "?")
            drive["host"] = m.get("host", "?")
            drive["fromHere"] = bool(st.get("latest_from_here"))
            drive["settings"] = st.get("import_settings", "")
            epoch = st.get("latest_epoch")
            ago = _ago(epoch, now)
            drive["whenShort"] = self.core.human_when(epoch, now)
            drive["when"] = "Exported " + drive["whenShort"] + (f" ({ago})" if ago else "")
        st["drive"] = drive
        st["checkedAt"] = now
        return st

    # ---- actions ----------------------------------------------------------

    @Slot()
    def exportNow(self):
        self._start("export", lambda: self.core.do_export(self.core.load_config()))

    @Slot()
    def importNow(self):
        self._start("import", lambda: self.core.do_import(self.core.load_config()))

    @Slot(str)
    def restoreExport(self, name):
        self._start("restore-export", lambda: self.core.restore_export(self.core.load_config(), name))

    @Slot(str, bool)
    def restoreBackup(self, name, with_settings):
        self._start("restore-backup",
                    lambda: self.core.restore_backup(self.core.load_config(), name, with_settings))

    @Slot()
    def undoLast(self):
        backup = self._phase.get("backup")
        if backup:
            self._start("undo", lambda: self.core.restore_backup(self.core.load_config(), backup))

    @Slot()
    def clearPhase(self):
        if self._phase:
            self._phase = {}
            self.phaseChanged.emit()

    @Slot()
    def openZen(self):
        try:
            self.core.open_zen()
            self.toast.emit("Starting Zen…", False, "")
        except RuntimeError as e:
            self.toast.emit(str(e), True, "")

    @Slot(str)
    def copyText(self, text):
        QGuiApplication.clipboard().setText(text)
        self.toast.emit("Copied to the clipboard.", False, "")

    @Slot(str, str, result=str)
    def saveFolders(self, profile_dir, sync_dir):
        """Returns an error message, or "" when saved."""
        profile_dir, sync_dir = profile_dir.strip(), sync_dir.strip()
        if profile_dir and not Path(profile_dir).expanduser().is_dir():
            return f"No folder at {profile_dir}"
        self.core.save_os_config({
            "profile_dir": str(Path(profile_dir).expanduser()) if profile_dir else "",
            "sync_dir": str(Path(sync_dir).expanduser()) if sync_dir else "",
        })
        self.toast.emit(f"Settings saved for {self.core.os_label()}.", False, "")
        self.refresh()
        self.loadHistory()
        return ""

    @Slot(str, "QVariant")
    def saveSetting(self, key, value):
        if key not in self.core.DEFAULT_SETTINGS:
            return
        if key == "history_keep":
            value = int(value)
        self.core.save_os_config({key: value})
        self.refresh()

    @Slot(str, result=str)
    def urlToPath(self, url):
        return QUrl(url).toLocalFile() if url.startswith("file:") else url

    @Slot(str, result=str)
    def pathToUrl(self, path):
        p = Path(path).expanduser() if path else Path.home()
        while not p.exists() and p != p.parent:
            p = p.parent
        return QUrl.fromLocalFile(str(p)).toString()


def run(core) -> int:
    os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")
    QGuiApplication.setApplicationName("Zen Tab Sync")
    QGuiApplication.setOrganizationName("zen-tab-sync")
    QGuiApplication.setDesktopFileName("zen-tab-sync")  # Wayland app id = the .desktop file
    app = QGuiApplication(sys.argv)

    res = Path(__file__).resolve().parent
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        f = res / "assets" / "icons" / f"zen-tab-sync-{size}.png"
        if f.exists():
            icon.addFile(str(f))
    app.setWindowIcon(icon)

    backend = Backend(core, app)
    engine = QQmlApplicationEngine()
    engine.addImportPath(str(res / "qml"))
    engine.rootContext().setContextProperty("Backend", backend)
    engine.rootContext().setContextProperty("IconFontUrl", QUrl.fromLocalFile(
        str(res / "qml" / "M3E" / "fonts" / "MaterialIconsRound-Regular.otf")))
    root = os.environ.get("ZEN_TAB_SYNC_QML") or str(res / "qml" / "Main.qml")
    engine.load(QUrl.fromLocalFile(root))
    if not engine.rootObjects():
        return 1
    backend.refresh()
    backend.loadHistory()
    code = app.exec()
    backend._timer.stop()
    del engine  # before the backend, so bindings never see Backend go null
    backend._pool.shutdown(wait=True)  # never leave an import half-copied
    backend._slow.shutdown(wait=False, cancel_futures=True)
    return code
