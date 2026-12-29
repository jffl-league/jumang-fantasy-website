"""JFFL 全流程串联编排器：fetch → build → pbp → long → pack / deploy。"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from src.common.config import REPO_ROOT, clean_subprocess_env, resolve_league_context
from src.common.constants import BJT
from src.common.io import configure_utf8_stdout
from src.common.logging import (
    append_jsonl_history,
    build_log_entry,
    compute_schedule_drift,
    update_sync_status_file,
)
from src.common.protocol import emit_sync, say
from src.common.summary import write_summary_outputs

CHECKPOINT_TAGS = ("A", "B", "C", "D", "E", "F")
LONG_GUARD_BLOCK_TOKENS: tuple[str, ...] = ("事件质量守卫",)


def parse_protocol_line(stdout: str, prefix: str = "SYNC_RESULT ") -> dict[str, Any] | None:
    """从子进程输出中提取最后一条 SYNC_RESULT JSON。"""
    for line in reversed(stdout.splitlines()):
        if line.startswith(prefix):
            raw = line[len(prefix) :].strip()
            try:
                parsed = json.loads(raw)
                return parsed if isinstance(parsed, dict) else None
            except json.JSONDecodeError:
                return None
    return None


def _sync_progress(msg: str) -> None:
    """向 stderr 实时打印流水线进度（绝不污染 stdout SYNC_RESULT 协议）。"""
    sys.stderr.write(msg + "\n")
    sys.stderr.flush()


def _describe_step_cmd(cmd: list[str]) -> str:
    """从子命令参数提取简洁可读的步骤标签，供心跳提示使用。"""
    league: str | None = None
    for idx, token in enumerate(cmd):
        if token == "--league" and idx + 1 < len(cmd):
            league = cmd[idx + 1]
            break
        if token.startswith("--league="):
            league = token.split("=", 1)[1]
            break
    label = "step"
    if len(cmd) >= 4 and cmd[1] == "-m" and cmd[2] == "src.cli":
        sub = cmd[3]
        if sub == "atlas" and len(cmd) >= 5:
            label = f"atlas {cmd[4]}"
        elif sub == "db" and len(cmd) >= 5:
            label = f"db {cmd[4]}"
        else:
            label = sub
    elif any("build-long.cjs" in part for part in cmd):
        label = "build-long.cjs"
    elif cmd:
        label = Path(cmd[0]).name
    return f"{label} [{league}]" if league else label


def _heartbeat_interval_sec() -> float:
    raw = os.environ.get("JFFL_HEARTBEAT_SEC")
    if raw is None or not raw.strip():
        return 10.0
    try:
        return float(raw.strip())
    except ValueError:
        return 10.0


def default_step_runner(cmd: list[str], cwd: Path) -> tuple[int, str, str]:
    """执行子命令并返回 (returncode, stdout, stderr)；交互终端或显式开关下实时透传 stderr 与心跳。"""
    stream_stderr = sys.stderr.isatty() or os.environ.get("JFFL_STREAM_PROGRESS") == "1"
    hb_sec = _heartbeat_interval_sec() if stream_stderr else 0.0
    label = _describe_step_cmd(cmd)
    started = time.monotonic()
    last_activity = [started]
    stop_event = threading.Event()

    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        env=clean_subprocess_env(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    stderr_lines: list[str] = []

    def _pump_stderr() -> None:
        if proc.stderr is None:
            return
        for line in proc.stderr:
            stderr_lines.append(line)
            last_activity[0] = time.monotonic()
            if stream_stderr:
                sys.stderr.write(line)
                sys.stderr.flush()

    def _heartbeat() -> None:
        wait_step = min(1.0, max(0.05, hb_sec))
        while not stop_event.wait(timeout=wait_step):
            now = time.monotonic()
            if now - last_activity[0] >= hb_sec:
                ts = datetime.now(BJT).strftime("%H:%M:%S")
                elapsed = now - started
                sys.stderr.write(f"[ALIVE {ts}] {label} 仍在运行中...（已耗时 {elapsed:.0f}s）\n")
                sys.stderr.flush()
                last_activity[0] = now

    t_err = threading.Thread(target=_pump_stderr, daemon=True)
    t_err.start()
    t_hb: threading.Thread | None = None
    if hb_sec > 0:
        t_hb = threading.Thread(target=_heartbeat, daemon=True)
        t_hb.start()
    try:
        stdout_text = proc.stdout.read() if proc.stdout is not None else ""
        t_err.join()
        rc = proc.wait()
    finally:
        stop_event.set()
        if t_hb is not None:
            t_hb.join(timeout=1.0)
    return rc, stdout_text or "", "".join(stderr_lines)


def ingest_sync_dbs(
    root: Path,
    db_paths: Sequence[Path],
    *,
    leagues: Sequence[str] | None = None,
    include_atlas: bool = True,
    force: bool = False,
    quiet: bool = False,
    label: str = "",
) -> dict[str, Any]:
    """将指定联盟（或共享文档/图鉴）幂等写入一个或多个 SQLite 数据库。"""
    from src.db.ingest import ingest_workspace

    deduped: list[Path] = []
    seen: set[Path] = set()
    for raw_path in db_paths:
        resolved = raw_path.resolve()
        if resolved not in seen:
            seen.add(resolved)
            deduped.append(resolved)

    t0 = time.monotonic()
    updated: list[str] = []
    skipped: list[str] = []
    errors: dict[str, str] = {}
    tag = f"[{label}] " if label else ""

    for db_path in deduped:
        if not force and db_path.is_file():
            skipped.append(db_path.name)
            continue
        try:
            ingest_workspace(
                root,
                db_path=db_path,
                leagues=leagues,
                include_atlas=include_atlas,
            )
            updated.append(db_path.name)
        except Exception as exc:
            errors[db_path.name] = f"{type(exc).__name__}: {exc}"

    dur = round(time.monotonic() - t0, 2)
    if errors:
        status = "INGEST_WARN"
        if not quiet:
            _sync_progress(f"[WARN] {tag}数据库入库部分失败 ({dur:.2f}s): {errors}")
    elif updated:
        status = "INGESTED"
        if not quiet:
            _sync_progress(
                f"[SYNC] {tag}已立即写入数据库 ({', '.join(updated)}, {dur:.2f}s)，前台立即可见"
            )
    else:
        status = "NO_CHANGE"
        if not quiet:
            _sync_progress(f"[SYNC] {tag}无变更且数据库已存在，跳过入库 ({', '.join(skipped)})")

    result: dict[str, Any] = {
        "status": status,
        "exitCode": 0 if not errors else 1,
        "updated": updated,
        "skipped": skipped,
        "durationSec": dur,
    }
    if errors:
        result["errors"] = errors
    return result


def cli_cmd(subcmd: str, *extra: str) -> list[str]:
    return [sys.executable, "-m", "src.cli", subcmd, *extra]


def _long_skip_reason(data_dir: Path, pbp_step: dict[str, Any]) -> str | None:
    """在当前周尚无 PBP 数据时跳过长图，避免新盟或跨周赛前触发无效 BUILD_FAIL。"""
    if pbp_step.get("status") != "SKIP_NO_GAMES":
        return None
    snap_path = data_dir / "pbp-snapshot.json"
    manifest_path = data_dir / "pbp-manifest.json"
    if not snap_path.is_file() or not manifest_path.is_file():
        return "SKIPPED_NO_PBP"
    target_week = pbp_step.get("week")
    if isinstance(target_week, int):
        try:
            snap_data = json.loads(snap_path.read_text(encoding="utf-8"))
        except Exception:
            return "SKIPPED_NO_PBP"
        snap_week = snap_data.get("week") if isinstance(snap_data, dict) else None
        if isinstance(snap_week, int) and snap_week != target_week:
            return "SKIPPED_STALE_PBP"
    return None


def step_info(rc: int, parsed: dict[str, Any] | None, stderr: str) -> dict[str, Any]:
    info: dict[str, Any] = dict(parsed or {})
    info.setdefault("exitCode", rc)
    if rc != 0 and stderr.strip() and "detail" not in info:
        info["stderr"] = stderr.strip()[-500:]
    return info


def _parse_atlas_output(out: str) -> dict[str, Any] | None:
    parsed = parse_protocol_line(out, prefix="ATLAS_BUILD_RESULT ")
    if parsed is not None:
        return parsed
    lines = [line.strip() for line in out.splitlines() if line.strip()]
    if not lines:
        return None
    try:
        candidate = json.loads(lines[-1])
        return candidate if isinstance(candidate, dict) else None
    except json.JSONDecodeError:
        return None


def run_nflverse_prefetch_step(
    root: Path,
    args: argparse.Namespace,
    runner: Callable[[list[str], Path], tuple[int, str, str]],
    *,
    season: int,
    tables: str,
) -> tuple[int, dict[str, Any]]:
    """执行单次共享 nflverse parquet 前置同步（不透传 --force 以保留 ETag 与 404 冷却）。"""
    cmd = cli_cmd(
        "pbp",
        "--root",
        str(root),
        "--sync-cache-only",
        "--tables",
        tables,
        "--season",
        str(season),
    )
    if getattr(args, "json_only", False):
        cmd.append("--json-only")

    t0 = time.monotonic()
    if not getattr(args, "json_only", False):
        _sync_progress(f"[SYNC] [nflverse] 前置同步共享缓存 ({tables}, season={season})...")
    rc, out, err = runner(cmd, REPO_ROOT)
    dur = round(time.monotonic() - t0, 2)
    parsed = parse_protocol_line(out)
    info = step_info(rc, parsed, err)
    info["durationSec"] = dur
    info.setdefault("season", season)
    info.setdefault("tables", tables)
    if rc != 0:
        info["nonBlocking"] = True
        if not getattr(args, "json_only", False):
            say(f"[ALL] nflverse 前置同步失败（exitCode={rc}），下游将自动回退各自在线检查。")
    elif not getattr(args, "json_only", False):
        _sync_progress(
            f"[SYNC] [nflverse] 前置同步完成 status={info.get('status', 'OK')} ({dur:.2f}s)"
        )
    return rc, info


def run_atlas_step(
    root: Path,
    args: argparse.Namespace,
    runner: Callable[[list[str], Path], tuple[int, str, str]],
    *,
    offline: bool = False,
) -> tuple[dict[str, Any], bool]:
    """执行单次全局图鉴增量构建；异常仅降级告警，不阻断主站赛况同步与部署。"""
    atlas_cmd = cli_cmd("atlas", "build", "--root", str(root), "--json-only")
    season = getattr(args, "season", None)
    if season is not None:
        atlas_cmd.extend(["--season", str(season)])
    if offline:
        atlas_cmd.append("--offline")

    t0 = time.monotonic()
    if not getattr(args, "json_only", False):
        _sync_progress("[SYNC] [atlas] 执行球员图鉴增量构建...")
    rc, out, err = runner(atlas_cmd, REPO_ROOT)
    dur = round(time.monotonic() - t0, 2)
    parsed = _parse_atlas_output(out)
    info = step_info(rc, parsed, err)
    info["durationSec"] = dur

    if rc != 0:
        if not getattr(args, "json_only", False):
            say(f"[ALL] 图鉴增量构建异常（exitCode={rc}），已降级告警，不影响主站同步。")
        info["status"] = "ATLAS_WARN"
        info["nonBlocking"] = True
        return info, False

    atlas_changed = bool(
        parsed and (parsed.get("changed") is True or parsed.get("status") == "BUILT")
    )
    if parsed and parsed.get("status"):
        info["status"] = str(parsed["status"])
    else:
        info["status"] = "BUILT" if atlas_changed else "NO_CHANGE"
    if not getattr(args, "json_only", False):
        _sync_progress(f"[SYNC] [atlas] 完成 status={info['status']} ({dur:.2f}s)")
    return info, atlas_changed


def run_pack_step(
    root: Path,
    runner: Callable[[list[str], Path], tuple[int, str, str]],
) -> tuple[int, dict[str, Any]]:
    """执行静态部署包打包步骤并返回 (exitCode, stepInfo)。"""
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
    return rc, pack_info


def run_deploy_step(
    root: Path,
    args: argparse.Namespace,
    runner: Callable[[list[str], Path], tuple[int, str, str]],
) -> tuple[int, dict[str, Any], bool]:
    """执行 EdgeOne 部署步骤并返回 (exitCode, stepInfo, deployed)。"""
    deploy_cmd = cli_cmd("deploy", "--root", str(root))
    if getattr(args, "project", None):
        deploy_cmd.extend(["--project", str(args.project)])
    if getattr(args, "env", None):
        deploy_cmd.extend(["--env", str(args.env)])
    if getattr(args, "area", None):
        deploy_cmd.extend(["--area", str(args.area)])
    if getattr(args, "dry_run", False):
        deploy_cmd.append("--dry-run")
    if getattr(args, "json_only", False):
        deploy_cmd.append("--json-only")

    t0 = time.monotonic()
    rc, out, err = runner(deploy_cmd, REPO_ROOT)
    parsed = parse_protocol_line(out)
    info = step_info(rc, parsed, err)
    info["durationSec"] = round(time.monotonic() - t0, 2)
    deployed = rc == 0 and (parsed or {}).get("status") == "DEPLOYED"
    return rc, info, deployed


def run_single_sync(
    args: argparse.Namespace,
    *,
    runner: Callable[[list[str], Path], tuple[int, str, str]] = default_step_runner,
    emit_protocol: bool = True,
    write_summary: bool = True,
    append_history: bool = True,
    on_before_pbp: Callable[[int], bool] | None = None,
    shared_public_file: Path | None = None,
) -> tuple[int, dict[str, Any]]:
    """按顺序串联单个联盟的同步流水线；任一关键环节失败或窗口外自动停止。"""
    root = Path(args.root).resolve() if args.root else REPO_ROOT
    league_slug = getattr(args, "league", None)
    summary_json_arg = getattr(args, "summary_json", None)
    summary_json_path = Path(summary_json_arg).resolve() if summary_json_arg else None
    write_status = bool(getattr(args, "write_status", False))
    t_pipeline = time.monotonic()
    started_dt = datetime.now(BJT)
    started_at_bjt = started_dt.isoformat(timespec="seconds")
    event_name = os.environ.get("GITHUB_EVENT_NAME", "")
    run_url = os.environ.get("RUN_URL", "")
    steps: dict[str, Any] = {}
    changed = False
    deployed = False
    checkpoint = args.checkpoint

    try:
        ctx = resolve_league_context(root, league_slug)
    except ValueError as e:
        payload = {
            "status": "INVALID_CONFIG",
            "detail": str(e),
            "exitCode": 2,
            "startedAt": started_at_bjt,
            "finishedAt": datetime.now(BJT).isoformat(timespec="seconds"),
            "durationSec": round(time.monotonic() - t_pipeline, 2),
        }
        if not args.json_only:
            say("[ALL] 配置错误：" + str(e))
        if emit_protocol:
            emit_sync(payload)
        return 2, payload

    def finalize(payload: dict[str, Any], rc: int) -> tuple[int, dict[str, Any]]:
        drift_info = compute_schedule_drift(started_dt, checkpoint, config=ctx.config)
        payload = {
            **drift_info,
            **payload,
            "startedAt": started_at_bjt,
            "finishedAt": datetime.now(BJT).isoformat(timespec="seconds"),
            "durationSec": round(time.monotonic() - t_pipeline, 2),
        }
        if league_slug:
            payload.setdefault("league", ctx.slug)
        if emit_protocol:
            emit_sync(payload)
        if write_summary:
            write_summary_outputs(
                payload,
                summary_json_path=summary_json_path,
                event_name=event_name,
                run_url=run_url,
            )
        log_entry = build_log_entry(payload, trigger=event_name, run_url=run_url)
        if append_history:
            append_jsonl_history(root / "logs" / "sync-history.jsonl", log_entry)
        if write_status and not args.dry_run and (changed or deployed or rc != 0):
            update_sync_status_file(ctx.sync_status_file, log_entry)
        return rc, payload

    def fail_stage(stage: str, rc: int) -> tuple[int, dict[str, Any]]:
        if not args.json_only:
            say("[ALL] %s 阶段失败（exitCode=%d），流水线中止。" % (stage, rc))
        return finalize(
            {
                "status": f"{stage.upper()}_FAILED",
                "exitCode": rc,
                "changed": changed,
                "steps": steps,
            },
            rc,
        )

    # 1. ESPN 抓取
    if not args.skip_fetch:
        fetch_cmd = cli_cmd("fetch", "--root", str(root))
        if league_slug:
            fetch_cmd.extend(["--league", league_slug])
        if args.season is not None:
            fetch_cmd.extend(["--season", str(args.season)])
        if args.week is not None:
            fetch_cmd.extend(["--week", str(args.week)])
        if args.league_id is not None:
            fetch_cmd.extend(["--league-id", str(args.league_id)])
        if checkpoint:
            fetch_cmd.extend(["--checkpoint", checkpoint])
        if args.force or getattr(args, "ignore_window", False):
            fetch_cmd.append("--force")
        if getattr(args, "allow_delayed", False):
            fetch_cmd.append("--allow-delayed")
        if shared_public_file is not None and not args.dry_run:
            fetch_cmd.extend(["--shared-public-file", str(shared_public_file)])
        if args.dry_run:
            fetch_cmd.append("--dry-run")
        if args.json_only:
            fetch_cmd.append("--json-only")

        if not args.json_only:
            _sync_progress(f"[SYNC] [{ctx.slug}] 1/4 抓取 ESPN 赛况...")
        t0 = time.monotonic()
        rc, out, err = runner(fetch_cmd, REPO_ROOT)
        parsed = parse_protocol_line(out)
        steps["fetch"] = step_info(rc, parsed, err)
        steps["fetch"]["durationSec"] = round(time.monotonic() - t0, 2)
        if not args.json_only:
            _sync_progress(
                f"[SYNC] [{ctx.slug}] 1/4 抓取完成 status={steps['fetch'].get('status', rc)} ({steps['fetch']['durationSec']:.2f}s)"
            )
        if rc != 0:
            return fail_stage("fetch", rc)

        fetch_status = (parsed or {}).get("status")
        if fetch_status == "SKIP_OUTSIDE_WINDOW":
            if not args.json_only:
                say("[ALL] 当前不在检查点窗口内，跳过后续构建与部署。")
            return finalize(
                {
                    "status": "SKIP_OUTSIDE_WINDOW",
                    "exitCode": 0,
                    "changed": False,
                    "steps": steps,
                },
                0,
            )

        fetched_cp = (parsed or {}).get("checkpoint")
        if not checkpoint and isinstance(fetched_cp, str) and fetched_cp in CHECKPOINT_TAGS:
            checkpoint = fetched_cp

        if args.dry_run and not list(ctx.raw_dir.glob("espn_*.json")):
            return finalize(
                {
                    "status": "DRY_RUN",
                    "exitCode": 0,
                    "changed": False,
                    "steps": steps,
                },
                0,
            )

    # 2. 构建 league.json + odds + friend-report
    build_cmd = cli_cmd("build", "--root", str(root))
    if league_slug:
        build_cmd.extend(["--league", league_slug])
    if args.week is not None:
        build_cmd.extend(["--week", str(args.week)])
    if checkpoint:
        build_cmd.extend(["--checkpoint", checkpoint])
    if args.dry_run:
        build_cmd.append("--dry-run")
    if args.json_only:
        build_cmd.append("--json-only")

    if not args.json_only:
        _sync_progress(f"[SYNC] [{ctx.slug}] 2/4 构建 league.json / 概率 / 红黑榜...")
    t0 = time.monotonic()
    rc, out, err = runner(build_cmd, REPO_ROOT)
    parsed = parse_protocol_line(out)
    steps["build"] = step_info(rc, parsed, err)
    steps["build"]["durationSec"] = round(time.monotonic() - t0, 2)
    if not args.json_only:
        _sync_progress(
            f"[SYNC] [{ctx.slug}] 2/4 构建完成 status={steps['build'].get('status', rc)} ({steps['build']['durationSec']:.2f}s)"
        )
    if rc != 0:
        return fail_stage("build", rc)
    if (parsed or {}).get("status") == "BUILT":
        changed = True

    # 3. 刷新 PBP 胜率曲线快照
    if not args.skip_pbp:
        pbp_season: int | None = args.season
        if pbp_season is None:
            league_file = ctx.data_dir / "league.json"
            if league_file.is_file():
                try:
                    raw_season = json.loads(league_file.read_text(encoding="utf-8")).get("season")
                    if isinstance(raw_season, int) and not isinstance(raw_season, bool):
                        pbp_season = raw_season
                except Exception:
                    pbp_season = None
        if pbp_season is None:
            pbp_season = int(ctx.config.get("defaultSeason", 2026))
        use_pbp_offline = False
        if on_before_pbp is not None and not args.dry_run:
            use_pbp_offline = bool(on_before_pbp(pbp_season))

        pbp_cmd = cli_cmd("pbp", "--root", str(root))
        if league_slug:
            pbp_cmd.extend(["--league", league_slug])
        if args.season is not None:
            pbp_cmd.extend(["--season", str(args.season)])
        if args.week is not None:
            pbp_cmd.extend(["--week", str(args.week)])
        if use_pbp_offline:
            pbp_cmd.append("--offline")
        if args.force:
            pbp_cmd.append("--force")
        if args.dry_run:
            pbp_cmd.append("--dry-run")
        if args.json_only:
            pbp_cmd.append("--json-only")

        if not args.json_only:
            _sync_progress(f"[SYNC] [{ctx.slug}] 3/4 刷新 PBP 快照...")
        t0 = time.monotonic()
        rc, out, err = runner(pbp_cmd, REPO_ROOT)
        parsed = parse_protocol_line(out)
        steps["pbp"] = step_info(rc, parsed, err)
        steps["pbp"]["durationSec"] = round(time.monotonic() - t0, 2)
        if not args.json_only:
            _sync_progress(
                f"[SYNC] [{ctx.slug}] 3/4 PBP 完成 status={steps['pbp'].get('status', rc)} ({steps['pbp']['durationSec']:.2f}s)"
            )
        if rc != 0:
            return fail_stage("pbp", rc)
        if (parsed or {}).get("status") == "BUILT":
            changed = True

    # 4. 周报长图
    if not args.skip_long:
        long_skip = _long_skip_reason(ctx.data_dir, steps.get("pbp") or {})
        if long_skip:
            steps["long"] = {"status": long_skip, "exitCode": 0}
        else:
            node_bin = shutil.which("node") or "node"
            long_cmd = [
                node_bin,
                str(root / "preview-fusion" / "build-long.cjs"),
                f"--root={root}",
            ]
            if league_slug:
                long_cmd.append(f"--league={league_slug}")
            if args.dry_run:
                long_cmd.append("--dry-run")
            elif args.force:
                long_cmd.append("--force")

            if not args.json_only:
                _sync_progress(f"[SYNC] [{ctx.slug}] 4/4 生成周报长图...")
            t0 = time.monotonic()
            rc, out, err = runner(long_cmd, REPO_ROOT)
            long_info: dict[str, Any] = {
                "exitCode": rc,
                "durationSec": round(time.monotonic() - t0, 2),
            }
            if out.strip():
                long_info["output"] = out.strip().splitlines()[-1]
            if rc != 0 and err.strip():
                long_info["stderr"] = err.strip()[-500:]
            steps["long"] = long_info
            if not args.json_only:
                _sync_progress(
                    f"[SYNC] [{ctx.slug}] 4/4 长图完成 rc={rc} ({long_info['durationSec']:.2f}s)"
                )
            if rc != 0:
                combined_long = f"{err}\n{out}"
                if any(tok in combined_long for tok in LONG_GUARD_BLOCK_TOKENS):
                    return fail_stage("long", rc)
                long_info["status"] = "LONG_WARN"
                long_info["nonBlocking"] = True
                if not args.json_only:
                    say(
                        f"[ALL] [{ctx.slug}] 周报长图渲染异常（exitCode={rc}），"
                        "已降级为 LONG_WARN，不影响主站赛况与 PBP 同步。"
                    )
            elif not args.dry_run and "BUILT " in out:
                changed = True

    # 4.5 单盟即时入库（当直接以单盟模式传入 --ingest-db 时）
    ingest_db_args = [Path(p) for p in (getattr(args, "ingest_db", None) or [])]
    if ingest_db_args and not args.dry_run:
        steps["ingest"] = ingest_sync_dbs(
            root,
            ingest_db_args,
            leagues=[ctx.slug],
            include_atlas=False,
            force=changed,
            quiet=bool(args.json_only),
            label=ctx.slug,
        )

    # 5. 可选 zip 打包
    if args.pack and not args.dry_run:
        rc, pack_info = run_pack_step(root, runner)
        steps["pack"] = pack_info
        if rc != 0:
            return fail_stage("pack", rc)

    # 6. 可选 EdgeOne Makers 一键部署
    if args.deploy:
        if not (changed or args.deploy_always or args.dry_run):
            steps["deploy"] = {"status": "SKIPPED_NO_CHANGE", "exitCode": 0}
        else:
            rc, deploy_info, step_deployed = run_deploy_step(root, args, runner)
            steps["deploy"] = deploy_info
            if rc != 0:
                return fail_stage("deploy", rc)
            if step_deployed:
                deployed = True

    final_status = (
        "DRY_RUN" if args.dry_run else ("SYNCED" if (changed or deployed) else "NO_CHANGE")
    )
    return finalize(
        {
            "status": final_status,
            "exitCode": 0,
            "changed": changed,
            "deployed": deployed,
            "steps": steps,
        },
        0,
    )


def run_sync(
    args: argparse.Namespace,
    *,
    runner: Callable[[list[str], Path], tuple[int, str, str]] = default_step_runner,
) -> int:
    """按顺序串联同步流水线；支持单盟与 --all-leagues 批量同步。"""
    if getattr(args, "all_leagues", False):
        if getattr(args, "league", None):
            payload = {
                "status": "INVALID_CONFIG",
                "detail": "--all-leagues 与 --league 不能同时使用",
                "exitCode": 2,
            }
            if not getattr(args, "json_only", False):
                say("[ALL] 配置错误：" + str(payload["detail"]))
            emit_sync(payload)
            return 2
        from src.sync_multi import run_multi_sync

        return run_multi_sync(args, runner=runner)

    rc, _ = run_single_sync(args, runner=runner)
    return rc


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="JFFL 全流程同步：抓取 → 构建 → PBP → 长图 → 部署")
    ap.add_argument("--root", help="项目根目录（默认仓库根目录）")
    ap.add_argument("--league", help="联盟配置 slug（默认按 config/league.json 解析）")
    ap.add_argument(
        "--all-leagues",
        action="store_true",
        help="按 config/league.json 清单批量同步所有已启用联盟，并统一打包/部署一次",
    )
    ap.add_argument("--season", type=int)
    ap.add_argument("--week", type=int)
    ap.add_argument("--league-id", type=int)
    ap.add_argument("--checkpoint", choices=CHECKPOINT_TAGS, help="显式指定检查点 A–F")
    ap.add_argument("--force", action="store_true", help="跳过检查点窗口并强制重算 PBP 与长图缓存")
    ap.add_argument(
        "--ignore-window",
        action="store_true",
        help="仅跳过 ESPN 抓取检查点时间窗，保留下游 PBP 与长图的无变更缓存跳过",
    )
    ap.add_argument(
        "--allow-delayed",
        action="store_true",
        help="抓取超窗时回溯至最近检查点继续同步（保持后续缓存与 NO_CHANGE 幂等）",
    )
    ap.add_argument("--dry-run", action="store_true", help="全流程演练，不写数据、不上传线上")
    ap.add_argument("--skip-fetch", action="store_true", help="跳过 ESPN 抓取，复用 espn_raw/")
    ap.add_argument("--skip-pbp", action="store_true", help="跳过 PBP 刷新")
    ap.add_argument("--skip-atlas", action="store_true", help="跳过球员图鉴增量构建")
    ap.add_argument("--skip-long", action="store_true", help="跳过周报长图渲染")
    ap.add_argument("--pack", action="store_true", help="生成腾讯云部署 zip 包")
    ap.add_argument("--deploy", action="store_true", help="构建有变更时自动部署至 EdgeOne Makers")
    ap.add_argument("--deploy-always", action="store_true", help="即使数据未变更也强制执行 deploy")
    ap.add_argument("--project", help="覆盖 EdgeOne Makers 项目名")
    ap.add_argument("--env", choices=("production", "preview"), help="EdgeOne 部署环境")
    ap.add_argument(
        "--area",
        choices=("global", "overseas", "chinese-mainland"),
        help="EdgeOne 加速区域",
    )
    ap.add_argument("--summary-json", help="可选：写出完整诊断摘要 JSON 文件路径")
    ap.add_argument(
        "--write-status",
        action="store_true",
        help="数据变更或失败时更新 preview-fusion/data/sync-status.json 只读状态快照",
    )
    ap.add_argument(
        "--ingest-db",
        action="append",
        default=[],
        help="每完成一个联盟即刻幂等写入目标 SQLite 数据库（可重复传入，例如 prod.db 与 dev.db）",
    )
    ap.add_argument(
        "--league-jitter-min",
        type=float,
        default=8.0,
        help="多盟串行抓取时的盟间随机间隔下限（秒，默认 8）",
    )
    ap.add_argument(
        "--league-jitter-max",
        type=float,
        default=20.0,
        help="多盟串行抓取时的盟间随机间隔上限（秒，默认 20）",
    )
    ap.add_argument("--json-only", action="store_true", help="精简日志，仅输出协议 JSON")
    args = ap.parse_args(argv)

    configure_utf8_stdout()
    return run_sync(args)
