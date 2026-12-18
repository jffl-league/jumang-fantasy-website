import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from src.common.config import REPO_ROOT
from src.pbp import nflverse, pbp_export, refresh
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

    def test_rebuild_baseline_resolves_idp_and_ignores_unplayed_zero_block(self) -> None:
        base = {"teams": [{"id": 1, "roster": []}]}
        raw = {
            "teams": [
                {
                    "id": 1,
                    "roster": {
                        "entries": [
                            {
                                "lineupSlotId": 14,
                                "playerPoolEntry": {
                                    "player": {
                                        "id": 201,
                                        "fullName": "Safety Star",
                                        "defaultPositionId": 13,
                                        "eligibleSlots": [13, 14, 15, 20, 21],
                                        "proTeamId": 12,
                                        "injuryStatus": "NORMAL",
                                        "stats": [
                                            {
                                                "seasonId": 2025,
                                                "scoringPeriodId": 15,
                                                "statSplitTypeId": 1,
                                                "statSourceId": 0,
                                                "appliedTotal": 99.0,
                                            },
                                            {
                                                "seasonId": 2026,
                                                "scoringPeriodId": 15,
                                                "statSplitTypeId": 1,
                                                "statSourceId": 0,
                                                "appliedTotal": 0.0,
                                            },
                                            {
                                                "seasonId": 2026,
                                                "scoringPeriodId": 15,
                                                "statSplitTypeId": 1,
                                                "statSourceId": 1,
                                                "appliedTotal": 14.5,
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
        rebuilt, _pe = rebuild_baseline(raw, base, 2026, 15)
        entry = rebuilt["teams"][0]["roster"][0]
        self.assertEqual(entry["position"], "S")
        self.assertIsNone(entry["points"])
        self.assertEqual(entry["projected"], 14.5)

    def test_pbp_export_consolidated_and_legacy_dir_removed(self) -> None:
        self.assertTrue(callable(getattr(pbp_export, "export", None)))
        self.assertFalse((REPO_ROOT / "_s5_check").exists())

    def test_nflverse_headers_and_direct_fallback_on_rate_limit(self) -> None:
        self.assertEqual(
            nflverse._api_headers("application/json", "tok123")["Authorization"], "Bearer tok123"
        )
        self.assertNotIn("Authorization", nflverse._api_headers("application/json", ""))

        body = b"parquet-payload-bytes"
        body_sha = hashlib.sha256(body).hexdigest()

        class _FakeResp:
            def __init__(self, status_code: int, content: bytes = b"", headers=None) -> None:
                self.status_code = status_code
                self._content = content
                self.headers = headers or {}

            def raise_for_status(self) -> None:
                if self.status_code >= 400:
                    raise RuntimeError(f"HTTP {self.status_code}")

            def iter_content(self, _size: int):
                yield self._content

        class _FakeSession:
            def __init__(self) -> None:
                self.urls: list[str] = []

            def get(self, url: str, **_kw):
                self.urls.append(url)
                if "api.github.com" in url:
                    return _FakeResp(403)
                if "releases/download" in url:
                    return _FakeResp(200, body, {"Content-Length": str(len(body))})
                raise AssertionError(f"unexpected url: {url}")

        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "games.parquet"
            sess = _FakeSession()
            with contextlib.redirect_stdout(io.StringIO()):
                first = nflverse.download_asset(sess, "schedules", "games.parquet", dest)
                self.assertTrue(first)
                self.assertEqual(dest.read_bytes(), body)
                self.assertEqual(hashlib.sha256(dest.read_bytes()).hexdigest(), body_sha)
                second = nflverse.download_asset(sess, "schedules", "games.parquet", dest)
                self.assertFalse(second)
            self.assertEqual(len(sess.urls), 4)

    def test_ensure_parquet_redacts_token_on_cache_fallback(self) -> None:
        secret_tok = "ghp_secretTokenValue123"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = root / nflverse.CACHE_DIR
            cache.mkdir(parents=True)
            for name in ("play_by_play_2026.parquet", "games.parquet", "players.parquet"):
                (cache / name).write_bytes(b"cached-parquet")

            class _ErrSession:
                def get(self, *_a, **_kw):
                    raise OSError(f"boom using {secret_tok}")

            fake_requests = types.SimpleNamespace(Session=_ErrSession)
            with (
                mock.patch.dict(
                    os.environ, {"GITHUB_TOKEN": secret_tok, "GH_TOKEN": ""}, clear=False
                ),
                mock.patch.dict(sys.modules, {"requests": fake_requests}),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                _paths, changed, meta = nflverse.ensure_parquet(root, 2026, False)
            self.assertFalse(any(changed.values()))
            self.assertTrue(meta["_cacheFallback"])
            self.assertNotIn(secret_tok, meta["_cacheFallbackReason"])
            self.assertIn("[REDACTED]", meta["_cacheFallbackReason"])

    def test_format_curve_windows_and_snapshot_has_windows(self) -> None:
        raw_windows = [
            {
                "label": "周四夜赛",
                "x0": 0.025,
                "x1": 0.25,
                "away_score": 23.94,
                "home_score": 15.64,
                "away_starters": 2,
                "home_starters": 1,
                "is_pending": False,
                "is_live": False,
            },
            {
                "label": "无效窗口",
                "x0": 0.5,
                "x1": 0.5,
                "away_score": 0.0,
                "home_score": 0.0,
                "away_starters": 0,
                "home_starters": 0,
                "is_pending": True,
                "is_live": False,
            },
            {
                "label": "周一夜赛",
                "x0": 0.85,
                "x1": 1.0,
                "away_score": 23.94,
                "home_score": 15.64,
                "away_starters": 1,
                "home_starters": 2,
                "is_pending": True,
                "is_live": True,
            },
        ]
        formatted = pbp_export.format_curve_windows(raw_windows)
        self.assertEqual(len(formatted), 2)
        self.assertEqual(
            formatted[0],
            {
                "label": "周四夜赛",
                "x0": 0.025,
                "x1": 0.25,
                "awayScore": 23.94,
                "homeScore": 15.64,
                "awayStarters": 2,
                "homeStarters": 1,
                "pending": False,
                "live": False,
            },
        )
        self.assertEqual(formatted[1]["pending"], True)
        self.assertEqual(formatted[1]["live"], True)

        self.assertFalse(refresh.snapshot_has_windows({"matchups": []}))
        self.assertFalse(refresh.snapshot_has_windows({"matchups": [{"id": 105, "pbpCurve": {}}]}))
        self.assertFalse(
            refresh.snapshot_has_windows(
                {
                    "matchups": [
                        {"id": 105, "pbpCurve": {"windows": formatted}},
                        {"id": 106, "pbpCurve": {"windows": []}},
                    ]
                }
            )
        )
        self.assertTrue(
            refresh.snapshot_has_windows(
                {"matchups": [{"id": 105, "pbpCurve": {"windows": formatted}}]}
            )
        )

        self.assertEqual(
            refresh.two_sided_matchup_ids(
                {
                    "matchups": [
                        {"id": 201, "sides": {"home": {"teamId": 1}, "away": None}},
                        {"id": 202, "sides": {"home": {"teamId": 4}, "away": {"teamId": 5}}},
                        {"id": 203, "sides": {"home": None, "away": {"teamId": 6}}},
                    ]
                }
            ),
            [202],
        )

    def test_fantasy_impact_role_distinguishes_defender_from_offense(self) -> None:
        cases = [
            ("D.Everette Q4 单人擒抱", "defender"),
            ("D.Everette Q4 联合擒抱", "defender"),
            ("D.Greenlaw Q2 传球破坏", "defender"),
            ("J.Hines-Allen Q1 独享擒杀", "defender"),
            ("C.Stroud Q2 15码传球", "passer"),
            ("C.Stroud Q2 传球被抄截", "passer"),
            ("C.Stroud Q2 被擒杀", "passer"),
            ("J.Meyers Q4 10码接球", "receiver"),
            ("J.Warren Q4 8码冲球", "rusher"),
            ("J.Bates Q3 42码FG命中", "kicker"),
        ]
        for label, expected in cases:
            with self.subTest(label=label):
                self.assertEqual(pbp_export._fantasy_impact_role(label), expected)

    def test_jump_event_labels_for_idp_tackle_pd_and_turnover_td(self) -> None:
        self.assertEqual(
            pbp_export._build_non_td_jump_label(
                "D.Everette",
                "defender",
                "D.Everette Q4 单人擒抱",
                {"ptype": "run", "yards": 8},
                named_def="",
                def_short="",
                passer_l="",
                receiver_l="",
                rusher_l="T.Etienne",
                nfl_ev="JAX",
            ),
            "D.Everette 单人擒抱 T.Etienne",
        )
        self.assertEqual(
            pbp_export._build_non_td_jump_label(
                "D.Everette",
                "defender",
                "D.Everette Q4 单人擒抱",
                {"ptype": "pass", "comp": True, "yards": 12},
                named_def="",
                def_short="",
                passer_l="T.Lawrence",
                receiver_l="B.Thomas",
                rusher_l="",
                nfl_ev="JAX",
            ),
            "D.Everette 单人擒抱 B.Thomas",
        )
        self.assertEqual(
            pbp_export._build_non_td_jump_label(
                "D.Greenlaw",
                "defender",
                "D.Greenlaw Q2 传球破坏",
                {"ptype": "pass", "comp": False, "yards": 0},
                named_def="",
                def_short="",
                passer_l="M.Stafford",
                receiver_l="T.Higbee",
                rusher_l="",
                nfl_ev="LAR",
            ),
            "D.Greenlaw 破坏传球（目标 T.Higbee）",
        )
        lbl_fum, imp_fum = pbp_export._build_td_jump_label(
            "P.Mahomes",
            "other",
            -2.0,
            "P.Mahomes Q4 掉球失误",
            {"td": True, "pass_td": False, "rush_td": False, "fumble_lost": True},
        )
        self.assertEqual(lbl_fum, "P.Mahomes 掉球被回攻达阵")
        self.assertEqual(imp_fum, -1)

        lbl_p6, imp_p6 = pbp_export._build_td_jump_label(
            "J.Battle",
            "defender",
            10.0,
            "J.Battle Q3 Pick-6抄截TD",
            {"td": True, "pass_td": False, "rush_td": False, "int": True},
        )
        self.assertEqual(lbl_p6, "J.Battle 抄截回攻达阵")
        self.assertEqual(imp_p6, 1)

    def test_simulate_matchup_idp_jump_event_end_to_end(self) -> None:
        pit_tid = pbp_export.resolve_nfl_pro_team_id("PIT")
        jax_tid = pbp_export.resolve_nfl_pro_team_id("JAX")
        assert pit_tid is not None and jax_tid is not None
        kickoff = 1797124500.0
        gid = "2026_14_PIT_JAX"
        week_pbp = {
            "season": 2026,
            "week": 14,
            "watermark": "test",
            "games": {
                gid: {
                    "game_id": gid,
                    "away_pro_tid": pit_tid,
                    "home_pro_tid": jax_tid,
                    "away_abbrev": "PIT",
                    "home_abbrev": "JAX",
                    "kickoff_ts": kickoff,
                    "end_ts": kickoff + 11580.0,
                    "is_completed": True,
                    "has_pbp": True,
                }
            },
            "plays": [
                {
                    "game_id": gid,
                    "play_id": 100,
                    "wall_ts": kickoff + 600.0,
                    "qtr": 1,
                    "progress": 0.1,
                    "pos_tid": jax_tid,
                    "def_tid": pit_tid,
                    "ptype": "run",
                    "yards": 8.0,
                    "pos_cum_yds": 8.0,
                    "pos_live_pts": 0.0,
                    "def_live_pts": 0.0,
                    "passer_espn": None,
                    "passer_name": "",
                    "rusher_espn": None,
                    "rusher_name": "T.Etienne",
                    "receiver_espn": None,
                    "receiver_name": "",
                    "def_team": "PIT",
                    "comp": False,
                    "sack": False,
                    "scramble": False,
                    "int": False,
                    "fumble": False,
                    "fumble_lost": False,
                    "td": False,
                    "pass_td": False,
                    "rush_td": False,
                    "two_pt": False,
                    "two_pt_good": False,
                    "safety": False,
                    "blocked": False,
                    "fg_dist": 0,
                    "fg_good": False,
                    "xp_good": False,
                    "def_tokens": [("d", "everette")],
                },
                {
                    "game_id": gid,
                    "play_id": 200,
                    "wall_ts": kickoff + 10500.0,
                    "qtr": 4,
                    "progress": 0.96,
                    "pos_tid": jax_tid,
                    "def_tid": pit_tid,
                    "ptype": "pass",
                    "yards": 0.0,
                    "pos_cum_yds": 8.0,
                    "pos_live_pts": 0.0,
                    "def_live_pts": 0.0,
                    "passer_espn": None,
                    "passer_name": "T.Lawrence",
                    "rusher_espn": None,
                    "rusher_name": "",
                    "receiver_espn": None,
                    "receiver_name": "B.Thomas",
                    "def_team": "PIT",
                    "comp": False,
                    "sack": False,
                    "scramble": False,
                    "int": False,
                    "fumble": False,
                    "fumble_lost": False,
                    "td": False,
                    "pass_td": False,
                    "rush_td": False,
                    "two_pt": False,
                    "two_pt_good": False,
                    "safety": False,
                    "blocked": False,
                    "fg_dist": 0,
                    "fg_good": False,
                    "xp_good": False,
                    "def_tokens": [("d", "everette")],
                },
            ],
        }
        matchups = [
            {
                "matchup_id": 106,
                "is_completed": True,
                "away_abbr": "AWY",
                "home_abbr": "HOM",
                "away_pregame_proj": 5.0,
                "home_pregame_proj": 5.0,
                "away_actual": 0.0,
                "home_actual": 4.0,
                "duels": [
                    {
                        "away_player": {
                            "id": 4431611,
                            "name": "Caleb Williams",
                            "slot": "QB",
                            "position": "QB",
                            "pro_team_id": jax_tid,
                            "proj": 5.0,
                            "actual": 0.0,
                            "has_played": True,
                        },
                        "home_player": {
                            "id": 4685327,
                            "name": "Daylen Everette",
                            "slot": "DB",
                            "position": "S",
                            "pro_team_id": pit_tid,
                            "proj": 5.0,
                            "actual": 4.0,
                            "has_played": True,
                        },
                    }
                ],
            }
        ]
        rules = {"Solo Tackle": 2.0, "Pass Defended": 2.0}
        trends = pbp_export.NflWinProbEvaluator.build_week_wp_trends(matchups, rules, week_pbp)
        assert trends is not None
        events = trends["matchups"]["106"]["jump_events"]
        self.assertEqual(len(events), 2)
        for ev in events:
            self.assertEqual(ev["subjectRole"], "defender")
            self.assertEqual(ev["nflTeam"], "PIT")
            self.assertNotIn("冲球", ev["label"])
            self.assertNotIn("接球", ev["label"])
            self.assertNotIn("传球未完成", ev["label"])
        self.assertEqual(events[0]["label"], "D.Everette 单人擒抱 T.Etienne")
        self.assertEqual(events[1]["label"], "D.Everette 破坏传球（目标 B.Thomas）")


if __name__ == "__main__":
    unittest.main()
