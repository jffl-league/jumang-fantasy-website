"""league.json 组装、赛果/预计分更新与结构合法性校验。"""

from __future__ import annotations

import copy
from datetime import UTC, datetime

from src.common.config import load_league_config
from src.common.constants import PROJ_EPSILON
from src.league.roster import build_roster, round2


def resolve_locked_seed_map(season, config=None):
    """返回配置中按赛季锁定的常规赛种子映射 {team_id: rank}。"""
    cfg = config if isinstance(config, dict) else load_league_config()
    locked_map = cfg.get("lockedPlayoffSeeds") or {}
    if not isinstance(locked_map, dict) or season is None:
        return {}
    seq = locked_map.get(str(season))
    if seq is None:
        seq = locked_map.get(season)
    if not isinstance(seq, list) or not seq:
        return {}
    if not all(isinstance(tid, int) and not isinstance(tid, bool) for tid in seq):
        return {}
    if len(set(seq)) != len(seq):
        return {}
    return {tid: idx + 1 for idx, tid in enumerate(seq)}


def build_teams(
    payload,
    baseline,
    week,
    cross_week=False,
    *,
    locked_seeds=None,
    lock_postseason_seeds=True,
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
            roster = build_roster(src, base_team, week, cross_week)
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


def sync_win_probability(match, src, now):
    """刷新对局的 ESPN 实时胜率；值未变时不刷时间戳以保持 NO_CHANGE 幂等。"""
    wp = {}
    for side in ("home", "away"):
        v = (src.get(side) or {}).get("winProbability")
        if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1:
            wp[side] = round(float(v), 4)
    if len(wp) != 2 or abs(wp["home"] + wp["away"] - 1) >= 0.02:
        return

    existing = match.get("winProbability")
    if (
        isinstance(existing, dict)
        and existing.get("home") == wp["home"]
        and existing.get("away") == wp["away"]
        and existing.get("source") == "ESPN winProbability"
        and existing.get("at")
    ):
        return

    match["winProbability"] = {
        "home": wp["home"],
        "away": wp["away"],
        "at": now.isoformat(timespec="microseconds"),
        "source": "ESPN winProbability",
    }


def rebuild_matchup(src, week, now):
    """跨周时从 ESPN schedule 造一条全新的 matchup。"""
    winner = src.get("winner") or "UNDECIDED"
    match = {
        "id": src.get("id"),
        "winner": winner,
        "status": "final" if winner in ("HOME", "AWAY", "TIE") else "progress",
        "playoffTierType": src.get("playoffTierType") or "NONE",
    }
    sides = {}
    for side in ("home", "away"):
        ss = src.get(side)
        if not isinstance(ss, dict) or ss.get("teamId") is None:
            sides[side] = None
            continue
        pts = (ss.get("pointsByScoringPeriod") or {}).get(str(week))
        proj = ss.get("totalProjectedPointsLive")
        if proj is None:
            proj = ss.get("totalProjectedPoints")
        sides[side] = {
            "teamId": ss.get("teamId"),
            "points": round2(pts) if isinstance(pts, (int, float)) else 0.0,
            "projected": round2(proj) if isinstance(proj, (int, float)) else 0.0,
            "adjustment": ss.get("adjustment") or 0.0,
            "projectionChange": {"delta": None, "previous": None, "baselineAt": None},
        }
    match["sides"] = sides

    # 新周的胜率只认 ESPN 当场给的 winProbability（两侧都有且互补才用）
    sync_win_probability(match, src, now)
    return match


def sync_projection(side_dst, side_src, match, baseline_synced_at, is_final):
    """刷新本周预计分，并按对局状态给出正确的比较口径。"""
    proj = side_src.get("totalProjectedPointsLive")
    if not isinstance(proj, (int, float)):
        proj = side_src.get("totalProjectedPoints")
    if not isinstance(proj, (int, float)) or proj <= 0:
        return
    old = side_dst.get("projected")
    prev_change = side_dst.get("projectionChange") or {}
    wt = match.get("winTrend") or {}

    if is_final:
        final_pts = side_dst.get("points")
        if not isinstance(final_pts, (int, float)):
            return
        side_dst["projected"] = round2(proj)
        side_dst["projectionChange"] = {
            "delta": round2(final_pts - proj),
            "previous": round2(proj),
            "baselineAt": (
                wt.get("latestObservedAt") or prev_change.get("baselineAt") or baseline_synced_at
            ),
        }
        return

    # 未结束的对局才比较两次检查点之间的预计分；微小波动不重建。
    if isinstance(old, (int, float)) and abs(proj - old) < PROJ_EPSILON:
        return
    previous = old if isinstance(old, (int, float)) else prev_change.get("previous")
    side_dst["projected"] = round2(proj)
    if not isinstance(previous, (int, float)):
        side_dst["projectionChange"] = {"delta": None, "previous": None, "baselineAt": None}
        return
    side_dst["projectionChange"] = {
        "delta": round2(proj - previous),
        "previous": round2(previous),
        "baselineAt": (
            wt.get("latestObservedAt") or prev_change.get("baselineAt") or baseline_synced_at
        ),
    }


def build_matchups(payload, baseline, week, verdicts=None, cross_week=False):
    espn_by_id = {
        s.get("id"): s for s in (payload.get("schedule") or []) if s.get("matchupPeriodId") == week
    }
    now = datetime.now(UTC)
    out = []
    if cross_week:
        for mid in sorted(espn_by_id, key=lambda x: (x is None, x)):
            out.append(rebuild_matchup(espn_by_id[mid], week, now))
        return out

    for base_match in baseline.get("matchups") or []:
        match = copy.deepcopy(base_match)
        mid = match.get("id")
        src = espn_by_id.get(mid)
        if not src:
            out.append(match)
            continue
        v = (verdicts or {}).get(mid) or {}
        vstates = {
            side: ((v.get("sides") or {}).get(side) or {}).get("state") for side in ("home", "away")
        }
        for side in ("home", "away"):
            side_src = src.get(side)
            side_dst = match["sides"].get(side)
            if not isinstance(side_dst, dict) or not isinstance(side_src, dict):
                continue
            if side_src.get("teamId") is None:
                continue
            state = vstates[side]
            if state is None or state == "ok":
                points = (side_src.get("pointsByScoringPeriod") or {}).get(str(week))
                if points is not None:
                    side_dst["points"] = round2(points)
                    if side_src.get("adjustment") is not None:
                        side_dst["adjustment"] = side_src["adjustment"]
            sync_projection(
                side_dst,
                side_src,
                match,
                baseline.get("syncedAt"),
                src.get("winner") in ("HOME", "AWAY", "TIE"),
            )
        winner = src.get("winner") or match.get("winner")
        match["winner"] = winner
        match["status"] = "final" if winner in ("HOME", "AWAY", "TIE") else "progress"
        if src.get("playoffTierType"):
            match["playoffTierType"] = src["playoffTierType"]
        if v.get("state") != "hold":
            sync_win_probability(match, src, now)
        out.append(match)
    return out


def _parse_postseason_entry(s, period, tier_type):
    sides = {}
    for side in ("home", "away"):
        ss = s.get(side)
        if not isinstance(ss, dict) or ss.get("teamId") is None:
            sides[side] = None
            continue
        pts = (ss.get("pointsByScoringPeriod") or {}).get(str(period))
        if pts is None:
            pts = ss.get("totalPointsLive")
        if pts is None:
            pts = ss.get("totalPoints")
        sides[side] = {
            "teamId": ss.get("teamId"),
            "points": round2(pts) if isinstance(pts, (int, float)) else 0.0,
        }
    return {
        "id": s.get("id"),
        "matchupPeriod": period,
        "winner": s.get("winner") or "UNDECIDED",
        "playoffTierType": tier_type,
        "sides": sides,
    }


def build_playoffs(payload, baseline):
    """从 ESPN schedule 提取胜者组与排位/保级组季后赛真实对阵与比分，供前端对阵图使用。"""
    playoffs = copy.deepcopy(baseline.get("playoffs") or {})
    schedule = payload.get("schedule")
    if not isinstance(schedule, list):
        return playoffs
    reg_weeks = int(playoffs.get("regularSeasonWeeks") or 14)
    consolation_tiers = (
        "WINNERS_CONSOLATION_LADDER",
        "LOSERS_CONSOLATION_LADDER",
        "LOSERS_BRACKET",
        "CONSOLATION_LADDER",
    )
    official = []
    consolation = []
    for s in schedule:
        if not isinstance(s, dict):
            continue
        period = s.get("matchupPeriodId")
        if not isinstance(period, int) or period <= reg_weeks:
            continue
        tier = s.get("playoffTierType")
        if tier == "WINNERS_BRACKET":
            official.append(_parse_postseason_entry(s, period, "WINNERS_BRACKET"))
        elif tier in consolation_tiers:
            consolation.append(_parse_postseason_entry(s, period, tier))
    official.sort(key=lambda m: (m["matchupPeriod"], m["id"] if m["id"] is not None else 0))
    consolation.sort(key=lambda m: (m["matchupPeriod"], m["id"] if m["id"] is not None else 0))
    playoffs["officialMatchups"] = official
    playoffs["consolationMatchups"] = consolation
    return playoffs


def extract_public_rules(cfg):
    """提取不含任何凭据或路径的公开规则快照，供前端与跨周构建消费。"""
    if not isinstance(cfg, dict):
        return {}
    out = {}
    for key in (
        "divisions",
        "playoffTeams",
        "regularSeasonWeeks",
        "hasSeparatePlayoffPeriods",
        "reseed",
        "lockPostseasonSeeds",
        "relegation",
        "rosterSlots",
        "seatThresholds",
        "tiebreakers",
    ):
        if key in cfg:
            out[key] = copy.deepcopy(cfg[key])
    return out


def apply_league_format(league, cfg):
    """按配置覆写赛制结构（单分区、常规赛周数、季后赛周期开关）；兼容保留已有赛制字段。"""
    if not isinstance(cfg, dict):
        return
    playoffs = league.get("playoffs")
    if not isinstance(playoffs, dict):
        playoffs = {}
        league["playoffs"] = playoffs

    reg_weeks_cfg = cfg.get("regularSeasonWeeks")
    playoff_teams_cfg = cfg.get("playoffTeams")
    separate_cfg = cfg.get("hasSeparatePlayoffPeriods")
    reseed_cfg = cfg.get("reseed")

    if reg_weeks_cfg is not None and playoffs.get("regularSeasonWeeks") != int(reg_weeks_cfg):
        playoffs["regularSeasonWeeks"] = int(reg_weeks_cfg)
    if playoff_teams_cfg is not None and playoffs.get("teamCount") != int(playoff_teams_cfg):
        playoffs["teamCount"] = int(playoff_teams_cfg)
    if separate_cfg is False:
        reg_w = int(playoffs.get("regularSeasonWeeks") or reg_weeks_cfg or 14)
        playoffs["hasSeparatePlayoffPeriods"] = False
        playoffs["reseed"] = False
        playoffs["matchupPeriods"] = {str(p): [p] for p in range(1, reg_w + 1)}
        playoffs.setdefault("roundLength", 1)
        playoffs.setdefault("officialMatchups", [])
    elif separate_cfg is True:
        reg_w = int(playoffs.get("regularSeasonWeeks") or reg_weeks_cfg or 14)
        team_count = int(playoffs.get("teamCount") or playoff_teams_cfg or 7)
        playoffs["hasSeparatePlayoffPeriods"] = True
        if reseed_cfg is not None:
            playoffs["reseed"] = bool(reseed_cfg)
        rounds = 2 if team_count == 4 else 3
        round_len = int(playoffs.get("roundLength") or 1)
        periods = playoffs.get("matchupPeriods")
        if not isinstance(periods, dict):
            periods = {}
            playoffs["matchupPeriods"] = periods
        for idx in range(1, reg_w + rounds + 1):
            key = str(idx)
            if key not in periods:
                if idx <= reg_w:
                    periods[key] = [idx]
                else:
                    start = reg_w + 1 + (idx - reg_w - 1) * round_len
                    periods[key] = list(range(start, start + round_len))
    elif reseed_cfg is not None and "reseed" not in playoffs:
        playoffs["reseed"] = bool(reseed_cfg)

    divisions_cfg = cfg.get("divisions")
    if divisions_cfg is not None and int(divisions_cfg) == 1:
        teams = league.get("teams") or []
        div_name = str(cfg.get("singleDivisionName") or "League Standings")
        league["divisions"] = [{"id": 0, "name": div_name, "size": len(teams)}]
        for team in teams:
            team["divisionId"] = 0
            if "wins" in team and "losses" in team:
                team["divisionRecord"] = {
                    "wins": int(team.get("wins") or 0),
                    "losses": int(team.get("losses") or 0),
                    "ties": int(team.get("ties") or 0),
                }


def build_league(
    payload, baseline, week, checkpoint, verdicts=None, cross_week=False, *, config=None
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
    )
    matchups = build_matchups(payload, baseline, week, verdicts, cross_week)
    settings = payload.get("settings") or {}
    status = payload.get("status") or {}

    all_final = bool(matchups) and all(m.get("status") == "final" for m in matchups)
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
    if cross_week:
        if len(set(new_ids)) != len(new_ids):
            return "matchups id 有重复：%r" % new_ids
        is_playoffs = any(m.get("playoffTierType") not in (None, "NONE") for m in new["matchups"])
        if is_playoffs:
            if not (1 <= len(new_ids) <= len(new["teams"])):
                return "季后赛 matchups 场次异常：%d" % len(new_ids)
        elif len(new_ids) != len(old_ids):
            return "matchups 场次不一致：%d vs %d" % (len(new_ids), len(old_ids))
        seen = []
        for m in new["matchups"]:
            sides = m.get("sides") or {}
            for side in ("home", "away"):
                side_obj = sides.get(side)
                tid = side_obj.get("teamId") if isinstance(side_obj, dict) else None
                if tid is not None:
                    seen.append(tid)
        if len(seen) < 2:
            return "跨周后有效参赛球队过少：%r" % seen
        if len(set(seen)) != len(seen):
            return "跨周后仍有球队重复出场：%r" % seen
    elif old_ids != new_ids:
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
