#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JFFL_ROOT="${JFFL_ROOT:-$(cd "$SCRIPT_DIR/../.." && pwd)}"
JFFL_USER="${JFFL_USER:-jffl}"
JFFL_PYTHON="${JFFL_PYTHON:-$JFFL_ROOT/.venv/bin/python}"
PAUSE_FILE="${JFFL_SYNC_PAUSE_FILE:-/etc/jffl/sync.paused}"
LIVE_ROOT="$JFFL_ROOT/.live-release"
ACTIVE_JOB_FILE="${JFFL_ACTIVE_JOB_FILE:-$JFFL_ROOT/data/active-job.json}"

WATCH_MODE="false"
WATCH_INTERVAL="3"
OPT_TZ=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --watch)
      WATCH_MODE="true"
      shift
      if [ "$#" -gt 0 ] && [[ "$1" =~ ^[0-9]+(\.[0-9]+)?$ ]]; then
        WATCH_INTERVAL="$1"
        shift
      fi
      ;;
    --tz)
      if [ "$#" -gt 1 ]; then
        OPT_TZ="$2"
        shift 2
      else
        shift
      fi
      ;;
    --tz=*)
      OPT_TZ="${1#--tz=}"
      shift
      ;;
    *)
      shift
      ;;
  esac
done

if [ -n "$OPT_TZ" ]; then
  export TZ="$OPT_TZ"
fi

DISPLAY_TZ_LABEL=""
if [ -x "$JFFL_PYTHON" ]; then
  DISPLAY_TZ_LABEL="$(PYTHONPATH="$JFFL_ROOT" "$JFFL_PYTHON" -c 'from src.common.time_fmt import resolve_display_tz; print(resolve_display_tz()[2])' 2>/dev/null || true)"
fi
if [ -z "$DISPLAY_TZ_LABEL" ]; then
  DISPLAY_TZ_LABEL="$(date '+%Z' 2>/dev/null || echo 'local')"
fi

print_running_jobs() {
  echo "=== 正在运行的后台任务 ==="
  if [ -f "$ACTIVE_JOB_FILE" ] && [ -x "$JFFL_PYTHON" ]; then
    PYTHONPATH="$JFFL_ROOT" "$JFFL_PYTHON" -m src.common.job_status --file "$ACTIVE_JOB_FILE" 2>/dev/null || echo "无法解析 active-job.json"
  else
    echo "暂无 active-job.json（任务启动后自动生成）"
  fi
  local procs
  procs="$(ps -eo pid,etime,args 2>/dev/null | grep -E 'src\.cli (sync|pbp|atlas|fetch|release)' | grep -v grep || true)"
  if [ -n "$procs" ]; then
    echo "--- 相关运行进程 ---"
    echo "$procs"
  fi
}

print_tunnel_and_routes() {
  echo "=== 隧道与近 24h 网络路由摘要 ==="
  if command -v ss >/dev/null 2>&1; then
    local listen_cnt est_cnt
    listen_cnt="$(ss -tln 2>/dev/null | grep -c ':18080 ' || true)"
    est_cnt="$(ss -tan 2>/dev/null | grep -E 'ESTAB.*:18080|:18080.*ESTAB' | wc -l | tr -d ' ' || true)"
    echo "隧道端口 127.0.0.1:18080 | 监听: ${listen_cnt:-0} | 活跃连接: ${est_cnt:-0}"
    local ssh_stat
    ssh_stat="$(ss -tin 'sport = :22' 2>/dev/null | grep -E 'rtt:' | head -n 2 || true)"
    if [ -n "$ssh_stat" ]; then
      echo "--- 外层 SSH 连接摘要 ---"
      echo "$ssh_stat" | sed 's/^[[:space:]]*/  /' | cut -c1-140
    fi
  fi
  if [ -x "$JFFL_PYTHON" ]; then
    PYTHONPATH="$JFFL_ROOT" "$JFFL_PYTHON" -m src.cli logs --root "$LIVE_ROOT" --network --hours 24 2>/dev/null || echo "暂无网络路由统计"
  fi
}

print_full_status() {
  echo "=== 显示时区 ==="
  echo "$DISPLAY_TZ_LABEL（可用 --tz <IANA> 或 TZ=... 临时覆盖）"
  echo ""
  echo "=== Git 版本 ==="
  if [ -d "$JFFL_ROOT/.git" ]; then
    echo -n "dev  ($JFFL_ROOT): "
    git -c safe.directory="$JFFL_ROOT" -C "$JFFL_ROOT" log -1 --oneline 2>/dev/null || echo "无法读取"
  fi
  if [ -e "$LIVE_ROOT/.git" ]; then
    echo -n "prod ($LIVE_ROOT): "
    git -c safe.directory="$LIVE_ROOT" -C "$LIVE_ROOT" log -1 --oneline 2>/dev/null || echo "无法读取"
  fi

  echo ""
  echo "=== 自动同步熔断开关 ==="
  if [ -e "$PAUSE_FILE" ]; then
    echo "已人工暂停 ($PAUSE_FILE 存在)"
  else
    echo "自动同步开启 ($PAUSE_FILE 不存在)"
  fi

  echo ""
  print_running_jobs

  echo ""
  print_tunnel_and_routes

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
    if [ -x "$JFFL_PYTHON" ]; then
      PYTHONPATH="$JFFL_ROOT" "$JFFL_PYTHON" -m src.cli logs --root "$LIVE_ROOT" --limit 3 2>/dev/null || tail -n 3 "$LIVE_ROOT/logs/sync-history.jsonl" || true
    else
      tail -n 3 "$LIVE_ROOT/logs/sync-history.jsonl" || true
    fi
  fi

  echo ""
  echo "=== 自动调度状态与日志 ==="
  if [ -f "$JFFL_ROOT/data/sync-scheduler-state.json" ]; then
    echo "--- sync-scheduler-state.json ---"
    if [ -x "$JFFL_PYTHON" ]; then
      PYTHONPATH="$JFFL_ROOT" "$JFFL_PYTHON" -c '
import json, sys
from pathlib import Path
from src.common.time_fmt import format_local_timestamp, resolve_display_tz
tz, label, _ = resolve_display_tz()
doc = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
for k in ("nextCheckAtUtc", "lastRunAtUtc", "cooldownUntilUtc"):
    if doc.get(k):
        print(f"  {k}: {format_local_timestamp(doc[k], tz=tz, include_seconds=True, include_tz=True)}")
' "$JFFL_ROOT/data/sync-scheduler-state.json" 2>/dev/null || true
    fi
    python3 -m json.tool "$JFFL_ROOT/data/sync-scheduler-state.json" 2>/dev/null || cat "$JFFL_ROOT/data/sync-scheduler-state.json"
  fi
  if [ -f "$JFFL_ROOT/logs/auto-sync.log" ]; then
    echo "--- auto-sync.log (last 15) ---"
    if [ -x "$JFFL_PYTHON" ]; then
      PYTHONPATH="$JFFL_ROOT" "$JFFL_PYTHON" -m src.cli logs --auto-sync --file "$JFFL_ROOT/logs/auto-sync.log" --limit 15 2>/dev/null || tail -n 15 "$JFFL_ROOT/logs/auto-sync.log" || true
    else
      tail -n 15 "$JFFL_ROOT/logs/auto-sync.log" || true
    fi
  else
    echo "暂无 auto-sync.log（prod 启用自动调度后自动生成）"
  fi

  if [ "$(id -u)" -eq 0 ]; then
    echo ""
    echo "=== PM2 进程状态 ==="
    sudo -u "$JFFL_USER" -H pm2 list || true
  fi
}

if [ "$WATCH_MODE" = "true" ]; then
  trap 'exit 0' INT TERM
  while true; do
    clear 2>/dev/null || printf '\033[2J\033[H'
    echo "[WATCH $(date '+%Y/%m/%d %H:%M:%S %Z') | $DISPLAY_TZ_LABEL] 每 ${WATCH_INTERVAL}s 刷新（Ctrl+C 退出）"
    echo ""
    print_running_jobs
    echo ""
    print_tunnel_and_routes
    echo ""
    echo "=== auto-sync.log (last 10) ==="
    if [ -f "$JFFL_ROOT/logs/auto-sync.log" ] && [ -x "$JFFL_PYTHON" ]; then
      PYTHONPATH="$JFFL_ROOT" "$JFFL_PYTHON" -m src.cli logs --auto-sync --file "$JFFL_ROOT/logs/auto-sync.log" --limit 10 2>/dev/null || tail -n 10 "$JFFL_ROOT/logs/auto-sync.log" || true
    elif [ -f "$JFFL_ROOT/logs/auto-sync.log" ]; then
      tail -n 10 "$JFFL_ROOT/logs/auto-sync.log" || true
    else
      echo "暂无 auto-sync.log"
    fi
    sleep "$WATCH_INTERVAL"
  done
else
  print_full_status
fi
