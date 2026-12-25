# 将 SaveBay（存档坞）总控路由（hub-sync）一键联接到本机已安装的 AI 客户端
# 说明：
#   1. 默认采用「单入口精简挂载」：全局仅常驻唯一的 hub-sync，所有 _tools/ 技能与项目档案按需通过「工具 / 接力」加载；
#   2. 自动记住你的挂载模式（-IncludeAll / -SingleEntry），并对 v1.2.4 老用户已有全挂载状态自动继承；
#   3. 按路径与命令格式识别归属，遇到冲突时保留指向其他仓库的有效 hub-sync 联接、Claude Code 第三方钩子或 Codex 自定义规则；
#   4. 某客户端发生同名外链冲突时同步跳过改写该客户端配置；修改外部配置前永久保留 *.savebay.orig.bak 并原子替换。
param(
    [switch]$IncludeAll,
    [switch]$SingleEntry,
    [switch]$Force
)

$ErrorActionPreference = "Stop"

if ($IncludeAll -and $SingleEntry) {
    Write-Host "[错误] -IncludeAll 与 -SingleEntry 不能同时指定。" -ForegroundColor Red
    exit 2
}

$HubRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$WorkspaceRoot = Split-Path -Parent $HubRoot
$HubPosix = ($HubRoot -replace "\\", "/").TrimEnd("/")

$AgentHubCfgDir = Join-Path (Join-Path $env:USERPROFILE ".config") "agent-hub"
$ModeFile = Join-Path $AgentHubCfgDir "mode"

function Get-NormalizedLinkTarget {
    param($Item)
    try {
        $t = $Item.Target
        if ($t -is [System.Array]) { $t = $t[0] }
        if ([string]::IsNullOrWhiteSpace([string]$t)) { return "" }
        $s = ([string]$t) -replace '^\\\\\?\\', ''
        if (-not [IO.Path]::IsPathRooted($s)) {
            $s = [IO.Path]::Combine([IO.Path]::GetDirectoryName($Item.FullName), $s)
        }
        return ([IO.Path]::GetFullPath($s) -replace "\\", "/").TrimEnd("/")
    } catch {
        return ""
    }
}

function Test-BelongsToThisHub {
    param([string]$NormTarget)
    if ([string]::IsNullOrWhiteSpace($NormTarget)) { return $false }
    return ($NormTarget -ieq $HubPosix) -or ($NormTarget.ToLowerInvariant().StartsWith($HubPosix.ToLowerInvariant() + "/"))
}

function Detect-LegacyIncludeAll {
    # 对 v1.2.4 及更早未写入 mode 文件的老用户，自动识别是否曾启用过 -IncludeAll
    $skillRoots = @(
        (Join-Path $env:USERPROFILE ".gemini\config\skills"),
        (Join-Path $env:USERPROFILE ".codex\skills"),
        (Join-Path $env:USERPROFILE ".dsh\skills"),
        (Join-Path $env:USERPROFILE ".claude\skills"),
        (Join-Path $env:USERPROFILE ".agents\skills")
    )
    foreach ($sr in $skillRoots) {
        if (-not (Test-Path -LiteralPath $sr)) { continue }
        foreach ($it in @(Get-ChildItem -LiteralPath $sr -Force -ErrorAction SilentlyContinue)) {
            if (($it.Attributes -band [IO.FileAttributes]::ReparsePoint) -and ($it.Name -ne "hub-sync")) {
                $nt = Get-NormalizedLinkTarget $it
                if ((Test-BelongsToThisHub $nt) -and (-not ($nt.ToLowerInvariant().StartsWith($HubPosix.ToLowerInvariant() + "/_shortcuts/")))) { return $true }
            }
        }
    }
    $gSkillsJson = Join-Path $env:USERPROFILE ".gemini\config\skills.json"
    if (Test-Path -LiteralPath $gSkillsJson) {
        try {
            $gCfg = (Get-Content -LiteralPath $gSkillsJson -Raw -Encoding UTF8) | ConvertFrom-Json
            if ($null -ne $gCfg -and $null -ne $gCfg.PSObject.Properties["entries"] -and $null -ne $gCfg.entries) {
                foreach ($e in @($gCfg.entries)) {
                    if ($null -ne $e -and $null -ne $e.PSObject.Properties["path"] -and (([string]$e.path).TrimEnd("/") -ieq $HubPosix)) {
                        return $true
                    }
                }
            }
        } catch {}
    }
    return $false
}

# 0. 读取已记忆或从 v1.2.4 自动识别的挂载模式（除非本次显式指定 -IncludeAll 或 -SingleEntry）
$effectiveIncludeAll = $false
if ($IncludeAll) {
    $effectiveIncludeAll = $true
} elseif ($SingleEntry) {
    $effectiveIncludeAll = $false
} elseif (Test-Path -LiteralPath $ModeFile) {
    try {
        $savedMode = (Get-Content -LiteralPath $ModeFile -Raw -Encoding UTF8).Trim().ToLowerInvariant()
        if ($savedMode -eq "all") {
            $effectiveIncludeAll = $true
        }
    } catch {}
} elseif (Detect-LegacyIncludeAll) {
    $effectiveIncludeAll = $true
    Write-Host "[兼容迁移] 检测到现有客户端已按旧版全挂载模式联接本仓技能，自动沿用全挂载模式（如需切换单入口请加 -SingleEntry）。" -ForegroundColor Cyan
}

function Resolve-RealConfigPath {
    param([string]$Path)
    $seen = @{}
    while (Test-Path -LiteralPath $Path) {
        $item = Get-Item -LiteralPath $Path -Force -ErrorAction Stop
        if (-not ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { break }
        $t = Get-NormalizedLinkTarget $item
        if (-not $t -or $seen.ContainsKey($t)) { throw "无法解析配置链接 $Path" }
        $seen[$t] = $true
        $Path = $t -replace "/", "\"
    }
    return $Path
}

function Write-Utf8AtomicWithBackup {
    param(
        [string]$Path,
        [string]$Content,
        [switch]$NoBackup
    )
    $realPath = Resolve-RealConfigPath -Path $Path
    $utf8NoBom = [System.Text.UTF8Encoding]::new($false)
    $parent = Split-Path -Parent $realPath
    if ($parent) {
        New-Item -ItemType Directory -Force -Path $parent | Out-Null
    }
    if (Test-Path -LiteralPath $realPath) {
        try {
            $existing = [System.IO.File]::ReadAllText($realPath, $utf8NoBom)
            if ($existing -ceq $Content) {
                return $false
            }
        } catch {}
        if (-not $NoBackup) {
            $origBak = $realPath + ".savebay.orig.bak"
            try {
                [IO.File]::Copy($realPath, $origBak, $false)
            } catch [IO.IOException] {
                # Only ERROR_FILE_EXISTS / ERROR_ALREADY_EXISTS can be ignored.
                if (($_.Exception.HResult -band 65535) -notin @(80, 183) -or
                    -not [IO.File]::Exists($origBak) -or
                    ([IO.File]::GetAttributes($origBak) -band [IO.FileAttributes]::ReparsePoint)) { throw }
            }
            $latest = $realPath + ".savebay.bak"
            if ([IO.File]::Exists($latest) -and ([IO.File]::GetAttributes($latest) -band [IO.FileAttributes]::ReparsePoint)) {
                throw "备份路径是链接，已停止写入 $latest"
            }
            [IO.File]::Copy($realPath, $latest, $true)
        }
    }
    $tmp = Join-Path $parent ("." + (Split-Path -Leaf $realPath) + ".savebay." + $PID + "." + ([Guid]::NewGuid().ToString("N").Substring(0, 8)) + ".tmp")
    try {
        [System.IO.File]::WriteAllText($tmp, $Content, $utf8NoBom)
        if (Test-Path -LiteralPath $realPath) {
            [System.IO.File]::Replace($tmp, $realPath, [NullString]::Value)
        } else {
            Move-Item -LiteralPath $tmp -Destination $realPath -Force
        }
    } finally {
        if (Test-Path -LiteralPath $tmp) {
            Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue
        }
    }
    return $true
}

function Test-DirWritable {
    param([string]$DirPath)
    $probe = Join-Path $DirPath (".savebay-write-probe-" + $PID + "-" + ([Guid]::NewGuid().ToString("N").Substring(0, 6)))
    try {
        [System.IO.File]::WriteAllText($probe, "", [System.Text.UTF8Encoding]::new($false))
        Remove-Item -LiteralPath $probe -Force -ErrorAction SilentlyContinue
        return $true
    } catch {
        return $false
    }
}

function Split-CommandTokens {
    param([string]$Cmd)
    $tokens = [System.Collections.Generic.List[string]]::new()
    if ([string]::IsNullOrWhiteSpace($Cmd)) { return @() }
    $cur = New-Object System.Text.StringBuilder
    $quote = [char]0
    for ($idx = 0; $idx -lt $Cmd.Length; $idx++) {
        $ch = $Cmd[$idx]
        if ($quote -ne [char]0) {
            if ($ch -eq $quote) {
                $quote = [char]0
            } else {
                [void]$cur.Append($ch)
            }
        } elseif ($ch -eq '"' -or $ch -eq "'") {
            $quote = $ch
        } elseif ([char]::IsWhiteSpace($ch)) {
            if ($cur.Length -gt 0) {
                $tokens.Add($cur.ToString())
                [void]$cur.Clear()
            }
        } else {
            [void]$cur.Append($ch)
        }
    }
    if ($quote -ne [char]0) { return @() }
    if ($cur.Length -gt 0) { $tokens.Add($cur.ToString()) }
    return @($tokens)
}

function Test-IsSaveBayHookCommand {
    param([string]$Command)
    if ($Command -match '[&|;<>\x60\r\n]|\$\(|""|\x27\x27') { return $false }
    $tokens = @(Split-CommandTokens -Cmd $Command)
    if ($tokens.Count -lt 2) { return $false }
    $exe = [IO.Path]::GetFileName($tokens[0])
    if ($exe -notmatch '^(python(\d+(\.\d+)?)?|py)(\.exe)?$') { return $false }
    for ($i = 1; $i -lt $tokens.Count - 1; $i++) {
        if ($tokens[$i] -cin @("-B", "-S")) { continue }
        if ($tokens[$i] -ceq "-X" -and $tokens[$i+1] -ceq "utf8") { $i++; continue }
        return $false
    }
    $scriptPath = $tokens[-1] -replace "\\", "/"
    return $scriptPath -match '(^|/)hub-sync/hook\.py$' -and -not $scriptPath.StartsWith("-")
}

# 1. 自动在仓库平级创建轻便工作区空目录（已存在则保留，绝不覆盖）
Write-Host ">>> 检查平级外部工作目录（大文件不进 SaveBay 仓库）" -ForegroundColor Cyan
foreach ($folder in @("00_inbox", "literature", "paper-notes")) {
    $p = Join-Path $WorkspaceRoot $folder
    if (-not (Test-Path -LiteralPath $p)) {
        New-Item -ItemType Directory -Force -Path $p | Out-Null
        Write-Host "  [已创建空目录] $p" -ForegroundColor Green
    } else {
        Write-Host "  [已存在，保留] $p" -ForegroundColor DarkGray
    }
}

# 2. 确定本次要全局挂载的技能目录（默认单入口含 hub-sync + 5 个跨端快捷斜杠菜单）
$ShortcutDirs = @()
$ShortcutsRoot = Join-Path $HubRoot "_shortcuts"
if (Test-Path -LiteralPath $ShortcutsRoot) {
    $ShortcutDirs = @(Get-ChildItem -LiteralPath $ShortcutsRoot -Directory | Where-Object {
        (-not $_.Name.StartsWith(".")) -and (Test-Path -LiteralPath (Join-Path $_.FullName "SKILL.md"))
    })
}
if ($effectiveIncludeAll) {
    $SkillDirs = @(Get-ChildItem -LiteralPath $HubRoot -Directory | Where-Object {
        (-not $_.Name.StartsWith("_")) -and (-not $_.Name.StartsWith(".")) -and ($_.Name -ne "mcp") -and (Test-Path -LiteralPath (Join-Path $_.FullName "SKILL.md"))
    }) + $ShortcutDirs
} else {
    $hubSyncDir = Join-Path $HubRoot "hub-sync"
    if (Test-Path -LiteralPath (Join-Path $hubSyncDir "SKILL.md")) {
        $SkillDirs = @(Get-Item -LiteralPath $hubSyncDir) + $ShortcutDirs
    } else {
        $SkillDirs = @()
    }
}

if ($SkillDirs.Count -eq 0) {
    Write-Host "未在 $HubRoot 下找到可挂载的技能目录（缺少 hub-sync\SKILL.md）。" -ForegroundColor Yellow
    exit 1
}

$DesiredNames = @($SkillDirs | ForEach-Object { $_.Name })

# 3. 联接到本机检测到的 AI 客户端全局技能目录（通用 .agents 始终同步）
$Targets = @(
    @{ Key = "gemini"; Name = "Antigravity (.gemini)"; Path = (Join-Path $env:USERPROFILE ".gemini\config\skills"); Root = (Join-Path $env:USERPROFILE ".gemini") },
    @{ Key = "codex";  Name = "Codex / GPT (.codex)";  Path = (Join-Path $env:USERPROFILE ".codex\skills");         Root = (Join-Path $env:USERPROFILE ".codex") },
    @{ Key = "dsh";    Name = "DSH NEXT (.dsh)";       Path = (Join-Path $env:USERPROFILE ".dsh\skills");           Root = (Join-Path $env:USERPROFILE ".dsh") },
    @{ Key = "claude"; Name = "Claude Code (.claude)"; Path = (Join-Path $env:USERPROFILE ".claude\skills");        Root = (Join-Path $env:USERPROFILE ".claude") },
    @{ Key = "agents"; Name = "通用 Agent (.agents)";  Path = (Join-Path $env:USERPROFILE ".agents\skills");        AlwaysCreate = $true }
)

$linkedSuccessCount = 0
$hadLinkErrors = $false
$clientConflict = @{}

foreach ($target in $Targets) {
    $cKey = $target.Key
    $clientConflict[$cKey] = $false
    if (-not $target.AlwaysCreate -and -not (Test-Path -LiteralPath $target.Root)) {
        Write-Host "[跳过未安装客户端] $($target.Name)" -ForegroundColor DarkGray
        continue
    }

    $targetRoot = $target.Path
    try {
        New-Item -ItemType Directory -Force -Path $targetRoot | Out-Null
    } catch {
        Write-Host "[错误] 无法创建目录 ${targetRoot}：$($_.Exception.Message)" -ForegroundColor Red
        $hadLinkErrors = $true
        $clientConflict[$cKey] = $true
        continue
    }
    if (-not (Test-DirWritable -DirPath $targetRoot)) {
        Write-Host "[错误] 目标目录不可写，已跳过：$targetRoot" -ForegroundColor Red
        $hadLinkErrors = $true
        $clientConflict[$cKey] = $true
        continue
    }

    Write-Host "`n>>> 正在挂载到 $($target.Name): $targetRoot" -ForegroundColor Cyan

    # 清理指向本仓库内部的历史旧联接（绝不碰第三方技能或普通目录）
    Get-ChildItem -LiteralPath $targetRoot -Force -ErrorAction SilentlyContinue | ForEach-Object {
        if ($_.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            if ($DesiredNames -notcontains $_.Name) {
                $normTarget = Get-NormalizedLinkTarget $_
                if (Test-BelongsToThisHub $normTarget) {
                    $_.Delete()
                    Write-Host "  [已清理旧联接] $($_.Name) -> $normTarget" -ForegroundColor DarkGray
                }
            }
        }
    }

    foreach ($dir in $SkillDirs) {
        $linkPath = Join-Path $targetRoot $dir.Name
        $sourcePath = $dir.FullName
        $sourcePosix = ($sourcePath -replace "\\", "/").TrimEnd("/")

        $existingItem = $null
        try { $existingItem = Get-Item -LiteralPath $linkPath -Force -ErrorAction Stop } catch {}
        $prevTargetRaw = $null
        if ($null -ne $existingItem) {
            if ($existingItem.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                $normExisting = Get-NormalizedLinkTarget $existingItem
                if ($normExisting -ieq $sourcePosix) {
                    Write-Host "  [已关联，保持] $($dir.Name) -> $sourcePath" -ForegroundColor Green
                    $linkedSuccessCount++
                    continue
                }
                $targetStillValid = $false
                if (-not [string]::IsNullOrWhiteSpace($normExisting)) {
                    $winExisting = $normExisting -replace "/", "\"
                    $targetStillValid = Test-Path -LiteralPath $winExisting
                }
                if ($targetStillValid -and (-not (Test-BelongsToThisHub $normExisting)) -and (-not $Force)) {
                    Write-Host "  [冲突跳过] $($dir.Name) 当前指向另一有效仓库 ($normExisting)，已保留并跳过改写该客户端配置；如需改指本仓请加 -Force。" -ForegroundColor Yellow
                    $hadLinkErrors = $true
                    $clientConflict[$cKey] = $true
                    continue
                }
                $prevTargetRaw = if ($normExisting) { $normExisting -replace "/", "\" } else { $null }
                $existingItem.Delete()
            } else {
                Write-Host "  [跳过] $($dir.Name) 已存在普通文件夹，请手动确认。" -ForegroundColor Yellow
                $hadLinkErrors = $true
                $clientConflict[$cKey] = $true
                continue
            }
        }

        try {
            New-Item -ItemType Junction -Path $linkPath -Target $sourcePath | Out-Null
            Write-Host "  [已关联] $($dir.Name) -> $sourcePath" -ForegroundColor Green
            $linkedSuccessCount++
        } catch {
            Write-Host "  [错误] 创建联接失败 ($linkPath -> $sourcePath)：$($_.Exception.Message)" -ForegroundColor Red
            if ($prevTargetRaw -and (Test-Path -LiteralPath $prevTargetRaw)) {
                try {
                    New-Item -ItemType Junction -Path $linkPath -Target $prevTargetRaw | Out-Null
                } catch {
                    Write-Host "  [严重警告] 恢复旧联接失败 ($linkPath -> $prevTargetRaw)：$($_.Exception.Message)" -ForegroundColor Red
                }
            }
            $hadLinkErrors = $true
            $clientConflict[$cKey] = $true
        }
    }
}

# 探测本机可用的真实 Python（避开 Windows 应用商店占位别名）
$pyCmd = $null
foreach ($cand in @("python", "python3")) {
    $c = Get-Command $cand -ErrorAction SilentlyContinue
    if ($c -and ($c.Source -notmatch "WindowsApps\\python")) {
        $pyCmd = $cand
        break
    }
}
if (-not $pyCmd) {
    foreach ($pat in @("$env:LOCALAPPDATA\Programs\Python\Python*\python.exe", "$env:APPDATA\uv\python\*\python.exe", "$env:USERPROFILE\miniforge3\python.exe", "$env:USERPROFILE\miniconda3\python.exe")) {
        $hit = Get-Item $pat -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($hit) {
            $pyPosix = $hit.FullName -replace "\\", "/"
            if ($pyPosix -notmatch "\s") {
                $pyCmd = $pyPosix
                break
            }
        }
    }
}

$HookPy = Join-Path $HubRoot "hub-sync\hook.py"

# 4. 若检测到 Antigravity (.gemini) 且无该客户端挂载冲突，安全更新配置
$GeminiBase = Join-Path $env:USERPROFILE ".gemini"
if ((Test-Path -LiteralPath $GeminiBase) -and (-not $clientConflict["gemini"])) {
    $GeminiConfigDir = Join-Path $GeminiBase "config"
    New-Item -ItemType Directory -Force -Path $GeminiConfigDir | Out-Null
    $SkillsJsonPath = Join-Path $GeminiConfigDir "skills.json"

    $cfg = $null
    if (Test-Path -LiteralPath $SkillsJsonPath) {
        $rawJson = Get-Content -LiteralPath $SkillsJsonPath -Raw -Encoding UTF8
        if ([string]::IsNullOrWhiteSpace($rawJson)) {
            $cfg = [PSCustomObject]@{ entries = @() }
        } else {
            try {
                $cfg = $rawJson | ConvertFrom-Json
            } catch {
                Write-Host "`n[警告] $SkillsJsonPath JSON 格式异常，已跳过写入以免破坏原文件：$($_.Exception.Message)" -ForegroundColor Yellow
                $cfg = $null
            }
        }
    } elseif ($effectiveIncludeAll) {
        $cfg = [PSCustomObject]@{ entries = @() }
    }

    if ($null -ne $cfg) {
        $entryList = [System.Collections.Generic.List[object]]::new()
        if ($null -ne $cfg.PSObject.Properties["entries"] -and $null -ne $cfg.entries) {
            foreach ($e in @($cfg.entries)) {
                $entryList.Add($e)
            }
        }

        if ($effectiveIncludeAll) {
            $exists = $false
            foreach ($e in $entryList) {
                if ($null -ne $e -and ($e.PSObject.Properties["path"]) -and (([string]$e.path).TrimEnd("/") -ieq $HubPosix)) {
                    $exists = $true
                    break
                }
            }
            if (-not $exists) {
                $entryList.Add([PSCustomObject]@{
                    path    = $HubPosix
                    exclude = @("_.*", "mcp")
                })
                if ($null -ne $cfg.PSObject.Properties["entries"]) {
                    $cfg.entries = @($entryList)
                } else {
                    $cfg | Add-Member -NotePropertyName entries -NotePropertyValue @($entryList) -Force
                }
                $jsonStr = $cfg | ConvertTo-Json -Depth 10
                [void](Write-Utf8AtomicWithBackup -Path $SkillsJsonPath -Content ($jsonStr + "`n"))
                Write-Host "`n[已更新配置] $SkillsJsonPath (全挂载模式已登记 $HubPosix)" -ForegroundColor Green
            }
        } else {
            $kept = [System.Collections.Generic.List[object]]::new()
            $removedWholeHub = $false
            foreach ($e in $entryList) {
                if ($null -ne $e -and ($e.PSObject.Properties["path"]) -and (([string]$e.path).TrimEnd("/") -ieq $HubPosix)) {
                    $removedWholeHub = $true
                    continue
                }
                $kept.Add($e)
            }
            if ($removedWholeHub) {
                if ($null -ne $cfg.PSObject.Properties["entries"]) {
                    $cfg.entries = @($kept)
                } else {
                    $cfg | Add-Member -NotePropertyName entries -NotePropertyValue @($kept) -Force
                }
                $jsonStr = $cfg | ConvertTo-Json -Depth 10
                [void](Write-Utf8AtomicWithBackup -Path $SkillsJsonPath -Content ($jsonStr + "`n"))
                Write-Host "`n[已精简配置] $SkillsJsonPath (已移除整仓扫描，仅常驻 skills/hub-sync 单入口)" -ForegroundColor Green
            }
        }
    }

    $GeminiMd = Join-Path $GeminiBase "GEMINI.md"
    if (-not (Test-Path -LiteralPath $GeminiMd)) {
        [void](Write-Utf8AtomicWithBackup -Path $GeminiMd -Content "除非我另有要求，请始终使用简体中文回复。`n" -NoBackup)
        Write-Host "[已创建默认全局规则] $GeminiMd" -ForegroundColor Green
    } else {
        Write-Host "[保留已有全局规则] $GeminiMd" -ForegroundColor DarkGray
    }

    if (Test-Path -LiteralPath $HookPy) {
        if ($pyCmd) {
            $HooksJsonPath = Join-Path $GeminiConfigDir "hooks.json"
            $hookObj = [ordered]@{}
            $hooksOk = $true
            if (Test-Path -LiteralPath $HooksJsonPath) {
                $rawHooks = Get-Content -LiteralPath $HooksJsonPath -Raw -Encoding UTF8
                if (-not [string]::IsNullOrWhiteSpace($rawHooks)) {
                    try {
                        $parsedHooks = $rawHooks | ConvertFrom-Json
                        foreach ($hp in $parsedHooks.PSObject.Properties) {
                            $hookObj[$hp.Name] = $hp.Value
                        }
                    } catch {
                        Write-Host "[警告] $HooksJsonPath JSON 格式异常，已跳过写入以免破坏原配置：$($_.Exception.Message)" -ForegroundColor Yellow
                        $hooksOk = $false
                    }
                }
            }
            if ($hooksOk) {
                $hookObj["hub-sync-instant"] = [ordered]@{
                    PreInvocation = @(
                        [ordered]@{
                            type    = "command"
                            command = "$pyCmd -B -S skills/hub-sync/hook.py"
                            timeout = 5
                        }
                    )
                }
                $hooksOut = $hookObj | ConvertTo-Json -Depth 10
                [void](Write-Utf8AtomicWithBackup -Path $HooksJsonPath -Content ($hooksOut + "`n"))
                Write-Host "[已启用极速钩子] $HooksJsonPath (hub-sync-instant: 极速接力 + 工具路由 + 轮数自检提醒)" -ForegroundColor Green
            }
        } else {
            Write-Host "[提示] 未检测到 Python，已跳过注册 Antigravity hub-sync 钩子（装好 Python 后重跑本脚本即可开启）" -ForegroundColor DarkGray
        }
    }

    # 4.5 安装/更新 Antigravity 原生插件与常驻侧边栏/右侧栏按钮（MCP App）
    $McpAppPy = Join-Path $HubRoot "hub-sync\mcp_app.py"
    $McpAppUi = Join-Path $HubRoot "hub-sync\mcp_app_ui.html"
    if ((Test-Path -LiteralPath $McpAppPy) -and (Test-Path -LiteralPath $McpAppUi)) {
        $PluginDir = Join-Path (Join-Path $GeminiConfigDir "plugins") "savebay"
        $PluginAssets = Join-Path $PluginDir "assets"
        New-Item -ItemType Directory -Force -Path $PluginAssets | Out-Null

        $LogoSrc = Join-Path $HubRoot "hub-sync\assets\savebay-logo.svg"
        if (Test-Path -LiteralPath $LogoSrc) {
            Copy-Item -LiteralPath $LogoSrc -Destination (Join-Path $PluginAssets "logo.svg") -Force
        }

        $pluginManifest = [ordered]@{
            name             = "savebay"
            displayName      = "SaveBay 存档坞"
            version          = "1.5.0"
            description      = "SaveBay 存档坞：左侧边栏与对话右侧 + 栏常驻快捷按钮（一键接力、调工具、存档、新建课题、全库搜坑与本地质粒秒检）。"
            logo             = "assets/logo.svg"
            suggestedPrompts = @("接力", "工具", "新建一个科研课题")
            repository       = "https://github.com/xk2992865977-ui/savebay"
        }
        $pluginJsonStr = ($pluginManifest | ConvertTo-Json -Depth 6) + "`n"
        [void](Write-Utf8AtomicWithBackup -Path (Join-Path $PluginDir "plugin.json") -Content $pluginJsonStr -NoBackup)

        if ($pyCmd) {
            $mcpPyExe = $pyCmd
            $resolvedPy = Get-Command $pyCmd -ErrorAction SilentlyContinue
            if ($resolvedPy -and ($resolvedPy.Source -notmatch "WindowsApps\\python")) {
                $mcpPyExe = $resolvedPy.Source
            }
            $mcpCfg = [ordered]@{
                mcpServers = [ordered]@{
                    savebay = [ordered]@{
                        command = $mcpPyExe
                        args    = @("-B", "-X", "utf8", ($McpAppPy -replace "\\", "/"))
                        env     = [ordered]@{
                            AGENT_HUB_ROOT = $HubPosix
                        }
                    }
                }
            }
            $mcpJsonStr = ($mcpCfg | ConvertTo-Json -Depth 8) + "`n"
            [void](Write-Utf8AtomicWithBackup -Path (Join-Path $PluginDir "mcp_config.json") -Content $mcpJsonStr -NoBackup)
            Write-Host "[已安装 Antigravity 常驻按钮插件] $PluginDir (左侧栏 & 对话右侧 + 栏可见 SaveBay 存档坞)" -ForegroundColor Green
        }
    }
}

# 5. 若检测到 Claude Code (.claude) 且无挂载冲突，按单个 hook 元素严格词法过滤合并 settings.json
$ClaudeBase = Join-Path $env:USERPROFILE ".claude"
if ((Test-Path -LiteralPath $ClaudeBase) -and (Test-Path -LiteralPath $HookPy) -and (-not $clientConflict["claude"])) {
    if ($pyCmd) {
        $ClaudeSettings = Join-Path $ClaudeBase "settings.json"
        $claudeHookPyPosix = ($HookPy -replace "\\", "/")
        $claudeHookCmd = if ($claudeHookPyPosix -match "\s") {
            "$pyCmd -B -S `"$claudeHookPyPosix`""
        } else {
            "$pyCmd -B -S $claudeHookPyPosix"
        }

        $ccCfg = [ordered]@{}
        $ccOk = $true
        if (Test-Path -LiteralPath $ClaudeSettings) {
            $rawCc = Get-Content -LiteralPath $ClaudeSettings -Raw -Encoding UTF8
            if (-not [string]::IsNullOrWhiteSpace($rawCc)) {
                try {
                    $parsedCc = $rawCc | ConvertFrom-Json
                    foreach ($p in $parsedCc.PSObject.Properties) {
                        $ccCfg[$p.Name] = $p.Value
                    }
                } catch {
                    Write-Host "[警告] $ClaudeSettings JSON 格式异常，已跳过写入以免破坏原配置：$($_.Exception.Message)" -ForegroundColor Yellow
                    $ccOk = $false
                }
            }
        }
        if ($ccOk) {
            $nativePluginActive = $false
            if ($ccCfg.Contains("enabledPlugins") -and $null -ne $ccCfg["enabledPlugins"]) {
                foreach ($ep in $ccCfg["enabledPlugins"].PSObject.Properties) {
                    if (($ep.Name -match "^(agent-hub|savebay)(@|$)") -and ($ep.Value -eq $true)) {
                        $nativePluginActive = $true
                        break
                    }
                }
            }

            $hooksMap = [ordered]@{}
            if ($ccCfg.Contains("hooks") -and $null -ne $ccCfg["hooks"]) {
                foreach ($hp in $ccCfg["hooks"].PSObject.Properties) {
                    $hooksMap[$hp.Name] = $hp.Value
                }
            }

            foreach ($evSpec in @(
                @{ Event = "UserPromptSubmit"; Matcher = "" },
                @{ Event = "PreCompact";       Matcher = "auto|manual" }
            )) {
                $evName = $evSpec.Event
                $kept = [System.Collections.Generic.List[object]]::new()
                if ($hooksMap.Contains($evName) -and $null -ne $hooksMap[$evName]) {
                    foreach ($grp in @($hooksMap[$evName])) {
                        if ($null -ne $grp -and $grp.PSObject.Properties["hooks"] -and $null -ne $grp.hooks) {
                            $remainHooks = [System.Collections.Generic.List[object]]::new()
                            foreach ($h in @($grp.hooks)) {
                                $isHubHook = ($null -ne $h) -and ($h.type -eq "command") -and ($h.command -is [string]) -and (Test-IsSaveBayHookCommand -Command ([string]$h.command))
                                if (-not $isHubHook) {
                                    $remainHooks.Add($h)
                                }
                            }
                            if ($remainHooks.Count -gt 0) {
                                $cloned = [ordered]@{}
                                foreach ($gp in $grp.PSObject.Properties) {
                                    if ($gp.Name -eq "hooks") {
                                        $cloned["hooks"] = @($remainHooks)
                                    } else {
                                        $cloned[$gp.Name] = $gp.Value
                                    }
                                }
                                $kept.Add($cloned)
                            }
                        } else {
                            $kept.Add($grp)
                        }
                    }
                }
                if (-not $nativePluginActive) {
                    $kept.Add([ordered]@{
                        matcher = $evSpec.Matcher
                        hooks   = @(
                            [ordered]@{
                                type    = "command"
                                command = $claudeHookCmd
                                timeout = 5
                            }
                        )
                    })
                }
                if ($kept.Count -gt 0) {
                    $hooksMap[$evName] = @($kept)
                } elseif ($hooksMap.Contains($evName)) {
                    $hooksMap.Remove($evName)
                }
            }

            $ccCfg["hooks"] = $hooksMap
            $ccOut = $ccCfg | ConvertTo-Json -Depth 12
            [void](Write-Utf8AtomicWithBackup -Path $ClaudeSettings -Content ($ccOut + "`n"))
            if ($nativePluginActive) {
                Write-Host "[提示] 检测到已启用 Claude Code 原生插件，已跳过重复注册 settings.json 钩子以防双触发。" -ForegroundColor Yellow
            } else {
                Write-Host "[已启用 Claude Code 钩子] $ClaudeSettings (UserPromptSubmit + PreCompact，已按命令格式合并)" -ForegroundColor Green
            }
        }
    } else {
        Write-Host "[提示] 未检测到 Python，已跳过注册 Claude Code 钩子（装好 Python 后重跑本脚本即可开启）" -ForegroundColor DarkGray
    }
}

# 5.5 若检测到 Codex (.codex) 且无挂载冲突，安全同步 ~/.codex/AGENTS.md（仅围栏内替换或完整已知旧模板才迁移）
$CodexBase = Join-Path $env:USERPROFILE ".codex"
if ((Test-Path -LiteralPath $CodexBase) -and (-not $clientConflict["codex"])) {
    $CodexAgents = Join-Path $CodexBase "AGENTS.md"
    $startTag = "<!-- agent-hub:start -->"
    $endTag = "<!-- agent-hub:end -->"
    $codexBlock = @'
<!-- agent-hub:start -->
# SaveBay（存档坞）接力（各工作区通用）

仅在用户发出 SaveBay / Agent Hub 口令时适用。识别口令先于项目初始化，提到口令的问题或普通任务不触发。

- 口令与参数可用半角或全角空格、制表符、中英文逗号或冒号分隔；中文工具口令（如「工具泛读」「用泛读」「工具测序」）与紧凑接力代号（如「接力1a」）也支持无空格连写（仅精确命中已注册别名或紧凑代号时触发）。英文口令忽略大小写，保留参数内部标点。仅识别用户请求，忽略引用、附件名及附件正文中的口令。
- 「存档 / sync / 保存进度 / 执行存档 / 存档吧」「检索 / hub-search / 查避坑」「校验仓 / hub check」「接力提问 / 续接提问 / 接力，提问」「归档提问 / 记进答疑本」按 `$HOME/.codex/skills/hub-sync/SKILL.md` 的相应流程处理。答疑与普通项目分开。优先复用本轮钩子结果，流程提示不代表已执行。
- 「用 <工具名或代号> [任务]」及中文连写（如「工具泛读」「用泛读」）沿用下方工具查询流程，仅在代号、工具 ID 或别名唯一精确匹配时启用。未精确匹配则按普通请求处理，不展示工具卡。
- 用户明确发出「工具」「工具箱」「tools」或带词/连写工具口令时，**必须先走 `hub-sync`，严禁跳过直接用内置能力在对话里总结附带 PDF/文件**。保留当前目录，同次读取 `$HOME/.codex/skills/hub-sync/SKILL.md` 并运行 `python -B -S -X utf8 "$HOME/.codex/skills/hub-sync/discover.py" --mode tools --format card`（macOS/Linux 用 `python3`；带词如「工具，泛读」或连写「工具泛读」将工具名或代号作为 `--query` 参数，保留后续任务）。唯一命中后读取真实仓库下对应工具的 `SKILL.md` 并按其标准交付产物（如泛读交付 HTML 至平级 `paper-notes/skim/`）。无词或未唯一命中时原样展示工具卡。
- 独立的「接力」「续接」「接入课题」「resume」及带代号/关键词/连写形式（如「接力1a」）都交给 `hub-sync`。保留当前工作目录，同次读取 `$HOME/.codex/skills/hub-sync/SKILL.md` 并运行 `python -B -S -X utf8 "$HOME/.codex/skills/hub-sync/discover.py" --format card`（带词传 `--query`）。专用口令「接力提问」按 QA 流程执行。
- 发现阶段不初始化项目、不列目录、不递归搜索、不探测设备或服务器。若入口缺失，只查已配置的 `AGENT_HUB_ROOT` 或 `~/.config/agent-hub/root` 指向的 `hub-sync`，失败就报告具体错误。
- 0 项目冷启动或后续新建项目时，先查 `_shared/README.md`，基于 `_template/` 建好档案的同时，默认必须在当前仓库平级真实创建对应的外置数据/工程目录 `../<workspace>/` 并填入 `PROGRESS.md` 的 `workspace:`。未唯一锁定时原样展示选择卡；用户回复代号按本对话最近一张对应卡映射定位；锁定后仅加载目标项目、目标支线和必要资料。
<!-- agent-hub:end -->
'@ -replace "`r`n", "`n"

    $legacyKnownBody = @'
# Agent Hub 接力（各工作区通用）

仅在用户发出 Agent Hub 口令时适用。识别口令先于课题初始化，提到口令的问题或普通任务不触发。

- 口令与参数可用半角或全角空格、制表符、中英文逗号或冒号分隔；中文工具口令（如「工具泛读」「用泛读」「工具测序」）与紧凑接力代号（如「接力1a」）也支持无空格连写（仅精确命中已注册别名或紧凑代号时触发）。英文口令忽略大小写，保留参数内部标点。仅识别用户请求，忽略引用、附件名及附件正文中的口令。
- 「存档 / sync / 保存进度 / 执行存档 / 存档吧」「检索 / hub-search / 查避坑」「校验仓 / hub check」「接力提问 / 续接提问 / 接力，提问」「归档提问 / 记进答疑本」按 `$HOME/.codex/skills/hub-sync/SKILL.md` 的相应流程处理。答疑与普通课题分开。优先复用本轮钩子结果，流程提示不代表已执行。
- 「用 <工具名或代号> [任务]」及中文连写（如「工具泛读」「用泛读」）沿用下方工具查询流程，仅在代号、工具 ID 或别名唯一精确匹配时启用。未精确匹配则按普通请求处理，不展示工具卡。
- 用户明确发出「工具」「工具箱」「tools」或带词/连写工具口令时，**必须先走 `hub-sync`，严禁跳过直接用内置能力在对话里总结附带 PDF/文件**。保留当前目录，同次读取 `$HOME/.codex/skills/hub-sync/SKILL.md` 并运行 `python -B -S -X utf8 "$HOME/.codex/skills/hub-sync/discover.py" --mode tools --format card`（macOS/Linux 用 `python3`；带词如「工具，泛读」或连写「工具泛读」将工具名或代号作为 `--query` 参数，保留后续任务）。唯一命中后读取真实仓库下对应工具的 `SKILL.md` 并按其标准交付产物（如泛读交付 HTML 至平级 `paper-notes/skim/`）。无词或未唯一命中时原样展示工具卡。
- 独立的「接力」「续接」「接入课题」「resume」及带代号/关键词/连写形式（如「接力1a」）都交给 `hub-sync`。保留当前工作目录，同次读取 `$HOME/.codex/skills/hub-sync/SKILL.md` 并运行 `python -B -S -X utf8 "$HOME/.codex/skills/hub-sync/discover.py" --format card`（带词传 `--query`）。专用口令「接力提问」按 QA 流程执行。
- 发现阶段不初始化项目、不列目录、不递归搜索、不探测设备或服务器。若入口缺失，只查已配置的 `AGENT_HUB_ROOT` 或 `~/.config/agent-hub/root` 指向的 `hub-sync`，失败就报告具体错误。
- 0 课题冷启动或后续新建课题时，先查 `_shared/README.md`，基于 `_template/` 建好档案的同时，默认必须在 `agent-hub` 平级真实创建对应的外置数据/工程目录 `../<workspace>/` 并填入 `PROGRESS.md` 的 `workspace:`。未唯一锁定时原样展示选择卡；用户回复代号按本对话最近一张对应卡映射定位；锁定后仅加载目标课题、目标支线和必要资料。
'@ -replace "`r`n", "`n"

    $newCodexText = $null
    if (-not (Test-Path -LiteralPath $CodexAgents)) {
        $newCodexText = $codexBlock.TrimEnd("`n") + "`n"
    } else {
        $rawCodex = ([System.IO.File]::ReadAllText($CodexAgents, [System.Text.UTF8Encoding]::new($false))) -replace "`r`n", "`n"
        $sIdx = $rawCodex.IndexOf($startTag)
        $eIdx = $rawCodex.IndexOf($endTag)
        if ($sIdx -ge 0 -and $eIdx -gt $sIdx) {
            $before = $rawCodex.Substring(0, $sIdx)
            $after = $rawCodex.Substring($eIdx + $endTag.Length)
            $newCodexText = ($before + $codexBlock.TrimEnd("`n") + $after).TrimEnd("`n") + "`n"
        } elseif ($rawCodex -notmatch "(?m)^#\s*(Agent Hub|SaveBay（存档坞）)\s*接力") {
            if ([string]::IsNullOrWhiteSpace($rawCodex)) {
                $newCodexText = $codexBlock.TrimEnd("`n") + "`n"
            } else {
                $newCodexText = $rawCodex.TrimEnd() + "`n`n" + $codexBlock.TrimEnd("`n") + "`n"
            }
        } elseif ($rawCodex.Trim() -ceq $legacyKnownBody.Trim()) {
            $newCodexText = $codexBlock.TrimEnd("`n") + "`n"
        } else {
            Write-Host "[提示] $CodexAgents 含无围栏旧片段或用户自定义行，已跳过自动修改以免覆盖（可手动用 <!-- agent-hub:start/end --> 包裹旧块）。" -ForegroundColor Yellow
        }
    }

    if ($null -ne $newCodexText) {
        [void](Write-Utf8AtomicWithBackup -Path $CodexAgents -Content $newCodexText)
        Write-Host "[已同步 Codex 全局规则] $CodexAgents" -ForegroundColor Green
    }
}

# 6. 仅在挂载成功且无致命冲突时更新全局轻量根指针与模式记忆（最后提交）
if ($linkedSuccessCount -gt 0 -and (-not $hadLinkErrors)) {
    [void](Write-Utf8AtomicWithBackup -Path (Join-Path $AgentHubCfgDir "root") -Content ($HubPosix + "`n") -NoBackup)
    $modeVal = if ($effectiveIncludeAll) { "all" } else { "single" }
    [void](Write-Utf8AtomicWithBackup -Path $ModeFile -Content ($modeVal + "`n") -NoBackup)
} else {
    Write-Host "`n[警告] 存在挂载冲突或错误，已保留原有全局根指针 (~/.config/agent-hub/root) 未覆盖。" -ForegroundColor Yellow
}

# 7. 检查 Windows 应用商店假 python 别名占坑，提前提醒
$defaultPy = Get-Command python -ErrorAction SilentlyContinue
if ($defaultPy -and ($defaultPy.Source -match "WindowsApps\\python")) {
    Write-Host "`n[注意] 检测到系统默认 python 指向 Windows 应用商店占位别名 ($($defaultPy.Source))" -ForegroundColor Yellow
    Write-Host "  这会导致 Codex 等客户端运行接力/Python 技能时首次静默失败（退出码 1）。" -ForegroundColor Yellow
    Write-Host "  -> 建议关闭别名：Windows 开始菜单搜「管理应用执行别名」，关掉 python.exe 与 python3.exe；" -ForegroundColor DarkYellow
    Write-Host "  -> 如尚未安装全局 Python，可运行：winget install --id Python.Python.3.12 -e --source winget" -ForegroundColor DarkYellow
}

$modeLabel = if ($effectiveIncludeAll) { "全挂载模式（$($SkillDirs.Count) 个目录）" } else { "单入口精简模式（常驻 hub-sync + $($ShortcutDirs.Count) 个可见快捷菜单，所有 _tools/ 工具按需加载）" }
if ($hadLinkErrors) {
    Write-Host "`n部分挂载未完成（$modeLabel），请按上方警告排查后重试。" -ForegroundColor Yellow
    exit 1
}

Write-Host "`n全部完成！当前为 $modeLabel。" -ForegroundColor Cyan
Write-Host "下一步：打开 AI 客户端，输入「接力」接入或创建项目，输入「工具」按需打开工具箱！" -ForegroundColor Gray
