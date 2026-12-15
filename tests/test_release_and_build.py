import copy
import json
import tempfile
import unittest
from pathlib import Path

import build_league_from_raw as blr
import release_check as rc

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "preview-fusion" / "data"


class TestReleaseAndBuild(unittest.TestCase):
    baseline: dict

    @classmethod
    def setUpClass(cls) -> None:
        cls.baseline = json.loads((DATA_DIR / "league.json").read_text(encoding="utf-8"))

    def test_resolve_week_transitions(self) -> None:
        self.assertEqual(blr.resolve_week({"week": 14, "matchupPeriod": 15}, "F", 13), 13)
        # Checkpoint F freezes at current week even when ESPN advanced matchupPeriod
        self.assertEqual(
            blr.resolve_week({"week": 14, "matchupPeriod": 15, "phase": "current"}, "F"), 14
        )
        # Checkpoint A or closed phase advances to matchupPeriod
        self.assertEqual(
            blr.resolve_week({"week": 14, "matchupPeriod": 15, "phase": "current"}, "A"), 15
        )
        self.assertEqual(
            blr.resolve_week({"week": 14, "matchupPeriod": 15, "phase": "closed"}, "B"), 15
        )
        # Current phase non-A stays on current week
        self.assertEqual(
            blr.resolve_week({"week": 14, "matchupPeriod": 15, "phase": "current"}, "C"), 14
        )

    def test_release_check_verdicts_release_hold_and_partial(self) -> None:
        week = self.baseline["week"]
        byes = blr.load_byes(REPO_ROOT, week)
        mids = [m["id"] for m in self.baseline["matchups"]]
        target_id = mids[-1]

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
        byes = blr.load_byes(REPO_ROOT, week)
        payload = rc._fake_payload(self.baseline, week)
        verdicts = blr.assess_matchups(payload, self.baseline, week, byes)
        verdict_by_id = {v["id"]: v for v in verdicts}

        built = blr.build_league(payload, self.baseline, week, "B", verdict_by_id)
        self.assertIsNone(blr.validate(built, self.baseline, week))
        self.assertTrue(blr.substantive_changed(self.baseline, built))

        built_again = blr.build_league(payload, copy.deepcopy(built), week, "B", verdict_by_id)
        self.assertFalse(blr.substantive_changed(built, built_again))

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
            skip_res = blr.sync_friend_report(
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
            dry_res = blr.sync_friend_report(
                active_payload, self.baseline, payload_path, root, dry_run=True
            )
            self.assertEqual(dry_res["status"], "DRY_RUN")
            self.assertEqual(dry_res["boom"], ["Boom Player"])
            self.assertEqual(dry_res["bust"], ["Bust Player"])

            built_res = blr.sync_friend_report(
                active_payload, self.baseline, payload_path, root, dry_run=False
            )
            self.assertEqual(built_res["status"], "BUILT")
            self.assertEqual(built_res["sourceAsOf"], "2026-12-11T08:00:00Z")

            no_change_res = blr.sync_friend_report(
                active_payload, self.baseline, payload_path, root, dry_run=False
            )
            self.assertEqual(no_change_res["status"], "NO_CHANGE")

    def test_same_week_win_probability_refresh_idempotency_and_guards(self) -> None:
        week = self.baseline["week"]
        byes = blr.load_byes(REPO_ROOT, week)
        payload = rc._fake_payload(self.baseline, week)
        verdicts = blr.assess_matchups(payload, self.baseline, week, byes)
        verdict_by_id = {v["id"]: v for v in verdicts}
        mids = [m["id"] for m in self.baseline["matchups"]]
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

        built = blr.build_league(payload, self.baseline, week, "D", verdict_with_hold)
        target_base = next(m for m in self.baseline["matchups"] if m["id"] == target_id)
        target_built = next(m for m in built["matchups"] if m["id"] == target_id)
        self.assertEqual(target_built["winProbability"]["home"], 0.8765)
        self.assertEqual(target_built["winProbability"]["away"], 0.1235)
        self.assertNotEqual(
            target_built["winProbability"]["at"], target_base["winProbability"]["at"]
        )
        self.assertEqual(target_built["winProbability"]["source"], "ESPN winProbability")

        # Hold matchup keeps baseline winProbability unchanged
        hold_base = next(m for m in self.baseline["matchups"] if m["id"] == hold_id)
        hold_built = next(m for m in built["matchups"] if m["id"] == hold_id)
        self.assertEqual(hold_built["winProbability"], hold_base["winProbability"])

        diff_lines = blr.diff_report(self.baseline, built)
        self.assertTrue(
            any(f"matchups[{target_id}].winProbability:" in line for line in diff_lines)
        )
        self.assertFalse(any(f"matchups[{hold_id}].winProbability:" in line for line in diff_lines))

        # 2) Unchanged winProbability preserves `at` and remains NO_CHANGE (substantive_changed == False)
        built_again = blr.build_league(payload, copy.deepcopy(built), week, "D", verdict_with_hold)
        target_again = next(m for m in built_again["matchups"] if m["id"] == target_id)
        self.assertEqual(target_again["winProbability"]["at"], target_built["winProbability"]["at"])
        self.assertFalse(blr.substantive_changed(built, built_again))
        self.assertFalse(
            any("winProbability:" in line for line in blr.diff_report(built, built_again))
        )

        # 3) Missing or non-complementary ESPN winProbability keeps baseline winProbability
        bad_payload = copy.deepcopy(payload)
        for item in bad_payload["schedule"]:
            if item["id"] == target_id:
                item["home"]["winProbability"] = 0.8
                item["away"]["winProbability"] = 0.8
            elif item["id"] == hold_id:
                item["home"].pop("winProbability", None)
                item["away"].pop("winProbability", None)
        built_bad = blr.build_league(bad_payload, copy.deepcopy(built), week, "D", verdict_by_id)
        target_bad = next(m for m in built_bad["matchups"] if m["id"] == target_id)
        self.assertEqual(target_bad["winProbability"], target_built["winProbability"])


if __name__ == "__main__":
    unittest.main()
