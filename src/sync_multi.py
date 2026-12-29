"""多盟批量同步编排器：按 config/league.json 清单依次同步已启用联盟并单次部署。"""

from __future__ import annotations

import argparse
import contextlib
import os
import random
import tempfile
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from src.common.config import REPO_ROOT, list_configured_leagues, load_league_config
from src.common.constants import BJT
from src.common.logging import (
    append_jsonl_history,
    build_log_entry,
    compute_schedule_drift,
)
from src.common.protocol import emit_sync, say
from src.common.summary import write_summary_outputs
from src.league.manifest import write_leagues_manifest

CIRCUIT_BREAKER_STATUSES: frozenset[str] = frozenset(
    {"AUTH_FAILED", "RATE_LIMITED", "COOKIE_EXPIRED"}
)


def _detect_circuit_breaker_reason(rc: int, res: dict[str, Any]) -> str | None:
    if rc == 9:
        return "RATE_LIMITED"
    if rc == 4:
        return "AUTH_FAILED"
    top_status = str(res.get("status") or "")
    if top_status in CIRCUIT_BREAKER_STATUSES:
        return top_status
    fetch_step = (res.get("steps") or {}).get("fetch")
    if isinstance(fetch_step, dict):
        f_status = str(fetch_step.get("status") or "")
        if f_status in CIRCUIT_BREAKER_STATUSES:
            return f_status
    return None


def run_multi_sync(
    args: argparse.Namespace,
    *,
    runner: Callable[[list[str], Path], tuple[int, str, str]],
    sleep_fn: Callable[[float], None] = time.sleep,
    rng: random.Random | None = None,
    mono_clock: Callable[[], float] = time.monotonic,
) -> int:
    """按配置清单依次同步所有已启用联盟，统一刷新 leagues.json 并执行单次打包与部署。"""
    from src.sync import (
        _sync_progress,
        ingest_sync_dbs,
        run_atlas_step,
        run_deploy_step,
        run_nflverse_prefetch_step,
        run_pack_step,
        run_single_sync,
    )

    root = Path(args.root).resolve() if args.root else REPO_ROOT
    t_start = time.monotonic()
    started_dt = datetime.now(BJT)
    started_at_bjt = started_dt.isoformat(timespec="seconds")
    event_name = os.environ.get("GITHUB_EVENT_NAME", "")
    run_url = os.environ.get("RUN_URL", "")
    summary_json_arg = getattr(args, "summary_json", None)
    summary_json_path = Path(summary_json_arg).resolve() if summary_json_arg else None
    json_only = bool(getattr(args, "json_only", False))

    all_slugs = list_configured_leagues(root)
    if not all_slugs:
        payload: dict[str, Any] = {
            "status": "INVALID_CONFIG",
            "detail": "未在 config/ 中发现任何联盟配置",
            "exitCode": 2,
            "mode": "all-leagues",
            "startedAt": started_at_bjt,
            "finishedAt": datetime.now(BJT).isoformat(timespec="seconds"),
            "durationSec": round(time.monotonic() - t_start, 2),
        }
        if not json_only:
            say("[ALL] 配置错误：" + str(payload["detail"]))
        emit_sync(payload)
        return 2

    enabled_slugs = set(list_configured_leagues(root, enabled_only=True))
    leagues_report: dict[str, Any] = {}
    steps: dict[str, Any] = {}
    any_changed = False
    deployed = False
    failed_leagues: list[tuple[str, int]] = []
    active_results: list[tuple[str, int, dict[str, Any]]] = []
    dry_run = bool(getattr(args, "dry_run", False))
    skip_fetch = bool(getattr(args, "skip_fetch", False))
    skip_pbp = bool(getattr(args, "skip_pbp", False))
    skip_atlas = bool(getattr(args, "skip_atlas", False))
    need_shared_prefetch = (
        (not dry_run) and (not skip_pbp) and (len(enabled_slugs) > 1 or not skip_atlas)
    )
    prefetch_tables_mode = "atlas" if not skip_atlas else "core"
    prefetched_seasons: dict[int, bool] = {}

    def _on_before_pbp(target_season: int) -> bool:
        if not need_shared_prefetch:
            return False
        if target_season in prefetched_seasons:
            return prefetched_seasons[target_season]
        rc_nf, nf_info = run_nflverse_prefetch_step(
            root,
            args,
            runner,
            season=target_season,
            tables=prefetch_tables_mode,
        )
        steps["nflverse"] = nf_info
        ok = rc_nf == 0
        prefetched_seasons[target_season] = ok
        return ok

    jitter_min = float(getattr(args, "league_jitter_min", 0.0) or 0.0)
    jitter_max = float(getattr(args, "league_jitter_max", 0.0) or 0.0)
    jitter_rng = rng or random.Random()
    ingest_dbs = [Path(p) for p in (getattr(args, "ingest_db", None) or [])]
    circuit_breaker: dict[str, Any] = {"tripped": False, "reason": None, "league": None}
    fetched_active_count = 0
    last_post_fetch_elapsed = 0.0

    with contextlib.ExitStack() as stack:
        shared_public_file: Path | None = None
        if not dry_run and not skip_fetch:
            pub_tmp = stack.enter_context(tempfile.TemporaryDirectory(prefix="jffl-espn-pub-"))
            shared_public_file = Path(pub_tmp) / "shared-public.json"

        for slug in all_slugs:
            if slug not in enabled_slugs:
                leagues_report[slug] = {
                    "status": "SKIPPED_DISABLED",
                    "exitCode": 0,
                    "changed": False,
                }
                continue

            if circuit_breaker["tripped"]:
                leagues_report[slug] = {
                    "status": "SKIPPED_CIRCUIT_BREAKER",
                    "exitCode": 0,
                    "changed": False,
                    "reason": circuit_breaker["reason"],
                }
                continue

            if fetched_active_count > 0 and not dry_run and not skip_fetch and jitter_max > 0:
                lo = min(max(0.0, jitter_min), max(0.0, jitter_max))
                hi = max(max(0.0, jitter_min), max(0.0, jitter_max))
                target_wait = jitter_rng.uniform(lo, hi) if hi > lo else lo
                wait_sec = max(0.0, target_wait - last_post_fetch_elapsed)
                if wait_sec > 0.05:
                    if not json_only:
                        wait_msg = (
                            f"[ALL] 风控错峰：已间隔 {last_post_fetch_elapsed:.1f}s，"
                            f"补足等待 {wait_sec:.1f}s 后抓取下一盟 ({slug})..."
                        )
                        say(wait_msg)
                        _sync_progress(f"[WAIT] {wait_msg}")
                    sleep_fn(wait_sec)
                elif not json_only and target_wait > 0:
                    say(
                        f"[ALL] 风控错峰：距上次抓取已过 {last_post_fetch_elapsed:.1f}s，"
                        f"无需额外等待直接抓取下一盟 ({slug})。"
                    )

            if not json_only:
                _sync_progress(f"[SYNC] 开始同步联盟: {slug}")
            sub_vars = dict(vars(args))
            sub_vars.update(
                {
                    "league": slug,
                    "all_leagues": False,
                    "pack": False,
                    "deploy": False,
                    "summary_json": None,
                    "ingest_db": [],
                }
            )
            league_t0 = mono_clock()
            rc, res = run_single_sync(
                argparse.Namespace(**sub_vars),
                runner=runner,
                emit_protocol=False,
                write_summary=False,
                append_history=False,
                on_before_pbp=_on_before_pbp,
                shared_public_file=shared_public_file,
            )
            league_changed = bool(res.get("changed"))
            league_steps = dict(res.get("steps") or {})
            if rc == 0 and not dry_run and ingest_dbs:
                ingest_info = ingest_sync_dbs(
                    root,
                    ingest_dbs,
                    leagues=[slug],
                    include_atlas=False,
                    force=league_changed,
                    quiet=json_only,
                    label=slug,
                )
                league_steps["ingest"] = ingest_info
            league_elapsed = max(0.0, mono_clock() - league_t0)
            fetch_step = league_steps.get("fetch")
            if isinstance(fetch_step, dict):
                fetch_dur = float(fetch_step.get("durationSec") or 0.0)
                last_post_fetch_elapsed = max(0.0, league_elapsed - fetch_dur)
            else:
                last_post_fetch_elapsed = 0.0

            fetched_active_count += 1
            any_changed = any_changed or league_changed
            active_results.append((slug, rc, res))
            if rc != 0:
                failed_leagues.append((slug, rc))
            leagues_report[slug] = {
                "status": res.get("status") or ("SYNCED" if rc == 0 else "FAILED"),
                "exitCode": rc,
                "changed": league_changed,
                "durationSec": res.get("durationSec"),
                "steps": league_steps,
            }
            trip_reason = _detect_circuit_breaker_reason(rc, res)
            if trip_reason:
                circuit_breaker = {"tripped": True, "reason": trip_reason, "league": slug}
                if not json_only:
                    say(f"[ALL] 熔断触发（{slug}: {trip_reason}），立即中止剩余联盟抓取。")

    manifest_res = write_leagues_manifest(root, dry_run=dry_run)
    manifest_status = str(manifest_res.get("status") or "NO_CHANGE")
    steps["manifest"] = {
        **manifest_res,
        "exitCode": 0,
        "detail": f"{manifest_res.get('count', 0)} leagues",
    }
    if manifest_status == "BUILT":
        any_changed = True

    if not json_only:
        _sync_progress(
            f"[SYNC] [manifest] 刷新 leagues.json ({manifest_res.get('count', 0)} 个联盟)"
        )
    all_active_failed = bool(active_results) and len(failed_leagues) == len(active_results)
    all_outside_window = bool(active_results) and all(
        res.get("status") == "SKIP_OUTSIDE_WINDOW" for _, _, res in active_results
    )

    atlas_changed = False
    if not skip_atlas:
        if dry_run:
            steps["atlas"] = {"status": "SKIPPED_DRY_RUN", "exitCode": 0}
        elif all_active_failed:
            steps["atlas"] = {"status": "SKIPPED_ALL_FAILED", "exitCode": 0}
        elif all_outside_window:
            steps["atlas"] = {"status": "SKIP_OUTSIDE_WINDOW", "exitCode": 0}
        else:
            raw_arg_season = getattr(args, "season", None)
            atlas_season = (
                int(raw_arg_season)
                if raw_arg_season is not None
                else int(load_league_config(root).get("defaultSeason", 2026))
            )
            atlas_offline = (prefetch_tables_mode == "atlas") and bool(
                prefetched_seasons.get(atlas_season, False)
            )
            atlas_info, atlas_changed = run_atlas_step(root, args, runner, offline=atlas_offline)
            steps["atlas"] = atlas_info
            if atlas_changed:
                any_changed = True

    if ingest_dbs and not dry_run and not all_active_failed:
        any_missing = any(not p.is_file() for p in ingest_dbs)
        if manifest_status == "BUILT" or atlas_changed or any_missing:
            steps["ingest"] = ingest_sync_dbs(
                root,
                ingest_dbs,
                leagues=(None if any_missing else []),
                include_atlas=True,
                force=True,
                quiet=json_only,
                label="manifest/atlas",
            )

    pack_rc = 0
    deploy_rc = 0

    if getattr(args, "pack", False) and not dry_run and not all_active_failed:
        pack_rc, pack_info = run_pack_step(root, runner)
        steps["pack"] = pack_info

    if getattr(args, "deploy", False):
        if all_active_failed:
            steps["deploy"] = {"status": "SKIPPED_ALL_FAILED", "exitCode": 0}
        elif pack_rc != 0:
            steps["deploy"] = {"status": "SKIPPED_PACK_FAILED", "exitCode": 0}
        elif not (any_changed or getattr(args, "deploy_always", False) or dry_run):
            steps["deploy"] = {"status": "SKIPPED_NO_CHANGE", "exitCode": 0}
        else:
            deploy_rc, deploy_info, step_deployed = run_deploy_step(root, args, runner)
            steps["deploy"] = deploy_info
            if step_deployed:
                deployed = True

    if pack_rc != 0:
        final_status = "PACK_FAILED"
        exit_code = pack_rc
    elif deploy_rc != 0:
        final_status = "DEPLOY_FAILED"
        exit_code = deploy_rc
    elif failed_leagues:
        final_status = "SYNC_FAILED" if all_active_failed else "PARTIAL_FAILED"
        exit_code = failed_leagues[0][1]
    elif dry_run:
        final_status = "DRY_RUN"
        exit_code = 0
    elif any_changed or deployed:
        final_status = "SYNCED"
        exit_code = 0
    elif active_results and all(
        res.get("status") == "SKIP_OUTSIDE_WINDOW" for _, _, res in active_results
    ):
        final_status = "SKIP_OUTSIDE_WINDOW"
        exit_code = 0
    else:
        final_status = "NO_CHANGE"
        exit_code = 0

    default_cfg = load_league_config(root)
    drift_info = compute_schedule_drift(
        started_dt, getattr(args, "checkpoint", None), config=default_cfg
    )
    final_payload: dict[str, Any] = {
        **drift_info,
        "status": final_status,
        "exitCode": exit_code,
        "mode": "all-leagues",
        "changed": any_changed,
        "deployed": deployed,
        "leagues": leagues_report,
        "steps": steps,
        "circuitBreaker": circuit_breaker,
        "startedAt": started_at_bjt,
        "finishedAt": datetime.now(BJT).isoformat(timespec="seconds"),
        "durationSec": round(time.monotonic() - t_start, 2),
    }

    emit_sync(final_payload)
    write_summary_outputs(
        final_payload,
        summary_json_path=summary_json_path,
        event_name=event_name,
        run_url=run_url,
    )
    log_entry = build_log_entry(final_payload, trigger=event_name, run_url=run_url)
    append_jsonl_history(root / "logs" / "sync-history.jsonl", log_entry)
    return exit_code
