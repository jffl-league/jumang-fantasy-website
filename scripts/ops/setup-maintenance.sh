#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
JFFL_ROOT="${JFFL_ROOT:-$(cd "$SCRIPT_DIR/../.." && pwd)}"
JFFL_USER="${JFFL_USER:-jffl}"
JFFL_GROUP="${JFFL_GROUP:-$JFFL_USER}"
JFFL_PYTHON="${JFFL_PYTHON:-$JFFL_ROOT/.venv/bin/python}"
JFFL_KEEP_BACKUPS="${JFFL_KEEP_BACKUPS:-10}"
JFFL_BACKUP_MAX_AGE_DAYS="${JFFL_BACKUP_MAX_AGE_DAYS:-7}"
JFFL_TMP_AGE_HOURS="${JFFL_TMP_AGE_HOURS:-24}"
JFFL_CLEANUP_CRON="${JFFL_CLEANUP_CRON:-15 4 * * *}"

DRY_RUN=0
for arg in "$@"; do
  case "$arg" in
    --dry-run)
      DRY_RUN=1
      ;;
    -h | --help)
      echo "用法: sudo bash $0 [--dry-run]"
      echo "安装 /etc/logrotate.d/jffl 与 /etc/cron.d/jffl-cleanup（零常驻内存维护任务）"
      exit 0
      ;;
    *)
      echo "未知参数: $arg" >&2
      exit 2
      ;;
  esac
done

LOGROTATE_FILE="/etc/logrotate.d/jffl"
CRON_FILE="/etc/cron.d/jffl-cleanup"

render_logrotate() {
  cat <<EOF
$JFFL_ROOT/logs/pm2-*.log $JFFL_ROOT/logs/cleanup.log {
    daily
    maxsize 10M
    rotate 7
    missingok
    notifempty
    compress
    delaycompress
    copytruncate
    su $JFFL_USER $JFFL_GROUP
}
EOF
}

render_cron() {
  cat <<EOF
SHELL=/bin/bash
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

# 每日低谷期清理过期备份目录（_backup_sync/_backup_pbp）与 /tmp/jffl-* 临时文件
$JFFL_CLEANUP_CRON $JFFL_USER cd $JFFL_ROOT && PYTHONPATH=$JFFL_ROOT $JFFL_PYTHON -m src.cli cleanup --root $JFFL_ROOT --keep-backups $JFFL_KEEP_BACKUPS --max-age-days $JFFL_BACKUP_MAX_AGE_DAYS --clean-tmp --tmp-age-hours $JFFL_TMP_AGE_HOURS >> $JFFL_ROOT/logs/cleanup.log 2>&1
EOF
}

if [ "$DRY_RUN" -eq 1 ]; then
  echo "=== [DRY-RUN] $LOGROTATE_FILE ==="
  render_logrotate
  echo ""
  echo "=== [DRY-RUN] $CRON_FILE ==="
  render_cron
  if [ -x "$JFFL_PYTHON" ]; then
    echo ""
    echo "=== [DRY-RUN] cleanup preview ==="
    PYTHONPATH="$JFFL_ROOT" "$JFFL_PYTHON" -m src.cli cleanup \
      --root "$JFFL_ROOT" \
      --keep-backups "$JFFL_KEEP_BACKUPS" \
      --max-age-days "$JFFL_BACKUP_MAX_AGE_DAYS" \
      --clean-tmp \
      --tmp-age-hours "$JFFL_TMP_AGE_HOURS" \
      --dry-run
  fi
  exit 0
fi

if [ "$(id -u)" -ne 0 ]; then
  echo "请使用 sudo bash $0 执行（或传 --dry-run 预览）" >&2
  exit 1
fi

mkdir -p "$JFFL_ROOT/logs"
chown "$JFFL_USER:$JFFL_GROUP" "$JFFL_ROOT/logs" 2>/dev/null || true

render_logrotate >"$LOGROTATE_FILE"
chmod 644 "$LOGROTATE_FILE"
echo "已写入 $LOGROTATE_FILE"

if command -v logrotate >/dev/null 2>&1; then
  logrotate -d "$LOGROTATE_FILE" >/dev/null
  echo "logrotate 语法校验通过: $LOGROTATE_FILE"
else
  echo "提示: 系统未安装 logrotate，请先执行 apt-get install -y logrotate" >&2
fi

render_cron >"$CRON_FILE"
chmod 644 "$CRON_FILE"
echo "已写入 $CRON_FILE"
echo "完成：每日定时任务 ($JFFL_CLEANUP_CRON) 将以 $JFFL_USER 执行清理。"
