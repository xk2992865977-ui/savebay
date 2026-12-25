#!/usr/bin/env bash
set -euo pipefail

HUB_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$HUB_DIR"

echo "============================================================"
echo "  SaveBay（存档坞）一键启动台"
echo "============================================================"

PY_BIN=""
for cand in python3 python; do
  if command -v "$cand" >/dev/null 2>&1; then
    if "$cand" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 8) else 1)" >/dev/null 2>&1; then
      PY_BIN="$cand"
      break
    fi
  fi
done

if [ -z "$PY_BIN" ]; then
  echo ""
  echo "[未检测到 Python 3.8+] 请先安装 Python 3（macOS 可执行 brew install python 或从 python.org 下载），再双击 SaveBay.command。"
  exit 1
fi

ROOT_PTR="${HOME}/.config/agent-hub/root"
NEED_LINK=0
if [ ! -f "$ROOT_PTR" ]; then
  NEED_LINK=1
fi
for arg in "$@"; do
  if [ "$arg" = "--relink" ]; then
    NEED_LINK=1
  fi
done

if [ "$NEED_LINK" -eq 1 ]; then
  echo "[首次启动] 正在自动连接本机 AI 软件（Antigravity / Claude Code / Codex）..."
  bash "${HUB_DIR}/link_skills.sh" || echo "[提示] 客户端自动连接遇到提示，仍将为你打开 SaveBay 工作台。"
fi

echo "[启动中] 正在打开 SaveBay 本地动作工作台..."
"$PY_BIN" -B -X utf8 "${HUB_DIR}/hub-sync/console.py" --launch --root "$HUB_DIR"
