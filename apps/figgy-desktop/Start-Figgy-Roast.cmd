@echo off
setlocal
rem The switch back: the untrained 8B with the roast prompt. Close Figgy first.
set FIGGY_COMIC_VOICE=roast
if not exist "%~dp0node_modules\electron\dist\electron.exe" (
  echo Electron is not installed. In this folder, run npm ci and then npm exec -- install-electron with Node 22.12 or later.
  pause
  exit /b 1
)
start "" "%~dp0node_modules\electron\dist\electron.exe" "%~dp0."
