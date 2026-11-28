@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"
set PY=
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do if exist "%%D\python.exe" set PY=%%D\python.exe
if "!PY!"=="" if exist "%USERPROFILE%\miniconda3\python.exe" set PY=%USERPROFILE%\miniconda3\python.exe
if "!PY!"=="" set PY=python
"!PY!" -c "import PIL" 2>nul || "!PY!" -m pip install -q pillow
set PYW=!PY:python.exe=pythonw.exe!
if exist "!PYW!" (start "" "!PYW!" "pvp_overlay.py") else (start "" "!PY!" "pvp_overlay.py")
