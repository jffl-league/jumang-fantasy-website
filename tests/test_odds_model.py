import unittest

from src.models import odds as om


def _make_league_and_payload():
    """Construct a deterministic 16-team, 4-division synthetic league with 2 undecided games."""
    teams = []
    # 4 divisions (1..4), 4 teams per division
    for idx in range(16):
        tid = idx + 1
        div = (idx // 4) + 1
        pos_in_div = idx % 4
        if pos_in_div == 0:
            # Dominant division leader (12-1)
            wins, losses, pf = 12, 1, 2000.0 - idx
        elif pos_in_div == 1:
            # Contender (8-5)
            wins, losses, pf = 8, 5, 1800.0 - idx
        elif pos_in_div == 2:
            # Bubble (7-6)
            wins, losses, pf = 7, 6, 1700.0 - idx
        else:
            # Eliminated (1-12)
            wins, losses, pf = 1, 12, 1200.0 - idx
        teams.append(
            {
                "id": tid,
                "abbrev": f"T{tid}",
                "divisionId": div,
                "rank": tid,
                "wins": wins,
                "losses": losses,
                "ties": 0,
                "pointsFor": pf,
                "divisionRecord": {
                    "wins": max(0, wins - 3),
                    "losses": max(0, losses - 1),
                    "ties": 0,
                },
            }
        )

    payload = {
        "schedule": [
            {
                "id": 1001,
                "matchupPeriodId": 14,
                "winner": "UNDECIDED",
                "playoffTierType": "NONE",
                "away": {"teamId": 2},
                "home": {"teamId": 6},
            },
            {
                "id": 1002,
                "matchupPeriodId": 14,
                "winner": "UNDECIDED",
                "playoffTierType": "NONE",
                "away": {"teamId": 10},
                "home": {"teamId": 14},
            },
            # Completed game should be ignored by _remaining_games
            {
                "id": 1003,
                "matchupPeriodId": 14,
                "winner": "HOME",
                "playoffTierType": "NONE",
                "away": {"teamId": 1},
                "home": {"teamId": 5},
            },
        ]
    }
    league = {"week": 14, "syncedAt": "2026-12-11T00:00:00+00:00", "teams": teams}
    return league, payload


class TestOddsModel(unittest.TestCase):
    def test_rate_and_state_key_tiebreakers(self) -> None:
        self.assertEqual(om._rate(0, 0, 0), 0.0)
        self.assertAlmostEqual(om._rate(7, 5, 2), 8.0 / 14.0)

        a = {"id": 1, "w": 8, "l": 5, "t": 0, "dw": 4, "dl": 1, "dt": 0, "pf": 1500.0}
        b = {"id": 2, "w": 8, "l": 5, "t": 0, "dw": 3, "dl": 2, "dt": 0, "pf": 1900.0}
        c = {"id": 3, "w": 8, "l": 5, "t": 0, "dw": 4, "dl": 1, "dt": 0, "pf": 1600.0}
        # Division record beats pointsFor; equal div record falls back to pointsFor
        ordered = sorted([a, b, c], key=om._state_key)
        self.assertEqual([t["id"] for t in ordered], [3, 1, 2])

    def test_recompute_exact_enumeration_and_idempotency(self) -> None:
        league, payload = _make_league_and_payload()
        summary = om.recompute(league, payload)

        self.assertEqual(summary["status"], "BUILT")
        self.assertEqual(summary["method"], "exact-enumeration")
        self.assertEqual(summary["outcomes"], 4)
        self.assertEqual(summary["remainingGames"], 2)
        self.assertEqual(summary["order"], list(range(1, 17)))

        by_id = {t["id"]: t for t in league["teams"]}
        # Division leaders (1, 5, 9, 13) clinched divisions and playoffs
        for leader_id in (1, 5, 9, 13):
            self.assertTrue(by_id[leader_id]["qualification"]["divisionClinched"])
            self.assertTrue(by_id[leader_id]["qualification"]["playoffClinched"])
            self.assertEqual(by_id[leader_id]["playoffOdds"], 1.0)
            self.assertEqual(by_id[leader_id]["divisionTitleOdds"], 1.0)

        # 1-12 teams are eliminated
        for bottom_id in (4, 8, 12, 16):
            self.assertTrue(by_id[bottom_id]["qualification"]["eliminated"])
            self.assertEqual(by_id[bottom_id]["playoffOdds"], 0.0)

        # Second call with unchanged inputs must be NO_CHANGE and preserve computedAt
        first_computed_at = league["oddsModel"]["computedAt"]
        second_summary = om.recompute(league, payload)
        self.assertEqual(second_summary["status"], "NO_CHANGE")
        self.assertEqual(league["oddsModel"]["computedAt"], first_computed_at)

    def test_recompute_at_playoffs_week_has_zero_remaining_games(self) -> None:
        league, payload = _make_league_and_payload()
        league["week"] = 15
        payload["schedule"] = [
            {
                "id": 2001,
                "matchupPeriodId": 15,
                "winner": "UNDECIDED",
                "playoffTierType": "WINNERS_BRACKET",
                "away": {"teamId": 6},
                "home": {"teamId": 2},
            },
            {
                "id": 2002,
                "matchupPeriodId": 15,
                "winner": "UNDECIDED",
                "playoffTierType": "LOSERS_CONSOLATION_LADDER",
                "away": {"teamId": 15},
                "home": {"teamId": 16},
            },
        ]
        summary = om.recompute(league, payload)
        self.assertEqual(summary["status"], "BUILT")
        self.assertEqual(summary["remainingGames"], 0)
        self.assertEqual(summary["outcomes"], 1)
        clinched = {t["id"] for t in league["teams"] if t["qualification"]["playoffClinched"]}
        eliminated = {t["id"] for t in league["teams"] if t["qualification"]["eliminated"]}
        # 4 division leaders (1,5,9,13) + top 3 wildcards (2,6,10) clinch; remaining 9 eliminated
        self.assertEqual(clinched, {1, 5, 9, 13, 2, 6, 10})
        self.assertEqual(len(eliminated), 9)
        self.assertEqual(clinched & eliminated, set())

    def test_strict_clinching_does_not_freeze_pf_and_espn_sim_odds_adopted(self) -> None:
        # Team 1 is 11-3 (higher current PF), Team 2 is 10-4; 1 week left -> Team 1 has clinched playoff but NOT #1 division/title
        teams = [
            {
                "id": 1,
                "abbrev": "T1",
                "divisionId": 0,
                "rank": 1,
                "wins": 11,
                "losses": 3,
                "ties": 0,
                "pointsFor": 3654.2,
                "divisionRecord": {"wins": 11, "losses": 3, "ties": 0},
            },
            {
                "id": 2,
                "abbrev": "T2",
                "divisionId": 0,
                "rank": 2,
                "wins": 10,
                "losses": 4,
                "ties": 0,
                "pointsFor": 3533.4,
                "divisionRecord": {"wins": 10, "losses": 4, "ties": 0},
            },
        ]
        for idx in range(2, 16):
            tid = idx + 1
            wins = 9 if idx < 6 else 5
            teams.append(
                {
                    "id": tid,
                    "abbrev": f"T{tid}",
                    "divisionId": 0,
                    "rank": tid,
                    "wins": wins,
                    "losses": 14 - wins,
                    "ties": 0,
                    "pointsFor": 3200.0 - idx * 20,
                    "divisionRecord": {"wins": wins, "losses": 14 - wins, "ties": 0},
                }
            )
        schedule = [
            {
                "id": 113 + i,
                "matchupPeriodId": 15,
                "winner": "UNDECIDED",
                "playoffTierType": "NONE",
                "away": {"teamId": i * 2 + 1},
                "home": {"teamId": i * 2 + 2},
            }
            for i in range(8)
        ]
        league = {"week": 15, "syncedAt": "2026-12-16T00:00:00+00:00", "teams": teams}
        om.recompute(league, {"schedule": schedule}, divisions=1, playoff_teams=7)
        by_id = {t["id"]: t for t in league["teams"]}
        self.assertFalse(by_id[1]["qualification"]["divisionClinched"])
        self.assertTrue(by_id[1]["qualification"]["playoffClinched"])

        # Adopt ESPN mStandings currentSimulationResults (supports both 0..1 and 0..100 percentages)
        sim_teams = []
        for idx, t in enumerate(teams):
            sim_teams.append(
                {
                    "id": t["id"],
                    "currentSimulationResults": {
                        "playoffPct": 100.0 if t["id"] == 1 else (0.7654 if t["id"] == 2 else 0.25),
                        "divisionWinPct": 82.5 if t["id"] == 1 else 17.5,
                        "rank": 1.2 + idx,
                        "modeRecord": {
                            "wins": t["wins"] + (1 if idx == 0 else 0),
                            "losses": t["losses"],
                            "ties": 0,
                        },
                    },
                }
            )
        summary_espn = om.recompute(
            league,
            {"schedule": schedule, "teams": sim_teams},
            divisions=1,
            playoff_teams=7,
        )
        self.assertEqual(summary_espn["method"], "espn-standings-sim")
        self.assertEqual(league["oddsModel"]["source"], "ESPN mStandings currentSimulationResults")
        by_id_espn = {t["id"]: t for t in league["teams"]}
        self.assertEqual(by_id_espn[1]["playoffOdds"], 1.0)
        self.assertEqual(by_id_espn[1]["divisionTitleOdds"], 0.825)
        self.assertEqual(by_id_espn[2]["playoffOdds"], 0.7654)
        self.assertEqual(by_id_espn[1]["projectedRecord"], {"wins": 12, "losses": 3, "ties": 0})
        self.assertEqual(by_id_espn[1]["modelExpectedSeed"], 1.2)
        self.assertFalse(by_id_espn[1]["qualification"]["divisionClinched"])

    def test_odds_submodule_split_and_reexports(self) -> None:
        from pathlib import Path

        from src.models import clinch, standings

        self.assertIs(om._rate, standings._rate)
        self.assertIs(om._state_key, standings._state_key)
        self.assertIs(om._build_states, standings._build_states)
        self.assertIs(om._remaining_games, standings._remaining_games)
        self.assertIs(om._apply_outcome, standings._apply_outcome)
        self.assertIs(om._evaluate, standings._evaluate)
        self.assertIs(om._norm_pct, clinch._norm_pct)
        self.assertIs(om._extract_espn_sim_map, clinch._extract_espn_sim_map)
        self.assertIs(om._compute_strict_bounds, clinch._compute_strict_bounds)

        odds_path = Path(om.__file__)
        self.assertLess(len(odds_path.read_text(encoding="utf-8").splitlines()), 360)


if __name__ == "__main__":
    unittest.main()
