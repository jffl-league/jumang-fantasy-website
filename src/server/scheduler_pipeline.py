"""调度器多阶段同步管线执行器（通过门面模块解析 subprocess/ingest_workspace 以兼容单测 mock）。"""

from __future__ import annotations

import os
import subprocess as _std_subprocess
import sys
import threading
import time as time_mod
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

from src.common.config import clean_subprocess_env
from src.common.job_status import (
    ACTIVE_JOB_ENV,
    active_job_scope,
    format_eta,
    run_subprocess_streaming,
    update_active_job,
)
from src.db.ingest import ingest_workspace as _default_ingest_workspace
from src.pbp.nflverse import ASSET_NAME, resolve_pbp_cache_dir
from src.server.scheduler_state import _file_lock, _format_sync_failure_detail, _parse_sync_result
from src.server.scheduler_windows import check_gameday_pbp_coverage


def _facade() -> Any:
    return sys.modules.get("src.server.scheduler")


def _subprocess_mod() -> Any:
    mod = _facade()
    return mod.subprocess if mod is not None else _std_subprocess


def _orig_run() -> Any:
    mod = _facade()
    return mod._ORIG_SUBPROCESS_RUN if mod is not None else _std_subprocess.run


def _orig_popen() -> Any:
    mod = _facade()
    return mod._ORIG_SUBPROCESS_POPEN if mod is not None else _std_subprocess.Popen


def _ingest_fn() -> Any:
    mod = _facade()
    return mod.ingest_workspace if mod is not None else _default_ingest_workspace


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
    sp = _subprocess_mod()
    if sp.run is not _orig_run():
        proc = sp.run(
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


def _terminate_proc(proc: _std_subprocess.Popen[str] | None) -> None:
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
        _ingest_fn()(root, db_path=db_path)
    if (
        mirror_db_path is not None
        and mirror_db_path.resolve() != db_path.resolve()
        and (force or not mirror_db_path.is_file())
    ):
        _ingest_fn()(root, db_path=mirror_db_path)


def _publish_base_list_nonblocking(root: Path, db_path: Path | None = None) -> dict[str, Any]:
    """同步成功收尾的基础名单发布步骤：异常只记录状态，不影响主同步结果。"""
    try:
        from src.players.publish import publish_after_sync

        return publish_after_sync(root, db_path=db_path)
    except Exception as err:  # noqa: BLE001 - 发布步骤永不阻断同步
        return {"status": "failed", "reason": f"hook_exception:{type(err).__name__}"}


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

    prefetch_proc: _std_subprocess.Popen[str] | None = None
    hb_sec = _scheduler_heartbeat_sec()
    prefetch_last_line = [""]
    prefetch_started = time_mod.monotonic()

    def _drain_prefetch_stderr(proc: _std_subprocess.Popen[str]) -> None:
        if proc.stderr is None:
            return
        for line in proc.stderr:
            stripped = line.strip()
            if stripped:
                prefetch_last_line[0] = stripped

    def _drain_prefetch_stdout(proc: _std_subprocess.Popen[str], bucket: list[str]) -> None:
        if proc.stdout is None:
            return
        bucket.append(proc.stdout.read())

    prefetch_stdout: list[str] = []
    t_pf_err: threading.Thread | None = None
    t_pf_out: threading.Thread | None = None
    sp = _subprocess_mod()
    is_real_popen = sp.Popen is _orig_popen()
    try:
        prefetch_proc = sp.Popen(
            prefetch_cmd,
            cwd=str(root),
            env=child_env,
            stdout=sp.PIPE,
            stderr=sp.PIPE,
            text=True,
        )
        assert prefetch_proc is not None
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
        assert prefetch_proc is not None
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
