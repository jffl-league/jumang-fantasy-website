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
from datetime import UTC, datetime

from src.common.config import load_league_config

_CFG = load_league_config()

DIVISIONS = int(_CFG.get("divisions", 4))
PLAYOFF_TEAMS = int(_CFG.get("playoffTeams", 7))
WILDCARDS = PLAYOFF_TEAMS - DIVISIONS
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


def _state_key(s):
    """与 ESPN playoffSeed 完全一致的确定性排序键。"""
    return (-_rate(s["w"], s["l"], s["t"]), -_rate(s["dw"], s["dl"], s["dt"]), -s["pf"], s["id"])


def _canon(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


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


def _evaluate(states, division_ids):
    """给定完整赛季结局 → (分区冠军 set, 季后赛种子 dict, 全联盟名次 dict)。"""
    ordered = sorted(states.values(), key=_state_key)
    overall_rank = {t["id"]: i + 1 for i, t in enumerate(ordered)}

    champs = set()
    for div in division_ids:
        members = [s for s in states.values() if s["div"] == div]
        if members:
            champs.add(min(members, key=_state_key)["id"])

    champs_sorted = sorted((states[c] for c in champs if c in states), key=_state_key)
    seeds = {t["id"]: i + 1 for i, t in enumerate(champs_sorted)}
    for i, t in enumerate([s for s in ordered if s["id"] not in champs][:WILDCARDS]):
        seeds[t["id"]] = DIVISIONS + i + 1
    return champs, seeds, overall_rank


def recompute(league, payload):
    """原地重算 league 的种子顺序、资格与概率；返回摘要。"""
    teams = league.get("teams") or []
    if not teams or not (payload.get("schedule") or payload.get("teams")):
        return {"status": "SKIP", "reason": "缺少球队或赛程数据"}

    states = _build_states(teams)
    week = int(league.get("week") or 0)
    games = _remaining_games(payload, week)
    n = len(games)
    exact = n <= ENUM_LIMIT
    total = (1 << n) if exact else MC_SAMPLES

    division_ids = sorted({s["div"] for s in states.values() if s["div"] is not None})
    team_ids = sorted(states)

    playoff_count = Counter()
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
        champs, seeds, ranks = _evaluate(cur, division_ids)
        for tid in team_ids:
            if tid in seeds:
                playoff_count[tid] += 1
                seed_sum[tid] += seeds[tid]
                seed_n[tid] += 1
            if tid in champs:
                division_count[tid] += 1
            s = cur[tid]
            rank_counter[tid][ranks[tid]] += 1
            rec_counter[tid][(s["w"], s["l"], s["t"])] += 1
            wins_sum[tid] += s["w"]

    before = [[_canon(t.get(k)) for k in CORE_FIELDS] for t in teams]
    for t in teams:
        tid = t.get("id")
        if tid not in states:
            continue
        t["qualification"] = {
            "divisionClinched": division_count[tid] == total,
            "playoffClinched": playoff_count[tid] == total,
            "eliminated": playoff_count[tid] == 0,
            "method": "exact-outcome-bounds-v2" if exact else "monte-carlo-bounds-v2",
        }
        t["playoffOdds"] = round(playoff_count[tid] / total, 6)
        t["divisionTitleOdds"] = round(division_count[tid] / total, 6)
        t["projectedRank"] = _mode(rank_counter[tid], default=t.get("rank"))
        t["expectedWins"] = round(wins_sum[tid] / total, 3)
        t["modelExpectedSeed"] = round(seed_sum[tid] / seed_n[tid], 2) if seed_n[tid] else None
        rec = _mode(rec_counter[tid], default=None, prefer_small=False)
        t["projectedRecord"] = {"wins": rec[0], "losses": rec[1], "ties": rec[2]} if rec else None
        if not isinstance(t.get("rank"), int) or t["rank"] < 1:
            t["rank"] = _mode(rank_counter[tid], default=99)

    league["teams"] = sorted(teams, key=lambda t: (t.get("rank") or 999, t.get("id") or 0))
    after = [[_canon(t.get(k)) for k in CORE_FIELDS] for t in league["teams"]]
    changed = before != after

    old_model = league.get("oddsModel") or {}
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
                0 if exact else round(1.96 * math.sqrt(0.25 / total) * 100, 2)
            ),
            "method": "exact-enumeration" if exact else "monte-carlo",
            "status": "ready",
        }
    )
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
    ap.add_argument("--league", default="preview-fusion/data/league.json")
    ap.add_argument("--payload", required=True)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--report", action="store_true")
    args = ap.parse_args(argv)

    with open(args.league, encoding="utf-8") as f:
        league = json.load(f)
    with open(args.payload, encoding="utf-8") as f:
        payload = json.load(f)
    summary = recompute(league, payload)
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
        tmp = args.league + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            json.dump(league, f, ensure_ascii=False, separators=(",", ":"))
            f.write("\n")
        os.replace(tmp, args.league)
        print("WROTE", args.league)
    return 0
