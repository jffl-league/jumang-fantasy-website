"""生产/测试槽安全发布器：`python -m src.cli release`（拉取 → 构建 → 保护数据 → 重载 → 健康验收 → 失败自动回滚）。"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.common.config import REPO_ROOT, clean_subprocess_env
from src.common.job_status import clear_active_job, run_subprocess_streaming, update_active_job
from src.db.schema import default_db_path

CmdRunner = Callable[[Sequence[str], Path], tuple[int, str]]
IngestFn = Callable[[Path, Path], dict[str, Any]]
HealthChecker = Callable[[str, float], tuple[bool, str]]

RUNTIME_DATA_REL_PATHS: tuple[Path, ...] = (
    Path("preview-fusion") / "data",
    Path("preview-fusion") / "atlas" / "data",
)
RUNTIME_FILE_REL_PATHS: tuple[Path, ...] = (
    Path("preview-fusion") / "周报长图.png",
    Path("preview-fusion") / "build-info.json",
)
FETCH_TIMEOUT_SECONDS = 45.0
FETCH_RETRY_BACKOFFS: tuple[float, ...] = (2.0, 5.0)


def _release_log(msg: str) -> None:
    """向 stderr 实时打印发布进度（绝不污染 stdout RELEASE_LIVE_RESULT 协议）。"""
    sys.stderr.write(msg + "\n")
    sys.stderr.flush()


@dataclass(frozen=True)
class ReleaseTarget:
    """`--target prod|dev` 预设发布参数。"""

    live_dir: Path
    branch: str
    db_path: Path
    pm2_app: str
    health_url: str
    mirror_from: Path | None


def _resolve_target_defaults(root: Path, target: str) -> ReleaseTarget:
    base = root.resolve()
    if target == "prod":
        return ReleaseTarget(
            live_dir=(base / ".live-release").resolve(),
            branch="prod",
            db_path=(base / "data" / "prod.db").resolve(),
            pm2_app="jffl-prod",
            health_url="http://127.0.0.1:8765/api/health",
            mirror_from=None,
        )
    if target == "dev":
        return ReleaseTarget(
            live_dir=base,
            branch="dev",
            db_path=(base / "data" / "dev.db").resolve(),
            pm2_app="jffl-dev",
            health_url="http://127.0.0.1:8766/api/health",
            mirror_from=(base / ".live-release").resolve(),
        )
    raise ValueError(f"未知发布目标: {target}")


def _default_runner(cmd: Sequence[str], cwd: Path) -> tuple[int, str]:
    cmd_list = [str(c) for c in cmd]
    timeout = FETCH_TIMEOUT_SECONDS if cmd_list[:2] == ["git", "fetch"] else None
    label = " ".join(cmd_list[:2]) if cmd_list else "release"
    stream_stderr = sys.stderr.isatty() or os.environ.get("JFFL_STREAM_PROGRESS") == "1"
    update_active_job(stage="release", substep=label, message=f"执行 {label}")
    rc, stdout, stderr = run_subprocess_streaming(
        cmd_list,
        cwd,
        env=clean_subprocess_env(),
        label=label,
        timeout=timeout,
        stream_stderr=stream_stderr,
        heartbeat_sec=15.0 if stream_stderr else 0.0,
        heartbeat_mode="idle",
    )
    output = (stdout + stderr).strip()
    return rc, output


def _git_fetch_with_retry(
    run_cmd: CmdRunner,
    work_dir: Path,
    branch: str,
    *,
    retries: int = 3,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[int, str]:
    attempts = max(1, int(retries))
    last_rc = 1
    last_out = ""
    for attempt in range(1, attempts + 1):
        _release_log(f"[RELEASE] [2/5] git fetch origin {branch} (尝试 {attempt}/{attempts})...")
        t0 = time.monotonic()
        rc, out = run_cmd(["git", "fetch", "origin", branch], work_dir)
        last_rc, last_out = rc, out
        if rc == 0:
            _release_log(f"[RELEASE] [2/5] git fetch 完成 ({time.monotonic() - t0:.1f}s)")
            return 0, out
        if attempt < attempts:
            wait_sec = FETCH_RETRY_BACKOFFS[min(attempt - 1, len(FETCH_RETRY_BACKOFFS) - 1)]
            _release_log(
                f"[RELEASE] [2/5] git fetch 失败 (rc={rc}): {out[:160]}，{wait_sec:.0f}s 后重试..."
            )
            if wait_sec > 0:
                sleep_fn(wait_sec)
    return last_rc, last_out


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
    if live_dir.name == ".live-release":
        parent_candidate = live_dir.parent / "ecosystem.config.cjs"
        if parent_candidate.is_file():
            return parent_candidate
    candidate = live_dir / "ecosystem.config.cjs"
    if candidate.is_file():
        return candidate
    parent_candidate = live_dir.parent / "ecosystem.config.cjs"
    if parent_candidate.is_file():
        return parent_candidate
    return candidate


def _reload_pm2(pm2_app: str, live_dir: Path, runner: CmdRunner) -> tuple[int, str]:
    eco = _find_ecosystem_file(live_dir)
    if eco.is_file():
        return runner(
            ["pm2", "startOrReload", str(eco), "--only", pm2_app, "--update-env"], live_dir
        )
    rc, out = runner(["pm2", "reload", pm2_app, "--update-env"], live_dir)
    if rc == 0:
        return 0, out
    return runner(["pm2", "start", str(eco), "--only", pm2_app, "--update-env"], live_dir)


def _ingest_via_subprocess(
    source_root: Path,
    db_path: Path,
    *,
    code_root: Path,
) -> dict[str, Any]:
    """在独立子进程中执行入库，避免原地 git reset 后撞上当前进程旧 sys.modules 缓存。"""
    cmd = [
        sys.executable,
        "-m",
        "src.cli",
        "db",
        "ingest",
        "--root",
        str(source_root),
        "--db",
        str(db_path),
    ]
    env = clean_subprocess_env()
    env["PYTHONPATH"] = str(code_root)
    stream_stderr = sys.stderr.isatty() or os.environ.get("JFFL_STREAM_PROGRESS") == "1"
    update_active_job(stage="release", substep="db ingest", message=f"入库 {db_path.name}")
    rc, stdout, stderr = run_subprocess_streaming(
        cmd,
        code_root,
        env=env,
        label="db ingest",
        stream_stderr=stream_stderr,
        heartbeat_sec=15.0 if stream_stderr else 0.0,
        heartbeat_mode="idle",
    )
    if rc != 0:
        detail = (stderr or stdout).strip()[:300]
        raise RuntimeError(f"db ingest 子进程失败 (rc={rc}): {detail}")
    raw = stdout.strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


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
    preserve_data: bool = True,
    force_ingest: bool = False,
    mirror_from: Path | None = None,
    runner: CmdRunner | None = None,
    ingest_fn: IngestFn | None = None,
    health_checker: HealthChecker | None = None,
    fetch_retries: int = 3,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[int, dict[str, Any]]:
    """执行一次幂等发布，任意关键步骤失败且已切换提交时自动回滚至 prev_sha。"""
    work_dir = live_dir.resolve()
    target_db = db_path.resolve() if db_path is not None else default_db_path(work_dir).resolve()
    run_cmd = runner or _default_runner
    do_ingest = ingest_fn or (
        lambda src_root, db: _ingest_via_subprocess(src_root, db, code_root=work_dir)
    )
    check_health = health_checker or _default_health_checker

    rc_head, prev_sha = run_cmd(["git", "rev-parse", "HEAD"], work_dir)
    if rc_head != 0:
        return 1, {"status": "FAIL", "stage": "git_head", "error": prev_sha}
    prev_sha = prev_sha.strip()

    mirror_root = mirror_from.resolve() if mirror_from is not None else None
    mirror_ready = mirror_root is not None and (mirror_root / "preview-fusion" / "data").is_dir()
    db_existed_before = target_db.is_file()
    ingest_source: Path | None
    if force_ingest or not preserve_data:
        ingest_source = work_dir
        should_ingest = True
    elif mirror_ready and mirror_root is not None:
        ingest_source = mirror_root
        should_ingest = True
    elif not db_existed_before:
        ingest_source = work_dir
        should_ingest = True
    else:
        ingest_source = None
        should_ingest = False

    will_preserve_data = preserve_data and (
        any((work_dir / rel).is_dir() for rel in RUNTIME_DATA_REL_PATHS)
        or any((work_dir / rel).is_file() for rel in RUNTIME_FILE_REL_PATHS)
    )
    mirror_from_out = (
        str(mirror_root)
        if (should_ingest and ingest_source != work_dir and mirror_root is not None)
        else None
    )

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
            "dataPreserved": will_preserve_data,
            "dbIngested": should_ingest,
            "mirrorFrom": mirror_from_out,
        }

    pulled = False
    new_sha = prev_sha
    tmp_ctx: tempfile.TemporaryDirectory[str] | None = None
    backed_up_dirs: list[tuple[Path, Path]] = []
    backed_up_files: list[tuple[Path, Path]] = []

    def _restore_runtime_data() -> None:
        for rel, backup_path in backed_up_dirs:
            if backup_path.is_dir():
                shutil.copytree(backup_path, work_dir / rel, dirs_exist_ok=True)
        for rel, backup_path in backed_up_files:
            if backup_path.is_file():
                target_path = work_dir / rel
                target_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(backup_path, target_path)

    def _rollback(stage: str, error: str) -> tuple[int, dict[str, Any]]:
        nonlocal final_status
        rolled_back = False
        rollback_errors: list[str] = []
        if pulled and prev_sha:
            r_git, o_git = run_cmd(["git", "reset", "--hard", prev_sha], work_dir)
            if r_git != 0:
                rollback_errors.append(f"git reset: {o_git}")
            else:
                try:
                    _restore_runtime_data()
                except Exception as exc:
                    rollback_errors.append(f"restore_data: {exc}")
                r_build, o_build = run_cmd(["npm", "run", "build:web"], work_dir)
                if r_build != 0:
                    rollback_errors.append(f"build:web: {o_build}")
                if should_ingest and ingest_source == work_dir:
                    try:
                        do_ingest(work_dir, target_db)
                    except Exception as exc:
                        rollback_errors.append(f"ingest: {exc}")
                if not skip_pm2:
                    r_pm2, o_pm2 = _reload_pm2(pm2_app, work_dir, run_cmd)
                    if r_pm2 != 0:
                        rollback_errors.append(f"pm2: {o_pm2}")
                rolled_back = not rollback_errors
        final_status = "ROLLED_BACK" if rolled_back else "FAIL"
        return 1, {
            "status": final_status,
            "stage": stage,
            "error": error,
            "prevCommit": prev_sha[:7],
            "failedCommit": new_sha[:7],
            "rolledBack": rolled_back,
            "rollbackErrors": rollback_errors,
        }

    final_status = "FAIL"
    try:
        update_active_job(
            job=f"release:{branch}",
            stage="release",
            substep="init",
            message=f"开始发布 {branch} ({pm2_app})",
        )
        if not skip_pull:
            if will_preserve_data:
                _release_log("[RELEASE] [1/5] 备份运行时数据目录...")
                t0 = time.monotonic()
                tmp_ctx = tempfile.TemporaryDirectory(prefix="jffl-release-data-")
                tmp_root = Path(tmp_ctx.name)
                for rel in RUNTIME_DATA_REL_PATHS:
                    src_dir = work_dir / rel
                    if src_dir.is_dir():
                        dst_dir = tmp_root / rel
                        shutil.copytree(src_dir, dst_dir)
                        backed_up_dirs.append((rel, dst_dir))
                for rel in RUNTIME_FILE_REL_PATHS:
                    src_file = work_dir / rel
                    if src_file.is_file():
                        dst_file = tmp_root / rel
                        dst_file.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(src_file, dst_file)
                        backed_up_files.append((rel, dst_file))
                _release_log(
                    f"[RELEASE] [1/5] 备份完成 ({len(backed_up_dirs)} 个目录, "
                    f"{len(backed_up_files)} 个文件, {time.monotonic() - t0:.1f}s)"
                )

            rc_fetch, out_fetch = _git_fetch_with_retry(
                run_cmd, work_dir, branch, retries=fetch_retries, sleep_fn=sleep_fn
            )
            if rc_fetch != 0:
                _release_log(f"[RELEASE] [2/5] git fetch 最终失败 (rc={rc_fetch})，已中止")
                return 1, {"status": "FAIL", "stage": "git_fetch", "error": out_fetch}
            _release_log(f"[RELEASE] [2/5] git reset --hard origin/{branch}...")
            rc_reset, out_reset = run_cmd(["git", "reset", "--hard", f"origin/{branch}"], work_dir)
            if rc_reset != 0:
                return 1, {"status": "FAIL", "stage": "git_reset", "error": out_reset}
            pulled = True
            rc_new, out_new = run_cmd(["git", "rev-parse", "HEAD"], work_dir)
            if rc_new == 0:
                new_sha = out_new.strip()
            try:
                _restore_runtime_data()
            except Exception as exc:
                return _rollback("restore_data", str(exc))
            _release_log(f"[RELEASE] [2/5] 代码切换至 {new_sha[:7]} 并恢复运行时数据完成")

        _release_log("[RELEASE] [3/5] 构建前端静态产物 (npm run build:web)...")
        t_build = time.monotonic()
        rc_build, out_build = run_cmd(["npm", "run", "build:web"], work_dir)
        if rc_build != 0:
            _release_log("[RELEASE] [3/5] 构建失败，开始回滚...")
            return _rollback("build_web", out_build)
        _release_log(f"[RELEASE] [3/5] 构建完成 ({time.monotonic() - t_build:.1f}s)")

        ingest_res: dict[str, Any] = {}
        if should_ingest and ingest_source is not None:
            _release_log(f"[RELEASE] [4/5] 入库 SQLite ({target_db.name})...")
            t_ing = time.monotonic()
            try:
                ingest_res = do_ingest(ingest_source, target_db)
            except Exception as exc:
                _release_log("[RELEASE] [4/5] 入库失败，开始回滚...")
                return _rollback("db_ingest", str(exc))
            _release_log(f"[RELEASE] [4/5] 入库完成 ({time.monotonic() - t_ing:.1f}s)")
        else:
            _release_log("[RELEASE] [4/5] 保留现有 SQLite 数据库，跳过入库")

        if not skip_pm2:
            _release_log(f"[RELEASE] [5/5] 重载 PM2 ({pm2_app}) 并执行健康检查...")
            t_pm2 = time.monotonic()
            rc_pm2, out_pm2 = _reload_pm2(pm2_app, work_dir, run_cmd)
            if rc_pm2 != 0:
                _release_log("[RELEASE] [5/5] PM2 重载失败，开始回滚...")
                return _rollback("pm2_reload", out_pm2)
            ok, detail = check_health(health_url, 15.0)
            if not ok:
                _release_log(f"[RELEASE] [5/5] 健康检查失败 ({detail})，开始回滚...")
                return _rollback("health_check", detail)
            _release_log(f"[RELEASE] [5/5] PM2 与健康检查通过 ({time.monotonic() - t_pm2:.1f}s)")
        else:
            _release_log("[RELEASE] [5/5] 跳过 PM2 重载与健康检查")

        final_status = "RELEASE_OK"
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
            "dataPreserved": bool(backed_up_dirs),
            "dbIngested": should_ingest,
            "mirrorFrom": mirror_from_out,
        }
    finally:
        clear_active_job(
            last_status=final_status, message=f"{branch} ({pm2_app}) -> {final_status}"
        )
        if tmp_ctx is not None:
            tmp_ctx.cleanup()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.cli release",
        description="安全更新 JFFL 服务槽（保护实时数据 / 构建 / PM2 重载 / 健康验收 / 失败自动回滚）",
    )
    parser.add_argument("--root", default=str(REPO_ROOT), help="项目主目录（搭配 --target 使用）")
    parser.add_argument(
        "--target",
        choices=("prod", "dev"),
        default=None,
        help="预设发布目标（prod 或 dev，可被显式参数覆盖）",
    )
    parser.add_argument(
        "--live-dir", default=None, help="目标工作树目录（如 /srv/jffl/.live-release）"
    )
    parser.add_argument("--branch", default=None, help="拉取的目标分支（默认 prod）")
    parser.add_argument("--db", default=None, help="目标 SQLite 数据库路径")
    parser.add_argument("--pm2-app", default=None, help="PM2 进程名（默认 jffl-prod）")
    parser.add_argument("--health-url", default=None, help="健康检查地址")
    parser.add_argument("--mirror-from", default=None, help="可选：从该工作树镜像数据到目标库")
    parser.add_argument(
        "--ingest",
        action="store_true",
        help="即使数据库已存在也强制从当前工作树重新入库（dev 上会跳过从 .live-release 镜像）",
    )
    parser.add_argument(
        "--no-preserve-data",
        action="store_true",
        help="不在 git reset 前后保护运行时数据，并从当前工作树重新入库（dev 上会跳过镜像）",
    )
    parser.add_argument("--skip-pull", action="store_true", help="跳过 git fetch/reset")
    parser.add_argument("--skip-pm2", action="store_true", help="跳过 PM2 重载与健康检查")
    parser.add_argument("--dry-run", action="store_true", help="仅打印计划不执行变更")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.target is not None:
        preset = _resolve_target_defaults(Path(args.root), args.target)
        live_dir = Path(args.live_dir) if args.live_dir else preset.live_dir
        branch = args.branch or preset.branch
        db_path = Path(args.db) if args.db else preset.db_path
        pm2_app = args.pm2_app or preset.pm2_app
        health_url = args.health_url or preset.health_url
        mirror_from = Path(args.mirror_from) if args.mirror_from else preset.mirror_from
    else:
        live_dir = Path(args.live_dir) if args.live_dir else REPO_ROOT
        branch = args.branch or "prod"
        db_path = Path(args.db) if args.db else None
        pm2_app = args.pm2_app or "jffl-prod"
        health_url = args.health_url or "http://127.0.0.1:8765/api/health"
        mirror_from = Path(args.mirror_from) if args.mirror_from else None

    rc, result = run_release(
        live_dir,
        branch=branch,
        db_path=db_path,
        pm2_app=pm2_app,
        health_url=health_url,
        skip_pull=args.skip_pull,
        skip_pm2=args.skip_pm2,
        dry_run=args.dry_run,
        preserve_data=not args.no_preserve_data,
        force_ingest=args.ingest,
        mirror_from=mirror_from,
    )
    print(f"RELEASE_LIVE_RESULT {json.dumps(result, ensure_ascii=False, sort_keys=True)}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
