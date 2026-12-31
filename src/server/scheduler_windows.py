"""调度器赛程窗口、时间换算与 PBP/翻周覆盖判定（纯函数与只读 Parquet 检查）。"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from src.common.config import list_configured_leagues, resolve_league_context

ET_TZ = ZoneInfo("America/New_York")
BJT_TZ = ZoneInfo("Asia/Shanghai")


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
