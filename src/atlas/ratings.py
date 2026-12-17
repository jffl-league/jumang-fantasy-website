"""JFFL 图鉴 7 档百分位评级引擎（E–S+ / N/A / BEST，纯函数无 IO）。"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

TIERS: tuple[str, ...] = ("N/A", "E", "D", "C", "B", "A", "S", "S+")
TIER_COLORS: tuple[str, ...] = (
    "#98a5b9",
    "#ff8989",
    "#ffb16e",
    "#c7d6eb",
    "#ace577",
    "#54deba",
    "#ffce66",
    "#fff49b",
)


@dataclass(frozen=True)
class AxisSpec:
    """单个雷达轴或评级卡指标规格定义。"""

    key: str
    label: str
    group: str
    unit: str
    min_sample: int
    lower_is_better: bool = False
    description: str = ""
    dynamic_scoring: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "group": self.group,
            "unit": self.unit,
            "minSample": self.min_sample,
            "lowerIsBetter": self.lower_is_better,
            "description": self.description,
            "dynamicScoring": self.dynamic_scoring,
        }


@dataclass(frozen=True)
class MetricSample:
    """单个球员在某一指标上的实测值与有效样本量。"""

    player_id: str
    value: float | None
    sample: int


def _quantile(sorted_vals: Sequence[float], q: float) -> float | None:
    if not sorted_vals:
        return None
    n = len(sorted_vals)
    if n == 1:
        return float(sorted_vals[0])
    pos = max(0.0, min(1.0, q)) * (n - 1)
    lo = int(pos)
    hi = min(n - 1, lo + 1)
    frac = pos - lo
    return float(sorted_vals[lo]) * (1.0 - frac) + float(sorted_vals[hi]) * frac


def _tier_from_percentile(
    pct: float,
    value: float,
    *,
    qualified_count: int,
    p50: float,
    p95: float,
    lower_is_better: bool,
    s_plus_min_pool: int,
) -> tuple[int, float]:
    if pct < 20.0:
        return 1, 0.0
    if pct < 40.0:
        return 2, 0.0
    if pct < 60.0:
        return 3, 0.0
    if pct < 80.0:
        return 4, 0.0
    if pct < 95.0:
        return 5, 0.0
    if pct >= 99.0 and qualified_count >= s_plus_min_pool:
        denom = abs(p95 - p50)
        exceed = (p95 - value) if lower_is_better else (value - p95)
        over = 0.0 if denom <= 1e-12 else max(0.0, min(1.0, exceed / denom))
        return 7, round(over, 4)
    return 6, 0.0


def rate_metric_pool(
    entries: Sequence[MetricSample],
    *,
    min_sample: int,
    lower_is_better: bool = False,
    s_plus_min_pool: int = 50,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """按同位置合格池计算 E–S+ 7 档评级、名次、BEST 标记与分位基准。"""
    qualified = [
        e
        for e in entries
        if e.value is not None and math.isfinite(e.value) and e.sample >= min_sample
    ]
    vals_asc = sorted(float(e.value) for e in qualified if e.value is not None)
    n = len(vals_asc)

    if n == 0:
        empty_bench: dict[str, Any] = {
            "qualifiedCount": 0,
            "minSample": min_sample,
            "lowerIsBetter": lower_is_better,
            "p25": None,
            "p50": None,
            "p75": None,
            "p95": None,
            "p99": None,
            "bestValue": None,
        }
        out = {
            e.player_id: {
                "tierIndex": 0,
                "tier": TIERS[0],
                "value": round(float(e.value), 4)
                if e.value is not None and math.isfinite(e.value)
                else None,
                "sample": int(e.sample),
                "minSample": min_sample,
                "rank": None,
                "total": 0,
                "percentile": None,
                "median": None,
                "isBest": False,
                "overBoundary": 0.0,
            }
            for e in entries
        }
        return out, empty_bench

    p50_val = float(_quantile(vals_asc, 0.50) or vals_asc[0])
    good_q25 = 0.75 if lower_is_better else 0.25
    good_q75 = 0.25 if lower_is_better else 0.75
    good_q95 = 0.05 if lower_is_better else 0.95
    good_q99 = 0.01 if lower_is_better else 0.99

    p25_val = float(_quantile(vals_asc, good_q25) or p50_val)
    p75_val = float(_quantile(vals_asc, good_q75) or p50_val)
    p95_val = float(_quantile(vals_asc, good_q95) or p50_val)
    p99_val = float(_quantile(vals_asc, good_q99) or p95_val)
    best_val = vals_asc[0] if lower_is_better else vals_asc[-1]

    bench: dict[str, Any] = {
        "qualifiedCount": n,
        "minSample": min_sample,
        "lowerIsBetter": lower_is_better,
        "p25": round(p25_val, 4),
        "p50": round(p50_val, 4),
        "p75": round(p75_val, 4),
        "p95": round(p95_val, 4),
        "p99": round(p99_val, 4),
        "bestValue": round(best_val, 4),
    }

    ratings_by_id: dict[str, dict[str, Any]] = {}
    for entry in entries:
        raw_val = (
            float(entry.value) if entry.value is not None and math.isfinite(entry.value) else None
        )
        if raw_val is None or entry.sample < min_sample:
            ratings_by_id[entry.player_id] = {
                "tierIndex": 0,
                "tier": TIERS[0],
                "value": round(raw_val, 4) if raw_val is not None else None,
                "sample": int(entry.sample),
                "minSample": min_sample,
                "rank": None,
                "total": n,
                "percentile": None,
                "median": round(p50_val, 4),
                "isBest": False,
                "overBoundary": 0.0,
            }
            continue

        if lower_is_better:
            below = sum(1 for x in vals_asc if x > raw_val)
            above = sum(1 for x in vals_asc if x < raw_val)
        else:
            below = sum(1 for x in vals_asc if x < raw_val)
            above = sum(1 for x in vals_asc if x > raw_val)

        pct = 100.0 if n == 1 else (below / (n - 1)) * 100.0
        rank = 1 + above
        tier_idx, over = _tier_from_percentile(
            pct,
            raw_val,
            qualified_count=n,
            p50=p50_val,
            p95=p95_val,
            lower_is_better=lower_is_better,
            s_plus_min_pool=s_plus_min_pool,
        )
        ratings_by_id[entry.player_id] = {
            "tierIndex": tier_idx,
            "tier": TIERS[tier_idx],
            "value": round(raw_val, 4),
            "sample": int(entry.sample),
            "minSample": min_sample,
            "rank": rank,
            "total": n,
            "percentile": round(pct, 1),
            "median": round(p50_val, 4),
            "isBest": rank == 1 and tier_idx > 0,
            "overBoundary": over,
        }
    return ratings_by_id, bench


def compute_position_ratings(
    players_metrics: Mapping[str, Mapping[str, tuple[float | None, int]]],
    axis_specs: Sequence[AxisSpec],
    *,
    s_plus_min_pool: int = 50,
) -> tuple[dict[str, dict[str, dict[str, Any]]], dict[str, dict[str, Any]]]:
    """批量对同位置全员执行多轴 E–S+ 评级，返回 (player_ratings, axis_benchmarks)。"""
    player_ids = sorted(players_metrics.keys())
    per_player: dict[str, dict[str, dict[str, Any]]] = {pid: {} for pid in player_ids}
    benchmarks: dict[str, dict[str, Any]] = {}

    for spec in axis_specs:
        entries = [
            MetricSample(
                player_id=pid,
                value=players_metrics[pid].get(spec.key, (None, 0))[0],
                sample=int(players_metrics[pid].get(spec.key, (None, 0))[1]),
            )
            for pid in player_ids
        ]
        rated, bench = rate_metric_pool(
            entries,
            min_sample=spec.min_sample,
            lower_is_better=spec.lower_is_better,
            s_plus_min_pool=s_plus_min_pool,
        )
        benchmarks[spec.key] = bench
        for pid in player_ids:
            per_player[pid][spec.key] = rated[pid]

    return per_player, benchmarks
