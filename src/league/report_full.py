"""friend-report.json 第 1/2/4 节重建（严格原文保留第 3 节红黑榜）。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.common.io import atomic_write

DEFAULT_SLOTS: tuple[str, ...] = (
    "QB",
    "RB",
    "RB",
    "WR",
    "WR",
    "TE",
    "FLEX",
    "K",
    "D/ST",
    "DL",
    "DL",
    "LB",
    "DB",
    "DB",
    "DP",
)

PREGAME_SECTION_3 = "\n".join(
    [
        "## 3. 💥 本周首发红黑榜：超水平发挥 (Boom) vs 数据大缩水 (Bust)",
        "",
        "> ⏳ 比赛尚未开始（暂无本周实战得分），赛后数据同步后自动生成红黑榜。",
    ]
)


def _badge(team: dict[str, Any] | None) -> str:
    if not isinstance(team, dict):
        return "-"
    abbr = team.get("abbrev") or team.get("name") or "?"
    name = team.get("name") or abbr
    logo = team.get("logo") or ""
    prefix = f"![{abbr}]({logo}) " if logo else ""
    return f"{prefix}**{name}** ({abbr})"


def _short_badge(team: dict[str, Any] | None) -> str:
    if not isinstance(team, dict):
        return "-"
    abbr = team.get("abbrev") or team.get("name") or "?"
    logo = team.get("logo") or ""
    prefix = f"![{abbr}]({logo}) " if logo else ""
    return f"{prefix}**{abbr}**"


def _fmt_num(val: Any) -> str:
    return (
        f"{float(val):.1f}"
        if isinstance(val, (int, float)) and not isinstance(val, bool)
        else "0.0"
    )


def render_standings_section(
    league: dict[str, Any], cfg: dict[str, Any] | None = None
) -> list[str]:
    """渲染第 1 节：联赛积分榜与季后赛资格线。"""
    playoffs = league.get("playoffs") or {}
    teams_count = int(playoffs.get("teamCount") or (cfg or {}).get("playoffTeams") or 7)
    reg_weeks = int(
        playoffs.get("regularSeasonWeeks") or (cfg or {}).get("regularSeasonWeeks") or 14
    )
    has_sep = playoffs.get("hasSeparatePlayoffPeriods", True)
    post_note = (
        f"第 {reg_weeks + 1} 周开启季后赛"
        if has_sep
        else "常规赛结束即决出名次（无独立季后赛周期）"
    )
    div_map = {
        d.get("id"): d.get("name")
        for d in (league.get("divisions") or [])
        if isinstance(d, dict) and d.get("id") is not None
    }
    lines = [
        "## 1. 🏆 联赛积分榜与季后赛出线概率 (Standings & Playoff Odds)",
        f"> 🏁 **季后赛资格线**：前 {teams_count} 名晋级（常规赛 {reg_weeks} 周，{post_note}）",
        "",
        "| 种子 | 球队 (Team) | 所属分区 (分区战绩) | 总战绩 (胜率 / 近况) | 总得分 PF / 失分 PA | 席位态势 |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    ranked = sorted(
        league.get("teams") or [],
        key=lambda t: (t.get("rank") or 999, t.get("id") or 0),
    )
    for t in ranked:
        rank = t.get("rank") or "-"
        div_name = div_map.get(t.get("divisionId"), "League Standings")
        dr = t.get("divisionRecord") or {}
        div_rec = f"{dr.get('wins', 0)}-{dr.get('losses', 0)}" + (
            f"-{dr.get('ties')}" if dr.get("ties") else ""
        )
        rec = f"{t.get('wins', 0)} - {t.get('losses', 0)}" + (
            f" - {t.get('ties')}" if t.get("ties") else ""
        )
        wr = t.get("winRate")
        wr_txt = f"{float(wr) * 100:.1f}%" if isinstance(wr, (int, float)) else "-"
        streak = t.get("streak") or {}
        st_txt = (
            f"{streak.get('streakType', '')[:1]}{streak.get('streakLength', '')}"
            if streak.get("streakLength")
            else "-"
        )
        pf = float(t.get("pointsFor") or 0)
        pa = float(t.get("pointsAgainst") or 0)
        delta = pf - pa
        seat = "🏆 季后赛区" if isinstance(rank, int) and rank <= teams_count else "追赶区"
        lines.append(
            f"| **#{rank}** | {_badge(t)} | **{div_name}** (分区 {div_rec}) | "
            f"**{rec}** ({wr_txt} / 近况: {st_txt}) | **{pf:.1f}** / {pa:.1f} ({delta:+.1f}) | {seat} |"
        )
    lines.append("")
    return lines


def render_matchups_section(league: dict[str, Any]) -> list[str]:
    """渲染第 2 节：本周所有对局推演大盘（客队左、主队右）。"""
    by_id = {t.get("id"): t for t in (league.get("teams") or []) if isinstance(t, dict)}
    lines = [
        "## 2. ⚔️ 本周所有对局推演大盘 (Matchup Matrix)",
        "| 客队 (Away) | 客队得分 (预计) | 主队 (Home) | 主队得分 (预计) | 主队胜率 | 盘口预测 |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for m in league.get("matchups") or []:
        sides = m.get("sides") or {}
        away, home = sides.get("away"), sides.get("home")
        if not isinstance(away, dict) or not isinstance(home, dict):
            continue
        at = by_id.get(away.get("teamId"))
        ht = by_id.get(home.get("teamId"))
        ap, aproj = float(away.get("points") or 0), float(away.get("projected") or 0)
        hp, hproj = float(home.get("points") or 0), float(home.get("projected") or 0)
        wp = (m.get("winProbability") or {}).get("home")
        wp_txt = f"{float(wp) * 100:.1f}%" if isinstance(wp, (int, float)) else "—"
        diff = abs(hproj - aproj)
        fav = _short_badge(ht if hproj >= aproj else at)
        lines.append(
            f"| {_badge(at)} | **{_fmt_num(ap)}** ({_fmt_num(aproj)}) | "
            f"{_badge(ht)} | **{_fmt_num(hp)}** ({_fmt_num(hproj)}) | {wp_txt} | {fav} (+{diff:.1f}分) |"
        )
    lines.append("")
    return lines


def _slot_starters(
    team: dict[str, Any] | None, slots: tuple[str, ...]
) -> list[dict[str, Any] | None]:
    starters = [p for p in ((team or {}).get("roster") or []) if p.get("group") == "starter"]
    used: set[int] = set()
    picked: list[dict[str, Any] | None] = []
    for slot in slots:
        hit_idx = next(
            (i for i, p in enumerate(starters) if i not in used and p.get("slot") == slot),
            None,
        )
        if hit_idx is not None:
            used.add(hit_idx)
            picked.append(starters[hit_idx])
        else:
            picked.append(None)
    return picked


def render_duels_section(league: dict[str, Any], cfg: dict[str, Any] | None = None) -> list[str]:
    """渲染第 4 节：各场次首发阵容对位 PK（客队左、主队右）。"""
    raw_slots = (cfg or {}).get("rosterSlots") if isinstance(cfg, dict) else None
    slots = (
        tuple(str(s) for s in raw_slots)
        if isinstance(raw_slots, list) and raw_slots
        else DEFAULT_SLOTS
    )
    by_id = {t.get("id"): t for t in (league.get("teams") or []) if isinstance(t, dict)}
    lines = ["## 4. 🥊 各场次首发阵容对位 PK (Starter Duels)"]
    for idx, m in enumerate(league.get("matchups") or [], start=1):
        sides = m.get("sides") or {}
        away, home = sides.get("away"), sides.get("home")
        if not isinstance(away, dict) or not isinstance(home, dict):
            continue
        at = by_id.get(away.get("teamId"))
        ht = by_id.get(home.get("teamId"))
        lines.append(f"### 🥊 场次 {idx}: {_badge(at)} vs {_badge(ht)}")
        lines.append(
            f"| 客队首发 ({(at or {}).get('abbrev', 'Away')}) | 客队得分 (预计) | 槽位 | 对决判定 | 主队得分 (预计) | 主队首发 ({(ht or {}).get('abbrev', 'Home')}) |"
        )
        lines.append("| :--- | :--- | :--- | :--- | :--- | :--- |")
        a_list = _slot_starters(at, slots)
        h_list = _slot_starters(ht, slots)
        for slot, ap, hp in zip(slots, a_list, h_list, strict=True):
            aname = f"**{ap.get('name')}** ({ap.get('position', '')})" if ap else "—"
            hname = f"**{hp.get('name')}** ({hp.get('position', '')})" if hp else "—"
            av = (
                ap.get("points")
                if ap and isinstance(ap.get("points"), (int, float))
                else (ap.get("projected") if ap else None)
            )
            hv = (
                hp.get("points")
                if hp and isinstance(hp.get("points"), (int, float))
                else (hp.get("projected") if hp else None)
            )
            if isinstance(av, (int, float)) and isinstance(hv, (int, float)):
                if abs(av - hv) < 0.01:
                    verdict = "平手 (TIE)"
                elif av > hv:
                    verdict = f"{_short_badge(at)} (+{av - hv:.1f})"
                else:
                    verdict = f"{_short_badge(ht)} (+{hv - av:.1f})"
            else:
                verdict = "待定"
            lines.append(
                f"| {aname} | **{_fmt_num(av or 0)}** | **{slot}** | {verdict} | **{_fmt_num(hv or 0)}** | {hname} |"
            )
        lines.append("")
    return lines


def rebuild_report_markdown(
    markdown: str,
    league: dict[str, Any],
    cfg: dict[str, Any] | None = None,
) -> str:
    """重建第 1/2/4 节 markdown；原文保留第 3 节（若无第 3 节则填入赛前占位）。"""
    s3 = markdown.find("## 3.")
    s4 = markdown.find("## 4.")
    if 0 <= s3 < s4:
        section_3 = markdown[s3:s4].rstrip()
    else:
        section_3 = PREGAME_SECTION_3

    league_name = league.get("leagueName") or (cfg or {}).get("name") or "JFFL"
    slug = (cfg or {}).get("slug") or "jffl"
    week = league.get("week") or "-"
    match_cnt = len(league.get("matchups") or [])

    header = [
        f"# 🏈 {league_name} 第 {week} 周全员对局推演海报",
        "",
        f"> **联赛标识**: `{slug}` | **对决周期**: 第 {week} 周 | **总场次**: 全盟 {match_cnt} 场全部推演",
        "",
    ]
    body = (
        header
        + render_standings_section(league, cfg)
        + render_matchups_section(league)
        + [section_3, ""]
        + render_duels_section(league, cfg)
    )
    return "\n".join(body).rstrip() + "\n"


def rebuild_report_file(
    root: Path,
    league: dict[str, Any],
    cfg: dict[str, Any] | None = None,
    dry_run: bool = False,
    *,
    data_dir: Path | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """按开关重建 friend-report.json 的 1/2/4 节；默认保留第 3 节原文。"""
    if not force and (not isinstance(cfg, dict) or not cfg.get("rebuildReport")):
        return {"status": "SKIP"}

    target_dir = data_dir if data_dir is not None else (root / "preview-fusion" / "data")
    report_path = target_dir / "friend-report.json"
    existing: dict[str, Any] = {}
    if report_path.is_file():
        try:
            loaded = json.loads(report_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                existing = loaded
        except Exception:
            existing = {}

    old_md = str(existing.get("markdown") or "")
    new_md = rebuild_report_markdown(old_md, league, cfg)
    if new_md == old_md and report_path.is_file():
        return {"status": "NO_CHANGE"}

    if dry_run:
        return {"status": "DRY_RUN", "charsDelta": len(new_md) - len(old_md)}

    target_dir.mkdir(parents=True, exist_ok=True)
    week = league.get("week")
    season = league.get("season")
    report_obj = dict(existing)
    report_obj.update(
        {
            "season": season,
            "week": week,
            "title": f"第 {week} 周联盟战报",
            "markdown": new_md,
            "source": existing.get("source") or "JFFL 冷启动与同步引擎",
            "computedAt": datetime.now(UTC).isoformat(),
            "sourceAsOf": league.get("syncedAt") or datetime.now(UTC).isoformat(),
        }
    )
    atomic_write(
        report_path,
        json.dumps(report_obj, ensure_ascii=False, indent=2) + "\n",
        validate_json=True,
    )
    return {"status": "BUILT", "charsDelta": len(new_md) - len(old_md)}
