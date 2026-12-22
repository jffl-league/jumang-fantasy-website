"""逐侧/逐场比分与首发分块实证对账及放行判定。"""

from __future__ import annotations

import json

from src.common.constants import BYE_FILE, NON_SCORING_SLOTS, PRO_TEAM, RECON_TOLERANCE
from src.league.matchups import is_same_week_rekeyed
from src.league.roster import extract_side_points, pick_stat


def load_byes(root, week, *, data_dir=None):
    candidates = []
    if data_dir is not None:
        candidates.append(data_dir / BYE_FILE)
    candidates.append(root / "preview-fusion" / "data" / BYE_FILE)
    path = next((p for p in candidates if p.exists()), None)
    if path is None:
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return set()
    return set((data.get("weeks") or {}).get(str(week)) or [])


def espn_side_players(espn_team, week):
    """把 ESPN 球队的 roster 展开成可判定的球员行。"""
    rows = []
    for entry in (espn_team.get("roster") or {}).get("entries") or []:
        player = (entry.get("playerPoolEntry") or {}).get("player") or {}
        pid = player.get("id") or entry.get("playerId")
        if pid is None:
            continue
        st = pick_stat(player, week, 0)
        total = st.get("appliedTotal") if isinstance(st, dict) else None
        pro_id = player.get("proTeamId")
        rows.append(
            {
                "id": pid,
                "name": player.get("fullName") or str(pid),
                "slotId": entry.get("lineupSlotId"),
                "nflTeam": (PRO_TEAM.get(pro_id) if isinstance(pro_id, int) else None) or "",
                "total": total if isinstance(total, (int, float)) else None,
            }
        )
    return rows


def assess_side(side_src, espn_team, week, byes):
    """对单侧做三件事：取比分、核首发块、对账。"""
    raw_points = extract_side_points(side_src, week)
    adjustment = side_src.get("adjustment") or 0
    rows = espn_side_players(espn_team, week)
    starters = [r for r in rows if r["slotId"] not in NON_SCORING_SLOTS]
    counted = [r for r in starters if r["total"] is not None]
    missing = [
        r["name"]
        for r in starters
        if r["total"] is None and r["nflTeam"] not in byes and r["nflTeam"] not in ("", "FA")
    ]
    total = round(sum(r["total"] for r in counted) + (adjustment or 0), 2)

    info = {
        "points": raw_points if isinstance(raw_points, (int, float)) else None,
        "sumStarters": total,
        "starters": len(starters),
        "startersWithBlock": len(counted),
        "missingBlocks": missing,
    }
    if not isinstance(raw_points, (int, float)):
        info.update(state="no_data", reason="ESPN 未提供本周比分数值")
        return info

    diff = round(abs(raw_points - total), 2)
    if diff > RECON_TOLERANCE:
        if missing:
            info.update(
                state="incomplete",
                reason="比分 %.2f ≠ 首发合计 %.2f，且有 %d 名首发缺实际分块"
                % (raw_points, total, len(missing)),
            )
        else:
            info.update(
                state="inconsistent",
                reason="比分 %.2f ≠ 首发合计 %.2f，块齐全但对不上" % (raw_points, total),
            )
        return info

    if raw_points == 0 and total == 0:
        info.update(state="empty", reason="比分 0.00 且首发合计 0.00（未开打/未出分）")
        return info
    info.update(state="ok", reason="比分与首发合计一致（差 %.2f）" % diff)
    return info


def assess_matchups(payload, baseline, week, byes, cross_week=False):
    espn_teams = {t.get("id"): t for t in (payload.get("teams") or [])}
    espn_sched = {
        s.get("id"): s for s in (payload.get("schedule") or []) if s.get("matchupPeriodId") == week
    }
    # 跨周或同周重排换新 ID 时，按 ESPN 当周 schedule 逐场体检
    match_sources = (
        [{"id": mid} for mid in sorted(espn_sched, key=lambda x: (x is None, x))]
        if cross_week or is_same_week_rekeyed(espn_sched, baseline)
        else (baseline.get("matchups") or [])
    )
    out = []
    for base_match in match_sources:
        mid = base_match.get("id")
        src = espn_sched.get(mid)
        if not src:
            out.append(
                {
                    "id": mid,
                    "state": "keep",
                    "sides": {},
                    "reasons": ["ESPN schedule 无该对局"],
                }
            )
            continue
        sides = {}
        for side in ("home", "away"):
            side_src = src.get(side)
            tid = side_src.get("teamId") if isinstance(side_src, dict) else None
            if tid is None:
                sides[side] = {
                    "points": None,
                    "sumStarters": 0.0,
                    "starters": 0,
                    "startersWithBlock": 0,
                    "missingBlocks": [],
                    "state": "bye",
                    "reason": "轮空",
                }
            else:
                sides[side] = assess_side(side_src, espn_teams.get(tid) or {}, week, byes)
        active_states = {s["state"] for s in sides.values() if s["state"] != "bye"}
        if "inconsistent" in active_states:
            state = "hold"
        elif active_states and active_states == {"ok"}:
            state = "release"
        elif "ok" in active_states:
            state = "partial"
        else:
            state = "keep"
        item = {"id": mid, "state": state, "sides": sides, "reasons": []}
        for side in ("home", "away"):
            info = item["sides"][side]
            if info["state"] not in ("ok", "bye"):
                item["reasons"].append("%s: %s" % (side, info["reason"]))
        out.append(item)
    return out


def release_summary(verdicts):
    """给日志和 SYNC_RESULT 用的紧凑摘要。"""
    return {
        "released": [v["id"] for v in verdicts if v["state"] == "release"],
        "partial": [v["id"] for v in verdicts if v["state"] == "partial"],
        "kept": [v["id"] for v in verdicts if v["state"] == "keep"],
        "held": [v["id"] for v in verdicts if v["state"] == "hold"],
    }
