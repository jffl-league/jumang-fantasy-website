"""球队阵容解析、得分分块提取与数值规范化工具。"""

from __future__ import annotations

from typing import Any

from src.common.constants import (
    BENCH_SLOTS,
    INJURY_MAP,
    IR_SLOTS,
    PRO_TEAM,
    PROJ_EPSILON,
    SLOT_MAP,
    resolve_player_position,
)


def round2(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return v
    r = round(float(v), 2)
    return int(r) if r == int(r) else r


def round10(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return v
    r = round(float(v), 10)
    return int(r) if r == int(r) else r


def canon(value):
    """规范化后用于比较：dict 按 key 排序，float 收敛到 9 位，整数值转 int。"""
    if isinstance(value, dict):
        return {k: canon(v) for k, v in sorted(value.items())}
    if isinstance(value, list):
        return [canon(x) for x in value]
    if isinstance(value, float):
        r = round(value, 9)
        return int(r) if r == int(r) else r
    return value


def has_week_activity(stat: dict[str, Any] | None) -> bool:
    """判定 ESPN 周统计块是否反映真实出场/计分活动，而非未开赛的 0.0 占位块。"""
    if not isinstance(stat, dict):
        return False
    raw_st = stat.get("stats")
    app_st = stat.get("appliedStats")
    ext_id = str(stat.get("externalId") or "")
    applied = stat.get("appliedTotal")
    return bool(
        raw_st
        or app_st
        or ext_id.startswith("401")
        or (
            isinstance(applied, (int, float))
            and not isinstance(applied, bool)
            and float(applied) != 0.0
        )
    )


def pick_stat(player, week, source, *, season=None):
    """取指定来源（0=实际 / 1=预测）的单周分块。"""
    for st in player.get("stats") or []:
        if (
            st.get("scoringPeriodId") == week
            and st.get("statSourceId") == source
            and st.get("statSplitTypeId") == 1
            and (season is None or st.get("seasonId") in (season, None))
        ):
            return st
    return None


def clean_contributions(applied):
    if not isinstance(applied, dict):
        return {}
    out = {}
    for k, v in applied.items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            r = round(float(v), 2)
            out[str(k)] = int(r) if r == int(r) else r
    return out


def map_injury(value):
    if not value:
        return None
    return INJURY_MAP.get(value, value)


def group_of(slot_id):
    if slot_id in IR_SLOTS:
        return "ir"
    if slot_id in BENCH_SLOTS:
        return "bench"
    return "starter"


def extract_side_points(side_src: dict[str, Any] | None, week: int) -> float | None:
    """提取单侧本周得分，优先 pointsByScoringPeriod[week]，回退 totalPointsLive/totalPoints。"""
    if not isinstance(side_src, dict):
        return None
    by_sp = side_src.get("pointsByScoringPeriod")
    candidates = [
        by_sp.get(str(week)) if isinstance(by_sp, dict) else None,
        side_src.get("totalPointsLive"),
        side_src.get("totalPoints"),
    ]
    for val in candidates:
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return float(val)
    return None


def build_roster_entry(pid, entry, player, base, week, cross_week=False, *, byes=None):
    """用 ESPN 数据生成单个 roster 条目，缺失字段回退基线。"""
    actual = pick_stat(player, week, 0)
    proj = pick_stat(player, week, 1)
    slot_id = entry.get("lineupSlotId")
    base = base or {}

    if actual and has_week_activity(actual):
        points = round2(actual.get("appliedTotal"))
        contributions = (
            clean_contributions(actual.get("appliedStats"))
            or base.get("scoringContributions")
            or {}
        )
    else:
        # 没有本周有效实际活动时，实际分必须是 null（未开赛 / 尚无实际数据）。
        points = None
        contributions = {}

    pro_tid = player.get("proTeamId")
    if isinstance(pro_tid, int) and not isinstance(pro_tid, bool) and pro_tid in PRO_TEAM:
        nfl_team = PRO_TEAM[pro_tid]
    elif pro_tid is None:
        nfl_team = base.get("nflTeam") or "FA"
    else:
        nfl_team = "FA"

    if byes and nfl_team in byes:
        projected = 0
    elif proj and proj.get("appliedTotal") is not None:
        projected = round10(proj.get("appliedTotal"))
        old = base.get("projected")
        # 同周预测分只有微小波动时沿用基线，避免每次抓取都触发重建
        if (
            not cross_week
            and isinstance(projected, (int, float))
            and not isinstance(projected, bool)
            and isinstance(old, (int, float))
            and not isinstance(old, bool)
            and abs(projected - old) < PROJ_EPSILON
        ):
            projected = old
    elif cross_week:
        projected = None
    else:
        projected = base.get("projected")

    injury = (
        map_injury(player.get("injuryStatus"))
        or map_injury(entry.get("injuryStatus"))
        or base.get("injuryStatus")
    )

    return {
        "id": pid,
        "name": player.get("fullName") or base.get("name"),
        "position": resolve_player_position(
            player.get("defaultPositionId"),
            player.get("eligibleSlots"),
            fallback=base.get("position"),
        ),
        "nflTeam": nfl_team,
        "slotId": slot_id,
        "slot": SLOT_MAP.get(slot_id, base.get("slot")),
        "group": group_of(slot_id),
        "injuryStatus": injury,
        "points": points,
        "projected": projected,
        "scoringContributions": contributions,
        "photo": (
            base.get("photo") or "https://a.espncdn.com/i/headshots/nfl/players/full/%s.png" % pid
        ),
    }


def build_roster(espn_team, baseline_team, week, cross_week=False, *, byes=None):
    """保持基线现有在册球员顺序（前端与长图依赖），剔除已离队球员，新球员追加到末尾。"""
    entries = (espn_team.get("roster") or {}).get("entries") or []
    parsed = []
    for entry in entries:
        player = (entry.get("playerPoolEntry") or {}).get("player") or {}
        pid = player.get("id") or entry.get("playerId")
        if pid is not None:
            parsed.append((pid, entry, player))
    if not parsed:
        return []
    by_id = {pid: (entry, player) for pid, entry, player in parsed}

    out = []
    seen = set()
    for base in baseline_team.get("roster") or []:
        pid = base.get("id")
        if pid is None or pid in seen or pid not in by_id:
            continue
        seen.add(pid)
        entry, player = by_id[pid]
        out.append(build_roster_entry(pid, entry, player, base, week, cross_week, byes=byes))
    for pid, entry, player in parsed:
        if pid in seen:
            continue
        seen.add(pid)
        out.append(build_roster_entry(pid, entry, player, {}, week, cross_week, byes=byes))
    return out
