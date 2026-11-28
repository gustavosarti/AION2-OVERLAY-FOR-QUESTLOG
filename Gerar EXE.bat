@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

rem 1) Prefere o Python oficial (python.org): o tkinter dele funciona bem dentro do .exe
set PY=
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do if exist "%%D\python.exe" set PY=%%D\python.exe
set EXTRA=
if "!PY!"=="" (
  rem 2) Senao usa o Miniconda e inclui as DLLs do Tcl/Tk que o PyInstaller nao pega sozinho
  set PY=%USERPROFILE%\miniconda3\python.exe
  set LIB=%USERPROFILE%\miniconda3\Library\bin
  for %%F in (tcl86t.dll tk86t.dll) do if exist "!LIB!\%%F" set EXTRA=!EXTRA! --add-binary "!LIB!\%%F;."
)
echo Usando: !PY!
"!PY!" -m pip install --upgrade pyinstaller pillow
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
"!PY!" -m PyInstaller --noconfirm --clean --onefile --noconsole --name "AionPvPOverlay" --collect-all tkinter --hidden-import PIL._tkinter_finder --icon "app_icon.ico" --add-data "icons;icons" --add-data "app_icon.png;." !EXTRA! pvp_overlay.py
echo.
if exist dist\AionPvPOverlay.exe (echo Pronto! dist\AionPvPOverlay.exe) else (echo Falhou - mande print desta janela)
pause
