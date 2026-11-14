@echo off
REM Build ZenTabSync.exe on Windows: a small launcher (packaging\windows\launcher.py)
REM with the app's own files inside. It runs them with the Python installed on the
REM PC and offers to install PySide6 (and Python, through winget) when missing,
REM so PySide6 itself is not bundled.
REM
REM   packaging\windows\build.bat
REM
REM Produces dist\ZenTabSync.exe. Needs any Python 3.9+ with pip on the build PC.

setlocal
cd /d "%~dp0..\.."

python -m pip install --upgrade pyinstaller
python -m PyInstaller --noconfirm --onefile --windowed ^
  --name "ZenTabSync" ^
  --icon "assets\icons\zen-tab-sync.ico" ^
  --add-data "zen_tab_sync.py;." ^
  --add-data "zen_tab_sync_qt.py;." ^
  --add-data "qml;qml" ^
  --add-data "assets\icons;assets\icons" ^
  "packaging\windows\launcher.py"

echo.
echo Built dist\ZenTabSync.exe
endlocal
