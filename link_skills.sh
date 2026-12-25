#!/usr/bin/env bash
# 将 SaveBay（存档坞）总控路由（hub-sync）一键软链接到本机已安装的 AI 客户端（兼容 macOS Bash 3.2）
# 说明：
#   1. 默认采用「单入口精简挂载」：全局仅常驻 hub-sync，所有 _tools/ 技能与项目按需加载；
#   2. 自动记住你的挂载模式（--include-all / --single-entry），并对 v1.2.4 老用户已有全挂载状态自动继承；
#   3. 按路径与命令格式识别归属，遇到冲突时保留指向其他仓库的有效 hub-sync 软链、Claude Code 第三方钩子或 Codex 自定义规则；
#   4. 某客户端发生同名外链冲突时同步跳过改写该客户端配置；修改外部配置前永久保留 *.savebay.orig.bak 并原子替换。
set -euo pipefail

MODE_ARG=""
FORCE_LINK=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --include-all) MODE_ARG="all"; shift ;;
    --single-entry) MODE_ARG="single"; shift ;;
    --force) FORCE_LINK=1; shift ;;
    -h|--help)
      echo "用法: ./link_skills.sh [--include-all | --single-entry] [--force]"
      exit 0 ;;
    *)
      echo "[错误] 未知参数: $1" >&2; exit 2 ;;
  esac
done

HUB_ROOT="$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKSPACE_ROOT="$(dirname "$HUB_ROOT")"
CFG_DIR="$HOME/.config/agent-hub"
MODE_FILE="$CFG_DIR/mode"

PY_BIN=""
for cand in python3 python; do
  if command -v "$cand" >/dev/null 2>&1 && "$cand" -B -c "import sys" >/dev/null 2>&1; then
    PY_BIN="$cand"
    break
  fi
done

resolve_link_target() {
  local link_path="$1"
  if [[ -n "$PY_BIN" ]]; then
    "$PY_BIN" -B - "$link_path" <<'PY'
import os, sys
p = sys.argv[1]
if not os.path.islink(p):
    sys.exit(0)
raw = os.readlink(p)
if not os.path.isabs(raw):
    raw = os.path.join(os.path.dirname(os.path.abspath(p)), raw)
print(os.path.realpath(raw).rstrip("/"))
PY
    return
  fi
  local raw
  raw="$(readlink "$link_path" 2>/dev/null || true)"
  if [[ -z "$raw" ]]; then
    printf '%s' ""
    return
  fi
  case "$raw" in
    /*) ;;
    *)
      local dir_part
      dir_part="$(cd -P "$(dirname "$link_path")" && pwd)"
      raw="${dir_part%/}/${raw}"
      ;;
  esac
  if [[ -d "$raw" ]]; then
    (cd -P "$raw" 2>/dev/null && pwd) || printf '%s' "${raw%/}"
  else
    printf '%s' "${raw%/}"
  fi
}

belongs_to_hub() {
  local dest="$1"
  case "$dest" in
    "$HUB_ROOT"|"$HUB_ROOT"/*) return 0 ;;
    *) return 1 ;;
  esac
}

detect_legacy_include_all() {
  local sr item bname dest
  for sr in "$HOME/.gemini/config/skills" "$HOME/.codex/skills" "$HOME/.dsh/skills" "$HOME/.claude/skills" "$HOME/.agents/skills"; do
    [[ -d "$sr" ]] || continue
    for item in "$sr"/*; do
      [[ -L "$item" ]] || continue
      bname="$(basename "$item")"
      [[ "$bname" == "hub-sync" ]] && continue
      dest="$(resolve_link_target "$item")"
      case "$dest" in
        "$HUB_ROOT/_shortcuts/"*) continue ;;
      esac
      if belongs_to_hub "$dest"; then
        return 0
      fi
    done
  done
  if [[ -f "$HOME/.gemini/config/skills.json" && -n "$PY_BIN" ]]; then
    if "$PY_BIN" -B - "$HOME/.gemini/config/skills.json" "$HUB_ROOT" <<'PY'
import json, sys
from pathlib import Path
try:
    cfg = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
except Exception:
    sys.exit(1)
hub = sys.argv[2].rstrip("/")
entries = cfg.get("entries") if isinstance(cfg, dict) else []
if isinstance(entries, list) and any(isinstance(e, dict) and str(e.get("path", "")).rstrip("/") == hub for e in entries):
    sys.exit(0)
sys.exit(1)
PY
    then
      return 0
    fi
  fi
  return 1
}

INCLUDE_ALL=0
if [[ "$MODE_ARG" == "all" ]]; then
  INCLUDE_ALL=1
elif [[ "$MODE_ARG" == "single" ]]; then
  INCLUDE_ALL=0
elif [[ -f "$MODE_FILE" ]]; then
  SAVED_MODE="$(tr -d ' \t\r\n' < "$MODE_FILE" | tr '[:upper:]' '[:lower:]' || true)"
  if [[ "$SAVED_MODE" == "all" ]]; then
    INCLUDE_ALL=1
  fi
elif detect_legacy_include_all; then
  INCLUDE_ALL=1
  echo "[兼容迁移] 检测到现有客户端已按旧版全挂载模式联接本仓技能，自动沿用全挂载模式（如需切换单入口请加 --single-entry）。"
fi

# 1. 自动在仓库平级创建轻便外部目录（已存在则保留）
echo ">>> 检查平级外部工作目录（大文件不进 SaveBay 仓库）"
for folder in 00_inbox literature paper-notes; do
  p="$WORKSPACE_ROOT/$folder"
  if [[ ! -d "$p" ]]; then
    mkdir -p "$p"
    echo "  [已创建空目录] $p"
  else
    echo "  [已存在，保留] $p"
  fi
done

if [[ ! -f "$HUB_ROOT/hub-sync/SKILL.md" ]]; then
  echo "[错误] 未在 $HUB_ROOT 找到 hub-sync/SKILL.md。" >&2
  exit 1
fi

should_keep_name() {
  local name="$1"
  if [[ "$name" == "hub-sync" ]]; then
    return 0
  fi
  if [[ "$name" != .* && -f "$HUB_ROOT/_shortcuts/$name/SKILL.md" ]]; then
    return 0
  fi
  if [[ "$INCLUDE_ALL" -eq 0 ]]; then
    return 1
  fi
  [[ "$name" != _* && "$name" != .* && "$name" != "mcp" && -f "$HUB_ROOT/$name/SKILL.md" ]]
}

LINKED_SUCCESS_COUNT=0
HAD_LINK_ERRORS=0
CONFLICT_GEMINI=0
CONFLICT_CODEX=0
CONFLICT_CLAUDE=0
CONFLICT_DSH=0
CONFLICT_AGENTS=0

mark_client_conflict() {
  HAD_LINK_ERRORS=1
  case "$1" in
    gemini) CONFLICT_GEMINI=1 ;;
    codex)  CONFLICT_CODEX=1 ;;
    claude) CONFLICT_CLAUDE=1 ;;
    dsh)    CONFLICT_DSH=1 ;;
    agents) CONFLICT_AGENTS=1 ;;
  esac
}

install_symlink_safe() {
  local ckey="$1"
  local target_root="$2"
  local name="$3"
  local src_dir="$4"
  local link_path="$target_root/$name"

  if [[ -L "$link_path" ]]; then
    local dest
    dest="$(resolve_link_target "$link_path")"
    if [[ "$dest" == "$src_dir" ]]; then
      echo "  [已关联，保持] $name -> $src_dir"
      LINKED_SUCCESS_COUNT=$((LINKED_SUCCESS_COUNT + 1))
      return 0
    fi
    if [[ -n "$dest" && -e "$link_path" ]] && ! belongs_to_hub "$dest" && [[ "$FORCE_LINK" -eq 0 ]]; then
      echo "  [冲突跳过] $name 当前指向另一有效仓库 ($dest)，已保留并跳过改写该客户端配置；如需改指本仓请加 --force。" >&2
      mark_client_conflict "$ckey"
      return 0
    fi
  elif [[ -e "$link_path" ]]; then
    echo "  [跳过] $name 已存在普通文件夹，请手动确认。" >&2
    mark_client_conflict "$ckey"
    return 0
  fi

  if ln -sfn -- "$src_dir" "$link_path" 2>/dev/null; then
    echo "  [已关联] $name -> $src_dir"
    LINKED_SUCCESS_COUNT=$((LINKED_SUCCESS_COUNT + 1))
  else
    echo "  [错误] 创建软链失败: $link_path -> $src_dir" >&2
    mark_client_conflict "$ckey"
  fi
}

sync_target() {
  local ckey="$1"
  local name="$2"
  local target_root="$3"
  local check_root="$4"
  local always_create="${5:-false}"

  if [[ "$always_create" != "true" && ! -d "$check_root" ]]; then
    echo "[跳过未安装客户端] $name"
    return
  fi

  if ! mkdir -p "$target_root" 2>/dev/null || [[ ! -w "$target_root" ]]; then
    echo "[错误] 目标目录不可写，已跳过：$target_root" >&2
    mark_client_conflict "$ckey"
    return
  fi

  echo ""
  echo ">>> 正在挂载到 $name: $target_root"

  # 清理指向本仓库内部的历史旧软链（不触碰第三方技能或普通目录）
  for item in "$target_root"/*; do
    [[ -L "$item" ]] || continue
    local bname target_dest
    bname="$(basename "$item")"
    if should_keep_name "$bname"; then
      continue
    fi
    target_dest="$(resolve_link_target "$item")"
    if belongs_to_hub "$target_dest"; then
      rm -f -- "$item"
      echo "  [已清理旧联接] $bname -> $target_dest"
    fi
  done

  if [[ "$INCLUDE_ALL" -eq 0 ]]; then
    install_symlink_safe "$ckey" "$target_root" "hub-sync" "$HUB_ROOT/hub-sync"
    if [[ -d "$HUB_ROOT/_shortcuts" ]]; then
      for sdir in "$HUB_ROOT/_shortcuts"/*/; do
        [[ -d "$sdir" ]] || continue
        local sbase
        sbase="$(basename "$sdir")"
        [[ "$sbase" == .* ]] && continue
        [[ -f "$sdir/SKILL.md" ]] || continue
        install_symlink_safe "$ckey" "$target_root" "$sbase" "${sdir%/}"
      done
    fi
    return
  fi

  for dir in "$HUB_ROOT"/*/; do
    [[ -d "$dir" ]] || continue
    local base
    base="$(basename "$dir")"
    [[ "$base" == _* || "$base" == .* || "$base" == "mcp" ]] && continue
    [[ -f "$dir/SKILL.md" ]] || continue
    install_symlink_safe "$ckey" "$target_root" "$base" "${dir%/}"
  done
  if [[ -d "$HUB_ROOT/_shortcuts" ]]; then
    for sdir in "$HUB_ROOT/_shortcuts"/*/; do
      [[ -d "$sdir" ]] || continue
      local sbase
      sbase="$(basename "$sdir")"
      [[ "$sbase" == .* ]] && continue
      [[ -f "$sdir/SKILL.md" ]] || continue
      install_symlink_safe "$ckey" "$target_root" "$sbase" "${sdir%/}"
    done
  fi
}

sync_target "gemini" "Antigravity (.gemini)" "$HOME/.gemini/config/skills" "$HOME/.gemini" "false"
sync_target "codex"  "Codex / GPT (.codex)"  "$HOME/.codex/skills"         "$HOME/.codex"  "false"
sync_target "dsh"    "DSH NEXT (.dsh)"       "$HOME/.dsh/skills"           "$HOME/.dsh"    "false"
sync_target "claude" "Claude Code (.claude)" "$HOME/.claude/skills"        "$HOME/.claude" "false"
sync_target "agents" "通用 Agent (.agents)"  "$HOME/.agents/skills"        "$HOME/.agents" "true"

HOOK_PY="$HUB_ROOT/hub-sync/hook.py"

# 若检测到 .gemini 目录且无该客户端冲突，安全合并配置
if [[ -d "$HOME/.gemini" && "$CONFLICT_GEMINI" -eq 0 ]]; then
  mkdir -p "$HOME/.gemini/config"
  SKILLS_JSON="$HOME/.gemini/config/skills.json"
  if [[ -n "$PY_BIN" ]]; then
    "$PY_BIN" -B - "$SKILLS_JSON" "$HUB_ROOT" "$INCLUDE_ALL" <<'PY'
import json, os, sys, uuid
from pathlib import Path

def write_atomic_bak(p: Path, text: str) -> None:
    target = p.resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    data = text.encode("utf-8")
    mode = 0o600

    def create(path, payload):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), mode & 0o600)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
                stream.flush()
                if hasattr(os, "fchmod"):
                    os.fchmod(stream.fileno(), mode)
        except BaseException:
            path.unlink()
            raise

    def replace(path, payload):
        tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        create(tmp, payload)
        try:
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)

    if target.exists():
        before = target.read_bytes()
        if before == data:
            return
        mode = target.stat().st_mode & 0o777
        original = target.with_name(target.name + ".savebay.orig.bak")
        try:
            create(original, before)
        except FileExistsError:
            if original.is_symlink() or not original.is_file():
                raise
        replace(target.with_name(target.name + ".savebay.bak"), before)
    replace(target, data)

p = Path(sys.argv[1])
hub = sys.argv[2].rstrip("/")
include_all = sys.argv[3] == "1"

if p.is_file():
    raw = p.read_text(encoding="utf-8").strip()
    if raw:
        try:
            cfg = json.loads(raw)
        except json.JSONDecodeError as exc:
            print(f"\n[警告] {p} JSON 格式异常，已跳过写入以免破坏原文件: {exc}")
            sys.exit(0)
    else:
        cfg = {"entries": []}
elif include_all:
    cfg = {"entries": []}
else:
    sys.exit(0)

if not isinstance(cfg, dict):
    print(f"\n[警告] {p} 顶层不是 JSON 对象，已跳过写入。")
    sys.exit(0)

entries = cfg.get("entries")
if not isinstance(entries, list):
    entries = []
    cfg["entries"] = entries

if include_all:
    if not any(isinstance(e, dict) and str(e.get("path", "")).rstrip("/") == hub for e in entries):
        entries.append({"path": hub, "exclude": ["_.*", "mcp"]})
        write_atomic_bak(p, json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")
        print(f"\n[已更新配置] {p} (全挂载模式已登记 {hub})")
else:
    kept = [e for e in entries if not (isinstance(e, dict) and str(e.get("path", "")).rstrip("/") == hub)]
    if len(kept) != len(entries):
        cfg["entries"] = kept
        write_atomic_bak(p, json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")
        print(f"\n[已精简配置] {p} (已移除整仓扫描，仅常驻 skills/hub-sync 单入口)")
PY
  fi

  if [[ ! -f "$HOME/.gemini/GEMINI.md" ]]; then
    printf '除非我另有要求，请始终使用简体中文回复。\n' > "$HOME/.gemini/GEMINI.md"
    echo "[已创建默认全局规则] $HOME/.gemini/GEMINI.md"
  fi

  HOOKS_JSON="$HOME/.gemini/config/hooks.json"
  if [[ -f "$HOOK_PY" && -n "$PY_BIN" ]]; then
    "$PY_BIN" -B - "$HOOKS_JSON" <<'PY'
import json, os, sys, uuid
from pathlib import Path

def write_atomic_bak(p: Path, text: str) -> None:
    target = p.resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    data = text.encode("utf-8")
    mode = 0o600

    def create(path, payload):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), mode & 0o600)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
                stream.flush()
                if hasattr(os, "fchmod"):
                    os.fchmod(stream.fileno(), mode)
        except BaseException:
            path.unlink()
            raise

    def replace(path, payload):
        tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        create(tmp, payload)
        try:
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)

    if target.exists():
        before = target.read_bytes()
        if before == data:
            return
        mode = target.stat().st_mode & 0o777
        original = target.with_name(target.name + ".savebay.orig.bak")
        try:
            create(original, before)
        except FileExistsError:
            if original.is_symlink() or not original.is_file():
                raise
        replace(target.with_name(target.name + ".savebay.bak"), before)
    replace(target, data)

p = Path(sys.argv[1])
if p.is_file():
    raw = p.read_text(encoding="utf-8").strip()
    if raw:
        try:
            cfg = json.loads(raw)
        except json.JSONDecodeError as exc:
            print(f"[警告] {p} JSON 格式异常，已跳过写入以免破坏原配置: {exc}")
            sys.exit(0)
    else:
        cfg = {}
else:
    cfg = {}

if not isinstance(cfg, dict):
    print(f"[警告] {p} 顶层不是 JSON 对象，已跳过写入。")
    sys.exit(0)

cfg["hub-sync-instant"] = {
    "PreInvocation": [
        {
            "type": "command",
            "command": "python3 -B -S skills/hub-sync/hook.py",
            "timeout": 5,
        }
    ]
}
write_atomic_bak(p, json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")
print(f"[已启用极速钩子] {p} (hub-sync-instant: 极速接力 + 工具路由 + 轮数自检提醒)")
PY
  fi

  # 安装/更新 Antigravity 原生插件与常驻侧边栏/右侧栏按钮（MCP App）
  if [[ -f "$HUB_ROOT/hub-sync/mcp_app.py" && -f "$HUB_ROOT/hub-sync/mcp_app_ui.html" && -n "$PY_BIN" ]]; then
    "$PY_BIN" -B - "$HOME/.gemini/config/plugins/savebay" "$HUB_ROOT" "$PY_BIN" <<'PY'
import json, shutil, sys
from pathlib import Path

plugin_dir = Path(sys.argv[1])
hub = Path(sys.argv[2]).resolve()
py_bin = sys.argv[3]
assets = plugin_dir / "assets"
assets.mkdir(parents=True, exist_ok=True)
logo_src = hub / "hub-sync" / "assets" / "savebay-logo.svg"
if logo_src.is_file():
    shutil.copyfile(logo_src, assets / "logo.svg")

manifest = {
    "name": "savebay",
    "displayName": "SaveBay 存档坞",
    "version": "1.5.0",
    "description": "SaveBay 存档坞：左侧边栏与对话右侧 + 栏常驻快捷按钮（一键接力、调工具、存档、新建课题、全库搜坑与本地质粒秒检）。",
    "logo": "assets/logo.svg",
    "suggestedPrompts": ["接力", "工具", "新建一个科研课题"],
    "repository": "https://github.com/xk2992865977-ui/savebay",
}
(plugin_dir / "plugin.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

mcp_cfg = {
    "mcpServers": {
        "savebay": {
            "command": py_bin,
            "args": ["-B", "-X", "utf8", (hub / "hub-sync" / "mcp_app.py").as_posix()],
            "env": {"AGENT_HUB_ROOT": hub.as_posix()},
        }
    }
}
(plugin_dir / "mcp_config.json").write_text(json.dumps(mcp_cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(f"[已安装 Antigravity 常驻按钮插件] {plugin_dir} (左侧栏 & 对话右侧 + 栏可见 SaveBay 存档坞)")
PY
  fi
fi

# 若检测到 Claude Code (.claude) 且无该客户端冲突，严格词法过滤合并 settings.json
if [[ -d "$HOME/.claude" && -f "$HOOK_PY" && -n "$PY_BIN" && "$CONFLICT_CLAUDE" -eq 0 ]]; then
  CLAUDE_SETTINGS="$HOME/.claude/settings.json"
  "$PY_BIN" -B - "$CLAUDE_SETTINGS" "$HOOK_PY" <<'PY'
import json, os, re, shlex, sys, uuid
from pathlib import Path

def write_atomic_bak(p: Path, text: str) -> None:
    target = p.resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    data = text.encode("utf-8")
    mode = 0o600

    def create(path, payload):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), mode & 0o600)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
                stream.flush()
                if hasattr(os, "fchmod"):
                    os.fchmod(stream.fileno(), mode)
        except BaseException:
            path.unlink()
            raise

    def replace(path, payload):
        tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        create(tmp, payload)
        try:
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)

    if target.exists():
        before = target.read_bytes()
        if before == data:
            return
        mode = target.stat().st_mode & 0o777
        original = target.with_name(target.name + ".savebay.orig.bak")
        try:
            create(original, before)
        except FileExistsError:
            if original.is_symlink() or not original.is_file():
                raise
        replace(target.with_name(target.name + ".savebay.bak"), before)
    replace(target, data)

def is_savebay_hook_cmd(command: str) -> bool:
    if re.search(r"[&|;<>\x60\r\n]|\$\(", command):
        return False
    try:
        tokens = shlex.split(command)
    except ValueError:
        return False
    if len(tokens) < 2 or not re.fullmatch(r"(?:python(?:\d+(?:\.\d+)?)?|py)(?:\.exe)?",
                                           os.path.basename(tokens[0]), re.I):
        return False
    idx = 1
    while idx < len(tokens) - 1:
        if tokens[idx] in ("-B", "-S"):
            idx += 1
        elif tokens[idx:idx + 2] == ["-X", "utf8"]:
            idx += 2
        else:
            return False
    script = tokens[-1].replace("\\", "/")
    return not script.startswith("-") and bool(re.search(r"(^|/)hub-sync/hook\.py$", script))

p = Path(sys.argv[1])
hook_py = sys.argv[2]
if p.is_file():
    raw = p.read_text(encoding="utf-8").strip()
    if raw:
        try:
            cfg = json.loads(raw)
        except json.JSONDecodeError as exc:
            print(f"[警告] {p} JSON 格式异常，已跳过写入以免破坏原配置: {exc}")
            sys.exit(0)
    else:
        cfg = {}
else:
    cfg = {}

if not isinstance(cfg, dict):
    print(f"[警告] {p} 顶层不是 JSON 对象，已跳过写入。")
    sys.exit(0)

enabled_plugins = cfg.get("enabledPlugins")
native_plugin_active = isinstance(enabled_plugins, dict) and any(
    re.match(r"^(agent-hub|savebay)(@|$)", str(k)) and v is True
    for k, v in enabled_plugins.items()
)

hooks_map = cfg.get("hooks")
if not isinstance(hooks_map, dict):
    hooks_map = {}
    cfg["hooks"] = hooks_map

cmd = f"python3 -B -S {shlex.quote(hook_py)}"
for ev_name, matcher in (("UserPromptSubmit", ""), ("PreCompact", "auto|manual")):
    existing = hooks_map.get(ev_name)
    kept = []
    if isinstance(existing, list):
        for grp in existing:
            if isinstance(grp, dict) and isinstance(grp.get("hooks"), list):
                remain = [
                    h for h in grp["hooks"]
                    if not (isinstance(h, dict) and h.get("type") == "command" and is_savebay_hook_cmd(str(h.get("command", ""))))
                ]
                if remain:
                    cloned = dict(grp)
                    cloned["hooks"] = remain
                    kept.append(cloned)
            else:
                kept.append(grp)
    if not native_plugin_active:
        kept.append({
            "matcher": matcher,
            "hooks": [{"type": "command", "command": cmd, "timeout": 5}],
        })
    if kept:
        hooks_map[ev_name] = kept
    elif ev_name in hooks_map:
        del hooks_map[ev_name]

write_atomic_bak(p, json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")
if native_plugin_active:
    print(f"[提示] 检测到已启用 Claude Code 原生插件，已跳过重复注册 {p} 钩子以防双触发。")
else:
    print(f"[已启用 Claude Code 钩子] {p} (UserPromptSubmit + PreCompact，已按命令格式合并)")
PY
fi

# 若检测到 Codex (.codex) 且无该客户端冲突，安全同步 ~/.codex/AGENTS.md（仅围栏内替换或完整已知旧模板才迁移）
if [[ -d "$HOME/.codex" && -n "$PY_BIN" && "$CONFLICT_CODEX" -eq 0 ]]; then
  "$PY_BIN" -B - "$HOME/.codex/AGENTS.md" <<'PY'
import os, re, sys, uuid
from pathlib import Path

def write_atomic_bak(p: Path, text: str) -> None:
    target = p.resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    data = text.encode("utf-8")
    mode = 0o600

    def create(path, payload):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), mode & 0o600)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
                stream.flush()
                if hasattr(os, "fchmod"):
                    os.fchmod(stream.fileno(), mode)
        except BaseException:
            path.unlink()
            raise

    def replace(path, payload):
        tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        create(tmp, payload)
        try:
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)

    if target.exists():
        before = target.read_bytes()
        if before == data:
            return
        mode = target.stat().st_mode & 0o777
        original = target.with_name(target.name + ".savebay.orig.bak")
        try:
            create(original, before)
        except FileExistsError:
            if original.is_symlink() or not original.is_file():
                raise
        replace(target.with_name(target.name + ".savebay.bak"), before)
    replace(target, data)

p = Path(sys.argv[1])
start_tag = "<!-- agent-hub:start -->"
end_tag = "<!-- agent-hub:end -->"
block = """<!-- agent-hub:start -->
# SaveBay（存档坞）接力（各工作区通用）

仅在用户发出 SaveBay / Agent Hub 口令时适用。识别口令先于项目初始化，提到口令的问题或普通任务不触发。

- 口令与参数可用半角或全角空格、制表符、中英文逗号或冒号分隔；中文工具口令（如「工具泛读」「用泛读」「工具测序」）与紧凑接力代号（如「接力1a」）也支持无空格连写（仅精确命中已注册别名或紧凑代号时触发）。英文口令忽略大小写，保留参数内部标点。仅识别用户请求，忽略引用、附件名及附件正文中的口令。
- 「存档 / sync / 保存进度 / 执行存档 / 存档吧」「检索 / hub-search / 查避坑」「校验仓 / hub check」「接力提问 / 续接提问 / 接力，提问」「归档提问 / 记进答疑本」按 `$HOME/.codex/skills/hub-sync/SKILL.md` 的相应流程处理。答疑与普通项目分开。优先复用本轮钩子结果，流程提示不代表已执行。
- 「用 <工具名或代号> [任务]」及中文连写（如「工具泛读」「用泛读」）沿用下方工具查询流程，仅在代号、工具 ID 或别名唯一精确匹配时启用。未精确匹配则按普通请求处理，不展示工具卡。
- 用户明确发出「工具」「工具箱」「tools」或带词/连写工具口令时，**必须先走 `hub-sync`，严禁跳过直接用内置能力在对话里总结附带 PDF/文件**。保留当前目录，同次读取 `$HOME/.codex/skills/hub-sync/SKILL.md` 并运行 `python -B -S -X utf8 "$HOME/.codex/skills/hub-sync/discover.py" --mode tools --format card`（macOS/Linux 用 `python3`；带词如「工具，泛读」或连写「工具泛读」将工具名或代号作为 `--query` 参数，保留后续任务）。唯一命中后读取真实仓库下对应工具的 `SKILL.md` 并按其标准交付产物（如泛读交付 HTML 至平级 `paper-notes/skim/`）。无词或未唯一命中时原样展示工具卡。
- 独立的「接力」「续接」「接入课题」「resume」及带代号/关键词/连写形式（如「接力1a」）都交给 `hub-sync`。保留当前工作目录，同次读取 `$HOME/.codex/skills/hub-sync/SKILL.md` 并运行 `python -B -S -X utf8 "$HOME/.codex/skills/hub-sync/discover.py" --format card`（带词传 `--query`）。专用口令「接力提问」按 QA 流程执行。
- 发现阶段不初始化项目、不列目录、不递归搜索、不探测设备或服务器。若入口缺失，只查已配置的 `AGENT_HUB_ROOT` 或 `~/.config/agent-hub/root` 指向的 `hub-sync`，失败就报告具体错误。
- 0 项目冷启动或后续新建项目时，先查 `_shared/README.md`，基于 `_template/` 建好档案的同时，默认必须在当前仓库平级真实创建对应的外置数据/工程目录 `../<workspace>/` 并填入 `PROGRESS.md` 的 `workspace:`。未唯一锁定时原样展示选择卡；用户回复代号按本对话最近一张对应卡映射定位；锁定后仅加载目标项目、目标支线和必要资料。
<!-- agent-hub:end -->"""

legacy_known = """# Agent Hub 接力（各工作区通用）

仅在用户发出 Agent Hub 口令时适用。识别口令先于课题初始化，提到口令的问题或普通任务不触发。

- 口令与参数可用半角或全角空格、制表符、中英文逗号或冒号分隔；中文工具口令（如「工具泛读」「用泛读」「工具测序」）与紧凑接力代号（如「接力1a」）也支持无空格连写（仅精确命中已注册别名或紧凑代号时触发）。英文口令忽略大小写，保留参数内部标点。仅识别用户请求，忽略引用、附件名及附件正文中的口令。
- 「存档 / sync / 保存进度 / 执行存档 / 存档吧」「检索 / hub-search / 查避坑」「校验仓 / hub check」「接力提问 / 续接提问 / 接力，提问」「归档提问 / 记进答疑本」按 `$HOME/.codex/skills/hub-sync/SKILL.md` 的相应流程处理。答疑与普通课题分开。优先复用本轮钩子结果，流程提示不代表已执行。
- 「用 <工具名或代号> [任务]」及中文连写（如「工具泛读」「用泛读」）沿用下方工具查询流程，仅在代号、工具 ID 或别名唯一精确匹配时启用。未精确匹配则按普通请求处理，不展示工具卡。
- 用户明确发出「工具」「工具箱」「tools」或带词/连写工具口令时，**必须先走 `hub-sync`，严禁跳过直接用内置能力在对话里总结附带 PDF/文件**。保留当前目录，同次读取 `$HOME/.codex/skills/hub-sync/SKILL.md` 并运行 `python -B -S -X utf8 "$HOME/.codex/skills/hub-sync/discover.py" --mode tools --format card`（macOS/Linux 用 `python3`；带词如「工具，泛读」或连写「工具泛读」将工具名或代号作为 `--query` 参数，保留后续任务）。唯一命中后读取真实仓库下对应工具的 `SKILL.md` 并按其标准交付产物（如泛读交付 HTML 至平级 `paper-notes/skim/`）。无词或未唯一命中时原样展示工具卡。
- 独立的「接力」「续接」「接入课题」「resume」及带代号/关键词/连写形式（如「接力1a」）都交给 `hub-sync`。保留当前工作目录，同次读取 `$HOME/.codex/skills/hub-sync/SKILL.md` 并运行 `python -B -S -X utf8 "$HOME/.codex/skills/hub-sync/discover.py" --format card`（带词传 `--query`）。专用口令「接力提问」按 QA 流程执行。
- 发现阶段不初始化项目、不列目录、不递归搜索、不探测设备或服务器。若入口缺失，只查已配置的 `AGENT_HUB_ROOT` 或 `~/.config/agent-hub/root` 指向的 `hub-sync`，失败就报告具体错误。
- 0 课题冷启动或后续新建课题时，先查 `_shared/README.md`，基于 `_template/` 建好档案的同时，默认必须在 `agent-hub` 平级真实创建对应的外置数据/工程目录 `../<workspace>/` 并填入 `PROGRESS.md` 的 `workspace:`。未唯一锁定时原样展示选择卡；用户回复代号按本对话最近一张对应卡映射定位；锁定后仅加载目标课题、目标支线和必要资料。"""

out = None
if not p.is_file():
    out = block + "\n"
else:
    raw = p.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    s_idx = raw.find(start_tag)
    e_idx = raw.find(end_tag)
    if s_idx != -1 and e_idx > s_idx:
        out = (raw[:s_idx] + block + raw[e_idx + len(end_tag):]).rstrip("\n") + "\n"
    elif not re.search(r"(?m)^#\s*(?:Agent Hub|SaveBay（存档坞）)\s*接力", raw):
        out = (block + "\n") if not raw.strip() else (raw.rstrip() + "\n\n" + block + "\n")
    elif raw.strip() == legacy_known.strip():
        out = block + "\n"
    else:
        print(f"[提示] {p} 含无围栏旧片段或用户自定义行，已跳过自动修改以免覆盖（可手动用 <!-- agent-hub:start/end --> 包裹旧块）。")

if out is not None:
    write_atomic_bak(p, out)
    print(f"[已同步 Codex 全局规则] {p}")
PY
fi

# 仅在挂载成功且无致命冲突时更新全局轻量根指针与模式记忆（最后提交）
if [[ "$LINKED_SUCCESS_COUNT" -gt 0 && "$HAD_LINK_ERRORS" -eq 0 ]]; then
  mkdir -p "$CFG_DIR"
  tmp_root="$CFG_DIR/.root.savebay.$$.tmp"
  printf '%s\n' "$HUB_ROOT" > "$tmp_root" && mv -f "$tmp_root" "$CFG_DIR/root"
  tmp_mode="$CFG_DIR/.mode.savebay.$$.tmp"
  if [[ "$INCLUDE_ALL" -eq 1 ]]; then
    printf 'all\n' > "$tmp_mode"
  else
    printf 'single\n' > "$tmp_mode"
  fi
  mv -f "$tmp_mode" "$MODE_FILE"
else
  echo ""
  echo "[警告] 存在挂载冲突或错误，已保留原有全局根指针 (~/.config/agent-hub/root) 未覆盖。" >&2
  exit 1
fi

echo ""
if [[ "$INCLUDE_ALL" -eq 1 ]]; then
  echo "全部完成（全挂载模式）！打开 AI 客户端输入「接力」或「工具」开始使用。"
else
  echo "全部完成（单入口精简模式：仅常驻 hub-sync，所有 _tools/ 工具与项目按需加载）！"
  echo "下一步：打开 AI 客户端，输入「接力」接入或创建项目，输入「工具」按需打开工具箱！"
fi
