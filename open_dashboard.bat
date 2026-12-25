@echo off
chcp 65001 >nul
setlocal
set "ROOT=%~dp0"
set "SCRIPT=%ROOT%hub-sync\dashboard.py"

where python >nul 2>&1
if %errorlevel%==0 (
  python -B -c "import sys" >nul 2>&1
  if %errorlevel%==0 (
    python -B -X utf8 "%SCRIPT%" --open %*
    goto :done
  )
)

where py >nul 2>&1
if %errorlevel%==0 (
  py -3 -B -X utf8 "%SCRIPT%" --open %*
  goto :done
)

echo [Error] Python 3 not found. Please install Python 3.8+ first.
pause
exit /b 1

:done
if errorlevel 1 (
  echo.
  echo [Error] Failed to open SaveBay Dashboard.
  pause
  exit /b 1
)
exit /b 0
