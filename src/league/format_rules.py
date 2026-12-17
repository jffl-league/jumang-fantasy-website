"""联盟赛制配置、锁定常规赛种子与季后赛赛程提取。"""

from __future__ import annotations

import copy

from src.common.config import load_league_config
from src.league.roster import round2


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
