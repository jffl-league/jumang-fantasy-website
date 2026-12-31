#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JFFL_ROOT="${JFFL_ROOT:-$(cd "$SCRIPT_DIR/../.." && pwd)}"
JFFL_USER="${JFFL_USER:-jffl}"
JFFL_PYTHON="${JFFL_PYTHON:-$JFFL_ROOT/.venv/bin/python}"
JFFL_BASE_LIST_ROOT="${JFFL_BASE_LIST_ROOT:-/var/lib/jffl/base-list}"
JFFL_BASE_LIST_DIR="${JFFL_BASE_LIST_DIR:-$JFFL_BASE_LIST_ROOT/prod}"
export JFFL_BASE_LIST_ROOT JFFL_BASE_LIST_DIR

run_with_heartbeat() {
  local label="$1"
  shift
  local interval="${JFFL_HEARTBEAT_SEC:-15}"
  local start_ts
  start_ts="$(date +%s)"
  local hb_pid=""

  (
    while true; do
      sleep "$interval"
      local now_ts
      now_ts="$(date +%s)"
      local extra=""
      if [ -n "${JFFL_ACTIVE_JOB_FILE:-}" ] && [ -f "$JFFL_ACTIVE_JOB_FILE" ] && [ -x "${JFFL_PYTHON:-}" ]; then
        extra="$("$JFFL_PYTHON" -m src.common.job_status --file "$JFFL_ACTIVE_JOB_FILE" 2>/dev/null | head -c 140 || true)"
      fi
      if [ -n "$extra" ]; then
        echo "[ALIVE $(date +%H:%M:%S)] ${label} 仍在运行中...（已耗时 $((now_ts - start_ts))s）| ${extra}" >&2
      else
        echo "[ALIVE $(date +%H:%M:%S)] ${label} 仍在运行中...（已耗时 $((now_ts - start_ts))s）" >&2
      fi
    done
  ) 9>&- &
  hb_pid=$!

  local rc=0
  "$@" || rc=$?

  kill "$hb_pid" 2>/dev/null || true
  wait "$hb_pid" 2>/dev/null || true
  return "$rc"
}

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
  export JFFL_ACTIVE_JOB_FILE="$root/data/active-job.json"
  local sync_out
  sync_out="$(mktemp)"
  cleanup_inner() {
    rm -f "$sync_out"
    "$py" -c 'import os, pathlib; from src.common.job_status import clear_active_job; clear_active_job(pathlib.Path(os.environ["JFFL_ACTIVE_JOB_FILE"]), last_status="finished")' 2>/dev/null || true
  }
  trap cleanup_inner RETURN

  echo "==> [1/4] 执行全盟核心限速同步（每完一盟立即入库 prod.db/dev.db；盟间错峰 + 硬超时重试 + 401/403/429 熔断）"
  local sync_rc=0
  "$py" -m src.cli sync --root "$live_root" --all-leagues --allow-delayed --ignore-window --write-status --skip-long \
    --ingest-db "$prod_db" --ingest-db "$dev_db" "$@" | tee "$sync_out" || sync_rc=$?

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

  echo "==> [2/4] 数据库最终一致性校验与调度器状态刷新（已完赛联盟在 [1/4] 已即时入库）"
  if [ "$sync_rc" -eq 0 ] && [ "$sync_changed" = "true" ] || [ ! -f "$prod_db" ]; then
    run_with_heartbeat "[db] prod.db 入库校验" "$py" -m src.cli db ingest --root "$live_root" --db "$prod_db"
  else
    echo "    [SKIP] prod.db 已存在且逐盟同步已完成（sync_rc=${sync_rc}, changed=${sync_changed}），跳过全量重复入库"
  fi
  if [ "$sync_rc" -eq 0 ] && [ "$sync_changed" = "true" ] || [ ! -f "$dev_db" ]; then
    run_with_heartbeat "[db] dev.db 入库校验" "$py" -m src.cli db ingest --root "$live_root" --db "$dev_db"
  else
    echo "    [SKIP] dev.db 已存在且逐盟同步已完成（sync_rc=${sync_rc}, changed=${sync_changed}），跳过全量重复入库"
  fi

  "$py" -c '
import json, sys
from pathlib import Path
from src.server.scheduler import record_external_sync_result

sync_log = Path(sys.argv[1])
state_file = Path(sys.argv[2])
parsed = {}
for line in reversed(sync_log.read_text(encoding="utf-8", errors="replace").splitlines()):
    if line.startswith("SYNC_RESULT "):
        try:
            data = json.loads(line[len("SYNC_RESULT "):].strip())
            if isinstance(data, dict):
                parsed = data
                break
        except Exception:
            break
status = str(parsed.get("status") or "SYNCED")
exit_code = int(parsed.get("exitCode") or 0)
record_external_sync_result(state_file, status=status, exit_code=exit_code)
print(f"    [STATE] 已刷新调度器状态: status={status} ({state_file})")
' "$sync_out" "$root/data/sync-scheduler-state.json"

  local want_long="true"
  local user_arg
  for user_arg in "$@"; do
    case "$user_arg" in
      --skip-long|--dry-run)
        want_long="false"
        ;;
    esac
  done
  if [ "$sync_rc" -eq 0 ] && [ "$sync_changed" = "true" ] && [ "$want_long" = "true" ]; then
    echo "==> [3/4] 后置渲染多盟周报长图（运行时直出，无需 build:web）"
    run_with_heartbeat "[long] 周报长图渲染" "$py" -m src.sync_long --root "$live_root"
  else
    echo "==> [3/4] 跳过周报长图渲染（无变更、主同步非零退出或指定 --skip-long/--dry-run）"
  fi

  echo "==> [3.5/4] 刷新球员数据中心基础名单（独立运行目录，失败不影响主同步）"
  if ! run_with_heartbeat "[players] 刷新球员基础名单" "$py" -m src.players.publish --root "$live_root" --env-name prod; then
    echo "[WARN] 基础名单发布步骤异常，已忽略，不影响主同步结果" >&2
  fi

  echo "==> [4/4] 同步后状态摘要"
  ls -lh "$live_root/_pbp_cache/" 2>/dev/null || true
  echo "--- prod.db status ---"
  "$py" -m src.cli db status --db "$prod_db"
  echo "--- dev.db status ---"
  "$py" -m src.cli db status --db "$dev_db"
  echo "--- 近 1h 网络路由摘要 ---"
  "$py" -m src.cli logs --root "$live_root" --network --hours 1 || true
  if [ "$sync_rc" -ne 0 ]; then
    echo "[WARN] 主同步存在失败（exitCode=${sync_rc}），已完成的联盟均已入库并保留。" >&2
    return "$sync_rc"
  fi
  echo "[OK] 全量同步、prod.db 写入与 dev.db 镜像已完成！"
}

if [ "$(id -u)" -eq 0 ]; then
  sudo -u "$JFFL_USER" -H env \
    JFFL_ROOT="$JFFL_ROOT" \
    JFFL_PYTHON="$JFFL_PYTHON" \
    JFFL_BASE_LIST_ROOT="$JFFL_BASE_LIST_ROOT" \
    JFFL_BASE_LIST_DIR="$JFFL_BASE_LIST_DIR" \
    bash -euo pipefail -c "$(declare -f run_with_heartbeat); $(declare -f run_inner); run_inner \"\$JFFL_ROOT\" \"\$JFFL_PYTHON\" \"\$@\"" -- "$@"
elif [ "$(id -un)" = "$JFFL_USER" ]; then
  run_inner "$JFFL_ROOT" "$JFFL_PYTHON" "$@"
else
  echo "请使用 sudo bash $0 执行" >&2
  exit 1
fi
