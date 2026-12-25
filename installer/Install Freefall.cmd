@echo off
if not exist "%~dp0installer\install.ps1" (
  echo.
  echo   Freefall is still inside the zip file.
  echo   Close this, right-click the zip, choose Extract All, then open this again.
  echo.
  pause
  exit /b 1
)
start "" powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%~dp0installer\install.ps1"
