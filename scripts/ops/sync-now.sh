#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JFFL_ROOT="${JFFL_ROOT:-$(cd "$SCRIPT_DIR/../.." && pwd)}"
JFFL_USER="${JFFL_USER:-jffl}"
JFFL_PYTHON="${JFFL_PYTHON:-$JFFL_ROOT/.venv/bin/python}"

run_inner() {
  local root="$1"
  local py="$2"
  shift 2

  local live_root="$root/.live-release"
  local prod_db="$root/data/prod.db"
  local dev_db="$root/data/dev.db"
  local lock_file="$root/logs/sync.lock"

  mkdir -p "$root/logs" "$root/data"
  exec 9>"$lock_file"
  if ! flock -n 9; then
    echo "[ABORT] 已有另一个同步任务在运行 ($lock_file)" >&2
    exit 1
  fi

  cd "$live_root"
  export PYTHONPATH="$live_root"
  export JFFL_STREAM_PROGRESS=1

  echo "==> [1/5] 体检 ESPN 凭据（elite，脱敏只读）"
  "$py" -m src.cli fetch --root "$live_root" --league elite --check-credentials

  echo "==> [2/5] 执行全盟限速同步（盟间随机抖动 + 401/403/429 熔断 + 刷新 leagues.json）"
  local sync_out
  sync_out="$(mktemp)"
  trap 'rm -f "$sync_out"' RETURN
  "$py" -m src.cli sync --root "$live_root" --all-leagues --allow-delayed --ignore-window --write-status "$@" | tee "$sync_out"

  local sync_changed
  sync_changed="$("$py" -c '
import json, sys
from pathlib import Path
lines = Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace").splitlines()
for line in reversed(lines):
    if line.startswith("SYNC_RESULT "):
        try:
            data = json.loads(line[len("SYNC_RESULT "):].strip())
            print("true" if data.get("changed") else "false")
            raise SystemExit(0)
        except Exception:
            break
print("true")
' "$sync_out")"

  if [ "$sync_changed" = "true" ]; then
    echo "==> [3/5] 构建前端静态产物"
    npm run build:web
  else
    echo "==> [3/5] 本轮无数据变更，跳过前端构建"
  fi

  echo "==> [4/5] 写入 prod.db 并镜像至 dev.db"
  if [ "$sync_changed" = "true" ] || [ ! -f "$prod_db" ]; then
    "$py" -m src.cli db ingest --root "$live_root" --db "$prod_db"
  else
    echo "    [SKIP] prod.db 已存在且本轮无变更，跳过入库"
  fi
  if [ "$sync_changed" = "true" ] || [ ! -f "$dev_db" ]; then
    "$py" -m src.cli db ingest --root "$live_root" --db "$dev_db"
  else
    echo "    [SKIP] dev.db 已存在且本轮无变更，跳过入库"
  fi

  echo "==> [5/5] 同步后状态摘要"
  ls -lh "$live_root/_pbp_cache/" 2>/dev/null || true
  echo "--- prod.db status ---"
  "$py" -m src.cli db status --db "$prod_db"
  echo "--- dev.db status ---"
  "$py" -m src.cli db status --db "$dev_db"
  echo "[OK] 全量同步、prod.db 写入与 dev.db 镜像已完成！"
}

if [ "$(id -u)" -eq 0 ]; then
  sudo -u "$JFFL_USER" -H env \
    JFFL_ROOT="$JFFL_ROOT" \
    JFFL_PYTHON="$JFFL_PYTHON" \
    bash -euo pipefail -c "$(declare -f run_inner); run_inner \"\$JFFL_ROOT\" \"\$JFFL_PYTHON\" \"\$@\"" -- "$@"
elif [ "$(id -un)" = "$JFFL_USER" ]; then
  run_inner "$JFFL_ROOT" "$JFFL_PYTHON" "$@"
else
  echo "请使用 sudo bash $0 执行" >&2
  exit 1
fi
