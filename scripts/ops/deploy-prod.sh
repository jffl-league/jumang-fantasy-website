#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JFFL_ROOT="${JFFL_ROOT:-$(cd "$SCRIPT_DIR/../.." && pwd)}"
JFFL_USER="${JFFL_USER:-jffl}"
JFFL_PYTHON="${JFFL_PYTHON:-$JFFL_ROOT/.venv/bin/python}"

run_as_service_user() {
  if [ "$(id -u)" -eq 0 ]; then
    sudo -u "$JFFL_USER" -H "$@"
  elif [ "$(id -un)" = "$JFFL_USER" ]; then
    "$@"
  else
    echo "请使用 sudo bash $0 执行" >&2
    exit 1
  fi
}

cd "$JFFL_ROOT"
run_as_service_user env PYTHONPATH="$JFFL_ROOT" JFFL_STREAM_PROGRESS=1 JFFL_ACTIVE_JOB_FILE="$JFFL_ROOT/data/active-job.json" "$JFFL_PYTHON" -m src.cli release --root "$JFFL_ROOT" --target prod "$@"
