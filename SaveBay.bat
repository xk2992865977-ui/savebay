@echo off
chcp 65001 >nul
setlocal EnableExtensions EnableDelayedExpansion

set "HUB_DIR=%~dp0"
if "%HUB_DIR:~-1%"=="\" set "HUB_DIR=%HUB_DIR:~0,-1%"

echo ============================================================
echo   SaveBay（存档坞）一键启动台
echo ============================================================

set "PY_CMD="
for /f "delims=" %%I in ('where python 2^>nul') do (
    echo %%I | findstr /I /C:"WindowsApps" >nul
    if errorlevel 1 (
        if not defined PY_CMD set "PY_CMD=%%I"
    )
)
if not defined PY_CMD (
    where py >nul 2>&1
    if not errorlevel 1 (
        for /f "delims=" %%I in ('py -3 -c "import sys; print(sys.executable)" 2^>nul') do (
            if not defined PY_CMD set "PY_CMD=%%I"
        )
    )
)
if not defined PY_CMD (
    for /d %%D in ("%APPDATA%\uv\python\cpython-*") do (
        if exist "%%D\python.exe" set "PY_CMD=%%D\python.exe"
    )
)

if not defined PY_CMD (
    echo.
    echo [未检测到 Python 3] SaveBay 只需要 Python 3.8+（零额外安装包）。
    where winget >nul 2>&1
    if not errorlevel 1 (
        set /p "INST=是否立即自动安装 Python 3.12？[Y/n] "
        if /I "!INST!"=="" set "INST=Y"
        if /I "!INST!"=="Y" (
            winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
            echo.
            echo 安装完成后请重新双击 SaveBay.bat 即可秒开！
            pause
            exit /b 0
        )
    )
    echo 请先安装 Python 3（https://www.python.org/downloads/ 勾选 Add Python to PATH），再双击 SaveBay.bat。
    pause
    exit /b 1
)

set "ROOT_PTR=%USERPROFILE%\.config\agent-hub\root"
set "NEED_LINK=0"
if not exist "%ROOT_PTR%" set "NEED_LINK=1"

if "%1"=="--relink" set "NEED_LINK=1"

if "%NEED_LINK%"=="1" (
    echo [首次启动] 正在自动连接本机 AI 软件（Antigravity / Claude Code / Codex）...
    powershell -NoProfile -ExecutionPolicy Bypass -File "%HUB_DIR%\link_skills.ps1"
    if errorlevel 1 (
        echo.
        echo [警告] AI 软件自动连接出现提示，仍将为你打开 SaveBay 工作台（可在「AI 软件连接」页重试）。
    )
)

echo [启动中] 正在打开 SaveBay 本地动作工作台...
"%PY_CMD%" -B -X utf8 "%HUB_DIR%\hub-sync\console.py" --launch --root "%HUB_DIR%"
if errorlevel 1 (
    echo.
    echo [启动失败] 请截图上方报错信息以便排查。
    pause
    exit /b 1
)
exit /b 0
