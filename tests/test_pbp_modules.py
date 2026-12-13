import json
import tempfile
import unittest
from pathlib import Path

from src.common.config import REPO_ROOT
from src.pbp import pbp_export
from src.pbp.baseline import content_hash, inherit_events, rebuild_baseline


class TestPbpModules(unittest.TestCase):
    def test_content_hash_ignores_timestamp_and_provenance_drift(self) -> None:
        base_snap = {
            "schemaVersion": 1,
            "season": 2026,
            "week": 14,
            "eventLabel": "AUTO",
            "generatedAt": "2026-12-11T07:00:00Z",
            "provenance": {"pbpRows": 168, "nflGameIds": ["2026_14_DAL_DET"], "rawSha256": "aaa"},
            "matchups": [
                {
                    "id": 105,
                    "pbpCurve": {
                        "computedAt": "2026-12-11T07:00:00Z",
                        "points": [{"t": 0.0, "homeScore": 0.0, "awayScore": 0.0}],
                    },
                    "projectionBaseline": {"asOf": "2026-12-11T07:00:00Z", "home": 100.0},
                }
            ],
        }
        drifted = json.loads(json.dumps(base_snap))
        drifted["generatedAt"] = "2026-12-11T09:00:00Z"
        drifted["provenance"]["rawSha256"] = "bbb"
        drifted["matchups"][0]["pbpCurve"]["computedAt"] = "2026-12-11T09:00:00Z"
        drifted["matchups"][0]["projectionBaseline"]["asOf"] = "2026-12-11T09:00:00Z"
        self.assertEqual(content_hash(base_snap), content_hash(drifted))

        changed = json.loads(json.dumps(base_snap))
        changed["matchups"][0]["pbpCurve"]["points"][0]["homeScore"] = 7.0
        self.assertNotEqual(content_hash(base_snap), content_hash(changed))

    def test_inherit_events_remaps_and_skips_correctly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            verified = {
                "season": 2026,
                "week": 14,
                "byMatchup": {
                    "105": [{"t": 0.14, "label": "TD", "category": "play"}],
                    "106": [{"t": 0.10, "label": "Fallback", "category": "play"}],
                },
            }
            (data_dir / "pbp-verified-events.json").write_text(
                json.dumps(verified), encoding="utf-8"
            )

            snap = {
                "season": 2026,
                "week": 14,
                "matchups": [
                    {
                        "id": 105,
                        "pbpCurve": {
                            "points": [{"t": 0.0}, {"t": 0.12}, {"t": 0.25}],
                            "jumpEvents": [],
                        },
                    },
                    {
                        "id": 106,
                        "pbpCurve": {
                            "points": [{"t": 0.0}, {"t": 0.2}],
                            "jumpEvents": [{"t": 0.2, "label": "Existing"}],
                        },
                    },
                ],
            }
            out = inherit_events(snap, data_dir)
            # Matchup 105 inherited and snapped to closest t=0.12 (index 1)
            je_105 = out["matchups"][0]["pbpCurve"]["jumpEvents"]
            self.assertEqual(len(je_105), 1)
            self.assertEqual(je_105[0]["pointIndex"], 1)
            self.assertEqual(je_105[0]["t"], 0.12)
            # Matchup 106 kept existing non-empty jumpEvents
            self.assertEqual(out["matchups"][1]["pbpCurve"]["jumpEvents"][0]["label"], "Existing")

            # Mismatched week skips inheritance cleanly
            snap_w15 = {
                "season": 2026,
                "week": 15,
                "matchups": [{"id": 105, "pbpCurve": {"points": [{"t": 0.0}], "jumpEvents": []}}],
            }
            out_w15 = inherit_events(snap_w15, data_dir)
            self.assertEqual(out_w15["matchups"][0]["pbpCurve"]["jumpEvents"], [])

    def test_rebuild_baseline_maps_slots_and_nfl_teams(self) -> None:
        base = {
            "teams": [
                {
                    "id": 1,
                    "roster": [{"id": 101, "nflTeam": "KC"}],
                }
            ]
        }
        raw = {
            "teams": [
                {
                    "id": 1,
                    "roster": {
                        "entries": [
                            {
                                "lineupSlotId": 20,
                                "playerPoolEntry": {
                                    "player": {
                                        "id": 101,
                                        "fullName": "Player One",
                                        "defaultPositionId": 1,
                                        "proTeamId": 12,
                                        "injuryStatus": "NORMAL",
                                        "stats": [
                                            {
                                                "scoringPeriodId": 14,
                                                "statSplitTypeId": 1,
                                                "statSourceId": 1,
                                                "appliedTotal": 18.5,
                                            },
                                            {
                                                "scoringPeriodId": 14,
                                                "statSplitTypeId": 1,
                                                "statSourceId": 0,
                                                "appliedTotal": 21.25,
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
        rebuilt, _pe = rebuild_baseline(raw, base, 2026, 14)
        self.assertEqual(rebuilt["matchupPeriod"], 14)
        entry = rebuilt["teams"][0]["roster"][0]
        self.assertEqual(entry["slot"], "Bench")
        self.assertEqual(entry["group"], "bench")
        self.assertEqual(entry["position"], "QB")
        self.assertEqual(entry["nflTeam"], "KC")
        self.assertEqual(entry["points"], 21.25)
        self.assertEqual(entry["projected"], 18.5)
        self.assertEqual(entry["injuryStatus"], "ACTIVE")

    def test_pbp_export_consolidated_and_legacy_dir_removed(self) -> None:
        self.assertTrue(callable(getattr(pbp_export, "export", None)))
        self.assertFalse((REPO_ROOT / "_s5_check").exists())


if __name__ == "__main__":
    unittest.main()
