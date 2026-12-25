# SaveBay（存档坞）一键无冲突同步上游框架脚本（Windows，兼容原 Agent Hub）
# 说明：
#   1. 从上游 GitHub 仓库增量更新公共框架与通用技能（含上游未来新增的通用技能）；
#   2. 自动识别环境变量与 Windows 系统代理，支持 -Proxy 与超时保护；Git 失败时自动降级为 HTTPS ZIP 下载；
#   3. 严格保护本机个人数据：绝不碰任何个人课题目录、绝不覆盖 _shared/、绝不复活已自动清理的 check_env.*；
#   4. 同步完成后自动重跑 link_skills.ps1，确保新增技能与钩子即时在所有 AI 客户端生效。
# 用法：
#   powershell -ExecutionPolicy Bypass -File .\update_hub.ps1
#   powershell -ExecutionPolicy Bypass -File .\update_hub.ps1 -DryRun   # 仅预览变更，不写入磁盘
#   powershell -ExecutionPolicy Bypass -File .\update_hub.ps1 -Proxy http://127.0.0.1:7890
#   powershell -ExecutionPolicy Bypass -File .\update_hub.ps1 -LocalSource "C:\path\to\savebay-v1.3.0.zip"
param(
    [string]$RepoUrl = "https://github.com/xk2992865977-ui/savebay",
    [string]$Branch = "main",
    [string]$LocalSource = "",
    [string]$Proxy = "",
    [int]$TimeoutSec = 45,
    [switch]$DryRun,
    [switch]$Rollback,
    [switch]$NoLink
)

$ErrorActionPreference = "Stop"

if ($TimeoutSec -lt 1) {
    Write-Host "[错误] -TimeoutSec 必须大于或等于 1 秒（当前为 $TimeoutSec）。" -ForegroundColor Red
    exit 2
}

$HubRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not (Test-Path -LiteralPath (Join-Path $HubRoot "AGENTS.md"))) {
    Write-Host "[错误] 未在 $HubRoot 找到 AGENTS.md，请在 SaveBay 仓库根目录内运行本脚本。" -ForegroundColor Red
    exit 1
}

function Resolve-PythonCommand {
    foreach ($name in @("python", "python3")) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if ($cmd -and ($cmd.Source -notlike "*\WindowsApps\*")) {
            return @{ Executable = $cmd.Source; BaseArgs = @() }
        }
    }
    $pyLauncher = Get-Command py -ErrorAction SilentlyContinue
    if ($pyLauncher) {
        try {
            & $pyLauncher.Source -3 -B -c "import sys" 2>$null | Out-Null
            if ($LASTEXITCODE -eq 0) {
                return @{ Executable = $pyLauncher.Source; BaseArgs = @("-3") }
            }
        } catch {
        }
    }
    if (-not [string]::IsNullOrWhiteSpace($env:APPDATA)) {
        $uvRoot = Join-Path $env:APPDATA "uv\python"
        if (Test-Path -LiteralPath $uvRoot) {
            $uvPy = Get-ChildItem -LiteralPath $uvRoot -Filter "python.exe" -Recurse -File -ErrorAction SilentlyContinue |
                Sort-Object FullName -Descending | Select-Object -First 1
            if ($uvPy) {
                return @{ Executable = $uvPy.FullName; BaseArgs = @() }
            }
        }
    }
    throw "未检测到可用的 Python 3（已跳过 WindowsApps 假别名）。请安装 Python 3.8+ 后重试。"
}

function Normalize-ProxyUrl {
    param([string]$Raw)
    if ([string]::IsNullOrWhiteSpace($Raw)) { return "" }
    $s = $Raw.Trim()
    if ($s -notmatch '^[a-zA-Z][a-zA-Z0-9+.-]*://') {
        $s = "http://$s"
    }
    return $s.TrimEnd("/")
}

function Format-ProxyForDisplay {
    param([string]$Url)
    if ([string]::IsNullOrWhiteSpace($Url)) { return "" }
    return ($Url -replace '://[^/@]+@', '://***@')
}

function Test-IsLoopbackHost {
    param([string]$TargetUrl)
    try {
        $uri = [Uri]$TargetUrl
        $h = $uri.Host.Trim('[', ']').ToLowerInvariant()
        return @("127.0.0.1", "localhost", "::1") -contains $h
    } catch {
        return $false
    }
}

function Resolve-EffectiveProxy {
    param(
        [string]$ExplicitProxy,
        [string]$TargetUrl
    )
    if (-not [string]::IsNullOrWhiteSpace($ExplicitProxy)) {
        return @{ Url = (Normalize-ProxyUrl $ExplicitProxy); Source = "参数 -Proxy" }
    }
    if (-not (Test-IsLoopbackHost $TargetUrl)) {
        foreach ($varName in @("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy", "HTTP_PROXY", "http_proxy")) {
            $val = [Environment]::GetEnvironmentVariable($varName)
            if (-not [string]::IsNullOrWhiteSpace($val)) {
                return @{ Url = (Normalize-ProxyUrl $val); Source = "环境变量 $varName" }
            }
        }
        try {
            $probeUri = [Uri]$TargetUrl
            $sysProxy = [System.Net.WebRequest]::GetSystemWebProxy()
            if ($null -ne $sysProxy -and (-not $sysProxy.IsBypassed($probeUri))) {
                $proxyUri = $sysProxy.GetProxy($probeUri)
                if ($null -ne $proxyUri -and ($proxyUri.AbsoluteUri -ne $probeUri.AbsoluteUri)) {
                    return @{ Url = $proxyUri.AbsoluteUri.TrimEnd("/"); Source = "Windows 系统代理" }
                }
            }
        } catch {
        }
    }
    return @{ Url = ""; Source = "" }
}

function Invoke-GitWithTimeout {
    param([string]$GitPath, [string[]]$Arguments, [int]$TimeoutSeconds)
    # Use the same interpreter as the upgrade. In particular, do not let helpers
    # inherit the wrapper's pipes and keep its caller waiting beyond the timeout.
    $runner = @'
import ctypes, os, subprocess, sys
from ctypes import wintypes as win
timeout = int(sys.argv[1])
args = sys.argv[2:]
if args[0].lower().endswith(('.bat', '.cmd')) and any(
        c in arg for arg in args for c in '&|<>^%!\r\n"'):
    sys.exit(2)
# Join a private, unnamed job BEFORE launching Git so even fast-spawning
# credential helpers are included. A restrictive parent job can deny nesting.
kernel = ctypes.WinDLL('kernel32', use_last_error=True)
kernel.CreateJobObjectW.restype = win.HANDLE
kernel.AssignProcessToJobObject.argtypes = (win.HANDLE, win.HANDLE)
kernel.TerminateJobObject.argtypes = (win.HANDLE, win.UINT)
job = kernel.CreateJobObjectW(None, None)
joined = job and kernel.AssignProcessToJobObject(job, win.HANDLE(-1))
null = subprocess.DEVNULL
p = subprocess.Popen(args, stdin=null, stdout=null, stderr=null, close_fds=True,
                     env=dict(os.environ, GIT_TERMINAL_PROMPT='0'))
try:
    sys.exit(p.wait(timeout=timeout))
except subprocess.TimeoutExpired:
    if joined:
        kernel.TerminateJobObject(job, 124)
    try:
        subprocess.run([os.path.join(os.environ['SystemRoot'], 'System32', 'taskkill.exe'),
                        '/PID', str(p.pid), '/T', '/F'], stdout=null, stderr=null, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        pass
    if p.poll() is None:
        p.kill()
    sys.exit(124)
'@
    $baseArgs = $pyInfo.BaseArgs
    $runner | & $pythonExe @baseArgs -B - $TimeoutSeconds $GitPath @Arguments
    $code = $LASTEXITCODE
    return @{ TimedOut = ($code -eq 124); ExitCode = $code }
}

function Resolve-ExtractedRoot {
    param([string]$ExtractDir)
    if ((Test-Path -LiteralPath (Join-Path $ExtractDir "hub-release.json")) -or
        (Test-Path -LiteralPath (Join-Path $ExtractDir "AGENTS.md"))) {
        return $ExtractDir
    }
    $subDirs = @(Get-ChildItem -LiteralPath $ExtractDir -Directory | Where-Object { $_.Name -ne "__MACOSX" })
    $withManifest = @($subDirs | Where-Object { Test-Path -LiteralPath (Join-Path $_.FullName "hub-release.json") })
    if ($withManifest.Count -eq 1) {
        return $withManifest[0].FullName
    }
    $withAgents = @($subDirs | Where-Object { Test-Path -LiteralPath (Join-Path $_.FullName "AGENTS.md") })
    if ($withAgents.Count -eq 1) {
        return $withAgents[0].FullName
    }
    if ($subDirs.Count -eq 1) {
        return $subDirs[0].FullName
    }
    return $ExtractDir
}

function Expand-ZipToRoot {
    param(
        [string]$ZipPath,
        [string]$ExtractDir
    )
    New-Item -ItemType Directory -Force -Path $ExtractDir | Out-Null
    Expand-Archive -LiteralPath $ZipPath -DestinationPath $ExtractDir -Force
    return (Resolve-ExtractedRoot -ExtractDir $ExtractDir)
}

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  SaveBay（存档坞）上游框架一键同步（保护个人课题与 _shared/）" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
if ($DryRun) {
    Write-Host "  [预演模式 -DryRun] 仅对比差异，不修改任何本地文件。" -ForegroundColor Magenta
}

$tmpRoot = $null
$srcRoot = $null

$pyInfo = Resolve-PythonCommand
$pythonExe = $pyInfo.Executable
$pyArgs = @()
$pyArgs += $pyInfo.BaseArgs
$pyArgs += @("-B", "-X", "utf8", (Join-Path $HubRoot "hub-sync\upgrade.py"), "--root", $HubRoot)
if ($DryRun) { $pyArgs += "--dry-run" }

try {
    if ($Rollback) {
        $pyArgs += "--rollback"
    } else {
        # 1. 获取上游源码目录（支持本地目录或 .zip / Git 浅克隆 / HTTPS ZIP 自动降级下载）
        if (-not [string]::IsNullOrWhiteSpace($LocalSource)) {
            if (-not (Test-Path -LiteralPath $LocalSource)) {
                throw "本地来源不存在：$LocalSource"
            }
            $resolvedLocal = (Resolve-Path -LiteralPath $LocalSource).Path
            if (Test-Path -LiteralPath $resolvedLocal -PathType Container) {
                $srcRoot = $resolvedLocal
                Write-Host ">>> 使用本地上游目录：$srcRoot" -ForegroundColor Cyan
            } elseif ((Test-Path -LiteralPath $resolvedLocal -PathType Leaf) -and ($resolvedLocal -match '\.zip$')) {
                $tmpRoot = Join-Path ([System.IO.Path]::GetTempPath()) ("agent-hub-update-" + [Guid]::NewGuid().ToString("N").Substring(0, 8))
                New-Item -ItemType Directory -Force -Path $tmpRoot | Out-Null
                Write-Host ">>> 使用本地压缩包：$resolvedLocal" -ForegroundColor Cyan
                $srcRoot = Expand-ZipToRoot -ZipPath $resolvedLocal -ExtractDir (Join-Path $tmpRoot "extracted")
            } else {
                throw "不支持的 -LocalSource 路径（仅支持目录或 .zip 压缩包）：$resolvedLocal"
            }
        } else {
            $tmpRoot = Join-Path ([System.IO.Path]::GetTempPath()) ("agent-hub-update-" + [Guid]::NewGuid().ToString("N").Substring(0, 8))
            New-Item -ItemType Directory -Force -Path $tmpRoot | Out-Null

            $gitCmd = Get-Command git -ErrorAction SilentlyContinue
            $repoClean = $RepoUrl.TrimEnd("/")
            if ($repoClean.EndsWith(".git")) { $repoClean = $repoClean.Substring(0, $repoClean.Length - 4) }

            $proxyInfo = Resolve-EffectiveProxy -ExplicitProxy $Proxy -TargetUrl "$repoClean.git"
            if (-not [string]::IsNullOrWhiteSpace($proxyInfo.Url)) {
                Write-Host ">>> 已应用代理 ($($proxyInfo.Source))：$(Format-ProxyForDisplay $proxyInfo.Url)" -ForegroundColor Cyan
            }

            $gitErr = ""
            if ($gitCmd) {
                $cloneDir = Join-Path $tmpRoot "repo"
                $lowSpeedTime = [Math]::Max(1, [Math]::Min($TimeoutSec, 20))
                $gitArgs = @("-c", "http.lowSpeedLimit=1024", "-c", "http.lowSpeedTime=$lowSpeedTime")
                if (-not [string]::IsNullOrWhiteSpace($proxyInfo.Url)) {
                    $gitArgs += @("-c", "http.proxy=$($proxyInfo.Url)", "-c", "https.proxy=$($proxyInfo.Url)")
                }
                $gitArgs += @("clone", "--depth", "1", "--branch", $Branch, "$repoClean.git", $cloneDir)

                Write-Host ">>> 正在通过 Git 拉取最新上游 ($repoClean @ $Branch，超时 ${TimeoutSec}s)..." -ForegroundColor Cyan
                $gitResult = Invoke-GitWithTimeout -GitPath $gitCmd.Source -Arguments $gitArgs -TimeoutSeconds $TimeoutSec
                if (-not $gitResult.TimedOut -and $gitResult.ExitCode -eq 0) {
                    $srcRoot = $cloneDir
                } else {
                    if ($gitResult.TimedOut) {
                        $gitErr = "超时（>${TimeoutSec}s）"
                    } else {
                        $gitErr = "退出码 $($gitResult.ExitCode)"
                    }
                    if (Test-Path -LiteralPath $cloneDir) {
                        Remove-Item -LiteralPath $cloneDir -Recurse -Force -ErrorAction SilentlyContinue
                    }
                    Write-Host "[提示] Git 拉取失败（$gitErr），自动切换为 HTTPS 压缩包下载..." -ForegroundColor Yellow
                }
            }

            if ($null -eq $srcRoot) {
                $zipUrl = "$repoClean/archive/refs/heads/$Branch.zip"
                $zipFile = Join-Path $tmpRoot "upstream.zip"
                $extractDir = Join-Path $tmpRoot "extracted"
                if (-not $gitCmd) {
                    Write-Host ">>> 本机未安装 Git，改用 HTTPS 下载最新压缩包 ($zipUrl)..." -ForegroundColor Cyan
                } else {
                    Write-Host ">>> 正在通过 HTTPS 下载最新压缩包 ($zipUrl，超时 ${TimeoutSec}s)..." -ForegroundColor Cyan
                }

                $zipErr = ""
                try {
                    if (($proxyInfo.Url -match '^socks') -and (Get-Command curl.exe -ErrorAction SilentlyContinue)) {
                        $connectTimeout = [Math]::Max(1, [Math]::Min($TimeoutSec, 15))
                        & curl.exe -fSL --connect-timeout $connectTimeout --max-time $TimeoutSec --proxy $proxyInfo.Url $zipUrl -o $zipFile
                        if ($LASTEXITCODE -ne 0) {
                            throw "curl.exe 下载失败（退出码 $LASTEXITCODE）"
                        }
                    } else {
                        try {
                            [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
                        } catch {
                            [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
                        }
                        $prevProgress = $ProgressPreference
                        $ProgressPreference = "SilentlyContinue"
                        try {
                            $iwrParams = @{
                                Uri = $zipUrl
                                OutFile = $zipFile
                                UseBasicParsing = $true
                                TimeoutSec = $TimeoutSec
                            }
                            if ($proxyInfo.Url -match '^https?://') {
                                $iwrParams["Proxy"] = $proxyInfo.Url
                            }
                            Invoke-WebRequest @iwrParams
                        } finally {
                            $ProgressPreference = $prevProgress
                        }
                    }
                    $srcRoot = Expand-ZipToRoot -ZipPath $zipFile -ExtractDir $extractDir
                } catch {
                    $zipErr = $_.Exception.Message
                }

                if ($null -eq $srcRoot) {
                    $details = @("无法拉取上游更新。")
                    if ($gitErr) { $details += "  - Git 拉取：$gitErr" }
                    if ($zipErr) { $details += "  - HTTPS ZIP 下载：$zipErr" }
                    if (-not [string]::IsNullOrWhiteSpace($proxyInfo.Url)) {
                        $details += "  - 当前代理 ($($proxyInfo.Source))：$(Format-ProxyForDisplay $proxyInfo.Url)"
                    }
                    $details += "可尝试以下任一方式："
                    $details += "  1) 手动指定本机代理端口：powershell -ExecutionPolicy Bypass -File .\update_hub.ps1 -Proxy http://127.0.0.1:7890"
                    $details += '  2) 离线下载 Release 压缩包后本地升级：powershell -ExecutionPolicy Bypass -File .\update_hub.ps1 -LocalSource "C:\path\to\savebay-v1.3.0.zip"'
                    throw ($details -join "`n")
                }
            }
        }

        $pyArgs += @("--source", $srcRoot)
    }

    & $pythonExe @pyArgs
    $upRc = $LASTEXITCODE
    if ($upRc -eq 10) {
        Write-Host "`n[提示] 已恢复此前中断的更新事务。为防止旧版挂载脚本改写现有客户端配置，已跳过自动重挂载；请重新运行一次 update_hub.ps1 完成升级。" -ForegroundColor Cyan
        exit 0
    }
    if ($upRc -ne 0) { throw "升级或回滚未完成，请查看上面的事务日志。" }
    if ($DryRun) { exit 0 }

    # 4. 升级成功后自动重跑 link_skills.ps1；回滚模式跳过自动重挂载以免旧版挂载脚本覆盖现有客户端配置
    $linkExitCode = 0
    $linkScript = Join-Path $HubRoot "link_skills.ps1"
    if ($Rollback) {
        Write-Host "`n[提示] 框架文件已回滚。为防止旧版挂载脚本改写现有客户端配置，已跳过自动重挂载；外部配置备份位于各自同目录 *.savebay.orig.bak / *.savebay.bak。" -ForegroundColor Cyan
    } elseif (-not $NoLink -and (Test-Path -LiteralPath $linkScript)) {
        Write-Host "`n>>> 正在刷新 AI 客户端技能挂载与极速钩子..." -ForegroundColor Cyan
        & powershell -NoProfile -ExecutionPolicy Bypass -File $linkScript
        $linkExitCode = $LASTEXITCODE
        if ($linkExitCode -ne 0) {
            Write-Host "[警告] 框架事务已成功提交，但客户端挂载脚本返回非零状态 ($linkExitCode)；请查看上方告警并按需手动重跑 .\link_skills.ps1。" -ForegroundColor Yellow
        }
    }

    # 检测历史旧版平铺公共工具目录或已更名的旧核心工具，友好提示已迁入 _tools/core/（绝不擅自删除）
    $legacyTools = @()
    foreach ($pair in @(
        @("paper-reading", "_tools\core\paper-reading"),
        @("group-meeting-ppt", "_tools\core\group-meeting-ppt"),
        @("plasmid-cloning", "_tools\core\plasmid-cloning"),
        @("sangon-kbseq", "_tools\core\sequencing-order"),
        @("_tools\core\sangon-kbseq", "_tools\core\sequencing-order")
    )) {
        $oldDir = Join-Path $HubRoot $pair[0]
        $newDir = Join-Path $HubRoot $pair[1]
        if ((Test-Path -LiteralPath $oldDir) -and (Test-Path -LiteralPath $newDir) -and (-not (Test-Path -LiteralPath (Join-Path $oldDir "PROGRESS.md")))) {
            $legacyTools += "$($pair[0]) -> $($pair[1])"
        }
    }
    if ($legacyTools.Count -gt 0) {
        Write-Host "`n[迁移提示] 以下旧版工具目录已升级/更名至新路径（全局仅常驻 hub-sync 单入口）：" -ForegroundColor Yellow
        foreach ($item in $legacyTools) {
            Write-Host "  - $item" -ForegroundColor Yellow
        }
        Write-Host "  确认旧目录内无你的私改文件后，可手动删除这些旧目录（避免与新版重复展示）。" -ForegroundColor DarkYellow
    }

    if ($linkExitCode -ne 0) {
        Write-Host "`n⚠️ 框架事务已提交（个人数据均已保留），但客户端挂载未完全成功（退出码 $linkExitCode）。" -ForegroundColor Yellow
        exit $linkExitCode
    }
    Write-Host "`n✅ 框架事务与客户端挂载均已处理。你的个人项目、_shared/ 与 _tools/pro|custom 均已完整保留。" -ForegroundColor Green
}
finally {
    if ($tmpRoot -and (Test-Path -LiteralPath $tmpRoot)) {
        Remove-Item -LiteralPath $tmpRoot -Recurse -Force -ErrorAction SilentlyContinue
    }
}
