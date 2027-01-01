"""调度器运行态快照、滚动日志写入、文件锁与失败摘要格式化。"""

from __future__ import annotations

import json
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from src.common.filelock import release_lock, try_acquire_exclusive
from src.common.io import atomic_write
from src.server.scheduler_windows import (
    AUTO_SYNC_LOG_BACKUPS,
    AUTO_SYNC_LOG_MAX_BYTES,
    _to_naive_utc,
    format_utc_iso,
)


def _append_rotating_log(
    path: Path,
    line: str,
    *,
    max_bytes: int = AUTO_SYNC_LOG_MAX_BYTES,
    backup_count: int = AUTO_SYNC_LOG_BACKUPS,
) -> None:
    """追加一行 UTF-8 日志并按大小安全轮转（无常驻文件句柄泄露）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = (line + "\n").encode("utf-8")
    if path.is_file() and path.stat().st_size + len(encoded) > max_bytes:
        if backup_count > 0:
            oldest = path.with_name(f"{path.name}.{backup_count}")
            if oldest.exists():
                oldest.unlink()
            for idx in range(backup_count - 1, 0, -1):
                src = path.with_name(f"{path.name}.{idx}")
                dst = path.with_name(f"{path.name}.{idx + 1}")
                if src.exists():
                    src.replace(dst)
            path.replace(path.with_name(f"{path.name}.1"))
        else:
            path.unlink()
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def record_external_sync_result(
    state_file: Path,
    *,
    status: str,
    exit_code: int,
    detail: str | None = None,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """将手动同步脚本结果合并写入调度器状态文件（保留历史日期与 PBP ETag）。"""
    existing: dict[str, Any] = {}
    if state_file.is_file():
        try:
            loaded = json.loads(state_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                existing = loaded
        except Exception:
            existing = {}

    now_iso = format_utc_iso(_to_naive_utc(now_utc).replace(microsecond=0))
    if detail is not None:
        resolved_detail = detail
    elif exit_code == 0:
        resolved_detail = f"手动全盟同步完成 ({status})"
    else:
        resolved_detail = f"手动全盟同步异常 ({status}, exit={exit_code})"

    payload: dict[str, Any] = {
        "lastSyncedGameday": existing.get("lastSyncedGameday"),
        "lastPbpEtag": existing.get("lastPbpEtag"),
        "lastWeekOpenDate": existing.get("lastWeekOpenDate"),
        "lastWeekRolloverDate": existing.get("lastWeekRolloverDate"),
        "lastAtlasSyncDate": existing.get("lastAtlasSyncDate"),
        "lastStatCorrectionDate": existing.get("lastStatCorrectionDate"),
        "cooldownReason": None if exit_code == 0 else existing.get("cooldownReason"),
        "cooldownUntilUtc": None if exit_code == 0 else existing.get("cooldownUntilUtc"),
        "authHoldEnvMtime": None if exit_code == 0 else existing.get("authHoldEnvMtime"),
        "lastRunAtUtc": now_iso,
        "lastRunStatus": str(status or ("SYNCED" if exit_code == 0 else "SYNC_FAILED")),
        "lastRunDetail": resolved_detail,
    }
    state_file.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(
        state_file,
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        validate_json=True,
    )
    return payload


def _parse_sync_result(output: str) -> dict[str, Any] | None:
    for line in reversed(output.splitlines()):
        if line.startswith("SYNC_RESULT "):
            try:
                data = json.loads(line[len("SYNC_RESULT ") :].strip())
                return data if isinstance(data, dict) else None
            except json.JSONDecodeError:
                return None
    return None


@contextmanager
def _file_lock(lock_path: Path):
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fh = lock_path.open("a+", encoding="utf-8")
    acquired = False
    try:
        acquired = try_acquire_exclusive(fh)
        yield acquired
    finally:
        if acquired:
            release_lock(fh)
        fh.close()


def _format_sync_failure_detail(parsed: dict[str, Any], combined: str) -> str:
    """从 SYNC_RESULT 提取结构化失败原因（优先单盟失败步骤 stderr/detail，避免截断 JSON 噪音）。"""
    failed_parts: list[str] = []
    raw_leagues = parsed.get("leagues")
    if isinstance(raw_leagues, dict):
        for slug, info in raw_leagues.items():
            if not isinstance(info, dict):
                continue
            rc = info.get("exitCode")
            if not isinstance(rc, int) or isinstance(rc, bool) or rc == 0:
                continue
            status = str(info.get("status") or "FAILED")
            step_suffix = ""
            raw_steps = info.get("steps")
            if isinstance(raw_steps, dict):
                for s_name, s_info in raw_steps.items():
                    if not isinstance(s_info, dict):
                        continue
                    s_rc = s_info.get("exitCode")
                    if isinstance(s_rc, int) and not isinstance(s_rc, bool) and s_rc != 0:
                        raw_snippet = (
                            s_info.get("detail") or s_info.get("stderr") or s_info.get("output")
                        )
                        if raw_snippet:
                            snippet = " ".join(str(raw_snippet).split())[:160]
                            step_suffix = f", {s_name}={snippet}"
                        break
            failed_parts.append(f"{slug}(exit={rc},status={status}{step_suffix})")

    if not failed_parts:
        raw_steps = parsed.get("steps")
        if isinstance(raw_steps, dict):
            for s_name, s_info in raw_steps.items():
                if not isinstance(s_info, dict):
                    continue
                s_rc = s_info.get("exitCode")
                if isinstance(s_rc, int) and not isinstance(s_rc, bool) and s_rc != 0:
                    status = str(s_info.get("status") or "FAILED")
                    raw_snippet = (
                        s_info.get("detail") or s_info.get("stderr") or s_info.get("output")
                    )
                    snippet = " ".join(str(raw_snippet).split())[:160] if raw_snippet else ""
                    suffix = f", detail={snippet}" if snippet else ""
                    failed_parts.append(f"{s_name}(exit={s_rc},status={status}{suffix})")

    if failed_parts:
        return "; ".join(failed_parts)
    return combined.strip()[-300:]


@dataclass(frozen=True)
class SchedulerRuntimeState:
    enabled: bool = False
    daemon_running: bool = False
    phase: str = "idle"
    startup_grace_until_utc: str | None = None
    target_gameday: str | None = None
    next_check_at_utc: str | None = None
    retry_attempt: int = 0
    cooldown_reason: str | None = None
    cooldown_until_utc: str | None = None
    last_synced_gameday: str | None = None
    last_run_at_utc: str | None = None
    last_run_status: str | None = None
    last_run_detail: str | None = None

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "daemonRunning": self.daemon_running,
            "phase": self.phase,
            "startupGraceUntilUtc": self.startup_grace_until_utc,
            "targetGameday": self.target_gameday,
            "nextCheckAtUtc": self.next_check_at_utc,
            "retryAttempt": self.retry_attempt,
            "cooldownReason": self.cooldown_reason,
            "cooldownUntilUtc": self.cooldown_until_utc,
            "lastSyncedGameday": self.last_synced_gameday,
            "lastRunAtUtc": self.last_run_at_utc,
            "lastRunStatus": self.last_run_status,
            "lastRunDetail": self.last_run_detail,
        }
