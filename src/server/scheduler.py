"""基于赛程与 nflverse ETag 探针的后台自动同步调度器（内置风控抖动与熔断冷却）。"""

from __future__ import annotations

import json
import random
import subprocess
import threading
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from src.common.config import load_league_config
from src.common.io import atomic_write
from src.common.logging import collect_runtime_secrets
from src.common.protocol import redact
from src.db.ingest import ingest_workspace
from src.pbp.nflverse import (
    ASSET_NAME,
    RELEASE_TAG,
    local_cached_asset_sha256,
    probe_release_etag,
    resolve_pbp_cache_dir,
)
from src.server.scheduler_pipeline import (
    _exec_step_cmd,
    _ingest_db_and_mirror,
    _publish_base_list_nonblocking,
    _run_staged_panel_pbp_pipeline,
    _scheduler_heartbeat_sec,
    _terminate_proc,
    run_prod_sync_pipeline,
)
from src.server.scheduler_state import (
    SchedulerRuntimeState,
    _append_rotating_log,
    _file_lock,
    _format_sync_failure_detail,
    _parse_sync_result,
    record_external_sync_result,
)
from src.server.scheduler_windows import (
    ATLAS_OFFPEAK_END_MIN,
    ATLAS_OFFPEAK_START_MIN,
    ATLAS_OFFPEAK_WINDOW_HOURS,
    AUTO_SYNC_LOG_BACKUPS,
    AUTO_SYNC_LOG_MAX_BYTES,
    BJT_TZ,
    COOLDOWN_RATE_LIMIT_SECONDS,
    DAILY_PBP_FALLBACK_ET_END_MIN,
    DAILY_PBP_FALLBACK_ET_START_MIN,
    DEFAULT_ENV_FILE,
    DEFAULT_PAUSE_FILE,
    ET_TZ,
    IN_SEASON_POST_DAYS,
    IN_SEASON_PRE_DAYS,
    MAX_PROBE_RETRIES,
    NIGHT_GAME_CRON_WEEKDAYS,
    NIGHT_GAME_FLOOR_ET_END_MIN,
    NIGHT_GAME_FLOOR_ET_START_MIN,
    NIGHT_GAME_KICKOFF_ET_HOUR,
    OFFSEASON_ATLAS_WEEKDAY,
    POST_KICKOFF_MAX_HOURS,
    POST_KICKOFF_MIN_HOURS,
    RETRY_BACKOFF_RANGE_SECONDS,
    STARTUP_GRACE_RANGE_SECONDS,
    STAT_CORRECTION_ET_END_MIN,
    STAT_CORRECTION_ET_START_MIN,
    STAT_CORRECTION_WINDOW_HOURS,
    WEEK_OPEN_ET_END_MIN,
    WEEK_OPEN_ET_START_MIN,
    WEEK_ROLLOVER_ET_END_MIN,
    WEEK_ROLLOVER_ET_START_MIN,
    WEEK_ROLLOVER_MAX_RETRIES,
    WEEK_ROLLOVER_RETRY_RANGE_SECONDS,
    WEEK_ROLLOVER_WINDOW_HOURS,
    _deterministic_unit,
    _has_recent_gameday_for_rollover,
    _has_recent_gameday_for_stat_corrections,
    _is_in_season,
    _parse_kickoff_utc,
    _probe_etag_matches_local_sha256,
    _stat_mtime,
    _to_naive_utc,
    check_gameday_pbp_coverage,
    check_rollover_settled,
    compute_daily_pbp_fallback_utc,
    compute_offpeak_atlas_utc,
    compute_probe_start_utc,
    compute_stat_correction_utc,
    compute_week_rollover_utc,
    compute_weekly_open_utc,
    format_utc_iso,
    load_gameday_kickoffs,
)

_ORIG_SUBPROCESS_RUN = subprocess.run
_ORIG_SUBPROCESS_POPEN = subprocess.Popen

__all__ = [
    "ATLAS_OFFPEAK_END_MIN",
    "ATLAS_OFFPEAK_START_MIN",
    "ATLAS_OFFPEAK_WINDOW_HOURS",
    "AUTO_SYNC_LOG_BACKUPS",
    "AUTO_SYNC_LOG_MAX_BYTES",
    "BJT_TZ",
    "COOLDOWN_RATE_LIMIT_SECONDS",
    "DAILY_PBP_FALLBACK_ET_END_MIN",
    "DAILY_PBP_FALLBACK_ET_START_MIN",
    "DEFAULT_ENV_FILE",
    "DEFAULT_PAUSE_FILE",
    "ET_TZ",
    "IN_SEASON_POST_DAYS",
    "IN_SEASON_PRE_DAYS",
    "MAX_PROBE_RETRIES",
    "NIGHT_GAME_CRON_WEEKDAYS",
    "NIGHT_GAME_FLOOR_ET_END_MIN",
    "NIGHT_GAME_FLOOR_ET_START_MIN",
    "NIGHT_GAME_KICKOFF_ET_HOUR",
    "OFFSEASON_ATLAS_WEEKDAY",
    "POST_KICKOFF_MAX_HOURS",
    "POST_KICKOFF_MIN_HOURS",
    "RETRY_BACKOFF_RANGE_SECONDS",
    "STARTUP_GRACE_RANGE_SECONDS",
    "STAT_CORRECTION_ET_END_MIN",
    "STAT_CORRECTION_ET_START_MIN",
    "STAT_CORRECTION_WINDOW_HOURS",
    "WEEK_OPEN_ET_END_MIN",
    "WEEK_OPEN_ET_START_MIN",
    "WEEK_ROLLOVER_ET_END_MIN",
    "WEEK_ROLLOVER_ET_START_MIN",
    "WEEK_ROLLOVER_MAX_RETRIES",
    "WEEK_ROLLOVER_RETRY_RANGE_SECONDS",
    "WEEK_ROLLOVER_WINDOW_HOURS",
    "AutoSyncScheduler",
    "SchedulerRuntimeState",
    "_append_rotating_log",
    "_deterministic_unit",
    "_exec_step_cmd",
    "_file_lock",
    "_format_sync_failure_detail",
    "_has_recent_gameday_for_rollover",
    "_has_recent_gameday_for_stat_corrections",
    "_ingest_db_and_mirror",
    "_is_in_season",
    "_parse_kickoff_utc",
    "_parse_sync_result",
    "_probe_etag_matches_local_sha256",
    "_publish_base_list_nonblocking",
    "_run_staged_panel_pbp_pipeline",
    "_scheduler_heartbeat_sec",
    "_stat_mtime",
    "_terminate_proc",
    "_to_naive_utc",
    "check_gameday_pbp_coverage",
    "check_rollover_settled",
    "compute_daily_pbp_fallback_utc",
    "compute_offpeak_atlas_utc",
    "compute_probe_start_utc",
    "compute_stat_correction_utc",
    "compute_week_rollover_utc",
    "compute_weekly_open_utc",
    "format_utc_iso",
    "ingest_workspace",
    "load_gameday_kickoffs",
    "record_external_sync_result",
    "run_prod_sync_pipeline",
]


class AutoSyncScheduler:
    """按 nflverse 真实赛程与 ETag 探针触发的后台同步调度器。"""

    def __init__(
        self,
        *,
        root: Path,
        db_path: Path,
        mirror_db_path: Path | None = None,
        pause_file: Path | None = None,
        env_file: Path | None = None,
        state_file: Path | None = None,
        log_file: Path | None = None,
        log_max_bytes: int = AUTO_SYNC_LOG_MAX_BYTES,
        log_backups: int = AUTO_SYNC_LOG_BACKUPS,
        season: int | None = None,
        enabled: bool = False,
        schedule_loader: Callable[[Path, int], list[tuple[date, datetime]]] | None = None,
        probe_fn: Callable[[str, str, str | None], dict[str, Any]] | None = None,
        sync_runner: Callable[[], dict[str, Any]] | None = None,
        atlas_runner: Callable[[], dict[str, Any]] | None = None,
        stat_correction_runner: Callable[[], dict[str, Any]] | None = None,
        coverage_checker: Callable[[Path, Path, int, date], tuple[bool | None, str]] | None = None,
        rollover_settled_checker: Callable[[Path], tuple[bool | None, str]] | None = None,
        clock: Callable[[], datetime] | None = None,
        rng: random.Random | None = None,
        startup_grace_range: tuple[float, float] = STARTUP_GRACE_RANGE_SECONDS,
    ) -> None:
        self.root = root.resolve()
        self.db_path = db_path.resolve()
        self.mirror_db_path = mirror_db_path.resolve() if mirror_db_path is not None else None
        self.pause_file = pause_file
        self.env_file = env_file
        self.state_file = state_file or (self.db_path.parent / "sync-scheduler-state.json")
        if log_file is not None:
            self.log_file = log_file.resolve()
        elif self.db_path.parent.name == "data":
            self.log_file = (self.db_path.parent.parent / "logs" / "auto-sync.log").resolve()
        else:
            self.log_file = (self.db_path.parent / "auto-sync.log").resolve()
        self._log_max_bytes = max(128, int(log_max_bytes))
        self._log_backups = max(0, int(log_backups))
        self._last_logged_wait_key: tuple[str, str | None] | None = None
        if season is None:
            cfg = load_league_config(self.root)
            season = int(cfg.get("defaultSeason", 2026))
        self.season = int(season)
        self.enabled = enabled

        self._schedule_loader = schedule_loader or load_gameday_kickoffs
        self._probe_fn = probe_fn or (
            lambda tag, name, prev: probe_release_etag(
                tag, name, prev_etag=prev, log_root=self.root
            )
        )
        self._custom_sync_runner = sync_runner
        self._custom_atlas_runner = atlas_runner
        self._custom_stat_correction_runner = stat_correction_runner
        self._coverage_checker = coverage_checker or check_gameday_pbp_coverage
        self._rollover_settled_checker = rollover_settled_checker or check_rollover_settled
        self._sync_runner = sync_runner or (
            lambda: run_prod_sync_pipeline(
                self.root,
                self.db_path,
                mirror_db_path=self.mirror_db_path,
                lock_path=self.log_file.parent / "sync.lock",
            )
        )
        self._clock = clock or (lambda: datetime.now(UTC).replace(tzinfo=None))
        self._rng = rng or random.Random()
        self._startup_grace_range = startup_grace_range

        self._lock = threading.Lock()
        self._run_lock = threading.Lock()
        self.active_job_file = self.state_file.parent / "active-job.json"
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._startup_grace_until: datetime | None = None
        self._phase = "idle"
        self._target_gameday: date | None = None
        self._next_check_at: datetime | None = None
        self._retry_attempt = 0
        self._exhausted_date: date | None = None
        self._daily_fallback_date: date | None = None
        self._rollover_retry_date: str | None = None
        self._rollover_retry_attempt: int = 0
        self._rollover_next_check_at: datetime | None = None

        persisted = self._load_state()
        self._state_file_mtime: float | None = _stat_mtime(self.state_file)
        self._last_synced_gameday: str | None = persisted.get("lastSyncedGameday")
        self._last_pbp_etag: str | None = persisted.get("lastPbpEtag")
        self._last_week_open_date: str | None = persisted.get("lastWeekOpenDate")
        self._last_week_rollover_date: str | None = persisted.get("lastWeekRolloverDate")
        self._last_atlas_sync_date: str | None = persisted.get("lastAtlasSyncDate")
        self._last_stat_correction_date: str | None = persisted.get("lastStatCorrectionDate")
        self._cooldown_reason: str | None = persisted.get("cooldownReason")
        self._cooldown_until: datetime | None = self._parse_iso(persisted.get("cooldownUntilUtc"))
        self._auth_hold_env_mtime: float | None = persisted.get("authHoldEnvMtime")
        self._last_run_at: datetime | None = self._parse_iso(persisted.get("lastRunAtUtc"))
        self._last_run_status: str | None = persisted.get("lastRunStatus")
        self._last_run_detail: str | None = persisted.get("lastRunDetail")

    @staticmethod
    def _parse_iso(raw: Any) -> datetime | None:
        if not isinstance(raw, str) or not raw.strip():
            return None
        try:
            return datetime.strptime(raw.strip(), "%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            return None

    def _load_state(self) -> dict[str, Any]:
        if not self.state_file.is_file():
            return {}
        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save_state(self) -> None:
        payload = {
            "lastSyncedGameday": self._last_synced_gameday,
            "lastPbpEtag": self._last_pbp_etag,
            "lastWeekOpenDate": self._last_week_open_date,
            "lastWeekRolloverDate": self._last_week_rollover_date,
            "lastAtlasSyncDate": self._last_atlas_sync_date,
            "lastStatCorrectionDate": self._last_stat_correction_date,
            "cooldownReason": self._cooldown_reason,
            "cooldownUntilUtc": format_utc_iso(self._cooldown_until),
            "authHoldEnvMtime": self._auth_hold_env_mtime,
            "lastRunAtUtc": format_utc_iso(self._last_run_at),
            "lastRunStatus": self._last_run_status,
            "lastRunDetail": self._last_run_detail,
        }
        try:
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(
                self.state_file,
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                validate_json=True,
            )
            self._state_file_mtime = _stat_mtime(self.state_file)
        except OSError:
            pass

    def _sync_external_state_locked(self) -> None:
        """热感知外部（如 sync-now.sh）更新的 state_file，免重启同步最新状态与熔断解除。"""
        cur_mtime = _stat_mtime(self.state_file)
        if cur_mtime == self._state_file_mtime:
            return
        self._state_file_mtime = cur_mtime
        if cur_mtime is None:
            return
        persisted = self._load_state()
        if not persisted:
            return
        ext_run_at = self._parse_iso(persisted.get("lastRunAtUtc"))
        if ext_run_at is None:
            return
        if self._last_run_at is not None and ext_run_at <= self._last_run_at:
            return
        self._last_run_at = ext_run_at
        if persisted.get("lastRunStatus") is not None:
            self._last_run_status = persisted.get("lastRunStatus")
        if persisted.get("lastRunDetail") is not None:
            self._last_run_detail = persisted.get("lastRunDetail")
        if persisted.get("lastSyncedGameday"):
            self._last_synced_gameday = persisted.get("lastSyncedGameday")
        if persisted.get("lastPbpEtag"):
            self._last_pbp_etag = persisted.get("lastPbpEtag")
        if persisted.get("lastWeekOpenDate"):
            self._last_week_open_date = persisted.get("lastWeekOpenDate")
        if persisted.get("lastWeekRolloverDate"):
            self._last_week_rollover_date = persisted.get("lastWeekRolloverDate")
        if persisted.get("lastAtlasSyncDate"):
            self._last_atlas_sync_date = persisted.get("lastAtlasSyncDate")
        if persisted.get("lastStatCorrectionDate"):
            self._last_stat_correction_date = persisted.get("lastStatCorrectionDate")
        self._cooldown_reason = persisted.get("cooldownReason")
        self._cooldown_until = self._parse_iso(persisted.get("cooldownUntilUtc"))
        self._auth_hold_env_mtime = persisted.get("authHoldEnvMtime")
        if self._cooldown_reason is None and self._phase in (
            "cooldown_rate_limit",
            "cooldown_auth_hold",
            "exhausted",
        ):
            self._phase = "idle"

    def get_runtime_state(self) -> SchedulerRuntimeState:
        with self._lock:
            self._sync_external_state_locked()
            alive = self._thread is not None and self._thread.is_alive()
            return SchedulerRuntimeState(
                enabled=self.enabled,
                daemon_running=alive,
                phase=self._phase,
                startup_grace_until_utc=format_utc_iso(self._startup_grace_until),
                target_gameday=self._target_gameday.isoformat() if self._target_gameday else None,
                next_check_at_utc=format_utc_iso(self._next_check_at),
                retry_attempt=self._retry_attempt,
                cooldown_reason=self._cooldown_reason,
                cooldown_until_utc=format_utc_iso(self._cooldown_until),
                last_synced_gameday=self._last_synced_gameday,
                last_run_at_utc=format_utc_iso(self._last_run_at),
                last_run_status=self._last_run_status,
                last_run_detail=self._last_run_detail,
            )

    def _log(self, level: str, message: str, *, now: datetime | None = None) -> None:
        ts_utc = _to_naive_utc(now if now is not None else self._clock()).replace(microsecond=0)
        ts_bjt = ts_utc.replace(tzinfo=UTC).astimezone(BJT_TZ).strftime("%Y-%m-%d %H:%M:%S BJT")
        ts_iso = format_utc_iso(ts_utc) or ""
        safe_msg = redact(message, *collect_runtime_secrets())
        line = f"[{ts_bjt} | {ts_iso}] [{level}] {safe_msg}"
        try:
            _append_rotating_log(
                self.log_file,
                line,
                max_bytes=self._log_max_bytes,
                backup_count=self._log_backups,
            )
        except OSError:
            pass
        if self.enabled:
            print(f"[AUTO-SYNC] {line}", flush=True)

    def _log_wait_once(
        self, key: tuple[str, str | None], level: str, message: str, *, now: datetime
    ) -> None:
        if self._last_logged_wait_key == key:
            return
        self._last_logged_wait_key = key
        self._log(level, message, now=now)

    def start(self) -> bool:
        if not self.enabled:
            return False
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            self._stop_event.clear()
            lo, hi = self._startup_grace_range
            grace = self._rng.uniform(lo, hi) if hi > lo else max(0.0, lo)
            now = _to_naive_utc(self._clock())
            self._startup_grace_until = now + timedelta(seconds=grace)
            self._phase = "startup_grace"
            t = threading.Thread(target=self._loop, name="jffl-auto-sync", daemon=True)
            self._thread = t
            t.start()
            self._log(
                "INFO",
                f"scheduler started: season={self.season} grace={grace:.0f}s state_file={self.state_file}",
                now=now,
            )
            return True

    def stop(self, timeout: float = 2.0) -> None:
        self._stop_event.set()
        with self._lock:
            t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout=timeout)
            self._log("INFO", "scheduler stopped")

    def _apply_circuit_result(self, now: datetime, result: dict[str, Any]) -> None:
        reason = str(result.get("status") or "CIRCUIT_OPEN")
        self._last_run_at = now
        self._last_run_status = reason
        if reason == "AUTH_FAILED" or reason == "COOKIE_EXPIRED":
            self._cooldown_reason = "auth_hold"
            self._cooldown_until = None
            self._auth_hold_env_mtime = _stat_mtime(self.env_file)
            self._phase = "cooldown_auth_hold"
            self._last_run_detail = "Cookie 失效，已暂停自动抓取，更新 env 后自动恢复"
        else:
            self._cooldown_reason = "rate_limit"
            self._cooldown_until = now + timedelta(seconds=COOLDOWN_RATE_LIMIT_SECONDS)
            self._phase = "cooldown_rate_limit"
            self._last_run_detail = "触发限流/拒绝，自动冷却 6 小时"
        self._last_logged_wait_key = None
        self._log(
            "ERROR", f"circuit tripped: status={reason} detail={self._last_run_detail}", now=now
        )
        self._save_state()

    def _check_cooldown(self, now: datetime) -> str | None:
        if self._cooldown_reason == "auth_hold":
            cur_mtime = _stat_mtime(self.env_file)
            if (
                cur_mtime is not None
                and self._auth_hold_env_mtime is not None
                and cur_mtime > self._auth_hold_env_mtime
            ):
                self._cooldown_reason = None
                self._auth_hold_env_mtime = None
                self._last_logged_wait_key = None
                self._log("INFO", "env updated, auth_hold cooldown cleared", now=now)
                self._save_state()
                return None
            self._phase = "cooldown_auth_hold"
            return "cooldown_auth_hold"
        if self._cooldown_until is not None and now < self._cooldown_until:
            self._phase = "cooldown_rate_limit"
            return "cooldown_rate_limit"
        if self._cooldown_reason is not None:
            self._cooldown_reason = None
            self._cooldown_until = None
            self._last_logged_wait_key = None
            self._log("INFO", "cooldown cleared, resuming normal schedule", now=now)
            self._save_state()
        return None

    def _resolve_now(self, now_utc: datetime | None) -> datetime:
        return _to_naive_utc(now_utc if now_utc is not None else self._clock()).replace(
            microsecond=0
        )

    def _invoke_sync(
        self,
        *,
        checkpoint: str | None = None,
        skip_pbp: bool = False,
        skip_long: bool = False,
        skip_atlas: bool = False,
        staged_panel_pbp: bool = False,
        target_gameday: date | None = None,
    ) -> dict[str, Any]:
        if self._custom_sync_runner is not None:
            return self._custom_sync_runner()
        return run_prod_sync_pipeline(
            self.root,
            self.db_path,
            mirror_db_path=self.mirror_db_path,
            lock_path=self.log_file.parent / "sync.lock",
            checkpoint=checkpoint,
            skip_pbp=skip_pbp,
            skip_long=skip_long,
            skip_atlas=skip_atlas,
            staged_panel_pbp=staged_panel_pbp,
            season=self.season,
            target_gameday=target_gameday,
            coverage_checker=self._coverage_checker,
            on_heartbeat=lambda msg: self._log("INFO", f"[HEARTBEAT] {msg}"),
            active_job_path=self.active_job_file,
        )

    def _invoke_atlas(self) -> dict[str, Any]:
        if self._custom_atlas_runner is not None:
            return self._custom_atlas_runner()
        from src.sync_atlas import run_offpeak_atlas_pipeline

        return run_offpeak_atlas_pipeline(
            self.root,
            self.db_path,
            mirror_db_path=self.mirror_db_path,
            lock_path=self.log_file.parent / "sync.lock",
            season=self.season,
            on_heartbeat=lambda msg: self._log("INFO", f"[HEARTBEAT] {msg}"),
            active_job_path=self.active_job_file,
        )

    def _invoke_stat_correction(self) -> dict[str, Any]:
        if self._custom_stat_correction_runner is not None:
            return self._custom_stat_correction_runner()
        if self._custom_atlas_runner is not None:
            return self._custom_atlas_runner()
        from src.sync_atlas import run_offpeak_atlas_pipeline

        return run_offpeak_atlas_pipeline(
            self.root,
            self.db_path,
            mirror_db_path=self.mirror_db_path,
            lock_path=self.log_file.parent / "sync.lock",
            season=self.season,
            refresh_pbp=True,
            on_heartbeat=lambda msg: self._log("INFO", f"[HEARTBEAT] {msg}"),
            active_job_path=self.active_job_file,
        )

    def _handle_offpeak_atlas(
        self,
        now: datetime,
        bjt_today: date,
        *,
        in_season: bool = True,
        explicit_now_utc: datetime | None = None,
    ) -> str | None:
        if not in_season and bjt_today.weekday() != OFFSEASON_ATLAS_WEEKDAY:
            return None
        iso_day = bjt_today.isoformat()
        with self._lock:
            if self._last_atlas_sync_date == iso_day:
                return None
            atlas_utc = compute_offpeak_atlas_utc(bjt_today, season=self.season)
            if now < atlas_utc or now >= atlas_utc + timedelta(hours=ATLAS_OFFPEAK_WINDOW_HOURS):
                return None
            self._phase = "atlas_syncing"
            self._last_logged_wait_key = None
            self._last_run_detail = f"正在执行凌晨低谷期图鉴与缓存预热 ({iso_day})"
            self._log("INFO", f"offpeak atlas sync triggered: date={iso_day}", now=now)

        try:
            res = self._invoke_atlas()
        except Exception:
            with self._lock:
                self._phase = "idle"
            raise

        done_now = self._resolve_now(explicit_now_utc)
        with self._lock:
            status = str(res.get("status") or "OK")
            if status == "BUSY_LOCKED":
                self._phase = "idle"
                self._log(
                    "INFO", f"offpeak atlas sync skipped (busy lock): date={iso_day}", now=done_now
                )
                return None
            self._last_atlas_sync_date = iso_day
            self._last_run_at = done_now
            self._last_run_status = status
            exit_code = int(res.get("exitCode") or 0)
            fail_detail = str(res.get("detail") or "")
            if exit_code == 0:
                self._last_run_detail = f"低谷期图鉴与缓存预热完成 ({iso_day}: {status})"
            elif fail_detail:
                self._last_run_detail = f"低谷期图鉴预热 ({iso_day}) 异常：{fail_detail}"
            else:
                self._last_run_detail = f"低谷期图鉴预热 ({iso_day}) 异常 ({status})"
            self._phase = "atlas_synced"
            self._log(
                "INFO" if exit_code == 0 else "WARN",
                f"offpeak atlas sync finished: date={iso_day} status={status} exitCode={exit_code}",
                now=done_now,
            )
            self._save_state()
            return "atlas_synced"

    def _handle_thursday_stat_correction(
        self, now: datetime, et_today: date, *, explicit_now_utc: datetime | None = None
    ) -> str | None:
        iso_day = et_today.isoformat()
        with self._lock:
            if self._last_stat_correction_date == iso_day:
                return None
            sc_utc = compute_stat_correction_utc(et_today, season=self.season)
            if now < sc_utc or now >= sc_utc + timedelta(hours=STAT_CORRECTION_WINDOW_HOURS):
                return None
            self._phase = "atlas_syncing"
            self._last_logged_wait_key = None
            self._last_run_detail = f"正在执行周四官方 Stat Corrections 补跑 ({iso_day})"
            self._log("INFO", f"thursday stat correction sync triggered: date={iso_day}", now=now)

        try:
            res = self._invoke_stat_correction()
        except Exception:
            with self._lock:
                self._phase = "idle"
            raise

        done_now = self._resolve_now(explicit_now_utc)
        with self._lock:
            status = str(res.get("status") or "OK")
            if status == "BUSY_LOCKED":
                self._phase = "idle"
                self._log(
                    "INFO",
                    f"thursday stat correction skipped (busy lock): date={iso_day}",
                    now=done_now,
                )
                return None
            self._last_stat_correction_date = iso_day
            self._last_run_at = done_now
            self._last_run_status = status
            exit_code = int(res.get("exitCode") or 0)
            fail_detail = str(res.get("detail") or "")
            if exit_code == 0:
                self._last_run_detail = f"周四官方 Stat Corrections 补跑完成 ({iso_day}: {status})"
            elif fail_detail:
                self._last_run_detail = (
                    f"周四 Stat Corrections 补跑 ({iso_day}) 异常：{fail_detail}"
                )
            else:
                self._last_run_detail = f"周四 Stat Corrections 补跑 ({iso_day}) 异常 ({status})"
            self._phase = "stat_correction_synced"
            self._log(
                "INFO" if exit_code == 0 else "WARN",
                f"thursday stat correction finished: date={iso_day} status={status} exitCode={exit_code}",
                now=done_now,
            )
            self._save_state()
            return "stat_correction_synced"

    def _effective_rollover_utc_locked(self, rollover_date: date) -> datetime:
        if (
            self._rollover_retry_date == rollover_date.isoformat()
            and self._rollover_next_check_at is not None
        ):
            return self._rollover_next_check_at
        return compute_week_rollover_utc(rollover_date, season=self.season)

    def _clear_rollover_retry_locked(self) -> None:
        self._rollover_retry_date = None
        self._rollover_retry_attempt = 0
        self._rollover_next_check_at = None

    def _schedule_rollover_retry_locked(
        self,
        now: datetime,
        rollover_date: date,
        detail: str,
        *,
        base_rollover_utc: datetime,
    ) -> bool:
        next_attempt = self._rollover_retry_attempt + 1
        if next_attempt > WEEK_ROLLOVER_MAX_RETRIES:
            return False
        lo, hi = WEEK_ROLLOVER_RETRY_RANGE_SECONDS
        wait_sec = round(self._rng.uniform(lo, hi) if hi > lo else lo)
        next_check = now + timedelta(seconds=wait_sec)
        if next_check >= base_rollover_utc + timedelta(hours=WEEK_ROLLOVER_WINDOW_HOURS):
            return False
        iso_day = rollover_date.isoformat()
        self._rollover_retry_date = iso_day
        self._rollover_retry_attempt = next_attempt
        self._rollover_next_check_at = next_check
        self._target_gameday = rollover_date
        self._next_check_at = next_check
        self._retry_attempt = next_attempt
        self._phase = "retry_scheduled"
        self._last_logged_wait_key = None
        self._last_run_detail = f"{detail}（{round(wait_sec / 60)} 分钟后第 {next_attempt}/{WEEK_ROLLOVER_MAX_RETRIES} 次复查）"
        self._log(
            "INFO",
            f"tuesday rollover retry scheduled: date={iso_day} attempt={next_attempt}/{WEEK_ROLLOVER_MAX_RETRIES} wait={round(wait_sec / 60)}m nextCheckAtUtc={format_utc_iso(next_check)} detail={detail}",
            now=now,
        )
        self._save_state()
        return True

    def _handle_tuesday_rollover(
        self, now: datetime, et_today: date, *, explicit_now_utc: datetime | None = None
    ) -> str | None:
        iso_day = et_today.isoformat()
        base_rollover_utc = compute_week_rollover_utc(et_today, season=self.season)
        with self._lock:
            if self._rollover_retry_date is not None and self._rollover_retry_date != iso_day:
                self._clear_rollover_retry_locked()
            if self._last_week_rollover_date == iso_day:
                return None
            effective_utc = self._effective_rollover_utc_locked(et_today)
            if now < effective_utc:
                return None
            if now >= base_rollover_utc + timedelta(hours=WEEK_ROLLOVER_WINDOW_HOURS):
                if self._rollover_retry_date == iso_day:
                    self._clear_rollover_retry_locked()
                return None
            self._phase = "syncing"
            self._target_gameday = et_today
            self._last_logged_wait_key = None
            attempt_label = (
                f" (重试 {self._rollover_retry_attempt}/{WEEK_ROLLOVER_MAX_RETRIES})"
                if self._rollover_retry_attempt > 0
                else ""
            )
            self._last_run_detail = f"正在执行周二翻周收官同步 ({iso_day}){attempt_label}"
            attempt_log = (
                f" attempt={self._rollover_retry_attempt}/{WEEK_ROLLOVER_MAX_RETRIES}"
                if self._rollover_retry_attempt > 0
                else ""
            )
            self._log(
                "INFO", f"tuesday rollover sync triggered: date={iso_day}{attempt_log}", now=now
            )

        try:
            res = self._invoke_sync(
                checkpoint="F",
                skip_atlas=True,
                staged_panel_pbp=True,
            )
        except Exception:
            with self._lock:
                self._phase = "idle"
            raise

        done_now = self._resolve_now(explicit_now_utc)
        status = str(res.get("status") or "OK")
        exit_code = int(res.get("exitCode") or 0)
        fail_detail = str(res.get("detail") or "")
        if res.get("circuitTripped"):
            with self._lock:
                self._clear_rollover_retry_locked()
                self._apply_circuit_result(done_now, res)
                return "circuit_tripped"

        settled: bool | None = None
        settled_detail = ""
        if exit_code == 0 and status != "BUSY_LOCKED":
            try:
                settled, settled_detail = self._rollover_settled_checker(self.root)
            except Exception:
                settled, settled_detail = None, ""

        with self._lock:
            self._last_run_at = done_now
            self._last_run_status = status
            retry_reason: str | None = None
            if exit_code == 0 and status == "BUSY_LOCKED":
                retry_reason = "周二翻周同步锁被占用 (BUSY_LOCKED)"
            elif exit_code != 0:
                retry_reason = f"周二翻周同步异常 ({fail_detail or status})"
            elif settled is False:
                retry_reason = f"ESPN 暂未完成周二结算 ({settled_detail})"

            if retry_reason is not None and self._schedule_rollover_retry_locked(
                done_now, et_today, retry_reason, base_rollover_utc=base_rollover_utc
            ):
                return "retry_scheduled"

            self._clear_rollover_retry_locked()
            self._last_week_rollover_date = iso_day
            if exit_code == 0 and settled is False:
                self._last_run_detail = (
                    f"周二翻周收官同步 ({iso_day}) 复查已满但仍未结算：{settled_detail}"
                )
            elif exit_code == 0:
                self._last_run_detail = f"周二翻周收官同步 ({iso_day})"
            elif fail_detail:
                self._last_run_detail = f"周二翻周收官同步 ({iso_day}) 异常：{fail_detail}"
            else:
                self._last_run_detail = (
                    f"周二翻周收官同步 ({iso_day}) 异常 ({self._last_run_status})"
                )
            self._target_gameday = None
            self._next_check_at = None
            self._retry_attempt = 0
            self._phase = "week_rollover"
            settled_log = f" settled=False detail={settled_detail}" if settled is False else ""
            self._log(
                "INFO" if (exit_code == 0 and settled is not False) else "WARN",
                f"tuesday rollover sync finished: date={iso_day} status={self._last_run_status} exitCode={res.get('exitCode')}{settled_log}",
                now=done_now,
            )
            self._save_state()
            return "week_rollover"

    def _handle_weekly_open(
        self, now: datetime, gdate: date, *, explicit_now_utc: datetime | None = None
    ) -> str | None:
        if gdate.weekday() != 3:  # Thursday
            return None
        iso_day = gdate.isoformat()
        with self._lock:
            if self._last_week_open_date == iso_day:
                return None
            open_utc = compute_weekly_open_utc(gdate, season=self.season)
            if now < open_utc or now >= open_utc + timedelta(hours=6):
                return None
            self._phase = "syncing"
            self._target_gameday = gdate
            self._last_logged_wait_key = None
            self._last_run_detail = f"正在执行开新周轻量刷新 ({iso_day})"
            self._log("INFO", f"weekly open sync triggered: gameday={iso_day}", now=now)

        try:
            res = self._invoke_sync(
                checkpoint="A",
                skip_pbp=True,
                skip_long=True,
                skip_atlas=True,
            )
        except Exception:
            with self._lock:
                self._phase = "idle"
            raise

        done_now = self._resolve_now(explicit_now_utc)
        with self._lock:
            if res.get("circuitTripped"):
                self._apply_circuit_result(done_now, res)
                return "circuit_tripped"
            self._last_week_open_date = iso_day
            self._last_run_at = done_now
            self._last_run_status = str(res.get("status") or "OK")
            exit_code = int(res.get("exitCode") or 0)
            fail_detail = str(res.get("detail") or "")
            if exit_code == 0:
                self._last_run_detail = f"开新周轻量刷新 ({iso_day})"
            elif fail_detail:
                self._last_run_detail = f"开新周轻量刷新 ({iso_day}) 异常：{fail_detail}"
            else:
                self._last_run_detail = f"开新周轻量刷新 ({iso_day}) 异常 ({self._last_run_status})"
            self._target_gameday = None
            self._next_check_at = None
            self._retry_attempt = 0
            self._phase = "week_opened"
            self._log(
                "INFO" if exit_code == 0 else "WARN",
                f"weekly open sync finished: gameday={iso_day} status={self._last_run_status} exitCode={res.get('exitCode')}",
                now=done_now,
            )
            self._save_state()
            return "week_opened"

    def _schedule_backoff(
        self,
        now: datetime,
        gdate: date,
        detail: str,
        *,
        fallback_utc: datetime | None = None,
    ) -> str:
        next_attempt = self._retry_attempt + 1
        if next_attempt <= MAX_PROBE_RETRIES:
            lo, hi = RETRY_BACKOFF_RANGE_SECONDS
            wait_sec = round(self._rng.uniform(lo, hi) if hi > lo else lo)
            self._target_gameday = gdate
            self._retry_attempt = next_attempt
            self._next_check_at = now + timedelta(seconds=wait_sec)
            self._phase = "retry_scheduled"
            self._last_run_detail = f"{detail}（{round(wait_sec / 60)} 分钟后第 {next_attempt}/{MAX_PROBE_RETRIES} 次复查）"
            self._log(
                "INFO",
                f"retry scheduled: gameday={gdate.isoformat()} attempt={next_attempt}/{MAX_PROBE_RETRIES} wait={round(wait_sec / 60)}m nextCheckAtUtc={format_utc_iso(self._next_check_at)} detail={detail}",
                now=now,
            )
            return "retry_scheduled"
        if fallback_utc is not None and now < fallback_utc and self._daily_fallback_date != gdate:
            self._daily_fallback_date = gdate
            self._target_gameday = gdate
            self._retry_attempt = MAX_PROBE_RETRIES
            self._next_check_at = fallback_utc
            self._phase = "retry_scheduled"
            fallback_iso = format_utc_iso(fallback_utc)
            self._last_run_detail = f"{detail}（已排定 05:00 ET 日更后兜底复查 {fallback_iso}）"
            self._log(
                "INFO",
                f"daily fallback scheduled: gameday={gdate.isoformat()} nextCheckAtUtc={fallback_iso} detail={detail}",
                now=now,
            )
            return "retry_scheduled"
        self._target_gameday = None
        self._retry_attempt = 0
        self._next_check_at = None
        self._daily_fallback_date = None
        self._exhausted_date = gdate
        self._phase = "exhausted"
        self._last_run_detail = f"{gdate.isoformat()} 探测次数已满，停止今日重试"
        self._log(
            "WARN",
            f"probe retries exhausted: gameday={gdate.isoformat()} detail={detail}",
            now=now,
        )
        return "exhausted"

    def run_once(self, *, now_utc: datetime | None = None) -> str:
        with self._run_lock:
            now = self._resolve_now(now_utc)
            with self._lock:
                self._sync_external_state_locked()
                if self.pause_file is not None and self.pause_file.exists():
                    self._phase = "paused"
                    self._log_wait_once(
                        ("paused", None),
                        "INFO",
                        f"paused by sentinel file: {self.pause_file}",
                        now=now,
                    )
                    return "paused_by_sentinel"
                if self._startup_grace_until is not None and now < self._startup_grace_until:
                    self._phase = "startup_grace"
                    return "startup_grace"
                cd = self._check_cooldown(now)
                if cd is not None:
                    until_s = format_utc_iso(self._cooldown_until)
                    self._log_wait_once(
                        (cd, until_s),
                        "WARN",
                        f"in cooldown: reason={cd} untilUtc={until_s or 'env_update'}",
                        now=now,
                    )
                    return cd

            games_pq = resolve_pbp_cache_dir(self.root) / ASSET_NAME["games"]
            schedule = self._schedule_loader(games_pq, self.season)
            if not schedule:
                with self._lock:
                    self._phase = "idle_no_schedule"
                    self._log_wait_once(
                        ("idle_no_schedule", None),
                        "INFO",
                        f"no schedule loaded from {games_pq}, staying idle",
                        now=now,
                    )
                return "idle_no_schedule"

            bjt_today = now.replace(tzinfo=UTC).astimezone(BJT_TZ).date()
            et_today = now.replace(tzinfo=UTC).astimezone(ET_TZ).date()
            in_season = _is_in_season(schedule, bjt_today)

            pending_rollover_utc: datetime | None = None
            if _has_recent_gameday_for_rollover(schedule, et_today):
                rollover_res = self._handle_tuesday_rollover(
                    now, et_today, explicit_now_utc=now_utc
                )
                if rollover_res is not None:
                    return rollover_res
                with self._lock:
                    if self._last_week_rollover_date != et_today.isoformat():
                        base_r_utc = compute_week_rollover_utc(et_today, season=self.season)
                        r_utc = self._effective_rollover_utc_locked(et_today)
                        if now < r_utc < base_r_utc + timedelta(hours=WEEK_ROLLOVER_WINDOW_HOURS):
                            pending_rollover_utc = r_utc

            has_stat_correction_day = _has_recent_gameday_for_stat_corrections(schedule, et_today)
            pending_stat_correction_utc: datetime | None = None
            if has_stat_correction_day:
                with self._lock:
                    if self._last_stat_correction_date != et_today.isoformat():
                        sc_utc = compute_stat_correction_utc(et_today, season=self.season)
                        if now < sc_utc:
                            pending_stat_correction_utc = sc_utc

            with self._lock:
                last_synced = self._last_synced_gameday
                exhausted_date = self._exhausted_date

            for gdate, kickoff_utc in schedule:
                iso_day = gdate.isoformat()
                if last_synced and iso_day <= last_synced:
                    continue
                if exhausted_date == gdate:
                    continue

                base_start = compute_probe_start_utc(gdate, kickoff_utc, season=self.season)
                fallback_utc = compute_daily_pbp_fallback_utc(
                    gdate, kickoff_utc, season=self.season
                )
                with self._lock:
                    effective_start = (
                        self._next_check_at
                        if (
                            self._retry_attempt > 0
                            and self._target_gameday == gdate
                            and self._next_check_at is not None
                        )
                        else base_start
                    )
                    pending_open_utc: datetime | None = None
                    if gdate.weekday() == 3 and self._last_week_open_date != iso_day:
                        cand_open = compute_weekly_open_utc(gdate, season=self.season)
                        if now < cand_open < effective_start:
                            pending_open_utc = cand_open
                if now < effective_start:
                    if has_stat_correction_day:
                        sc_res = self._handle_thursday_stat_correction(
                            now, et_today, explicit_now_utc=now_utc
                        )
                        if sc_res is not None:
                            return sc_res
                    week_open_res = self._handle_weekly_open(now, gdate, explicit_now_utc=now_utc)
                    if week_open_res is not None:
                        return week_open_res
                    offpeak_res = self._handle_offpeak_atlas(
                        now, bjt_today, in_season=in_season, explicit_now_utc=now_utc
                    )
                    if offpeak_res is not None:
                        return offpeak_res
                    with self._lock:
                        next_special_utc = pending_rollover_utc
                        special_kind = "rollover"
                        special_day = et_today.isoformat()
                        special_target = et_today
                        if pending_stat_correction_utc is not None and (
                            next_special_utc is None
                            or pending_stat_correction_utc < next_special_utc
                        ):
                            next_special_utc = pending_stat_correction_utc
                            special_kind = "stat_correction"
                            special_day = et_today.isoformat()
                            special_target = et_today
                        if pending_open_utc is not None and (
                            next_special_utc is None or pending_open_utc < next_special_utc
                        ):
                            next_special_utc = pending_open_utc
                            special_kind = "weekly_open"
                            special_day = iso_day
                            special_target = gdate
                        if next_special_utc is not None and next_special_utc < effective_start:
                            self._target_gameday = special_target
                            self._next_check_at = next_special_utc
                            is_rollover_retry = (
                                special_kind == "rollover"
                                and self._rollover_retry_date == et_today.isoformat()
                                and self._rollover_retry_attempt > 0
                            )
                            if is_rollover_retry:
                                self._phase = "retry_scheduled"
                                self._retry_attempt = self._rollover_retry_attempt
                            else:
                                self._phase = "waiting_window"
                            next_iso = format_utc_iso(next_special_utc)
                            if special_kind == "weekly_open":
                                self._log_wait_once(
                                    ("waiting_weekly_open", f"{special_day}@{next_iso}"),
                                    "INFO",
                                    f"waiting weekly open: gameday={special_day} nextCheckAtUtc={next_iso}",
                                    now=now,
                                )
                            elif special_kind == "stat_correction":
                                self._log_wait_once(
                                    ("waiting_stat_correction", f"{special_day}@{next_iso}"),
                                    "INFO",
                                    f"waiting thursday stat correction: date={special_day} nextCheckAtUtc={next_iso}",
                                    now=now,
                                )
                            elif is_rollover_retry:
                                self._log_wait_once(
                                    ("waiting_rollover_retry", f"{special_day}@{next_iso}"),
                                    "INFO",
                                    f"waiting tuesday rollover retry: date={et_today.isoformat()} attempt={self._rollover_retry_attempt}/{WEEK_ROLLOVER_MAX_RETRIES} nextCheckAtUtc={next_iso}",
                                    now=now,
                                )
                            else:
                                self._log_wait_once(
                                    ("waiting_rollover", f"{special_day}@{next_iso}"),
                                    "INFO",
                                    f"waiting tuesday rollover: date={special_day} nextCheckAtUtc={next_iso}",
                                    now=now,
                                )
                            return "waiting_window"
                        self._target_gameday = gdate
                        self._next_check_at = effective_start
                        self._phase = (
                            "retry_scheduled" if self._retry_attempt > 0 else "waiting_window"
                        )
                        next_iso = format_utc_iso(effective_start)
                        self._log_wait_once(
                            ("waiting_window", f"{iso_day}@{next_iso}"),
                            "INFO",
                            f"waiting window: gameday={iso_day} nextCheckAtUtc={next_iso} phase={self._phase}",
                            now=now,
                        )
                        return "waiting_window"

                # Ignore stale game days older than 4 days
                if now - kickoff_utc > timedelta(days=4):
                    continue

                pbp_asset = ASSET_NAME["pbp"].format(season=self.season)
                with self._lock:
                    prev_etag = self._last_pbp_etag
                    self._phase = "probing"
                    self._target_gameday = gdate
                    self._last_logged_wait_key = None

                try:
                    probe = self._probe_fn(RELEASE_TAG["pbp"], pbp_asset, prev_etag)
                except Exception:
                    with self._lock:
                        self._phase = "idle"
                    raise

                p_status = str(probe.get("status") or "error")
                with self._lock:
                    self._log(
                        "INFO",
                        f"probe {RELEASE_TAG['pbp']}/{pbp_asset}: gameday={iso_day} status={p_status} etag={probe.get('etag')}",
                        now=now,
                    )
                    if p_status in ("not_modified", "not_found", "error"):
                        return self._schedule_backoff(
                            now,
                            gdate,
                            f"nflverse 暂未就绪 ({p_status})",
                            fallback_utc=fallback_utc,
                        )

                # 10ms local-SHA pre-check (outside lock): skip sync if local cache already
                # matches upstream sha256 and still lacks games for this gameday.
                cache_dir = resolve_pbp_cache_dir(self.root)
                pbp_pq = cache_dir / pbp_asset
                local_sha = local_cached_asset_sha256(cache_dir, pbp_asset)
                if _probe_etag_matches_local_sha256(probe.get("etag"), local_sha):
                    pre_cov, pre_detail = self._coverage_checker(
                        pbp_pq, games_pq, self.season, gdate
                    )
                    if pre_cov is False:
                        with self._lock:
                            self._last_pbp_etag = str(probe["etag"])
                            self._log(
                                "INFO",
                                f"pbp pre-check incomplete (local cache matches upstream etag): "
                                f"gameday={iso_day} detail={pre_detail} etag={self._last_pbp_etag}",
                                now=now,
                            )
                            res_state = self._schedule_backoff(
                                now,
                                gdate,
                                f"nflverse 暂缺本日比赛 PBP ({pre_detail})",
                                fallback_utc=fallback_utc,
                            )
                            self._save_state()
                            return res_state

                # Upstream PBP updated -> parallel core prefetch + panel-first sync
                with self._lock:
                    self._phase = "syncing"
                    self._target_gameday = gdate
                    self._last_logged_wait_key = None
                    self._last_run_detail = f"正在同步 {iso_day} 赛况与胜率曲线"
                    self._log("INFO", f"sync pipeline triggered: gameday={iso_day}", now=now)

                try:
                    res = self._invoke_sync(
                        checkpoint=None,
                        skip_atlas=True,
                        staged_panel_pbp=True,
                        target_gameday=gdate,
                    )
                except Exception:
                    with self._lock:
                        self._phase = "idle"
                    raise

                done_now = self._resolve_now(now_utc)
                sync_status = str(res.get("status") or "OK")
                sync_exit = int(res.get("exitCode") or 0)
                if res.get("circuitTripped"):
                    with self._lock:
                        self._apply_circuit_result(done_now, res)
                        return "circuit_tripped"

                if sync_exit == 0 and sync_status == "BUSY_LOCKED":
                    with self._lock:
                        self._last_run_at = done_now
                        self._last_run_status = sync_status
                        return self._schedule_backoff(
                            done_now,
                            gdate,
                            "同步锁被占用 (BUSY_LOCKED)",
                            fallback_utc=fallback_utc,
                        )

                if sync_exit == 0 and res.get("pbpIncomplete"):
                    cov_detail = str(res.get("coverageDetail") or "尚缺本日比赛 PBP")
                    with self._lock:
                        self._last_run_at = done_now
                        self._last_run_status = sync_status
                        if probe.get("etag"):
                            self._last_pbp_etag = str(probe["etag"])
                        self._log(
                            "INFO",
                            f"pbp coverage incomplete (panel synced, pbp skipped): "
                            f"gameday={iso_day} status={sync_status} "
                            f"detail={cov_detail} etag={self._last_pbp_etag}",
                            now=done_now,
                        )
                        res_state = self._schedule_backoff(
                            done_now,
                            gdate,
                            f"面板已更新，nflverse 暂缺本日比赛 PBP ({cov_detail})",
                            fallback_utc=fallback_utc,
                        )
                        self._save_state()
                        return res_state

                if sync_exit == 0:
                    covered, cov_detail = self._coverage_checker(
                        pbp_pq, games_pq, self.season, gdate
                    )
                    if covered is False:
                        with self._lock:
                            self._last_run_at = done_now
                            self._last_run_status = sync_status
                            if probe.get("etag"):
                                self._last_pbp_etag = str(probe["etag"])
                            self._log(
                                "INFO",
                                f"pbp coverage incomplete: gameday={iso_day} status={sync_status} "
                                f"detail={cov_detail} etag={self._last_pbp_etag}",
                                now=done_now,
                            )
                            res_state = self._schedule_backoff(
                                done_now,
                                gdate,
                                f"nflverse 暂缺本日比赛 PBP ({cov_detail})",
                                fallback_utc=fallback_utc,
                            )
                            self._save_state()
                            return res_state

                    extra_covered_day = iso_day
                    if covered is True:
                        for sched_day, sched_ko in schedule:
                            if done_now - sched_ko > timedelta(days=4):
                                continue
                            sched_start = compute_probe_start_utc(
                                sched_day, sched_ko, season=self.season
                            )
                            if (
                                sched_start <= done_now
                                and sched_day.isoformat() > extra_covered_day
                            ):
                                s_cov, _ = self._coverage_checker(
                                    pbp_pq, games_pq, self.season, sched_day
                                )
                                if s_cov is not False:
                                    extra_covered_day = sched_day.isoformat()
                    else:
                        for sched_day, sched_ko in schedule:
                            if done_now - sched_ko > timedelta(days=4):
                                continue
                            sched_start = compute_probe_start_utc(
                                sched_day, sched_ko, season=self.season
                            )
                            if (
                                sched_start <= done_now
                                and sched_day.isoformat() > extra_covered_day
                            ):
                                extra_covered_day = sched_day.isoformat()

                    with self._lock:
                        self._last_run_at = done_now
                        self._last_run_status = sync_status
                        self._last_synced_gameday = extra_covered_day
                        if probe.get("etag"):
                            self._last_pbp_etag = str(probe["etag"])
                        self._target_gameday = None
                        self._next_check_at = None
                        self._retry_attempt = 0
                        self._daily_fallback_date = None
                        self._phase = "synced"
                        self._last_run_detail = (
                            f"{extra_covered_day} 已随 nflverse PBP 更新同步完成"
                        )
                        self._log(
                            "INFO",
                            f"sync pipeline completed: gameday={extra_covered_day} status={self._last_run_status} etag={self._last_pbp_etag}",
                            now=done_now,
                        )
                        self._save_state()
                        return "synced"

                if sync_status in ("PBP_FAILED", "PARTIAL_FAILED"):
                    covered, cov_detail = self._coverage_checker(
                        pbp_pq, games_pq, self.season, gdate
                    )
                    if covered is False:
                        with self._lock:
                            self._last_run_at = done_now
                            self._last_run_status = sync_status
                            if probe.get("etag"):
                                self._last_pbp_etag = str(probe["etag"])
                            fail_detail = str(res.get("detail") or "")
                            self._log(
                                "WARN",
                                f"sync pipeline failed with incomplete pbp coverage: "
                                f"gameday={iso_day} status={sync_status} "
                                f"exitCode={res.get('exitCode')} coverage={cov_detail} "
                                f"etag={self._last_pbp_etag} detail={fail_detail}",
                                now=done_now,
                            )
                            res_state = self._schedule_backoff(
                                done_now,
                                gdate,
                                f"nflverse 暂缺本日比赛 PBP ({cov_detail})",
                                fallback_utc=fallback_utc,
                            )
                            self._save_state()
                            return res_state

                with self._lock:
                    self._last_run_at = done_now
                    self._last_run_status = sync_status
                    fail_detail = str(res.get("detail") or "")
                    self._log(
                        "WARN",
                        f"sync pipeline failed: gameday={iso_day} status={self._last_run_status} exitCode={res.get('exitCode')} detail={fail_detail}",
                        now=done_now,
                    )
                    return self._schedule_backoff(
                        done_now,
                        gdate,
                        f"同步异常 ({self._last_run_status})",
                        fallback_utc=fallback_utc,
                    )

            if has_stat_correction_day:
                sc_res = self._handle_thursday_stat_correction(
                    now, et_today, explicit_now_utc=now_utc
                )
                if sc_res is not None:
                    return sc_res

            offpeak_res = self._handle_offpeak_atlas(
                now, bjt_today, in_season=in_season, explicit_now_utc=now_utc
            )
            if offpeak_res is not None:
                return offpeak_res

            with self._lock:
                next_idle_special: datetime | None = pending_rollover_utc
                idle_special_kind = "rollover"
                if pending_stat_correction_utc is not None and (
                    next_idle_special is None or pending_stat_correction_utc < next_idle_special
                ):
                    next_idle_special = pending_stat_correction_utc
                    idle_special_kind = "stat_correction"
                if next_idle_special is not None:
                    self._target_gameday = et_today
                    self._next_check_at = next_idle_special
                    is_rollover_retry = (
                        idle_special_kind == "rollover"
                        and self._rollover_retry_date == et_today.isoformat()
                        and self._rollover_retry_attempt > 0
                    )
                    if is_rollover_retry:
                        self._phase = "retry_scheduled"
                        self._retry_attempt = self._rollover_retry_attempt
                    else:
                        self._phase = "waiting_window"
                    next_iso = format_utc_iso(next_idle_special)
                    if idle_special_kind == "stat_correction":
                        self._log_wait_once(
                            ("waiting_stat_correction", f"{et_today.isoformat()}@{next_iso}"),
                            "INFO",
                            f"waiting thursday stat correction: date={et_today.isoformat()} nextCheckAtUtc={next_iso}",
                            now=now,
                        )
                    elif is_rollover_retry:
                        self._log_wait_once(
                            ("waiting_rollover_retry", f"{et_today.isoformat()}@{next_iso}"),
                            "INFO",
                            f"waiting tuesday rollover retry: date={et_today.isoformat()} attempt={self._rollover_retry_attempt}/{WEEK_ROLLOVER_MAX_RETRIES} nextCheckAtUtc={next_iso}",
                            now=now,
                        )
                    else:
                        self._log_wait_once(
                            ("waiting_rollover", f"{et_today.isoformat()}@{next_iso}"),
                            "INFO",
                            f"waiting tuesday rollover: date={et_today.isoformat()} nextCheckAtUtc={next_iso}",
                            now=now,
                        )
                    return "waiting_window"
                self._target_gameday = None
                self._next_check_at = None
                self._phase = "idle"
                self._log_wait_once(("idle", None), "INFO", "no upcoming game day, idle", now=now)
            return "idle"

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.run_once()
            except Exception as exc:
                self._log("ERROR", f"scheduler loop exception: {type(exc).__name__}: {exc}")
            self._stop_event.wait(timeout=60.0)
