#!/usr/bin/env bash
# SaveBay（存档坞）macOS / Linux 一键启用向导（macOS 访达可直接双击运行）
set -euo pipefail

NON_INTERACTIVE=0
WITH_DEMO=0
NO_OPEN_DASHBOARD=0
LINK_MODE_FLAG=""

for arg in "$@"; do
  case "$arg" in
    --non-interactive) NON_INTERACTIVE=1 ;;
    --with-demo) WITH_DEMO=1 ;;
    --no-open-dashboard) NO_OPEN_DASHBOARD=1 ;;
    --include-all) LINK_MODE_FLAG="--include-all" ;;
    --single-entry) LINK_MODE_FLAG="--single-entry" ;;
    -h|--help)
      echo "用法: ./install_savebay.command [--non-interactive] [--with-demo] [--no-open-dashboard] [--include-all|--single-entry]"
      exit 0
      ;;
  esac
done

HUB_ROOT="$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "============================================================"
echo "  SaveBay（存档坞）· 一键启用向导（纯本地，无需配置数据库）"
echo "============================================================"

# 自动补齐脚本可执行权限，省去手动 chmod +x 步骤
for f in check_env.sh link_skills.sh update_hub.sh open_dashboard.command; do
  if [[ -f "$HUB_ROOT/$f" ]]; then
    chmod +x "$HUB_ROOT/$f" 2>/dev/null || true
  fi
done

echo ""
echo "[第 1/4 步] 检查 Python 环境..."
PY_BIN=""
for c in python3 python; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -B -c "import sys" >/dev/null 2>&1; then
    PY_BIN="$(command -v "$c")"
    break
  fi
done

if [[ -z "$PY_BIN" ]]; then
  echo "[缺少 Python] 本机尚未检测到可用的 Python 3.8+。" >&2
  echo "  macOS 推荐安装：brew install python3（或前往 https://www.python.org/downloads/ 下载安装包）" >&2
  echo "  装好后重新双击本文件即可。" >&2
  exit 1
fi
echo "  [通过] 已检测到 Python：$PY_BIN"

echo ""
echo "[第 2/4 步] 检测电脑环境与核心引擎..."
if [[ -f "$HUB_ROOT/check_env.sh" ]]; then
  "$HUB_ROOT/check_env.sh" --keep
else
  "$PY_BIN" -B -X utf8 "$HUB_ROOT/hub-sync/discover.py" --root "$HUB_ROOT" --format json >/dev/null
  echo "  [通过] 核心接力引擎运行正常"
fi

echo ""
echo "[第 3/4 步] 自动联接已安装的 AI 软件..."
if [[ -n "$LINK_MODE_FLAG" ]]; then
  "$HUB_ROOT/link_skills.sh" "$LINK_MODE_FLAG"
else
  "$HUB_ROOT/link_skills.sh"
fi

echo ""
echo "[第 4/4 步] 准备新手体验与本地可视化看板..."
if [[ "$WITH_DEMO" -eq 0 && "$NON_INTERACTIVE" -eq 0 && ! -d "$HUB_ROOT/demo-kinase-study" ]]; then
  printf "是否加载「1 分钟体验示例课题」（含演示质粒与双支线，试完说「清理演示」一键删净）？[Y/n] "
  read -r ANS_DEMO || ANS_DEMO=""
  case "$ANS_DEMO" in
    ""|y|Y|yes|YES) WITH_DEMO=1 ;;
  esac
fi

if [[ "$WITH_DEMO" -eq 1 && -f "$HUB_ROOT/hub-sync/demo.py" ]]; then
  "$PY_BIN" -B -X utf8 "$HUB_ROOT/hub-sync/demo.py" --root "$HUB_ROOT" --install
fi

if [[ -f "$HUB_ROOT/hub-sync/dashboard.py" ]]; then
  if [[ "$NON_INTERACTIVE" -eq 1 || "$NO_OPEN_DASHBOARD" -eq 1 ]]; then
    "$PY_BIN" -B -X utf8 "$HUB_ROOT/hub-sync/dashboard.py" --root "$HUB_ROOT" --no-open
  else
    "$PY_BIN" -B -X utf8 "$HUB_ROOT/hub-sync/dashboard.py" --root "$HUB_ROOT" --open
  fi
fi

echo ""
echo "============================================================"
echo "  ✅ SaveBay（存档坞）已准备就绪！"
echo "============================================================"
echo "现在打开你常用的 AI 软件（Claude Code / Codex / Antigravity），直接试试这 3 句话："
echo "  1. 输入「接力」    —— 选项目/支线，1 秒恢复上次进度（换 AI 也不失忆）"
echo "  2. 输入「工具」    —— 打开按需工具箱（或直接说「工具泛读」「用 测序」）"
echo "  3. 输入「存档」    —— 干完一个阶段保存进度；随时双击 open_dashboard.command 看可视化看板"
