@echo off
setlocal
if not exist "%~dp0node_modules\electron\dist\electron.exe" (
  echo Electron is not installed. In this folder, run npm ci and then npm exec -- install-electron with Node 22.12 or later.
  pause
  exit /b 1
)
start "" "%~dp0node_modules\electron\dist\electron.exe" "%~dp0."
