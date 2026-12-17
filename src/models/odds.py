"""季后赛种子排序、战绩边界资格锁定与结局枚举模型。"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import math
import os
import random
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from src.common.config import REPO_ROOT, resolve_league_context
from src.models.clinch import (
    _compute_strict_bounds,
    _extract_espn_sim_map,
    _norm_pct,
    _with_pf_bias,
)
from src.models.standings import (
    DEFAULT_TIEBREAKERS,
    DIVISIONS,
    PLAYOFF_TEAMS,
    WILDCARDS,
    _apply_outcome,
    _build_states,
    _evaluate,
    _rate,
    _remaining_games,
    _state_key,
)

__all__ = [
    "CORE_FIELDS",
    "DEFAULT_TIEBREAKERS",
    "DIVISIONS",
    "ENUM_LIMIT",
    "MC_SAMPLES",
    "PLAYOFF_TEAMS",
    "WILDCARDS",
    "_apply_outcome",
    "_build_states",
    "_canon",
    "_compute_strict_bounds",
    "_evaluate",
    "_extract_espn_sim_map",
    "_mode",
    "_norm_pct",
    "_rate",
    "_remaining_games",
    "_state_key",
    "_with_pf_bias",
    "main",
    "recompute",
]

ENUM_LIMIT = 16  # 2^16 = 65536 结局，精确枚举可接受
MC_SAMPLES = 4000

CORE_FIELDS = (
    "qualification",
    "playoffOdds",
    "divisionTitleOdds",
    "projectedRank",
    "modelExpectedSeed",
    "projectedRecord",
    "expectedWins",
    "rank",
)


def _canon(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def _mode(counter, default=None, prefer_small=True):
    if not counter:
        return default
    if prefer_small:
        return max(counter.items(), key=lambda kv: (kv[1], -kv[0]))[0]
    return max(counter.items(), key=lambda kv: (kv[1], str(kv[0])))[0]


def recompute(
    league,
    payload,
    *,
    divisions: int | None = None,
    playoff_teams: int | None = None,
    tiebreakers: Sequence[str] | None = None,
    config: dict | None = None,
):
    """原地重算 league 的种子顺序、资格与概率；返回摘要。"""
    teams = league.get("teams") or []
    if not teams or not (payload.get("schedule") or payload.get("teams")):
        return {"status": "SKIP", "reason": "缺少球队或赛程数据"}

    cfg = config if isinstance(config, dict) else {}
    div_count = int(divisions) if divisions is not None else int(cfg.get("divisions", DIVISIONS))
    playoff_count = (
        int(playoff_teams)
        if playoff_teams is not None
        else int(cfg.get("playoffTeams", PLAYOFF_TEAMS))
    )
    tb = tiebreakers if tiebreakers is not None else cfg.get("tiebreakers")

    states = _build_states(teams)
    week = int(league.get("week") or 0)
    games = _remaining_games(payload, week)
    n = len(games)
    exact = n <= ENUM_LIMIT
    total = (1 << n) if exact else MC_SAMPLES

    division_ids = sorted({s["div"] for s in states.values() if s["div"] is not None})
    team_ids = sorted(states)

    playoff_count_map = Counter()
    division_count = Counter()
    seed_sum, seed_n, wins_sum = Counter(), Counter(), Counter()
    rank_counter = {tid: Counter() for tid in team_ids}
    rec_counter = {tid: Counter() for tid in team_ids}

    if exact:
        outcomes = itertools.product((False, True), repeat=n) if n else [()]
    else:
        rng = random.Random(20261209)
        outcomes = [tuple(rng.random() < 0.5 for _ in range(n)) for _ in range(MC_SAMPLES)]

    for mask in outcomes:
        cur = states
        for game, flag in zip(games, mask, strict=False):
            cur = _apply_outcome(cur, game, flag)
        champs, seeds, ranks = _evaluate(
            cur,
            division_ids,
            divisions=div_count,
            playoff_teams=playoff_count,
            tiebreakers=tb,
        )
        for tid in team_ids:
            if tid in seeds:
                playoff_count_map[tid] += 1
                seed_sum[tid] += seeds[tid]
                seed_n[tid] += 1
            if tid in champs:
                division_count[tid] += 1
            s = cur[tid]
            rank_counter[tid][ranks[tid]] += 1
            rec_counter[tid][(s["w"], s["l"], s["t"])] += 1
            wins_sum[tid] += s["w"]

    espn_sim = _extract_espn_sim_map(payload)
    use_espn_sim = n > 0 and bool(team_ids) and all(tid in espn_sim for tid in team_ids)

    if exact and n > 0:
        strict_bounds = _compute_strict_bounds(
            states,
            games,
            division_ids,
            divisions=div_count,
            playoff_teams=playoff_count,
            tiebreakers=tb,
            playoff_count_map=playoff_count_map,
            division_count=division_count,
            total=total,
        )
    else:
        strict_bounds = None

    before = [[_canon(t.get(k)) for k in CORE_FIELDS] for t in teams]
    for t in teams:
        tid = t.get("id")
        if tid not in states:
            continue
        if strict_bounds is not None and tid in strict_bounds:
            div_cl, pl_cl, elim = strict_bounds[tid]
        else:
            div_cl = division_count[tid] == total
            pl_cl = playoff_count_map[tid] == total
            elim = playoff_count_map[tid] == 0
        t["qualification"] = {
            "divisionClinched": div_cl,
            "playoffClinched": pl_cl,
            "eliminated": elim,
            "method": "exact-outcome-bounds-v2" if exact else "monte-carlo-bounds-v2",
        }
        sim_row = espn_sim.get(tid) if use_espn_sim else None
        t["playoffOdds"] = (
            sim_row["playoffOdds"]
            if sim_row is not None
            else round(playoff_count_map[tid] / total, 6)
        )
        t["divisionTitleOdds"] = (
            sim_row["divisionTitleOdds"]
            if (sim_row is not None and "divisionTitleOdds" in sim_row)
            else round(division_count[tid] / total, 6)
        )
        t["projectedRank"] = _mode(rank_counter[tid], default=t.get("rank"))
        t["expectedWins"] = round(wins_sum[tid] / total, 3)
        t["modelExpectedSeed"] = (
            sim_row["modelExpectedSeed"]
            if (sim_row is not None and "modelExpectedSeed" in sim_row)
            else (round(seed_sum[tid] / seed_n[tid], 2) if seed_n[tid] else None)
        )
        rec = _mode(rec_counter[tid], default=None, prefer_small=False)
        t["projectedRecord"] = (
            sim_row["projectedRecord"]
            if (sim_row is not None and "projectedRecord" in sim_row)
            else ({"wins": rec[0], "losses": rec[1], "ties": rec[2]} if rec else None)
        )
        if not isinstance(t.get("rank"), int) or t["rank"] < 1:
            t["rank"] = _mode(rank_counter[tid], default=99)

    league["teams"] = sorted(teams, key=lambda t: (t.get("rank") or 999, t.get("id") or 0))
    after = [[_canon(t.get(k)) for k in CORE_FIELDS] for t in league["teams"]]
    changed = before != after

    old_model = league.get("oddsModel") or {}
    expected_method = (
        "espn-standings-sim" if use_espn_sim else ("exact-enumeration" if exact else "monte-carlo")
    )
    src_hash = hashlib.sha256(
        (
            _canon(
                [
                    {
                        "id": s["id"],
                        "w": s["w"],
                        "l": s["l"],
                        "t": s["t"],
                        "dw": s["dw"],
                        "dl": s["dl"],
                        "dt": s["dt"],
                        "pf": s["pf"],
                        "div": s["div"],
                    }
                    for s in states.values()
                ]
            )
            + _canon([[g["away"], g["home"]] for g in games])
            + (_canon(espn_sim) if use_espn_sim else "")
        ).encode("utf-8")
    ).hexdigest()
    model = dict(old_model)
    model.update(
        {
            "version": "jffl-outcome-v2",
            "inputHash": src_hash,
            "computedAt": (
                datetime.now(UTC).isoformat(timespec="microseconds")
                if changed or old_model.get("version") != "jffl-outcome-v2"
                else old_model.get("computedAt")
            ),
            "sourceAsOf": (
                (league.get("syncedAt") or old_model.get("sourceAsOf"))
                if changed or old_model.get("version") != "jffl-outcome-v2"
                else old_model.get("sourceAsOf")
            ),
            "simulations": total,
            "remainingGames": n,
            "completedGames": sum(s["w"] + s["l"] + s["t"] for s in states.values()) // 2,
            "pregameProjectionGames": 0,
            "partialWeek": any(g["period"] == week for g in games),
            "maxMonteCarlo95HalfWidth": (
                0 if (exact or use_espn_sim) else round(1.96 * math.sqrt(0.25 / total) * 100, 2)
            ),
            "method": expected_method,
            "status": "ready",
        }
    )
    if use_espn_sim:
        model["source"] = "ESPN mStandings currentSimulationResults"
    else:
        model.pop("source", None)
    if div_count != DIVISIONS:
        model["divisionCount"] = div_count
    if playoff_count != PLAYOFF_TEAMS:
        model["playoffTeams"] = playoff_count
    league["oddsModel"] = model

    return {
        "status": "BUILT" if changed else "NO_CHANGE",
        "remainingGames": n,
        "outcomes": total,
        "method": model["method"],
        "clinchedDivisions": [
            t["abbrev"]
            for t in league["teams"]
            if (t.get("qualification") or {}).get("divisionClinched")
        ],
        "eliminated": [
            t["abbrev"] for t in league["teams"] if (t.get("qualification") or {}).get("eliminated")
        ],
        "order": [t.get("rank") for t in league["teams"]],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="重算积分榜种子/资格/概率")
    ap.add_argument("--root", help="项目根目录（默认仓库根目录）")
    ap.add_argument("--league-slug", "--league-name", dest="league_slug", help="联盟配置 slug")
    ap.add_argument("--league", default=None, help="league.json 文件路径")
    ap.add_argument("--payload", required=True)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--report", action="store_true")
    args = ap.parse_args(argv)

    root = Path(args.root).resolve() if args.root else REPO_ROOT
    ctx = resolve_league_context(root, args.league_slug) if args.league_slug else None
    league_path = args.league or str(
        (ctx.data_dir / "league.json") if ctx else Path("preview-fusion/data/league.json")
    )

    with open(league_path, encoding="utf-8") as f:
        league = json.load(f)
    with open(args.payload, encoding="utf-8") as f:
        payload = json.load(f)
    summary = recompute(league, payload, config=(ctx.config if ctx else None))
    print(json.dumps(summary, ensure_ascii=False))
    if args.report:
        for t in league["teams"]:
            q = t.get("qualification") or {}
            print(
                "%2s %-8s 季后赛 %5.1f%% 分区冠 %5.1f%% %s%s%s"
                % (
                    t.get("rank"),
                    t.get("abbrev"),
                    (t.get("playoffOdds") or 0) * 100,
                    (t.get("divisionTitleOdds") or 0) * 100,
                    "🏆" if q.get("divisionClinched") else "",
                    "✓" if q.get("playoffClinched") else "",
                    "✗" if q.get("eliminated") else "",
                )
            )
    if args.write and summary["status"] == "BUILT":
        tmp = league_path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            json.dump(league, f, ensure_ascii=False, separators=(",", ":"))
            f.write("\n")
        os.replace(tmp, league_path)
        print("WROTE", league_path)
    return 0
