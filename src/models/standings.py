"""积分榜状态构建、平分排序键、剩赛提取与季后赛种子评估。"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from src.common.config import load_league_config

_CFG = load_league_config()

DIVISIONS = int(_CFG.get("divisions", 4))
PLAYOFF_TEAMS = int(_CFG.get("playoffTeams", 7))
WILDCARDS = PLAYOFF_TEAMS - DIVISIONS
DEFAULT_TIEBREAKERS: tuple[str, ...] = ("winRate", "divisionWinRate", "pointsFor", "teamId")


def _rate(wins: int, losses: int, ties: int) -> float:
    games = wins + losses + ties
    return (wins + 0.5 * ties) / games if games else 0.0


def _state_key(s: dict[str, Any], tiebreakers: Sequence[str] | None = None) -> tuple[Any, ...]:
    """与 ESPN playoffSeed 完全一致的确定性排序键；支持按规则配置 tiebreakers。"""
    order = tuple(tiebreakers) if tiebreakers else DEFAULT_TIEBREAKERS
    if order == DEFAULT_TIEBREAKERS:
        return (
            -_rate(s["w"], s["l"], s["t"]),
            -_rate(s["dw"], s["dl"], s["dt"]),
            -s["pf"],
            s["id"],
        )
    parts: list[float | int] = []
    for key in order:
        if key == "winRate":
            parts.append(-_rate(s["w"], s["l"], s["t"]))
        elif key == "divisionWinRate":
            parts.append(-_rate(s["dw"], s["dl"], s["dt"]))
        elif key == "pointsFor":
            parts.append(-s["pf"])
        elif key == "teamId":
            parts.append(s["id"])
    if "teamId" not in order:
        parts.append(s["id"])
    return tuple(parts)


def _build_states(teams: Sequence[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    """把 league.teams 转成最小计算状态（只保留战绩与分区）。"""
    states: dict[int, dict[str, Any]] = {}
    for t in teams:
        tid = t.get("id")
        if tid is None:
            continue
        dr = t.get("divisionRecord") or {}
        states[tid] = {
            "id": tid,
            "div": t.get("divisionId"),
            "w": int(t.get("wins") or 0),
            "l": int(t.get("losses") or 0),
            "t": int(t.get("ties") or 0),
            "dw": int(dr.get("wins") or 0),
            "dl": int(dr.get("losses") or 0),
            "dt": int(dr.get("ties") or 0),
            "pf": float(t.get("pointsFor") or 0),
        }
    return states


def _remaining_games(payload: dict[str, Any], week: int) -> list[dict[str, Any]]:
    """列出尚未结算的常规赛对局（本周未结算 + 未来周）。"""
    out: list[dict[str, Any]] = []
    for s in payload.get("schedule") or []:
        period = s.get("matchupPeriodId")
        if not isinstance(period, int) or period < week:
            continue
        if s.get("winner") != "UNDECIDED":
            continue
        if s.get("playoffTierType") not in (None, "NONE"):
            continue
        away, home = s.get("away") or {}, s.get("home") or {}
        if away.get("teamId") is None or home.get("teamId") is None:
            continue
        out.append(
            {"id": s.get("id"), "period": period, "away": away["teamId"], "home": home["teamId"]}
        )
    return out


def _apply_outcome(
    states: dict[int, dict[str, Any]], game: dict[str, Any], home_wins: bool
) -> dict[int, dict[str, Any]]:
    """叠加一场结果，返回新状态表（不修改入参）。"""
    a, h = game["away"], game["home"]
    if a not in states or h not in states:
        return states
    new = dict(states)
    sa, sh = dict(states[a]), dict(states[h])
    if home_wins:
        sh["w"] += 1
        sa["l"] += 1
        if sh["div"] == sa["div"]:
            sh["dw"] += 1
            sa["dl"] += 1
    else:
        sa["w"] += 1
        sh["l"] += 1
        if sh["div"] == sa["div"]:
            sa["dw"] += 1
            sh["dl"] += 1
    new[a], new[h] = sa, sh
    return new


def _evaluate(
    states: dict[int, dict[str, Any]],
    division_ids: Sequence[Any],
    *,
    divisions: int | None = None,
    playoff_teams: int | None = None,
    tiebreakers: Sequence[str] | None = None,
) -> tuple[set[int], dict[int, int], dict[int, int]]:
    """给定完整赛季结局 → (分区冠军 set, 季后赛种子 dict, 全联盟名次 dict)。"""
    div_count = DIVISIONS if divisions is None else int(divisions)
    playoff_count = PLAYOFF_TEAMS if playoff_teams is None else int(playoff_teams)

    def key_fn(st: dict[str, Any]) -> tuple[Any, ...]:
        return _state_key(st, tiebreakers)

    ordered = sorted(states.values(), key=key_fn)
    overall_rank = {t["id"]: i + 1 for i, t in enumerate(ordered)}

    if div_count <= 0:
        seeds = {t["id"]: i + 1 for i, t in enumerate(ordered[:playoff_count])}
        return set(), seeds, overall_rank

    if div_count == 1:
        champs = {ordered[0]["id"]} if ordered else set()
        seeds = {t["id"]: i + 1 for i, t in enumerate(ordered[:playoff_count])}
        return champs, seeds, overall_rank

    champs: set[int] = set()
    for div in division_ids:
        members = [s for s in states.values() if s["div"] == div]
        if members:
            champs.add(min(members, key=key_fn)["id"])

    champs_sorted = sorted((states[c] for c in champs if c in states), key=key_fn)
    seeds = {t["id"]: i + 1 for i, t in enumerate(champs_sorted)}
    wildcards = max(0, playoff_count - len(champs_sorted))
    for i, t in enumerate([s for s in ordered if s["id"] not in champs][:wildcards]):
        seeds[t["id"]] = len(champs_sorted) + i + 1
    return champs, seeds, overall_rank
