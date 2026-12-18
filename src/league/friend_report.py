"""friend-report.json「本周首发红黑榜」重算与赛前跳过守卫。"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Any

from src.common.constants import (
    INACTIVE_INJURY_STATUSES,
    NON_SCORING_SLOTS,
    resolve_player_position,
)
from src.common.io import atomic_write
from src.league.roster import has_week_activity


def _pick_week_stat(
    stats_list: list[dict[str, Any]],
    week: int,
    source: int,
    season: int | None,
) -> dict[str, Any] | None:
    """选取指定周次与来源的单周统计块，过滤累计块与跨赛季块（优先 split=1）。"""
    fallback: dict[str, Any] | None = None
    for st in stats_list:
        if not isinstance(st, dict):
            continue
        if st.get("scoringPeriodId") != week or st.get("statSourceId") != source:
            continue
        if isinstance(season, int) and not isinstance(season, bool):
            if st.get("seasonId") not in (season, None):
                continue
        split_id = st.get("statSplitTypeId")
        if split_id == 1:
            return st
        if split_id is None and fallback is None:
            fallback = st
    return fallback


def sync_friend_report(
    payload, league, payload_path, root, dry_run=False, *, data_dir=None, config=None
):
    """用本次 ESPN 归档重算 friend-report.json 的「本周首发红黑榜」章节。"""
    target_dir = data_dir if data_dir is not None else (root / "preview-fusion" / "data")
    report_path = target_dir / "friend-report.json"
    result: dict[str, Any] = {"status": "SKIP"}
    if not report_path.exists():
        result["reason"] = "no report file"
        return result
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except Exception as e:
        result["reason"] = "unreadable: %s" % e
        return result
    week, season = league.get("week"), league.get("season")
    report_week = report.get("week")
    if report.get("season") != season or (
        isinstance(report_week, int) and isinstance(week, int) and report_week > week
    ):
        result["reason"] = "week/season mismatch"
        return result
    week_advanced = report_week != week
    md = report.get("markdown") or ""
    start, end = md.find("## 3."), md.find("## 4.")
    if start < 0 or end <= start:
        result["reason"] = "section 3 not found"
        return result

    pos_by_name = {}
    for line in md[start:end].splitlines():
        m = re.search(r"\*\*([^*]+)\*\*\s*\(([^)]+)\)", line)
        if m:
            pos_by_name[m.group(1).strip()] = m.group(2).strip()

    season_filter = season if isinstance(season, int) and not isinstance(season, bool) else None
    teams = {t["id"]: t for t in league.get("teams") or []}
    rows = []
    for t in payload.get("teams") or []:
        team = teams.get(t.get("id")) or {}
        abbrev = team.get("abbrev") or t.get("abbrev") or ""
        logo = team.get("logo") or ""
        for entry in (t.get("roster") or {}).get("entries") or []:
            slot = entry.get("lineupSlotId")
            if not isinstance(slot, int) or slot in NON_SCORING_SLOTS:
                continue
            player = (entry.get("playerPoolEntry") or {}).get("player") or {}
            name = player.get("fullName") or ""
            stats_list = player.get("stats") or []
            if not isinstance(week, int) or isinstance(week, bool):
                continue
            actual_stat = _pick_week_stat(stats_list, week, 0, season_filter)
            proj_stat = _pick_week_stat(stats_list, week, 1, season_filter)
            if actual_stat is None or not has_week_activity(actual_stat):
                continue
            actual = actual_stat.get("appliedTotal")
            projected = proj_stat.get("appliedTotal") if proj_stat else None
            if (
                not isinstance(actual, (int, float))
                or isinstance(actual, bool)
                or not isinstance(projected, (int, float))
                or isinstance(projected, bool)
            ):
                continue
            act_1 = round(float(actual), 1)
            proj_1 = round(float(projected), 1)
            if proj_1 < 5.0:
                continue
            delta = round((round(act_1 * 10) - round(proj_1 * 10)) / 10.0, 1)
            if delta == 0.0:
                continue
            inj = str(player.get("injuryStatus") or entry.get("injuryStatus") or "ACTIVE").upper()
            if delta < 0 and inj in INACTIVE_INJURY_STATUSES and act_1 == 0.0:
                continue
            pos_id = player.get("defaultPositionId")
            pos = (
                pos_by_name.get(name)
                or resolve_player_position(pos_id, player.get("eligibleSlots"))
                or ""
            )
            rows.append(
                {
                    "name": name,
                    "pos": pos,
                    "abbrev": abbrev,
                    "logo": logo,
                    "actual": act_1,
                    "projected": proj_1,
                    "delta": delta,
                }
            )

    if not rows:
        result["reason"] = "no starter rows"
        return result
    if not any(abs(r["actual"]) > 1e-9 for r in rows):
        result["reason"] = "no actual stats yet (week start / Thursday)"
        return result
    report_cfg = (config or {}).get("friendReport") if isinstance(config, dict) else {}
    report_cfg = report_cfg if isinstance(report_cfg, dict) else {}
    boom_limit = int(report_cfg.get("boomCount", 6))
    bust_limit = int(report_cfg.get("bustCount", 6))
    boom = sorted(
        (r for r in rows if r["delta"] > 0),
        key=lambda r: (-r["delta"], -r["actual"], r["name"]),
    )[:boom_limit]
    bust = sorted(
        (r for r in rows if r["delta"] < 0),
        key=lambda r: (r["delta"], -r["projected"], r["name"]),
    )[:bust_limit]

    def cell(r, up):
        if not r:
            return "-", "-", "-"
        name = "**%s**" % r["name"] + (" (%s)" % r["pos"] if r["pos"] else "")
        club = "![%s](%s) **%s**" % (r["abbrev"], r["logo"], r["abbrev"]) if r["abbrev"] else "-"
        color, arrow = ("#4ade80", "▲") if up else ("#f87171", "▼")
        value = '**%.1f** (<span style="color: %s">%.1f %s %+.1f</span>)' % (
            r["actual"],
            color,
            r["projected"],
            arrow,
            r["delta"],
        )
        return name, club, value

    lines = [
        "## 3. 💥 本周首发红黑榜：超水平发挥 (Boom) vs 数据大缩水 (Bust)",
        "| 排名 | 🔥 超水平发挥 (Boom) | 所属战队 | 实战 (赛前预测 / 超常) | 💀 数据大缩水 (Bust) | 所属战队 | 实战 (赛前预测 / 缩水) |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for i in range(max(boom_limit, bust_limit)):
        b = boom[i] if i < len(boom) else None
        s = bust[i] if i < len(bust) else None
        bn, bc, bv = cell(b, True)
        sn, sc, sv = cell(s, False)
        lines.append("| **#%d** | %s | %s | %s | %s | %s | %s |" % (i + 1, bn, bc, bv, sn, sc, sv))
    new_md = md[:start] + "\n".join(lines) + "\n\n" + md[end:]

    stamp_match = re.search(r"(\d{8})T(\d{6})Z", payload_path.name)
    if stamp_match:
        d, tm = stamp_match.groups()
        source_as_of = "%s-%s-%sT%s:%s:%sZ" % (d[:4], d[4:6], d[6:], tm[:2], tm[2:4], tm[4:])
    else:
        source_as_of = league.get("syncedAt") or report.get("sourceAsOf")

    if new_md == md and source_as_of == report.get("sourceAsOf"):
        result.update({"status": "NO_CHANGE", "sourceAsOf": source_as_of, "players": len(rows)})
        return result
    if dry_run:
        result.update(
            {
                "status": "DRY_RUN",
                "sourceAsOf": source_as_of,
                "players": len(rows),
                "boom": [r["name"] for r in boom],
                "bust": [r["name"] for r in bust],
                "weekAdvanced": week_advanced,
            }
        )
        return result
    report["markdown"] = new_md
    report["sourceAsOf"] = source_as_of
    report["computedAt"] = datetime.now(UTC).isoformat()
    if week_advanced:
        report["week"] = week
        report["season"] = season
    atomic_write(
        report_path, json.dumps(report, ensure_ascii=False, indent=2) + "\n", validate_json=True
    )
    result.update(
        {
            "status": "BUILT",
            "sourceAsOf": source_as_of,
            "players": len(rows),
            "boom": [r["name"] for r in boom],
            "bust": [r["name"] for r in bust],
        }
    )
    return result
