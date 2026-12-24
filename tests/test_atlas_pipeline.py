import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from src import cli as root_cli
from src.atlas import build_atlas
from src.atlas.positions import (
    ATLAS_POSITIONS,
    extract_weekly_atomic_counts,
    normalize_atlas_position,
    resolve_atlas_raw_position,
)
from src.atlas.ratings import MetricSample, rate_metric_pool
from src.pbp import nflverse
from src.scoring.calculator import compute_floor_ceiling, score_player_counts


def _write_pq(path: Path, data: dict[str, list[object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.table(data), path)


def _seed_eight_position_fixture(root: Path, season: int = 2026) -> None:
    (root / "config" / "rules").mkdir(parents=True, exist_ok=True)
    (root / "config" / "leagues").mkdir(parents=True, exist_ok=True)
    (root / "config" / "rules" / "common.json").write_text(
        json.dumps({"schemaVersion": 1, "defaultSeason": season}),
        encoding="utf-8",
    )
    (root / "config" / "league.json").write_text(
        json.dumps({"schemaVersion": 1, "defaultLeague": "fixturea", "season": season}),
        encoding="utf-8",
    )
    (root / "config" / "leagues" / "fixturea.json").write_text(
        json.dumps({"slug": "fixturea", "name": "Elite", "shortName": "精英", "syncEnabled": True}),
        encoding="utf-8",
    )
    (root / "config" / "leagues" / "fixtureb.json").write_text(
        json.dumps(
            {"slug": "fixtureb", "name": "Rookie", "shortName": "新人", "syncEnabled": True}
        ),
        encoding="utf-8",
    )

    elite_dir = root / "preview-fusion" / "data"
    rookie_dir = elite_dir / "fixtureb"
    elite_dir.mkdir(parents=True, exist_ok=True)
    rookie_dir.mkdir(parents=True, exist_ok=True)
    (elite_dir / "scoring.json").write_text(
        json.dumps(
            {
                "slug": "fixturea",
                "rules": {
                    "Pass Yds": 0.04,
                    "Pass TD": 6.0,
                    "Pass INT": -2.0,
                    "Rush Yds (RB)": 0.1,
                    "Rush Yds (Other)": 0.1,
                    "Rush TD": 6.0,
                    "Reception (PPR)": 1.0,
                    "Rec Yds": 0.1,
                    "Rec TD": 6.0,
                    "Solo Tackles": 2.0,
                    "Assisted Tackles": 1.0,
                    "Sacks": 5.0,
                    "Passes Defended": 3.0,
                    "Def INT": 8.0,
                    "FG Made (0-39 yds)": 3.0,
                    "FG Made (50-59 yds)": 5.0,
                    "PAT Made": 1.0,
                },
            }
        ),
        encoding="utf-8",
    )
    (rookie_dir / "scoring.json").write_text(
        json.dumps(
            {
                "slug": "fixtureb",
                "rules": {
                    "Pass Yds": 0.04,
                    "Pass TD": 4.0,
                    "Pass INT": -2.0,
                    "Rush Yds": 0.1,
                    "Rush TD": 6.0,
                    "Reception (PPR)": 0.5,
                    "Rec Yds": 0.1,
                    "Rec TD": 6.0,
                    "Solo Tackles": 1.5,
                    "Assisted Tackles": 0.5,
                    "Sacks": 4.0,
                    "Passes Defended": 2.0,
                    "Def INT": 6.0,
                    "FG Made (0-39 yds)": 3.0,
                    "FG Made (50-59 yds)": 5.0,
                    "PAT Made": 1.0,
                },
            }
        ),
        encoding="utf-8",
    )

    players = [
        ("QB1", "Alpha QB", "QB", "QB", "KC", "101", "QbA00"),
        ("RB1", "Bravo RB", "RB", "RB", "KC", "102", "RbB00"),
        ("WR1", "Charlie WR", "WR", "WR", "KC", "103", "WrC00"),
        ("TE1", "Delta TE", "TE", "TE", "KC", "104", "TeD00"),
        ("DL1", "Echo DE", "DE", "DL", "KC", "105", "DlE00"),
        ("LB1", "Foxtrot ILB", "ILB", "LB", "KC", "106", "LbF00"),
        ("DB1", "Golf CB", "CB", "DB", "KC", "107", "DbG00"),
        ("K1", "Hotel K", "K", "SPEC", "KC", "108", "KkH00"),
    ]
    cache = root / nflverse.CACHE_DIR
    _write_pq(
        cache / nflverse.ASSET_NAME["players"].format(season=season),
        {
            "gsis_id": [p[0] for p in players],
            "display_name": [p[1] for p in players],
            "position": [p[2] for p in players],
            "position_group": [p[3] for p in players],
            "latest_team": [p[4] for p in players],
            "espn_id": [p[5] for p in players],
            "pfr_id": [p[6] for p in players],
            "headshot": [f"https://img/{p[0]}.png" for p in players],
            "jersey_number": [str(i + 1) for i in range(len(players))],
            "years_of_experience": [3] * len(players),
            "draft_year": [2022] * len(players),
            "draft_round": [1] * len(players),
            "draft_pick": [10] * len(players),
        },
    )
    _write_pq(
        cache / nflverse.ASSET_NAME["games"].format(season=season),
        {
            "game_id": [f"{season}_0{w}_KC_BUF" for w in range(1, 6)],
            "season": [season] * 5,
            "week": [1, 2, 3, 4, 5],
            "game_type": ["REG"] * 5,
            "home_team": ["BUF"] * 5,
            "away_team": ["KC"] * 5,
            "gameday": [f"{season}-09-0{w}" for w in range(1, 6)],
            "roof": ["outdoors"] * 5,
            "temp": [68] * 5,
            "wind": [5] * 5,
        },
    )

    stats_rows: dict[str, list[object]] = {
        "player_id": [],
        "player_display_name": [],
        "position": [],
        "position_group": [],
        "season": [],
        "week": [],
        "season_type": [],
        "team": [],
        "opponent_team": [],
        "attempts": [],
        "passing_yards": [],
        "passing_tds": [],
        "passing_interceptions": [],
        "sacks_suffered": [],
        "carries": [],
        "rushing_yards": [],
        "rushing_tds": [],
        "receptions": [],
        "targets": [],
        "receiving_yards": [],
        "receiving_tds": [],
        "fumbles_total": [],
        "fumbles_lost_total": [],
        "def_tackles_solo": [],
        "def_tackle_assists": [],
        "def_tackles_for_loss": [],
        "def_sacks": [],
        "def_qb_hits": [],
        "def_pass_defended": [],
        "def_interceptions": [],
        "def_fumbles_forced": [],
        "fumble_recovery_opp": [],
        "fg_made": [],
        "fg_att": [],
        "fg_missed": [],
        "fg_blocked": [],
        "fg_made_0_19": [],
        "fg_made_20_29": [],
        "fg_made_30_39": [],
        "fg_made_40_49": [],
        "fg_made_50_59": [],
        "fg_made_60_": [],
        "pat_made": [],
        "pat_att": [],
        "pat_missed": [],
        "pat_blocked": [],
        "target_share": [],
        "wopr": [],
    }
    snap_rows: dict[str, list[object]] = {
        "game_id": [],
        "pfr_player_id": [],
        "player": [],
        "position": [],
        "team": [],
        "season": [],
        "week": [],
        "game_type": [],
        "offense_snaps": [],
        "offense_pct": [],
        "defense_snaps": [],
        "defense_pct": [],
        "st_snaps": [],
        "st_pct": [],
    }
    pbp_rows: list[dict[str, object]] = []

    for w in range(1, 6):
        gid = f"{season}_0{w}_KC_BUF"
        for pid, name, pos, pgrp, team, _eid, pfr in players:
            stats_rows["player_id"].append(pid)
            stats_rows["player_display_name"].append(name)
            stats_rows["position"].append(pos)
            stats_rows["position_group"].append(pgrp)
            stats_rows["season"].append(season)
            stats_rows["week"].append(w)
            stats_rows["season_type"].append("REG")
            stats_rows["team"].append(team)
            stats_rows["opponent_team"].append("BUF")

            def _add(
                player_pos=pos,
                att=0,
                py=0,
                ptd=0,
                pint=0,
                car=0,
                ry=0,
                rtd=0,
                rec=0,
                tar=0,
                recy=0,
                rectd=0,
                solo=0,
                ast=0,
                tfl=0,
                sack=0.0,
                hit=0,
                pd=0,
                dint=0,
                fgm=0,
                fga=0,
                fg0=0,
                fg5=0,
                pat=0,
            ):
                stats_rows["attempts"].append(att)
                stats_rows["passing_yards"].append(py)
                stats_rows["passing_tds"].append(ptd)
                stats_rows["passing_interceptions"].append(pint)
                stats_rows["sacks_suffered"].append(0)
                stats_rows["carries"].append(car)
                stats_rows["rushing_yards"].append(ry)
                stats_rows["rushing_tds"].append(rtd)
                stats_rows["receptions"].append(rec)
                stats_rows["targets"].append(tar)
                stats_rows["receiving_yards"].append(recy)
                stats_rows["receiving_tds"].append(rectd)
                stats_rows["fumbles_total"].append(0)
                stats_rows["fumbles_lost_total"].append(0)
                stats_rows["def_tackles_solo"].append(solo)
                stats_rows["def_tackle_assists"].append(ast)
                stats_rows["def_tackles_for_loss"].append(tfl)
                stats_rows["def_sacks"].append(sack)
                stats_rows["def_qb_hits"].append(hit)
                stats_rows["def_pass_defended"].append(pd)
                stats_rows["def_interceptions"].append(dint)
                stats_rows["def_fumbles_forced"].append(0)
                stats_rows["fumble_recovery_opp"].append(0)
                stats_rows["fg_made"].append(fgm)
                stats_rows["fg_att"].append(fga)
                stats_rows["fg_missed"].append(0)
                stats_rows["fg_blocked"].append(0)
                stats_rows["fg_made_0_19"].append(0)
                stats_rows["fg_made_20_29"].append(fg0)
                stats_rows["fg_made_30_39"].append(0)
                stats_rows["fg_made_40_49"].append(0)
                stats_rows["fg_made_50_59"].append(fg5)
                stats_rows["fg_made_60_"].append(0)
                stats_rows["pat_made"].append(pat)
                stats_rows["pat_att"].append(pat)
                stats_rows["pat_missed"].append(0)
                stats_rows["pat_blocked"].append(0)
                stats_rows["target_share"].append(0.25 if player_pos in ("WR", "TE") else 0.0)
                stats_rows["wopr"].append(0.5 if player_pos in ("WR", "TE") else 0.0)

            if pos == "QB":
                _add(att=25, py=250, ptd=2)
            elif pos == "RB":
                _add(car=12, ry=60, rtd=1, rec=2, tar=3, recy=20)
            elif pos == "WR":
                _add(rec=5, tar=7, recy=75, rectd=1)
            elif pos == "TE":
                _add(rec=4, tar=5, recy=50)
            elif pos == "DE":
                _add(solo=3, ast=2, tfl=1, sack=1.0, hit=2)
            elif pos == "ILB":
                _add(solo=5, ast=4, tfl=1, pd=1)
            elif pos == "CB":
                _add(solo=4, ast=1, pd=2, dint=1 if w == 1 else 0)
            elif pos == "K":
                _add(fgm=2, fga=2, fg0=1, fg5=1, pat=3)

            snap_rows["game_id"].append(gid)
            snap_rows["pfr_player_id"].append(pfr)
            snap_rows["player"].append(name)
            snap_rows["position"].append(pos)
            snap_rows["team"].append(team)
            snap_rows["season"].append(season)
            snap_rows["week"].append(w)
            snap_rows["game_type"].append("REG")
            is_def = pos in ("DE", "ILB", "CB")
            snap_rows["offense_snaps"].append(0 if is_def else 55)
            snap_rows["offense_pct"].append(0.0 if is_def else 0.85)
            snap_rows["defense_snaps"].append(45 if is_def else 0)
            snap_rows["defense_pct"].append(0.8 if is_def else 0.0)
            snap_rows["st_snaps"].append(6 if pos == "K" else 0)
            snap_rows["st_pct"].append(0.25 if pos == "K" else 0.0)

        pbp_rows.extend(
            [
                {
                    "game_id": gid,
                    "season": season,
                    "week": w,
                    "season_type": "REG",
                    "play_id": 100 + w,
                    "play_type": "pass",
                    "posteam": "KC",
                    "pass_attempt": 1,
                    "complete_pass": 1,
                    "rush_attempt": 0,
                    "qb_dropback": 1,
                    "qb_scramble": 0,
                    "sack": 0,
                    "interception": 0,
                    "pass_touchdown": 1,
                    "rush_touchdown": 0,
                    "two_point_attempt": 0,
                    "passer_player_id": "QB1",
                    "receiver_player_id": "WR1",
                    "receiver_player_name": "Charlie WR",
                    "rusher_player_id": None,
                    "kicker_player_id": None,
                    "air_yards": 15.0,
                    "passing_yards": 25.0,
                    "receiving_yards": 25.0,
                    "rushing_yards": None,
                    "yards_after_catch": 10.0,
                    "xyac_mean_yardage": 6.0,
                    "epa": 1.2,
                    "cpoe": 5.0,
                    "pass_location": "left",
                    "run_location": None,
                    "run_gap": None,
                    "yardline_100": 18,
                    "down": 2,
                    "ydstogo": 8,
                    "field_goal_result": None,
                    "extra_point_result": None,
                    "kick_distance": None,
                    "solo_tackle_1_player_id": "LB1",
                    "solo_tackle_2_player_id": None,
                    "assist_tackle_1_player_id": "DB1",
                    "assist_tackle_2_player_id": None,
                    "tackle_for_loss_1_player_id": None,
                    "sack_player_id": None,
                    "half_sack_1_player_id": None,
                    "half_sack_2_player_id": None,
                    "qb_hit_1_player_id": "DL1",
                    "qb_hit_2_player_id": None,
                    "pass_defense_1_player_id": None,
                    "interception_player_id": None,
                    "forced_fumble_player_1_player_id": None,
                    "fumble_recovery_1_player_id": None,
                },
                {
                    "game_id": gid,
                    "season": season,
                    "week": w,
                    "season_type": "REG",
                    "play_id": 200 + w,
                    "play_type": "run",
                    "posteam": "KC",
                    "pass_attempt": 0,
                    "complete_pass": 0,
                    "rush_attempt": 1,
                    "qb_dropback": 0,
                    "qb_scramble": 0,
                    "sack": 0,
                    "interception": 0,
                    "pass_touchdown": 0,
                    "rush_touchdown": 0,
                    "two_point_attempt": 0,
                    "passer_player_id": None,
                    "receiver_player_id": None,
                    "receiver_player_name": None,
                    "rusher_player_id": "RB1",
                    "kicker_player_id": None,
                    "air_yards": None,
                    "passing_yards": None,
                    "receiving_yards": None,
                    "rushing_yards": 12.0,
                    "yards_after_catch": None,
                    "xyac_mean_yardage": None,
                    "epa": 0.4,
                    "cpoe": None,
                    "pass_location": None,
                    "run_location": "right",
                    "run_gap": "tackle",
                    "yardline_100": 4,
                    "down": 1,
                    "ydstogo": 4,
                    "field_goal_result": None,
                    "extra_point_result": None,
                    "kick_distance": None,
                    "solo_tackle_1_player_id": "DL1",
                    "solo_tackle_2_player_id": None,
                    "assist_tackle_1_player_id": None,
                    "assist_tackle_2_player_id": None,
                    "tackle_for_loss_1_player_id": None,
                    "sack_player_id": None,
                    "half_sack_1_player_id": None,
                    "half_sack_2_player_id": None,
                    "qb_hit_1_player_id": None,
                    "qb_hit_2_player_id": None,
                    "pass_defense_1_player_id": None,
                    "interception_player_id": None,
                    "forced_fumble_player_1_player_id": None,
                    "fumble_recovery_1_player_id": None,
                },
                {
                    "game_id": gid,
                    "season": season,
                    "week": w,
                    "season_type": "REG",
                    "play_id": 300 + w,
                    "play_type": "field_goal",
                    "posteam": "KC",
                    "pass_attempt": 0,
                    "complete_pass": 0,
                    "rush_attempt": 0,
                    "qb_dropback": 0,
                    "qb_scramble": 0,
                    "sack": 0,
                    "interception": 0,
                    "pass_touchdown": 0,
                    "rush_touchdown": 0,
                    "two_point_attempt": 0,
                    "passer_player_id": None,
                    "receiver_player_id": None,
                    "receiver_player_name": None,
                    "rusher_player_id": None,
                    "kicker_player_id": "K1",
                    "air_yards": None,
                    "passing_yards": None,
                    "receiving_yards": None,
                    "rushing_yards": None,
                    "yards_after_catch": None,
                    "xyac_mean_yardage": None,
                    "epa": 0.9,
                    "cpoe": None,
                    "pass_location": None,
                    "run_location": None,
                    "run_gap": None,
                    "yardline_100": 35,
                    "down": 4,
                    "ydstogo": 5,
                    "field_goal_result": "made",
                    "extra_point_result": None,
                    "kick_distance": 53,
                    "solo_tackle_1_player_id": None,
                    "solo_tackle_2_player_id": None,
                    "assist_tackle_1_player_id": None,
                    "assist_tackle_2_player_id": None,
                    "tackle_for_loss_1_player_id": None,
                    "sack_player_id": None,
                    "half_sack_1_player_id": None,
                    "half_sack_2_player_id": None,
                    "qb_hit_1_player_id": None,
                    "qb_hit_2_player_id": None,
                    "pass_defense_1_player_id": None,
                    "interception_player_id": None,
                    "forced_fumble_player_1_player_id": None,
                    "fumble_recovery_1_player_id": None,
                },
            ]
        )

    _write_pq(cache / nflverse.ASSET_NAME["player_stats"].format(season=season), stats_rows)
    _write_pq(cache / nflverse.ASSET_NAME["snap_counts"].format(season=season), snap_rows)
    _write_pq(
        cache / nflverse.ASSET_NAME["pbp"].format(season=season),
        {k: [r[k] for r in pbp_rows] for k in pbp_rows[0]},
    )
    _write_pq(
        cache / nflverse.ASSET_NAME["ftn_charting"].format(season=season),
        {
            "nflverse_game_id": [f"{season}_01_KC_BUF"],
            "nflverse_play_id": [101],
            "season": [season],
            "week": [1],
            "is_play_action": [True],
            "is_screen_pass": [False],
            "is_rpo": [False],
            "is_motion": [True],
            "is_drop": [False],
            "is_catchable_ball": [True],
            "is_contested_ball": [True],
            "n_blitzers": [5],
            "n_pass_rushers": [5],
            "n_defense_box": [7],
            "is_qb_out_of_pocket": [False],
            "is_throw_away": [False],
        },
    )


class TestAtlasPipeline(unittest.TestCase):
    def test_position_normalization_and_assisted_tackle_mapping(self) -> None:
        self.assertEqual(normalize_atlas_position("de"), "DL")
        self.assertEqual(normalize_atlas_position("OLB"), "LB")
        self.assertEqual(normalize_atlas_position("SAF"), "DB")
        self.assertIsNone(normalize_atlas_position("FB"))
        self.assertIsNone(normalize_atlas_position("OT"))

        # NGS / depth chart priority matching _reference behavior
        for raw_lb in ("LB", "OLB", "MLB"):
            self.assertEqual(
                normalize_atlas_position(raw_lb, "LB", ngs_position="EDGE"),
                "DL",
            )
            self.assertEqual(
                resolve_atlas_raw_position(raw_lb, "DL", ngs_position="EDGE"),
                "EDGE",
            )
        self.assertEqual(
            normalize_atlas_position("LB", "LB", ngs_position="INTERIOR_LINE"),
            "DL",
        )
        self.assertEqual(
            resolve_atlas_raw_position("LB", "DL", ngs_position="INTERIOR_LINE"),
            "DT",
        )
        self.assertEqual(
            normalize_atlas_position("LB", "LB", depth_chart_position="LEO"),
            "DL",
        )
        self.assertEqual(
            normalize_atlas_position("DE", "DL", ngs_position="EDGE"),
            "DL",
        )
        self.assertEqual(
            resolve_atlas_raw_position("DE", "DL", ngs_position="EDGE"),
            "DE",
        )
        self.assertEqual(
            normalize_atlas_position("OLB", "LB", ngs_position="MLB"),
            "LB",
        )
        self.assertEqual(
            normalize_atlas_position("SAF", "DB", ngs_position="OLB"),
            "DB",
        )

        counts = extract_weekly_atomic_counts(
            {
                "def_tackles_solo": 5,
                "def_tackles_with_assist": 1,
                "def_tackle_assists": 4,
                "fg_made_20_29": 1,
                "fg_made_30_39": 2,
                "fg_made_50_59": 1,
                "fg_made_60_": 1,
            }
        )
        self.assertEqual(counts["solo_tackles"], 5)
        self.assertEqual(counts["assisted_tackles"], 4)
        self.assertEqual(counts["fg_0_39"], 3)
        self.assertEqual(counts["fg_50_59"], 1)
        self.assertEqual(counts["fg_60_plus"], 1)

    def test_rating_engine_tiers_inversion_ties_and_s_plus_gate(self) -> None:
        small_pool = [MetricSample(f"p{i}", float(i), 10) for i in range(1, 21)]
        rated_small, bench_small = rate_metric_pool(small_pool, min_sample=5, s_plus_min_pool=50)
        self.assertEqual(bench_small["qualifiedCount"], 20)
        self.assertEqual(rated_small["p20"]["tier"], "S")
        self.assertTrue(rated_small["p20"]["isBest"])
        self.assertEqual(rated_small["p20"]["rank"], 1)
        self.assertEqual(rated_small["p1"]["tier"], "E")

        large_pool = [MetricSample(f"p{i}", float(i), 10) for i in range(1, 102)] + [
            MetricSample("low_sample", 999.0, 2)
        ]
        rated_large, _ = rate_metric_pool(large_pool, min_sample=5, s_plus_min_pool=50)
        self.assertEqual(rated_large["p101"]["tier"], "S+")
        self.assertGreater(rated_large["p101"]["overBoundary"], 0.0)
        self.assertEqual(rated_large["low_sample"]["tier"], "N/A")

        inv_pool = [
            MetricSample("best_low", 0.01, 20),
            MetricSample("mid", 0.05, 20),
            MetricSample("worst_high", 0.12, 20),
        ]
        rated_inv, _ = rate_metric_pool(
            inv_pool, min_sample=10, lower_is_better=True, s_plus_min_pool=50
        )
        self.assertEqual(rated_inv["best_low"]["rank"], 1)
        self.assertEqual(rated_inv["best_low"]["tier"], "S")
        self.assertEqual(rated_inv["worst_high"]["tier"], "E")

    def test_build_atlas_eight_positions_and_scoring_parity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _seed_eight_position_fixture(root, season=2026)

            summary = build_atlas(root, 2026, offline=True)
            self.assertEqual(summary["totalPlayers"], 8)
            for pos in ATLAS_POSITIONS:
                self.assertEqual(summary["positionCounts"][pos], 1)

            out_dir = Path(summary["outDir"])
            index_doc = json.loads((out_dir / "atlas-index.json").read_text(encoding="utf-8"))
            self.assertEqual(len(index_doc["roster"]), 8)
            self.assertIn("fixturea", index_doc["scoringByLeague"])
            self.assertIn("fixtureb", index_doc["scoringByLeague"])
            self.assertIn("participation_coverage_and_routes", index_doc["degradedFeatures"])

            # Verify weekly atomic counts match scoring calculator for both leagues
            elite_rules = index_doc["scoringByLeague"]["fixturea"]["rules"]
            rookie_rules = index_doc["scoringByLeague"]["fixtureb"]["rules"]

            qb_shard = json.loads((out_dir / "players-qb.json").read_text(encoding="utf-8"))
            qb = qb_shard["players"][0]
            self.assertEqual(qb["scoresByLeague"]["fixturea"]["total"], 110.0)
            self.assertEqual(qb["scoresByLeague"]["fixtureb"]["total"], 90.0)
            for w in qb["weekly"]:
                self.assertEqual(score_player_counts(w["counts"], elite_rules, position="QB"), 22.0)
                self.assertEqual(
                    score_player_counts(w["counts"], rookie_rules, position="QB"), 18.0
                )
            fc_qb = compute_floor_ceiling(
                [score_player_counts(w["counts"], elite_rules, position="QB") for w in qb["weekly"]]
            )
            self.assertEqual(qb["scoresByLeague"]["fixturea"]["p25"], fc_qb["p25"])
            self.assertEqual(qb["scoresByLeague"]["fixturea"]["p90"], fc_qb["p90"])
            self.assertEqual(
                qb["ratings"]["fantasy_p25"]["tier"], "N/A"
            )  # 5 games < 8-game threshold

            wr_shard = json.loads((out_dir / "players-wr.json").read_text(encoding="utf-8"))
            wr = wr_shard["players"][0]
            # Elite PPR=1.0 vs Rookie PPR=0.5 over 5 weeks (5 rec/wk difference -> 2.5 pts/wk = 12.5 total)
            self.assertEqual(
                round(
                    wr["scoresByLeague"]["fixturea"]["total"]
                    - wr["scoresByLeague"]["fixtureb"]["total"],
                    2,
                ),
                12.5,
            )

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = root_cli.main(
                    [
                        "atlas",
                        "build",
                        "--root",
                        str(root),
                        "--season",
                        "2026",
                        "--offline",
                        "--json-only",
                    ]
                )
            self.assertEqual(rc, 0)
            cli_summary = json.loads(buf.getvalue().strip())
            self.assertEqual(cli_summary["totalPlayers"], 8)
            self.assertEqual(cli_summary["status"], "NO_CHANGE")
            self.assertFalse(cli_summary["changed"])

    def test_build_atlas_incremental_skip_force_and_rule_change(self) -> None:
        from src.atlas.cli import _resolve_default_season

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _seed_eight_position_fixture(root, season=2026)

            # _resolve_default_season supports defaultSeason when season is absent
            cfg_only = Path(tmp) / "cfg_only"
            (cfg_only / "config").mkdir(parents=True)
            (cfg_only / "config" / "league.json").write_text(
                json.dumps(
                    {"schemaVersion": 1, "defaultLeague": "fixturea", "defaultSeason": 2027}
                ),
                encoding="utf-8",
            )
            self.assertEqual(_resolve_default_season(cfg_only), 2027)

            # 1) First build writes shards and inputsSha256
            res1 = build_atlas(root, 2026, offline=True)
            self.assertEqual(res1["status"], "BUILT")
            self.assertTrue(res1["changed"])
            self.assertTrue(res1["inputsSha256"])

            index_path = Path(res1["outDir"]) / "atlas-index.json"
            index_bytes_1 = index_path.read_bytes()
            index_doc_1 = json.loads(index_bytes_1.decode("utf-8"))
            self.assertEqual(index_doc_1["inputsSha256"], res1["inputsSha256"])
            mtime_1 = index_path.stat().st_mtime_ns

            # 2) Repeat build with identical inputs skips DuckDB & file rewrite
            res2 = build_atlas(root, 2026, offline=True)
            self.assertEqual(res2["status"], "NO_CHANGE")
            self.assertFalse(res2["changed"])
            self.assertEqual(res2["inputsSha256"], res1["inputsSha256"])
            self.assertEqual(index_path.stat().st_mtime_ns, mtime_1)
            self.assertEqual(index_path.read_bytes(), index_bytes_1)

            # 3) force=True forces full rebuild
            res3 = build_atlas(root, 2026, offline=True, force=True)
            self.assertEqual(res3["status"], "BUILT")
            self.assertTrue(res3["changed"])
            self.assertEqual(res3["inputsSha256"], res1["inputsSha256"])

            # 3b) Fast fingerprint shortcut skips inspect_season completely when not forced
            from unittest import mock

            with mock.patch(
                "src.atlas.builder.inspect_season",
                side_effect=AssertionError("should not scan parquets"),
            ):
                res_fast = build_atlas(root, 2026, offline=True)
            self.assertEqual(res_fast["status"], "NO_CHANGE")
            self.assertFalse(res_fast["changed"])
            self.assertEqual(res_fast["inputsSha256"], res1["inputsSha256"])

            # 3c) force=True bypasses fast shortcut and invokes inspect_season
            with mock.patch(
                "src.atlas.builder.inspect_season",
                side_effect=RuntimeError("inspect-called"),
            ) as mock_inspect:
                with self.assertRaisesRegex(RuntimeError, "inspect-called"):
                    build_atlas(root, 2026, offline=True, force=True)
            mock_inspect.assert_called_once()

            # 3d) Absent optional table status normalizes identically across offline/online
            from src.atlas.builder import compute_atlas_inputs_sha256, load_league_scoring_map

            smap = load_league_scoring_map(root)
            sha_local = compute_atlas_inputs_sha256(
                2026,
                {
                    "pbp": {"status": "ok", "sha256": "abc", "bytes": 10},
                    "pbp_participation": {"status": "missing_local", "sha256": "", "bytes": 0},
                },
                smap,
                "fixturea",
            )
            sha_upstream = compute_atlas_inputs_sha256(
                2026,
                {
                    "pbp": {"status": "ok", "sha256": "abc", "bytes": 10},
                    "pbp_participation": {"status": "missing_upstream", "sha256": "", "bytes": 0},
                },
                smap,
                "fixturea",
            )
            self.assertEqual(sha_local, sha_upstream)

            # 4) Updating a league's scoring rule invalidates fingerprint and rebuilds
            rookie_scoring = root / "preview-fusion" / "data" / "fixtureb" / "scoring.json"
            rookie_doc = json.loads(rookie_scoring.read_text(encoding="utf-8"))
            rookie_doc["rules"]["Reception (PPR)"] = 1.0
            rookie_scoring.write_text(json.dumps(rookie_doc), encoding="utf-8")

            res4 = build_atlas(root, 2026, offline=True)
            self.assertEqual(res4["status"], "BUILT")
            self.assertTrue(res4["changed"])
            self.assertNotEqual(res4["inputsSha256"], res1["inputsSha256"])

    def test_build_atlas_reclassifies_ngs_edge_lb_to_dl(self) -> None:
        season = 2026
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _seed_eight_position_fixture(root, season=season)

            cache = root / nflverse.CACHE_DIR
            players_path = cache / nflverse.ASSET_NAME["players"].format(season=season)
            stats_path = cache / nflverse.ASSET_NAME["player_stats"].format(season=season)
            snap_path = cache / nflverse.ASSET_NAME["snap_counts"].format(season=season)

            ptbl = pq.read_table(players_path).to_pydict()
            ngs_map = {
                "DL1": "EDGE",
                "LB1": "MLB",
                "DB1": "CB",
            }
            ptbl["ngs_position"] = [ngs_map.get(gid) for gid in ptbl["gsis_id"]]
            # Add an EDGE rusher listed as LB in stats_player_week, and an off-ball OLB listed as MLB in NGS
            extra_players = [
                ("EDGE_LB", "Edge Rusher", "LB", "LB", "KC", "109", "EdL00", "EDGE"),
                ("OFFBALL_OLB", "Offball OLB", "OLB", "LB", "KC", "110", "ObL00", "MLB"),
            ]
            for gid, name, pos, pgrp, team, eid, pfr, ngs in extra_players:
                ptbl["gsis_id"].append(gid)
                ptbl["display_name"].append(name)
                ptbl["position"].append(pos)
                ptbl["position_group"].append(pgrp)
                ptbl["latest_team"].append(team)
                ptbl["espn_id"].append(eid)
                ptbl["pfr_id"].append(pfr)
                ptbl["headshot"].append(f"https://img/{gid}.png")
                ptbl["jersey_number"].append("99")
                ptbl["years_of_experience"].append(4)
                ptbl["draft_year"].append(2021)
                ptbl["draft_round"].append(1)
                ptbl["draft_pick"].append(15)
                ptbl["ngs_position"].append(ngs)
            _write_pq(players_path, ptbl)

            stbl = pq.read_table(stats_path).to_pydict()
            base_idx = next(i for i, pid in enumerate(stbl["player_id"]) if pid == "LB1")
            for w in range(1, 6):
                for gid, name, pos, pgrp, team, _eid, _pfr, _ngs in extra_players:
                    for col, vals in stbl.items():
                        if col == "player_id":
                            vals.append(gid)
                        elif col == "player_display_name":
                            vals.append(name)
                        elif col == "position":
                            vals.append(pos)
                        elif col == "position_group":
                            vals.append(pgrp)
                        elif col == "week":
                            vals.append(w)
                        elif col == "team":
                            vals.append(team)
                        else:
                            vals.append(stbl[col][base_idx])
            _write_pq(stats_path, stbl)

            sntbl = pq.read_table(snap_path).to_pydict()
            snap_idx = next(i for i, pfr in enumerate(sntbl["pfr_player_id"]) if pfr == "LbF00")
            for w in range(1, 6):
                for _gid, name, pos, _pgrp, team, _eid, pfr, _ngs in extra_players:
                    for col, vals in sntbl.items():
                        if col == "pfr_player_id":
                            vals.append(pfr)
                        elif col == "player":
                            vals.append(name)
                        elif col == "position":
                            vals.append(pos)
                        elif col == "team":
                            vals.append(team)
                        elif col == "week":
                            vals.append(w)
                        elif col == "game_id":
                            vals.append(f"{season}_0{w}_KC_BUF")
                        else:
                            vals.append(sntbl[col][snap_idx])
            _write_pq(snap_path, sntbl)

            summary = build_atlas(root, season, offline=True)
            self.assertEqual(summary["positionCounts"]["DL"], 2)
            self.assertEqual(summary["positionCounts"]["LB"], 2)

            out_dir = Path(summary["outDir"])
            dl_players = {
                p["id"]: p
                for p in json.loads((out_dir / "players-dl.json").read_text(encoding="utf-8"))[
                    "players"
                ]
            }
            lb_players = {
                p["id"]: p
                for p in json.loads((out_dir / "players-lb.json").read_text(encoding="utf-8"))[
                    "players"
                ]
            }
            self.assertIn("EDGE_LB", dl_players)
            self.assertNotIn("EDGE_LB", lb_players)
            self.assertEqual(dl_players["EDGE_LB"]["position"], "DL")
            self.assertEqual(dl_players["EDGE_LB"]["rawPosition"], "EDGE")

            self.assertIn("OFFBALL_OLB", lb_players)
            self.assertNotIn("OFFBALL_OLB", dl_players)
            self.assertEqual(lb_players["OFFBALL_OLB"]["position"], "LB")
            self.assertEqual(lb_players["OFFBALL_OLB"]["rawPosition"], "OLB")


if __name__ == "__main__":
    unittest.main()
