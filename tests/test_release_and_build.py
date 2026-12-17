import copy
import json
import tempfile
import unittest
from pathlib import Path

from src.espn.checkpoints import resolve_week
from src.league import release_cli as rc
from src.league.builder import build_league, validate
from src.league.diff import diff_report, substantive_changed
from src.league.friend_report import sync_friend_report
from src.league.reconcile import assess_matchups, load_byes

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


if __name__ == "__main__":
    unittest.main()
