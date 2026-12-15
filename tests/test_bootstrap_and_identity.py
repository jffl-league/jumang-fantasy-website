import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()
