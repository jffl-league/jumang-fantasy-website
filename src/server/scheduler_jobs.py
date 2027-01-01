"""自动同步调度器的各类定时任务与结果处理处理器（从 scheduler.py 拆分）。"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from src.server.scheduler_windows import (
    ATLAS_OFFPEAK_WINDOW_HOURS,
    OFFSEASON_ATLAS_WEEKDAY,
    STAT_CORRECTION_WINDOW_HOURS,
    WEEK_ROLLOVER_MAX_RETRIES,
    WEEK_ROLLOVER_RETRY_RANGE_SECONDS,
    WEEK_ROLLOVER_WINDOW_HOURS,
    compute_offpeak_atlas_utc,
    compute_probe_start_utc,
    compute_stat_correction_utc,
    compute_week_rollover_utc,
    compute_weekly_open_utc,
    format_utc_iso,
)


def handle_offpeak_atlas(
    sched: Any,
    now: datetime,
    bjt_today: date,
    *,
    in_season: bool = True,
    explicit_now_utc: datetime | None = None,
) -> str | None:
    if not in_season and bjt_today.weekday() != OFFSEASON_ATLAS_WEEKDAY:
        return None
    iso_day = bjt_today.isoformat()
    with sched._lock:
        if sched._last_atlas_sync_date == iso_day:
            return None
        atlas_utc = compute_offpeak_atlas_utc(bjt_today, season=sched.season)
        if now < atlas_utc or now >= atlas_utc + timedelta(hours=ATLAS_OFFPEAK_WINDOW_HOURS):
            return None
        sched._phase = "atlas_syncing"
        sched._last_logged_wait_key = None
        sched._last_run_detail = f"正在执行凌晨低谷期图鉴与缓存预热 ({iso_day})"
        sched._log("INFO", f"offpeak atlas sync triggered: date={iso_day}", now=now)

    try:
        res = sched._invoke_atlas()
    except Exception:
        with sched._lock:
            sched._phase = "idle"
        raise

    done_now = sched._resolve_now(explicit_now_utc)
    with sched._lock:
        status = str(res.get("status") or "OK")
        if status == "BUSY_LOCKED":
            sched._phase = "idle"
            sched._log(
                "INFO", f"offpeak atlas sync skipped (busy lock): date={iso_day}", now=done_now
            )
            return None
        sched._last_atlas_sync_date = iso_day
        sched._last_run_at = done_now
        sched._last_run_status = status
        exit_code = int(res.get("exitCode") or 0)
        fail_detail = str(res.get("detail") or "")
        if exit_code == 0:
            sched._last_run_detail = f"低谷期图鉴与缓存预热完成 ({iso_day}: {status})"
        elif fail_detail:
            sched._last_run_detail = f"低谷期图鉴预热 ({iso_day}) 异常：{fail_detail}"
        else:
            sched._last_run_detail = f"低谷期图鉴预热 ({iso_day}) 异常 ({status})"
        sched._phase = "atlas_synced"
        sched._log(
            "INFO" if exit_code == 0 else "WARN",
            f"offpeak atlas sync finished: date={iso_day} status={status} exitCode={exit_code}",
            now=done_now,
        )
        sched._save_state()
        return "atlas_synced"


def handle_thursday_stat_correction(
    sched: Any,
    now: datetime,
    et_today: date,
    *,
    explicit_now_utc: datetime | None = None,
) -> str | None:
    iso_day = et_today.isoformat()
    with sched._lock:
        if sched._last_stat_correction_date == iso_day:
            return None
        sc_utc = compute_stat_correction_utc(et_today, season=sched.season)
        if now < sc_utc or now >= sc_utc + timedelta(hours=STAT_CORRECTION_WINDOW_HOURS):
            return None
        sched._phase = "atlas_syncing"
        sched._last_logged_wait_key = None
        sched._last_run_detail = f"正在执行周四官方 Stat Corrections 补跑 ({iso_day})"
        sched._log("INFO", f"thursday stat correction sync triggered: date={iso_day}", now=now)

    try:
        res = sched._invoke_stat_correction()
    except Exception:
        with sched._lock:
            sched._phase = "idle"
        raise

    done_now = sched._resolve_now(explicit_now_utc)
    with sched._lock:
        status = str(res.get("status") or "OK")
        if status == "BUSY_LOCKED":
            sched._phase = "idle"
            sched._log(
                "INFO",
                f"thursday stat correction skipped (busy lock): date={iso_day}",
                now=done_now,
            )
            return None
        sched._last_stat_correction_date = iso_day
        sched._last_run_at = done_now
        sched._last_run_status = status
        exit_code = int(res.get("exitCode") or 0)
        fail_detail = str(res.get("detail") or "")
        if exit_code == 0:
            sched._last_run_detail = f"周四官方 Stat Corrections 补跑完成 ({iso_day}: {status})"
        elif fail_detail:
            sched._last_run_detail = f"周四 Stat Corrections 补跑 ({iso_day}) 异常：{fail_detail}"
        else:
            sched._last_run_detail = f"周四 Stat Corrections 补跑 ({iso_day}) 异常 ({status})"
        sched._phase = "stat_correction_synced"
        sched._log(
            "INFO" if exit_code == 0 else "WARN",
            f"thursday stat correction finished: date={iso_day} status={status} exitCode={exit_code}",
            now=done_now,
        )
        sched._save_state()
        return "stat_correction_synced"


def effective_rollover_utc_locked(sched: Any, rollover_date: date) -> datetime:
    if (
        sched._rollover_retry_date == rollover_date.isoformat()
        and sched._rollover_next_check_at is not None
    ):
        return sched._rollover_next_check_at
    return compute_week_rollover_utc(rollover_date, season=sched.season)


def clear_rollover_retry_locked(sched: Any) -> None:
    sched._rollover_retry_date = None
    sched._rollover_retry_attempt = 0
    sched._rollover_next_check_at = None


def schedule_rollover_retry_locked(
    sched: Any,
    now: datetime,
    rollover_date: date,
    detail: str,
    *,
    base_rollover_utc: datetime,
) -> bool:
    next_attempt = sched._rollover_retry_attempt + 1
    if next_attempt > WEEK_ROLLOVER_MAX_RETRIES:
        return False
    lo, hi = WEEK_ROLLOVER_RETRY_RANGE_SECONDS
    wait_sec = round(sched._rng.uniform(lo, hi) if hi > lo else lo)
    next_check = now + timedelta(seconds=wait_sec)
    if next_check >= base_rollover_utc + timedelta(hours=WEEK_ROLLOVER_WINDOW_HOURS):
        return False
    iso_day = rollover_date.isoformat()
    sched._rollover_retry_date = iso_day
    sched._rollover_retry_attempt = next_attempt
    sched._rollover_next_check_at = next_check
    sched._target_gameday = rollover_date
    sched._next_check_at = next_check
    sched._retry_attempt = next_attempt
    sched._phase = "retry_scheduled"
    sched._last_logged_wait_key = None
    sched._last_run_detail = f"{detail}（{round(wait_sec / 60)} 分钟后第 {next_attempt}/{WEEK_ROLLOVER_MAX_RETRIES} 次复查）"
    sched._log(
        "INFO",
        f"tuesday rollover retry scheduled: date={iso_day} attempt={next_attempt}/{WEEK_ROLLOVER_MAX_RETRIES} wait={round(wait_sec / 60)}m nextCheckAtUtc={format_utc_iso(next_check)} detail={detail}",
        now=now,
    )
    sched._save_state()
    return True


def handle_tuesday_rollover(
    sched: Any,
    now: datetime,
    et_today: date,
    *,
    explicit_now_utc: datetime | None = None,
) -> str | None:
    iso_day = et_today.isoformat()
    base_rollover_utc = compute_week_rollover_utc(et_today, season=sched.season)
    with sched._lock:
        if sched._rollover_retry_date is not None and sched._rollover_retry_date != iso_day:
            clear_rollover_retry_locked(sched)
        if sched._last_week_rollover_date == iso_day:
            return None
        effective_utc = effective_rollover_utc_locked(sched, et_today)
        if now < effective_utc:
            return None
        if now >= base_rollover_utc + timedelta(hours=WEEK_ROLLOVER_WINDOW_HOURS):
            if sched._rollover_retry_date == iso_day:
                clear_rollover_retry_locked(sched)
            return None
        sched._phase = "syncing"
        sched._target_gameday = et_today
        sched._last_logged_wait_key = None
        attempt_label = (
            f" (重试 {sched._rollover_retry_attempt}/{WEEK_ROLLOVER_MAX_RETRIES})"
            if sched._rollover_retry_attempt > 0
            else ""
        )
        sched._last_run_detail = f"正在执行周二翻周收官同步 ({iso_day}){attempt_label}"
        attempt_log = (
            f" attempt={sched._rollover_retry_attempt}/{WEEK_ROLLOVER_MAX_RETRIES}"
            if sched._rollover_retry_attempt > 0
            else ""
        )
        sched._log("INFO", f"tuesday rollover sync triggered: date={iso_day}{attempt_log}", now=now)

    try:
        res = sched._invoke_sync(
            checkpoint="F",
            skip_atlas=True,
            staged_panel_pbp=True,
        )
    except Exception:
        with sched._lock:
            sched._phase = "idle"
        raise

    done_now = sched._resolve_now(explicit_now_utc)
    status = str(res.get("status") or "OK")
    exit_code = int(res.get("exitCode") or 0)
    fail_detail = str(res.get("detail") or "")
    if res.get("circuitTripped"):
        with sched._lock:
            clear_rollover_retry_locked(sched)
            sched._apply_circuit_result(done_now, res)
            return "circuit_tripped"

    settled: bool | None = None
    settled_detail = ""
    if exit_code == 0 and status != "BUSY_LOCKED":
        try:
            settled, settled_detail = sched._rollover_settled_checker(sched.root)
        except Exception:
            settled, settled_detail = None, ""

    with sched._lock:
        sched._last_run_at = done_now
        sched._last_run_status = status
        retry_reason: str | None = None
        if exit_code == 0 and status == "BUSY_LOCKED":
            retry_reason = "周二翻周同步锁被占用 (BUSY_LOCKED)"
        elif exit_code != 0:
            retry_reason = f"周二翻周同步异常 ({fail_detail or status})"
        elif settled is False:
            retry_reason = f"ESPN 暂未完成周二结算 ({settled_detail})"

        if retry_reason is not None and schedule_rollover_retry_locked(
            sched, done_now, et_today, retry_reason, base_rollover_utc=base_rollover_utc
        ):
            return "retry_scheduled"

        clear_rollover_retry_locked(sched)
        sched._last_week_rollover_date = iso_day
        if exit_code == 0 and settled is False:
            sched._last_run_detail = (
                f"周二翻周收官同步 ({iso_day}) 复查已满但仍未结算：{settled_detail}"
            )
        elif exit_code == 0:
            sched._last_run_detail = f"周二翻周收官同步 ({iso_day})"
        elif fail_detail:
            sched._last_run_detail = f"周二翻周收官同步 ({iso_day}) 异常：{fail_detail}"
        else:
            sched._last_run_detail = f"周二翻周收官同步 ({iso_day}) 异常 ({sched._last_run_status})"
        sched._target_gameday = None
        sched._next_check_at = None
        sched._retry_attempt = 0
        sched._phase = "week_rollover"
        settled_log = f" settled=False detail={settled_detail}" if settled is False else ""
        sched._log(
            "INFO" if (exit_code == 0 and settled is not False) else "WARN",
            f"tuesday rollover sync finished: date={iso_day} status={sched._last_run_status} exitCode={res.get('exitCode')}{settled_log}",
            now=done_now,
        )
        sched._save_state()
        return "week_rollover"


def handle_weekly_open(
    sched: Any,
    now: datetime,
    gdate: date,
    *,
    explicit_now_utc: datetime | None = None,
) -> str | None:
    if gdate.weekday() != 3:  # Thursday
        return None
    iso_day = gdate.isoformat()
    with sched._lock:
        if sched._last_week_open_date == iso_day:
            return None
        open_utc = compute_weekly_open_utc(gdate, season=sched.season)
        if now < open_utc or now >= open_utc + timedelta(hours=6):
            return None
        sched._phase = "syncing"
        sched._target_gameday = gdate
        sched._last_logged_wait_key = None
        sched._last_run_detail = f"正在执行开新周轻量刷新 ({iso_day})"
        sched._log("INFO", f"weekly open sync triggered: gameday={iso_day}", now=now)

    try:
        res = sched._invoke_sync(
            checkpoint="A",
            skip_pbp=True,
            skip_long=True,
            skip_atlas=True,
        )
    except Exception:
        with sched._lock:
            sched._phase = "idle"
        raise

    done_now = sched._resolve_now(explicit_now_utc)
    with sched._lock:
        if res.get("circuitTripped"):
            sched._apply_circuit_result(done_now, res)
            return "circuit_tripped"
        sched._last_week_open_date = iso_day
        sched._last_run_at = done_now
        sched._last_run_status = str(res.get("status") or "OK")
        exit_code = int(res.get("exitCode") or 0)
        fail_detail = str(res.get("detail") or "")
        if exit_code == 0:
            sched._last_run_detail = f"开新周轻量刷新 ({iso_day})"
        elif fail_detail:
            sched._last_run_detail = f"开新周轻量刷新 ({iso_day}) 异常：{fail_detail}"
        else:
            sched._last_run_detail = f"开新周轻量刷新 ({iso_day}) 异常 ({sched._last_run_status})"
        sched._target_gameday = None
        sched._next_check_at = None
        sched._retry_attempt = 0
        sched._phase = "week_opened"
        sched._log(
            "INFO" if exit_code == 0 else "WARN",
            f"weekly open sync finished: gameday={iso_day} status={sched._last_run_status} exitCode={res.get('exitCode')}",
            now=done_now,
        )
        sched._save_state()
        return "week_opened"


def compute_extra_covered_day(
    sched: Any,
    schedule: list[tuple[date, datetime]],
    *,
    iso_day: str,
    done_now: datetime,
    pbp_pq: Path,
    games_pq: Path,
    covered: bool | None,
) -> str:
    extra_covered_day = iso_day
    for sched_day, sched_ko in schedule:
        if done_now - sched_ko > timedelta(days=4):
            continue
        sched_start = compute_probe_start_utc(sched_day, sched_ko, season=sched.season)
        if sched_start <= done_now and sched_day.isoformat() > extra_covered_day:
            if covered is True:
                s_cov, _ = sched._coverage_checker(pbp_pq, games_pq, sched.season, sched_day)
                if s_cov is False:
                    continue
            extra_covered_day = sched_day.isoformat()
    return extra_covered_day


def backoff_incomplete_pbp_locked(
    sched: Any,
    *,
    done_now: datetime,
    gdate: date,
    sync_status: str,
    probe_etag: Any,
    log_level: str,
    log_msg: str,
    backoff_msg: str,
    fallback_utc: datetime | None,
) -> str:
    sched._last_run_at = done_now
    sched._last_run_status = sync_status
    if probe_etag:
        sched._last_pbp_etag = str(probe_etag)
    sched._log(log_level, log_msg, now=done_now)
    res_state = sched._schedule_backoff(done_now, gdate, backoff_msg, fallback_utc=fallback_utc)
    sched._save_state()
    return res_state


def handle_gameday_sync_result(
    sched: Any,
    *,
    res: dict[str, Any],
    probe: dict[str, Any],
    schedule: list[tuple[date, datetime]],
    gdate: date,
    iso_day: str,
    done_now: datetime,
    fallback_utc: datetime | None,
    pbp_pq: Path,
    games_pq: Path,
) -> str:
    sync_status = str(res.get("status") or "OK")
    sync_exit = int(res.get("exitCode") or 0)
    if res.get("circuitTripped"):
        with sched._lock:
            sched._apply_circuit_result(done_now, res)
            return "circuit_tripped"

    if sync_exit == 0 and sync_status == "BUSY_LOCKED":
        with sched._lock:
            sched._last_run_at = done_now
            sched._last_run_status = sync_status
            return sched._schedule_backoff(
                done_now,
                gdate,
                "同步锁被占用 (BUSY_LOCKED)",
                fallback_utc=fallback_utc,
            )

    if sync_exit == 0 and res.get("pbpIncomplete"):
        cov_detail = str(res.get("coverageDetail") or "尚缺本日比赛 PBP")
        with sched._lock:
            return backoff_incomplete_pbp_locked(
                sched,
                done_now=done_now,
                gdate=gdate,
                sync_status=sync_status,
                probe_etag=probe.get("etag"),
                log_level="INFO",
                log_msg=(
                    f"pbp coverage incomplete (panel synced, pbp skipped): "
                    f"gameday={iso_day} status={sync_status} "
                    f"detail={cov_detail} etag={probe.get('etag') or sched._last_pbp_etag}"
                ),
                backoff_msg=f"面板已更新，nflverse 暂缺本日比赛 PBP ({cov_detail})",
                fallback_utc=fallback_utc,
            )

    if sync_exit == 0:
        covered, cov_detail = sched._coverage_checker(pbp_pq, games_pq, sched.season, gdate)
        if covered is False:
            with sched._lock:
                return backoff_incomplete_pbp_locked(
                    sched,
                    done_now=done_now,
                    gdate=gdate,
                    sync_status=sync_status,
                    probe_etag=probe.get("etag"),
                    log_level="INFO",
                    log_msg=(
                        f"pbp coverage incomplete: gameday={iso_day} status={sync_status} "
                        f"detail={cov_detail} etag={probe.get('etag') or sched._last_pbp_etag}"
                    ),
                    backoff_msg=f"nflverse 暂缺本日比赛 PBP ({cov_detail})",
                    fallback_utc=fallback_utc,
                )
        extra_covered_day = compute_extra_covered_day(
            sched,
            schedule,
            iso_day=iso_day,
            done_now=done_now,
            pbp_pq=pbp_pq,
            games_pq=games_pq,
            covered=covered,
        )
        with sched._lock:
            sched._last_run_at = done_now
            sched._last_run_status = sync_status
            sched._last_synced_gameday = extra_covered_day
            if probe.get("etag"):
                sched._last_pbp_etag = str(probe["etag"])
            sched._target_gameday = None
            sched._next_check_at = None
            sched._retry_attempt = 0
            sched._daily_fallback_date = None
            sched._phase = "synced"
            sched._last_run_detail = f"{extra_covered_day} 已随 nflverse PBP 更新同步完成"
            sched._log(
                "INFO",
                f"sync pipeline completed: gameday={extra_covered_day} status={sched._last_run_status} etag={sched._last_pbp_etag}",
                now=done_now,
            )
            sched._save_state()
            return "synced"

    if sync_status in ("PBP_FAILED", "PARTIAL_FAILED"):
        covered, cov_detail = sched._coverage_checker(pbp_pq, games_pq, sched.season, gdate)
        if covered is False:
            with sched._lock:
                fail_detail = str(res.get("detail") or "")
                return backoff_incomplete_pbp_locked(
                    sched,
                    done_now=done_now,
                    gdate=gdate,
                    sync_status=sync_status,
                    probe_etag=probe.get("etag"),
                    log_level="WARN",
                    log_msg=(
                        f"sync pipeline failed with incomplete pbp coverage: "
                        f"gameday={iso_day} status={sync_status} "
                        f"exitCode={res.get('exitCode')} coverage={cov_detail} "
                        f"etag={probe.get('etag') or sched._last_pbp_etag} detail={fail_detail}"
                    ),
                    backoff_msg=f"nflverse 暂缺本日比赛 PBP ({cov_detail})",
                    fallback_utc=fallback_utc,
                )

    with sched._lock:
        sched._last_run_at = done_now
        sched._last_run_status = sync_status
        fail_detail = str(res.get("detail") or "")
        sched._log(
            "WARN",
            f"sync pipeline failed: gameday={iso_day} status={sched._last_run_status} exitCode={res.get('exitCode')} detail={fail_detail}",
            now=done_now,
        )
        return sched._schedule_backoff(
            done_now,
            gdate,
            f"同步异常 ({sched._last_run_status})",
            fallback_utc=fallback_utc,
        )


def handle_idle_maintenance(
    sched: Any,
    *,
    now: datetime,
    now_utc: datetime | None,
    bjt_today: date,
    et_today: date,
    in_season: bool,
    has_stat_correction_day: bool,
    pending_rollover_utc: datetime | None,
    pending_stat_correction_utc: datetime | None,
) -> str:
    if has_stat_correction_day:
        sc_res = sched._handle_thursday_stat_correction(now, et_today, explicit_now_utc=now_utc)
        if sc_res is not None:
            return sc_res
    offpeak_res = sched._handle_offpeak_atlas(
        now, bjt_today, in_season=in_season, explicit_now_utc=now_utc
    )
    if offpeak_res is not None:
        return offpeak_res

    with sched._lock:
        next_idle_special = pending_rollover_utc
        idle_special_kind = "rollover"
        if pending_stat_correction_utc is not None and (
            next_idle_special is None or pending_stat_correction_utc < next_idle_special
        ):
            next_idle_special = pending_stat_correction_utc
            idle_special_kind = "stat_correction"
        if next_idle_special is not None:
            return sched._log_special_wait_locked(
                now,
                kind=idle_special_kind,
                target_day=et_today,
                next_utc=next_idle_special,
                et_today=et_today,
            )
        sched._target_gameday = None
        sched._next_check_at = None
        sched._phase = "idle"
        sched._log_wait_once(("idle", None), "INFO", "no upcoming game day, idle", now=now)
    return "idle"
