#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JFFL_ROOT="${JFFL_ROOT:-$(cd "$SCRIPT_DIR/../.." && pwd)}"
JFFL_USER="${JFFL_USER:-jffl}"
JFFL_PYTHON="${JFFL_PYTHON:-$JFFL_ROOT/.venv/bin/python}"
PAUSE_FILE="${JFFL_SYNC_PAUSE_FILE:-/etc/jffl/sync.paused}"
LIVE_ROOT="$JFFL_ROOT/.live-release"

echo "=== Git 版本 ==="
if [ -d "$JFFL_ROOT/.git" ]; then
  echo -n "dev  ($JFFL_ROOT): "
  git -C "$JFFL_ROOT" log -1 --oneline 2>/dev/null || echo "无法读取"
fi
if [ -e "$LIVE_ROOT/.git" ]; then
  echo -n "prod ($LIVE_ROOT): "
  git -C "$LIVE_ROOT" log -1 --oneline 2>/dev/null || echo "无法读取"
fi

echo ""
echo "=== 自动同步熔断开关 ==="
if [ -e "$PAUSE_FILE" ]; then
  echo "已人工暂停 ($PAUSE_FILE 存在)"
else
  echo "自动同步开启 ($PAUSE_FILE 不存在)"
fi

echo ""
echo "=== 健康检查 ==="
echo "--- prod (127.0.0.1:8765) ---"
curl -fsS -m 5 http://127.0.0.1:8765/api/health | python3 -m json.tool 2>/dev/null || echo "不可达"
echo "--- dev (127.0.0.1:8766) ---"
curl -fsS -m 5 http://127.0.0.1:8766/api/health | python3 -m json.tool 2>/dev/null || echo "不可达"

echo ""
echo "=== 数据库状态 ==="
export PYTHONPATH="$JFFL_ROOT"
print_db_status() {
  local label="$1"
  local db_file="$2"
  if [ ! -f "$db_file" ]; then
    return
  fi
  echo "--- $label ---"
  if [ "$(id -u)" -eq 0 ]; then
    sudo -u "$JFFL_USER" -H env PYTHONPATH="$JFFL_ROOT" "$JFFL_PYTHON" -m src.cli db status --db "$db_file" || true
  elif [ -w "$db_file" ]; then
    "$JFFL_PYTHON" -m src.cli db status --db "$db_file" || true
  else
    echo "（需 sudo 运行以直连 SQLite，或看上方 /api/health 中的 db 字段）"
  fi
}
if [ -x "$JFFL_PYTHON" ]; then
  print_db_status "prod.db" "$JFFL_ROOT/data/prod.db"
  print_db_status "dev.db" "$JFFL_ROOT/data/dev.db"
fi

echo ""
echo "=== PBP 缓存与最近同步日志 ==="
ls -lh "$LIVE_ROOT/_pbp_cache/" 2>/dev/null || echo "暂无 _pbp_cache"
if [ -f "$LIVE_ROOT/logs/sync-history.jsonl" ]; then
  echo "--- sync-history.jsonl (last 3) ---"
  tail -n 3 "$LIVE_ROOT/logs/sync-history.jsonl" || true
fi

echo ""
echo "=== 自动调度状态与日志 ==="
if [ -f "$JFFL_ROOT/data/sync-scheduler-state.json" ]; then
  echo "--- sync-scheduler-state.json ---"
  python3 -m json.tool "$JFFL_ROOT/data/sync-scheduler-state.json" 2>/dev/null || cat "$JFFL_ROOT/data/sync-scheduler-state.json"
fi
if [ -f "$JFFL_ROOT/logs/auto-sync.log" ]; then
  echo "--- auto-sync.log (last 15) ---"
  tail -n 15 "$JFFL_ROOT/logs/auto-sync.log" || true
else
  echo "暂无 auto-sync.log（prod 启用自动调度后自动生成）"
fi

if [ "$(id -u)" -eq 0 ]; then
  echo ""
  echo "=== PM2 进程状态 ==="
  sudo -u "$JFFL_USER" -H pm2 list || true
fi
