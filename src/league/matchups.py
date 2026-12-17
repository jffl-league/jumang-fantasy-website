"""Fantasy 对局构建、ESPN 实时胜率同步与预计分刷新。"""

from __future__ import annotations

import copy
from datetime import UTC, datetime

from src.common.constants import PROJ_EPSILON
from src.league.roster import round2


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
