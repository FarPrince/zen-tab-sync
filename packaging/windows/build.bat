@echo off
REM Build ZenTabSync.exe on Windows. Run from a Python 3.11+ install that
REM includes Tk/Tkinter (the default python.org installer does).
REM
REM   packaging\windows\build.bat
REM
REM Produces dist\ZenTabSync.exe next to this script's ..\.. project root.

setlocal
cd /d "%~dp0..\.."

python -m pip install --upgrade pyinstaller
python -m PyInstaller --noconfirm --onefile --windowed ^
  --name "ZenTabSync" ^
  --icon "assets\icons\zen-tab-sync.ico" ^
  --add-data "assets\icons;assets\icons" ^
  "zen_tab_sync.py"

echo.
echo Built dist\ZenTabSync.exe
endlocal
