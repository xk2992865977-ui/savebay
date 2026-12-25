#!/usr/bin/env bash
set -euo pipefail
HUB_ROOT="$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

PY_BIN=""
for c in python3 python; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -B -c "import sys" >/dev/null 2>&1; then
    PY_BIN="$(command -v "$c")"
    break
  fi
done

if [[ -z "$PY_BIN" ]]; then
  echo "[提示] 未检测到可用的 Python 3，请先安装 Python 3.8+ 后重试。" >&2
  exit 1
fi

if [[ "$#" -gt 0 ]]; then
  "$PY_BIN" -B -X utf8 "$HUB_ROOT/hub-sync/dashboard.py" "$@"
else
  "$PY_BIN" -B -X utf8 "$HUB_ROOT/hub-sync/dashboard.py" --open
fi
