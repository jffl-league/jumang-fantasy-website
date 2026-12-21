"""多盟批量同步编排器：按 config/league.json 清单依次同步已启用联盟并单次部署。"""

from __future__ import annotations

import argparse
import json
import os
import random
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
) -> int:
    """按配置清单依次同步所有已启用联盟，统一刷新 leagues.json 并执行单次打包与部署。"""
    from src.sync import cli_cmd, parse_protocol_line, run_single_sync, step_info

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
    jitter_min = float(getattr(args, "league_jitter_min", 0.0) or 0.0)
    jitter_max = float(getattr(args, "league_jitter_max", 0.0) or 0.0)
    jitter_rng = rng or random.Random()
    circuit_breaker: dict[str, Any] = {"tripped": False, "reason": None, "league": None}
    fetched_active_count = 0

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

        if fetched_active_count > 0 and not dry_run and jitter_max > 0:
            lo = min(max(0.0, jitter_min), max(0.0, jitter_max))
            hi = max(max(0.0, jitter_min), max(0.0, jitter_max))
            wait_sec = jitter_rng.uniform(lo, hi) if hi > lo else lo
            if wait_sec > 0:
                if not json_only:
                    say(f"[ALL] 风控错峰：等待 {wait_sec:.1f}s 后抓取下一盟 ({slug})...")
                sleep_fn(wait_sec)

        sub_vars = dict(vars(args))
        sub_vars.update(
            {
                "league": slug,
                "all_leagues": False,
                "pack": False,
                "deploy": False,
                "summary_json": None,
            }
        )
        rc, res = run_single_sync(
            argparse.Namespace(**sub_vars),
            runner=runner,
            emit_protocol=False,
            write_summary=False,
            append_history=False,
        )
        fetched_active_count += 1
        league_changed = bool(res.get("changed"))
        any_changed = any_changed or league_changed
        active_results.append((slug, rc, res))
        if rc != 0:
            failed_leagues.append((slug, rc))
        leagues_report[slug] = {
            "status": res.get("status") or ("SYNCED" if rc == 0 else "FAILED"),
            "exitCode": rc,
            "changed": league_changed,
            "durationSec": res.get("durationSec"),
            "steps": res.get("steps") or {},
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

    all_active_failed = bool(active_results) and len(failed_leagues) == len(active_results)
    pack_rc = 0
    deploy_rc = 0

    if getattr(args, "pack", False) and not dry_run and not all_active_failed:
        pack_cmd = cli_cmd("pack", "--root", str(root))
        t0 = time.monotonic()
        rc, out, err = runner(pack_cmd, REPO_ROOT)
        pack_info: dict[str, Any] = {
            "exitCode": rc,
            "durationSec": round(time.monotonic() - t0, 2),
        }
        if out.strip():
            try:
                pack_info.update(json.loads(out.splitlines()[0]))
            except json.JSONDecodeError:
                pack_info["stdout"] = out.splitlines()[0]
        if rc != 0 and err.strip():
            pack_info["stderr"] = err.strip()[-500:]
        steps["pack"] = pack_info
        pack_rc = rc

    if getattr(args, "deploy", False):
        if all_active_failed:
            steps["deploy"] = {"status": "SKIPPED_ALL_FAILED", "exitCode": 0}
        elif pack_rc != 0:
            steps["deploy"] = {"status": "SKIPPED_PACK_FAILED", "exitCode": 0}
        elif not (any_changed or getattr(args, "deploy_always", False) or dry_run):
            steps["deploy"] = {"status": "SKIPPED_NO_CHANGE", "exitCode": 0}
        else:
            deploy_cmd = cli_cmd("deploy", "--root", str(root))
            if getattr(args, "project", None):
                deploy_cmd.extend(["--project", str(args.project)])
            if getattr(args, "env", None):
                deploy_cmd.extend(["--env", str(args.env)])
            if getattr(args, "area", None):
                deploy_cmd.extend(["--area", str(args.area)])
            if dry_run:
                deploy_cmd.append("--dry-run")
            if json_only:
                deploy_cmd.append("--json-only")

            t0 = time.monotonic()
            rc, out, err = runner(deploy_cmd, REPO_ROOT)
            parsed = parse_protocol_line(out)
            steps["deploy"] = step_info(rc, parsed, err)
            steps["deploy"]["durationSec"] = round(time.monotonic() - t0, 2)
            deploy_rc = rc
            if (parsed or {}).get("status") == "DEPLOYED":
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
