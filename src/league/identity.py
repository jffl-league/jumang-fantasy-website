"""基于 ESPN payload 的球队身份、纯净阵容与真实对局比分权威重建。"""

from __future__ import annotations

import copy
from datetime import UTC, datetime
from typing import Any

from src.league.builder import sync_win_probability
from src.league.roster import build_roster, round2


def extract_team_identities(payload: dict[str, Any]) -> dict[int, dict[str, Any]]:
    """从 ESPN payload 提取 teamId -> 真实队名、缩写、头像与经理名单。"""
    members = {
        m.get("id"): m
        for m in (payload.get("members") or [])
        if isinstance(m, dict) and m.get("id")
    }
    out: dict[int, dict[str, Any]] = {}
    for src in payload.get("teams") or []:
        if not isinstance(src, dict):
            continue
        tid = src.get("id")
        if not isinstance(tid, int) or isinstance(tid, bool):
            continue
        managers: list[dict[str, str]] = []
        for owner_id in src.get("owners") or []:
            m = members.get(owner_id) or {}
            first = str(m.get("firstName") or "").strip()
            last = str(m.get("lastName") or "").strip()
            display = str(m.get("displayName") or "").strip()
            full = f"{first} {last}".strip() or display
            if full:
                managers.append({"name": full, "nickname": display or full})
        raw_name = str(src.get("name") or "").strip()
        if not raw_name:
            raw_name = (
                f"{str(src.get('location') or '').strip()} {str(src.get('nickname') or '').strip()}"
            ).strip()
        out[tid] = {
            "name": raw_name,
            "abbrev": str(src.get("abbrev") or "").strip(),
            "logo": str(src.get("logo") or "").strip(),
            "managers": managers,
        }
    return out


def apply_team_identity(
    league: dict[str, Any],
    payload: dict[str, Any],
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """按开关用 ESPN payload 覆写球队身份；未开启时直接 SKIP。"""
    if not isinstance(cfg, dict) or not cfg.get("syncTeamIdentity"):
        return {"status": "SKIP"}

    ident = extract_team_identities(payload)
    changed = 0
    for team in league.get("teams") or []:
        if not isinstance(team, dict):
            continue
        src = ident.get(team.get("id"))  # type: ignore[arg-type]
        if not src:
            continue
        for key in ("name", "abbrev", "logo"):
            val = src.get(key)
            if val and team.get(key) != val:
                team[key] = val
                changed += 1
        if src.get("managers") and team.get("managers") != src["managers"]:
            team["managers"] = src["managers"]
            changed += 1
    return {"status": "APPLIED", "teams": len(ident), "fieldChanges": changed}


def rebuild_rosters_authoritative(
    league: dict[str, Any],
    payload: dict[str, Any],
    week: int,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """按开关以 ESPN payload 为权威重建全员阵容（传空基线彻底清除旧球员残留）。"""
    if not isinstance(cfg, dict) or not cfg.get("syncRosterFromPayload"):
        return {"enabled": False, "teams": 0, "playersRemoved": 0, "playerCounts": {}}

    espn_by_id = {
        t.get("id"): t
        for t in (payload.get("teams") or [])
        if isinstance(t, dict) and t.get("id") is not None
    }
    counts: dict[Any, int] = {}
    removed = 0
    for team in league.get("teams") or []:
        if not isinstance(team, dict):
            continue
        tid = team.get("id")
        src = espn_by_id.get(tid)
        if src is None:
            continue
        before_ids = {p.get("id") for p in (team.get("roster") or []) if isinstance(p, dict)}
        rebuilt = build_roster(src, {"roster": []}, week, cross_week=True)
        team["roster"] = rebuilt
        after_ids = {p.get("id") for p in rebuilt if isinstance(p, dict)}
        removed += len(before_ids - after_ids)
        counts[tid] = len(rebuilt)
    return {
        "enabled": True,
        "teams": len(counts),
        "playersRemoved": removed,
        "playerCounts": counts,
    }


def _extract_projected(side_src: dict[str, Any]) -> float:
    proj = side_src.get("totalProjectedPointsLive")
    if not isinstance(proj, (int, float)) or isinstance(proj, bool):
        proj = side_src.get("totalProjectedPoints")
    if isinstance(proj, (int, float)) and not isinstance(proj, bool):
        return float(round2(proj))
    return 0.0


def rebuild_matchups_authoritative(
    matchups: list[dict[str, Any]],
    payload: dict[str, Any],
    week: int,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """按开关以 ESPN 当周 schedule 重建对局 teamId、实际分、预计分与实时胜率。"""
    if not isinstance(cfg, dict) or not cfg.get("syncMatchupTeams"):
        return {"enabled": False, "rebuilt": 0, "matchups": matchups}

    espn_by_id = {
        s.get("id"): s
        for s in (payload.get("schedule") or [])
        if isinstance(s, dict) and s.get("matchupPeriodId") == week and s.get("id") is not None
    }
    now = datetime.now(UTC)
    rebuilt_ids: list[Any] = []
    out: list[dict[str, Any]] = []

    for base in matchups:
        match = copy.deepcopy(base)
        mid = match.get("id")
        src = espn_by_id.get(mid)
        if src is None:
            out.append(match)
            continue

        sides_dst = match.setdefault("sides", {})
        for side_name in ("home", "away"):
            side_src = src.get(side_name)
            if not isinstance(side_src, dict) or side_src.get("teamId") is None:
                sides_dst[side_name] = None
                continue
            pts = (side_src.get("pointsByScoringPeriod") or {}).get(str(week))
            proj = _extract_projected(side_src)
            existing = sides_dst.get(side_name)
            proj_change = (
                existing.get("projectionChange")
                if isinstance(existing, dict) and isinstance(existing.get("projectionChange"), dict)
                else {"delta": None, "previous": None, "baselineAt": None}
            )
            sides_dst[side_name] = {
                "teamId": side_src.get("teamId"),
                "points": round2(pts) if isinstance(pts, (int, float)) else 0.0,
                "projected": proj,
                "adjustment": side_src.get("adjustment") or 0.0,
                "projectionChange": proj_change,
            }

        winner = src.get("winner") or "UNDECIDED"
        match["winner"] = winner
        match["status"] = "final" if winner in ("HOME", "AWAY", "TIE") else "progress"
        if src.get("playoffTierType"):
            match["playoffTierType"] = src["playoffTierType"]
        sync_win_probability(match, src, now)
        out.append(match)
        rebuilt_ids.append(mid)

    return {"enabled": True, "rebuilt": len(rebuilt_ids), "matchups": out}
