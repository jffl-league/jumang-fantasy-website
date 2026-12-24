import copy
import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from src.espn.checkpoints import resolve_week
from src.league import release_cli as rc
from src.league.builder import (
    all_matchups_final,
    build_league,
    rebuild_matchup,
    sync_projection,
    validate,
)
from src.league.diff import diff_report, substantive_changed
from src.league.friend_report import sync_friend_report
from src.league.reconcile import assess_matchups, assess_side, load_byes
from src.league.report_full import (
    render_duels_section,
    render_matchups_section,
    render_standings_section,
)
from src.league.roster import build_roster, extract_side_points

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "preview-fusion" / "data"


class TestReleaseAndBuild(unittest.TestCase):
    baseline: dict

    @classmethod
    def setUpClass(cls) -> None:
        cls.baseline = json.loads((DATA_DIR / "league.json").read_text(encoding="utf-8"))

    def test_resolve_week_transitions(self) -> None:
        self.assertEqual(resolve_week({"week": 14, "matchupPeriod": 15}, "F", 13), 13)
        # Checkpoint F freezes at current week even when ESPN advanced matchupPeriod
        self.assertEqual(
            resolve_week({"week": 14, "matchupPeriod": 15, "phase": "current"}, "F"), 14
        )
        # Checkpoint A or closed phase advances to matchupPeriod
        self.assertEqual(
            resolve_week({"week": 14, "matchupPeriod": 15, "phase": "current"}, "A"), 15
        )
        self.assertEqual(
            resolve_week({"week": 14, "matchupPeriod": 15, "phase": "closed"}, "B"), 15
        )
        # Current phase non-A stays on current week
        self.assertEqual(
            resolve_week({"week": 14, "matchupPeriod": 15, "phase": "current"}, "C"), 14
        )

    def test_release_check_verdicts_release_hold_and_partial(self) -> None:
        week = self.baseline["week"]
        byes = load_byes(REPO_ROOT, week)
        mids = [m["id"] for m in self.baseline["matchups"]]
        two_sided = [
            m["id"]
            for m in self.baseline["matchups"]
            if isinstance((m.get("sides") or {}).get("home"), dict)
            and isinstance((m.get("sides") or {}).get("away"), dict)
        ]
        target_id = two_sided[-1]

        # Reconciled payload releases every matchup
        good = rc._fake_payload(self.baseline, week)
        _, s_good = rc.run_check(good, self.baseline, week, byes, verbose=False)
        self.assertEqual(s_good["released"], mids)
        self.assertEqual(s_good["held"], [])

        # Mismatched matchup goes into held and not released
        broken = rc._fake_payload(self.baseline, week, break_recon={(target_id, "home")})
        _, s_broken = rc.run_check(broken, self.baseline, week, byes, verbose=False)
        self.assertIn(target_id, s_broken["held"])
        self.assertNotIn(target_id, s_broken["released"])

        # Zeroed side (0.00 points and 0.00 starters) marks matchup partial, not held
        home_n = len(
            [
                r
                for r in next(
                    t["roster"]
                    for t in self.baseline["teams"]
                    if t["id"]
                    == next(m for m in self.baseline["matchups"] if m["id"] == target_id)["sides"][
                        "home"
                    ]["teamId"]
                )
                if r.get("slotId") not in (20, 21) and r.get("group") == "starter"
            ]
        )
        partial_payload = rc._fake_payload(
            self.baseline, week, overrides={target_id: (float(home_n), 0.0)}
        )
        away_tid = next(m for m in self.baseline["matchups"] if m["id"] == target_id)["sides"][
            "away"
        ]["teamId"]
        for t in partial_payload["teams"]:
            if t["id"] == away_tid:
                for entry in t["roster"]["entries"]:
                    entry["playerPoolEntry"]["player"]["stats"] = rc._fake_stat(0.0, week)
        _, s_partial = rc.run_check(partial_payload, self.baseline, week, byes, verbose=False)
        self.assertIn(target_id, s_partial["partial"])
        self.assertEqual(s_partial["held"], [])

    def test_build_league_validate_and_idempotency(self) -> None:
        week = self.baseline["week"]
        byes = load_byes(REPO_ROOT, week)
        payload = rc._fake_payload(self.baseline, week)
        verdicts = assess_matchups(payload, self.baseline, week, byes)
        verdict_by_id = {v["id"]: v for v in verdicts}

        built = build_league(payload, self.baseline, week, "B", verdict_by_id)
        self.assertIsNone(validate(built, self.baseline, week))
        self.assertTrue(substantive_changed(self.baseline, built))

        built_again = build_league(payload, copy.deepcopy(built), week, "B", verdict_by_id)
        self.assertFalse(substantive_changed(built, built_again))

    def test_bye_matchup_does_not_block_closed_phase(self) -> None:
        bye_match = {
            "id": 113,
            "status": "progress",
            "winner": "UNDECIDED",
            "sides": {"home": {"teamId": 6}, "away": None},
        }
        final_match = {
            "id": 114,
            "status": "final",
            "winner": "HOME",
            "sides": {"home": {"teamId": 1}, "away": {"teamId": 2}},
        }
        live_match = {
            "id": 115,
            "status": "progress",
            "winner": "UNDECIDED",
            "sides": {"home": {"teamId": 3}, "away": {"teamId": 4}},
        }
        self.assertTrue(all_matchups_final([bye_match, final_match]))
        self.assertFalse(all_matchups_final([bye_match, live_match]))
        self.assertFalse(all_matchups_final([bye_match]))

        week = self.baseline["week"]
        base = copy.deepcopy(self.baseline)
        base["teams"] = [t for t in base["teams"] if t["id"] in (1, 2, 6)] or base["teams"][:3]
        t_ids = [t["id"] for t in base["teams"]]
        base["matchups"] = [
            {
                "id": 113,
                "status": "progress",
                "winner": "UNDECIDED",
                "playoffTierType": "WINNERS_BRACKET",
                "sides": {
                    "home": {"teamId": t_ids[0], "points": 0.0, "projected": 0.0},
                    "away": None,
                },
            },
            {
                "id": 114,
                "status": "progress",
                "winner": "UNDECIDED",
                "playoffTierType": "WINNERS_BRACKET",
                "sides": {
                    "home": {"teamId": t_ids[1], "points": 0.0, "projected": 0.0},
                    "away": {"teamId": t_ids[2], "points": 0.0, "projected": 0.0},
                },
            },
        ]
        payload = {
            "seasonId": base["season"],
            "status": {"currentMatchupPeriod": week + 1},
            "teams": [],
            "schedule": [
                {
                    "id": 113,
                    "matchupPeriodId": week,
                    "winner": "UNDECIDED",
                    "playoffTierType": "WINNERS_BRACKET",
                    "home": {"teamId": t_ids[0], "totalPoints": 0.0},
                },
                {
                    "id": 114,
                    "matchupPeriodId": week,
                    "winner": "HOME",
                    "playoffTierType": "WINNERS_BRACKET",
                    "home": {"teamId": t_ids[1], "totalPoints": 120.0},
                    "away": {"teamId": t_ids[2], "totalPoints": 100.0},
                },
            ],
        }
        built = build_league(payload, base, week, "F")
        self.assertEqual(built["phase"], "closed")
        bye_built = next(m for m in built["matchups"] if m["id"] == 113)
        self.assertEqual(bye_built["status"], "progress")

    def test_sync_friend_report_pregame_build_and_no_change(self) -> None:
        week = self.baseline["week"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "preview-fusion" / "data"
            data_dir.mkdir(parents=True)
            report_text = (DATA_DIR / "friend-report.json").read_text(encoding="utf-8")
            (data_dir / "friend-report.json").write_text(report_text, encoding="utf-8")
            payload_path = root / "espn_2026w14_test_20261211T080000Z.json"

            # All-zero actual stats -> pre-game SKIP
            zero_payload = {
                "teams": [
                    {
                        "id": self.baseline["teams"][0]["id"],
                        "abbrev": self.baseline["teams"][0]["abbrev"],
                        "roster": {
                            "entries": [
                                {
                                    "lineupSlotId": 0,
                                    "playerPoolEntry": {
                                        "player": {
                                            "fullName": "Test QB",
                                            "defaultPositionId": 1,
                                            "stats": [
                                                {
                                                    "scoringPeriodId": week,
                                                    "statSourceId": 0,
                                                    "appliedTotal": 0.0,
                                                },
                                                {
                                                    "scoringPeriodId": week,
                                                    "statSourceId": 1,
                                                    "appliedTotal": 18.0,
                                                },
                                            ],
                                        }
                                    },
                                }
                            ]
                        },
                    }
                ]
            }
            skip_res = sync_friend_report(
                zero_payload, self.baseline, payload_path, root, dry_run=False
            )
            self.assertEqual(skip_res["status"], "SKIP")

            # Non-zero Boom & Bust -> DRY_RUN, then BUILT, then NO_CHANGE
            active_payload = {
                "teams": [
                    {
                        "id": self.baseline["teams"][0]["id"],
                        "abbrev": self.baseline["teams"][0]["abbrev"],
                        "roster": {
                            "entries": [
                                {
                                    "lineupSlotId": 0,
                                    "playerPoolEntry": {
                                        "player": {
                                            "fullName": "Boom Player",
                                            "defaultPositionId": 1,
                                            "stats": [
                                                {
                                                    "scoringPeriodId": week,
                                                    "statSourceId": 0,
                                                    "appliedTotal": 30.0,
                                                },
                                                {
                                                    "scoringPeriodId": week,
                                                    "statSourceId": 1,
                                                    "appliedTotal": 15.0,
                                                },
                                            ],
                                        }
                                    },
                                },
                                {
                                    "lineupSlotId": 2,
                                    "playerPoolEntry": {
                                        "player": {
                                            "fullName": "Bust Player",
                                            "defaultPositionId": 2,
                                            "stats": [
                                                {
                                                    "scoringPeriodId": week,
                                                    "statSourceId": 0,
                                                    "appliedTotal": 2.0,
                                                },
                                                {
                                                    "scoringPeriodId": week,
                                                    "statSourceId": 1,
                                                    "appliedTotal": 14.0,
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
            dry_res = sync_friend_report(
                active_payload, self.baseline, payload_path, root, dry_run=True
            )
            self.assertEqual(dry_res["status"], "DRY_RUN")
            self.assertEqual(dry_res["boom"], ["Boom Player"])
            self.assertEqual(dry_res["bust"], ["Bust Player"])

            built_res = sync_friend_report(
                active_payload, self.baseline, payload_path, root, dry_run=False
            )
            self.assertEqual(built_res["status"], "BUILT")
            self.assertEqual(built_res["sourceAsOf"], "2026-12-11T08:00:00Z")

            no_change_res = sync_friend_report(
                active_payload, self.baseline, payload_path, root, dry_run=False
            )
            self.assertEqual(no_change_res["status"], "NO_CHANGE")

    def test_same_week_win_probability_refresh_idempotency_and_guards(self) -> None:
        week = self.baseline["week"]
        byes = load_byes(REPO_ROOT, week)
        payload = rc._fake_payload(self.baseline, week)
        verdicts = assess_matchups(payload, self.baseline, week, byes)
        verdict_by_id = {v["id"]: v for v in verdicts}
        mids = [
            m["id"]
            for m in self.baseline["matchups"]
            if isinstance((m.get("sides") or {}).get("home"), dict)
            and isinstance((m.get("sides") or {}).get("away"), dict)
        ]
        target_id, hold_id = mids[0], mids[1]

        # 1) Same-week ESPN winProbability update refreshes home/away and `at`, and shows in diff_report
        for item in payload["schedule"]:
            if item["id"] == target_id:
                item["home"]["winProbability"] = 0.87654
                item["away"]["winProbability"] = 0.12346
            elif item["id"] == hold_id:
                item["home"]["winProbability"] = 0.99
                item["away"]["winProbability"] = 0.01

        verdict_with_hold = copy.deepcopy(verdict_by_id)
        verdict_with_hold[hold_id]["state"] = "hold"

        built = build_league(payload, self.baseline, week, "D", verdict_with_hold)
        target_base = next(m for m in self.baseline["matchups"] if m["id"] == target_id)
        target_built = next(m for m in built["matchups"] if m["id"] == target_id)
        self.assertEqual(target_built["winProbability"]["home"], 0.8765)
        self.assertEqual(target_built["winProbability"]["away"], 0.1235)
        self.assertNotEqual(
            target_built["winProbability"]["at"],
            (target_base.get("winProbability") or {}).get("at"),
        )
        self.assertEqual(target_built["winProbability"]["source"], "ESPN winProbability")

        # Hold matchup keeps baseline winProbability unchanged
        hold_base = next(m for m in self.baseline["matchups"] if m["id"] == hold_id)
        hold_built = next(m for m in built["matchups"] if m["id"] == hold_id)
        self.assertEqual(hold_built.get("winProbability"), hold_base.get("winProbability"))

        diff_lines = diff_report(self.baseline, built)
        self.assertTrue(
            any(f"matchups[{target_id}].winProbability:" in line for line in diff_lines)
        )
        self.assertFalse(any(f"matchups[{hold_id}].winProbability:" in line for line in diff_lines))

        # 2) Unchanged winProbability preserves `at` and remains NO_CHANGE (substantive_changed == False)
        built_again = build_league(payload, copy.deepcopy(built), week, "D", verdict_with_hold)
        target_again = next(m for m in built_again["matchups"] if m["id"] == target_id)
        self.assertEqual(target_again["winProbability"]["at"], target_built["winProbability"]["at"])
        self.assertFalse(substantive_changed(built, built_again))
        self.assertFalse(any("winProbability:" in line for line in diff_report(built, built_again)))

        # 3) Missing or non-complementary ESPN winProbability keeps baseline winProbability
        bad_payload = copy.deepcopy(payload)
        for item in bad_payload["schedule"]:
            if item["id"] == target_id:
                item["home"]["winProbability"] = 0.8
                item["away"]["winProbability"] = 0.8
            elif item["id"] == hold_id:
                item["home"].pop("winProbability", None)
                item["away"].pop("winProbability", None)
        built_bad = build_league(bad_payload, copy.deepcopy(built), week, "D", verdict_by_id)
        target_bad = next(m for m in built_bad["matchups"] if m["id"] == target_id)
        self.assertEqual(target_bad["winProbability"], target_built["winProbability"])

    def test_w15_playoffs_cross_week_bye_and_official_matchups(self) -> None:
        w15 = 15
        byes = load_byes(REPO_ROOT, w15)
        team_ids = [t["id"] for t in self.baseline["teams"]]
        # Build W15 schedule: 3 Wild Card + 1 #1-seed BYE (WINNERS_BRACKET) + 4 Consolation + 1 Consolation BYE = 9 matchups
        pairs = [
            (201, "WINNERS_BRACKET", team_ids[0], None),
            (202, "WINNERS_BRACKET", team_ids[3], team_ids[4]),
            (203, "WINNERS_BRACKET", team_ids[2], team_ids[5]),
            (204, "WINNERS_BRACKET", team_ids[1], team_ids[6]),
            (205, "LOSERS_CONSOLATION_LADDER", team_ids[7], team_ids[8]),
            (206, "LOSERS_CONSOLATION_LADDER", team_ids[9], team_ids[10]),
            (207, "LOSERS_CONSOLATION_LADDER", team_ids[11], team_ids[12]),
            (208, "LOSERS_CONSOLATION_LADDER", team_ids[13], team_ids[14]),
            (209, "LOSERS_CONSOLATION_LADDER", team_ids[15], None),
        ]
        schedule = []
        for mid, tier, h_id, a_id in pairs:
            entry = {
                "id": mid,
                "matchupPeriodId": w15,
                "winner": "UNDECIDED",
                "playoffTierType": tier,
                "home": {
                    "teamId": h_id,
                    "pointsByScoringPeriod": {str(w15): 15.0},
                    "totalProjectedPointsLive": 220.0,
                    "adjustment": 0,
                    "winProbability": 0.6,
                },
            }
            if a_id is not None:
                entry["away"] = {
                    "teamId": a_id,
                    "pointsByScoringPeriod": {str(w15): 15.0},
                    "totalProjectedPointsLive": 200.0,
                    "adjustment": 0,
                    "winProbability": 0.4,
                }
            schedule.append(entry)

        teams_payload = []
        for t in self.baseline["teams"]:
            entries = []
            for r in t["roster"]:
                slot = r.get("slotId")
                if slot is None:
                    slot = (
                        20 if r.get("group") == "bench" else (21 if r.get("group") == "ir" else 0)
                    )
                entries.append(
                    {
                        "lineupSlotId": slot,
                        "playerPoolEntry": {
                            "player": {
                                "id": r["id"],
                                "fullName": r.get("name"),
                                "defaultPositionId": 1,
                                "proTeamId": 1,
                                "stats": rc._fake_stat(
                                    1.0
                                    if slot not in (20, 21) and r.get("group") == "starter"
                                    else 0.0,
                                    w15,
                                ),
                            }
                        },
                    }
                )
            teams_payload.append({"id": t["id"], "roster": {"entries": entries}})

        payload = {
            "id": self.baseline["leagueId"],
            "seasonId": self.baseline["season"],
            "status": {"currentMatchupPeriod": w15},
            "settings": {"name": self.baseline["leagueName"]},
            "teams": teams_payload,
            "schedule": schedule,
        }

        verdicts = assess_matchups(payload, self.baseline, w15, byes, cross_week=True)
        self.assertEqual(len(verdicts), 9)
        bye_verdict = next(v for v in verdicts if v["id"] == 201)
        self.assertEqual(bye_verdict["sides"]["away"]["state"], "bye")
        self.assertEqual(bye_verdict["state"], "release")

        verdict_by_id = {v["id"]: v for v in verdicts}
        built = build_league(payload, self.baseline, w15, "A", verdict_by_id, cross_week=True)
        self.assertIsNone(validate(built, self.baseline, w15, cross_week=True))
        self.assertEqual(len(built["matchups"]), 9)
        m201 = next(m for m in built["matchups"] if m["id"] == 201)
        self.assertIsNone(m201["sides"]["away"])
        self.assertNotIn("winProbability", m201)

        official = built["playoffs"]["officialMatchups"]
        self.assertEqual([m["id"] for m in official], [201, 202, 203, 204])
        self.assertIsNone(official[0]["sides"]["away"])
        self.assertEqual(official[1]["sides"]["home"]["points"], 15.0)

        consolation = built["playoffs"]["consolationMatchups"]
        self.assertEqual([m["id"] for m in consolation], [205, 206, 207, 208, 209])
        self.assertIsNone(consolation[4]["sides"]["away"])
        self.assertEqual(consolation[4]["sides"]["home"]["teamId"], team_ids[15])
        self.assertEqual(consolation[0]["sides"]["home"]["points"], 15.0)

        # Subsequent same-week sync & diff_report must handle None away side cleanly
        payload["schedule"][1]["home"]["pointsByScoringPeriod"][str(w15)] = 25.0
        built_b = build_league(payload, copy.deepcopy(built), w15, "B", verdict_by_id)
        self.assertIsNone(validate(built_b, built, w15, cross_week=False))
        diff_lines = diff_report(built, built_b)
        self.assertTrue(any("matchups[202].sides.home.points" in line for line in diff_lines))

    def test_postseason_locks_regular_season_seeds_against_espn_playoff_seed_changes(self) -> None:
        base = copy.deepcopy(self.baseline)
        # Ensure baseline has distinct deterministic ranks 1..16
        for idx, team in enumerate(base["teams"], start=1):
            team["rank"] = idx
        team_ids = [t["id"] for t in base["teams"]]
        cfg = {"lockedPlayoffSeeds": {str(base["season"]): team_ids}}

        # Build a scrambled ESPN teams list (swapping #8 and #16 playoffSeed)
        scrambled_teams = []
        for idx, t in enumerate(base["teams"], start=1):
            seed = 16 if idx == 8 else (8 if idx == 16 else idx)
            scrambled_teams.append({"id": t["id"], "playoffSeed": seed, "roster": {"entries": []}})

        # 1) Regular season (week=13, currentMatchupPeriod=13): ESPN playoffSeed updates rank
        reg_payload = {
            "id": base["leagueId"],
            "seasonId": base["season"],
            "status": {"currentMatchupPeriod": 13},
            "settings": {"name": base["leagueName"]},
            "teams": scrambled_teams,
            "schedule": [],
        }
        reg_built = build_league(
            reg_payload, copy.deepcopy(base), 13, "A", verdicts={}, cross_week=False, config=cfg
        )
        reg_ranks = {t["id"]: t["rank"] for t in reg_built["teams"]}
        self.assertEqual(reg_ranks[team_ids[7]], 16)
        self.assertEqual(reg_ranks[team_ids[15]], 8)

        # 2) Postseason (week=15, currentMatchupPeriod=15) with lockedPlayoffSeeds ignores ESPN seed changes
        post_payload = {
            "id": base["leagueId"],
            "seasonId": base["season"],
            "status": {"currentMatchupPeriod": 15},
            "settings": {"name": base["leagueName"]},
            "teams": scrambled_teams,
            "schedule": [],
        }
        post_built = build_league(
            post_payload, copy.deepcopy(base), 15, "A", verdicts={}, cross_week=False, config=cfg
        )
        post_ranks = {t["id"]: t["rank"] for t in post_built["teams"]}
        self.assertEqual(post_ranks[team_ids[7]], 8)
        self.assertEqual(post_ranks[team_ids[15]], 16)

        # 3) Postseason without explicit lockedPlayoffSeeds preserves baseline rank instead of ESPN seed
        fallback_built = build_league(
            post_payload,
            copy.deepcopy(base),
            15,
            "A",
            verdicts={},
            cross_week=False,
            config={"lockedPlayoffSeeds": {}},
        )
        fallback_ranks = {t["id"]: t["rank"] for t in fallback_built["teams"]}
        self.assertEqual(fallback_ranks[team_ids[7]], 8)
        self.assertEqual(fallback_ranks[team_ids[15]], 16)

    def test_fake_payload_and_self_test_handle_bye_matchups(self) -> None:
        base = copy.deepcopy(self.baseline)
        base["week"] = 15
        # Make first and last matchups single-sided BYEs (like W15 playoffs #1 and #8 seeds)
        base["matchups"][0]["playoffTierType"] = "WINNERS_BRACKET"
        base["matchups"][0]["sides"]["away"] = None
        base["matchups"][-1]["playoffTierType"] = "LOSERS_CONSOLATION_LADDER"
        base["matchups"][-1]["sides"]["away"] = None
        byes = load_byes(REPO_ROOT, 15)

        fake = rc._fake_payload(base, 15)
        self.assertNotIn("away", fake["schedule"][0])
        self.assertNotIn("away", fake["schedule"][-1])

        verdicts, summary = rc.run_check(fake, base, 15, byes, verbose=False)
        self.assertEqual(verdicts[0]["sides"]["away"]["state"], "bye")
        self.assertEqual(verdicts[-1]["sides"]["away"]["state"], "bye")
        self.assertEqual(summary["held"], [])
        self.assertEqual(rc.self_test(base, 15, byes), 0)

    def test_builder_submodule_split_and_reexports(self) -> None:
        from src.league import builder, format_rules, matchups

        self.assertIs(builder.resolve_locked_seed_map, format_rules.resolve_locked_seed_map)
        self.assertIs(builder.build_playoffs, format_rules.build_playoffs)
        self.assertIs(builder.extract_public_rules, format_rules.extract_public_rules)
        self.assertIs(builder.apply_league_format, format_rules.apply_league_format)
        self.assertIs(builder.sync_win_probability, matchups.sync_win_probability)
        self.assertIs(builder.rebuild_matchup, matchups.rebuild_matchup)
        self.assertIs(builder.sync_projection, matchups.sync_projection)
        self.assertIs(builder.build_matchups, matchups.build_matchups)

        builder_path = Path(builder.__file__)
        self.assertLess(len(builder_path.read_text(encoding="utf-8").splitlines()), 260)

    def test_build_roster_drops_departed_handles_fa_and_unplayed_zero_block(self) -> None:
        espn_team = {
            "roster": {
                "entries": [
                    {
                        "lineupSlotId": 20,
                        "playerPoolEntry": {
                            "player": {
                                "id": 101,
                                "fullName": "FA Safety",
                                "defaultPositionId": 13,
                                "eligibleSlots": [13, 14, 15, 20, 21],
                                "proTeamId": 0,
                                "stats": [
                                    {
                                        "scoringPeriodId": 15,
                                        "statSourceId": 0,
                                        "statSplitTypeId": 1,
                                        "appliedTotal": 0.0,
                                    }
                                ],
                            }
                        },
                    }
                ]
            }
        }
        baseline_team = {
            "roster": [
                {"id": 101, "name": "FA Safety", "projected": 12.34},
                {"id": 999, "name": "Dropped Ghost", "slotId": 20, "group": "bench"},
            ]
        }
        roster = build_roster(espn_team, baseline_team, 15, cross_week=True)
        self.assertEqual([p["id"] for p in roster], [101])
        self.assertEqual(roster[0]["position"], "S")
        self.assertEqual(roster[0]["nflTeam"], "FA")
        self.assertIsNone(roster[0]["points"])
        self.assertIsNone(roster[0]["projected"])

    def test_sync_projection_final_prefers_pregame_and_rounds_before_diff(self) -> None:
        side_dst = {
            "points": 200.144,
            "projected": 180.0,
            "projectionChange": {"delta": None, "previous": None, "baselineAt": None},
        }
        side_src = {
            "totalProjectedPoints": 185.346,
            "totalProjectedPointsLive": 200.144,
        }
        sync_projection(side_dst, side_src, {}, "2026-12-15T00:00:00Z", is_final=True)
        self.assertEqual(side_dst["projected"], 185.35)
        self.assertEqual(side_dst["projectionChange"]["previous"], 185.35)
        # round2(200.144)=200.14, round2(185.346)=185.35 -> 200.14 - 185.35 = 14.79
        self.assertEqual(side_dst["projectionChange"]["delta"], 14.79)

    def test_sync_friend_report_filters_splits_dnp_low_proj_and_rounds_tenths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "preview-fusion" / "data"
            data_dir.mkdir(parents=True)
            (data_dir / "friend-report.json").write_text(
                json.dumps(
                    {
                        "season": 2026,
                        "week": 14,
                        "markdown": "# Title\n\n## 3. Red\nold\n\n## 4. Duels\n",
                    }
                ),
                encoding="utf-8",
            )
            league = {
                "season": 2026,
                "week": 14,
                "syncedAt": "2026-12-15T00:00:00Z",
                "teams": [{"id": 1, "abbrev": "T1", "logo": "logo.png"}],
            }

            def _mk_player(pid, name, pos_id, stats, inj="NORMAL", eligible=None):
                p = {
                    "id": pid,
                    "fullName": name,
                    "defaultPositionId": pos_id,
                    "injuryStatus": inj,
                    "stats": stats,
                }
                if eligible is not None:
                    p["eligibleSlots"] = eligible
                return {"lineupSlotId": 0, "playerPoolEntry": {"player": p}}

            entries = [
                # Real Boom: +10.0
                _mk_player(
                    1,
                    "Boom Hero",
                    1,
                    [
                        {
                            "seasonId": 2026,
                            "scoringPeriodId": 14,
                            "statSourceId": 0,
                            "statSplitTypeId": 1,
                            "appliedTotal": 30.0,
                            "stats": {"3": 300},
                        },
                        {
                            "seasonId": 2026,
                            "scoringPeriodId": 14,
                            "statSourceId": 1,
                            "statSplitTypeId": 1,
                            "appliedTotal": 20.0,
                        },
                    ],
                ),
                # Real Bust with tenths-rounding: -0.54 -> -0.5 vs 18.46 -> 18.5 => -19.0 (not -18.9)
                _mk_player(
                    2,
                    "Bears D/ST",
                    16,
                    [
                        {
                            "seasonId": 2026,
                            "scoringPeriodId": 14,
                            "statSourceId": 0,
                            "statSplitTypeId": 1,
                            "appliedTotal": -0.54,
                            "appliedStats": {"125": -3},
                        },
                        {
                            "seasonId": 2026,
                            "scoringPeriodId": 14,
                            "statSourceId": 1,
                            "statSplitTypeId": 1,
                            "appliedTotal": 18.46,
                        },
                    ],
                ),
                # DNP OUT with 0.0 actual -> must be excluded from Bust
                _mk_player(
                    3,
                    "Injured Zero",
                    3,
                    [
                        {
                            "seasonId": 2026,
                            "scoringPeriodId": 14,
                            "statSourceId": 0,
                            "statSplitTypeId": 1,
                            "appliedTotal": 0.0,
                            "externalId": "401999",
                        },
                        {
                            "seasonId": 2026,
                            "scoringPeriodId": 14,
                            "statSourceId": 1,
                            "statSplitTypeId": 1,
                            "appliedTotal": 24.8,
                        },
                    ],
                    inj="OUT",
                ),
                # Low projection (< 5.0) -> must be excluded
                _mk_player(
                    4,
                    "Low Proj",
                    2,
                    [
                        {
                            "seasonId": 2026,
                            "scoringPeriodId": 14,
                            "statSourceId": 0,
                            "statSplitTypeId": 1,
                            "appliedTotal": 15.0,
                        },
                        {
                            "seasonId": 2026,
                            "scoringPeriodId": 14,
                            "statSourceId": 1,
                            "statSplitTypeId": 1,
                            "appliedTotal": 4.9,
                        },
                    ],
                ),
                # Unplayed empty 0.0 placeholder (no stats/appliedStats/externalId) -> excluded
                _mk_player(
                    5,
                    "Unplayed Zero",
                    4,
                    [
                        {
                            "seasonId": 2026,
                            "scoringPeriodId": 14,
                            "statSourceId": 0,
                            "statSplitTypeId": 1,
                            "appliedTotal": 0.0,
                        },
                        {
                            "seasonId": 2026,
                            "scoringPeriodId": 14,
                            "statSourceId": 1,
                            "statSplitTypeId": 1,
                            "appliedTotal": 14.0,
                        },
                    ],
                ),
                # Wrong season & split=0 -> excluded
                _mk_player(
                    6,
                    "Season Split",
                    13,
                    [
                        {
                            "seasonId": 2025,
                            "scoringPeriodId": 14,
                            "statSourceId": 0,
                            "statSplitTypeId": 1,
                            "appliedTotal": 40.0,
                        },
                        {
                            "seasonId": 2026,
                            "scoringPeriodId": 14,
                            "statSourceId": 0,
                            "statSplitTypeId": 0,
                            "appliedTotal": 40.0,
                        },
                        {
                            "seasonId": 2026,
                            "scoringPeriodId": 14,
                            "statSourceId": 1,
                            "statSplitTypeId": 1,
                            "appliedTotal": 10.0,
                        },
                    ],
                ),
            ]
            # Add 6 more Boom players to verify default 6v6 limit
            for idx in range(7, 13):
                entries.append(
                    _mk_player(
                        idx,
                        f"Extra Boom {idx}",
                        13,
                        [
                            {
                                "seasonId": 2026,
                                "scoringPeriodId": 14,
                                "statSourceId": 0,
                                "statSplitTypeId": 1,
                                "appliedTotal": 20.0 + idx,
                            },
                            {
                                "seasonId": 2026,
                                "scoringPeriodId": 14,
                                "statSourceId": 1,
                                "statSplitTypeId": 1,
                                "appliedTotal": 10.0,
                            },
                        ],
                    )
                )
            payload = {"teams": [{"id": 1, "abbrev": "T1", "roster": {"entries": entries}}]}
            res = sync_friend_report(
                payload,
                league,
                root / "espn_2026w14_x_20261215T000000Z.json",
                root,
                dry_run=False,
            )
            self.assertEqual(res["status"], "BUILT")
            self.assertEqual(len(res["boom"]), 6)
            self.assertEqual(res["bust"], ["Bears D/ST"])
            md = (data_dir / "friend-report.json").read_text(encoding="utf-8")
            self.assertIn("**-0.5**", md)
            self.assertIn("-19.0", md)
            self.assertNotIn("Injured Zero", md)
            self.assertNotIn("Low Proj", md)
            self.assertNotIn("Unplayed Zero", md)
            self.assertNotIn("Season Split", md)

    def test_report_full_rounds_to_displayed_tenths_and_sorts_slot_starters(self) -> None:
        league = {
            "teams": [
                {
                    "id": 1,
                    "name": "AwayTeam",
                    "abbrev": "AWY",
                    "roster": [
                        {
                            "group": "starter",
                            "slot": "RB",
                            "name": "RB Low",
                            "position": "RB",
                            "points": None,
                            "projected": 10.0,
                        },
                        {
                            "group": "starter",
                            "slot": "RB",
                            "name": "RB High",
                            "position": "RB",
                            "points": None,
                            "projected": 22.0,
                        },
                    ],
                },
                {
                    "id": 2,
                    "name": "HomeTeam",
                    "abbrev": "HME",
                    "roster": [
                        {
                            "group": "starter",
                            "slot": "RB",
                            "name": "Home RB1",
                            "position": "RB",
                            "points": None,
                            "projected": 20.0,
                        }
                    ],
                },
            ],
            "matchups": [
                {
                    "id": 1,
                    "sides": {
                        "away": {"teamId": 1, "points": 0.0, "projected": 245.03},
                        "home": {"teamId": 2, "points": 0.0, "projected": 262.78},
                    },
                    "winProbability": {"home": 0.54},
                }
            ],
        }
        matrix_md = "\n".join(render_matchups_section(league))
        # Displayed: 245.0 vs 262.8 -> diff must be +17.8分 (not +17.7分)
        self.assertIn("(+17.8分)", matrix_md)
        duels_md = "\n".join(render_duels_section(league, {"rosterSlots": ["RB", "RB"]}))
        # RB High (22.0) pairs first against Home RB1 (20.0) -> AWY (+2.0)
        self.assertIn("RB High", duels_md)
        self.assertIn("(+2.0)", duels_md)

    def test_sync_projection_live_uses_pregame_baseline_and_repairs_stale_delta(self) -> None:
        # Scenario: mid-game snapshot was 269.31 (producing stale -7.67 vs 261.64),
        # while pregame totalProjectedPoints was 258.28 -> true change is +3.36.
        side_dst = {
            "points": 49.05,
            "projected": 261.64,
            "projectionChange": {
                "delta": -7.67,
                "previous": 269.31,
                "baselineAt": "2026-12-16T07:30:08Z",
            },
        }
        side_src = {
            "totalProjectedPoints": 258.28,
            "totalProjectedPointsLive": 261.64,
        }
        sync_projection(side_dst, side_src, {}, "2026-12-18T03:55:00Z", is_final=False)
        self.assertEqual(side_dst["projected"], 261.64)
        self.assertEqual(
            side_dst["projectionChange"],
            {"delta": 3.36, "previous": 258.28, "baselineAt": None},
        )
        # Subsequent identical sync does not mutate (NO_CHANGE idempotent)
        snapshot = copy.deepcopy(side_dst)
        sync_projection(side_dst, side_src, {}, "2026-12-18T04:55:00Z", is_final=False)
        self.assertEqual(side_dst, snapshot)

    def test_rebuild_matchup_populates_projection_change_from_pregame(self) -> None:
        src = {
            "id": 116,
            "winner": "UNDECIDED",
            "playoffTierType": "WINNERS_BRACKET",
            "away": {
                "teamId": 14,
                "pointsByScoringPeriod": {"15": 49.05},
                "totalProjectedPoints": 258.28,
                "totalProjectedPointsLive": 261.64,
                "winProbability": 0.47,
            },
            "home": {
                "teamId": 10,
                "pointsByScoringPeriod": {"15": 41.14},
                "totalProjectedPoints": 260.34,
                "totalProjectedPointsLive": 272.07,
                "winProbability": 0.53,
            },
        }
        rebuilt = rebuild_matchup(src, 15, datetime.now(UTC))
        self.assertEqual(rebuilt["sides"]["away"]["projected"], 261.64)
        self.assertEqual(
            rebuilt["sides"]["away"]["projectionChange"],
            {"delta": 3.36, "previous": 258.28, "baselineAt": None},
        )
        self.assertEqual(
            rebuilt["sides"]["home"]["projectionChange"],
            {"delta": 11.73, "previous": 260.34, "baselineAt": None},
        )

    def test_bye_player_projection_zeroed_and_side_points_fallback(self) -> None:
        espn_team = {
            "roster": {
                "entries": [
                    {
                        "lineupSlotId": 0,
                        "playerPoolEntry": {
                            "player": {
                                "id": 301,
                                "fullName": "Bye QB",
                                "defaultPositionId": 1,
                                "proTeamId": 12,  # KC
                                "stats": [],
                            }
                        },
                    }
                ]
            }
        }
        base_team = {"roster": [{"id": 301, "name": "Bye QB", "projected": 22.5, "nflTeam": "KC"}]}
        roster = build_roster(espn_team, base_team, 10, cross_week=False, byes={"KC"})
        self.assertEqual(roster[0]["projected"], 0)

        self.assertEqual(
            extract_side_points({"totalPointsLive": 145.67, "totalPoints": 0.0}, 15), 145.67
        )
        self.assertEqual(
            extract_side_points(
                {"pointsByScoringPeriod": {"15": 12.3}, "totalPointsLive": 99.0}, 15
            ),
            12.3,
        )
        self.assertIsNone(extract_side_points({"pointsByScoringPeriod": {}}, 15))

    def test_report_full_standings_pf_pa_tenths_and_final_matchup_verdict(self) -> None:
        league = {
            "teams": [
                {
                    "id": 1,
                    "rank": 1,
                    "name": "Fatking",
                    "abbrev": "fat",
                    "wins": 10,
                    "losses": 4,
                    "ties": 0,
                    "pointsFor": 3557.24,
                    "pointsAgainst": 3328.97,
                },
                {
                    "id": 2,
                    "rank": 2,
                    "name": "Rival",
                    "abbrev": "RVL",
                    "wins": 8,
                    "losses": 6,
                    "ties": 0,
                    "pointsFor": 3000.0,
                    "pointsAgainst": 2900.0,
                },
            ],
            "matchups": [
                {
                    "id": 1,
                    "status": "final",
                    "winner": "HOME",
                    "sides": {
                        "away": {"teamId": 2, "points": 210.44, "projected": 240.0},
                        "home": {"teamId": 1, "points": 225.56, "projected": 215.0},
                    },
                    "winProbability": {"home": 1.0},
                }
            ],
        }
        standings_md = "\n".join(render_standings_section(league))
        # 3557.2 - 3329.0 = +228.2 (not +228.3)
        self.assertIn("**3557.2** / 3329.0 (+228.2)", standings_md)
        matrix_md = "\n".join(render_matchups_section(league))
        # Final matchup shows actual winner & actual margin (225.6 - 210.4 = +15.2)
        self.assertIn("🏆 **fat** (+15.2分)", matrix_md)

    def test_assess_side_excludes_free_agent_from_missing_blocks(self) -> None:
        espn_team = {
            "roster": {
                "entries": [
                    {
                        "lineupSlotId": 0,
                        "playerPoolEntry": {
                            "player": {
                                "id": 1001,
                                "fullName": "Real QB",
                                "proTeamId": 12,
                                "stats": [
                                    {
                                        "scoringPeriodId": 15,
                                        "statSourceId": 0,
                                        "statSplitTypeId": 1,
                                        "appliedTotal": 10.0,
                                    }
                                ],
                            }
                        },
                    },
                    {
                        "lineupSlotId": 4,
                        "playerPoolEntry": {
                            "player": {
                                "id": 3886598,
                                "fullName": "Jauan Jennings",
                                "proTeamId": 0,
                                "stats": [],
                            }
                        },
                    },
                ]
            }
        }
        info = assess_side({"totalPointsLive": 15.0}, espn_team, 15, byes=set())
        self.assertEqual(info["missingBlocks"], [])
        self.assertEqual(info["state"], "inconsistent")

    def test_same_week_pairing_swap_and_bye_transition(self) -> None:
        week = self.baseline["week"]
        byes = load_byes(REPO_ROOT, week)
        base = copy.deepcopy(self.baseline)
        two_sided = [
            m
            for m in base["matchups"]
            if isinstance((m.get("sides") or {}).get("home"), dict)
            and isinstance((m.get("sides") or {}).get("away"), dict)
        ]
        bye_matches = [
            m
            for m in base["matchups"]
            if (m.get("sides") or {}).get("home") is None
            or (m.get("sides") or {}).get("away") is None
        ]
        self.assertGreaterEqual(len(two_sided), 3)
        self.assertGreaterEqual(len(bye_matches), 1)
        m_a, m_b, m_keep = two_sided[0], two_sided[1], two_sided[2]
        m_bye = bye_matches[0]

        for m in (m_a, m_b, m_keep):
            m["winTrend"] = {"latestObservedAt": "2026-12-20T00:00:00Z", "points": []}

        payload = rc._fake_payload(base, week)
        sched_by_id = {s["id"]: s for s in payload["schedule"] if s["matchupPeriodId"] == week}

        # Swap away teams between m_a and m_b on same matchup IDs
        old_a_away = m_a["sides"]["away"]["teamId"]
        old_b_away = m_b["sides"]["away"]["teamId"]
        sched_by_id[m_a["id"]]["away"], sched_by_id[m_b["id"]]["away"] = (
            sched_by_id[m_b["id"]]["away"],
            sched_by_id[m_a["id"]]["away"],
        )

        # Rotate m_a's away team (old_b_away) into m_bye's missing slot so m_a becomes BYE and m_bye becomes 2-sided
        bye_missing_side = "away" if m_bye["sides"].get("away") is None else "home"
        bye_present_side = "home" if bye_missing_side == "away" else "away"
        sched_by_id[m_a["id"]]["away"], sched_by_id[m_bye["id"]][bye_missing_side] = (
            sched_by_id[m_bye["id"]].get(bye_missing_side),
            sched_by_id[m_a["id"]]["away"],
        )
        self.assertIsNone(sched_by_id[m_a["id"]]["away"])
        self.assertIsNotNone(sched_by_id[m_bye["id"]][bye_missing_side])
        self.assertIsNotNone(sched_by_id[m_bye["id"]][bye_present_side])

        verdicts = assess_matchups(payload, base, week, byes, cross_week=False)
        verdict_by_id = {v["id"]: v for v in verdicts}
        built = build_league(payload, base, week, "B", verdict_by_id, cross_week=False)
        self.assertIsNone(validate(built, base, week, cross_week=False))
        self.assertTrue(substantive_changed(base, built))

        built_by_id = {m["id"]: m for m in built["matchups"]}
        self.assertIsNone(built_by_id[m_a["id"]]["sides"]["away"])
        self.assertEqual(built_by_id[m_b["id"]]["sides"]["away"]["teamId"], old_a_away)
        self.assertEqual(built_by_id[m_bye["id"]]["sides"][bye_missing_side]["teamId"], old_b_away)

        # Changed matchups strip stale winTrend; unchanged matchup preserves winTrend
        self.assertNotIn("winTrend", built_by_id[m_a["id"]])
        self.assertNotIn("winTrend", built_by_id[m_b["id"]])
        self.assertEqual(built_by_id[m_keep["id"]].get("winTrend"), m_keep["winTrend"])

        # Diff report includes teamId change
        lines = diff_report(base, built)
        self.assertTrue(
            any(f"matchups[{m_b['id']}].sides.away.teamId:" in ln for ln in lines),
            lines,
        )

        # Immediate re-sync with same payload is NO_CHANGE
        built_again = build_league(
            payload, copy.deepcopy(built), week, "B", verdict_by_id, cross_week=False
        )
        self.assertFalse(substantive_changed(built, built_again))

    def test_same_week_rekeyed_playoff_matchup_ids(self) -> None:
        week = self.baseline["week"]
        byes = load_byes(REPO_ROOT, week)
        base = copy.deepcopy(self.baseline)
        payload = rc._fake_payload(base, week)
        for item in payload["schedule"]:
            if item["matchupPeriodId"] == week:
                item["id"] = item["id"] + 1000
                item["playoffTierType"] = "LOSERS_CONSOLATION_LADDER"

        verdicts = assess_matchups(payload, base, week, byes, cross_week=False)
        verdict_by_id = {v["id"]: v for v in verdicts}
        built = build_league(payload, base, week, "B", verdict_by_id, cross_week=False)
        self.assertIsNone(validate(built, base, week, cross_week=False))
        self.assertEqual(
            sorted(m["id"] for m in built["matchups"]),
            sorted(m["id"] + 1000 for m in base["matchups"]),
        )

    def test_validate_rejects_duplicate_team_same_week(self) -> None:
        week = self.baseline["week"]
        base = copy.deepcopy(self.baseline)
        dup = copy.deepcopy(base)
        two_sided = [
            m
            for m in dup["matchups"]
            if isinstance((m.get("sides") or {}).get("home"), dict)
            and isinstance((m.get("sides") or {}).get("away"), dict)
        ]
        dup_tid = two_sided[0]["sides"]["home"]["teamId"]
        two_sided[1]["sides"]["away"]["teamId"] = dup_tid
        err = validate(dup, base, week, cross_week=False)
        self.assertIsNotNone(err)
        self.assertIn("重复", str(err))


if __name__ == "__main__":
    unittest.main()
