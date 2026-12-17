"""ESPN 官方模拟提取与严格数学战绩边界锁定/淘汰判定。"""

from __future__ import annotations

import itertools
import math
from collections import Counter
from collections.abc import Sequence
from typing import Any

from src.models.standings import _apply_outcome, _evaluate


def _norm_pct(value: Any) -> float | None:
    """将 ESPN 百分比字段归一化到 [0.0, 1.0]。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    v = float(value)
    if not math.isfinite(v) or v < 0:
        return None
    if v <= 1.0:
        return round(v, 6)
    if v <= 100.0:
        return round(v / 100.0, 6)
    return None


def _extract_espn_sim_map(payload: dict[str, Any]) -> dict[int, dict[str, Any]]:
    """从 ESPN mStandings / mTeam 的 currentSimulationResults 提取官方模拟概率。"""
    out: dict[int, dict[str, Any]] = {}
    for src in payload.get("teams") or []:
        if not isinstance(src, dict):
            continue
        tid = src.get("id")
        if tid is None:
            continue
        sim = src.get("currentSimulationResults")
        if not isinstance(sim, dict):
            continue
        p_odds = _norm_pct(sim.get("playoffPct"))
        if p_odds is None:
            continue
        entry: dict[str, Any] = {"playoffOdds": p_odds}
        d_odds = _norm_pct(sim.get("divisionWinPct"))
        if d_odds is not None:
            entry["divisionTitleOdds"] = d_odds
        rank_val = sim.get("rank")
        if isinstance(rank_val, (int, float)) and not isinstance(rank_val, bool):
            entry["modelExpectedSeed"] = round(float(rank_val), 2)
        mode_rec = sim.get("modeRecord")
        if isinstance(mode_rec, dict) and {"wins", "losses", "ties"} <= mode_rec.keys():
            entry["projectedRecord"] = {
                "wins": int(mode_rec["wins"] or 0),
                "losses": int(mode_rec["losses"] or 0),
                "ties": int(mode_rec["ties"] or 0),
            }
        out[tid] = entry
    return out


def _with_pf_bias(
    states: dict[int, dict[str, Any]], target_tid: int, pf_val: float
) -> dict[int, dict[str, Any]]:
    copied = dict(states)
    target = dict(copied[target_tid])
    target["pf"] = pf_val
    copied[target_tid] = target
    return copied


def _compute_strict_bounds(
    states: dict[int, dict[str, Any]],
    games: list[dict[str, Any]],
    division_ids: list[Any],
    *,
    divisions: int,
    playoff_teams: int,
    tiebreakers: Sequence[str] | None,
    playoff_count_map: Counter,
    division_count: Counter,
    total: int,
) -> dict[int, tuple[bool, bool, bool]]:
    """当仍有未决常规赛（PF 可变）时，按最坏/最好同分判定严格计算数学锁定与淘汰。"""
    all_masks = [tuple(m) for m in itertools.product((False, True), repeat=len(games))]
    outcome_states = []
    for mask in all_masks:
        cur = states
        for game, flag in zip(games, mask, strict=False):
            cur = _apply_outcome(cur, game, flag)
        outcome_states.append(cur)

    bounds: dict[int, tuple[bool, bool, bool]] = {}
    for tid in states:
        div_clinched = division_count[tid] == total
        if div_clinched:
            for cur in outcome_states:
                champs, _, _ = _evaluate(
                    _with_pf_bias(cur, tid, -1e18),
                    division_ids,
                    divisions=divisions,
                    playoff_teams=playoff_teams,
                    tiebreakers=tiebreakers,
                )
                if tid not in champs:
                    div_clinched = False
                    break

        playoff_clinched = playoff_count_map[tid] == total
        if playoff_clinched:
            for cur in outcome_states:
                _, seeds, _ = _evaluate(
                    _with_pf_bias(cur, tid, -1e18),
                    division_ids,
                    divisions=divisions,
                    playoff_teams=playoff_teams,
                    tiebreakers=tiebreakers,
                )
                if tid not in seeds:
                    playoff_clinched = False
                    break

        eliminated = playoff_count_map[tid] == 0
        if eliminated:
            for cur in outcome_states:
                _, seeds, _ = _evaluate(
                    _with_pf_bias(cur, tid, 1e18),
                    division_ids,
                    divisions=divisions,
                    playoff_teams=playoff_teams,
                    tiebreakers=tiebreakers,
                )
                if tid in seeds:
                    eliminated = False
                    break

        bounds[tid] = (div_clinched, playoff_clinched, eliminated)
    return bounds
