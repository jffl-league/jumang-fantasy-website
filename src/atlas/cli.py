"""JFFL 球员数据图鉴命令行入口：`python -m src.cli atlas <inspect|build> ...`。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from src.atlas.builder import build_atlas
from src.atlas.inspect import format_inspect_report, inspect_season
from src.common.config import REPO_ROOT, load_league_config
from src.common.io import configure_utf8_stdout
from src.common.protocol import say


def _resolve_default_season(root: Path) -> int:
    try:
        cfg = load_league_config(root)
        val = cfg.get("season") or cfg.get("defaultSeason")
        if isinstance(val, int) and not isinstance(val, bool) and val > 2000:
            return val
    except Exception:
        pass
    return 2026


def _run_inspect(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve() if args.root else REPO_ROOT
    season = int(args.season) if args.season is not None else _resolve_default_season(root)
    report = inspect_season(root, season, offline=args.offline, force=args.force)

    payload = json.dumps(report, ensure_ascii=False, sort_keys=True)
    if args.json_only:
        print(payload)
    else:
        say(format_inspect_report(report))
        print(f"ATLAS_INSPECT_RESULT {payload}")
    return 0 if report["readyForAtlas"] else 1


def _run_build(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve() if args.root else REPO_ROOT
    season = int(args.season) if args.season is not None else _resolve_default_season(root)
    out_dir = Path(args.out_dir).resolve() if args.out_dir else None
    try:
        summary = build_atlas(
            root,
            season,
            out_dir=out_dir,
            offline=args.offline,
            force=args.force,
        )
    except Exception as exc:
        err_payload = json.dumps(
            {"status": "ATLAS_FAILED", "exitCode": 1, "detail": str(exc)},
            ensure_ascii=False,
            sort_keys=True,
        )
        if args.json_only:
            print(err_payload)
        else:
            say(f"[ATLAS] 构建失败 season={season}: {exc}")
            print(f"ATLAS_BUILD_RESULT {err_payload}")
        return 1

    payload = json.dumps(summary, ensure_ascii=False, sort_keys=True)
    if args.json_only:
        print(payload)
    else:
        counts = ", ".join(f"{k}:{v}" for k, v in summary["positionCounts"].items())
        if summary.get("status") == "NO_CHANGE":
            say(
                f"[ATLAS] 无变更，跳过重建 season={season} 共 {summary['totalPlayers']} 人 ({counts})"
            )
        else:
            say(
                f"[ATLAS] 构建完成 season={season} 共 {summary['totalPlayers']} 人 ({counts}) -> {summary['outDir']}"
            )
        print(f"ATLAS_BUILD_RESULT {payload}")
    return 0


def main(argv: list[str] | None = None) -> int:
    configure_utf8_stdout()
    ap = argparse.ArgumentParser(
        prog="python -m src.cli atlas", description="JFFL 球员数据图鉴工具"
    )
    sub = ap.add_subparsers(dest="subcommand")

    p_inspect = sub.add_parser("inspect", help="拉取/校验 nflverse 6+1 表与常规赛数据完整性")
    p_inspect.add_argument("--season", type=int, help="NFL 赛季年份（默认读取 config/league.json）")
    p_inspect.add_argument("--root", help="项目根目录（默认仓库根目录）")
    p_inspect.add_argument("--offline", action="store_true", help="仅读取本地 _pbp_cache/，不联网")
    p_inspect.add_argument("--force", action="store_true", help="强制重新检查远端资源")
    p_inspect.add_argument("--json-only", action="store_true", help="仅输出结构化 JSON")

    p_build = sub.add_parser("build", help="导出 8 位置全量图鉴 JSON 分片与评级索引")
    p_build.add_argument("--season", type=int, help="NFL 赛季年份（默认读取 config/league.json）")
    p_build.add_argument("--root", help="项目根目录（默认仓库根目录）")
    p_build.add_argument("--out-dir", help="导出目录（默认 preview-fusion/atlas/data）")
    p_build.add_argument("--offline", action="store_true", help="仅读取本地 _pbp_cache/，不联网")
    p_build.add_argument("--force", action="store_true", help="强制重新检查远端资源")
    p_build.add_argument("--json-only", action="store_true", help="仅输出结构化 JSON")

    args = ap.parse_args(argv)
    if args.subcommand == "inspect":
        return _run_inspect(args)
    if args.subcommand == "build":
        return _run_build(args)

    ap.print_help(sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
