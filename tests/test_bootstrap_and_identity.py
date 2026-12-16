import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src import cli
from src.league.bootstrap import build_initial_league
from src.league.identity import (
    apply_team_identity,
    rebuild_matchups_authoritative,
    rebuild_rosters_authoritative,
)
from src.league.report_full import PREGAME_SECTION_3, rebuild_report_file, rebuild_report_markdown


def _sample_espn_payload(*, with_actual_stats: bool = False) -> dict:
    members = [
        {
            "id": f"owner-{i}",
            "firstName": "Mgr",
            "lastName": f"User{i}",
            "displayName": f"nick{i}",
        }
        for i in range(1, 17)
    ]
    teams = []
    for i in range(1, 17):
        stats_qb = [
            {"scoringPeriodId": 14, "statSourceId": 1, "statSplitTypeId": 1, "appliedTotal": 20.0}
        ]
        if with_actual_stats:
            stats_qb.append(
                {
                    "scoringPeriodId": 14,
                    "statSourceId": 0,
                    "statSplitTypeId": 1,
                    "appliedTotal": 25.0 + i,
                }
            )
        teams.append(
            {
                "id": i,
                "name": f"RookieTeam {i}",
                "abbrev": f"RK{i}",
                "logo": f"https://example.com/logos/{i}.png",
                "owners": [f"owner-{i}"],
                "divisionId": 0,
                "playoffSeed": i,
                "record": {
                    "overall": {
                        "wins": 14 - (i % 10),
                        "losses": i % 10,
                        "ties": 0,
                        "percentage": (14 - (i % 10)) / 14.0,
                        "pointsFor": 2000.0 - i * 15,
                        "pointsAgainst": 1800.0 + i * 5,
                        "streakType": "WIN",
                        "streakLength": 2,
                    },
                    "division": {"wins": 14 - (i % 10), "losses": i % 10, "ties": 0},
                },
                "roster": {
                    "entries": [
                        {
                            "lineupSlotId": 0,
                            "playerPoolEntry": {
                                "player": {
                                    "id": 1000 + i,
                                    "fullName": f"QB Player {i}",
                                    "defaultPositionId": 1,
                                    "proTeamId": 2,
                                    "injuryStatus": "NORMAL",
                                    "stats": stats_qb,
                                }
                            },
                        },
                        {
                            "lineupSlotId": 20,
                            "playerPoolEntry": {
                                "player": {
                                    "id": 2000 + i,
                                    "fullName": f"Bench Player {i}",
                                    "defaultPositionId": 2,
                                    "proTeamId": 3,
                                    "injuryStatus": "NORMAL",
                                    "stats": [],
                                }
                            },
                        },
                    ]
                },
            }
        )

    schedule = []
    for m_idx in range(8):
        away_id = m_idx * 2 + 1
        home_id = m_idx * 2 + 2
        schedule.append(
            {
                "id": 500 + m_idx + 1,
                "matchupPeriodId": 14,
                "winner": "UNDECIDED",
                "playoffTierType": "NONE",
                "away": {
                    "teamId": away_id,
                    "pointsByScoringPeriod": {"14": 16.1 + m_idx} if with_actual_stats else {},
                    "totalProjectedPoints": 110.0 + m_idx,
                    "winProbability": 0.45,
                },
                "home": {
                    "teamId": home_id,
                    "pointsByScoringPeriod": {"14": 24.2 + m_idx} if with_actual_stats else {},
                    "totalProjectedPoints": 115.0 + m_idx,
                    "winProbability": 0.55,
                },
            }
        )

    return {
        "id": 474092901,
        "seasonId": 2026,
        "scoringPeriodId": 14,
        "status": {"currentMatchupPeriod": 14, "standingsUpdateDate": 1796890453549},
        "settings": {
            "name": "巨蟒Fantasy新人盟",
            "scoringSettings": {
                "scoringItems": [{"statId": k + 1, "points": 1} for k in range(12)]
            },
            "scheduleSettings": {
                "divisions": [{"id": 0, "name": "League Standings"}],
                "matchupPeriodCount": 15,
                "playoffTeamCount": 7,
                "playoffMatchupPeriodLength": 1,
                "playoffReseed": False,
            },
        },
        "members": members,
        "teams": teams,
        "schedule": schedule,
    }


class TestBootstrapAndAuthoritativeBuilders(unittest.TestCase):
    def test_identity_roster_matchup_skip_when_disabled_and_apply_when_enabled(self) -> None:
        payload = _sample_espn_payload(with_actual_stats=True)
        league = {
            "teams": [
                {
                    "id": 1,
                    "name": "新盟·占位",
                    "abbrev": "N1",
                    "logo": "assets/teams/1.svg",
                    "managers": [{"name": "old", "nickname": "old"}],
                    "roster": [
                        {"id": 999999, "name": "Stale Elite Player", "slotId": 20, "group": "bench"}
                    ],
                },
                {
                    "id": 2,
                    "name": "新盟·占位2",
                    "abbrev": "N2",
                    "logo": "assets/teams/2.jpg",
                    "managers": [],
                    "roster": [],
                },
            ],
            "matchups": [
                {
                    "id": 501,
                    "winner": "UNDECIDED",
                    "status": "progress",
                    "sides": {
                        "home": {"teamId": 99, "points": 999.0, "projected": 10.0},
                        "away": {"teamId": 98, "points": 888.0, "projected": 10.0},
                    },
                }
            ],
        }

        # Disabled -> strict SKIP / no mutation
        self.assertEqual(apply_team_identity(league, payload, {})["status"], "SKIP")
        self.assertFalse(rebuild_rosters_authoritative(league, payload, 14, {})["enabled"])
        m_skip = rebuild_matchups_authoritative(league["matchups"], payload, 14, {})
        self.assertFalse(m_skip["enabled"])
        self.assertEqual(league["teams"][0]["name"], "新盟·占位")
        self.assertEqual(league["teams"][0]["roster"][0]["id"], 999999)

        # Enabled -> authoritative replacement
        cfg = {
            "syncTeamIdentity": True,
            "syncRosterFromPayload": True,
            "syncMatchupTeams": True,
        }
        id_res = apply_team_identity(league, payload, cfg)
        self.assertEqual(id_res["status"], "APPLIED")
        self.assertEqual(league["teams"][0]["name"], "RookieTeam 1")
        self.assertEqual(league["teams"][0]["logo"], "https://example.com/logos/1.png")

        r_res = rebuild_rosters_authoritative(league, payload, 14, cfg)
        self.assertTrue(r_res["enabled"])
        self.assertEqual(r_res["playersRemoved"], 1)
        roster_ids = [p["id"] for p in league["teams"][0]["roster"]]
        self.assertEqual(roster_ids, [1001, 2001])

        m_res = rebuild_matchups_authoritative(league["matchups"], payload, 14, cfg)
        self.assertTrue(m_res["enabled"])
        self.assertEqual(m_res["rebuilt"], 1)
        rebuilt_m = m_res["matchups"][0]
        self.assertEqual(rebuilt_m["sides"]["away"]["teamId"], 1)
        self.assertEqual(rebuilt_m["sides"]["away"]["points"], 16.1)
        self.assertEqual(rebuilt_m["sides"]["home"]["teamId"], 2)
        self.assertEqual(rebuilt_m["sides"]["home"]["points"], 24.2)

    def test_report_full_preserves_section_3_and_respects_skip(self) -> None:
        payload = _sample_espn_payload(with_actual_stats=False)
        league = build_initial_league(
            payload,
            {
                "slug": "rookie",
                "divisions": 1,
                "playoffTeams": 7,
                "regularSeasonWeeks": 15,
                "hasSeparatePlayoffPeriods": False,
            },
        )
        old_md = (
            "# Old\n\n## 1. Old Standings\n\n## 2. Old Matrix\n\n"
            "## 3. 💥 本周首发红黑榜：超水平发挥 (Boom) vs 数据大缩水 (Bust)\nCUSTOM_BOOM_ROW\n\n"
            "## 4. Old Duels\n"
        )
        rebuilt = rebuild_report_markdown(old_md, league, {"slug": "rookie"})
        self.assertIn("CUSTOM_BOOM_ROW", rebuilt)
        self.assertIn("RookieTeam 1", rebuilt)
        self.assertIn("巨蟒Fantasy新人盟", rebuilt)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(rebuild_report_file(root, league, {})["status"], "SKIP")

    def test_cli_init_cold_start_pregame_vs_postgame_and_overwrite_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_dir = root / "config"
            (cfg_dir / "rules").mkdir(parents=True)
            (cfg_dir / "leagues").mkdir(parents=True)
            (cfg_dir / "rules" / "common.json").write_text('{"provider": "espn"}', encoding="utf-8")
            (cfg_dir / "leagues" / "rookie.json").write_text(
                json.dumps(
                    {
                        "slug": "rookie",
                        "name": "巨蟒Fantasy新人盟",
                        "defaultLeagueId": 474092901,
                        "expectedTeams": 16,
                        "divisions": 1,
                        "playoffTeams": 7,
                        "regularSeasonWeeks": 15,
                        "hasSeparatePlayoffPeriods": False,
                    }
                ),
                encoding="utf-8",
            )
            (cfg_dir / "league.json").write_text(
                '{"defaultLeague": "elite", "leagues": ["elite", "rookie"]}', encoding="utf-8"
            )

            pre_payload = root / "espn_2026w14_pre_20261211T000000Z.json"
            pre_payload.write_text(
                json.dumps(_sample_espn_payload(with_actual_stats=False)),
                encoding="utf-8",
            )

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.main(
                    [
                        "init",
                        "--root",
                        str(root),
                        "--league",
                        "rookie",
                        "--payload",
                        str(pre_payload),
                        "--json-only",
                    ]
                )
            self.assertEqual(rc, 0)
            out_dir = root / "preview-fusion" / "data" / "rookie"
            league_data = json.loads((out_dir / "league.json").read_text(encoding="utf-8"))
            self.assertEqual(league_data["leagueId"], 474092901)
            self.assertEqual(len(league_data["teams"]), 16)
            self.assertEqual(len(league_data["divisions"]), 1)
            self.assertFalse(league_data["playoffs"]["hasSeparatePlayoffPeriods"])
            self.assertEqual(league_data["oddsModel"]["status"], "ready")
            self.assertIn("rules", league_data)
            self.assertEqual(league_data["rules"]["divisions"], 1)
            self.assertEqual(league_data["rules"]["regularSeasonWeeks"], 15)
            league_txt = (out_dir / "league.json").read_text(encoding="utf-8")
            self.assertNotIn("ESPN_SWID", league_txt)
            self.assertNotIn("ESPN_S2", league_txt)
            self.assertNotIn("assets/teams/", league_txt)
            self.assertNotIn("新盟·", league_txt)

            # Pregame report must keep placeholder Section 3 (SKIP)
            report_data = json.loads((out_dir / "friend-report.json").read_text(encoding="utf-8"))
            self.assertIn(PREGAME_SECTION_3, report_data["markdown"])

            # Overwrite guard refuses second init without --overwrite
            buf_dup = io.StringIO()
            with contextlib.redirect_stdout(buf_dup):
                rc_dup = cli.main(
                    [
                        "init",
                        "--root",
                        str(root),
                        "--league",
                        "rookie",
                        "--payload",
                        str(pre_payload),
                        "--json-only",
                    ]
                )
            self.assertEqual(rc_dup, 2)
            self.assertIn("ALREADY_EXISTS", buf_dup.getvalue())

            # With --overwrite and actual stats -> Section 3 Boom/Bust populated
            live_payload = root / "espn_2026w14_live_20261212T050000Z.json"
            live_payload.write_text(
                json.dumps(_sample_espn_payload(with_actual_stats=True)),
                encoding="utf-8",
            )
            buf_ov = io.StringIO()
            with contextlib.redirect_stdout(buf_ov):
                rc_ov = cli.main(
                    [
                        "init",
                        "--root",
                        str(root),
                        "--league",
                        "rookie",
                        "--payload",
                        str(live_payload),
                        "--overwrite",
                        "--json-only",
                    ]
                )
            self.assertEqual(rc_ov, 0)
            live_report = json.loads((out_dir / "friend-report.json").read_text(encoding="utf-8"))
            self.assertIn("QB Player 16", live_report["markdown"])

    @staticmethod
    def _seed_bootstrap_workspace(
        root: Path, *, with_pbp: bool = False, leak: bool = False
    ) -> None:
        import json as _json

        cfg_dir = root / "config"
        (cfg_dir / "rules").mkdir(parents=True, exist_ok=True)
        (cfg_dir / "leagues").mkdir(parents=True, exist_ok=True)
        (cfg_dir / "rules" / "common.json").write_text('{"provider": "espn"}', encoding="utf-8")
        (cfg_dir / "league.json").write_text(
            '{"defaultLeague": "elite", "leagues": ["elite", "rookie"]}', encoding="utf-8"
        )
        (cfg_dir / "leagues" / "elite.json").write_text(
            '{"slug": "elite", "defaultLeagueId": 1669256142}', encoding="utf-8"
        )
        (cfg_dir / "leagues" / "rookie.json").write_text(
            _json.dumps(
                {
                    "slug": "rookie",
                    "defaultLeagueId": 474092901,
                    "syncEnabled": False,
                    "divisions": 1,
                    "regularSeasonWeeks": 15,
                    "playoffTeams": 7,
                }
            ),
            encoding="utf-8",
        )
        rookie_dir = root / "preview-fusion" / "data" / "rookie"
        rookie_dir.mkdir(parents=True, exist_ok=True)
        league_payload = (
            {"leak": "ESPN_S2_LEAK"}
            if leak
            else {"leagueId": 474092901, "season": 2026, "week": 15}
        )
        (rookie_dir / "league.json").write_text(_json.dumps(league_payload), encoding="utf-8")
        if with_pbp:
            (rookie_dir / "pbp-snapshot.json").write_text('{"matchups": []}', encoding="utf-8")
            (rookie_dir / "pbp-manifest.json").write_text('{"files": []}', encoding="utf-8")

    def test_run_bootstrap_guards_happy_path_partial_and_credential_risk(self) -> None:
        import argparse

        from src.league.bootstrap_flow import run_bootstrap

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._seed_bootstrap_workspace(root, with_pbp=True)

            # 1. Reject elite by default
            buf_elite = io.StringIO()
            with contextlib.redirect_stdout(buf_elite):
                rc_elite = run_bootstrap(
                    argparse.Namespace(root=str(root), league="elite", json_only=True),
                    runner=lambda _c, _d: (0, "", ""),
                )
            self.assertEqual(rc_elite, 2)
            self.assertIn("INVALID_CONFIG", buf_elite.getvalue())

            # 2. Dry-run stops after fetch without invoking init
            dry_ran: list[str] = []

            def _dry_runner(cmd, _cwd):
                dry_ran.append(cmd[cmd.index("src.cli") + 1] if "src.cli" in cmd else "long")
                return 0, 'SYNC_RESULT {"status": "DRY_RUN"}\n', ""

            buf_dry = io.StringIO()
            with contextlib.redirect_stdout(buf_dry):
                rc_dry = run_bootstrap(
                    argparse.Namespace(
                        root=str(root), league="rookie", dry_run=True, json_only=True
                    ),
                    runner=_dry_runner,
                )
            self.assertEqual(rc_dry, 0)
            self.assertEqual(dry_ran, ["fetch"])
            self.assertIn('"status": "DRY_RUN"', buf_dry.getvalue())

            # 3. Happy path runs fetch -> init -> pbp -> long -> manifest -> validate (no deploy!)
            happy_ran: list[str] = []

            def _happy_runner(cmd, _cwd):
                sub = cmd[cmd.index("src.cli") + 1] if "src.cli" in cmd else "long"
                happy_ran.append(sub)
                if sub == "fetch":
                    return 0, 'SYNC_RESULT {"status": "FETCHED", "checkpoint": "F"}\n', ""
                if sub == "init":
                    return 0, 'SYNC_RESULT {"status": "INITIALIZED"}\n', ""
                if sub == "pbp":
                    return 0, 'SYNC_RESULT {"status": "BUILT"}\n', ""
                return 0, "BUILT\n", ""

            buf_ok = io.StringIO()
            with contextlib.redirect_stdout(buf_ok):
                rc_ok = run_bootstrap(
                    argparse.Namespace(root=str(root), league="rookie", json_only=True),
                    runner=_happy_runner,
                )
            self.assertEqual(rc_ok, 0)
            self.assertEqual(happy_ran, ["fetch", "init", "pbp", "long"])
            self.assertNotIn("deploy", happy_ran)
            self.assertIn('"status": "BOOTSTRAPPED"', buf_ok.getvalue())
            self.assertTrue((root / "preview-fusion" / "data" / "leagues.json").is_file())

            # 4. PBP SKIP_NO_GAMES without snapshot -> SKIPPED_NO_PBP, still BOOTSTRAPPED (rc=0)
            (root / "preview-fusion" / "data" / "rookie" / "pbp-snapshot.json").unlink()
            (root / "preview-fusion" / "data" / "rookie" / "pbp-manifest.json").unlink()

            def _skip_pbp_runner(cmd, _cwd):
                sub = cmd[cmd.index("src.cli") + 1] if "src.cli" in cmd else "long"
                if sub == "pbp":
                    return 0, 'SYNC_RESULT {"status": "SKIP_NO_GAMES"}\n', ""
                return 0, 'SYNC_RESULT {"status": "OK"}\n', ""

            buf_skip = io.StringIO()
            with contextlib.redirect_stdout(buf_skip):
                rc_skip = run_bootstrap(
                    argparse.Namespace(root=str(root), league="rookie", json_only=True),
                    runner=_skip_pbp_runner,
                )
            self.assertEqual(rc_skip, 0)
            self.assertIn("SKIPPED_NO_PBP", buf_skip.getvalue())
            self.assertIn('"status": "BOOTSTRAPPED"', buf_skip.getvalue())

            # 5. PBP export error -> BOOTSTRAPPED_PARTIAL (rc=0)
            def _fail_pbp_runner(cmd, _cwd):
                sub = cmd[cmd.index("src.cli") + 1] if "src.cli" in cmd else "long"
                if sub == "pbp":
                    return 5, 'SYNC_RESULT {"status": "EXPORT_ERROR", "exitCode": 5}\n', ""
                return 0, 'SYNC_RESULT {"status": "OK"}\n', ""

            buf_part = io.StringIO()
            with contextlib.redirect_stdout(buf_part):
                rc_part = run_bootstrap(
                    argparse.Namespace(root=str(root), league="rookie", json_only=True),
                    runner=_fail_pbp_runner,
                )
            self.assertEqual(rc_part, 0)
            self.assertIn('"status": "BOOTSTRAPPED_PARTIAL"', buf_part.getvalue())

            # 6. Credential leak inside rookie data hard-fails with CREDENTIAL_RISK (rc=2)
            self._seed_bootstrap_workspace(root, with_pbp=False, leak=True)
            buf_leak = io.StringIO()
            with contextlib.redirect_stdout(buf_leak):
                rc_leak = run_bootstrap(
                    argparse.Namespace(
                        root=str(root),
                        league="rookie",
                        skip_pbp=True,
                        skip_long=True,
                        json_only=True,
                    ),
                    runner=_happy_runner,
                )
            self.assertEqual(rc_leak, 2)
            self.assertIn('"status": "CREDENTIAL_RISK"', buf_leak.getvalue())

    def test_localize_team_avatars_cookies_reuse_validation_and_identity_preservation(self) -> None:
        from src.common.config import resolve_league_context
        from src.league.avatars import localize_team_avatars

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._seed_bootstrap_workspace(root)
            ctx = resolve_league_context(root, "rookie")

            league = {
                "teams": [
                    {
                        "id": 1,
                        "name": "CDN Team",
                        "logo": "https://g.espncdn.com/lm-static/logo-packs/core/a.svg",
                    },
                    {
                        "id": 3,
                        "name": "Custom Auth Team",
                        "logo": "https://mystique-api.fantasy.espn.com/apis/v1/domains/lm/images/abc",
                    },
                    {
                        "id": 4,
                        "name": "Broken Auth Team",
                        "logo": "https://mystique-api.fantasy.espn.com/apis/v1/domains/lm/images/bad",
                    },
                    {
                        "id": 5,
                        "name": "Json Error Team",
                        "logo": "https://mystique-api.fantasy.espn.com/apis/v1/domains/lm/images/json",
                    },
                    {
                        "id": 6,
                        "name": "Already On Disk",
                        "logo": "https://g.espncdn.com/lm-static/logo-packs/core/c.svg",
                    },
                ]
            }
            disk_dir = root / "preview-fusion" / "assets" / "teams" / "rookie"
            disk_dir.mkdir(parents=True)
            (disk_dir / "6.png").write_bytes(b"\x89PNG\r\n\x1a\nOK")

            seen_calls: list[tuple[str, str, str]] = []

            def _mock_fetch(url: str, *, swid: str = "", espn_s2: str = ""):
                seen_calls.append((url, swid, espn_s2))
                if url.endswith("/a.svg"):
                    return 200, "image/svg+xml", b"<svg xmlns='http://www.w3.org/2000/svg'/>"
                if url.endswith("/abc"):
                    return 200, "image/jpeg", b"\xff\xd8\xff\xe0JPEG"
                if url.endswith("/bad"):
                    return 401, "application/json", b'{"error":"unauthorized"}'
                return 200, "application/json", b'{"error":"bad"}'

            with mock.patch.dict(
                os.environ, {"ESPN_SWID": "{TEST-SWID}", "ESPN_S2": "TEST_S2_VAL"}, clear=False
            ):
                # Also verify _default_fetch cookie host gate logic by testing our wrapper + mock
                summary = localize_team_avatars(league, ctx, fetcher=_mock_fetch)

            self.assertEqual(summary["downloaded"], 2)
            self.assertEqual(summary["reused"], 1)
            self.assertEqual(summary["failed"], 2)

            by_id = {t["id"]: t for t in league["teams"]}
            self.assertEqual(by_id[1]["logo"], "assets/teams/rookie/1.svg")
            self.assertTrue((disk_dir / "1.svg").is_file())
            self.assertEqual(by_id[3]["logo"], "assets/teams/rookie/3.jpg")
            self.assertTrue((disk_dir / "3.jpg").is_file())
            self.assertEqual(by_id[6]["logo"], "assets/teams/rookie/6.png")
            # Failed 401 / JSON keep original fallback URLs without writing corrupt files
            self.assertTrue(by_id[4]["logo"].startswith("https://"))
            self.assertTrue(by_id[5]["logo"].startswith("https://"))
            self.assertFalse((disk_dir / "4.json").exists())
            self.assertFalse((disk_dir / "5.json").exists())

            # Re-running uses local / reused assets without touching network
            summary2 = localize_team_avatars(
                league,
                ctx,
                fetcher=lambda *_a, **_kw: (_ for _ in ()).throw(
                    AssertionError("should not fetch")
                ),
            )
            self.assertEqual(summary2["local"], 3)

            # apply_team_identity sets payload https:// logo, and localize_team_avatars immediately reuses disk asset
            apply_res = apply_team_identity(
                league,
                {
                    "teams": [
                        {
                            "id": 1,
                            "name": "CDN Team Renamed",
                            "abbrev": "CDN",
                            "logo": "https://g.espncdn.com/lm-static/logo-packs/core/a.svg",
                        }
                    ]
                },
                {"syncTeamIdentity": True},
            )
            self.assertEqual(apply_res["status"], "APPLIED")
            self.assertEqual(by_id[1]["name"], "CDN Team Renamed")
            summary3 = localize_team_avatars(
                league,
                ctx,
                fetcher=lambda *_a, **_kw: (_ for _ in ()).throw(
                    AssertionError("should not fetch")
                ),
            )
            self.assertEqual(summary3["reused"], 1)
            self.assertEqual(by_id[1]["logo"], "assets/teams/rookie/1.svg")

            # _default_fetch sends cookies ONLY to COOKIE_ALLOWED_HOSTS
            from urllib.error import URLError

            from src.league import avatars as av

            captured_hosts: list[tuple[str, bool]] = []

            def _fake_get(url, headers=None, cookies=None, timeout=None):
                captured_hosts.append((url, bool(cookies)))
                raise URLError("offline")

            with mock.patch.object(av, "requests") as mock_req:
                mock_req.RequestException = Exception
                mock_req.get.side_effect = _fake_get
                try:
                    av._default_fetch("https://g.espncdn.com/foo.svg", swid="S", espn_s2="E")
                except URLError:
                    pass
                try:
                    av._default_fetch(
                        "https://mystique-api.fantasy.espn.com/img", swid="S", espn_s2="E"
                    )
                except URLError:
                    pass
            self.assertEqual(
                captured_hosts,
                [
                    ("https://g.espncdn.com/foo.svg", False),
                    ("https://mystique-api.fantasy.espn.com/img", True),
                ],
            )


if __name__ == "__main__":
    unittest.main()
