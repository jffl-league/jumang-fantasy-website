"""单命令建档新联盟配置并可选联动冷启动（add-league CLI）。"""

from __future__ import annotations

import argparse
import json
import urllib.error
from collections.abc import Callable
from pathlib import Path
from typing import Any

from src.common.config import (
    REPO_ROOT,
    list_configured_leagues,
    load_dotenv_if_present,
    load_league_config,
)
from src.common.io import atomic_write, configure_utf8_stdout
from src.common.network import network_log_context
from src.common.protocol import emit_sync, say
from src.espn.credentials import cookie_problem, read_cookies
from src.espn.discover import (
    _redact_secrets,
    fetch_league_settings,
    infer_league_config,
    validate_slug,
)


def _next_order(root: Path) -> int:
    max_order = 0
    for slug in list_configured_leagues(root):
        try:
            cfg = load_league_config(root, league=slug)
        except ValueError:
            continue
        raw = cfg.get("order")
        if isinstance(raw, int) and not isinstance(raw, bool) and raw > max_order:
            max_order = raw
    return max_order + 10


def _find_duplicate_league_id(root: Path, league_id: int, target_slug: str) -> str | None:
    for slug in list_configured_leagues(root):
        if slug == target_slug:
            continue
        try:
            cfg = load_league_config(root, league=slug)
        except ValueError:
            continue
        if cfg.get("defaultLeagueId") == league_id:
            return slug
    return None


def add_league_config(
    root: Path,
    *,
    slug: str,
    league_id: int,
    season: int | None = None,
    name: str | None = None,
    short_name: str | None = None,
    code: str | None = None,
    order: int | None = None,
    allow_unsupported: bool = False,
    overwrite: bool = False,
    dry_run: bool = False,
    run_bootstrap: bool = False,
    skip_pbp: bool = False,
    skip_long: bool = False,
    json_only: bool = False,
    settings_fetcher: Callable[..., dict[str, Any]] | None = None,
    bootstrap_runner: Callable[[list[str], Path], tuple[int, str, str]] | None = None,
) -> tuple[int, dict[str, Any]]:
    """探测 ESPN 联盟规则、写出 config/leagues/<slug>.json 并可选执行 bootstrap。"""
    try:
        clean_slug = validate_slug(slug)
    except ValueError as exc:
        return 2, {"status": "INVALID_CONFIG", "detail": str(exc), "exitCode": 2}

    target_file = root / "config" / "leagues" / f"{clean_slug}.json"
    if target_file.exists() and not overwrite:
        return 2, {
            "status": "ALREADY_EXISTS",
            "slug": clean_slug,
            "detail": f"配置文件已存在（如需覆盖请加 --overwrite）：{target_file}",
            "exitCode": 2,
        }

    dup_slug = _find_duplicate_league_id(root, league_id, clean_slug)
    if dup_slug and not overwrite:
        return 2, {
            "status": "DUPLICATE_LEAGUE_ID",
            "slug": clean_slug,
            "leagueId": league_id,
            "existingSlug": dup_slug,
            "detail": f"leagueId={league_id} 已绑定到 {dup_slug}（如需覆盖请加 --overwrite）",
            "exitCode": 2,
        }

    load_dotenv_if_present(root)
    swid, espn_s2 = read_cookies()
    if not swid or not espn_s2:
        return 3, {
            "status": "CREDENTIAL_MISSING",
            "detail": "缺少 ESPN_SWID / ESPN_S2 凭据",
            "exitCode": 3,
        }
    problem = cookie_problem(swid, espn_s2)
    if problem:
        return 3, {"status": "CREDENTIAL_INVALID_FORMAT", "detail": problem, "exitCode": 3}

    common_path = root / "config" / "rules" / "common.json"
    common_cfg: dict[str, Any] = {}
    if common_path.is_file():
        common_cfg = json.loads(common_path.read_text(encoding="utf-8"))
    resolved_season = int(season or common_cfg.get("defaultSeason") or 2026)

    fetcher = settings_fetcher or fetch_league_settings
    try:
        with network_log_context(root):
            payload = fetcher(resolved_season, league_id, swid, espn_s2, game="ffl")
    except urllib.error.HTTPError as exc:
        err_code = 4 if exc.code in (401, 403) else (5 if exc.code == 404 else 6)
        status = (
            "AUTH_FAILED" if err_code == 4 else ("NOT_FOUND" if err_code == 5 else "NETWORK_ERROR")
        )
        return err_code, {"status": status, "detail": f"HTTP {exc.code}", "exitCode": err_code}
    except Exception as exc:
        detail = _redact_secrets(f"{type(exc).__name__}: {exc}", swid, espn_s2)
        return 6, {"status": "NETWORK_ERROR", "detail": detail, "exitCode": 6}

    resolved_order = order if order is not None else _next_order(root)
    cfg, warnings = infer_league_config(
        payload,
        slug=clean_slug,
        name=name,
        short_name=short_name,
        code=code,
        order=resolved_order,
        common_cfg=common_cfg,
    )
    if warnings and not allow_unsupported:
        return 2, {
            "status": "UNSUPPORTED_FORMAT",
            "slug": clean_slug,
            "leagueId": league_id,
            "warnings": warnings,
            "detail": "；".join(warnings) + "（如确需仅生成配置请加 --allow-unsupported）",
            "exitCode": 2,
        }

    if dry_run:
        return 0, {
            "status": "DRY_RUN",
            "slug": clean_slug,
            "leagueId": league_id,
            "config": cfg,
            "warnings": warnings,
            "target": str(target_file),
            "exitCode": 0,
        }

    target_file.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(
        target_file, json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", validate_json=True
    )

    result: dict[str, Any] = {
        "status": "ADDED",
        "slug": clean_slug,
        "leagueId": league_id,
        "configPath": target_file.relative_to(root).as_posix(),
        "warnings": warnings,
        "exitCode": 0,
    }
    if run_bootstrap:
        from src.sync import cli_cmd, default_step_runner, parse_protocol_line

        cmd = cli_cmd(
            "bootstrap",
            "--root",
            str(root),
            "--league",
            clean_slug,
            "--season",
            str(resolved_season),
        )
        if skip_pbp:
            cmd.append("--skip-pbp")
        if skip_long:
            cmd.append("--skip-long")
        if json_only:
            cmd.append("--json-only")
        runner = bootstrap_runner or default_step_runner
        rc, out, _err = runner(cmd, REPO_ROOT)
        result["bootstrap"] = parse_protocol_line(out) or {"exitCode": rc}
        result["exitCode"] = rc
        if rc != 0:
            result["status"] = "BOOTSTRAP_FAILED"
            return rc, result
        result["status"] = "ADDED_AND_BOOTSTRAPPED"
    return 0, result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="自动探测 ESPN 规则并生成新盟 config/leagues/<slug>.json"
    )
    ap.add_argument("--root", help="项目根目录（默认仓库根目录）")
    ap.add_argument("--slug", required=True, help="新联盟标识（如 salarycap）")
    ap.add_argument("--league-id", type=int, required=True, help="ESPN Fantasy League ID")
    ap.add_argument("--season", type=int, help="赛季年份（默认取 common.json）")
    ap.add_argument("--name", help="联盟展示全称（默认取 ESPN 联盟名）")
    ap.add_argument("--short-name", help="切换器短名称")
    ap.add_argument("--code", help="品牌代号（如 JFFL-CAP）")
    ap.add_argument("--order", type=int, help="切换器排序权重")
    ap.add_argument("--allow-unsupported", action="store_true", help="允许对非 H2H 盟仍写出配置")
    ap.add_argument("--overwrite", action="store_true", help="覆盖已存在的同名配置或重复 leagueId")
    ap.add_argument("--dry-run", action="store_true", help="仅预览推导结果，不写盘")
    ap.add_argument("--bootstrap", action="store_true", help="建档后立即执行冷启动 bootstrap")
    ap.add_argument("--skip-pbp", action="store_true", help="传给 bootstrap 的 --skip-pbp")
    ap.add_argument("--skip-long", action="store_true", help="传给 bootstrap 的 --skip-long")
    ap.add_argument("--json-only", action="store_true", help="仅输出 SYNC_RESULT")
    args = ap.parse_args(argv)

    configure_utf8_stdout()
    root = Path(args.root).resolve() if args.root else REPO_ROOT
    rc, payload = add_league_config(
        root,
        slug=args.slug,
        league_id=args.league_id,
        season=args.season,
        name=args.name,
        short_name=args.short_name,
        code=args.code,
        order=args.order,
        allow_unsupported=args.allow_unsupported,
        overwrite=args.overwrite,
        dry_run=args.dry_run,
        run_bootstrap=args.bootstrap,
        skip_pbp=args.skip_pbp,
        skip_long=args.skip_long,
        json_only=args.json_only,
    )
    if not args.json_only:
        say(
            f"[ADD-LEAGUE] {payload.get('status')}: {payload.get('detail') or payload.get('configPath', '')}"
        )
    emit_sync(payload)
    return rc
