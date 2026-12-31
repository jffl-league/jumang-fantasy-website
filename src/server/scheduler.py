"""基于赛程与 nflverse ETag 探针的后台自动同步调度器（内置风控抖动与熔断冷却）。"""

from __future__ import annotations

import hashlib
import json
import os
import random
import subprocess
import sys
import threading
import time as time_mod
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from src.common.config import (
    clean_subprocess_env,
    list_configured_leagues,
    load_league_config,
    resolve_league_context,
)
from src.common.filelock import release_lock, try_acquire_exclusive
from src.common.io import atomic_write
from src.common.job_status import (
    ACTIVE_JOB_ENV,
    active_job_scope,
    format_eta,
    run_subprocess_streaming,
    update_active_job,
)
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

ET_TZ = ZoneInfo("America/New_York")
BJT_TZ = ZoneInfo("Asia/Shanghai")
_ORIG_SUBPROCESS_RUN = subprocess.run
_ORIG_SUBPROCESS_POPEN = subprocess.Popen


def _exec_step_cmd(
    cmd: list[str],
    cwd: Path,
    *,
    env: dict[str, str],
    label: str,
    heartbeat_sec: float,
    on_heartbeat: Callable[[str], None] | None,
) -> tuple[int, str, str]:
    """执行同步子命令：正常运行时流式透传与定期心跳；单测 patch subprocess.run 时自动兼容。"""
    if subprocess.run is not _ORIG_SUBPROCESS_RUN:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    return run_subprocess_streaming(
        cmd,
        cwd,
        env=env,
        label=label,
        heartbeat_sec=heartbeat_sec if on_heartbeat is not None else 0.0,
        heartbeat_mode="periodic",
        on_heartbeat=(
            (
                lambda elapsed, line: on_heartbeat(
                    f"[{label}] elapsed={format_eta(elapsed)}"
                    + (f" | {line[:120]}" if line else "")
                )
            )
            if on_heartbeat is not None
            else None
        ),
    )


POST_KICKOFF_MIN_HOURS = 4.0
POST_KICKOFF_MAX_HOURS = 4.5
NIGHT_GAME_KICKOFF_ET_HOUR = 19
NIGHT_GAME_CRON_WEEKDAYS: frozenset[int] = frozenset({0, 3, 6})  # Mon MNF / Thu TNF / Sun SNF
NIGHT_GAME_FLOOR_ET_START_MIN = 0 * 60 + 45  # 00:45 ET (after nflverse 00:30 ET cron)
NIGHT_GAME_FLOOR_ET_END_MIN = 1 * 60 + 5  # 01:05 ET
DAILY_PBP_FALLBACK_ET_START_MIN = 5 * 60 + 20  # 05:20 ET (after nflverse 05:00 ET daily cron)
DAILY_PBP_FALLBACK_ET_END_MIN = 5 * 60 + 40  # 05:40 ET
RETRY_BACKOFF_RANGE_SECONDS: tuple[float, float] = (20.0 * 60.0, 40.0 * 60.0)
MAX_PROBE_RETRIES = 12
STARTUP_GRACE_RANGE_SECONDS: tuple[float, float] = (55.0, 95.0)
COOLDOWN_RATE_LIMIT_SECONDS = 6 * 3600
WEEK_OPEN_ET_START_MIN = 6 * 60 + 5  # 06:05 ET (EDT=18:05 BJT / EST=19:05 BJT)
WEEK_OPEN_ET_END_MIN = 6 * 60 + 25  # 06:25 ET (EDT=18:25 BJT / EST=19:25 BJT)
WEEK_ROLLOVER_ET_START_MIN = 3 * 60 + 25  # 03:25 ET (EDT=15:25 BJT / EST=16:25 BJT)
WEEK_ROLLOVER_ET_END_MIN = 3 * 60 + 50  # 03:50 ET (EDT=15:50 BJT / EST=16:50 BJT)
WEEK_ROLLOVER_WINDOW_HOURS = 6
WEEK_ROLLOVER_MAX_RETRIES = 2
WEEK_ROLLOVER_RETRY_RANGE_SECONDS: tuple[float, float] = (30.0 * 60.0, 45.0 * 60.0)
STAT_CORRECTION_ET_START_MIN = 5 * 60 + 30  # 05:30 ET (after Thu 05:00 ET stat corrections)
STAT_CORRECTION_ET_END_MIN = 5 * 60 + 55  # 05:55 ET
STAT_CORRECTION_WINDOW_HOURS = 2
ATLAS_OFFPEAK_START_MIN = 3 * 60 + 10  # 03:10 BJT
ATLAS_OFFPEAK_END_MIN = 3 * 60 + 50  # 03:50 BJT
ATLAS_OFFPEAK_WINDOW_HOURS = 2
IN_SEASON_PRE_DAYS = 7
IN_SEASON_POST_DAYS = 10
OFFSEASON_ATLAS_WEEKDAY = 3  # Thursday BJT (once weekly in offseason)
DEFAULT_PAUSE_FILE = Path("/etc/jffl/sync.paused")
DEFAULT_ENV_FILE = Path("/etc/jffl/env.d/main.env")
AUTO_SYNC_LOG_MAX_BYTES = 5 * 1024 * 1024
AUTO_SYNC_LOG_BACKUPS = 3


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


def _to_naive_utc(dt: datetime | None) -> datetime:
    if dt is None:
        return datetime.now(UTC).replace(tzinfo=None)
    return dt.astimezone(UTC).replace(tzinfo=None) if dt.tzinfo is not None else dt


def format_utc_iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return _to_naive_utc(dt).strftime("%Y-%m-%dT%H:%M:%SZ")


def _deterministic_unit(salt: str, season: int, key: str) -> float:
    digest = hashlib.sha256(f"{salt}:{season}:{key}".encode()).digest()
    return int.from_bytes(digest[:8], "big") / float((1 << 64) - 1)


def _parse_kickoff_utc(gameday: date, gametime_raw: Any) -> datetime:
    hour, minute = 20, 20
    if isinstance(gametime_raw, str) and ":" in gametime_raw:
        parts = gametime_raw.strip().split(":", 1)
        try:
            hour = max(0, min(23, int(parts[0])))
            minute = max(0, min(59, int(parts[1])))
        except ValueError:
            hour, minute = 20, 20
    local_dt = datetime.combine(gameday, time(hour, minute), tzinfo=ET_TZ)
    return local_dt.astimezone(UTC).replace(tzinfo=None)


def load_gameday_kickoffs(games_parquet: Path, season: int) -> list[tuple[date, datetime]]:
    """从 nflverse games.parquet 读取本赛季每个比赛日的最后一场开赛时间（UTC）。"""
    if not games_parquet.is_file():
        return []
    try:
        import duckdb

        conn = duckdb.connect(database=":memory:")
        try:
            rows = conn.execute(
                """
                SELECT CAST(gameday AS VARCHAR), CAST(gametime AS VARCHAR)
                FROM read_parquet(?)
                WHERE season = ? AND gameday IS NOT NULL
                """,
                [str(games_parquet), int(season)],
            ).fetchall()
        finally:
            conn.close()
    except Exception:
        return []

    by_day: dict[date, datetime] = {}
    for gday_raw, gtime_raw in rows:
        try:
            gdate = date.fromisoformat(str(gday_raw)[:10])
        except ValueError:
            continue
        kickoff = _parse_kickoff_utc(gdate, gtime_raw)
        prev = by_day.get(gdate)
        if prev is None or kickoff > prev:
            by_day[gdate] = kickoff
    return sorted(by_day.items(), key=lambda item: item[0])


def check_gameday_pbp_coverage(
    pbp_parquet: Path,
    games_parquet: Path,
    season: int,
    gameday: date,
) -> tuple[bool | None, str]:
    """核验 play_by_play Parquet 是否已包含 games.parquet 中指定比赛日的全部 game_id。"""
    if not pbp_parquet.is_file() or not games_parquet.is_file():
        return None, "parquet_unavailable"
    try:
        import duckdb

        conn = duckdb.connect(database=":memory:")
        try:
            exp_rows = conn.execute(
                """
                SELECT DISTINCT CAST(game_id AS VARCHAR)
                FROM read_parquet(?)
                WHERE season = ? AND CAST(gameday AS VARCHAR) = ? AND game_id IS NOT NULL
                """,
                [str(games_parquet), int(season), gameday.isoformat()],
            ).fetchall()
            expected_ids = {str(r[0]) for r in exp_rows if r and r[0]}
            if not expected_ids:
                return None, "no_scheduled_games"

            pres_rows = conn.execute(
                """
                SELECT DISTINCT CAST(game_id AS VARCHAR)
                FROM read_parquet(?)
                WHERE season = ? AND game_id IS NOT NULL
                """,
                [str(pbp_parquet), int(season)],
            ).fetchall()
            present_ids = {str(r[0]) for r in pres_rows if r and r[0]}
        finally:
            conn.close()
    except Exception as exc:
        return None, f"check_error:{type(exc).__name__}"

    missing = sorted(expected_ids - present_ids)
    if missing:
        sample = ",".join(missing[:3])
        return False, f"尚缺 {len(missing)}/{len(expected_ids)} 场 ({sample})"
    return True, f"已覆盖 {len(expected_ids)}/{len(expected_ids)} 场"


def check_rollover_settled(root: Path) -> tuple[bool | None, str]:
    """核验所有启用联盟的 league.json 是否均已进入本周结算态（phase == 'closed'）。"""
    try:
        slugs = list_configured_leagues(root, enabled_only=True)
    except Exception:
        return None, "无法解析启用联盟列表"
    checked = 0
    unsettled: list[str] = []
    for slug in slugs:
        try:
            league_path = resolve_league_context(root, league=slug).data_dir / "league.json"
        except Exception:
            continue
        if not league_path.is_file():
            continue
        try:
            data = json.loads(league_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        checked += 1
        phase = str(data.get("phase") or "").strip().lower()
        if phase != "closed":
            unsettled.append(f"{slug}:w{data.get('week')}/{phase or 'unknown'}")
    if checked == 0:
        return None, "未找到联盟数据文件"
    if unsettled:
        return False, f"仍有联盟未结算 ({','.join(unsettled)})"
    return True, f"全部 {checked} 盟已结算"


def compute_probe_start_utc(
    game_date: date,
    latest_kickoff_utc: datetime,
    *,
    season: int,
    salt: str = "jffl-pbp-probe",
) -> datetime:
    """计算某比赛日首次探测 nflverse 的时间：末场开赛后 +4.0h~+4.5h，且常规夜赛不早于次日 00:45~01:05 ET。"""
    unit = _deterministic_unit(salt, season, game_date.isoformat())
    delay_hours = POST_KICKOFF_MIN_HOURS + unit * (POST_KICKOFF_MAX_HOURS - POST_KICKOFF_MIN_HOURS)
    ko_utc = _to_naive_utc(latest_kickoff_utc)
    base_utc = ko_utc + timedelta(seconds=round(delay_hours * 3600.0))
    ko_et = ko_utc.replace(tzinfo=UTC).astimezone(ET_TZ)
    if game_date.weekday() in NIGHT_GAME_CRON_WEEKDAYS and ko_et.hour >= NIGHT_GAME_KICKOFF_ET_HOUR:
        floor_min = NIGHT_GAME_FLOOR_ET_START_MIN + unit * (
            NIGHT_GAME_FLOOR_ET_END_MIN - NIGHT_GAME_FLOOR_ET_START_MIN
        )
        next_et_midnight = datetime.combine(
            ko_et.date() + timedelta(days=1), time(0, 0), tzinfo=ET_TZ
        )
        floor_utc = (
            (next_et_midnight + timedelta(seconds=round(floor_min * 60.0)))
            .astimezone(UTC)
            .replace(tzinfo=None)
        )
        return max(base_utc, floor_utc)
    return base_utc


def compute_daily_pbp_fallback_utc(
    game_date: date,
    latest_kickoff_utc: datetime,
    *,
    season: int,
    salt: str = "jffl-pbp-daily-fallback",
) -> datetime:
    """计算承接 nflverse 每日 05:00 ET 构建的兜底探测时间：首探之后首个 05:20~05:40 ET。"""
    base_start = compute_probe_start_utc(game_date, latest_kickoff_utc, season=season)
    base_et = base_start.replace(tzinfo=UTC).astimezone(ET_TZ)
    unit = _deterministic_unit(salt, season, game_date.isoformat())
    offset_min = DAILY_PBP_FALLBACK_ET_START_MIN + unit * (
        DAILY_PBP_FALLBACK_ET_END_MIN - DAILY_PBP_FALLBACK_ET_START_MIN
    )
    cand_utc = (
        (
            datetime.combine(base_et.date(), time(0, 0), tzinfo=ET_TZ)
            + timedelta(seconds=round(offset_min * 60.0))
        )
        .astimezone(UTC)
        .replace(tzinfo=None)
    )
    if cand_utc <= base_start:
        cand_utc = (
            (
                datetime.combine(base_et.date() + timedelta(days=1), time(0, 0), tzinfo=ET_TZ)
                + timedelta(seconds=round(offset_min * 60.0))
            )
            .astimezone(UTC)
            .replace(tzinfo=None)
        )
    return cand_utc


def compute_weekly_open_utc(
    game_date: date,
    *,
    season: int,
    salt: str = "jffl-week-open",
) -> datetime:
    """计算周四开新周轻量刷新时间：美东当日 06:05..06:25 ET 随机抖动（自动适配夏/冬令时）。"""
    unit = _deterministic_unit(salt, season, game_date.isoformat())
    offset_min = WEEK_OPEN_ET_START_MIN + unit * (WEEK_OPEN_ET_END_MIN - WEEK_OPEN_ET_START_MIN)
    midnight_et = datetime.combine(game_date, time(0, 0), tzinfo=ET_TZ)
    return (
        (midnight_et + timedelta(seconds=round(offset_min * 60.0)))
        .astimezone(UTC)
        .replace(tzinfo=None)
    )


def compute_week_rollover_utc(
    rollover_date: date,
    *,
    season: int,
    salt: str = "jffl-week-rollover",
) -> datetime:
    """计算周二翻周收官刷新时间：美东当日 03:25..03:50 ET 随机抖动（对齐 ESPN 周二 03:00 ET 翻周结算批次）。"""
    unit = _deterministic_unit(salt, season, rollover_date.isoformat())
    offset_min = WEEK_ROLLOVER_ET_START_MIN + unit * (
        WEEK_ROLLOVER_ET_END_MIN - WEEK_ROLLOVER_ET_START_MIN
    )
    midnight_et = datetime.combine(rollover_date, time(0, 0), tzinfo=ET_TZ)
    return (
        (midnight_et + timedelta(seconds=round(offset_min * 60.0)))
        .astimezone(UTC)
        .replace(tzinfo=None)
    )


def compute_stat_correction_utc(
    thursday_et_date: date,
    *,
    season: int,
    salt: str = "jffl-stat-correction",
) -> datetime:
    """计算周四 Stat Corrections 补跑时间：美东当日 05:30..05:55 ET 随机抖动。"""
    unit = _deterministic_unit(salt, season, thursday_et_date.isoformat())
    offset_min = STAT_CORRECTION_ET_START_MIN + unit * (
        STAT_CORRECTION_ET_END_MIN - STAT_CORRECTION_ET_START_MIN
    )
    midnight_et = datetime.combine(thursday_et_date, time(0, 0), tzinfo=ET_TZ)
    return (
        (midnight_et + timedelta(seconds=round(offset_min * 60.0)))
        .astimezone(UTC)
        .replace(tzinfo=None)
    )


def compute_offpeak_atlas_utc(
    bjt_day: date,
    *,
    season: int,
    salt: str = "jffl-offpeak-atlas",
) -> datetime:
    """计算每日凌晨低谷期独立图鉴与缓存预热窗口起点：03:10..03:50 BJT 随机抖动。"""
    unit = _deterministic_unit(salt, season, bjt_day.isoformat())
    offset_min = ATLAS_OFFPEAK_START_MIN + unit * (ATLAS_OFFPEAK_END_MIN - ATLAS_OFFPEAK_START_MIN)
    midnight_bjt = datetime.combine(bjt_day, time(0, 0), tzinfo=BJT_TZ)
    return (
        (midnight_bjt + timedelta(seconds=round(offset_min * 60.0)))
        .astimezone(UTC)
        .replace(tzinfo=None)
    )


def _is_in_season(schedule: list[tuple[date, datetime]], ref_day: date) -> bool:
    """判定指定日期是否处于活跃赛季窗口 [首战-7d, 末战+10d]。"""
    if not schedule:
        return False
    first_day = schedule[0][0] - timedelta(days=IN_SEASON_PRE_DAYS)
    last_day = schedule[-1][0] + timedelta(days=IN_SEASON_POST_DAYS)
    return first_day <= ref_day <= last_day


def _has_recent_gameday_for_rollover(schedule: list[tuple[date, datetime]], et_today: date) -> bool:
    """判定当前美东时间周二是否处于刚打完本周赛程后的翻周收官日。"""
    return et_today.weekday() == 1 and any(
        0 <= (et_today - gdate).days <= 3 for gdate, _ in schedule
    )


def _has_recent_gameday_for_stat_corrections(
    schedule: list[tuple[date, datetime]], et_today: date
) -> bool:
    """判定当前美东时间周四是否需要补跑上周官方 Stat Corrections（过去 1..6 天有比赛）。"""
    return et_today.weekday() == 3 and any(
        1 <= (et_today - gdate).days <= 6 for gdate, _ in schedule
    )


def _stat_mtime(path: Path | None) -> float | None:
    if path is None:
        return None
    try:
        return path.stat().st_mtime
    except OSError:
        return None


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


def _terminate_proc(proc: subprocess.Popen[str] | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=5.0)
    except Exception:
        try:
            proc.kill()
            proc.wait(timeout=2.0)
        except Exception:
            pass


def _ingest_db_and_mirror(
    root: Path,
    db_path: Path,
    mirror_db_path: Path | None,
    *,
    force: bool = False,
) -> None:
    if force or not db_path.is_file():
        ingest_workspace(root, db_path=db_path)
    if (
        mirror_db_path is not None
        and mirror_db_path.resolve() != db_path.resolve()
        and (force or not mirror_db_path.is_file())
    ):
        ingest_workspace(root, db_path=mirror_db_path)


def _publish_base_list_nonblocking(root: Path, db_path: Path | None = None) -> dict[str, Any]:
    """同步成功收尾的基础名单发布步骤：异常只记录状态，不影响主同步结果。"""
    try:
        from src.players.publish import publish_after_sync

        return publish_after_sync(root, db_path=db_path)
    except Exception as err:  # noqa: BLE001 - 发布步骤永不阻断同步
        return {"status": "failed", "reason": f"hook_exception:{type(err).__name__}"}


def _probe_etag_matches_local_sha256(probe_etag: Any, local_sha: str | None) -> bool:
    """判定上游探针返回的 sha256:<hex> 指纹是否与本地缓存文件哈希一致。"""
    if not isinstance(probe_etag, str) or not isinstance(local_sha, str) or not local_sha:
        return False
    cleaned_etag = probe_etag.strip().lower()
    if not cleaned_etag.startswith("sha256:"):
        return False
    digest = cleaned_etag[len("sha256:") :]
    if len(digest) != 64 or not all(ch in "0123456789abcdef" for ch in digest):
        return False
    return digest == local_sha.strip().lower()


def _scheduler_heartbeat_sec() -> float:
    raw = os.environ.get("JFFL_SCHEDULER_HEARTBEAT_SEC", "").strip()
    if not raw:
        return 45.0
    try:
        val = float(raw)
    except ValueError:
        return 45.0
    return val if val > 0 else 45.0


def _run_staged_panel_pbp_pipeline(
    root: Path,
    db_path: Path,
    *,
    mirror_db_path: Path | None,
    checkpoint: str | None,
    skip_long: bool,
    season: int | None,
    target_gameday: date | None = None,
    coverage_checker: Callable[[Path, Path, int, date], tuple[bool | None, str]] | None = None,
    child_env: dict[str, str],
    on_heartbeat: Callable[[str], None] | None = None,
    active_job_path: Path | None = None,
) -> dict[str, Any]:
    """并行启动 core PBP 缓存拉取与 ESPN 面板快轨，面板先入库、PBP 后入库、长图最后渲染。"""
    prefetch_cmd = [
        sys.executable,
        "-m",
        "src.cli",
        "pbp",
        "--root",
        str(root),
        "--sync-cache-only",
        "--tables",
        "core",
        "--json-only",
    ]
    if season is not None:
        prefetch_cmd.extend(["--season", str(int(season))])

    panel_cmd = [
        sys.executable,
        "-m",
        "src.cli",
        "sync",
        "--root",
        str(root),
        "--all-leagues",
        "--allow-delayed",
        "--ignore-window",
        "--write-status",
        "--skip-pbp",
        "--skip-long",
        "--skip-atlas",
        "--json-only",
        "--ingest-db",
        str(db_path),
    ]
    if mirror_db_path is not None and mirror_db_path != db_path:
        panel_cmd.extend(["--ingest-db", str(mirror_db_path)])
    if checkpoint:
        panel_cmd.extend(["--checkpoint", checkpoint])

    prefetch_proc: subprocess.Popen[str] | None = None
    hb_sec = _scheduler_heartbeat_sec()
    prefetch_last_line = [""]
    prefetch_started = time_mod.monotonic()

    def _drain_prefetch_stderr(proc: subprocess.Popen[str]) -> None:
        if proc.stderr is None:
            return
        for line in proc.stderr:
            stripped = line.strip()
            if stripped:
                prefetch_last_line[0] = stripped

    def _drain_prefetch_stdout(proc: subprocess.Popen[str], bucket: list[str]) -> None:
        if proc.stdout is None:
            return
        bucket.append(proc.stdout.read())

    prefetch_stdout: list[str] = []
    t_pf_err: threading.Thread | None = None
    t_pf_out: threading.Thread | None = None
    is_real_popen = subprocess.Popen is _ORIG_SUBPROCESS_POPEN
    try:
        prefetch_proc = subprocess.Popen(
            prefetch_cmd,
            cwd=str(root),
            env=child_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        if is_real_popen:
            t_pf_err = threading.Thread(
                target=_drain_prefetch_stderr, args=(prefetch_proc,), daemon=True
            )
            t_pf_out = threading.Thread(
                target=_drain_prefetch_stdout, args=(prefetch_proc, prefetch_stdout), daemon=True
            )
            t_pf_err.start()
            t_pf_out.start()

        update_active_job(
            active_job_path,
            stage="panel_sync",
            substep="espn",
            message="并行执行 ESPN 面板与 PBP 预取",
        )
        panel_rc, panel_out, panel_err = _exec_step_cmd(
            panel_cmd,
            root,
            env=child_env,
            label="panel_sync",
            heartbeat_sec=hb_sec,
            on_heartbeat=on_heartbeat,
        )
        combined = "\n".join(part for part in (panel_out, panel_err) if part)
        parsed = _parse_sync_result(combined) or {}
        raw_cb = parsed.get("circuitBreaker")
        cb: dict[str, Any] = raw_cb if isinstance(raw_cb, dict) else {}
        if panel_rc in (4, 9) or cb.get("tripped"):
            _terminate_proc(prefetch_proc)
            prefetch_proc = None
            reason = str(cb.get("reason") or parsed.get("status") or f"EXIT_{panel_rc}")
            return {
                "status": reason,
                "exitCode": panel_rc or 1,
                "changed": False,
                "panelChanged": False,
                "pbpChanged": False,
                "circuitTripped": True,
            }

        panel_changed = bool(parsed.get("changed"))
        if panel_rc != 0:
            _terminate_proc(prefetch_proc)
            prefetch_proc = None
            detail = _format_sync_failure_detail(parsed, combined)
            if panel_changed:
                try:
                    _ingest_db_and_mirror(root, db_path, mirror_db_path, force=True)
                except Exception as exc:
                    err_note = f"partial_ingest_error={type(exc).__name__}: {exc}"
                    detail = f"{detail}; {err_note}" if detail else err_note
            return {
                "status": str(parsed.get("status") or "SYNC_FAILED"),
                "exitCode": panel_rc,
                "changed": panel_changed,
                "panelChanged": panel_changed,
                "pbpChanged": False,
                "circuitTripped": False,
                "detail": detail,
            }

        # 面板先行入库（比分/积分榜/红黑榜/概率 ~30s 可见）
        _ingest_db_and_mirror(root, db_path, mirror_db_path, force=panel_changed)

        update_active_job(
            active_job_path,
            stage="pbp_prefetch",
            substep="core",
            message="等待 PBP 共享缓存下载完成",
        )
        if is_real_popen:
            last_pf_hb = time_mod.monotonic()
            while prefetch_proc.poll() is None:
                now_m = time_mod.monotonic()
                if on_heartbeat is not None and (now_m - last_pf_hb) >= hb_sec:
                    elapsed_pf = now_m - prefetch_started
                    suffix = f" | {prefetch_last_line[0][:120]}" if prefetch_last_line[0] else ""
                    on_heartbeat(f"[prefetch] elapsed={format_eta(elapsed_pf)}{suffix}")
                    last_pf_hb = now_m
                time_mod.sleep(min(1.0, max(0.05, hb_sec / 10.0)))
            prefetch_proc.wait()
            if t_pf_err is not None:
                t_pf_err.join(timeout=2.0)
            if t_pf_out is not None:
                t_pf_out.join(timeout=2.0)
            for pipe in (prefetch_proc.stdout, prefetch_proc.stderr):
                if pipe is not None:
                    try:
                        pipe.close()
                    except Exception:
                        pass
        else:
            prefetch_proc.communicate()
        prefetch_ok = prefetch_proc.returncode == 0
        prefetch_proc = None

        if target_gameday is not None and season is not None:
            cache_dir = resolve_pbp_cache_dir(root)
            pbp_pq = cache_dir / ASSET_NAME["pbp"].format(season=int(season))
            games_pq = cache_dir / ASSET_NAME["games"]
            checker = coverage_checker or check_gameday_pbp_coverage
            covered, cov_detail = checker(pbp_pq, games_pq, int(season), target_gameday)
            if covered is False:
                return {
                    "status": "PBP_INCOMPLETE",
                    "exitCode": 0,
                    "changed": panel_changed,
                    "panelChanged": panel_changed,
                    "pbpChanged": False,
                    "pbpIncomplete": True,
                    "coverageDetail": cov_detail,
                    "circuitTripped": False,
                }

        from src.sync_pbp import run_all_pbp_refresh

        pbp_res = run_all_pbp_refresh(
            root,
            offline=prefetch_ok,
            season=season,
            env=child_env,
            quiet=True,
        )
        pbp_changed = bool(pbp_res.get("changed"))
        if pbp_changed:
            _ingest_db_and_mirror(root, db_path, mirror_db_path, force=True)

        any_changed = panel_changed or pbp_changed
        pbp_exit = int(pbp_res.get("exitCode") or 0)
        if pbp_exit != 0:
            return {
                "status": str(pbp_res.get("status") or "PBP_FAILED"),
                "exitCode": pbp_exit,
                "changed": any_changed,
                "panelChanged": panel_changed,
                "pbpChanged": pbp_changed,
                "circuitTripped": False,
                "detail": _format_sync_failure_detail(
                    {"leagues": pbp_res.get("leagues") or {}}, ""
                ),
            }

        result: dict[str, Any] = {
            "status": "SYNCED" if any_changed else "NO_CHANGE",
            "exitCode": 0,
            "changed": any_changed,
            "panelChanged": panel_changed,
            "pbpChanged": pbp_changed,
            "circuitTripped": False,
        }
        if any_changed and not skip_long:
            from src.sync_long import render_all_long_reports

            raw_leagues = pbp_res.get("leagues")
            leagues_report = raw_leagues if isinstance(raw_leagues, dict) else None
            result["longReports"] = render_all_long_reports(
                root,
                leagues_report=leagues_report,
                env=child_env,
                quiet=True,
            )
        _publish_base_list_nonblocking(root, db_path)
        return result
    finally:
        if prefetch_proc is not None:
            _terminate_proc(prefetch_proc)


def run_prod_sync_pipeline(
    root: Path,
    db_path: Path,
    *,
    mirror_db_path: Path | None = None,
    lock_path: Path | None = None,
    checkpoint: str | None = None,
    skip_pbp: bool = False,
    skip_long: bool = False,
    skip_atlas: bool = False,
    staged_panel_pbp: bool = False,
    season: int | None = None,
    target_gameday: date | None = None,
    coverage_checker: Callable[[Path, Path, int, date], tuple[bool | None, str]] | None = None,
    on_heartbeat: Callable[[str], None] | None = None,
    active_job_path: Path | None = None,
) -> dict[str, Any]:
    """在子进程内执行核心同步（跳过长图）→ 立即入库 → 按需后置渲染多盟周报长图。"""
    effective_lock = lock_path or (db_path.parent / "sync.lock")
    with _file_lock(effective_lock) as locked:
        if not locked:
            return {"status": "BUSY_LOCKED", "exitCode": 0, "changed": False}

        child_env = clean_subprocess_env()
        if on_heartbeat is not None or active_job_path is not None:
            child_env["JFFL_STREAM_PROGRESS"] = "1"
        if active_job_path is not None:
            child_env[ACTIVE_JOB_ENV] = str(active_job_path)
        if staged_panel_pbp and not skip_pbp:
            with active_job_scope(active_job_path, job="auto_sync", stage="staged_panel_pbp"):
                return _run_staged_panel_pbp_pipeline(
                    root,
                    db_path,
                    mirror_db_path=mirror_db_path,
                    checkpoint=checkpoint,
                    skip_long=skip_long,
                    season=season,
                    target_gameday=target_gameday,
                    coverage_checker=coverage_checker,
                    child_env=child_env,
                    on_heartbeat=on_heartbeat,
                    active_job_path=active_job_path,
                )

        cmd = [
            sys.executable,
            "-m",
            "src.cli",
            "sync",
            "--root",
            str(root),
            "--all-leagues",
            "--allow-delayed",
            "--ignore-window",
            "--write-status",
            "--skip-long",
            "--json-only",
            "--ingest-db",
            str(db_path),
        ]
        if mirror_db_path is not None and mirror_db_path != db_path:
            cmd.extend(["--ingest-db", str(mirror_db_path)])
        if skip_pbp:
            cmd.append("--skip-pbp")
        if skip_atlas:
            cmd.append("--skip-atlas")
        if checkpoint:
            cmd.extend(["--checkpoint", checkpoint])
        with active_job_scope(active_job_path, job="auto_sync", stage="sync"):
            proc_rc, proc_out, proc_err = _exec_step_cmd(
                cmd,
                root,
                env=child_env,
                label="auto_sync",
                heartbeat_sec=_scheduler_heartbeat_sec(),
                on_heartbeat=on_heartbeat,
            )
            combined = "\n".join(part for part in (proc_out, proc_err) if part)
            parsed = _parse_sync_result(combined) or {}
            raw_cb = parsed.get("circuitBreaker")
            cb: dict[str, Any] = raw_cb if isinstance(raw_cb, dict) else {}
            if proc_rc in (4, 9) or cb.get("tripped"):
                reason = str(cb.get("reason") or parsed.get("status") or f"EXIT_{proc_rc}")
                return {
                    "status": reason,
                    "exitCode": proc_rc or 1,
                    "changed": False,
                    "circuitTripped": True,
                }

            changed = bool(parsed.get("changed"))
            if proc_rc == 0:
                _ingest_db_and_mirror(root, db_path, mirror_db_path, force=changed)
                result: dict[str, Any] = {
                    "status": str(parsed.get("status") or ("SYNCED" if changed else "NO_CHANGE")),
                    "exitCode": 0,
                    "changed": changed,
                    "circuitTripped": False,
                }
                if changed and not skip_long:
                    from src.sync_long import render_all_long_reports

                    raw_leagues = parsed.get("leagues")
                    leagues_report = raw_leagues if isinstance(raw_leagues, dict) else None
                    result["longReports"] = render_all_long_reports(
                        root,
                        leagues_report=leagues_report,
                        env=child_env,
                        quiet=True,
                    )
                _publish_base_list_nonblocking(root, db_path)
                return result

            detail = _format_sync_failure_detail(parsed, combined)
            if changed:
                try:
                    _ingest_db_and_mirror(root, db_path, mirror_db_path, force=True)
                except Exception as exc:
                    err_note = f"partial_ingest_error={type(exc).__name__}: {exc}"
                    detail = f"{detail}; {err_note}" if detail else err_note
            return {
                "status": str(parsed.get("status") or "SYNC_FAILED"),
                "exitCode": proc_rc,
                "changed": changed,
                "circuitTripped": False,
                "detail": detail,
            }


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
