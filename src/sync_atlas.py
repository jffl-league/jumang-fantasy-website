"""低谷期独立图鉴与 nflverse 缓存预热流水线（Line 4，不触碰 ESPN Cookie）。"""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from src.common.config import clean_subprocess_env
from src.common.filelock import release_lock, try_acquire_exclusive
from src.common.job_status import (
    ACTIVE_JOB_ENV,
    active_job_scope,
    format_eta,
    run_subprocess_streaming,
    update_active_job,
)
from src.db.ingest import ingest_workspace
from src.sync import _parse_atlas_output, parse_protocol_line, step_info

AtlasSubprocessRunner = Callable[[list[str], Path, dict[str, str]], tuple[int, str, str]]


@contextmanager
def _acquire_sync_lock(lock_path: Path):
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


def _atlas_heartbeat_sec() -> float:
    raw = os.environ.get("JFFL_SCHEDULER_HEARTBEAT_SEC", "").strip()
    if not raw:
        return 45.0
    try:
        val = float(raw)
    except ValueError:
        return 45.0
    return val if val > 0 else 45.0


def _default_atlas_runner(
    cmd: list[str],
    cwd: Path,
    env: dict[str, str],
    *,
    label: str = "atlas",
    on_heartbeat: Callable[[str], None] | None = None,
) -> tuple[int, str, str]:
    stream_stderr = on_heartbeat is None and (
        sys.stderr.isatty() or env.get("JFFL_STREAM_PROGRESS") == "1"
    )
    hb_sec = (
        _atlas_heartbeat_sec() if on_heartbeat is not None else (15.0 if stream_stderr else 0.0)
    )
    return run_subprocess_streaming(
        cmd,
        cwd,
        env=env,
        label=label,
        stream_stderr=stream_stderr,
        heartbeat_sec=hb_sec,
        heartbeat_mode="periodic" if on_heartbeat is not None else "idle",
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


def run_offpeak_atlas_pipeline(
    root: Path,
    db_path: Path,
    *,
    mirror_db_path: Path | None = None,
    lock_path: Path | None = None,
    season: int | None = None,
    refresh_pbp: bool = False,
    runner: AtlasSubprocessRunner | None = None,
    on_heartbeat: Callable[[str], None] | None = None,
    active_job_path: Path | None = None,
) -> dict[str, Any]:
    """在 sync.lock 下独立同步全部 atlas Parquet、增量构建图鉴并写入 SQLite。"""
    work_root = root.resolve()
    effective_lock = lock_path or (db_path.parent / "sync.lock")

    def _run_step(cmd: list[str], step_label: str, env: dict[str, str]) -> tuple[int, str, str]:
        if runner is not None:
            return runner(cmd, work_root, env)
        return _default_atlas_runner(
            cmd, work_root, env, label=step_label, on_heartbeat=on_heartbeat
        )

    with _acquire_sync_lock(effective_lock) as locked:
        if not locked:
            return {"status": "BUSY_LOCKED", "exitCode": 0, "changed": False}

        child_env = clean_subprocess_env()
        if on_heartbeat is not None or active_job_path is not None:
            child_env["JFFL_STREAM_PROGRESS"] = "1"
        if active_job_path is not None:
            child_env[ACTIVE_JOB_ENV] = str(active_job_path)

        with active_job_scope(active_job_path, job="offpeak_atlas", stage="prefetch"):
            prefetch_cmd = [
                sys.executable,
                "-m",
                "src.cli",
                "pbp",
                "--root",
                str(work_root),
                "--sync-cache-only",
                "--tables",
                "atlas",
                "--json-only",
            ]
            if season is not None:
                prefetch_cmd.extend(["--season", str(int(season))])

            t0 = time.monotonic()
            rc_pf, out_pf, err_pf = _run_step(prefetch_cmd, "atlas_prefetch", child_env)
            pf_info = step_info(rc_pf, parse_protocol_line(out_pf), err_pf)
            pf_info["durationSec"] = round(time.monotonic() - t0, 2)
            prefetch_ok = rc_pf == 0

            update_active_job(
                active_job_path, stage="atlas_build", substep="duckdb", message="构建球员图鉴产物"
            )
            atlas_cmd = [
                sys.executable,
                "-m",
                "src.cli",
                "atlas",
                "build",
                "--root",
                str(work_root),
                "--json-only",
            ]
            if season is not None:
                atlas_cmd.extend(["--season", str(int(season))])
            if prefetch_ok:
                atlas_cmd.append("--offline")

            t1 = time.monotonic()
            rc_at, out_at, err_at = _run_step(atlas_cmd, "atlas_build", child_env)
            parsed_at = _parse_atlas_output(out_at)
            atlas_info = step_info(rc_at, parsed_at, err_at)
            atlas_info["durationSec"] = round(time.monotonic() - t1, 2)

            if rc_at != 0:
                raw_detail = atlas_info.get("detail") or atlas_info.get("stderr") or ""
                return {
                    "status": "ATLAS_FAILED",
                    "exitCode": rc_at,
                    "changed": False,
                    "prefetch": pf_info,
                    "atlas": atlas_info,
                    "detail": str(raw_detail)[:200],
                }

            changed = bool(
                parsed_at
                and (parsed_at.get("changed") is True or parsed_at.get("status") == "BUILT")
            )
            atlas_status = str(
                (parsed_at or {}).get("status") or ("BUILT" if changed else "NO_CHANGE")
            )
            atlas_info["status"] = atlas_status

            pbp_refresh: dict[str, Any] | None = None
            pbp_changed = False
            if refresh_pbp and prefetch_ok:
                update_active_job(
                    active_job_path,
                    stage="stat_correction_pbp",
                    substep="all_leagues",
                    message="回刷各盟上周 PBP 快照",
                )
                try:
                    from src.sync_pbp import run_all_pbp_refresh

                    pbp_res = run_all_pbp_refresh(
                        work_root,
                        offline=True,
                        season=season,
                        env=child_env,
                        quiet=True,
                    )
                    pbp_refresh = dict(pbp_res)
                    if int(pbp_res.get("exitCode") or 0) != 0:
                        pbp_refresh["nonBlocking"] = True
                    pbp_changed = bool(pbp_res.get("changed"))
                except Exception as exc:  # noqa: BLE001 - 勘误 PBP 回刷不阻断图鉴入库
                    pbp_refresh = {
                        "status": "PBP_WARN",
                        "exitCode": 0,
                        "changed": False,
                        "nonBlocking": True,
                        "detail": f"{type(exc).__name__}: {exc}"[:200],
                    }
            elif refresh_pbp and not prefetch_ok:
                pbp_refresh = {
                    "status": "SKIPPED_PREFETCH_FAILED",
                    "exitCode": 0,
                    "changed": False,
                    "nonBlocking": True,
                }

            any_changed = changed or pbp_changed
            if any_changed or not db_path.is_file():
                ingest_workspace(work_root, db_path=db_path)
            if (
                mirror_db_path is not None
                and mirror_db_path.resolve() != db_path.resolve()
                and (any_changed or not mirror_db_path.is_file())
            ):
                ingest_workspace(work_root, db_path=mirror_db_path)

            try:
                from src.players.publish import publish_after_sync

                publish_after_sync(work_root, db_path=db_path)
            except Exception:  # noqa: BLE001 - 基础名单发布不阻断图鉴管线
                pass

            result: dict[str, Any] = {
                "status": atlas_status,
                "exitCode": 0,
                "changed": any_changed,
                "prefetch": pf_info,
                "atlas": atlas_info,
            }
            if pbp_refresh is not None:
                result["pbpRefresh"] = pbp_refresh
            return result
