"""league.json 组装、球队更新与结构合法性校验。"""

from __future__ import annotations

import copy
from datetime import UTC, datetime

from src.league.format_rules import (
    _parse_postseason_entry,
    apply_league_format,
    build_playoffs,
    extract_public_rules,
    resolve_locked_seed_map,
)
from src.league.matchups import (
    all_matchups_final,
    build_matchups,
    is_two_sided_matchup,
    rebuild_matchup,
    sync_projection,
    sync_win_probability,
)
from src.league.roster import build_roster, round2

__all__ = [
    "_parse_postseason_entry",
    "all_matchups_final",
    "apply_league_format",
    "build_league",
    "build_matchups",
    "build_playoffs",
    "build_teams",
    "extract_public_rules",
    "is_two_sided_matchup",
    "rebuild_matchup",
    "resolve_locked_seed_map",
    "sync_projection",
    "sync_win_probability",
    "validate",
]


def build_teams(
    payload,
    baseline,
    week,
    cross_week=False,
    *,
    locked_seeds=None,
    lock_postseason_seeds=True,
    byes=None,
):
    espn_by_id = {t.get("id"): t for t in (payload.get("teams") or [])}
    reg_weeks = int((baseline.get("playoffs") or {}).get("regularSeasonWeeks") or 14)
    current_period = (
        (payload.get("status") or {}).get("currentMatchupPeriod")
        or baseline.get("matchupPeriod")
        or week
    )
    is_postseason = (isinstance(week, int) and week > reg_weeks) or (
        isinstance(current_period, int) and current_period > reg_weeks
    )
    out = []
    for base_team in baseline.get("teams") or []:
        team = copy.deepcopy(base_team)
        src = espn_by_id.get(team.get("id"))
        if src:
            record = src.get("record") or {}
            overall = record.get("overall") or {}
            if "wins" in overall:
                team["wins"] = overall["wins"]
                team["losses"] = overall["losses"]
                team["ties"] = overall["ties"]
                if overall.get("percentage") is not None:
                    team["winRate"] = overall["percentage"]
                team["pointsFor"] = round2(overall.get("pointsFor"))
                team["pointsAgainst"] = round2(overall.get("pointsAgainst"))
                if overall.get("streakType"):
                    team["streak"] = {
                        "streakType": overall["streakType"],
                        "streakLength": overall.get("streakLength", 0),
                    }
            division = record.get("division") or {}
            if "wins" in division:
                team["divisionRecord"] = {
                    "wins": division["wins"],
                    "losses": division["losses"],
                    "ties": division["ties"],
                }
            if is_postseason and lock_postseason_seeds:
                if locked_seeds and team.get("id") in locked_seeds:
                    team["rank"] = locked_seeds[team["id"]]
                elif isinstance(base_team.get("rank"), int) and base_team["rank"] > 0:
                    team["rank"] = base_team["rank"]
                elif src.get("playoffSeed") is not None:
                    team["rank"] = src["playoffSeed"]
            elif src.get("playoffSeed") is not None:
                team["rank"] = src["playoffSeed"]
            elif is_postseason and isinstance(base_team.get("rank"), int) and base_team["rank"] > 0:
                team["rank"] = base_team["rank"]
            roster = build_roster(src, base_team, week, cross_week, byes=byes)
            # ESPN 尚未为本周放出阵容时（A 检查点常见）沿用上一版，避免红黑榜被清空
            if roster:
                team["roster"] = roster
            else:
                kept_roster = copy.deepcopy(base_team.get("roster") or [])
                for r in kept_roster:
                    r["points"] = None
                    r["scoringContributions"] = {}
                team["roster"] = kept_roster
        out.append(team)
    return out


def build_league(
    payload, baseline, week, checkpoint, verdicts=None, cross_week=False, *, config=None, byes=None
):
    now = datetime.now(UTC)
    season = payload.get("seasonId") or baseline.get("season")
    cfg = config if isinstance(config, dict) else {}
    locked_seeds = resolve_locked_seed_map(season, config)
    teams = build_teams(
        payload,
        baseline,
        week,
        cross_week,
        locked_seeds=locked_seeds,
        lock_postseason_seeds=bool(cfg.get("lockPostseasonSeeds", True)),
        byes=byes,
    )
    matchups = build_matchups(payload, baseline, week, verdicts, cross_week)
    settings = payload.get("settings") or {}
    status = payload.get("status") or {}

    all_final = all_matchups_final(matchups)
    league_id = payload.get("id") or baseline.get("leagueId")
    league_name = settings.get("name") or baseline.get("leagueName")

    # 按基线键顺序填充，保证 diff 与序列化稳定
    out = {}
    for key in baseline:
        if key == "schemaVersion":
            out[key] = baseline.get("schemaVersion", 1)
        elif key == "leagueId":
            out[key] = league_id
        elif key == "leagueName":
            out[key] = league_name
        elif key == "season":
            out[key] = payload.get("seasonId") or baseline.get("season")
        elif key == "week":
            out[key] = week
        elif key == "matchupPeriod":
            out[key] = status.get("currentMatchupPeriod") or baseline.get("matchupPeriod")
        elif key == "syncedAt":
            out[key] = now.isoformat(timespec="microseconds")
        elif key == "standingsUpdatedAt":
            out[key] = status.get("standingsUpdateDate") or baseline.get("standingsUpdatedAt")
        elif key == "syncMode":
            out[key] = "snapshot"
        elif key == "seasonType":
            out[key] = baseline.get("seasonType", 2)
        elif key == "phase":
            out[key] = "closed" if all_final else "current"
        elif key == "lastSync":
            out[key] = {
                "syncedAt": now.isoformat(timespec="microseconds"),
                "checkpoint": checkpoint,
            }
        elif key == "teams":
            out[key] = teams
        elif key == "matchups":
            out[key] = matchups
        elif key == "playoffs":
            out[key] = build_playoffs(payload, baseline)
        elif key == "rules" and isinstance(config, dict):
            out[key] = extract_public_rules(config)
        elif key == "league":
            out[key] = {"id": league_id, "name": league_name}
        else:
            out[key] = copy.deepcopy(baseline.get(key))
    return out


def validate(new, baseline, week, cross_week=False):
    """返回错误说明或 None。"""
    if not isinstance(new.get("teams"), list) or not new["teams"]:
        return "teams 为空"
    if len(new["teams"]) != len(baseline.get("teams") or []):
        return "teams 数量不一致：%d vs %d" % (len(new["teams"]), len(baseline.get("teams") or []))
    if not isinstance(new.get("matchups"), list) or not new["matchups"]:
        return "matchups 为空"
    old_ids = [m.get("id") for m in baseline.get("matchups") or []]
    new_ids = [m.get("id") for m in new["matchups"]]
    if len(set(new_ids)) != len(new_ids):
        return "matchups id 有重复：%r" % new_ids

    seen = []
    for m in new["matchups"]:
        sides = m.get("sides") or {}
        for side in ("home", "away"):
            side_obj = sides.get(side)
            tid = side_obj.get("teamId") if isinstance(side_obj, dict) else None
            if tid is not None:
                seen.append(tid)
    if len(set(seen)) != len(seen):
        return "matchups 存在重复出场的球队：%r" % seen

    is_playoffs = any(m.get("playoffTierType") not in (None, "NONE") for m in new["matchups"])
    if cross_week:
        if is_playoffs:
            if not (1 <= len(new_ids) <= len(new["teams"])):
                return "季后赛 matchups 场次异常：%d" % len(new_ids)
        elif len(new_ids) != len(old_ids):
            return "matchups 场次不一致：%d vs %d" % (len(new_ids), len(old_ids))
        if len(seen) < 2:
            return "跨周后有效参赛球队过少：%r" % seen
    elif old_ids != new_ids:
        old_seen = []
        for m in baseline.get("matchups") or []:
            sides = m.get("sides") or {}
            for side in ("home", "away"):
                side_obj = sides.get(side)
                tid = side_obj.get("teamId") if isinstance(side_obj, dict) else None
                if tid is not None:
                    old_seen.append(tid)
        valid_count = (
            1 <= len(new_ids) <= len(new["teams"]) if is_playoffs else len(new_ids) == len(old_ids)
        )
        if not (len(seen) >= 2 and set(seen) == set(old_seen) and valid_count):
            return "matchups id 与基线不一致：%r vs %r" % (new_ids, old_ids)
    if new.get("season") != baseline.get("season"):
        return "season 不一致：%r vs %r" % (new.get("season"), baseline.get("season"))
    if new.get("week") != week:
        return "week 不一致：%r vs %r" % (new.get("week"), week)
    try:
        datetime.fromisoformat(new["syncedAt"])
    except Exception:
        return "syncedAt 不是合法 ISO8601：%r" % new.get("syncedAt")
    for team in new["teams"]:
        if not isinstance(team.get("roster"), list):
            return "teams[%s].roster 不是数组" % team.get("id")
    return None
