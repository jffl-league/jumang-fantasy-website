"""Fantasy 对局构建、ESPN 实时胜率同步与预计分刷新。"""

from __future__ import annotations

import copy
from datetime import UTC, datetime

from src.common.constants import PROJ_EPSILON
from src.league.roster import extract_side_points, round2


def is_two_sided_matchup(match: dict) -> bool:
    """判定对局是否包含主客双方有效球队（排除季后赛轮空单侧对局）。"""
    sides = match.get("sides") or {}
    home = sides.get("home")
    away = sides.get("away")
    return (
        isinstance(home, dict)
        and isinstance(away, dict)
        and home.get("teamId") is not None
        and away.get("teamId") is not None
    )


def all_matchups_final(matchups: list[dict]) -> bool:
    """仅当存在双侧有效对局且全部双侧对局已完赛时返回 True。"""
    active = [m for m in matchups if is_two_sided_matchup(m)]
    return bool(active) and all(m.get("status") == "final" for m in active)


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


def _pos_num(v: object) -> float | None:
    if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
        return float(v)
    return None


def build_side_projection(side_src, pts, is_final, existing=None):
    """按赛前总预计分（totalProjectedPoints）基准构建预计分与涨跌。"""
    live_proj = _pos_num(side_src.get("totalProjectedPointsLive"))
    pregame_proj = _pos_num(side_src.get("totalProjectedPoints"))

    if (
        is_final
        and pregame_proj is not None
        and isinstance(pts, (int, float))
        and not isinstance(pts, bool)
    ):
        projected = round2(pregame_proj)
        return projected, {
            "delta": round2(round2(pts) - projected),
            "previous": projected,
            "baselineAt": None,
        }
    if live_proj is not None and pregame_proj is not None:
        projected = round2(live_proj)
        pregame_r = round2(pregame_proj)
        return projected, {
            "delta": round2(projected - pregame_r),
            "previous": pregame_r,
            "baselineAt": None,
        }
    proj = live_proj or pregame_proj
    projected = round2(proj) if proj is not None else 0.0
    existing_chg = (
        existing.get("projectionChange")
        if isinstance(existing, dict) and isinstance(existing.get("projectionChange"), dict)
        else {"delta": None, "previous": None, "baselineAt": None}
    )
    return projected, existing_chg


def rebuild_matchup(src, week, now):
    """跨周时从 ESPN schedule 造一条全新的 matchup。"""
    winner = src.get("winner") or "UNDECIDED"
    is_final = winner in ("HOME", "AWAY", "TIE")
    match = {
        "id": src.get("id"),
        "winner": winner,
        "status": "final" if is_final else "progress",
        "playoffTierType": src.get("playoffTierType") or "NONE",
    }
    sides = {}
    for side in ("home", "away"):
        ss = src.get(side)
        if not isinstance(ss, dict) or ss.get("teamId") is None:
            sides[side] = None
            continue
        pts_raw = extract_side_points(ss, week)
        pts = round2(pts_raw) if pts_raw is not None else 0.0
        projected, proj_change = build_side_projection(ss, pts, is_final)
        sides[side] = {
            "teamId": ss.get("teamId"),
            "points": pts,
            "projected": projected,
            "adjustment": ss.get("adjustment") or 0.0,
            "projectionChange": proj_change,
        }
    match["sides"] = sides

    # 新周的胜率只认 ESPN 当场给的 winProbability（两侧都有且互补才用）
    sync_win_probability(match, src, now)
    return match


def sync_projection(side_dst, side_src, match, baseline_synced_at, is_final):
    """刷新本周预计分，并按对局状态给出正确的比较口径。"""
    old = side_dst.get("projected")
    prev_change = side_dst.get("projectionChange") or {}
    wt = match.get("winTrend") or {}

    if is_final:
        # 完赛后优先取赛前总预计分，回退已记录基线或实时预计分，再按两位小数差值结算。
        proj = (
            _pos_num(side_src.get("totalProjectedPoints"))
            or _pos_num(old)
            or _pos_num(side_src.get("totalProjectedPointsLive"))
        )
        final_pts = side_dst.get("points")
        if proj is None or not isinstance(final_pts, (int, float)) or isinstance(final_pts, bool):
            return
        proj_r = round2(proj)
        final_r = round2(final_pts)
        side_dst["projected"] = proj_r
        side_dst["projectionChange"] = {
            "delta": round2(final_r - proj_r),
            "previous": proj_r,
            "baselineAt": (
                wt.get("latestObservedAt") or prev_change.get("baselineAt") or baseline_synced_at
            ),
        }
        return

    live_proj = _pos_num(side_src.get("totalProjectedPointsLive"))
    pregame_proj = _pos_num(side_src.get("totalProjectedPoints"))
    proj = live_proj or pregame_proj
    if proj is None:
        return

    if pregame_proj is not None:
        proj_r = round2(proj)
        pregame_r = round2(pregame_proj)
        new_delta = round2(proj_r - pregame_r)
        if (
            isinstance(old, (int, float))
            and not isinstance(old, bool)
            and abs(proj - old) < PROJ_EPSILON
            and prev_change.get("previous") == pregame_r
            and prev_change.get("delta") == new_delta
        ):
            return
        side_dst["projected"] = proj_r
        side_dst["projectionChange"] = {
            "delta": new_delta,
            "previous": pregame_r,
            "baselineAt": None,
        }
        return

    # 缺少赛前总预计分时退回检查点间对比；微小波动不重建。
    if (
        isinstance(old, (int, float))
        and not isinstance(old, bool)
        and abs(proj - old) < PROJ_EPSILON
    ):
        return
    previous = (
        old
        if isinstance(old, (int, float)) and not isinstance(old, bool)
        else prev_change.get("previous")
    )
    proj_r = round2(proj)
    side_dst["projected"] = proj_r
    if not isinstance(previous, (int, float)) or isinstance(previous, bool):
        side_dst["projectionChange"] = {"delta": None, "previous": None, "baselineAt": None}
        return
    prev_r = round2(previous)
    side_dst["projectionChange"] = {
        "delta": round2(proj_r - prev_r),
        "previous": prev_r,
        "baselineAt": baseline_synced_at or prev_change.get("baselineAt"),
    }


def _baseline_pair(match):
    sides = match.get("sides") or {}
    home = sides.get("home")
    away = sides.get("away")
    h_id = home.get("teamId") if isinstance(home, dict) else None
    a_id = away.get("teamId") if isinstance(away, dict) else None
    return (h_id, a_id)


def _espn_pair(src):
    home = src.get("home")
    away = src.get("away")
    h_id = home.get("teamId") if isinstance(home, dict) else None
    a_id = away.get("teamId") if isinstance(away, dict) else None
    return (h_id, a_id)


def _collect_team_ids(entries, *, is_espn: bool):
    tids = []
    for entry in entries:
        container = entry if is_espn else (entry.get("sides") or {})
        for side in ("home", "away"):
            side_obj = container.get(side)
            tid = side_obj.get("teamId") if isinstance(side_obj, dict) else None
            if tid is not None:
                tids.append(tid)
    return tids


def is_same_week_rekeyed(espn_by_id, baseline) -> bool:
    """判定同周 ESPN schedule 是否因手动重排而更换了对局编号（但保持同一批参赛球队）。"""
    if not espn_by_id:
        return False
    base_matches = baseline.get("matchups") or []
    old_ids = {m.get("id") for m in base_matches}
    if set(espn_by_id) == old_ids:
        return False
    espn_tids = _collect_team_ids(espn_by_id.values(), is_espn=True)
    if len(espn_tids) < 2 or len(set(espn_tids)) != len(espn_tids):
        return False
    base_tids = _collect_team_ids(base_matches, is_espn=False)
    if set(espn_tids) != set(base_tids):
        return False
    is_playoffs = any(s.get("playoffTierType") not in (None, "NONE") for s in espn_by_id.values())
    if is_playoffs:
        return 1 <= len(espn_by_id) <= len(baseline.get("teams") or [])
    return len(espn_by_id) == len(base_matches)


def _update_matchup_incremental(base_match, src, baseline, week, verdicts, now):
    match = copy.deepcopy(base_match)
    mid = match.get("id")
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
            points = extract_side_points(side_src, week)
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
    return match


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

    base_matches = baseline.get("matchups") or []
    base_by_id = {m.get("id"): m for m in base_matches}
    if is_same_week_rekeyed(espn_by_id, baseline):
        for mid in sorted(espn_by_id, key=lambda x: (x is None, x)):
            src = espn_by_id[mid]
            base_match = base_by_id.get(mid)
            if base_match is not None and _baseline_pair(base_match) == _espn_pair(src):
                out.append(
                    _update_matchup_incremental(base_match, src, baseline, week, verdicts, now)
                )
            elif ((verdicts or {}).get(mid) or {}).get(
                "state"
            ) == "hold" and base_match is not None:
                out.append(copy.deepcopy(base_match))
            else:
                out.append(rebuild_matchup(src, week, now))
        return out

    for base_match in base_matches:
        mid = base_match.get("id")
        src = espn_by_id.get(mid)
        if not src:
            out.append(copy.deepcopy(base_match))
            continue
        if _baseline_pair(base_match) != _espn_pair(src):
            if ((verdicts or {}).get(mid) or {}).get("state") == "hold":
                out.append(copy.deepcopy(base_match))
            else:
                out.append(rebuild_matchup(src, week, now))
            continue
        out.append(_update_matchup_incremental(base_match, src, baseline, week, verdicts, now))
    return out
