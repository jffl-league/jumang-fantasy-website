"""生产/测试槽安全发布器：`python -m src.cli release`（拉取 → 构建 → 入库 → 重载 → 健康验收 → 失败自动回滚）。"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from src.common.config import REPO_ROOT
from src.db.ingest import ingest_workspace
from src.db.schema import default_db_path

CmdRunner = Callable[[Sequence[str], Path], tuple[int, str]]
IngestFn = Callable[[Path, Path], dict[str, Any]]
HealthChecker = Callable[[str, float], tuple[bool, str]]


def _default_runner(cmd: Sequence[str], cwd: Path) -> tuple[int, str]:
    proc = subprocess.run(
        list(cmd),
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=False,
    )
    output = ((proc.stdout or "") + (proc.stderr or "")).strip()
    return proc.returncode, output


def _default_health_checker(url: str, timeout_sec: float = 15.0) -> tuple[bool, str]:
    deadline = time.monotonic() + timeout_sec
    last_err = "health check timed out"
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=3.0) as resp:
                body = resp.read().decode("utf-8", errors="replace")
                if resp.status == 200:
                    data = json.loads(body)
                    if data.get("status") == "ok" and data.get("dbReady") is True:
                        return True, "ok"
                    last_err = f"unexpected payload: {body[:200]}"
                else:
                    last_err = f"http {resp.status}"
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
            last_err = str(exc)
        time.sleep(0.5)
    return False, last_err


def _find_ecosystem_file(live_dir: Path) -> Path:
    candidate = live_dir / "ecosystem.config.cjs"
    if candidate.is_file():
        return candidate
    parent_candidate = live_dir.parent / "ecosystem.config.cjs"
    if parent_candidate.is_file():
        return parent_candidate
    return candidate


def _reload_pm2(pm2_app: str, live_dir: Path, runner: CmdRunner) -> tuple[int, str]:
    rc, out = runner(["pm2", "reload", pm2_app, "--update-env"], live_dir)
    if rc == 0:
        return 0, out
    eco = _find_ecosystem_file(live_dir)
    return runner(["pm2", "start", str(eco), "--only", pm2_app, "--update-env"], live_dir)


def run_release(
    live_dir: Path,
    *,
    branch: str = "prod",
    db_path: Path | None = None,
    pm2_app: str = "jffl-prod",
    health_url: str = "http://127.0.0.1:8765/api/health",
    skip_pull: bool = False,
    skip_pm2: bool = False,
    dry_run: bool = False,
    runner: CmdRunner | None = None,
    ingest_fn: IngestFn | None = None,
    health_checker: HealthChecker | None = None,
) -> tuple[int, dict[str, Any]]:
    """执行一次幂等发布，任意关键步骤失败且已切换提交时自动回滚至 prev_sha。"""
    work_dir = live_dir.resolve()
    target_db = db_path.resolve() if db_path is not None else default_db_path(work_dir).resolve()
    run_cmd = runner or _default_runner
    do_ingest = ingest_fn or (lambda root, db: ingest_workspace(root, db_path=db))
    check_health = health_checker or _default_health_checker

    rc_head, prev_sha = run_cmd(["git", "rev-parse", "HEAD"], work_dir)
    if rc_head != 0:
        return 1, {"status": "FAIL", "stage": "git_head", "error": prev_sha}
    prev_sha = prev_sha.strip()

    if dry_run:
        return 0, {
            "status": "DRY_RUN_OK",
            "liveDir": str(work_dir),
            "branch": branch,
            "dbPath": str(target_db),
            "pm2App": pm2_app,
            "healthUrl": health_url,
            "prevCommit": prev_sha[:7],
            "skipPull": skip_pull,
            "skipPm2": skip_pm2,
        }

    pulled = False
    new_sha = prev_sha

    def _rollback(stage: str, error: str) -> tuple[int, dict[str, Any]]:
        rolled_back = False
        rollback_errors: list[str] = []
        if pulled and prev_sha:
            r_git, o_git = run_cmd(["git", "reset", "--hard", prev_sha], work_dir)
            if r_git != 0:
                rollback_errors.append(f"git reset: {o_git}")
            else:
                r_build, o_build = run_cmd(["npm", "run", "build:web"], work_dir)
                if r_build != 0:
                    rollback_errors.append(f"build:web: {o_build}")
                try:
                    do_ingest(work_dir, target_db)
                except Exception as exc:
                    rollback_errors.append(f"ingest: {exc}")
                if not skip_pm2:
                    r_pm2, o_pm2 = _reload_pm2(pm2_app, work_dir, run_cmd)
                    if r_pm2 != 0:
                        rollback_errors.append(f"pm2: {o_pm2}")
                rolled_back = not rollback_errors
        return 1, {
            "status": "ROLLED_BACK" if rolled_back else "FAIL",
            "stage": stage,
            "error": error,
            "prevCommit": prev_sha[:7],
            "failedCommit": new_sha[:7],
            "rolledBack": rolled_back,
            "rollbackErrors": rollback_errors,
        }

    if not skip_pull:
        rc_fetch, out_fetch = run_cmd(["git", "fetch", "origin", branch], work_dir)
        if rc_fetch != 0:
            return 1, {"status": "FAIL", "stage": "git_fetch", "error": out_fetch}
        rc_reset, out_reset = run_cmd(["git", "reset", "--hard", f"origin/{branch}"], work_dir)
        if rc_reset != 0:
            return 1, {"status": "FAIL", "stage": "git_reset", "error": out_reset}
        pulled = True
        rc_new, out_new = run_cmd(["git", "rev-parse", "HEAD"], work_dir)
        if rc_new == 0:
            new_sha = out_new.strip()

    rc_build, out_build = run_cmd(["npm", "run", "build:web"], work_dir)
    if rc_build != 0:
        return _rollback("build_web", out_build)

    try:
        ingest_res = do_ingest(work_dir, target_db)
    except Exception as exc:
        return _rollback("db_ingest", str(exc))

    if not skip_pm2:
        rc_pm2, out_pm2 = _reload_pm2(pm2_app, work_dir, run_cmd)
        if rc_pm2 != 0:
            return _rollback("pm2_reload", out_pm2)
        ok, detail = check_health(health_url, 15.0)
        if not ok:
            return _rollback("health_check", detail)

    return 0, {
        "status": "RELEASE_OK",
        "liveDir": str(work_dir),
        "branch": branch,
        "prevCommit": prev_sha[:7],
        "newCommit": new_sha[:7],
        "dbPath": str(target_db),
        "atlasPlayers": ingest_res.get("atlasPlayers"),
        "pm2App": pm2_app,
        "skipPull": skip_pull,
        "skipPm2": skip_pm2,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.cli release",
        description="安全更新 JFFL 服务槽（构建 / 入库 / PM2 重载 / 健康验收 / 失败自动回滚）",
    )
    parser.add_argument(
        "--live-dir", default=str(REPO_ROOT), help="目标工作树目录（如 /srv/jffl/.live-release）"
    )
    parser.add_argument("--branch", default="prod", help="拉取的目标分支（默认 prod）")
    parser.add_argument("--db", default=None, help="目标 SQLite 数据库路径")
    parser.add_argument("--pm2-app", default="jffl-prod", help="PM2 进程名（默认 jffl-prod）")
    parser.add_argument(
        "--health-url",
        default="http://127.0.0.1:8765/api/health",
        help="健康检查地址",
    )
    parser.add_argument("--skip-pull", action="store_true", help="跳过 git fetch/reset")
    parser.add_argument("--skip-pm2", action="store_true", help="跳过 PM2 重载与健康检查")
    parser.add_argument("--dry-run", action="store_true", help="仅打印计划不执行变更")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    rc, result = run_release(
        Path(args.live_dir),
        branch=args.branch,
        db_path=Path(args.db) if args.db else None,
        pm2_app=args.pm2_app,
        health_url=args.health_url,
        skip_pull=args.skip_pull,
        skip_pm2=args.skip_pm2,
        dry_run=args.dry_run,
    )
    print(f"RELEASE_LIVE_RESULT {json.dumps(result, ensure_ascii=False, sort_keys=True)}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
