"""ESPN 原始响应 → preview-fusion/data/league.json 转换 CLI 主流程。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.common.config import REPO_ROOT, resolve_league_context
from src.common.io import atomic_write, configure_utf8_stdout
from src.common.io import make_backup as _make_backup
from src.common.protocol import emit_sync, say
from src.espn.archive import find_latest_raw
from src.espn.checkpoints import resolve_week
from src.league.avatars import localize_team_avatars
from src.league.builder import apply_league_format, build_league, validate
from src.league.diff import diff_report, substantive_changed
from src.league.friend_report import sync_friend_report
from src.league.identity import (
    apply_team_identity,
    rebuild_matchups_authoritative,
    rebuild_rosters_authoritative,
)
from src.league.manifest import write_leagues_manifest
from src.league.reconcile import assess_matchups, load_byes, release_summary
from src.league.report_full import rebuild_report_file
from src.models.odds import recompute as recompute_odds
from src.scoring.rules import write_league_scoring


def make_backup(league_file: Path, root: Path, backup_subdir: str = "_backup_sync") -> Path:
    return _make_backup(league_file, root, backup_subdir)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="ESPN payload → league.json 转换器")
    ap.add_argument("--payload", help="ESPN 原始 payload 路径（默认取 espn_raw/ 最新）")
    ap.add_argument("--root", help="项目根目录（默认脚本所在目录）")
    ap.add_argument("--league", help="联盟配置 slug（默认按 config/league.json 解析）")
    ap.add_argument("--week", type=int)
    ap.add_argument("--checkpoint", default=None, help="检查点标签 A–F")
    ap.add_argument("--dry-run", action="store_true", help="只输出 diff，不写盘")
    # 兼容旧调用：104 已正式放行，该参数不再有任何作用
    ap.add_argument("--allow-104", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--diff-limit", type=int, default=200)
    ap.add_argument("--json-only", action="store_true")
    args = ap.parse_args(argv)

    configure_utf8_stdout()

    root = Path(args.root).resolve() if args.root else REPO_ROOT
    try:
        ctx = resolve_league_context(root, args.league)
    except ValueError as e:
        say("[BUILD] 配置错误：%s" % e)
        return 1

    league_file = ctx.data_dir / "league.json"
    if not league_file.exists():
        say("[BUILD] 找不到 %s" % league_file)
        return 1
    baseline = json.loads(league_file.read_text(encoding="utf-8"))

    week = resolve_week(baseline, args.checkpoint, args.week, config=ctx.config)
    if not isinstance(week, int):
        say("[BUILD] 无法确定 week，请用 --week 指定")
        return 1
    base_week = baseline.get("week")
    cross_week = week != base_week

    payload_path = None
    if args.payload:
        payload_path = Path(args.payload)
        if not payload_path.is_absolute():
            payload_path = Path.cwd() / payload_path
    else:
        payload_path = find_latest_raw(ctx.raw_dir, week=week, season=baseline.get("season"))
    if not payload_path or not payload_path.exists():
        say("[BUILD] 找不到 payload，请用 --payload 指定或先运行 python -m src.cli fetch")
        return 1

    try:
        payload = json.loads(payload_path.read_text(encoding="utf-8"))
    except Exception as e:
        say("[BUILD] payload 解析失败：%s" % e)
        return 1

    items = ((payload.get("settings") or {}).get("scoringSettings") or {}).get("scoringItems") or []
    if not items:
        say("[BUILD] payload 缺少 scoringItems，拒绝转换")
        return 2

    byes = load_byes(root, week, data_dir=ctx.data_dir)
    if cross_week:
        say(
            "[BUILD] 跨周：基线 W%s → 本轮 W%d（ESPN 已换新对局编号，按本周 schedule 重建）"
            % (base_week, week)
        )
    verdicts = assess_matchups(payload, baseline, week, byes, cross_week)
    verdict_by_id = {v["id"]: v for v in verdicts}
    summary = release_summary(verdicts)

    holds = [v for v in verdicts if v["state"] == "hold"]
    if holds and len(holds) == len(verdicts):
        for v in holds:
            say(
                "[BUILD] 数据不一致，整轮拒绝写盘：matchup %s（%s）"
                % (v["id"], "；".join(v["reasons"]))
            )
        emit_sync(
            {
                "status": "INCONSISTENT",
                "exitCode": 2,
                "league": ctx.slug,
                "week": week,
                "checkpoint": args.checkpoint,
                "held": summary["held"],
            }
        )
        return 2
    if holds:
        for v in holds:
            say(
                "[BUILD] 警告：matchup %s 数据对不上，本场保留基线不写（%s）"
                % (v["id"], "；".join(v["reasons"]))
            )

    new = build_league(
        payload,
        baseline,
        week,
        args.checkpoint,
        verdict_by_id,
        cross_week,
        config=ctx.config,
        byes=byes,
    )
    apply_league_format(new, ctx.config)
    apply_team_identity(new, payload, ctx.config)
    avatar_summary = localize_team_avatars(new, ctx, dry_run=args.dry_run)
    rebuild_rosters_authoritative(new, payload, week, ctx.config, byes=byes)
    matchup_override = rebuild_matchups_authoritative(new["matchups"], payload, week, ctx.config)
    new["matchups"] = matchup_override["matchups"]
    odds_summary = recompute_odds(new, payload, config=ctx.config)
    rebuild_report_file(
        root,
        new,
        ctx.config,
        args.dry_run,
        data_dir=ctx.data_dir,
        force=bool(avatar_summary.get("downloaded") or avatar_summary.get("reused")),
    )
    report_summary = sync_friend_report(
        payload,
        new,
        payload_path,
        root,
        args.dry_run,
        data_dir=ctx.data_dir,
        config=ctx.config,
    )
    if not args.json_only:
        say(
            "[BUILD] 资格重算：%d 结局 / %s；分区冠军锁定 %s；出局 %s；种子顺序 %s"
            % (
                odds_summary.get("outcomes") or 0,
                odds_summary.get("method"),
                "/".join(odds_summary.get("clinchedDivisions") or []) or "无",
                "/".join(odds_summary.get("eliminated") or []) or "无",
                odds_summary.get("order"),
            )
        )

    problem = validate(new, baseline, week, cross_week)
    if problem:
        say("[BUILD] 校验失败：" + problem)
        return 2

    if not args.json_only:
        say(
            "[BUILD] payload: %s（%.1f KB）"
            % (payload_path.name, payload_path.stat().st_size / 1024)
        )
        say(
            "[BUILD] [%s] 对局 %d 场，球队 %d 支，week=%d，checkpoint=%s"
            % (ctx.slug, len(new["matchups"]), len(new["teams"]), week, args.checkpoint or "未提供")
        )
        say("[BUILD] 放行判定（数据实证：比分存在 + 块齐全 + 对得上）：")
        for v in verdicts:
            home, away = v["sides"].get("home") or {}, v["sides"].get("away") or {}
            line = "  matchup %-4s %-9s 主 %.2f=Σ%.2f 客 %.2f=Σ%.2f" % (
                v["id"],
                v["state"],
                home.get("points") or 0,
                home.get("sumStarters") or 0,
                away.get("points") or 0,
                away.get("sumStarters") or 0,
            )
            if v["reasons"]:
                line += "  ← " + "；".join(v["reasons"])
            say(line)
        say(
            "[BUILD] 放行 %d 场 %s；部分 %d 场 %s；暂不写 %d 场 %s；冻结 %d 场 %s"
            % (
                len(summary["released"]),
                summary["released"],
                len(summary["partial"]),
                summary["partial"],
                len(summary["kept"]),
                summary["kept"],
                len(summary["held"]),
                summary["held"],
            )
        )
        if args.allow_104:
            say(
                "[BUILD] 提示：--allow-104 已废弃（不再存在 matchup 级限制，104 由数据实证判定），本次忽略。"
            )

    if not substantive_changed(baseline, new):
        # NO_CHANGE 也幂等刷新 scoring.json：规则 schema 升级（如新增 sourceStats）后，
        # 即使比分未变也能在下次同步时自愈，避免旧快照永久缺失新字段。
        scoring_summary: dict[str, object] = {"status": "DRY_RUN"}
        if not args.dry_run:
            scoring_summary = write_league_scoring(
                ctx.data_dir,
                payload,
                slug=ctx.slug,
                season=new.get("season"),
                dry_run=False,
            )
            if scoring_summary.get("status") == "BUILT":
                write_leagues_manifest(root, dry_run=False)
        if not args.json_only:
            if scoring_summary.get("status") == "BUILT":
                say("[BUILD] NO_CHANGE：ESPN 数据未变，已刷新 scoring.json（结构化计分来源）。")
            else:
                say("[BUILD] NO_CHANGE：ESPN 数据与当前基线实质一致，不写盘。")
        emit_sync(
            {
                "status": "NO_CHANGE",
                "exitCode": 0,
                "league": ctx.slug,
                "week": week,
                "checkpoint": args.checkpoint,
                "release": summary,
                "odds": odds_summary,
                "report": report_summary,
                "scoring": scoring_summary,
                **({"avatars": avatar_summary} if avatar_summary.get("downloaded") else {}),
            }
        )
        return 0

    lines = diff_report(baseline, new, args.diff_limit)
    if not args.json_only:
        say("[BUILD] 变更 %d 条：" % len(lines))
        for line in lines:
            say("  " + line)

    if args.dry_run:
        if not args.json_only:
            say("[BUILD] DRY_RUN：未写盘。")
        emit_sync(
            {
                "status": "DRY_RUN",
                "exitCode": 0,
                "league": ctx.slug,
                "week": week,
                "checkpoint": args.checkpoint,
                "diffCount": len(lines),
                "release": summary,
                "odds": odds_summary,
                "report": report_summary,
                **({"avatars": avatar_summary} if avatar_summary.get("downloaded") else {}),
            }
        )
        return 0

    text = json.dumps(new, ensure_ascii=False, indent=2) + "\n"
    backup_rel = (
        ctx.backup_sync_dir.relative_to(root).as_posix()
        if ctx.backup_sync_dir.is_relative_to(root)
        else str(ctx.backup_sync_dir)
    )
    try:
        backup_dir = make_backup(league_file, root, backup_rel)
        atomic_write(league_file, text, validate_json=True)
        scoring_summary = write_league_scoring(
            ctx.data_dir,
            payload,
            slug=ctx.slug,
            season=new.get("season"),
            dry_run=False,
        )
        write_leagues_manifest(root, dry_run=False)
    except Exception as e:
        say("[BUILD] 写入失败，原文件保持不变：%s" % e)
        return 3

    if not args.json_only:
        say("[BUILD] BUILT：已原子写入 %s" % league_file.name)
        say("[BUILD] 备份：%s" % backup_dir.relative_to(root).as_posix())
    emit_sync(
        {
            "status": "BUILT",
            "exitCode": 0,
            "league": ctx.slug,
            "week": week,
            "checkpoint": args.checkpoint,
            "diffCount": len(lines),
            "release": summary,
            "odds": odds_summary,
            "report": report_summary,
            "scoring": scoring_summary,
            "backupDir": backup_dir.relative_to(root).as_posix(),
            **({"avatars": avatar_summary} if avatar_summary.get("downloaded") else {}),
        }
    )
    return 0
