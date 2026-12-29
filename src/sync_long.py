"""独立多盟周报长图后置渲染器：在核心数据入库完成后按盟执行 build-long.cjs。"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from src.common.config import (
    REPO_ROOT,
    clean_subprocess_env,
    get_default_league_slug,
    list_configured_leagues,
    resolve_league_context,
)
from src.common.constants import BJT
from src.common.io import configure_utf8_stdout
from src.sync import LONG_GUARD_BLOCK_TOKENS, _heartbeat_interval_sec, _long_skip_reason

LongRunner = Callable[[list[str], Path, dict[str, str]], tuple[int, str, str]]


def _default_long_runner(cmd: list[str], cwd: Path, env: dict[str, str]) -> tuple[int, str, str]:
    stream_stderr = sys.stderr.isatty() or os.environ.get("JFFL_STREAM_PROGRESS") == "1"
    hb_sec = _heartbeat_interval_sec() if stream_stderr else 0.0
    started = time.monotonic()
    stop_event = threading.Event()
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    def _heartbeat() -> None:
        wait_step = min(1.0, max(0.05, hb_sec))
        last_hb = started
        while not stop_event.wait(timeout=wait_step):
            now = time.monotonic()
            if now - last_hb >= hb_sec:
                ts = datetime.now(BJT).strftime("%H:%M:%S")
                sys.stderr.write(
                    f"[ALIVE {ts}] [long] 周报长图仍在渲染中...（已耗时 {now - started:.0f}s）\n"
                )
                sys.stderr.flush()
                last_hb = now

    t_hb: threading.Thread | None = None
    if hb_sec > 0:
        t_hb = threading.Thread(target=_heartbeat, daemon=True)
        t_hb.start()
    try:
        stdout_text, stderr_text = proc.communicate()
    finally:
        stop_event.set()
        if t_hb is not None:
            t_hb.join(timeout=1.0)
    return proc.returncode, stdout_text or "", stderr_text or ""


def _disk_long_skip_reason(data_dir: Path) -> str | None:
    """无上游 pbpStep 元数据时，根据本地快照与 league.json 周次判定是否跳过长图。"""
    snap_path = data_dir / "pbp-snapshot.json"
    manifest_path = data_dir / "pbp-manifest.json"
    if not snap_path.is_file() or not manifest_path.is_file():
        return "SKIPPED_NO_PBP"
    league_path = data_dir / "league.json"
    if not league_path.is_file():
        return None
    try:
        snap_week = json.loads(snap_path.read_text(encoding="utf-8")).get("week")
        league_week = json.loads(league_path.read_text(encoding="utf-8")).get("week")
    except Exception:
        return "SKIPPED_NO_PBP"
    if isinstance(snap_week, int) and isinstance(league_week, int) and snap_week != league_week:
        return "SKIPPED_STALE_PBP"
    return None


def _resolve_skip_reason(
    data_dir: Path,
    slug: str,
    leagues_report: dict[str, Any] | None,
) -> str | None:
    if isinstance(leagues_report, dict):
        league_entry = leagues_report.get(slug)
        if isinstance(league_entry, dict):
            pbp_step = (league_entry.get("steps") or {}).get("pbp")
            if isinstance(pbp_step, dict):
                step_reason = _long_skip_reason(data_dir, pbp_step)
                if step_reason:
                    return step_reason
    return _disk_long_skip_reason(data_dir)


def _log_stderr(msg: str, *, quiet: bool) -> None:
    if not quiet:
        sys.stderr.write(msg + "\n")
        sys.stderr.flush()


def render_all_long_reports(
    root: Path,
    *,
    leagues_report: dict[str, Any] | None = None,
    runner: LongRunner | None = None,
    env: dict[str, str] | None = None,
    quiet: bool = False,
) -> dict[str, Any]:
    """按配置顺序后置渲染所有已启用联盟的周报长图（非守卫异常降级告警不阻断）。"""
    active_runner = runner or _default_long_runner
    work_root = root.resolve()
    child_env = dict(env) if env is not None else clean_subprocess_env()
    default_slug = get_default_league_slug(work_root)
    node_bin = shutil.which("node") or "node"
    script_path = str(work_root / "preview-fusion" / "build-long.cjs")

    t_all = time.monotonic()
    built: list[str] = []
    unchanged: list[str] = []
    skipped: list[str] = []
    warnings: list[str] = []
    guard_failed: list[str] = []
    leagues_out: dict[str, dict[str, Any]] = {}

    for slug in list_configured_leagues(work_root, enabled_only=True):
        ctx = resolve_league_context(work_root, league=slug)
        skip_reason = _resolve_skip_reason(ctx.data_dir, slug, leagues_report)
        if skip_reason:
            skipped.append(slug)
            leagues_out[slug] = {"status": skip_reason, "exitCode": 0, "durationSec": 0.0}
            _log_stderr(f"[LONG] [{slug}] 跳过 ({skip_reason})", quiet=quiet)
            continue

        cmd = [node_bin, script_path, f"--root={work_root}"]
        if slug != default_slug:
            cmd.append(f"--league={slug}")

        _log_stderr(f"[LONG] [{slug}] 开始渲染周报长图...", quiet=quiet)
        t0 = time.monotonic()
        rc, out, err = active_runner(cmd, work_root, child_env)
        dur = round(time.monotonic() - t0, 2)
        info: dict[str, Any] = {"exitCode": rc, "durationSec": dur}
        if out.strip():
            info["output"] = out.strip().splitlines()[-1]
        if rc != 0 and err.strip():
            info["stderr"] = err.strip()[-500:]

        if rc != 0:
            combined = f"{err}\n{out}"
            if any(tok in combined for tok in LONG_GUARD_BLOCK_TOKENS):
                info["status"] = "LONG_GUARD_FAIL"
                guard_failed.append(slug)
                _log_stderr(
                    f"[LONG] [{slug}] 事件质量守卫阻断 (rc={rc}, {dur:.2f}s)",
                    quiet=quiet,
                )
            else:
                info["status"] = "LONG_WARN"
                info["nonBlocking"] = True
                warnings.append(slug)
                _log_stderr(
                    f"[LONG] [{slug}] 渲染异常已降级告警 (rc={rc}, {dur:.2f}s)",
                    quiet=quiet,
                )
        elif "BUILT " in out:
            info["status"] = "BUILT"
            built.append(slug)
            _log_stderr(f"[LONG] [{slug}] 构建完成 ({dur:.2f}s)", quiet=quiet)
        else:
            info["status"] = "NO_CHANGE"
            unchanged.append(slug)
            _log_stderr(f"[LONG] [{slug}] 无变更跳过 ({dur:.2f}s)", quiet=quiet)
        leagues_out[slug] = info

    if guard_failed:
        overall_status = "LONG_GUARD_FAIL"
    elif warnings:
        overall_status = "LONG_WARN"
    elif built:
        overall_status = "BUILT"
    elif unchanged:
        overall_status = "NO_CHANGE"
    else:
        overall_status = "SKIPPED"

    return {
        "status": overall_status,
        "built": built,
        "unchanged": unchanged,
        "skipped": skipped,
        "warnings": warnings,
        "guardFailed": guard_failed,
        "leagues": leagues_out,
        "durationSec": round(time.monotonic() - t_all, 2),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="独立后置渲染所有已启用联盟的周报长图")
    ap.add_argument("--root", default=str(REPO_ROOT), help="项目根目录（默认仓库根目录）")
    ap.add_argument("--json-only", action="store_true", help="仅向 stdout 输出结果 JSON")
    args = ap.parse_args(argv)

    configure_utf8_stdout()
    result = render_all_long_reports(Path(args.root), quiet=bool(args.json_only))
    sys.stdout.write("LONG_RESULT " + json.dumps(result, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    return 1 if result["guardFailed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
