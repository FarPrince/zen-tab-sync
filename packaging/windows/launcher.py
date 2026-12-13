"""ZenTabSync.exe: a small launcher for Zen Tab Sync on Windows.

The app's window is PySide6 (Qt Quick), which is far too big to bundle in a
one-file exe that lives on a shared drive. So this exe carries only the
app's own files and runs them with the Python already installed on the PC:

1. Find Python 3.9+ (the py launcher, then python on PATH). If there is
   none, offer to install it with winget, or open python.org.
2. Check that Python has PySide6 6.9+. If not, offer to install it with
   pip (--user, so no admin rights), in a console window that shows the
   progress.
3. Run zen_tab_sync.py with pythonw, so no console stays open.

The app's files come from beside the exe when they're there (a portable
folder on the shared drive), otherwise from the copy inside the exe,
unpacked once per build (keyed by a hash of the files) to
%LOCALAPPDATA%\\ZenTabSync. Either way
ZEN_TAB_SYNC_HOME points at the exe's folder, so the config file and the
sync/ folder stay beside the exe as they did in 1.x.

ZenTabSync.exe --cli export|import|status runs the command line in the
console it was started from; it needs no PySide6.

Standard library only: this file is what PyInstaller freezes.
"""

import ctypes
import hashlib
import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

APP_VERSION = "2.1.1"
APP_FILES = ["zen_tab_sync.py", "zen_tab_sync_qt.py", "qml", "assets"]
MIN_PYTHON = (3, 9)
MIN_PYSIDE6 = (6, 9)
PYSIDE6_PIP = "PySide6-Essentials>=6.9"
TITLE = "Zen Tab Sync"

MB_OK, MB_YESNO, MB_ICONERROR, MB_ICONQUESTION, MB_ICONWARNING, IDYES = 0x0, 0x4, 0x10, 0x20, 0x30, 6
CREATE_NEW_CONSOLE, CREATE_NO_WINDOW = 0x00000010, 0x08000000

EXE_DIR = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
LOCAL = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "ZenTabSync"
LOG = LOCAL / "launcher.log"
PYTHON_CACHE = LOCAL / "python.txt"  # the Python that worked last time, tried first


def message(text, flags=MB_OK):
    return ctypes.windll.user32.MessageBoxW(None, text, TITLE, flags)


def log(text):
    try:
        LOCAL.mkdir(parents=True, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + text + "\n")
    except OSError:
        pass


# ---- the app's files ---------------------------------------------------------

def bundle_id(bundled: Path) -> str:
    """A short hash of the bundled app files, so a rebuilt exe never runs an
    older unpacked copy that has the same version number."""
    h = hashlib.sha256()
    for name in APP_FILES:
        src = bundled / name
        files = sorted(src.rglob("*")) if src.is_dir() else [src]
        for f in files:
            if f.is_file():
                h.update(f.relative_to(bundled).as_posix().encode() + b"\0" + f.read_bytes())
    return h.hexdigest()[:12]


def app_dir() -> Path:
    if (EXE_DIR / "zen_tab_sync.py").exists() and (EXE_DIR / "qml" / "Main.qml").exists():
        return EXE_DIR
    bundled = Path(getattr(sys, "_MEIPASS", EXE_DIR))
    target = LOCAL / f"app-{APP_VERSION}-{bundle_id(bundled)}"
    if not (target / "zen_tab_sync.py").exists():
        for old in LOCAL.glob("app-*"):  # earlier builds; one still running keeps its files
            if old != target:
                shutil.rmtree(old, ignore_errors=True)
        tmp = LOCAL / f".app-{APP_VERSION}-{os.getpid()}"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        for name in APP_FILES:
            src = bundled / name
            if src.is_dir():
                shutil.copytree(src, tmp / name)
            elif src.exists():
                shutil.copy2(src, tmp / name)
        try:
            os.replace(tmp, target)
        except OSError:  # another launch got there first
            shutil.rmtree(tmp, ignore_errors=True)
    return target


# ---- Python and PySide6 ---------------------------------------------------------

PROBE = (
    "import sys;print(sys.executable);print('%d.%d' % sys.version_info[:2])\n"
    "try:\n import PySide6;print(PySide6.__version__)\n"
    "except Exception:\n print('')"
)


def probe(cmd):
    """(python.exe path, (major, minor), PySide6 version tuple or None), or None."""
    try:
        out = subprocess.run(cmd + ["-c", PROBE], capture_output=True, text=True, timeout=60,
                             creationflags=CREATE_NO_WINDOW).stdout.splitlines()
    except (OSError, subprocess.TimeoutExpired):
        return None
    if len(out) < 2:
        return None
    try:
        version = tuple(int(x) for x in out[1].split("."))
        qt = tuple(int(x) for x in out[2].split(".")[:2]) if len(out) > 2 and out[2] else None
    except ValueError:
        return None
    return out[0], version, qt


def find_python():
    """The best Python found: one with PySide6 if any has it, else the newest.
    The one that worked last time is tried alone first, so a normal start
    probes a single interpreter."""
    try:
        last = PYTHON_CACHE.read_text(encoding="utf-8").strip()
    except OSError:
        last = ""
    if last and Path(last).exists():
        r = probe([last])
        if r and r[1] >= MIN_PYTHON and r[2] and r[2] >= MIN_PYSIDE6:
            return r
    best = scan_pythons()
    if best and best[2] and best[2] >= MIN_PYSIDE6:
        try:
            LOCAL.mkdir(parents=True, exist_ok=True)
            PYTHON_CACHE.write_text(best[0], encoding="utf-8")
        except OSError:
            pass
    return best


def scan_pythons():
    candidates = []
    if shutil.which("py"):
        candidates.append(["py", "-3"])
    for name in ("python", "python3"):
        exe = shutil.which(name)
        # The Microsoft Store's stub in WindowsApps opens the Store instead of running
        if exe and "WindowsApps" not in exe:
            candidates.append([exe])
    for root in filter(None, [os.environ.get("LOCALAPPDATA"), os.environ.get("ProgramFiles")]):
        base = Path(root) / ("Programs\\Python" if root == os.environ.get("LOCALAPPDATA") else "")
        for exe in sorted(base.glob("Python3*\\python.exe"), reverse=True):
            candidates.append([str(exe)])
    found = []
    results = [None] * len(candidates)  # each probe starts a Python: run them side by side

    def run(i):
        results[i] = probe(candidates[i])
    threads = [threading.Thread(target=run, args=(i,)) for i in range(len(candidates))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    for r in results:
        if r and r[1] >= MIN_PYTHON and r[0] not in (f[0] for f in found):
            found.append(r)
    if not found:
        return None
    with_qt = [f for f in found if f[2] and f[2] >= MIN_PYSIDE6]
    return (with_qt or sorted(found, key=lambda f: f[1], reverse=True))[0]


def run_in_console(cmd) -> int:
    """Run [cmd] in its own console window, so its progress shows, and wait."""
    return subprocess.run(cmd, creationflags=CREATE_NEW_CONSOLE).returncode


def install_python() -> bool:
    if not shutil.which("winget"):
        if message("Zen Tab Sync needs Python 3.9 or newer, and none was found.\n\n"
                   "Open python.org to download it? Tick \"Add python.exe to PATH\" in the installer, "
                   "then start Zen Tab Sync again.", MB_YESNO | MB_ICONQUESTION) == IDYES:
            webbrowser.open("https://www.python.org/downloads/windows/")
        return False
    if message("Zen Tab Sync needs Python 3.9 or newer, and none was found.\n\n"
               "Install Python 3.13 for your user now, with winget? A console window shows the progress.",
               MB_YESNO | MB_ICONQUESTION) != IDYES:
        return False
    code = run_in_console(["winget", "install", "--exact", "--id", "Python.Python.3.13", "--scope", "user",
                           "--accept-package-agreements", "--accept-source-agreements"])
    log(f"winget install Python exited {code}")
    return code == 0


def install_pyside6(python, have) -> bool:
    why = f"PySide6 {have[0]}.{have[1]} is too old" if have else "PySide6 isn't installed"
    if message(f"Zen Tab Sync's window needs PySide6 6.9 or newer (Qt for Python), and {why} in\n{python}\n\n"
               "Install it now from PyPI? It's about 100 MB, for your user only (no admin rights needed). "
               "A console window shows the progress.", MB_YESNO | MB_ICONQUESTION) != IDYES:
        return False
    code = run_in_console([python, "-m", "pip", "install", "--user", "--upgrade", PYSIDE6_PIP])
    log(f"pip install PySide6 with {python} exited {code}")
    if code != 0:
        message(f"Installing PySide6 didn't work (pip exited with {code}).\n\nYou can try it yourself in a terminal:\n"
                f"  \"{python}\" -m pip install --user \"{PYSIDE6_PIP}\"", MB_OK | MB_ICONERROR)
        return False
    return True


# ---- run ----------------------------------------------------------------------

def app_env():
    env = dict(os.environ)
    env["ZEN_TAB_SYNC_HOME"] = str(EXE_DIR)
    env["ZEN_TAB_SYNC_LAUNCHER"] = "1"
    return env


def console_streams():
    """stdin/stdout/stderr for the CLI. This exe is a GUI program, so it starts with no usable
    standard streams: take the ones a redirect (> out.txt) gave it, else the console it was
    started from, and hand them to Python explicitly (a child doesn't get them by itself)."""
    import msvcrt
    k = ctypes.windll.kernel32
    k.GetStdHandle.restype = ctypes.c_void_p
    attached = k.AttachConsole(-1)

    def stream(n, mode, console):
        h = k.GetStdHandle(n)
        if h and h != ctypes.c_void_p(-1).value:
            try:
                return os.fdopen(msvcrt.open_osfhandle(h, 0), mode, closefd=False)
            except OSError:
                pass
        if attached:
            try:
                return open(console, mode)
            except OSError:
                pass
        return None
    return stream(-10, "rb", "CONIN$"), stream(-11, "wb", "CONOUT$"), stream(-12, "wb", "CONOUT$")


def run_cli(args) -> int:
    stdin, stdout, stderr = console_streams()
    found = find_python()
    if not found:
        if stderr:
            stderr.write(b"Zen Tab Sync needs Python 3.9 or newer. Install it from python.org.\n")
            stderr.flush()
        return 1
    script = app_dir() / "zen_tab_sync.py"
    return subprocess.run([found[0], str(script)] + args, env=app_env(),
                          stdin=stdin, stdout=stdout, stderr=stderr).returncode


def run_gui() -> int:
    found = find_python()
    if not found:
        if not install_python():
            return 1
        found = find_python()
        if not found:
            message("Python was installed, but Windows hasn't picked it up yet. Start Zen Tab Sync again.",
                    MB_OK | MB_ICONWARNING)
            return 1
    python, _version, qt = found
    if not qt or qt < MIN_PYSIDE6:
        if not install_pyside6(python, qt):
            return 1
        found = probe([python])
        if not found or not found[2] or found[2] < MIN_PYSIDE6:
            message("PySide6 still can't be loaded. See " + str(LOG), MB_OK | MB_ICONERROR)
            return 1

    pythonw = Path(python).with_name("pythonw.exe")
    exe = str(pythonw if pythonw.exists() else python)
    script = app_dir() / "zen_tab_sync.py"
    LOCAL.mkdir(parents=True, exist_ok=True)
    err_path = LOCAL / "last-run.log"
    with open(err_path, "w", encoding="utf-8") as err:
        proc = subprocess.Popen([exe, str(script)], env=app_env(), cwd=str(script.parent),
                                stdout=err, stderr=err, creationflags=CREATE_NO_WINDOW)
    # A window that fails to start would otherwise vanish without a word
    for _ in range(40):
        time.sleep(0.25)
        code = proc.poll()
        if code is None:
            continue
        if code != 0:
            try:
                tail = err_path.read_text(encoding="utf-8", errors="replace")[-1500:]
            except OSError:
                tail = ""
            message(f"Zen Tab Sync stopped right after starting (exit code {code}).\n\n{tail}", MB_OK | MB_ICONERROR)
        return code
    return 0


def main() -> int:
    args = sys.argv[1:]
    try:
        if "--cli" in args or "--version" in args or "-h" in args or "--help" in args:
            return run_cli(args)
        return run_gui()
    except Exception as e:  # a launcher must never fail silently
        log(f"launcher error: {type(e).__name__}: {e}")
        message(f"Zen Tab Sync couldn't start: {e}", MB_OK | MB_ICONERROR)
        return 1


if __name__ == "__main__":
    sys.exit(main())
