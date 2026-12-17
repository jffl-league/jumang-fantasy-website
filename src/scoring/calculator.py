"""纯函数球员周度计分与上下限分布计算器（供多盟图鉴与单元测试共用）。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

# 原子统计字段键 -> NflSettingsParser 规范化计分规则键
SIMPLE_COUNT_TO_RULE: tuple[tuple[str, str], ...] = (
    ("pass_yards", "Pass Yds"),
    ("pass_td", "Pass TD"),
    ("pass_2pt", "Pass 2PT"),
    ("pass_int", "Pass INT"),
    ("sacked", "QB Sacked"),
    ("rush_td", "Rush TD"),
    ("rush_2pt", "Rush 2PT"),
    ("receptions", "Reception (PPR)"),
    ("rec_yards", "Rec Yds"),
    ("rec_td", "Rec TD"),
    ("rec_2pt", "Rec 2PT"),
    ("fumble", "Fumble"),
    ("fumble_lost", "Fumble Lost"),
    ("fumble_rec_td", "Fumble Rec TD"),
    ("kr_td", "KR TD"),
    ("pr_td", "PR TD"),
    ("kr_yards", "Kickoff Return Yds"),
    ("pr_yards", "Punt Return Yds"),
    ("pat_made", "PAT Made"),
    ("pat_missed", "PAT Missed"),
    ("fg_missed", "FG Missed"),
    ("fg_0_39", "FG Made (0-39 yds)"),
    ("fg_40_49", "FG Made (40-49 yds)"),
    ("fg_50_59", "FG Made (50-59 yds)"),
    ("fg_60_plus", "FG Made (60+ yds)"),
    ("solo_tackles", "Solo Tackles"),
    ("assisted_tackles", "Assisted Tackles"),
    ("sacks", "Sacks"),
    ("passes_defended", "Passes Defended"),
    ("def_int", "Def INT"),
    ("forced_fumble", "Forced Fumble"),
    ("fumble_rec", "Fumble Rec"),
    ("safety", "Safety"),
    ("blocked_kick", "Blocked Kick"),
    ("int_ret_td", "INT Return TD"),
    ("fum_ret_td", "Fumble Return TD"),
    ("blk_ret_td", "Blocked Kick Return TD"),
    ("def_2pt_ret", "Def 2PT Return"),
    ("def_1pt_safety", "Def 1PT Safety"),
)


def _num(val: float | int | None) -> float:
    return float(val) if val is not None else 0.0


def _rush_yard_weight(rules: Mapping[str, float], position: str) -> float:
    pos = position.strip().upper()
    if pos == "RB" and "Rush Yds (RB)" in rules:
        return float(rules["Rush Yds (RB)"])
    if pos != "RB" and "Rush Yds (Other)" in rules:
        return float(rules["Rush Yds (Other)"])
    if "Rush Yds" in rules:
        return float(rules["Rush Yds"])
    if "Rush Yds (RB)" in rules:
        return float(rules["Rush Yds (RB)"])
    return 0.0


def score_player_counts(
    counts: Mapping[str, float | int | None],
    rules: Mapping[str, float],
    *,
    position: str = "",
) -> float:
    """按指定联盟 `rules` 计算单周原子统计计数对应的实际 Fantasy 得分。"""
    total = 0.0
    for field_key, rule_key in SIMPLE_COUNT_TO_RULE:
        if rule_key in rules:
            total += _num(counts.get(field_key)) * float(rules[rule_key])

    rush_yards = _num(counts.get("rush_yards"))
    if rush_yards:
        total += rush_yards * _rush_yard_weight(rules, position)

    if "Total Tackles" in rules:
        if counts.get("total_tackles") is not None:
            t_tackles = _num(counts.get("total_tackles"))
        else:
            t_tackles = _num(counts.get("solo_tackles")) + _num(counts.get("assisted_tackles"))
        total += t_tackles * float(rules["Total Tackles"])

    if "Pass 400+ Bonus" in rules:
        bonus_400 = (
            _num(counts.get("pass_400_bonus"))
            if counts.get("pass_400_bonus") is not None
            else (1.0 if _num(counts.get("pass_yards")) >= 400.0 else 0.0)
        )
        total += bonus_400 * float(rules["Pass 400+ Bonus"])

    if "Rec 200+ Bonus" in rules:
        bonus_200 = (
            _num(counts.get("rec_200_bonus"))
            if counts.get("rec_200_bonus") is not None
            else (1.0 if _num(counts.get("rec_yards")) >= 200.0 else 0.0)
        )
        total += bonus_200 * float(rules["Rec 200+ Bonus"])

    return round(total, 4)


def _linear_quantile(sorted_vals: Sequence[float], q: float) -> float:
    n = len(sorted_vals)
    if n == 1:
        return float(sorted_vals[0])
    pos = q * (n - 1)
    lo = int(pos)
    hi = min(n - 1, lo + 1)
    frac = pos - lo
    return float(sorted_vals[lo]) * (1.0 - frac) + float(sorted_vals[hi]) * frac


def compute_floor_ceiling(weekly_points: Sequence[float]) -> dict[str, float | int | None]:
    """计算球员周度真实得分的均值与线性插值分位下限/中位/上限（P25/P50/P90）。"""
    vals = sorted(float(x) for x in weekly_points)
    if not vals:
        return {"games": 0, "mean": None, "p25": None, "p50": None, "p90": None}
    n = len(vals)
    return {
        "games": n,
        "mean": round(sum(vals) / n, 2),
        "p25": round(_linear_quantile(vals, 0.25), 2),
        "p50": round(_linear_quantile(vals, 0.50), 2),
        "p90": round(_linear_quantile(vals, 0.90), 2),
    }
