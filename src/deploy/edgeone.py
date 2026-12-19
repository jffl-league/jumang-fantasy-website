"""腾讯云 EdgeOne Makers 一键部署适配器（含白名单打包与凭据防泄露门禁）。"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from src.common.config import REPO_ROOT, load_dotenv_if_present, load_league_config
from src.common.io import configure_utf8_stdout
from src.common.protocol import emit_sync, redact, say
from src.deploy.pack import build_zip, default_out_path, resolve_site_dir, stage_site, validate_site

DEFAULT_PROJECT_NAME = "jumang-fantasy-football-league"
DEFAULT_DOMAIN = "jumangfantasyfootball.cn"
DEFAULT_ENVIRONMENT = "production"
DEFAULT_AREA = "chinese-mainland"
VALID_AREAS = ("global", "overseas", "chinese-mainland")
AREA_ALIASES = {"china": "chinese-mainland"}
_TRANSIENT_ERROR_MARKERS = (
    "status code 500",
    "status code 502",
    "status code 503",
    "status code 504",
    "status code 520",
    "status code 521",
    "status code 522",
    "status code 524",
    "status code 429",
    "(500)",
    "(502)",
    "(503)",
    "(504)",
    "(520)",
    "(521)",
    "(522)",
    "(524)",
    "(429)",
    "etimedout",
    "econnreset",
    "econnrefused",
    "enetunreach",
    "ehostunreach",
    "epipe",
    "enotfound",
    "socket hang up",
    "eai_again",
    "fetch failed",
    "timed out",
    "connect timeout",
    "headers timeout",
    "body timeout",
    "und_err_",
    "client network socket disconnected",
    "err_network",
    "network error",
    "bad gateway",
    "service unavailable",
    "gateway timeout",
    "check and set region failed",
)
_AMBIGUOUS_TOKEN_ERROR_MARKER = "invalid edgeone_pages_api_token"


def _is_transient_deploy_error(stdout: str, stderr: str) -> bool:
    """判定是否为跨区访问 EdgeOne 网关导致的瞬态超时/5xx 错误。"""
    combined = f"{stdout}\n{stderr}".lower()
    return any(marker in combined for marker in _TRANSIENT_ERROR_MARKERS)


def _is_ambiguous_token_error(stdout: str, stderr: str) -> bool:
    """edgeone CLI 在区域探测超时时偶发误报 Invalid EDGEONE_PAGES_API_TOKEN，允许复核 1 次。"""
    return _AMBIGUOUS_TOKEN_ERROR_MARKER in f"{stdout}\n{stderr}".lower()


def resolve_deploy_config(
    root: Path,
    *,
    project: str | None = None,
    environment: str | None = None,
    area: str | None = None,
) -> dict[str, str]:
    """按 CLI > 环境变量 > config/league.json > 默认值 解析 EdgeOne 部署配置。"""
    cfg = load_league_config(root)
    raw_dep = cfg.get("deploy")
    dep: dict[str, Any] = raw_dep if isinstance(raw_dep, dict) else {}
    raw_area = str(area or os.environ.get("EDGEONE_AREA") or dep.get("area") or DEFAULT_AREA)
    return {
        "provider": str(dep.get("provider") or "edgeone"),
        "projectName": str(
            project
            or os.environ.get("EDGEONE_PROJECT_NAME")
            or dep.get("projectName")
            or DEFAULT_PROJECT_NAME
        ),
        "domain": str(dep.get("domain") or DEFAULT_DOMAIN),
        "environment": str(
            environment
            or os.environ.get("EDGEONE_ENV")
            or dep.get("environment")
            or DEFAULT_ENVIRONMENT
        ),
        "area": AREA_ALIASES.get(raw_area, raw_area),
    }


def resolve_edgeone_token() -> str:
    """从进程环境变量读取 EdgeOne API Token（不打印、不落盘）。"""
    return os.environ.get("EDGEONE_API_TOKEN", "").strip()


def build_deploy_command(
    target_dir: Path,
    project: str,
    environment: str,
    area: str,
    token: str,
    cli_bin: str | None = None,
) -> list[str]:
    """构建跨平台 EdgeOne Makers CLI 部署命令（优先直调 edgeone，其次 npx）。"""
    direct = cli_bin or os.environ.get("EDGEONE_BIN") or shutil.which("edgeone")
    args = [
        "makers",
        "deploy",
        str(target_dir),
        "-n",
        project,
        "-e",
        environment,
        "--area",
        area,
        "-t",
        token,
        "--json",
    ]
    if direct:
        return [direct, *args]
    npx_bin = shutil.which("npx") or ("npx.cmd" if os.name == "nt" else "npx")
    return [npx_bin, "--yes", "edgeone", *args]


def mask_command(cmd: list[str], token: str = "") -> list[str]:
    """对命令参数中的 `-t` / `--token` 值与真实密钥做脱敏掩码。"""
    masked: list[str] = []
    hide_next = False
    for part in cmd:
        if hide_next:
            masked.append("***")
            hide_next = False
            continue
        if part in ("-t", "--token"):
            masked.append(part)
            hide_next = True
            continue
        if token and token in part:
            masked.append(part.replace(token, "***"))
            continue
        masked.append(part)
    return masked


def _extract_deploy_url(stdout: str) -> str | None:
    """从 EdgeOne CLI 输出（优先 JSON 行，其次文本提示）提取部署访问 URL。"""
    for line in reversed(stdout.splitlines()):
        stripped = line.strip()
        if stripped.startswith("{") and stripped.endswith("}"):
            try:
                parsed = json.loads(stripped)
                if isinstance(parsed, dict) and parsed.get("url"):
                    return str(parsed["url"])
            except json.JSONDecodeError:
                pass
    match = re.search(r"Deploy URL:\s*(https?://\S+)", stdout)
    return match.group(1) if match else None


def deploy_site(
    root: Path,
    *,
    site_dir: str | Path | None = None,
    project: str | None = None,
    environment: str | None = None,
    area: str | None = None,
    token: str | None = None,
    dry_run: bool = False,
    zip_only: bool = False,
    json_only: bool = False,
    cli_bin: str | None = None,
    runner: Callable[..., Any] = subprocess.run,
    max_retries: int = 4,
    retry_delay: float = 10.0,
    max_retry_delay: float = 60.0,
    attempt_timeout: float | None = 180.0,
) -> int:
    """校验静态站白名单与凭据泄露后，执行 zip 打包或 EdgeOne Makers 一键部署。"""
    load_dotenv_if_present(root)
    cfg = resolve_deploy_config(root, project=project, environment=environment, area=area)
    site = resolve_site_dir(root, site_dir)

    rel, missing, bad = validate_site(site)
    if missing:
        if not json_only:
            say("[DEPLOY] 缺少必要发布文件：%s" % ", ".join(missing))
        emit_sync(
            {
                "status": "MISSING_FILES",
                "exitCode": 1,
                "missing": missing,
                "project": cfg["projectName"],
            }
        )
        return 1
    if bad:
        if not json_only:
            say("[DEPLOY] 拦截到疑似凭据泄露：%s" % ", ".join(bad))
        emit_sync(
            {
                "status": "CREDENTIAL_RISK",
                "exitCode": 2,
                "risks": bad,
                "project": cfg["projectName"],
            }
        )
        return 2

    if zip_only:
        out_zip = default_out_path(root, site)
        summary = build_zip(site, out_zip, rel)
        summary.pop("names", None)
        if not json_only:
            say("[DEPLOY] 已生成部署 zip：%s（%d 文件）" % (out_zip.name, summary["entries"]))
        emit_sync(
            {
                "status": "PACKED",
                "exitCode": 0,
                "project": cfg["projectName"],
                "domain": cfg["domain"],
                **summary,
            }
        )
        return 0

    resolved_token = token if token is not None else resolve_edgeone_token()

    with tempfile.TemporaryDirectory(prefix="jffl_edgeone_") as tmp_dir:
        stage_dir = Path(tmp_dir)
        copied = stage_site(site, stage_dir, rel)
        cmd = build_deploy_command(
            stage_dir,
            cfg["projectName"],
            cfg["environment"],
            cfg["area"],
            resolved_token or "<EDGEONE_API_TOKEN>",
            cli_bin=cli_bin,
        )
        masked_cmd = mask_command(cmd, resolved_token)

        if dry_run:
            if not json_only:
                say(
                    "[DEPLOY] DRY_RUN：白名单 %d 文件通过安全校验 → %s (%s / %s)"
                    % (copied, cfg["projectName"], cfg["environment"], cfg["area"])
                )
            emit_sync(
                {
                    "status": "DRY_RUN",
                    "exitCode": 0,
                    "provider": cfg["provider"],
                    "project": cfg["projectName"],
                    "domain": cfg["domain"],
                    "environment": cfg["environment"],
                    "area": cfg["area"],
                    "entries": copied,
                    "tokenPresent": bool(resolved_token),
                    "command": masked_cmd,
                }
            )
            return 0

        if not resolved_token:
            detail = "缺少 EDGEONE_API_TOKEN；请在运行环境变量或项目根目录 .env 中设置。"
            if not json_only:
                say("[DEPLOY] TOKEN_MISSING: " + detail)
            emit_sync(
                {
                    "status": "TOKEN_MISSING",
                    "exitCode": 3,
                    "project": cfg["projectName"],
                    "domain": cfg["domain"],
                    "detail": detail,
                }
            )
            return 3

        if not json_only:
            say(
                "[DEPLOY] 正在上传 %d 个文件到 EdgeOne Makers (%s / %s)..."
                % (copied, cfg["projectName"], cfg["environment"])
            )
        proc: Any = None
        attempts_used = 0
        for attempt in range(max_retries + 1):
            attempts_used = attempt + 1
            run_kwargs: dict[str, Any] = {
                "cwd": str(root),
                "capture_output": True,
                "text": True,
                "check": False,
            }
            if attempt_timeout is not None:
                run_kwargs["timeout"] = attempt_timeout
            try:
                proc = runner(cmd, **run_kwargs)
            except FileNotFoundError as e:
                detail = redact("未找到 EdgeOne CLI / npx：%s" % e, resolved_token)
                if not json_only:
                    say("[DEPLOY] CLI_MISSING: " + detail)
                emit_sync(
                    {
                        "status": "CLI_MISSING",
                        "exitCode": 4,
                        "project": cfg["projectName"],
                        "detail": detail,
                    }
                )
                return 4
            except subprocess.TimeoutExpired as e:
                raw_out = e.stdout or ""
                raw_err = e.stderr or ""
                out_part = (
                    raw_out.decode("utf-8", errors="replace")
                    if isinstance(raw_out, bytes)
                    else str(raw_out)
                )
                err_part = (
                    raw_err.decode("utf-8", errors="replace")
                    if isinstance(raw_err, bytes)
                    else str(raw_err)
                )
                timeout_msg = f"EdgeOne deploy timed out after {attempt_timeout}s"
                combined_err = f"{err_part}\n{timeout_msg}".strip()
                proc = subprocess.CompletedProcess(cmd, 124, stdout=out_part, stderr=combined_err)
            if proc.returncode == 0:
                break
            delay = min(max_retry_delay, retry_delay * (2**attempt))
            if attempt < max_retries and _is_transient_deploy_error(
                proc.stdout or "", proc.stderr or ""
            ):
                if not json_only:
                    say(
                        "[DEPLOY] 检测到 EdgeOne 网关瞬态错误，%gs 后进行第 %d/%d 次重试..."
                        % (delay, attempt + 1, max_retries)
                    )
                if delay > 0:
                    time.sleep(delay)
                continue
            if (
                attempt == 0
                and max_retries > 0
                and _is_ambiguous_token_error(proc.stdout or "", proc.stderr or "")
            ):
                if not json_only:
                    say(
                        "[DEPLOY] EdgeOne 返回疑似被网络超时掩盖的鉴权报错，%gs 后复核重试 1 次..."
                        % delay
                    )
                if delay > 0:
                    time.sleep(delay)
                continue
            break

    out_text = redact((proc.stdout or "").strip(), resolved_token)
    err_text = redact((proc.stderr or "").strip(), resolved_token)
    if proc.returncode != 0:
        if not json_only:
            say("[DEPLOY] DEPLOY_FAILED (rc=%s): %s" % (proc.returncode, err_text or out_text))
        fail_payload: dict[str, Any] = {
            "status": "DEPLOY_FAILED",
            "exitCode": 4,
            "returncode": proc.returncode,
            "project": cfg["projectName"],
            "domain": cfg["domain"],
            "environment": cfg["environment"],
            "area": cfg["area"],
            "stdout": out_text[-800:],
            "stderr": err_text[-800:],
        }
        if attempts_used > 1:
            fail_payload["attempts"] = attempts_used
        emit_sync(fail_payload)
        return 4

    deploy_url = _extract_deploy_url(out_text)
    if not json_only:
        say(
            "[DEPLOY] DEPLOYED：%s（%d 文件 → %s）"
            % (cfg["projectName"], copied, deploy_url or cfg["domain"])
        )
    result_payload: dict[str, Any] = {
        "status": "DEPLOYED",
        "exitCode": 0,
        "provider": cfg["provider"],
        "project": cfg["projectName"],
        "domain": cfg["domain"],
        "environment": cfg["environment"],
        "area": cfg["area"],
        "entries": copied,
        "stdout": out_text[-800:],
    }
    if attempts_used > 1:
        result_payload["attempts"] = attempts_used
    if deploy_url:
        result_payload["deployUrl"] = deploy_url
    emit_sync(result_payload)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="腾讯云 EdgeOne Makers 一键部署")
    ap.add_argument("--root", help="项目根目录（默认仓库根目录）")
    ap.add_argument(
        "--site-dir", help="待部署静态站点目录（相对 root 或绝对路径，默认 preview-fusion）"
    )
    ap.add_argument("--project", help="覆盖 EdgeOne Makers 项目名")
    ap.add_argument("--env", choices=("production", "preview"), help="目标环境（默认 production）")
    ap.add_argument("--area", choices=VALID_AREAS, help="加速区域（默认 chinese-mainland）")
    ap.add_argument(
        "--max-retries",
        type=int,
        default=4,
        help="EdgeOne 网络/瞬态错误最大重试次数（默认 4）",
    )
    ap.add_argument("--dry-run", action="store_true", help="仅校验站点文件与命令，不实际上传")
    ap.add_argument("--zip-only", action="store_true", help="仅生成腾讯云部署 zip 包")
    ap.add_argument("--json-only", action="store_true", help="仅输出 SYNC_RESULT")
    args = ap.parse_args(argv)

    configure_utf8_stdout()
    root = Path(args.root).resolve() if args.root else REPO_ROOT
    return deploy_site(
        root,
        site_dir=args.site_dir,
        project=args.project,
        environment=args.env,
        area=args.area,
        dry_run=args.dry_run,
        zip_only=args.zip_only,
        json_only=args.json_only,
        max_retries=args.max_retries,
    )
