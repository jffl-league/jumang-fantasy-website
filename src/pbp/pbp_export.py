#!/usr/bin/env python3
"""Offline static PBP exporter. Python >=3.11; pandas, pyarrow, duckdb, tzdata."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from datetime import UTC, datetime
from itertools import zip_longest
from pathlib import Path
from typing import Any, cast

import duckdb
import pandas as pd

from src.league.roster import has_week_activity
from src.pbp.evaluator import NflWinProbEvaluator
from src.pbp.extractor import (
    NflPbpWinProbExtractor,
    SportDuckDbClient,
    build_initial_last_key,
)
from src.pbp.labels import (
    _build_non_td_jump_label,
    _build_td_jump_label,
    _fantasy_impact_role,
)
from src.pbp.play_scoring import (
    INACTIVE_INJURY_STATUSES,
    _eval_dst_pts_bracket,
    _eval_dst_total_bracket,
    _eval_dst_yds_bracket,
    _norm_cdf,
)
from src.scoring.constants import (
    BENCH_SLOT_IDS,
    CANONICAL_SLOT_SEQUENCE,
    DEFAULT_POSITION_MAP,
    IR_SLOT_IDS,
    LINEUP_SLOT_MAP,
    NFL_ABBREV_TO_PRO_TEAM_ID,
    NFL_PRO_TEAM_ABBREV,
    NFLVERSE_TEAM_ALIAS_TO_ESPN,
    SLOT_MAP,
    STAT_MAPPING,
    get_nfl_pro_team_abbrev,
    get_player_position,
    get_roster_slot,
    resolve_nfl_pro_team_id,
)
from src.scoring.rules import NflSettingsParser, StrictRules

__all__ = [
    "BENCH_SLOT_IDS",
    "CANONICAL_SLOT_SEQUENCE",
    "DEFAULT_POSITION_MAP",
    "IR_SLOT_IDS",
    "LINEUP_SLOT_MAP",
    "NFL_ABBREV_TO_PRO_TEAM_ID",
    "NFL_PRO_TEAM_ABBREV",
    "NFLVERSE_TEAM_ALIAS_TO_ESPN",
    "NflPbpWinProbExtractor",
    "NflSettingsParser",
    "NflWinProbEvaluator",
    "SLOT_MAP",
    "SOURCE_SHA256",
    "STAT_MAPPING",
    "SportDuckDbClient",
    "StrictRules",
    "_build_non_td_jump_label",
    "_build_td_jump_label",
    "_eval_dst_pts_bracket",
    "_eval_dst_total_bracket",
    "_eval_dst_yds_bracket",
    "_fantasy_impact_role",
    "_norm_cdf",
    "build_initial_last_key",
    "export",
    "format_curve_windows",
    "get_nfl_pro_team_abbrev",
    "get_player_position",
    "get_roster_slot",
    "main",
    "raw_rosters",
    "require",
    "resolve_nfl_pro_team_id",
    "sha256",
]

SOURCE_SHA256 = {
    "parsers/constants.py": "3fdfea955a6e3fc89a96cd259f6891a6104dcdff7f211ecad84343fba08fab7b",
    "parsers/pbp_winprob_extractor.py": "13ec2d09abbe368ca9d9686b9cad8d2f215ace0bcb59e1c67ec673ed60b1ea88",
    "evaluators/win_prob_evaluator.py": "ac6759e8ae119adeb69e2c080e75e66c10477ce5a8ac4ace3b6c72610d1aa954",
    "parsers/settings_parser.py": "1245dd296c42cef9647048945196f97f278d133bf79d5221b9d4854bc4cff540",
}


def sha256(path: Path | str) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def format_curve_windows(raw_windows: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for w in raw_windows or []:
        if not isinstance(w, dict):
            continue
        x0 = float(w.get("x0", 0.0))
        x1 = float(w.get("x1", 0.0))
        if not (math.isfinite(x0) and math.isfinite(x1) and x1 > x0):
            continue
        out.append(
            {
                "label": str(w.get("label") or ""),
                "x0": round(x0, 5),
                "x1": round(x1, 5),
                "awayScore": round(float(w.get("away_score") or 0.0), 2),
                "homeScore": round(float(w.get("home_score") or 0.0), 2),
                "awayStarters": int(w.get("away_starters") or 0),
                "homeStarters": int(w.get("home_starters") or 0),
                "pending": bool(w.get("is_pending", False)),
                "live": bool(w.get("is_live", False)),
            }
        )
    return out


def require(condition: Any, message: str) -> None:
    if not condition:
        raise ValueError(message)


def raw_rosters(raw: dict[str, Any]):
    for team in raw["teams"]:
        roster = team.get("roster", [])
        if isinstance(roster, dict):
            for entry in roster.get("entries", []):
                player = entry["playerPoolEntry"]["player"]
                yield int(team["id"]), int(player["id"]), int(entry["lineupSlotId"]), player
        else:
            for player in roster:
                yield int(team["id"]), int(player["playerId"]), int(player["lineupSlotId"]), player


def export(args: argparse.Namespace) -> dict[str, Any]:
    paths = {
        k: Path(getattr(args, k)).resolve()
        for k in ("league", "pbp", "espn_raw", "games", "players")
    }
    output = Path(args.output).resolve()
    manifest_path = output.parent / "pbp-manifest.json"
    require(
        manifest_path not in paths.values()
        and manifest_path != output
        and manifest_path != Path(__file__).resolve(),
        "Manifest must not overwrite inputs, snapshot or exporter",
    )
    require(
        output not in paths.values() and output != Path(__file__).resolve(),
        "Output must not overwrite inputs or exporter",
    )
    fingerprints = {k: sha256(p) for k, p in paths.items()}
    require(
        fingerprints["league"] == args.expected_league_sha256.lower(),
        "Baseline SHA256 mismatch; no output written",
    )
    league = json.loads(paths["league"].read_text(encoding="utf-8"))
    raw = json.loads(paths["espn_raw"].read_text(encoding="utf-8"))
    require(
        league.get("schemaVersion") == 1
        and isinstance(league.get("teams"), list)
        and len(league["teams"]) >= 2
        and isinstance(league.get("matchups"), list)
        and len(league["matchups"]) >= 1,
        "Unexpected baseline schema",
    )
    require(
        league["season"] == args.season
        and league["week"] == args.week
        and league["matchupPeriod"] == args.week,
        "Baseline season/week/matchupPeriod mismatch",
    )
    require(int(raw.get("season", raw.get("seasonId", -1))) == args.season, "ESPN season mismatch")
    require(
        int(raw.get("leagueId", raw.get("id", -1))) == int(league["leagueId"]),
        "ESPN league ID mismatch",
    )
    if "scoringPeriodId" in raw:
        require(int(raw["scoringPeriodId"]) == args.week, "ESPN week mismatch")
    settings = raw.get("scoringSettings", raw.get("settings", {}).get("scoringSettings"))
    require(isinstance(settings, dict) and settings.get("scoringItems"), "No real scoringItems")
    items = settings["scoringItems"]
    for item in items:
        require(str(item["statId"]) in STAT_MAPPING, "Unmapped statId: " + str(item["statId"]))
        require(
            "points" in item and item["points"] is not None,
            "Missing points for statId " + str(item["statId"]),
        )
    parsed_rules = NflSettingsParser.parse_scoring_settings(
        {"settings": {"scoringSettings": settings}}
    )["rules"]
    rules = StrictRules(parsed_rules)
    actual: dict[int, float] = {}
    actual_stats: dict[int, dict[str, Any]] = {}
    zero_actual_blocks: set[int] = set()
    roster_members: dict[int, tuple[int, int]] = {}
    predictions: dict[int, float] = {}
    for tid, pid, slot, player in raw_rosters(raw):
        roster_members[pid] = (tid, slot)
        predicted = [
            v
            for v in player.get("stats", [])
            if v.get("scoringPeriodId") == args.week
            and v.get("statSourceId") == 1
            and v.get("statSplitTypeId") == 1
            and v.get("seasonId") in (args.season, None)
        ]
        require(len(predicted) <= 1, "Ambiguous prediction stats for player " + str(pid))
        if predicted:
            require(
                predicted[0].get("appliedTotal") is not None,
                "Missing predicted appliedTotal",
            )
            predictions[pid] = float(predicted[0]["appliedTotal"])
        stats = [
            s
            for s in player.get("stats", [])
            if s.get("scoringPeriodId") == args.week
            and s.get("statSourceId") == 0
            and s.get("statSplitTypeId") == 1
            and s.get("seasonId") in (args.season, None)
        ]
        require(len(stats) <= 1, "Ambiguous actual stats for player " + str(pid))
        if stats:
            require(stats[0].get("appliedTotal") is not None, "Missing actual appliedTotal")
            if has_week_activity(stats[0]):
                actual[pid] = float(stats[0]["appliedTotal"])
                actual_stats[pid] = stats[0]
            elif abs(float(stats[0]["appliedTotal"])) < 1e-7:
                zero_actual_blocks.add(pid)
    pbp_raw = pd.read_parquet(paths["pbp"])
    pbp = cast(
        pd.DataFrame, pbp_raw[(pbp_raw["season"] == args.season) & (pbp_raw["week"] == args.week)]
    ).copy()
    require(len(pbp) > 0, "No PBP rows for requested week")
    require("desc" in pbp or "play_desc" in pbp, "No play description column")
    if "play_desc" not in pbp:
        pbp = pbp.rename(columns={"desc": "play_desc"})
    games_raw = pd.read_parquet(paths["games"])
    games = cast(
        pd.DataFrame,
        games_raw[
            (games_raw["season"] == args.season)
            & (games_raw["week"] == args.week)
            & (games_raw["game_type"] == "REG")
        ],
    ).copy()
    require(len(games) > 0, "No regular-season schedule")
    games["game_date"] = games["gameday"]
    games["season_type"] = games["game_type"]
    games["is_completed"] = pd.notna(games["away_score"]) & pd.notna(games["home_score"])
    require(
        set(pbp["game_id"]).issubset(set(games["game_id"])),
        "PBP game absent from selected schedule",
    )
    completed_by_gid = games.set_index("game_id")["is_completed"].to_dict()
    pbp_game_ids = sorted(pbp["game_id"].drop_duplicates().tolist())
    require(
        all(bool(completed_by_gid.get(g)) for g in pbp_game_ids),
        "PBP game not completed",
    )
    players_raw = cast(pd.DataFrame, pd.read_parquet(paths["players"])[["gsis_id", "espn_id"]])
    players = players_raw.rename(columns={"gsis_id": "player_id"})
    players = players.dropna().drop_duplicates().sort_values(["player_id", "espn_id"]).copy()
    require(not players["player_id"].duplicated().any(), "Ambiguous GSIS to ESPN mapping")
    players["season"] = args.season  # Identity-map context only; not a historical roster claim.
    with duckdb.connect(":memory:") as conn:
        conn.register("pbp_plays", pbp)
        conn.register("games", games)
        conn.register("players_season", players)
        week_pbp = NflPbpWinProbExtractor.extract_week_pbp_from_conn(conn, args.season, args.week)
    require(week_pbp is not None, "No extractable PBP")
    assert week_pbp is not None
    game_by_tid: dict[int, dict[str, Any]] = {}
    for game in week_pbp["games"].values():
        for tid in [game["home_pro_tid"], game["away_pro_tid"]]:
            game_by_tid[int(tid)] = game
    teams = {int(t["id"]): t for t in league["teams"]}
    selected = sorted(set(args.matchup_id))
    matchups = {int(m["id"]): m for m in league["matchups"]}
    require(all(i in matchups for i in selected), "Requested matchup absent from baseline")
    prepared: list[dict[str, Any]] = []
    parsed_teams: list[dict[str, Any]] = []
    audits: dict[int, dict[str, Any]] = {}
    for mid in selected:
        m = matchups[mid]
        model: dict[str, Any] = {"matchup_id": mid, "is_completed": False}
        side_players: dict[str, list[dict[str, Any]]] = {}
        projection_audit: dict[str, dict[str, Any]] = {}
        for side in ["home", "away"]:
            tid = int(m["sides"][side]["teamId"])
            team = teams[tid]
            starters: list[dict[str, Any]] = []
            for p in team["roster"]:
                if p["group"] != "starter":
                    continue
                pid = int(p["id"])
                require(
                    roster_members.get(pid) == (tid, p["slotId"]),
                    "ESPN and baseline lineup mismatch for " + p["name"],
                )
                nfl_team = p.get("nflTeam")
                nfl_norm = str(nfl_team or "").strip().upper()
                is_free_agent = nfl_norm == "FA" or (
                    nfl_norm == ""
                    and (
                        p.get("proTeamId") is None
                        or (
                            isinstance(p.get("proTeamId"), int)
                            and not isinstance(p.get("proTeamId"), bool)
                            and int(p["proTeamId"]) == 0
                        )
                    )
                )
                require(
                    isinstance(p.get("projected"), (float, int)),
                    "Missing player projection: " + p["name"],
                )
                if pid in predictions:
                    require(
                        abs(predictions[pid] - float(p["projected"])) < 1e-7,
                        "ESPN statSourceId=1 prediction differs from baseline: " + p["name"],
                    )
                else:
                    require(
                        abs(float(p["projected"])) < 1e-7,
                        "ESPN statSourceId=1 prediction differs from baseline: " + p["name"],
                    )
                ptid: int | None
                if is_free_agent:
                    ptid = None
                    gm = None
                else:
                    ptid = resolve_nfl_pro_team_id(nfl_team)
                    require(ptid is not None and ptid > 0, "Unmapped NFL team: " + str(nfl_team))
                    assert ptid is not None
                    gm = game_by_tid.get(ptid)
                if gm and gm.get("is_completed"):
                    require(
                        p["position"] != "D/ST",
                        "Completed D/ST series not validated in this exporter version",
                    )
                    require(gm.get("has_pbp"), "Completed NFL game missing PBP: " + gm["game_id"])
                    is_completed_dnp = (
                        pid in zero_actual_blocks
                        or str(p.get("injuryStatus") or "").upper() in INACTIVE_INJURY_STATUSES
                        or abs(float(p["projected"])) < 1e-7
                    )
                    require(
                        pid in actual or is_completed_dnp,
                        "Missing actual statSourceId=0 for completed starter: " + p["name"],
                    )
                if pid in actual:
                    require(
                        p.get("points") is not None
                        and abs(float(p["points"]) - actual[pid]) < 1e-6,
                        "ESPN actual vs baseline player score mismatch: " + p["name"],
                    )
                    require(
                        gm and gm.get("has_pbp"),
                        "Actual score exists without PBP coverage: " + p["name"],
                    )
                starters.append(
                    {
                        "id": pid,
                        "name": p["name"],
                        "slot": p["slot"],
                        "position": p["position"],
                        "pro_team_id": ptid,
                        "proj": float(p["projected"]),
                        "actual": actual.get(pid, 0.0),
                        "has_played": pid in actual,
                        "injury_status": p["injuryStatus"],
                    }
                )
            team_actual = sum(p["actual"] for p in starters)
            require(
                abs(team_actual - float(m["sides"][side]["points"])) < 1e-6,
                "Team actual does not equal starter sum",
            )
            projection_sum = sum(p["proj"] for p in starters)
            model.update(
                {
                    side + "_name": team["name"],
                    side + "_abbr": team["abbrev"],
                    side + "_actual": team_actual,
                    side + "_pregame_proj": projection_sum,
                    side + "_live_proj": sum(
                        p["actual"] if p["has_played"] else p["proj"] for p in starters
                    ),
                }
            )
            side_players[side] = starters
            parsed_teams.append({"id": tid, "starters": starters})
            projection_audit[side] = {
                "teamId": tid,
                "playerProjectionSum": round(projection_sum, 8),
                "snapshotLiveProjection": m["sides"][side]["projected"],
                "players": [
                    {"id": p["id"], "name": p["name"], "projection": p["proj"]} for p in starters
                ],
            }
        model["duels"] = [
            {"away_player": a, "home_player": h}
            for a, h in zip_longest(side_players["away"], side_players["home"])
        ]
        prepared.append(model)
        historical = [
            n for n in m.get("winTrend", {}).get("nodes", []) if n.get("stage") == "pregame"
        ]
        audits[mid] = {
            "asOf": league["syncedAt"],
            "policy": "sum_of_current_baseline_starter_projections",
            "note": "球员预计分来自锁定基线，不保证是开赛前冻结值；历史赛前团队总分仅供审计，不用于缩放新版阵容。",
            "historicalPregameTotals": [
                {"at": n["at"], "home": n.get("homeProjected"), "away": n.get("awayProjected")}
                for n in historical
            ],
            **projection_audit,
        }
    trends = NflWinProbEvaluator.build_week_wp_trends(
        prepared, rules, week_pbp, parsed_teams=parsed_teams
    )
    require(trends is not None, "No curve for selected matchups")
    assert trends is not None
    stamp = args.generated_at or datetime.now(UTC).isoformat()
    require(
        datetime.fromisoformat(stamp.replace("Z", "+00:00")).tzinfo is not None,
        "generatedAt must include timezone",
    )
    result: dict[str, Any] = {
        "schemaVersion": 1,
        "season": args.season,
        "week": args.week,
        "generatedAt": stamp,
        "sourceLeagueJsonSha256": fingerprints["league"],
        "tag": args.tag,
        "provenance": {
            "inputSha256": fingerprints,
            "engineSourceSha256": SOURCE_SHA256,
            "nflGameIds": pbp_game_ids,
            "pbpRows": len(pbp),
            "projectionPolicy": "current_baseline_starter_projection_sum",
            "playersMapping": "nflverse gsis_id -> in-memory players_season.player_id; original extractor SQL retained",
        },
        "matchups": [],
    }
    for model in prepared:
        mid = model["matchup_id"]
        ch = trends["matchups"].get(str(mid))
        if not ch:
            continue
        calibration_players = []
        for side, p in ch["exportStarters"]:
            uid = p["uid"]
            if not any(d["name"] == p["name"] and d["has_game"] for d in ch["diagnostics"]):
                continue
            calibration_players.append(
                {
                    "id": p["espn_id"],
                    "name": p["name"],
                    "side": side,
                    "pbpScore": ch["exportPbpTotals"][uid],
                    "officialScore": p["raw_actual"],
                    "residual": round(ch["exportResiduals"][uid], 8),
                }
            )
        points = [
            {
                "t": p["x"],
                "homeProb": round(1 - p["away_wp"], 4),
                "awayProb": p["away_wp"],
                "homeScore": p["home_score"],
                "awayScore": p["away_score"],
                "sigma": round(p["sigma"], 8),
            }
            for p in ch["points"]
        ]
        require(
            points and all(math.isfinite(v) for pt in points for v in pt.values()),
            "Nonfinite curve values",
        )
        require(
            all(points[i]["t"] <= points[i + 1]["t"] for i in range(len(points) - 1)),
            "Non-monotone x",
        )
        require(
            abs(points[-1]["homeScore"] - model["home_actual"]) < 1e-6
            and abs(points[-1]["awayScore"] - model["away_actual"]) < 1e-6,
            "Endpoint mismatch",
        )
        result["matchups"].append(
            {
                "id": mid,
                "homeTeamId": matchups[mid]["sides"]["home"]["teamId"],
                "awayTeamId": matchups[mid]["sides"]["away"]["teamId"],
                "projectionBaseline": audits[mid],
                "pbpCurve": {
                    "source": "nflverse-ffl-fit-v1",
                    "computedAt": stamp,
                    "points": points,
                    "sigmaTeam": 0.49,
                    "windows": format_curve_windows(ch.get("windows")),
                    "jumpEvents": ch.get("jump_events", []),
                    "calibration": {
                        "applied": True,
                        "finalHome": model["home_actual"],
                        "finalAway": model["away_actual"],
                        "note": "截至已发布完赛 NFL 场次的终点按 ESPN statSourceId=0 官方分校准；中间节点按源码比赛进度摊入残差，是近似回溯，不是官方逐档真值；Fantasy 整周尚未结束。",
                        "players": calibration_players,
                    },
                    "dstSeries": [],
                },
            }
        )
    for key, path in paths.items():
        require(sha256(path) == fingerprints[key], "Input changed during export: " + key)
    require(result["matchups"], "No selected matchup has usable PBP; output not written")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    written = json.loads(output.read_text(encoding="utf-8"))
    manifest = {
        "schemaVersion": 1,
        "season": written["season"],
        "week": written["week"],
        "snapshotFile": output.name,
        "snapshotSha256": sha256(output),
        "allowedIds": [m["id"] for m in written["matchups"]],
        "eventLabel": args.event_label,
    }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "output": str(output),
                "sourceLeagueJsonSha256": fingerprints["league"],
                "matchups": [
                    {
                        "id": m["id"],
                        "pointCount": len(m["pbpCurve"]["points"]),
                        "first5": m["pbpCurve"]["points"][:5],
                        "last5": m["pbpCurve"]["points"][-5:],
                    }
                    for m in result["matchups"]
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ["season", "week"]:
        parser.add_argument("--" + name, type=int, required=True)
    for name in [
        "tag",
        "league",
        "pbp",
        "espn-raw",
        "games",
        "players",
        "expected-league-sha256",
        "output",
    ]:
        parser.add_argument("--" + name, required=True)
    parser.add_argument(
        "--event-label", required=True, help="Published NFL games label, for example KC@LA"
    )
    parser.add_argument("--matchup-id", type=int, action="append", required=True)
    parser.add_argument(
        "--generated-at", help="Fixed timezone-aware ISO8601 for byte-for-byte reproduction"
    )
    args = parser.parse_args()
    try:
        export(args)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        print("Export failed: " + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
