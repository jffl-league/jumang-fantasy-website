"""运行态心跳快照（active-job.json）、ETA 格式化与流式子进程心跳执行器。"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from src.common.constants import BJT
from src.common.io import atomic_write, configure_utf8_stdout
from src.common.logging import collect_runtime_secrets, sanitize_value
from src.common.time_fmt import parse_iso_utc as _parse_iso_utc

ACTIVE_JOB_ENV = "JFFL_ACTIVE_JOB_FILE"
DEFAULT_STALL_THRESHOLD_SEC = 90.0

_JOB_LOCK = threading.Lock()
_LAST_UPDATE_MONO: dict[str, float] = {}


def resolve_active_job_path(path: Path | None = None) -> Path | None:
    """解析 active-job.json 路径：显式参数 > JFFL_ACTIVE_JOB_FILE（均空则不落盘）。"""
    if path is not None:
        return Path(path)
    raw = os.environ.get(ACTIVE_JOB_ENV, "").strip()
    return Path(raw) if raw else None


def format_eta(sec: float | None) -> str:
    """纯函数：格式化剩余时间估算。"""
    if sec is None or sec < 0 or sec != sec:  # NaN guard
        return "-"
    total = int(round(sec))
    if total < 60:
        return f"{total}s"
    if total < 3600:
        return f"{total // 60}m{total % 60:02d}s"
    return f"{total // 3600}h{(total % 3600) // 60:02d}m"


def _is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _read_active_job_unlocked(target: Path) -> dict[str, Any]:
    if not target.is_file():
        return {}
    try:
        data = json.loads(target.read_text(encoding="utf-8", errors="replace"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def update_active_job(
    path: Path | None = None,
    *,
    job: str | None = None,
    stage: str | None = None,
    substep: str | None = None,
    route: str | None = None,
    bytes_done: int | None = None,
    bytes_total: int | None = None,
    speed_kbps: float | None = None,
    inst_speed_kbps: float | None = None,
    eta_sec: float | None = None,
    message: str | None = None,
    min_interval_sec: float = 0.0,
    now_utc: datetime | None = None,
) -> dict[str, Any] | None:
    """线程安全且非阻断地更新运行态心跳快照 active-job.json。"""
    target = resolve_active_job_path(path)
    if target is None:
        return None
    key = str(target)
    mono = time.monotonic()
    with _JOB_LOCK:
        if min_interval_sec > 0:
            prev_mono = _LAST_UPDATE_MONO.get(key)
            if prev_mono is not None and (mono - prev_mono) < min_interval_sec:
                return None
        try:
            ref_utc = now_utc or datetime.now(UTC)
            ref_utc = (
                ref_utc.replace(tzinfo=UTC) if ref_utc.tzinfo is None else ref_utc.astimezone(UTC)
            )
            ref_bjt = ref_utc.astimezone(BJT)
            prev = _read_active_job_unlocked(target)
            prev_pid = prev.get("pid")
            prev_pid_alive = (
                isinstance(prev_pid, int)
                and not isinstance(prev_pid, bool)
                and (prev_pid == os.getpid() or _is_pid_alive(prev_pid))
            )
            is_prev_running = prev.get("status") == "running" and prev_pid_alive
            started_utc = (
                str(prev.get("startedAtUtc"))
                if is_prev_running and prev.get("startedAtUtc")
                else ref_utc.isoformat(timespec="seconds")
            )
            doc: dict[str, Any] = {
                "schemaVersion": 1,
                "status": "running",
                "pid": os.getpid(),
                "job": job
                if job is not None
                else (str(prev.get("job") or "") if is_prev_running else ""),
                "stage": stage
                if stage is not None
                else (str(prev.get("stage") or "") if is_prev_running else ""),
                "substep": substep
                if substep is not None
                else (str(prev.get("substep") or "") if is_prev_running else ""),
                "route": route
                if route is not None
                else (str(prev.get("route") or "") if is_prev_running else ""),
                "bytesDone": bytes_done
                if bytes_done is not None
                else (prev.get("bytesDone") if is_prev_running else None),
                "bytesTotal": bytes_total
                if bytes_total is not None
                else (prev.get("bytesTotal") if is_prev_running else None),
                "speedKBps": round(speed_kbps, 2)
                if speed_kbps is not None
                else (prev.get("speedKBps") if is_prev_running else None),
                "instSpeedKBps": round(inst_speed_kbps, 2)
                if inst_speed_kbps is not None
                else (prev.get("instSpeedKBps") if is_prev_running else None),
                "etaSec": round(eta_sec, 1)
                if eta_sec is not None
                else (prev.get("etaSec") if is_prev_running else None),
                "message": message
                if message is not None
                else (str(prev.get("message") or "") if is_prev_running else ""),
                "startedAtUtc": started_utc,
                "updatedAtUtc": ref_utc.isoformat(timespec="seconds"),
                "updatedAtBjt": ref_bjt.isoformat(timespec="seconds"),
            }
            cleaned: dict[str, Any] = sanitize_value(doc, collect_runtime_secrets())
            target.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(
                target,
                json.dumps(cleaned, ensure_ascii=False, indent=2) + "\n",
                validate_json=True,
            )
            _LAST_UPDATE_MONO[key] = mono
            return cleaned
        except Exception:
            return None


def clear_active_job(
    path: Path | None = None,
    *,
    last_status: str = "idle",
    message: str = "",
    now_utc: datetime | None = None,
) -> None:
    """任务结束时将 active-job.json 归位为 idle。"""
    target = resolve_active_job_path(path)
    if target is None:
        return
    key = str(target)
    with _JOB_LOCK:
        try:
            ref_utc = now_utc or datetime.now(UTC)
            ref_utc = (
                ref_utc.replace(tzinfo=UTC) if ref_utc.tzinfo is None else ref_utc.astimezone(UTC)
            )
            ref_bjt = ref_utc.astimezone(BJT)
            prev = _read_active_job_unlocked(target)
            doc: dict[str, Any] = {
                "schemaVersion": 1,
                "status": "idle",
                "lastJob": str(prev.get("job") or prev.get("lastJob") or ""),
                "lastStatus": last_status,
                "message": message,
                "finishedAtUtc": ref_utc.isoformat(timespec="seconds"),
                "updatedAtUtc": ref_utc.isoformat(timespec="seconds"),
                "updatedAtBjt": ref_bjt.isoformat(timespec="seconds"),
            }
            cleaned = sanitize_value(doc, collect_runtime_secrets())
            target.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(
                target,
                json.dumps(cleaned, ensure_ascii=False, indent=2) + "\n",
                validate_json=True,
            )
            _LAST_UPDATE_MONO.pop(key, None)
        except Exception:
            pass


@contextmanager
def active_job_scope(
    path: Path | None,
    *,
    job: str,
    stage: str = "",
) -> Iterator[None]:
    """上下文管理器：进入时写 running，退出时自动归位 idle。"""
    target = resolve_active_job_path(path)
    if target is None:
        yield
        return
    update_active_job(target, job=job, stage=stage, message=f"{job} started")
    last_status = "completed"
    try:
        yield
    except Exception as exc:
        last_status = f"error:{type(exc).__name__}"
        raise
    finally:
        clear_active_job(target, last_status=last_status)


def assess_active_job(
    doc: Mapping[str, Any] | None,
    *,
    now_utc: datetime | None = None,
    stall_threshold_sec: float = DEFAULT_STALL_THRESHOLD_SEC,
    pid_alive_fn: Callable[[int], bool] | None = None,
    tz: Any = None,
) -> dict[str, Any]:
    """纯函数：评估 active-job.json 当前状态，识别 running / stalled / orphan / idle。"""
    from src.common.time_fmt import format_local_timestamp, resolve_display_tz

    target_tz = tz if tz is not None else resolve_display_tz()[0]
    if not doc or not isinstance(doc, Mapping) or doc.get("status") != "running":
        last_job = str((doc or {}).get("lastJob") or "")
        last_status = str((doc or {}).get("lastStatus") or "idle")
        finished = str((doc or {}).get("finishedAtUtc") or "")
        summary = "空闲（无运行中任务）"
        if last_job:
            summary += f" | 上次: {last_job} ({last_status})"
            if finished:
                fin_local = format_local_timestamp(
                    finished, tz=target_tz, include_seconds=True, include_tz=True, fallback=finished
                )
                summary += f" @ {fin_local}"
        return {
            "state": "idle",
            "elapsedSec": None,
            "ageSinceUpdateSec": None,
            "pidAlive": None,
            "summary": summary,
        }

    ref_utc = now_utc or datetime.now(UTC)
    ref_utc = ref_utc.replace(tzinfo=UTC) if ref_utc.tzinfo is None else ref_utc.astimezone(UTC)
    started = _parse_iso_utc(doc.get("startedAtUtc"))
    updated = _parse_iso_utc(doc.get("updatedAtUtc"))
    elapsed_sec = max(0.0, (ref_utc - started).total_seconds()) if started else None
    age_sec = max(0.0, (ref_utc - updated).total_seconds()) if updated else None

    raw_pid = doc.get("pid")
    pid = int(raw_pid) if isinstance(raw_pid, int) and not isinstance(raw_pid, bool) else 0
    checker = pid_alive_fn or _is_pid_alive
    pid_alive = checker(pid) if pid > 0 else None

    if pid_alive is False:
        state = "orphan"
        tag = "[EXITED/ORPHAN]"
    elif age_sec is not None and age_sec > stall_threshold_sec:
        state = "stalled"
        tag = "[STALLED?]"
    else:
        state = "running"
        tag = "[RUNNING]"

    parts = [tag, str(doc.get("job") or "job")]
    if doc.get("stage"):
        parts.append(f"stage={doc['stage']}")
    if doc.get("substep"):
        parts.append(f"sub={doc['substep']}")
    if doc.get("route"):
        parts.append(f"route={doc['route']}")
    if elapsed_sec is not None:
        parts.append(f"elapsed={format_eta(elapsed_sec)}")
    if age_sec is not None:
        parts.append(f"hb_age={int(round(age_sec))}s")

    b_done = doc.get("bytesDone")
    b_tot = doc.get("bytesTotal")
    if isinstance(b_done, int) and isinstance(b_tot, int) and b_tot > 0:
        pct = min(100.0, b_done * 100.0 / b_tot)
        parts.append(f"{b_done / (1024 * 1024):.2f}/{b_tot / (1024 * 1024):.2f}MB ({pct:.0f}%)")
    elif isinstance(b_done, int) and b_done > 0:
        parts.append(f"{b_done / 1024:.1f}KB")

    spd = doc.get("instSpeedKBps") or doc.get("speedKBps")
    if isinstance(spd, (int, float)) and spd > 0:
        parts.append(f"{spd:.0f}KB/s")
    eta = doc.get("etaSec")
    if isinstance(eta, (int, float)) and eta >= 0:
        parts.append(f"ETA={format_eta(float(eta))}")

    msg = str(doc.get("message") or "").strip()
    if msg:
        parts.append(f"| {msg[:120]}")

    return {
        "state": state,
        "elapsedSec": round(elapsed_sec, 1) if elapsed_sec is not None else None,
        "ageSinceUpdateSec": round(age_sec, 1) if age_sec is not None else None,
        "pidAlive": pid_alive,
        "summary": " ".join(parts),
    }


def run_subprocess_streaming(
    cmd: Sequence[str],
    cwd: Path,
    *,
    env: Mapping[str, str] | None = None,
    label: str = "",
    timeout: float | None = None,
    stream_stderr: bool = False,
    heartbeat_sec: float = 0.0,
    heartbeat_mode: Literal["idle", "periodic"] = "idle",
    on_stderr_line: Callable[[str], None] | None = None,
    on_heartbeat: Callable[[float, str], None] | None = None,
) -> tuple[int, str, str]:
    """流式执行子进程：不阻塞 stderr 管道、支持 idle/periodic 心跳与硬超时。"""
    cmd_list = [str(c) for c in cmd]
    tag = label or (Path(cmd_list[0]).name if cmd_list else "cmd")
    started = time.monotonic()
    last_activity = [started]
    last_hb = [started]
    last_line = [""]
    stop_event = threading.Event()
    stderr_lines: list[str] = []
    stdout_chunks: list[str] = []
    timed_out = [False]

    proc = subprocess.Popen(
        cmd_list,
        cwd=str(cwd),
        env=dict(env) if env is not None else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    def _pump_stdout() -> None:
        if proc.stdout is None:
            return
        stdout_chunks.append(proc.stdout.read())

    def _pump_stderr() -> None:
        if proc.stderr is None:
            return
        for line in proc.stderr:
            stderr_lines.append(line)
            last_activity[0] = time.monotonic()
            stripped = line.strip()
            if stripped:
                last_line[0] = stripped
            if stream_stderr:
                sys.stderr.write(line)
                sys.stderr.flush()
            if on_stderr_line is not None and stripped:
                try:
                    on_stderr_line(stripped)
                except Exception:
                    pass

    def _heartbeat() -> None:
        wait_step = min(1.0, max(0.05, heartbeat_sec))
        while not stop_event.wait(timeout=wait_step):
            now = time.monotonic()
            ref = last_hb[0] if heartbeat_mode == "periodic" else last_activity[0]
            if now - ref >= heartbeat_sec:
                elapsed = now - started
                last_hb[0] = now
                if heartbeat_mode == "idle":
                    last_activity[0] = now
                if on_heartbeat is not None:
                    try:
                        on_heartbeat(elapsed, last_line[0])
                    except Exception:
                        pass
                elif stream_stderr:
                    from src.common.time_fmt import resolve_display_tz

                    local_tz, _, _ = resolve_display_tz()
                    ts = datetime.now(local_tz).strftime("%H:%M:%S")
                    suffix = f" | {last_line[0][:100]}" if last_line[0] else ""
                    sys.stderr.write(
                        f"[ALIVE {ts}] {tag} 仍在运行中...（已耗时 {elapsed:.0f}s）{suffix}\n"
                    )
                    sys.stderr.flush()

    t_out = threading.Thread(target=_pump_stdout, daemon=True)
    t_err = threading.Thread(target=_pump_stderr, daemon=True)
    t_out.start()
    t_err.start()
    t_hb: threading.Thread | None = None
    if heartbeat_sec > 0 and (on_heartbeat is not None or stream_stderr):
        t_hb = threading.Thread(target=_heartbeat, daemon=True)
        t_hb.start()

    try:
        try:
            rc = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out[0] = True
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
            rc = 124
    finally:
        stop_event.set()
        if t_hb is not None:
            t_hb.join(timeout=2.0)
        t_out.join(timeout=5.0)
        t_err.join(timeout=5.0)
        for pipe in (proc.stdout, proc.stderr):
            if pipe is not None:
                try:
                    pipe.close()
                except Exception:
                    pass

    if timed_out[0]:
        return 124, "".join(stdout_chunks), f"{tag} timed out after {timeout:.0f}s"
    return rc, "".join(stdout_chunks), "".join(stderr_lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="检查 active-job.json 当前任务心跳状态")
    ap.add_argument("--file", required=True, help="active-job.json 路径")
    ap.add_argument(
        "--stall-sec",
        type=float,
        default=DEFAULT_STALL_THRESHOLD_SEC,
        help="超过该秒数未刷新标记为 [STALLED?]（默认 90s）",
    )
    ap.add_argument(
        "--tz",
        default=None,
        help="展示时区（IANA 名称，如 America/Los_Angeles；默认跟随 TZ 环境变量或系统时区）",
    )
    ap.add_argument("--json", action="store_true", help="输出 JSON 格式评估结果")
    args = ap.parse_args(argv)
    from src.common.time_fmt import resolve_display_tz

    configure_utf8_stdout()
    target_tz, _, _ = resolve_display_tz(args.tz)
    target = Path(args.file)
    doc = _read_active_job_unlocked(target) if target.is_file() else None
    result = assess_active_job(doc, stall_threshold_sec=args.stall_sec, tz=target_tz)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(result["summary"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
