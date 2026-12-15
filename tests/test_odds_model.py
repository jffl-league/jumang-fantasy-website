import unittest

import odds_model as om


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


if __name__ == "__main__":
    unittest.main()
