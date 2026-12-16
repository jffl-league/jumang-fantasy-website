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
from typing import Any

from src.common.config import REPO_ROOT, load_league_config, resolve_league_context

_CFG = load_league_config()

DIVISIONS = int(_CFG.get("divisions", 4))
PLAYOFF_TEAMS = int(_CFG.get("playoffTeams", 7))
WILDCARDS = PLAYOFF_TEAMS - DIVISIONS
DEFAULT_TIEBREAKERS: tuple[str, ...] = ("winRate", "divisionWinRate", "pointsFor", "teamId")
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


def _rate(wins, losses, ties):
    games = wins + losses + ties
    return (wins + 0.5 * ties) / games if games else 0.0


def _state_key(s, tiebreakers: Sequence[str] | None = None):
    """与 ESPN playoffSeed 完全一致的确定性排序键；支持按规则配置 tiebreakers。"""
    order = tuple(tiebreakers) if tiebreakers else DEFAULT_TIEBREAKERS
    if order == DEFAULT_TIEBREAKERS:
        return (
            -_rate(s["w"], s["l"], s["t"]),
            -_rate(s["dw"], s["dl"], s["dt"]),
            -s["pf"],
            s["id"],
        )
    parts: list[float | int] = []
    for key in order:
        if key == "winRate":
            parts.append(-_rate(s["w"], s["l"], s["t"]))
        elif key == "divisionWinRate":
            parts.append(-_rate(s["dw"], s["dl"], s["dt"]))
        elif key == "pointsFor":
            parts.append(-s["pf"])
        elif key == "teamId":
            parts.append(s["id"])
    if "teamId" not in order:
        parts.append(s["id"])
    return tuple(parts)


def _canon(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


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


def _mode(counter, default=None, prefer_small=True):
    if not counter:
        return default
    if prefer_small:
        return max(counter.items(), key=lambda kv: (kv[1], -kv[0]))[0]
    return max(counter.items(), key=lambda kv: (kv[1], str(kv[0])))[0]


def _build_states(teams):
    """把 league.teams 转成最小计算状态（只保留战绩与分区）。"""
    states = {}
    for t in teams:
        tid = t.get("id")
        if tid is None:
            continue
        dr = t.get("divisionRecord") or {}
        states[tid] = {
            "id": tid,
            "div": t.get("divisionId"),
            "w": int(t.get("wins") or 0),
            "l": int(t.get("losses") or 0),
            "t": int(t.get("ties") or 0),
            "dw": int(dr.get("wins") or 0),
            "dl": int(dr.get("losses") or 0),
            "dt": int(dr.get("ties") or 0),
            "pf": float(t.get("pointsFor") or 0),
        }
    return states


def _remaining_games(payload, week):
    """列出尚未结算的常规赛对局（本周未结算 + 未来周）。"""
    out = []
    for s in payload.get("schedule") or []:
        period = s.get("matchupPeriodId")
        if not isinstance(period, int) or period < week:
            continue
        if s.get("winner") != "UNDECIDED":
            continue
        if s.get("playoffTierType") not in (None, "NONE"):
            continue
        away, home = s.get("away") or {}, s.get("home") or {}
        if away.get("teamId") is None or home.get("teamId") is None:
            continue
        out.append(
            {"id": s.get("id"), "period": period, "away": away["teamId"], "home": home["teamId"]}
        )
    return out


def _apply_outcome(states, game, home_wins):
    """叠加一场结果，返回新状态表（不修改入参）。"""
    a, h = game["away"], game["home"]
    if a not in states or h not in states:
        return states
    new = dict(states)
    sa, sh = dict(states[a]), dict(states[h])
    if home_wins:
        sh["w"] += 1
        sa["l"] += 1
        if sh["div"] == sa["div"]:
            sh["dw"] += 1
            sa["dl"] += 1
    else:
        sa["w"] += 1
        sh["l"] += 1
        if sh["div"] == sa["div"]:
            sa["dw"] += 1
            sh["dl"] += 1
    new[a], new[h] = sa, sh
    return new


def _evaluate(
    states,
    division_ids,
    *,
    divisions: int | None = None,
    playoff_teams: int | None = None,
    tiebreakers: Sequence[str] | None = None,
):
    """给定完整赛季结局 → (分区冠军 set, 季后赛种子 dict, 全联盟名次 dict)。"""
    div_count = DIVISIONS if divisions is None else int(divisions)
    playoff_count = PLAYOFF_TEAMS if playoff_teams is None else int(playoff_teams)

    def key_fn(st):
        return _state_key(st, tiebreakers)

    ordered = sorted(states.values(), key=key_fn)
    overall_rank = {t["id"]: i + 1 for i, t in enumerate(ordered)}

    if div_count <= 0:
        seeds = {t["id"]: i + 1 for i, t in enumerate(ordered[:playoff_count])}
        return set(), seeds, overall_rank

    if div_count == 1:
        champs = {ordered[0]["id"]} if ordered else set()
        seeds = {t["id"]: i + 1 for i, t in enumerate(ordered[:playoff_count])}
        return champs, seeds, overall_rank

    champs = set()
    for div in division_ids:
        members = [s for s in states.values() if s["div"] == div]
        if members:
            champs.add(min(members, key=key_fn)["id"])

    champs_sorted = sorted((states[c] for c in champs if c in states), key=key_fn)
    seeds = {t["id"]: i + 1 for i, t in enumerate(champs_sorted)}
    wildcards = max(0, playoff_count - len(champs_sorted))
    for i, t in enumerate([s for s in ordered if s["id"] not in champs][:wildcards]):
        seeds[t["id"]] = len(champs_sorted) + i + 1
    return champs, seeds, overall_rank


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
