# SaveBay（存档坞）Windows 一键启用向导（双击 install_savebay.bat 自动调用）
# 自动完成：1) 检查本机 Python 与环境  2) 一键联接已安装的 AI 客户端  3) 按需加载 1 分钟体验示例  4) 生成本地可视化进度看板
param(
    [switch]$NonInteractive,
    [switch]$WithDemo,
    [switch]$IncludeAll,
    [switch]$SingleEntry,
    [switch]$NoOpenDashboard
)

$ErrorActionPreference = "Stop"
$HubRoot = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  SaveBay（存档坞）· 一键启用向导（纯本地，无需配置数据库）" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan

# 1. 检测可用的 Python 3（自动跳过 Windows 应用商店占位别名）
function Find-WorkingPython {
    foreach ($name in @("python", "python3")) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if ($cmd -and ($cmd.Source -notlike "*\WindowsApps\*")) {
            try {
                & $cmd.Source -B -c "import sys" 2>$null | Out-Null
                if ($LASTEXITCODE -eq 0) {
                    return @{ Exe = $cmd.Source; BaseArgs = @() }
                }
            } catch {}
        }
    }
    $pyLauncher = Get-Command py -ErrorAction SilentlyContinue
    if ($pyLauncher) {
        try {
            & $pyLauncher.Source -3 -B -c "import sys" 2>$null | Out-Null
            if ($LASTEXITCODE -eq 0) {
                return @{ Exe = $pyLauncher.Source; BaseArgs = @("-3") }
            }
        } catch {}
    }
    if (-not [string]::IsNullOrWhiteSpace($env:APPDATA)) {
        $uvRoot = Join-Path $env:APPDATA "uv\python"
        if (Test-Path -LiteralPath $uvRoot) {
            $uvPy = Get-ChildItem -LiteralPath $uvRoot -Filter "python.exe" -Recurse -File -ErrorAction SilentlyContinue |
                Sort-Object FullName -Descending | Select-Object -First 1
            if ($uvPy) {
                return @{ Exe = $uvPy.FullName; BaseArgs = @() }
            }
        }
    }
    return $null
}

Write-Host "`n[第 1/4 步] 检查 Python 环境..." -ForegroundColor Yellow
$pyInfo = Find-WorkingPython
if ($null -eq $pyInfo) {
    Write-Host "[缺少 Python] 本机尚未检测到可用的 Python 3.8+。" -ForegroundColor Red
    $winget = Get-Command winget -ErrorAction SilentlyContinue
    if ($winget -and (-not $NonInteractive)) {
        $ans = Read-Host "是否现在通过微软官方 winget 自动安装 Python 3.12？(输入 y 确认，直接回车跳过)"
        if ($ans -match '^(y|yes)$') {
            & $winget.Source install --id Python.Python.3.12 -e --source winget --accept-package-agreements --accept-source-agreements
            Write-Host "`n[提示] Python 安装完成后，请关闭当前窗口并重新双击 install_savebay.bat 即可完成启用。" -ForegroundColor Cyan
            exit 0
        }
    }
    Write-Host "请安装 Python 3.12（推荐命令行执行：winget install --id Python.Python.3.12 -e --source winget），装好后重新双击本文件。" -ForegroundColor Yellow
    exit 1
}
Write-Host "  [通过] 已检测到 Python：$($pyInfo.Exe)" -ForegroundColor Green

# 2. 运行本机环境与引擎体检（保留 check_env 以便后续排查）
Write-Host "`n[第 2/4 步] 检测电脑环境与核心引擎..." -ForegroundColor Yellow
$checkScript = Join-Path $HubRoot "check_env.ps1"
if (Test-Path -LiteralPath $checkScript) {
    & powershell -NoProfile -ExecutionPolicy Bypass -File $checkScript -Keep
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[失败] 环境体检未通过，请查看上方提示后重试。" -ForegroundColor Red
        exit $LASTEXITCODE
    }
} else {
    $discArgs = @($pyInfo.BaseArgs + @("-B", "-X", "utf8", (Join-Path $HubRoot "hub-sync\discover.py"), "--root", $HubRoot, "--format", "json"))
    & $pyInfo.Exe @discArgs | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[失败] 核心接力引擎运行异常，请检查仓库完整性。" -ForegroundColor Red
        exit 1
    }
    Write-Host "  [通过] 核心接力引擎运行正常" -ForegroundColor Green
}

# 3. 自动联接本机已安装的 AI 客户端（Claude Code / Antigravity / Codex / DSH NEXT / 通用）
Write-Host "`n[第 3/4 步] 自动联接已安装的 AI 软件..." -ForegroundColor Yellow
$linkScript = Join-Path $HubRoot "link_skills.ps1"
$linkArgs = @()
if ($IncludeAll) { $linkArgs += "-IncludeAll" }
if ($SingleEntry) { $linkArgs += "-SingleEntry" }
& powershell -NoProfile -ExecutionPolicy Bypass -File $linkScript @linkArgs
$linkRc = $LASTEXITCODE
if ($linkRc -ne 0) {
    Write-Host "[提示] 部分客户端联接存在冲突或告警（退出码 $linkRc），已安全保护原有配置；请按上方提示处理。" -ForegroundColor Yellow
    exit $linkRc
}

# 4. 可选加载 1 分钟体验示例 & 生成可视化本地看板
Write-Host "`n[第 4/4 步] 准备新手体验与本地可视化看板..." -ForegroundColor Yellow
$wantDemo = $WithDemo.IsPresent
if (-not $wantDemo -and (-not $NonInteractive)) {
    $demoDir = Join-Path $HubRoot "demo-kinase-study"
    if (-not (Test-Path -LiteralPath $demoDir)) {
        $ansDemo = Read-Host "是否加载「1 分钟体验示例课题」（含演示质粒与双支线，试完说「清理演示」一键删净）？[Y/n]"
        if ([string]::IsNullOrWhiteSpace($ansDemo) -or ($ansDemo -match '^(y|yes)$')) {
            $wantDemo = $true
        }
    }
}
if ($wantDemo) {
    $demoArgs = @($pyInfo.BaseArgs + @("-B", "-X", "utf8", (Join-Path $HubRoot "hub-sync\demo.py"), "--root", $HubRoot, "--install"))
    & $pyInfo.Exe @demoArgs
}

$dashScript = Join-Path $HubRoot "hub-sync\dashboard.py"
if (Test-Path -LiteralPath $dashScript) {
    $dashFlags = if ($NonInteractive -or $NoOpenDashboard) { @("--no-open") } else { @("--open") }
    $dashArgs = @($pyInfo.BaseArgs + @("-B", "-X", "utf8", $dashScript, "--root", $HubRoot) + $dashFlags)
    & $pyInfo.Exe @dashArgs
}

Write-Host "`n============================================================" -ForegroundColor Green
Write-Host "  ✅ SaveBay（存档坞）已准备就绪！" -ForegroundColor Green
Write-Host "============================================================" -ForegroundColor Green
Write-Host "现在打开你常用的 AI 软件（Claude Code / Codex / Antigravity），直接试试这 3 句话：" -ForegroundColor Cyan
Write-Host "  1. 输入「接力」    —— 选项目/支线，1 秒恢复上次进度（换 AI 也不失忆）" -ForegroundColor White
Write-Host "  2. 输入「工具」    —— 打开按需工具箱（或直接说「工具泛读」「用 测序」）" -ForegroundColor White
Write-Host "  3. 输入「存档」    —— 干完一个阶段保存进度；随时双击 open_dashboard.bat 看可视化看板" -ForegroundColor White
exit 0
