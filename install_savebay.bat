@echo off
chcp 65001 >nul
setlocal
set "ROOT=%~dp0"
set "PS1=%ROOT%install_savebay.ps1"

powershell -NoProfile -ExecutionPolicy Bypass -File "%PS1%" %*
set "RC=%errorlevel%"

echo %* | findstr /I /C:"-NonInteractive" >nul
if %errorlevel%==0 exit /b %RC%

echo.
if not %RC%==0 (
  echo [SaveBay] Setup exited with code %RC%. Please read the message above.
) else (
  echo [SaveBay] Done. Press any key to close this window...
)
pause >nul
exit /b %RC%
