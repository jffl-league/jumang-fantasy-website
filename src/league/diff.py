"""league.json 实质变更判定与分级差异摘要。"""

from __future__ import annotations

from src.common.constants import IGNORE_FIELDS
from src.league.roster import canon


def substantive_changed(old, new):
    a = {k: v for k, v in old.items() if k not in IGNORE_FIELDS}
    b = {k: v for k, v in new.items() if k not in IGNORE_FIELDS}
    return canon(a) != canon(b)


def diff_report(old, new, limit=200):
    """按重要性分组：比分/状态 → 战绩排名 → 球员实际分 → 其余汇总。"""
    critical, standings, roster_points = [], [], []
    roster_other = 0
    roster_other_kinds = set()

    old_teams = {t.get("id"): t for t in old.get("teams") or []}
    new_teams = {t.get("id"): t for t in new.get("teams") or []}

    for tid in sorted(old_teams):
        if tid not in new_teams:
            continue
        ot, nt = old_teams[tid], new_teams[tid]
        for field in (
            "rank",
            "wins",
            "losses",
            "ties",
            "winRate",
            "pointsFor",
            "pointsAgainst",
            "divisionRecord",
            "streak",
        ):
            if canon(ot.get(field)) != canon(nt.get(field)):
                standings.append(
                    "teams[%s].%s: %r → %r" % (tid, field, ot.get(field), nt.get(field))
                )
        old_roster = {r.get("id"): r for r in ot.get("roster") or []}
        new_roster = {r.get("id"): r for r in nt.get("roster") or []}
        for pid in new_roster:
            if pid not in old_roster:
                continue
            a, b = old_roster[pid], new_roster[pid]
            for field in ("points", "projected", "injuryStatus", "group", "slotId"):
                if canon(a.get(field)) != canon(b.get(field)):
                    if field == "points":
                        roster_points.append(
                            "teams[%s].roster[%s %s].points: %r → %r"
                            % (tid, pid, b.get("name"), a.get(field), b.get(field))
                        )
                    else:
                        roster_other += 1
                        roster_other_kinds.add(field)

    old_matches = {m.get("id"): m for m in old.get("matchups") or []}
    new_matches = {m.get("id"): m for m in new.get("matchups") or []}
    if set(old_matches) != set(new_matches):
        oids, nids = sorted(old_matches), sorted(new_matches)
        critical.append(
            "对局重排：W%s %d 场 id %s…%s → W%s %d 场 id %s…%s"
            % (
                old.get("week"),
                len(oids),
                oids[0] if oids else "-",
                oids[-1] if oids else "-",
                new.get("week"),
                len(nids),
                nids[0] if nids else "-",
                nids[-1] if nids else "-",
            )
        )
        for mid in sorted(new_matches, key=lambda x: (x is None, x)):
            nm = new_matches[mid]
            sides = nm.get("sides") or {}
            h = sides.get("home") or {}
            a = sides.get("away") or {}
            critical.append(
                "matchups[%s] 新对局：主 %s %.2f : 客 %s %.2f（%s）"
                % (
                    mid,
                    h.get("teamId") if h.get("teamId") is not None else "轮空",
                    h.get("points") or 0,
                    a.get("teamId") if a.get("teamId") is not None else "轮空",
                    a.get("points") or 0,
                    nm.get("status"),
                )
            )
    for mid in sorted(old_matches):
        if mid not in new_matches:
            continue
        om, nm = old_matches[mid], new_matches[mid]
        for field in ("winner", "status", "playoffTierType"):
            if canon(om.get(field)) != canon(nm.get(field)):
                critical.append(
                    "matchups[%s].%s: %r → %r" % (mid, field, om.get(field), nm.get(field))
                )
        for side in ("home", "away"):
            a, b = (om.get("sides") or {}).get(side), (nm.get("sides") or {}).get(side)
            if not isinstance(a, dict) or not isinstance(b, dict):
                if canon(a) != canon(b):
                    critical.append("matchups[%s].sides.%s: %r → %r" % (mid, side, a, b))
                continue
            for field in ("teamId", "points", "adjustment"):
                if canon(a.get(field)) != canon(b.get(field)):
                    critical.append(
                        "matchups[%s].sides.%s.%s: %r → %r"
                        % (mid, side, field, a.get(field), b.get(field))
                    )
        old_wp = om.get("winProbability") or {}
        new_wp = nm.get("winProbability") or {}
        old_pair = (old_wp.get("home"), old_wp.get("away"))
        new_pair = (new_wp.get("home"), new_wp.get("away"))
        if canon(old_pair) != canon(new_pair):
            critical.append("matchups[%s].winProbability: %r → %r" % (mid, old_pair, new_pair))

    top = []
    for field in ("phase", "matchupPeriod"):
        if canon(old.get(field)) != canon(new.get(field)):
            top.append("%s: %r → %r" % (field, old.get(field), new.get(field)))

    lines = top + critical + standings + roster_points
    if len(lines) > limit:
        lines = lines[:limit] + [
            "… 另有 %d 条关键差异未显示（--diff-limit 调整）" % (len(lines) - limit)
        ]
    if roster_other:
        kinds = "/".join(sorted(roster_other_kinds))
        lines.append(
            "（另有 %d 处球员预测分/伤病/阵容调整（%s），属例行刷新，不逐条列出）"
            % (roster_other, kinds)
        )
    return lines
