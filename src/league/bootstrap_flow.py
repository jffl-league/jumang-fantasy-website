"""新联盟安全冷启动编排：fetch → init → pbp → long → manifest → 凭据防泄露校验（绝不部署线上）。"""

from __future__ import annotations

import argparse
import os
import shutil
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from src.common.config import REPO_ROOT, get_default_league_slug, resolve_league_context
from src.common.constants import BJT
from src.common.io import configure_utf8_stdout
from src.common.protocol import emit_sync, say
from src.common.summary import write_summary_outputs
from src.deploy import pack
from src.league.manifest import write_leagues_manifest


def run_bootstrap(
    args: argparse.Namespace,
    *,
    runner: Callable[[list[str], Path], tuple[int, str, str]] | None = None,
) -> int:
    """执行单盟冷启动（fetch → init → pbp → long → manifest → validate），绝不触发线上部署。"""
    from src.sync import cli_cmd, default_step_runner, parse_protocol_line, step_info

    step_runner = runner or default_step_runner
    root = Path(args.root).resolve() if getattr(args, "root", None) else REPO_ROOT
    league_slug = (getattr(args, "league", None) or "").strip()
    allow_default = bool(getattr(args, "allow_default", False))
    json_only = bool(getattr(args, "json_only", False))
    dry_run = bool(getattr(args, "dry_run", False))
    summary_json_arg = getattr(args, "summary_json", None)
    summary_json_path = Path(summary_json_arg).resolve() if summary_json_arg else None
    event_name = os.environ.get("GITHUB_EVENT_NAME", "")
    run_url = os.environ.get("RUN_URL", "")
    t_start = time.monotonic()
    started_at = datetime.now(BJT).isoformat(timespec="seconds")

    def finalize(payload: dict[str, Any], rc: int) -> int:
        full_payload: dict[str, Any] = {
            **payload,
            "startedAt": started_at,
            "finishedAt": datetime.now(BJT).isoformat(timespec="seconds"),
            "durationSec": round(time.monotonic() - t_start, 2),
        }
        emit_sync(full_payload)
        write_summary_outputs(
            full_payload,
            summary_json_path=summary_json_path,
            event_name=event_name,
            run_url=run_url,
        )
        return rc

    default_slug = get_default_league_slug(root)
    if not league_slug or (league_slug == default_slug and not allow_default):
        detail = (
            f"拒绝冷启动：默认主盟 {default_slug} 不应通过 bootstrap 覆盖（如确需覆盖请加 --allow-default）"
            if league_slug == default_slug
            else "必须通过 --league 指定目标联盟 slug"
        )
        if not json_only:
            say("[BOOTSTRAP] 配置错误：" + detail)
        return finalize({"status": "INVALID_CONFIG", "detail": detail, "exitCode": 2}, 2)

    try:
        ctx = resolve_league_context(root, league_slug)
    except ValueError as exc:
        if not json_only:
            say("[BOOTSTRAP] 配置错误：" + str(exc))
        return finalize({"status": "INVALID_CONFIG", "detail": str(exc), "exitCode": 2}, 2)

    steps: dict[str, Any] = {}
    partial = False
    season_arg = getattr(args, "season", None)
    week_arg = getattr(args, "week", None)

    def fail_stage(stage: str, rc: int) -> int:
        if not json_only:
            say("[BOOTSTRAP] %s 阶段失败（exitCode=%d），冷启动中止。" % (stage, rc))
        return finalize(
            {
                "status": f"{stage.upper()}_FAILED",
                "exitCode": rc,
                "league": ctx.slug,
                "steps": steps,
            },
            rc,
        )

    # 1. ESPN 强制抓取（不限制检查点窗口）
    fetch_cmd = cli_cmd("fetch", "--root", str(root), "--league", ctx.slug, "--force")
    if season_arg is not None:
        fetch_cmd.extend(["--season", str(season_arg)])
    if week_arg is not None:
        fetch_cmd.extend(["--week", str(week_arg)])
    if dry_run:
        fetch_cmd.append("--dry-run")
    if json_only:
        fetch_cmd.append("--json-only")

    t0 = time.monotonic()
    rc, out, err = step_runner(fetch_cmd, REPO_ROOT)
    parsed = parse_protocol_line(out)
    steps["fetch"] = step_info(rc, parsed, err)
    steps["fetch"]["durationSec"] = round(time.monotonic() - t0, 2)
    if rc != 0:
        return fail_stage("fetch", rc)

    if dry_run:
        return finalize(
            {"status": "DRY_RUN", "exitCode": 0, "league": ctx.slug, "steps": steps},
            0,
        )

    # 2. 冷启动初始化 league.json 与周报文本
    init_cmd = cli_cmd("init", "--root", str(root), "--league", ctx.slug, "--overwrite")
    if week_arg is not None:
        init_cmd.extend(["--week", str(week_arg)])
    if json_only:
        init_cmd.append("--json-only")

    t0 = time.monotonic()
    rc, out, err = step_runner(init_cmd, REPO_ROOT)
    parsed = parse_protocol_line(out)
    steps["init"] = step_info(rc, parsed, err)
    steps["init"]["durationSec"] = round(time.monotonic() - t0, 2)
    if rc != 0:
        return fail_stage("init", rc)

    # 3. 尽力刷新 PBP 胜率曲线快照（失败时不阻塞基础赛果入库）
    if not getattr(args, "skip_pbp", False):
        pbp_cmd = cli_cmd("pbp", "--root", str(root), "--league", ctx.slug, "--force")
        if season_arg is not None:
            pbp_cmd.extend(["--season", str(season_arg)])
        if week_arg is not None:
            pbp_cmd.extend(["--week", str(week_arg)])
        if json_only:
            pbp_cmd.append("--json-only")

        t0 = time.monotonic()
        rc, out, err = step_runner(pbp_cmd, REPO_ROOT)
        parsed = parse_protocol_line(out)
        steps["pbp"] = step_info(rc, parsed, err)
        steps["pbp"]["durationSec"] = round(time.monotonic() - t0, 2)
        if rc != 0:
            partial = True

    # 4. PBP 就绪时尽力构建按盟周报长图
    if not getattr(args, "skip_long", False):
        has_pbp = (ctx.data_dir / "pbp-snapshot.json").is_file() and (
            ctx.data_dir / "pbp-manifest.json"
        ).is_file()
        if has_pbp:
            node_bin = shutil.which("node") or "node"
            long_cmd = [
                node_bin,
                str(root / "preview-fusion" / "build-long.cjs"),
                f"--root={root}",
                f"--league={ctx.slug}",
                "--force",
            ]
            t0 = time.monotonic()
            rc, out, err = step_runner(long_cmd, REPO_ROOT)
            long_info: dict[str, Any] = {
                "exitCode": rc,
                "durationSec": round(time.monotonic() - t0, 2),
            }
            if out.strip():
                long_info["output"] = out.strip().splitlines()[-1]
            if rc != 0:
                partial = True
                if err.strip():
                    long_info["stderr"] = err.strip()[-500:]
            steps["long"] = long_info
        else:
            steps["long"] = {"status": "SKIPPED_NO_PBP", "exitCode": 0}

    # 5. 刷新前端多盟注册清单 preview-fusion/data/leagues.json
    manifest_res = write_leagues_manifest(root, dry_run=False)
    steps["manifest"] = {
        **manifest_res,
        "exitCode": 0,
        "detail": f"{manifest_res.get('count', 0)} leagues",
    }

    # 6. 强安全门禁：扫描静态站与按盟数据目录，严禁泄露 Cookie / Token
    site_dir = root / "preview-fusion"
    rel, missing, bad = pack.validate_site(site_dir)
    if not bad and missing:
        for rel_path in rel:
            fp = site_dir / rel_path
            if fp.is_file() and rel_path.lower().endswith(pack.SCAN_EXTENSIONS):
                raw_bytes = fp.read_bytes()
                for pat in pack.CREDENTIAL_PATTERNS:
                    if pat in raw_bytes:
                        bad.append(f"{rel_path}:{pat.decode()}")
    if bad:
        detail = ", ".join(bad[:5])
        steps["validate"] = {"status": "CREDENTIAL_RISK", "exitCode": 2, "detail": detail}
        if not json_only:
            say("[BOOTSTRAP] 安全检查失败，发现疑似凭据泄露：" + detail)
        return finalize(
            {
                "status": "CREDENTIAL_RISK",
                "exitCode": 2,
                "detail": detail,
                "league": ctx.slug,
                "steps": steps,
            },
            2,
        )

    validate_info: dict[str, Any] = {
        "status": "OK",
        "exitCode": 0,
        "detail": f"{len(rel)} files clean",
    }
    if missing:
        validate_info["missingCount"] = len(missing)
    steps["validate"] = validate_info

    final_status = "BOOTSTRAPPED_PARTIAL" if partial else "BOOTSTRAPPED"
    return finalize(
        {
            "status": final_status,
            "exitCode": 0,
            "league": ctx.slug,
            "steps": steps,
        },
        0,
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="安全冷启动新联盟：fetch → init → pbp → long → manifest → 凭据扫描（不部署线上）"
    )
    ap.add_argument("--root", help="项目根目录（默认仓库根目录）")
    ap.add_argument("--league", required=True, help="目标联盟配置 slug")
    ap.add_argument("--season", type=int)
    ap.add_argument("--week", type=int)
    ap.add_argument("--dry-run", action="store_true", help="仅预检抓取，不初始化目录")
    ap.add_argument("--skip-pbp", action="store_true", help="跳过 PBP 刷新")
    ap.add_argument("--skip-long", action="store_true", help="跳过周报长图构建")
    ap.add_argument(
        "--allow-default",
        action="store_true",
        help="显式允许冷启动覆盖默认主盟 elite（默认禁止）",
    )
    ap.add_argument("--summary-json", help="可选：写出完整诊断摘要 JSON 文件路径")
    ap.add_argument("--json-only", action="store_true", help="精简日志，仅输出协议 JSON")
    args = ap.parse_args(argv)

    configure_utf8_stdout()
    return run_bootstrap(args)
