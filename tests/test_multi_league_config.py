import argparse
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src import sync
from src.common.config import (
    REPO_ROOT,
    deep_merge,
    list_configured_leagues,
    load_league_config,
    resolve_league_context,
)
from src.espn.credentials import read_cookies
from src.league.builder import apply_league_format
from src.league.friend_report import sync_friend_report
from src.models import odds as om


class TestMultiLeagueConfigAndPaths(unittest.TestCase):
    def test_deep_merge_and_two_layer_inheritance(self) -> None:
        base = {
            "provider": "espn",
            "scoring": {"reconTolerance": 0.05, "projEpsilon": 0.05},
            "rosterSlots": ["QB", "RB"],
        }
        override = {
            "slug": "custom",
            "scoring": {"reconTolerance": 0.1},
            "rosterSlots": ["QB", "OP"],
        }
        merged = deep_merge(base, override)
        self.assertEqual(merged["provider"], "espn")
        self.assertEqual(merged["scoring"], {"reconTolerance": 0.1, "projEpsilon": 0.05})
        self.assertEqual(merged["rosterSlots"], ["QB", "OP"])
        # Must not mutate inputs
        self.assertEqual(base["scoring"]["reconTolerance"], 0.05)

        elite_cfg = load_league_config(REPO_ROOT)
        self.assertEqual(elite_cfg["slug"], "elite")
        self.assertEqual(elite_cfg["provider"], "espn")
        self.assertEqual(elite_cfg["defaultLeagueId"], 1669256142)
        self.assertEqual(elite_cfg["divisions"], 4)
        self.assertIn("elite", list_configured_leagues(REPO_ROOT))

    def test_unknown_league_raises_value_error_fast(self) -> None:
        with self.assertRaises(ValueError):
            load_league_config(REPO_ROOT, league="nonexistent-league")
        with self.assertRaises(ValueError):
            resolve_league_context(REPO_ROOT, league="nonexistent-league")

    def test_legacy_single_config_fallback_and_isolated_context(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_dir = root / "config"
            cfg_dir.mkdir(parents=True)
            (cfg_dir / "league.json").write_text(
                json.dumps({"defaultLeagueId": 999, "defaultWeek": 7}),
                encoding="utf-8",
            )
            legacy = load_league_config(root)
            self.assertEqual(legacy["defaultLeagueId"], 999)
            self.assertEqual(legacy["defaultWeek"], 7)

            # Two-layer workspace with custom rookie league
            (cfg_dir / "rules").mkdir()
            (cfg_dir / "leagues").mkdir()
            (cfg_dir / "rules" / "common.json").write_text(
                json.dumps({"provider": "espn", "defaultSeason": 2026, "keepArchives": 12}),
                encoding="utf-8",
            )
            (cfg_dir / "leagues" / "elite.json").write_text(
                json.dumps({"slug": "elite", "defaultLeagueId": 1669256142}),
                encoding="utf-8",
            )
            (cfg_dir / "leagues" / "rookie.json").write_text(
                json.dumps({"slug": "rookie", "defaultLeagueId": 474092901, "divisions": 1}),
                encoding="utf-8",
            )
            (cfg_dir / "league.json").write_text(
                json.dumps({"defaultLeague": "elite", "leagues": ["elite", "rookie"]}),
                encoding="utf-8",
            )
            shared_bye = root / "preview-fusion" / "data" / "bye-weeks.json"
            shared_bye.parent.mkdir(parents=True)
            shared_bye.write_text('{"weeks": {"14": ["SF"]}}\n', encoding="utf-8")

            elite_ctx = resolve_league_context(root, "elite")
            rookie_ctx = resolve_league_context(root, "rookie")

            self.assertEqual(elite_ctx.data_dir, root.resolve() / "preview-fusion" / "data")
            self.assertEqual(
                rookie_ctx.data_dir, root.resolve() / "preview-fusion" / "data" / "rookie"
            )
            self.assertEqual(rookie_ctx.raw_dir, root.resolve() / "espn_raw" / "rookie")
            # Shared PBP cache & fallback bye-weeks
            self.assertEqual(elite_ctx.pbp_cache_dir, rookie_ctx.pbp_cache_dir)
            self.assertEqual(rookie_ctx.bye_weeks_file, shared_bye.resolve())
            self.assertEqual(rookie_ctx.config["keepArchives"], 12)


class TestParameterizedModelsAndHelpers(unittest.TestCase):
    def test_odds_supports_single_division_and_variable_team_counts(self) -> None:
        teams = []
        for idx in range(12):
            tid = idx + 1
            teams.append(
                {
                    "id": tid,
                    "abbrev": f"R{tid}",
                    "divisionId": 0,
                    "rank": tid,
                    "wins": 12 - idx,
                    "losses": idx,
                    "ties": 0,
                    "pointsFor": 1500.0 - idx * 10,
                    "divisionRecord": {"wins": 12 - idx, "losses": idx, "ties": 0},
                }
            )
        league = {"week": 14, "syncedAt": "2026-12-11T00:00:00+00:00", "teams": teams}
        payload = {
            "schedule": [
                {
                    "id": 3001,
                    "matchupPeriodId": 14,
                    "winner": "UNDECIDED",
                    "playoffTierType": "NONE",
                    "away": {"teamId": 8},
                    "home": {"teamId": 9},
                }
            ]
        }
        summary = om.recompute(league, payload, divisions=1, playoff_teams=6)
        self.assertEqual(summary["status"], "BUILT")
        self.assertEqual(summary["order"], list(range(1, 13)))
        clinched = [t["id"] for t in league["teams"] if t["qualification"]["playoffClinched"]]
        self.assertEqual(clinched, [1, 2, 3, 4, 5, 6])
        self.assertEqual(league["oddsModel"]["divisionCount"], 1)
        self.assertEqual(league["oddsModel"]["playoffTeams"], 6)

    def test_friend_report_includes_flex_starter_slot_23_and_respects_data_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            custom_data = root / "preview-fusion" / "data" / "rookie"
            custom_data.mkdir(parents=True)
            report_path = custom_data / "friend-report.json"
            report_path.write_text(
                json.dumps(
                    {
                        "season": 2026,
                        "week": 14,
                        "markdown": "# Title\n\n## 3. old\nold\n\n## 4. duels\n",
                    }
                ),
                encoding="utf-8",
            )
            payload = {
                "teams": [
                    {
                        "id": 1,
                        "abbrev": "T1",
                        "roster": {
                            "entries": [
                                {
                                    "lineupSlotId": 23,  # FLEX
                                    "playerPoolEntry": {
                                        "player": {
                                            "fullName": "Flex Hero",
                                            "defaultPositionId": 3,
                                            "stats": [
                                                {
                                                    "scoringPeriodId": 14,
                                                    "statSourceId": 0,
                                                    "appliedTotal": 28.5,
                                                },
                                                {
                                                    "scoringPeriodId": 14,
                                                    "statSourceId": 1,
                                                    "appliedTotal": 12.0,
                                                },
                                            ],
                                        }
                                    },
                                },
                                {
                                    "lineupSlotId": 20,  # Bench must still be excluded
                                    "playerPoolEntry": {
                                        "player": {
                                            "fullName": "Bench Guy",
                                            "defaultPositionId": 2,
                                            "stats": [
                                                {
                                                    "scoringPeriodId": 14,
                                                    "statSourceId": 0,
                                                    "appliedTotal": 40.0,
                                                },
                                                {
                                                    "scoringPeriodId": 14,
                                                    "statSourceId": 1,
                                                    "appliedTotal": 5.0,
                                                },
                                            ],
                                        }
                                    },
                                },
                            ]
                        },
                    }
                ]
            }
            league = {
                "season": 2026,
                "week": 14,
                "syncedAt": "2026-12-11T00:00:00Z",
                "teams": [{"id": 1, "abbrev": "T1", "logo": "logo.png"}],
            }
            res = sync_friend_report(
                payload,
                league,
                root / "espn_2026w14_abc_20261211T000000Z.json",
                root,
                data_dir=custom_data,
                config={"friendReport": {"boomCount": 5, "bustCount": 6}},
            )
            self.assertEqual(res["status"], "BUILT")
            self.assertEqual(res["boom"], ["Flex Hero"])
            self.assertNotIn("Bench Guy", report_path.read_text(encoding="utf-8"))

    def test_apply_league_format_for_single_division_and_credentials_prefix(self) -> None:
        league = {
            "teams": [{"id": 1, "divisionId": 2, "wins": 8, "losses": 5, "ties": 0}],
            "divisions": [{"id": 0, "name": "A"}, {"id": 1, "name": "B"}],
            "playoffs": {"teamCount": 7, "regularSeasonWeeks": 14},
        }
        apply_league_format(
            league,
            {
                "divisions": 1,
                "regularSeasonWeeks": 15,
                "playoffTeams": 7,
                "hasSeparatePlayoffPeriods": False,
            },
        )
        self.assertEqual(len(league["divisions"]), 1)
        self.assertEqual(league["teams"][0]["divisionId"], 0)
        self.assertFalse(league["playoffs"]["hasSeparatePlayoffPeriods"])
        self.assertEqual(league["playoffs"]["regularSeasonWeeks"], 15)
        self.assertEqual(len(league["playoffs"]["matchupPeriods"]), 15)

        with mock.patch.dict(
            os.environ,
            {
                "ESPN_SWID": "{SHARED}",
                "ESPN_S2": "shared_s2",
                "ROOKIE_ESPN_SWID": "%7BROOKIE%7D",
            },
            clear=False,
        ):
            swid, s2 = read_cookies("ROOKIE_")
            self.assertEqual(swid, "{ROOKIE}")
            self.assertEqual(s2, "shared_s2")

    def test_sync_forwards_league_flag_and_rejects_unknown_league(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_dir = root / "config"
            (cfg_dir / "rules").mkdir(parents=True)
            (cfg_dir / "leagues").mkdir(parents=True)
            (cfg_dir / "rules" / "common.json").write_text('{"provider": "espn"}', encoding="utf-8")
            (cfg_dir / "leagues" / "rookie.json").write_text(
                '{"slug": "rookie", "defaultLeagueId": 474092901}', encoding="utf-8"
            )
            (cfg_dir / "league.json").write_text(
                '{"defaultLeague": "rookie", "leagues": ["rookie"]}', encoding="utf-8"
            )
            raw_dir = root / "espn_raw" / "rookie"
            raw_dir.mkdir(parents=True)
            (raw_dir / "espn_2026w14_abc.json").write_text("{}", encoding="utf-8")

            seen_cmds: list[list[str]] = []

            def _runner(cmd, _cwd):
                seen_cmds.append(cmd)
                if "src.cli" in cmd:
                    sub = cmd[cmd.index("src.cli") + 1]
                    if sub == "fetch":
                        return 0, 'SYNC_RESULT {"status": "FETCHED", "checkpoint": "E"}\n', ""
                    return 0, 'SYNC_RESULT {"status": "NO_CHANGE"}\n', ""
                return 0, "NO_CHANGE\n", ""

            args = argparse.Namespace(
                root=str(root),
                league="rookie",
                season=2026,
                week=14,
                league_id=None,
                checkpoint=None,
                force=False,
                allow_delayed=False,
                dry_run=False,
                skip_fetch=False,
                skip_pbp=False,
                skip_long=True,
                pack=False,
                deploy=False,
                deploy_always=False,
                project=None,
                env=None,
                area=None,
                summary_json=None,
                write_status=False,
                json_only=True,
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = sync.run_sync(args, runner=_runner)
            self.assertEqual(rc, 0)
            self.assertEqual(len(seen_cmds), 3)
            for cmd in seen_cmds:
                self.assertIn("--league", cmd)
                self.assertEqual(cmd[cmd.index("--league") + 1], "rookie")

            args.league = "missing-league"
            buf_err = io.StringIO()
            with contextlib.redirect_stdout(buf_err):
                bad_rc = sync.run_sync(args, runner=_runner)
            self.assertEqual(bad_rc, 2)
            self.assertIn("INVALID_CONFIG", buf_err.getvalue())

    def test_pbp_export_accepts_non_16_team_slot_map(self) -> None:
        from src.pbp import pbp_export as pe

        self.assertEqual(pe.LINEUP_SLOT_MAP.get(7), "OP")
        source = Path(pe.__file__).read_text(encoding="utf-8")
        self.assertNotIn("len(league['teams']) == 16", source)

    def test_manifest_generation_idempotent_and_sync_passes_league_to_long(self) -> None:
        from src.league.manifest import build_leagues_manifest, write_leagues_manifest

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_dir = root / "config"
            (cfg_dir / "rules").mkdir(parents=True)
            (cfg_dir / "leagues").mkdir(parents=True)
            (cfg_dir / "rules" / "common.json").write_text('{"provider": "espn"}', encoding="utf-8")
            (cfg_dir / "leagues" / "elite.json").write_text(
                '{"slug": "elite", "name": "Elite", "shortName": "精英", "defaultLeagueId": 1}',
                encoding="utf-8",
            )
            (cfg_dir / "leagues" / "rookie.json").write_text(
                '{"slug": "rookie", "name": "Rookie", "shortName": "新人", "defaultLeagueId": 2}',
                encoding="utf-8",
            )
            (cfg_dir / "league.json").write_text(
                '{"defaultLeague": "elite", "leagues": ["elite", "rookie"]}', encoding="utf-8"
            )
            for slug, rel_dir in (
                ("elite", "preview-fusion/data"),
                ("rookie", "preview-fusion/data/rookie"),
            ):
                d = root / rel_dir
                d.mkdir(parents=True)
                (d / "league.json").write_text(
                    json.dumps(
                        {"leagueId": 1 if slug == "elite" else 2, "season": 2026, "week": 14}
                    ),
                    encoding="utf-8",
                )

            m = build_leagues_manifest(root)
            self.assertEqual([item["slug"] for item in m["leagues"]], ["elite", "rookie"])
            self.assertEqual(m["leagues"][1]["dataDir"], "data/rookie")
            self.assertEqual(m["leagues"][1]["longReport"], "data/rookie/周报长图.png")
            manifest_str = json.dumps(m)
            self.assertNotIn("ESPN_SWID", manifest_str)
            self.assertNotIn("ESPN_S2", manifest_str)

            res1 = write_leagues_manifest(root)
            res2 = write_leagues_manifest(root)
            self.assertEqual(res1["status"], "BUILT")
            self.assertEqual(res2["status"], "NO_CHANGE")

            # Verify sync passes --league=rookie to build-long.cjs
            raw_dir = root / "espn_raw" / "rookie"
            raw_dir.mkdir(parents=True)
            (raw_dir / "espn_2026w14_abc.json").write_text("{}", encoding="utf-8")
            seen_cmds: list[list[str]] = []

            def _runner(cmd, _cwd):
                seen_cmds.append(cmd)
                if "src.cli" in cmd:
                    sub = cmd[cmd.index("src.cli") + 1]
                    if sub == "fetch":
                        return 0, 'SYNC_RESULT {"status": "FETCHED", "checkpoint": "E"}\n', ""
                    return 0, 'SYNC_RESULT {"status": "NO_CHANGE"}\n', ""
                return 0, "NO_CHANGE\n", ""

            args = argparse.Namespace(
                root=str(root),
                league="rookie",
                season=2026,
                week=14,
                league_id=None,
                checkpoint=None,
                force=False,
                allow_delayed=False,
                dry_run=False,
                skip_fetch=False,
                skip_pbp=True,
                skip_long=False,
                pack=False,
                deploy=False,
                deploy_always=False,
                project=None,
                env=None,
                area=None,
                summary_json=None,
                write_status=False,
                json_only=True,
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = sync.run_sync(args, runner=_runner)
            self.assertEqual(rc, 0)
            long_cmds = [c for c in seen_cmds if any("build-long.cjs" in part for part in c)]
            self.assertEqual(len(long_cmds), 1)
            self.assertIn("--league=rookie", long_cmds[0])

    def test_repo_rookie_config_isolated_context_and_enabled_only_filter(self) -> None:
        from src.league.manifest import build_leagues_manifest

        all_slugs = list_configured_leagues(REPO_ROOT)
        enabled_slugs = list_configured_leagues(REPO_ROOT, enabled_only=True)
        self.assertEqual(all_slugs, ["elite", "rookie", "salarycap"])
        self.assertEqual(enabled_slugs, ["elite", "rookie", "salarycap"])

        rookie_cfg = load_league_config(REPO_ROOT, league="rookie")
        self.assertEqual(rookie_cfg["defaultLeagueId"], 474092901)
        self.assertEqual(rookie_cfg["divisions"], 1)
        self.assertEqual(rookie_cfg["regularSeasonWeeks"], 15)
        self.assertEqual(rookie_cfg["playoffTeams"], 7)
        self.assertTrue(rookie_cfg["hasSeparatePlayoffPeriods"])
        self.assertTrue(rookie_cfg["reseed"])
        self.assertIsNone(rookie_cfg["relegation"])
        self.assertTrue(rookie_cfg["syncEnabled"])

        salarycap_cfg = load_league_config(REPO_ROOT, league="salarycap")
        self.assertEqual(salarycap_cfg["defaultLeagueId"], 1677762573)
        self.assertEqual(salarycap_cfg["expectedTeams"], 14)
        self.assertEqual(salarycap_cfg["divisions"], 1)
        self.assertEqual(salarycap_cfg["regularSeasonWeeks"], 14)
        self.assertEqual(salarycap_cfg["playoffTeams"], 7)
        self.assertTrue(salarycap_cfg["hasSeparatePlayoffPeriods"])
        self.assertFalse(salarycap_cfg["reseed"])
        self.assertFalse(salarycap_cfg["lockPostseasonSeeds"])
        self.assertIsNone(salarycap_cfg["relegation"])
        self.assertTrue(salarycap_cfg["syncEnabled"])
        self.assertEqual(len(salarycap_cfg["rosterSlots"]), 14)
        for slot in ("DT", "DE", "LB", "CB", "S"):
            self.assertIn(slot, salarycap_cfg["rosterSlots"])

        # apply_league_format expands matchupPeriods to W16-W18 when hasSeparatePlayoffPeriods=True
        sample_lg = {
            "teams": [{"id": 1, "divisionId": 0, "wins": 8, "losses": 6, "ties": 0}],
            "playoffs": {
                "teamCount": 7,
                "regularSeasonWeeks": 15,
                "hasSeparatePlayoffPeriods": False,
                "reseed": False,
                "matchupPeriods": {str(i): [i] for i in range(1, 16)},
            },
        }
        apply_league_format(sample_lg, rookie_cfg)
        self.assertTrue(sample_lg["playoffs"]["hasSeparatePlayoffPeriods"])
        self.assertTrue(sample_lg["playoffs"]["reseed"])
        self.assertEqual(sample_lg["playoffs"]["matchupPeriods"]["18"], [18])

        elite_ctx = resolve_league_context(REPO_ROOT, "elite")
        rookie_ctx = resolve_league_context(REPO_ROOT, "rookie")
        salarycap_ctx = resolve_league_context(REPO_ROOT, "salarycap")
        self.assertEqual(rookie_ctx.data_dir, REPO_ROOT / "preview-fusion" / "data" / "rookie")
        self.assertEqual(rookie_ctx.raw_dir, REPO_ROOT / "espn_raw" / "rookie")
        self.assertEqual(rookie_ctx.pbp_cache_dir, elite_ctx.pbp_cache_dir)
        self.assertEqual(rookie_ctx.bye_weeks_file, elite_ctx.data_dir / "bye-weeks.json")
        self.assertEqual(
            salarycap_ctx.data_dir, REPO_ROOT / "preview-fusion" / "data" / "salarycap"
        )
        self.assertEqual(salarycap_ctx.raw_dir, REPO_ROOT / "espn_raw" / "salarycap")
        self.assertEqual(salarycap_ctx.pbp_cache_dir, elite_ctx.pbp_cache_dir)

        manifest = build_leagues_manifest(REPO_ROOT)
        self.assertEqual(
            [item["slug"] for item in manifest["leagues"]], ["elite", "rookie", "salarycap"]
        )
        rookie_entry = manifest["leagues"][1]
        self.assertEqual(rookie_entry["leagueId"], 474092901)
        self.assertEqual(rookie_entry["dataDir"], "data/rookie")
        self.assertEqual(rookie_entry["rules"]["divisions"], 1)
        self.assertEqual(rookie_entry["rules"]["regularSeasonWeeks"], 15)
        salarycap_entry = manifest["leagues"][2]
        self.assertEqual(salarycap_entry["leagueId"], 1677762573)
        self.assertEqual(salarycap_entry["dataDir"], "data/salarycap")
        self.assertEqual(salarycap_entry["rules"]["divisions"], 1)
        self.assertEqual(salarycap_entry["rules"]["regularSeasonWeeks"], 14)
        self.assertFalse(salarycap_entry["rules"]["reseed"])

        # Verify enabled_only=True still filters out leagues marked syncEnabled: false
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_dir = root / "config"
            (cfg_dir / "rules").mkdir(parents=True)
            (cfg_dir / "leagues").mkdir(parents=True)
            (cfg_dir / "rules" / "common.json").write_text('{"provider": "espn"}', encoding="utf-8")
            (cfg_dir / "league.json").write_text(
                '{"defaultLeague": "elite", "leagues": ["elite", "draft"]}', encoding="utf-8"
            )
            (cfg_dir / "leagues" / "elite.json").write_text(
                '{"slug": "elite", "syncEnabled": true}', encoding="utf-8"
            )
            (cfg_dir / "leagues" / "draft.json").write_text(
                '{"slug": "draft", "syncEnabled": false}', encoding="utf-8"
            )
            self.assertEqual(list_configured_leagues(root), ["elite", "draft"])
            self.assertEqual(list_configured_leagues(root, enabled_only=True), ["elite"])

    def test_unlocked_postseason_seeds_and_native_consolation_tiers(self) -> None:
        from src.league.builder import build_playoffs, build_teams

        rookie_cfg = load_league_config(REPO_ROOT, league="rookie")
        self.assertFalse(rookie_cfg["lockPostseasonSeeds"])

        baseline = {
            "playoffs": {"regularSeasonWeeks": 15, "teamCount": 7},
            "teams": [
                {"id": 1, "rank": 1, "roster": []},
                {"id": 2, "rank": 2, "roster": []},
            ],
        }
        payload = {
            "status": {"currentMatchupPeriod": 16},
            "teams": [
                {"id": 1, "playoffSeed": 4},
                {"id": 2, "playoffSeed": 1},
            ],
            "schedule": [
                {
                    "id": 901,
                    "matchupPeriodId": 16,
                    "winner": "UNDECIDED",
                    "playoffTierType": "WINNERS_CONSOLATION_LADDER",
                    "away": {"teamId": 1, "totalPoints": 0.0},
                    "home": {"teamId": 2, "totalPoints": 0.0},
                },
                {
                    "id": 902,
                    "matchupPeriodId": 16,
                    "winner": "HOME",
                    "playoffTierType": "LOSERS_BRACKET",
                    "away": {"teamId": 3, "totalPoints": 90.0},
                    "home": {"teamId": 4, "totalPoints": 110.0},
                },
            ],
        }

        locked = build_teams(payload, baseline, 16, cross_week=True, lock_postseason_seeds=True)
        self.assertEqual([t["rank"] for t in locked], [1, 2])

        unlocked = build_teams(payload, baseline, 16, cross_week=True, lock_postseason_seeds=False)
        self.assertEqual([t["rank"] for t in unlocked], [4, 1])

        po = build_playoffs(payload, baseline)
        self.assertEqual(len(po["consolationMatchups"]), 2)
        self.assertEqual(
            [m["playoffTierType"] for m in po["consolationMatchups"]],
            ["WINNERS_CONSOLATION_LADDER", "LOSERS_BRACKET"],
        )


if __name__ == "__main__":
    unittest.main()
