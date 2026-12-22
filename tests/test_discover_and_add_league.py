import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src import cli
from src.common.config import REPO_ROOT
from src.espn import cli as espn_cli
from src.espn.discover import (
    infer_league_config,
    infer_roster_slots,
    parse_fan_leagues,
    validate_slug,
)
from src.league.add_league import add_league_config


def _sample_h2h_payload(
    *,
    league_id: int = 999888,
    name: str = "Salary Cap League",
    size: int = 14,
    scoring_type: str = "H2H_POINTS",
    enhancement: str = "",
    playoff_teams: int = 7,
    reseed: bool = False,
    slot_counts: dict[str, int] | None = None,
) -> dict:
    return {
        "id": league_id,
        "seasonId": 2026,
        "settings": {
            "name": name,
            "size": size,
            "scoringSettings": {
                "scoringType": scoring_type,
                "scoringEnhancementType": enhancement,
                "scoringItems": [{"statId": i} for i in range(15)],
            },
            "scheduleSettings": {
                "divisions": [{"id": 0, "name": "League Standings"}],
                "matchupPeriodCount": 14,
                "playoffTeamCount": playoff_teams,
                "playoffReseed": reseed,
            },
            "rosterSettings": {
                "lineupSlotCounts": slot_counts
                or {
                    "0": 1,
                    "2": 2,
                    "4": 2,
                    "6": 1,
                    "8": 1,
                    "9": 1,
                    "10": 1,
                    "12": 1,
                    "13": 1,
                    "16": 1,
                    "17": 1,
                    "20": 5,
                    "21": 2,
                    "23": 1,
                }
            },
        },
        "teams": [{"id": i + 1} for i in range(size)],
        "status": {"currentMatchupPeriod": 15},
    }


class TestDiscoverAndAddLeague(unittest.TestCase):
    def test_validate_slug_and_parse_fan_leagues(self) -> None:
        self.assertEqual(validate_slug(" SalaryCap "), "salarycap")
        self.assertEqual(validate_slug("jffl_2026-b"), "jffl_2026-b")
        with self.assertRaises(ValueError):
            validate_slug("-bad")
        with self.assertRaises(ValueError):
            validate_slug("bad/slug")

        fan_payload = {
            "preferences": [
                {
                    "metaData": {
                        "entry": {
                            "abbrev": "FFL",
                            "seasonId": 2026,
                            "groups": [
                                {"groupId": 101, "groupName": "A", "groupSize": 16},
                                {"groupId": 101, "groupName": "A", "groupSize": 16},
                            ],
                        }
                    }
                },
                {
                    "metaData": {
                        "entry": {
                            "abbrev": "FBA",
                            "seasonId": 2027,
                            "groups": [{"groupId": 202, "groupName": "NBA", "groupSize": 8}],
                        }
                    }
                },
            ]
        }
        ffl_only = parse_fan_leagues(fan_payload, game="ffl")
        self.assertEqual(len(ffl_only), 1)
        self.assertEqual(ffl_only[0]["leagueId"], 101)
        all_games = parse_fan_leagues(fan_payload, game="all")
        self.assertEqual(len(all_games), 2)

    def test_infer_roster_slots_and_league_config(self) -> None:
        slots = infer_roster_slots(
            {
                "0": 1,
                "2": 2,
                "4": 2,
                "6": 1,
                "8": 1,
                "9": 1,
                "10": 1,
                "12": 1,
                "13": 1,
                "16": 1,
                "17": 1,
                "20": 5,
                "21": 2,
                "23": 1,
            }
        )
        self.assertEqual(
            slots,
            ["QB", "RB", "RB", "WR", "WR", "TE", "FLEX", "DT", "DE", "LB", "CB", "S", "D/ST", "K"],
        )

        common_slots = [
            "QB",
            "RB",
            "RB",
            "WR",
            "WR",
            "TE",
            "FLEX",
            "LB",
            "DL",
            "DL",
            "DB",
            "DB",
            "DP",
            "D/ST",
            "K",
        ]
        cfg, warnings = infer_league_config(
            _sample_h2h_payload(),
            slug="salarycap",
            common_cfg={"rosterSlots": common_slots},
        )
        self.assertEqual(warnings, [])
        self.assertNotIn("paths", cfg)
        self.assertEqual(cfg["expectedTeams"], 14)
        self.assertEqual(cfg["rosterSlots"], slots)

        # When slots match common.json, omit rosterSlots from override
        elite_counts = {
            "0": 1,
            "2": 2,
            "4": 2,
            "6": 1,
            "10": 1,
            "11": 2,
            "14": 2,
            "15": 1,
            "16": 1,
            "17": 1,
            "23": 1,
        }
        cfg_same, _ = infer_league_config(
            _sample_h2h_payload(size=16, slot_counts=elite_counts),
            slug="clone",
            common_cfg={"rosterSlots": common_slots},
        )
        self.assertNotIn("rosterSlots", cfg_same)

        # Non-H2H guillotine league triggers compatibility warning
        _, guil_warnings = infer_league_config(
            _sample_h2h_payload(
                scoring_type="WEEKLY_ALL_PLAY_POINTS",
                enhancement="WEEKLY_ELIMINATION",
                playoff_teams=0,
            ),
            slug="guillotine",
        )
        self.assertEqual(len(guil_warnings), 1)
        self.assertIn("WEEKLY_ALL_PLAY_POINTS", guil_warnings[0])

    def test_add_league_config_guards_dry_run_and_bootstrap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_dir = root / "config"
            (cfg_dir / "rules").mkdir(parents=True)
            (cfg_dir / "leagues").mkdir(parents=True)
            (cfg_dir / "rules" / "common.json").write_text(
                '{"provider": "espn", "defaultSeason": 2026}', encoding="utf-8"
            )
            (cfg_dir / "league.json").write_text('{"defaultLeague": "elite"}', encoding="utf-8")
            (cfg_dir / "leagues" / "elite.json").write_text(
                '{"slug": "elite", "order": 0, "defaultLeagueId": 100}', encoding="utf-8"
            )

            with mock.patch.dict(os.environ, {"ESPN_SWID": "{TEST}", "ESPN_S2": "s2test"}):
                # 1) Refuses non-H2H unless --allow-unsupported
                rc_bad, res_bad = add_league_config(
                    root,
                    slug="guillotine",
                    league_id=555,
                    settings_fetcher=lambda *_a, **_kw: _sample_h2h_payload(
                        league_id=555,
                        scoring_type="WEEKLY_ALL_PLAY_POINTS",
                        playoff_teams=0,
                    ),
                )
                self.assertEqual(rc_bad, 2)
                self.assertEqual(res_bad["status"], "UNSUPPORTED_FORMAT")
                self.assertFalse((cfg_dir / "leagues" / "guillotine.json").exists())

                # 2) Dry run previews without writing
                rc_dry, res_dry = add_league_config(
                    root,
                    slug="newcap",
                    league_id=777,
                    dry_run=True,
                    settings_fetcher=lambda *_a, **_kw: _sample_h2h_payload(league_id=777),
                )
                self.assertEqual(rc_dry, 0)
                self.assertEqual(res_dry["status"], "DRY_RUN")
                self.assertFalse((cfg_dir / "leagues" / "newcap.json").exists())

                # 3) Write + invoke bootstrap runner
                called_cmds: list[list[str]] = []

                def fake_runner(cmd: list[str], _cwd: Path) -> tuple[int, str, str]:
                    called_cmds.append(cmd)
                    return 0, 'SYNC_RESULT {"status":"BOOTSTRAPPED","exitCode":0}\n', ""

                rc_ok, res_ok = add_league_config(
                    root,
                    slug="newcap",
                    league_id=777,
                    short_name="新工资帽",
                    run_bootstrap=True,
                    settings_fetcher=lambda *_a, **_kw: _sample_h2h_payload(league_id=777),
                    bootstrap_runner=fake_runner,
                )
                self.assertEqual(rc_ok, 0)
                self.assertEqual(res_ok["status"], "ADDED_AND_BOOTSTRAPPED")
                written = json.loads((cfg_dir / "leagues" / "newcap.json").read_text("utf-8"))
                self.assertEqual(written["order"], 10)
                self.assertEqual(written["shortName"], "新工资帽")
                self.assertNotIn("paths", written)
                self.assertEqual(len(called_cmds), 1)
                self.assertIn("bootstrap", called_cmds[0])
                self.assertIn("newcap", called_cmds[0])

                # 4) Duplicate leagueId guard
                rc_dup, res_dup = add_league_config(
                    root,
                    slug="another",
                    league_id=777,
                    settings_fetcher=lambda *_a, **_kw: _sample_h2h_payload(league_id=777),
                )
                self.assertEqual(rc_dup, 2)
                self.assertEqual(res_dup["status"], "DUPLICATE_LEAGUE_ID")

    def test_fetch_cold_start_auto_detects_live_week(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_dir = root / "config"
            (cfg_dir / "rules").mkdir(parents=True)
            (cfg_dir / "leagues").mkdir(parents=True)
            (cfg_dir / "rules" / "common.json").write_text(
                '{"provider": "espn", "defaultSeason": 2026, "defaultWeek": 13, "expectedScoringItemsMin": 2}',
                encoding="utf-8",
            )
            (cfg_dir / "league.json").write_text('{"defaultLeague": "elite"}', encoding="utf-8")
            (cfg_dir / "leagues" / "cap.json").write_text(
                '{"slug": "cap", "defaultLeagueId": 888, "expectedTeams": 2}',
                encoding="utf-8",
            )

            seen_week_args: list[int | None] = []
            payload = {
                "id": 888,
                "seasonId": 2026,
                "scoringPeriodId": 15,
                "status": {"currentMatchupPeriod": 15},
                "settings": {"scoringSettings": {"scoringItems": [{}, {}, {}]}},
                "teams": [{"id": 1}, {"id": 2}],
            }

            def fake_fetch(_season: int, week_arg: int | None, *_rest, **_kw):
                seen_week_args.append(week_arg)
                return json.dumps(payload).encode("utf-8")

            buf = io.StringIO()
            with (
                mock.patch.dict(os.environ, {"ESPN_SWID": "{TEST}", "ESPN_S2": "s2test"}),
                mock.patch.object(espn_cli, "fetch_league_payload", side_effect=fake_fetch),
                mock.patch.object(espn_cli, "fetch_scoreboard", return_value=(16, [])),
                mock.patch.object(espn_cli, "fetch_nfl_injuries", return_value={}),
                contextlib.redirect_stdout(buf),
            ):
                rc = espn_cli.main(
                    ["--root", str(root), "--league", "cap", "--force", "--json-only"]
                )

            self.assertEqual(rc, 0)
            self.assertEqual(seen_week_args, [None])
            line = [ln for ln in buf.getvalue().splitlines() if ln.startswith("SYNC_RESULT ")][-1]
            res = json.loads(line[len("SYNC_RESULT ") :])
            self.assertEqual(res["week"], 15)
            self.assertIn("2026w15", res["archivedTo"])

    def test_cli_check_self_test_all_leagues_passes(self) -> None:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli.main(["check", "--root", str(REPO_ROOT), "--self-test", "--all-leagues"])
        self.assertEqual(rc, 0)
        line = [ln for ln in buf.getvalue().splitlines() if ln.startswith("RELEASE_RESULT ")][-1]
        res = json.loads(line[len("RELEASE_RESULT ") :])
        self.assertEqual(res["status"], "SELF_TEST_PASS")
        self.assertEqual(res["mode"], "all-leagues")
        self.assertGreaterEqual(res["checked"], 3)

    def test_discover_redacts_url_encoded_swid_on_network_error(self) -> None:
        from src.espn.discover import run_discover

        buf = io.StringIO()
        with (
            mock.patch.dict(os.environ, {"ESPN_SWID": "{SECRET-GUID}", "ESPN_S2": "s2secret"}),
            contextlib.redirect_stdout(buf),
        ):
            rc = run_discover(
                mock.Mock(root=REPO_ROOT, game="ffl", no_details=True, json_only=True),
                fan_fetcher=lambda _swid, _s2: (_ for _ in ()).throw(
                    ConnectionError("https://fan.api.espn.com/apis/v2/fans/%7BSECRET-GUID%7D")
                ),
            )
        self.assertEqual(rc, 6)
        self.assertNotIn("SECRET-GUID", buf.getvalue())
        self.assertIn("[REDACTED]", buf.getvalue())
