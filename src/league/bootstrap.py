"""从 ESPN 原始 payload 冷启动初始化新联盟数据目录与初始 league.json。"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.common.config import REPO_ROOT, LeagueContext, resolve_league_context
from src.common.io import atomic_write, configure_utf8_stdout
from src.common.protocol import emit_sync, say
from src.league.avatars import localize_team_avatars
from src.league.builder import (
    apply_league_format,
    build_playoffs,
    extract_public_rules,
    rebuild_matchup,
    resolve_locked_seed_map,
    validate,
)
from src.league.friend_report import sync_friend_report
from src.league.identity import extract_team_identities
from src.league.manifest import write_leagues_manifest
from src.league.report_full import rebuild_report_file
from src.league.roster import build_roster, round2
from src.models.odds import recompute as recompute_odds
from src.scoring.rules import write_league_scoring


def _build_divisions(payload: dict[str, Any], cfg: dict[str, Any]) -> list[dict[str, Any]]:
    sched_cfg = (payload.get("settings") or {}).get("scheduleSettings") or {}
    raw_divs = sched_cfg.get("divisions") or []
    out: list[dict[str, Any]] = []
    for d in raw_divs:
        if isinstance(d, dict) and d.get("id") is not None:
            out.append({"id": d["id"], "name": str(d.get("name") or f"Division {d['id']}")})
    if not out:
        div_count = int(cfg.get("divisions") or 1)
        out = [
            {"id": i, "name": "League Standings" if div_count == 1 else f"Division {i + 1}"}
            for i in range(div_count)
        ]
    return out


def _build_playoffs_skeleton(payload: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    sched_cfg = (payload.get("settings") or {}).get("scheduleSettings") or {}
    reg_weeks = int(cfg.get("regularSeasonWeeks") or sched_cfg.get("matchupPeriodCount") or 14)
    team_count = int(cfg.get("playoffTeams") or sched_cfg.get("playoffTeamCount") or 7)
    round_len = int(sched_cfg.get("playoffMatchupPeriodLength") or 1)
    raw_periods = sched_cfg.get("matchupPeriods")
    has_sep = bool(cfg.get("hasSeparatePlayoffPeriods", True))
    rounds = (2 if team_count == 4 else 3) if has_sep else 0
    periods = (
        {str(k): list(v) for k, v in raw_periods.items()}
        if isinstance(raw_periods, dict) and raw_periods
        else {
            str(p): (
                [p]
                if p <= reg_weeks
                else list(
                    range(
                        reg_weeks + 1 + (p - reg_weeks - 1) * round_len,
                        reg_weeks + 1 + (p - reg_weeks) * round_len,
                    )
                )
            )
            for p in range(1, reg_weeks + rounds + 1)
        }
    )
    playoffs: dict[str, Any] = {
        "teamCount": team_count,
        "regularSeasonWeeks": reg_weeks,
        "roundLength": round_len,
        "reseed": bool(cfg.get("reseed", sched_cfg.get("playoffReseed", True))),
        "matchupPeriods": periods,
    }
    return build_playoffs(payload, {"playoffs": playoffs})


def build_initial_league(
    payload: dict[str, Any],
    cfg: dict[str, Any],
    *,
    week: int | None = None,
    checkpoint: str | None = None,
) -> dict[str, Any]:
    """零基线冷启动构建完整 league.json，所有球队身份、阵容与赛果均取自 payload。"""
    now = datetime.now(UTC)
    settings = payload.get("settings") or {}
    status = payload.get("status") or {}
    season = int(payload.get("seasonId") or cfg.get("defaultSeason") or 2026)
    resolved_week = int(
        week
        or status.get("currentMatchupPeriod")
        or payload.get("scoringPeriodId")
        or cfg.get("defaultWeek")
        or 1
    )
    league_id = payload.get("id") or cfg.get("defaultLeagueId")
    league_name = settings.get("name") or cfg.get("name") or f"League {league_id}"

    ident_map = extract_team_identities(payload)
    locked_seeds = resolve_locked_seed_map(season, cfg)
    playoffs = _build_playoffs_skeleton(payload, cfg)
    reg_weeks = int(playoffs.get("regularSeasonWeeks") or 14)
    is_postseason = resolved_week > reg_weeks
    lock_postseason = bool(cfg.get("lockPostseasonSeeds", True))

    teams: list[dict[str, Any]] = []
    for src in payload.get("teams") or []:
        if not isinstance(src, dict):
            continue
        tid = src.get("id")
        if tid is None:
            continue
        ident = ident_map.get(tid, {})
        record = src.get("record") or {}
        overall = record.get("overall") or {}
        division = record.get("division") or {}
        rank = (
            locked_seeds[tid]
            if (is_postseason and lock_postseason and locked_seeds and tid in locked_seeds)
            else (src.get("playoffSeed") or 0)
        )
        team_obj: dict[str, Any] = {
            "id": tid,
            "name": ident.get("name") or src.get("name") or f"Team {tid}",
            "divisionId": src.get("divisionId", 0),
            "abbrev": ident.get("abbrev") or src.get("abbrev") or f"T{tid}",
            "managers": ident.get("managers") or [],
            "logo": ident.get("logo") or src.get("logo") or "",
            "rank": rank,
            "wins": int(overall.get("wins") or 0),
            "losses": int(overall.get("losses") or 0),
            "ties": int(overall.get("ties") or 0),
            "winRate": overall.get("percentage") if overall.get("percentage") is not None else 0.0,
            "pointsFor": round2(overall.get("pointsFor") or 0.0),
            "pointsAgainst": round2(overall.get("pointsAgainst") or 0.0),
            "divisionRecord": {
                "wins": int(division.get("wins") or 0),
                "losses": int(division.get("losses") or 0),
                "ties": int(division.get("ties") or 0),
            },
            "roster": build_roster(src, {"roster": []}, resolved_week, cross_week=True),
        }
        if overall.get("streakType"):
            team_obj["streak"] = {
                "streakType": overall["streakType"],
                "streakLength": overall.get("streakLength", 0),
            }
        teams.append(team_obj)

    espn_sched = {
        s.get("id"): s
        for s in (payload.get("schedule") or [])
        if isinstance(s, dict) and s.get("matchupPeriodId") == resolved_week
    }
    matchups = [
        rebuild_matchup(espn_sched[mid], resolved_week, now)
        for mid in sorted(espn_sched, key=lambda x: (x is None, x))
    ]
    all_final = bool(matchups) and all(m.get("status") == "final" for m in matchups)

    league: dict[str, Any] = {
        "schemaVersion": 1,
        "leagueId": league_id,
        "leagueName": league_name,
        "season": season,
        "week": resolved_week,
        "matchupPeriod": status.get("currentMatchupPeriod") or resolved_week,
        "syncedAt": now.isoformat(timespec="microseconds"),
        "standingsUpdatedAt": status.get("standingsUpdateDate") or 0,
        "syncMode": "snapshot",
        "teams": teams,
        "matchups": matchups,
        "divisions": _build_divisions(payload, cfg),
        "playoffs": playoffs,
        "rules": extract_public_rules(cfg),
        "oddsModel": {},
        "seasonType": 2,
        "phase": "closed" if all_final else "current",
        "league": {"id": league_id, "name": league_name},
        "lastSync": {
            "syncedAt": now.isoformat(timespec="microseconds"),
            "checkpoint": checkpoint or "INIT",
        },
    }
    apply_league_format(league, cfg)
    recompute_odds(league, payload, config=cfg)
    return league


def init_league_from_payload(
    root: Path,
    ctx: LeagueContext,
    payload_path: Path,
    *,
    week: int | None = None,
    dry_run: bool = False,
    overwrite: bool = False,
) -> dict[str, Any]:
    """根据已归档 payload 为目标联盟生成初始 league.json 与辅助数据骨架。"""
    league_file = ctx.data_dir / "league.json"
    if league_file.exists() and not overwrite:
        return {
            "status": "ALREADY_EXISTS",
            "exitCode": 2,
            "league": ctx.slug,
            "detail": f"目标文件已存在（防误覆盖，需 --overwrite 才允许重写）：{league_file}",
        }

    payload = json.loads(payload_path.read_text(encoding="utf-8"))
    league = build_initial_league(payload, ctx.config, week=week)
    problem = validate(league, league, int(league["week"]), cross_week=True)
    if problem:
        return {"status": "INVALID_PAYLOAD", "exitCode": 2, "league": ctx.slug, "detail": problem}

    if dry_run:
        return {
            "status": "DRY_RUN",
            "exitCode": 0,
            "league": ctx.slug,
            "season": league["season"],
            "week": league["week"],
            "teams": len(league["teams"]),
            "matchups": len(league["matchups"]),
            "target": str(league_file),
        }

    avatar_summary = localize_team_avatars(league, ctx, dry_run=False)
    ctx.data_dir.mkdir(parents=True, exist_ok=True)
    atomic_write(
        league_file,
        json.dumps(league, ensure_ascii=False, indent=2) + "\n",
        validate_json=True,
    )

    report_rebuild = rebuild_report_file(
        root, league, ctx.config, dry_run=False, data_dir=ctx.data_dir, force=True
    )
    report_sync = sync_friend_report(
        payload,
        league,
        payload_path,
        root,
        dry_run=False,
        data_dir=ctx.data_dir,
        config=ctx.config,
    )

    history_file = ctx.data_dir / "matchup-history.json"
    if not history_file.exists():
        atomic_write(
            history_file,
            json.dumps({"schemaVersion": 1, "matchups": {}}, ensure_ascii=False, indent=2) + "\n",
            validate_json=True,
        )
    seed_file = ctx.data_dir / "pbp-seed.json"
    if not seed_file.exists():
        atomic_write(
            seed_file,
            json.dumps({"schemaVersion": 1, "matchups": []}, ensure_ascii=False, indent=2) + "\n",
            validate_json=True,
        )

    scoring_summary = write_league_scoring(
        ctx.data_dir,
        payload,
        slug=ctx.slug,
        season=league.get("season"),
        dry_run=False,
    )
    manifest_res = write_leagues_manifest(root, dry_run=False)

    return {
        "status": "INITIALIZED",
        "exitCode": 0,
        "league": ctx.slug,
        "leagueId": league["leagueId"],
        "season": league["season"],
        "week": league["week"],
        "teams": len(league["teams"]),
        "matchups": len(league["matchups"]),
        "reportRebuild": report_rebuild,
        "reportSync": report_sync,
        "avatars": avatar_summary,
        "scoring": scoring_summary,
        "manifest": manifest_res,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="从 ESPN payload 冷启动初始化新联盟数据目录")
    ap.add_argument("--league", required=True, help="目标联盟配置 slug")
    ap.add_argument("--root", help="项目根目录（默认仓库根目录）")
    ap.add_argument("--payload", help="ESPN 原始 payload 路径（默认取该盟 rawDir 下最新）")
    ap.add_argument("--week", type=int, help="覆盖初始周次")
    ap.add_argument("--overwrite", action="store_true", help="允许覆盖已存在的 league.json")
    ap.add_argument("--dry-run", action="store_true", help="只校验与预览，不写盘")
    ap.add_argument("--json-only", action="store_true", help="仅输出 SYNC_RESULT")
    args = ap.parse_args(argv)

    configure_utf8_stdout()
    root = Path(args.root).resolve() if args.root else REPO_ROOT
    try:
        ctx = resolve_league_context(root, args.league)
    except ValueError as e:
        emit_sync({"status": "INVALID_CONFIG", "detail": str(e), "exitCode": 2})
        return 2

    if args.payload:
        payload_path = Path(args.payload)
        if not payload_path.is_absolute():
            payload_path = Path.cwd() / payload_path
    else:
        archives = sorted(ctx.raw_dir.glob("espn_*.json"), key=lambda p: p.stat().st_mtime)
        payload_path = archives[-1] if archives else None

    if not payload_path or not payload_path.is_file():
        detail = f"未找到 {ctx.slug} 的 ESPN payload（请先 fetch 或通过 --payload 指定）"
        if not args.json_only:
            say("[INIT] " + detail)
        emit_sync({"status": "INPUT_ERROR", "detail": detail, "exitCode": 1})
        return 1

    res = init_league_from_payload(
        root,
        ctx,
        payload_path,
        week=args.week,
        dry_run=args.dry_run,
        overwrite=args.overwrite,
    )
    if not args.json_only:
        say(
            "[INIT] [%s] %s (teams=%s, matchups=%s)"
            % (ctx.slug, res.get("status"), res.get("teams", "-"), res.get("matchups", "-"))
        )
    emit_sync(res)
    return int(res.get("exitCode", 0))
