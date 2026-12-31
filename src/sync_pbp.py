"""独立多盟 PBP 刷新器：在 core 缓存就绪后依次更新各盟胜率波动图快照。"""

from __future__ import annotations

import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from src.common.config import clean_subprocess_env, list_configured_leagues
from src.common.job_status import run_subprocess_streaming
from src.sync import parse_protocol_line, step_info

PbpRunner = Callable[[list[str], Path, dict[str, str]], tuple[int, str, str]]


def _default_pbp_runner(cmd: list[str], cwd: Path, env: dict[str, str]) -> tuple[int, str, str]:
    stream_stderr = sys.stderr.isatty() or env.get("JFFL_STREAM_PROGRESS") == "1"
    return run_subprocess_streaming(
        cmd,
        cwd,
        env=env,
        label="pbp_refresh",
        stream_stderr=stream_stderr,
        heartbeat_sec=15.0 if stream_stderr else 0.0,
        heartbeat_mode="idle",
    )


def _log_stderr(msg: str, *, quiet: bool) -> None:
    if not quiet:
        sys.stderr.write(msg + "\n")
        sys.stderr.flush()


def run_all_pbp_refresh(
    root: Path,
    *,
    offline: bool = False,
    season: int | None = None,
    runner: PbpRunner | None = None,
    env: dict[str, str] | None = None,
    quiet: bool = False,
) -> dict[str, Any]:
    """按配置顺序刷新所有已启用联盟的 PBP 快照并返回兼容 longReports 的汇总结构。"""
    active_runner = runner or _default_pbp_runner
    work_root = root.resolve()
    child_env = dict(env) if env is not None else clean_subprocess_env()

    t_all = time.monotonic()
    built: list[str] = []
    unchanged: list[str] = []
    skipped: list[str] = []
    failed: list[str] = []
    leagues_out: dict[str, dict[str, Any]] = {}
    first_error_code = 0

    for slug in list_configured_leagues(work_root, enabled_only=True):
        cmd = [
            sys.executable,
            "-m",
            "src.cli",
            "pbp",
            "--root",
            str(work_root),
            "--league",
            slug,
            "--json-only",
        ]
        if offline:
            cmd.append("--offline")
        if season is not None:
            cmd.extend(["--season", str(int(season))])

        _log_stderr(f"[PBP-BATCH] [{slug}] 开始刷新 PBP 快照...", quiet=quiet)
        t0 = time.monotonic()
        rc, out, err = active_runner(cmd, work_root, child_env)
        dur = round(time.monotonic() - t0, 2)
        parsed = parse_protocol_line(out)
        pbp_info = step_info(rc, parsed, err)
        pbp_info["durationSec"] = dur
        status = str(pbp_info.get("status") or ("BUILT" if rc == 0 else "PBP_FAILED"))

        if rc != 0:
            failed.append(slug)
            if first_error_code == 0:
                first_error_code = rc
            league_status = "PBP_FAILED"
            _log_stderr(
                f"[PBP-BATCH] [{slug}] 刷新失败 (rc={rc}, status={status}, {dur:.2f}s)",
                quiet=quiet,
            )
        elif status == "BUILT":
            built.append(slug)
            league_status = "SYNCED"
            _log_stderr(f"[PBP-BATCH] [{slug}] 快照已更新 ({dur:.2f}s)", quiet=quiet)
        elif status == "SKIP_NO_GAMES":
            skipped.append(slug)
            league_status = "NO_CHANGE"
            _log_stderr(f"[PBP-BATCH] [{slug}] 本周暂无 PBP 数据 ({dur:.2f}s)", quiet=quiet)
        else:
            unchanged.append(slug)
            league_status = "NO_CHANGE"
            _log_stderr(f"[PBP-BATCH] [{slug}] 快照无变更 ({dur:.2f}s)", quiet=quiet)

        leagues_out[slug] = {
            "status": league_status,
            "exitCode": rc,
            "changed": status == "BUILT" and rc == 0,
            "durationSec": dur,
            "steps": {"pbp": pbp_info},
        }

    total_enabled = len(leagues_out)
    if failed:
        overall_status = "PBP_FAILED" if len(failed) == total_enabled else "PARTIAL_FAILED"
        exit_code = first_error_code or 1
    elif built:
        overall_status = "BUILT"
        exit_code = 0
    elif unchanged:
        overall_status = "NO_CHANGE"
        exit_code = 0
    else:
        overall_status = "SKIPPED"
        exit_code = 0

    return {
        "status": overall_status,
        "exitCode": exit_code,
        "changed": bool(built),
        "built": built,
        "unchanged": unchanged,
        "skipped": skipped,
        "failed": failed,
        "leagues": leagues_out,
        "durationSec": round(time.monotonic() - t_all, 2),
    }
