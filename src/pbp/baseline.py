"""PBP 基线重建、内容幂等指纹与人工核实事件兜底继承。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from src.common.constants import PBP_SLOT_MAP, resolve_player_position
from src.common.io import read_json
from src.common.protocol import say
from src.league.roster import has_week_activity


def inherit_events(result: dict, data_dir: Path) -> dict:
    """导出结果事件为空时，按归一化时间 t 从 pbp-verified-events.json 兜底继承。"""
    lib_path = data_dir / "pbp-verified-events.json"
    if not lib_path.exists():
        say("[PBP] 事件库不存在，跳过事件继承: " + str(lib_path))
        return result
    try:
        lib = read_json(lib_path)
    except Exception as e:
        say("[PBP] 事件库读取失败，跳过继承: %s" % e)
        return result
    if lib.get("season") != result.get("season") or lib.get("week") != result.get("week"):
        say(
            "[PBP] 事件库周次不符(库=%s/%s 快照=%s/%s)，跳过继承"
            % (lib.get("season"), lib.get("week"), result.get("season"), result.get("week"))
        )
        return result

    by_mid = {m["id"]: m for m in result.get("matchups") or []}
    inherited = 0
    for mid_str, events in (lib.get("byMatchup") or {}).items():
        try:
            mid = int(mid_str)
        except (ValueError, TypeError):
            continue
        m = by_mid.get(mid)
        if not m:
            continue
        pts = (m.get("pbpCurve") or {}).get("points") or []
        if not pts:
            continue
        existing = (m.get("pbpCurve") or {}).get("jumpEvents") or []
        if existing:
            continue
        carry = []
        for ev in events:
            e = json.loads(json.dumps(ev))
            t = float(e.get("t", 0.0))
            idx = min(range(len(pts)), key=lambda i: abs(float(pts[i].get("t", 0.0)) - t))
            e["pointIndex"] = idx
            e["t"] = float(pts[idx].get("t", t))
            carry.append(e)
        m.setdefault("pbpCurve", {})["jumpEvents"] = carry
        inherited += len(carry)
    say("[PBP] 事件兜底继承: %d 条（仅在导出事件为空时生效）" % inherited)
    return result


def content_hash(snap: dict) -> str:
    """内容指纹：只覆盖影响可视化的实质字段，排除时间戳与来源元数据。"""
    matchups = []
    for m in snap.get("matchups") or []:
        m = dict(m or {})
        curve = dict(m.get("pbpCurve") or {})
        curve.pop("computedAt", None)
        if curve:
            m["pbpCurve"] = curve
        baseline = dict(m.get("projectionBaseline") or {})
        baseline.pop("asOf", None)
        if baseline:
            m["projectionBaseline"] = baseline
        matchups.append(m)
    core = {
        "schemaVersion": snap.get("schemaVersion"),
        "season": snap.get("season"),
        "week": snap.get("week"),
        "eventLabel": snap.get("eventLabel"),
        "matchups": matchups,
        "pbpRows": (snap.get("provenance") or {}).get("pbpRows"),
        "nflGameIds": (snap.get("provenance") or {}).get("nflGameIds"),
    }
    canon = json.dumps(
        core, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def rebuild_baseline(raw: dict, base: dict, season: int, week: int):
    """以 raw 为权威重建基线 roster，使导出器 7 道校验天然满足。"""
    from src.pbp import pbp_export as pe

    pid2nfl = {
        p["id"]: p.get("nflTeam") for t in base["teams"] for p in t["roster"] if p.get("nflTeam")
    }
    rawt = {t["id"]: t for t in (raw.get("teams") or [])}

    out = json.loads(json.dumps(base))
    for t in out["teams"]:
        rt = rawt.get(t["id"])
        if not rt:
            continue
        roster = []
        for e in (rt.get("roster") or {}).get("entries") or []:
            pl = (e.get("playerPoolEntry") or {}).get("player") or {}
            pid = pl.get("id")
            if pid is None:
                continue
            proj_val = None
            actual_stat = None
            for x in pl.get("stats") or []:
                if (
                    x.get("scoringPeriodId") == week
                    and x.get("statSplitTypeId") == 1
                    and x.get("seasonId") in (season, None)
                ):
                    sid = x.get("statSourceId")
                    if sid == 1:
                        proj_val = x.get("appliedTotal")
                    elif sid == 0:
                        actual_stat = x
            pv = proj_val
            av = (
                actual_stat.get("appliedTotal")
                if actual_stat is not None and has_week_activity(actual_stat)
                else None
            )
            sl = e.get("lineupSlotId")
            grp = "ir" if sl == 21 else ("bench" if sl == 20 else "starter")
            pro_id = pl.get("proTeamId")
            if (
                isinstance(pro_id, int)
                and not isinstance(pro_id, bool)
                and pro_id in pe.NFL_PRO_TEAM_ABBREV
            ):
                nfl = pe.NFL_PRO_TEAM_ABBREV[pro_id]
            elif pro_id is None:
                nfl = pid2nfl.get(pid) or "FA"
            else:
                nfl = "FA"
            pos_id = pl.get("defaultPositionId")
            roster.append(
                {
                    "id": pid,
                    "name": pl.get("fullName"),
                    "slot": PBP_SLOT_MAP.get(sl, "FLEX"),
                    "slotId": sl,
                    "position": resolve_player_position(
                        pos_id, pl.get("eligibleSlots"), fallback="FLEX"
                    )
                    or "FLEX",
                    "nflTeam": nfl,
                    "proTeamId": pl.get("proTeamId"),
                    "group": grp,
                    "projected": round(float(pv), 8) if pv is not None else 0.0,
                    "points": round(float(av), 2) if av is not None else None,
                    "injuryStatus": (pl.get("injuryStatus") or "NORMAL").replace(
                        "NORMAL", "ACTIVE"
                    ),
                }
            )
        if roster:
            t["roster"] = roster
    out["matchupPeriod"] = week
    return out, pe
