"""多盟 JFFL 计分引擎与 pbp_export 拆分兼容性离线单元测试。"""

from __future__ import annotations

import contextlib
import io
import json
import math
import tempfile
import unittest
from pathlib import Path
from typing import Any

from src.league import build_cli
from src.league.bootstrap import init_league_from_payload
from src.league.manifest import build_leagues_manifest
from src.pbp import pbp_export
from src.scoring import (
    STAT_MAPPING,
    NflSettingsParser,
    StrictRules,
    build_scoring_document,
    compute_floor_ceiling,
    score_player_counts,
    write_league_scoring,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def _sample_espn_payload(*, ppr: float = 1.0, rb_rush_yd: float = 0.1, qb_rush_yd: float = 0.1):
    rush_item: dict[str, object] = {"statId": 24, "points": rb_rush_yd}
    if rb_rush_yd != qb_rush_yd:
        rush_item = {
            "statId": 24,
            "points": 0.0,
            "pointsOverrides": {"2": rb_rush_yd, "0": qb_rush_yd},
        }
    return {
        "id": 1669256142,
        "seasonId": 2026,
        "scoringPeriodId": 15,
        "settings": {
            "name": "巨蟒测试联盟",
            "scoringSettings": {
                "scoringItems": [
                    {"statId": 3, "points": 0.04},
                    {"statId": 4, "points": 4.0},
                    {"statId": 18, "points": 2.0, "isBonus": True},
                    {"statId": 20, "points": -2.0},
                    rush_item,
                    {"statId": 25, "points": 6.0},
                    {"statId": 42, "points": 0.1},
                    {"statId": 43, "points": 6.0},
                    {"statId": 53, "points": ppr},
                    {"statId": 57, "points": 0.0, "isBonus": True},
                    {"statId": 72, "points": -2.0},
                    {"statId": 80, "points": 3.0},
                    {"statId": 77, "points": 4.0},
                    {"statId": 198, "points": 5.0},
                    {"statId": 201, "points": 6.0},
                    {"statId": 86, "points": 1.0},
                    {"statId": 108, "points": 1.5},
                    {"statId": 107, "points": 0.75},
                    {"statId": 99, "points": 4.0, "pointsOverrides": {"16": 1.0}},
                    {"statId": 95, "points": 5.0, "pointsOverrides": {"16": 2.0}},
                    {"statId": 89, "points": 5.0},
                    {"statId": 128, "points": 5.0},
                ]
            },
            "rosterSettings": {
                "lineupSlotCounts": {
                    "0": 1,
                    "2": 2,
                    "4": 2,
                    "6": 1,
                    "23": 1,
                    "10": 1,
                    "11": 2,
                    "14": 2,
                    "15": 1,
                    "16": 1,
                    "17": 1,
                    "20": 6,
                    "21": 2,
                }
            },
        },
        "teams": [
            {"id": 1, "name": "Alpha", "abbrev": "ALP", "owners": ["u1"]},
            {"id": 2, "name": "Beta", "abbrev": "BET", "owners": ["u2"]},
        ],
        "schedule": [
            {
                "id": 1,
                "matchupPeriodId": 15,
                "winner": "UNDECIDED",
                "home": {"teamId": 1, "totalPoints": 0.0, "totalPointsLive": 0.0},
                "away": {"teamId": 2, "totalPoints": 0.0, "totalPointsLive": 0.0},
            }
        ],
        "members": [
            {"id": "u1", "displayName": "Owner1", "firstName": "O1"},
            {"id": "u2", "displayName": "Owner2", "firstName": "O2"},
        ],
    }


class TestScoringEngine(unittest.TestCase):
    def test_settings_parser_overrides_dst_brackets_and_bonus_skip(self) -> None:
        payload = _sample_espn_payload(ppr=0.5, rb_rush_yd=0.1, qb_rush_yd=0.05)
        parsed = NflSettingsParser.parse_scoring_settings(payload)
        rules = parsed["rules"]

        self.assertEqual(rules["Reception (PPR)"], 0.5)
        self.assertEqual(rules["Rush Yds (RB)"], 0.1)
        self.assertEqual(rules["Rush Yds (Other)"], 0.05)
        self.assertNotIn("Rush Yds", rules)
        self.assertEqual(rules["Pass 400+ Bonus"], 2.0)
        self.assertNotIn("Rec 200+ Bonus", rules)
        self.assertEqual(rules["D/ST Sacks"], 1.0)
        self.assertEqual(rules["D/ST Def INT"], 2.0)
        self.assertEqual(rules["D/ST 18-27 Pts Allowed"], 0.0)
        self.assertEqual(rules["D/ST 300-349 Yds Allowed"], 0.0)
        self.assertEqual(parsed["roster_summary"]["starters"], 15)
        self.assertEqual(parsed["roster_summary"]["bench"], 6)
        self.assertEqual(parsed["roster_summary"]["ir"], 2)

        # Fallback roster summary when lineupSlotCounts is empty
        no_slots_payload = {
            "settings": {"scoringSettings": {"scoringItems": [{"statId": 3, "points": 0.04}]}}
        }
        fallback = NflSettingsParser.parse_scoring_settings(no_slots_payload)
        self.assertEqual(fallback["roster_summary"]["starters"], 15)
        self.assertEqual(fallback["roster_summary"]["bench"], 6)
        self.assertEqual(fallback["roster_summary"]["ir"], 4)

    def test_strict_rules_fail_closed_and_split_rush_sentinel(self) -> None:
        strict = StrictRules({"Pass Yds": 0.04, "Rush Yds (RB)": 0.1, "Rush Yds (Other)": 0.05})
        self.assertEqual(strict.get("Pass Yds"), 0.04)
        self.assertTrue(math.isnan(strict.get("Rush Yds")))
        with self.assertRaises(ValueError):
            strict.get("Rec TD")

    def test_write_league_scoring_idempotency_dry_run_and_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            self.assertEqual(
                write_league_scoring(data_dir, {"settings": {}}, slug="elite")["status"],
                "SKIP_NO_SCORING",
            )
            payload = _sample_espn_payload(ppr=1.0)
            dry = write_league_scoring(data_dir, payload, slug="elite", season=2026, dry_run=True)
            self.assertEqual(dry["status"], "DRY_RUN")
            self.assertFalse((data_dir / "scoring.json").exists())

            built = write_league_scoring(data_dir, payload, slug="elite", season=2026)
            self.assertEqual(built["status"], "BUILT")
            self.assertTrue((data_dir / "scoring.json").is_file())

            doc = build_scoring_document(payload, slug="elite", season=2026)
            assert doc is not None
            saved = json.loads((data_dir / "scoring.json").read_text(encoding="utf-8"))
            self.assertEqual(saved, doc)
            self.assertIsInstance(doc["sourceStats"], list)
            self.assertTrue(doc["sourceStats"])
            self.assertEqual(set(doc["sourceStats"][0]), {"statId", "points", "pointsOverrides"})
            self.assertTrue(all(isinstance(x["statId"], str) for x in doc["sourceStats"]))
            self.assertNotIn("SWID", json.dumps(doc))
            self.assertNotIn("espn_s2", json.dumps(doc))

            again = write_league_scoring(data_dir, payload, slug="elite", season=2026)
            self.assertEqual(again["status"], "NO_CHANGE")

    def test_score_player_counts_multi_league_and_idp_kicking(self) -> None:
        full_ppr = NflSettingsParser.parse_scoring_settings(
            _sample_espn_payload(ppr=1.0, rb_rush_yd=0.1, qb_rush_yd=0.05)
        )["rules"]
        half_ppr = NflSettingsParser.parse_scoring_settings(
            _sample_espn_payload(ppr=0.5, rb_rush_yd=0.1, qb_rush_yd=0.05)
        )["rules"]

        wr_counts = {"receptions": 8, "rec_yards": 110, "rec_td": 1}
        self.assertEqual(score_player_counts(wr_counts, full_ppr, position="WR"), 25.0)
        self.assertEqual(score_player_counts(wr_counts, half_ppr, position="WR"), 21.0)

        qb_counts = {
            "pass_yards": 410,
            "pass_td": 3,
            "pass_int": 1,
            "rush_yards": 40,
        }
        # 410*0.04 (16.4) + 3*4 (12) + 2.0 bonus - 2.0 INT + 40*0.05 (2.0) = 30.4
        self.assertEqual(score_player_counts(qb_counts, full_ppr, position="QB"), 30.4)

        rb_counts = {"rush_yards": 40, "receptions": 2, "rec_yards": 20}
        # 40*0.1 + 2*1.0 + 20*0.1 = 8.0
        self.assertEqual(score_player_counts(rb_counts, full_ppr, position="RB"), 8.0)

        k_counts = {"pat_made": 3, "fg_0_39": 1, "fg_50_59": 1, "fg_60_plus": 1}
        # 3*1 + 3 + 5 + 6 = 17.0
        self.assertEqual(score_player_counts(k_counts, full_ppr, position="K"), 17.0)

        idp_rules = {**full_ppr, "Total Tackles": 0.5}
        idp_counts = {"solo_tackles": 4, "assisted_tackles": 2, "sacks": 1.5, "def_int": 1}
        # 4*1.5 + 2*0.75 + (4+2)*0.5 + 1.5*4 + 5 = 6 + 1.5 + 3 + 6 + 5 = 21.5
        self.assertEqual(score_player_counts(idp_counts, idp_rules, position="LB"), 21.5)

    def test_compute_floor_ceiling_quantiles(self) -> None:
        empty = compute_floor_ceiling([])
        self.assertEqual(empty, {"games": 0, "mean": None, "p25": None, "p50": None, "p90": None})

        single = compute_floor_ceiling([14.25])
        self.assertEqual(
            single, {"games": 1, "mean": 14.25, "p25": 14.25, "p50": 14.25, "p90": 14.25}
        )

        series = compute_floor_ceiling([10.0, 20.0, 30.0, 40.0, 50.0])
        self.assertEqual(series["games"], 5)
        self.assertEqual(series["mean"], 30.0)
        self.assertEqual(series["p25"], 20.0)
        self.assertEqual(series["p50"], 30.0)
        self.assertEqual(series["p90"], 46.0)

    def test_bootstrap_writes_scoring_json_and_manifest_exposes_capability(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_dir = root / "config" / "leagues"
            (root / "config" / "rules").mkdir(parents=True)
            cfg_dir.mkdir(parents=True)
            (root / "config" / "rules" / "common.json").write_text(
                json.dumps(
                    {
                        "schemaVersion": 1,
                        "defaultSeason": 2026,
                        "defaultWeek": 15,
                        "rosterSlots": ["QB", "RB", "WR", "TE", "K"],
                    }
                ),
                encoding="utf-8",
            )
            (cfg_dir / "custom.json").write_text(
                json.dumps(
                    {
                        "slug": "custom",
                        "name": "测试联盟",
                        "shortName": "测试",
                        "defaultLeagueId": 1669256142,
                        "expectedTeams": 2,
                        "divisions": 1,
                        "playoffTeams": 2,
                        "regularSeasonWeeks": 14,
                    }
                ),
                encoding="utf-8",
            )
            payload_path = root / "raw.json"
            payload_path.write_text(json.dumps(_sample_espn_payload(ppr=0.5)), encoding="utf-8")
            from src.common.config import resolve_league_context

            ctx = resolve_league_context(root, "custom")
            res = init_league_from_payload(root, ctx, payload_path, week=15)
            self.assertEqual(res["scoring"]["status"], "BUILT")
            self.assertTrue((ctx.data_dir / "scoring.json").is_file())

            manifest = build_leagues_manifest(root)
            entry = next(e for e in manifest["leagues"] if e["slug"] == "custom")
            self.assertEqual(entry["scoring"], "data/custom/scoring.json")
            self.assertTrue(entry["capabilities"]["scoring"])

    def test_build_no_change_refreshes_stale_scoring_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_dir = root / "config" / "leagues"
            (root / "config" / "rules").mkdir(parents=True)
            cfg_dir.mkdir(parents=True)
            (root / "config" / "rules" / "common.json").write_text(
                json.dumps(
                    {
                        "schemaVersion": 1,
                        "defaultSeason": 2026,
                        "defaultWeek": 15,
                        "rosterSlots": ["QB", "RB", "WR", "TE", "K"],
                    }
                ),
                encoding="utf-8",
            )
            (cfg_dir / "custom.json").write_text(
                json.dumps(
                    {
                        "slug": "custom",
                        "name": "测试联盟",
                        "shortName": "测试",
                        "defaultLeagueId": 1669256142,
                        "expectedTeams": 2,
                        "divisions": 1,
                        "playoffTeams": 2,
                        "regularSeasonWeeks": 14,
                    }
                ),
                encoding="utf-8",
            )
            payload = _sample_espn_payload(ppr=0.5)
            payload_path = root / "raw.json"
            payload_path.write_text(json.dumps(payload), encoding="utf-8")

            from src.common.config import resolve_league_context

            ctx = resolve_league_context(root, "custom")
            init_league_from_payload(root, ctx, payload_path, week=15)
            scoring_path = ctx.data_dir / "scoring.json"
            fresh = json.loads(scoring_path.read_text(encoding="utf-8"))
            self.assertIn("sourceStats", fresh)
            stale = {k: v for k, v in fresh.items() if k != "sourceStats"}
            scoring_path.write_text(
                json.dumps(stale, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            league_before = (ctx.data_dir / "league.json").read_text(encoding="utf-8")

            def run_build(*extra: str) -> dict[str, Any]:
                buf = io.StringIO()
                argv = [
                    "--root",
                    str(root),
                    "--payload",
                    str(payload_path),
                    "--league",
                    "custom",
                    "--week",
                    "15",
                    "--json-only",
                    *extra,
                ]
                with contextlib.redirect_stdout(buf):
                    rc = build_cli.main(argv)
                self.assertEqual(rc, 0)
                line = next(x for x in buf.getvalue().splitlines() if x.startswith("SYNC_RESULT "))
                return json.loads(line[len("SYNC_RESULT ") :])

            # dry-run：NO_CHANGE 不写盘，旧 scoring.json 保持原样
            dry = run_build("--dry-run")
            self.assertEqual(dry["status"], "NO_CHANGE")
            self.assertNotIn("sourceStats", json.loads(scoring_path.read_text(encoding="utf-8")))

            # 真实 NO_CHANGE：不改 league.json，但刷新 scoring.json 并补齐 sourceStats
            res = run_build()
            self.assertEqual(res["status"], "NO_CHANGE")
            self.assertEqual(res["scoring"]["status"], "BUILT")
            refreshed = json.loads(scoring_path.read_text(encoding="utf-8"))
            self.assertEqual(refreshed, fresh)
            self.assertEqual(
                (ctx.data_dir / "league.json").read_text(encoding="utf-8"), league_before
            )

            # 再次同步：已是新格式，幂等返回 NO_CHANGE
            again = run_build()
            self.assertEqual(again["status"], "NO_CHANGE")
            self.assertEqual(again["scoring"]["status"], "NO_CHANGE")

    def test_pbp_export_reexports_and_size_reduction(self) -> None:
        pbp_export_path = REPO_ROOT / "src" / "pbp" / "pbp_export.py"
        line_count = len(pbp_export_path.read_text(encoding="utf-8").splitlines())
        self.assertLess(line_count, 620)
        for name in (
            "STAT_MAPPING",
            "NflSettingsParser",
            "StrictRules",
            "NflPbpWinProbExtractor",
            "NflWinProbEvaluator",
            "format_curve_windows",
            "export",
            "require",
            "_fantasy_impact_role",
            "_build_td_jump_label",
            "_build_non_td_jump_label",
            "resolve_nfl_pro_team_id",
        ):
            self.assertTrue(hasattr(pbp_export, name), f"missing re-export: {name}")
        self.assertIn("24", STAT_MAPPING)


if __name__ == "__main__":
    unittest.main()
