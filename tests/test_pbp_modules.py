import argparse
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

import pandas as pd

from src.common.config import REPO_ROOT
from src.pbp import nflverse, pbp_export, refresh
from src.pbp.baseline import content_hash, inherit_events, rebuild_baseline
from src.pbp.play_scoring import _infer_starter_pro_tid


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
            err_buf = io.StringIO()
            with (
                mock.patch.dict(
                    os.environ, {"GITHUB_TOKEN": secret_tok, "GH_TOKEN": ""}, clear=False
                ),
                mock.patch.dict(sys.modules, {"requests": fake_requests}),
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(err_buf),
            ):
                _paths, changed, meta = nflverse.ensure_parquet(
                    root, 2026, False, sleep_fn=lambda _s: None
                )
            self.assertFalse(any(changed.values()))
            self.assertTrue(meta["_cacheFallback"])
            self.assertNotIn(secret_tok, meta["_cacheFallbackReason"])
            self.assertIn("[REDACTED]", meta["_cacheFallbackReason"])
            self.assertNotIn(secret_tok, err_buf.getvalue())
            self.assertIn("[REDACTED]", err_buf.getvalue())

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

    def test_rebuild_baseline_resolves_free_agent_pro_team_id_zero(self) -> None:
        base = {
            "teams": [
                {
                    "id": 1,
                    "roster": [
                        {"id": 301, "nflTeam": None},
                        {"id": 302, "nflTeam": "SF"},
                    ],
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
                                "lineupSlotId": 4,
                                "playerPoolEntry": {
                                    "player": {
                                        "id": 301,
                                        "fullName": "FA Starter No Proj",
                                        "defaultPositionId": 3,
                                        "proTeamId": 0,
                                        "injuryStatus": "NORMAL",
                                        "stats": [],
                                    }
                                },
                            },
                            {
                                "lineupSlotId": 20,
                                "playerPoolEntry": {
                                    "player": {
                                        "id": 302,
                                        "fullName": "FA Cut Stale Team",
                                        "defaultPositionId": 3,
                                        "proTeamId": 0,
                                        "injuryStatus": "NORMAL",
                                        "stats": [
                                            {
                                                "seasonId": 2026,
                                                "scoringPeriodId": 15,
                                                "statSplitTypeId": 1,
                                                "statSourceId": 1,
                                                "appliedTotal": 0.0,
                                            }
                                        ],
                                    }
                                },
                            },
                        ]
                    },
                }
            ]
        }
        rebuilt, _pe = rebuild_baseline(raw, base, 2026, 15)
        r0, r1 = rebuilt["teams"][0]["roster"]
        self.assertEqual(r0["nflTeam"], "FA")
        self.assertEqual(r0["projected"], 0.0)
        self.assertEqual(r1["nflTeam"], "FA")
        self.assertEqual(r1["projected"], 0.0)

    def test_infer_starter_pro_tid_guards_dst_mascot_fallback(self) -> None:
        self.assertIsNone(
            _infer_starter_pro_tid(
                {"id": 999001, "name": "Test Abrams", "position": "WR", "pro_team_id": None}
            )
        )
        self.assertEqual(
            _infer_starter_pro_tid(
                {"id": -16014, "name": "Rams D/ST", "position": "D/ST", "pro_team_id": None}
            ),
            14,
        )

    def test_pbp_export_allows_free_agent_starters_and_rejects_unknown_team(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pbp_path = root / "pbp.parquet"
            games_path = root / "games.parquet"
            players_path = root / "players.parquet"
            raw_path = root / "espn_raw.json"
            league_path = root / "league.json"
            out_path = root / "pbp-snapshot.json"

            pd.DataFrame(
                [
                    {
                        "season": 2026,
                        "week": 15,
                        "game_id": "2026_15_KC_BUF",
                        "play_id": 100,
                        "game_date": "2026-12-17",
                        "away_team": "KC",
                        "home_team": "BUF",
                        "posteam": "KC",
                        "defteam": "BUF",
                        "qtr": 1,
                        "game_seconds_remaining": 3200.0,
                        "play_type": "run",
                        "desc": "(10:00) P.Mahomes scrambles right end for 10 yards.",
                        "yards_gained": 10.0,
                        "complete_pass": 0,
                        "sack": 0,
                        "qb_scramble": 1,
                        "interception": 0,
                        "fumble": 0,
                        "fumble_lost": 0,
                        "touchdown": 0,
                        "pass_touchdown": 0,
                        "rush_touchdown": 0,
                        "two_point_attempt": 0,
                        "posteam_score": 0.0,
                        "defteam_score": 0.0,
                        "passer_player_id": None,
                        "passer_player_name": None,
                        "rusher_player_id": "00-0033873",
                        "rusher_player_name": "P.Mahomes",
                        "receiver_player_id": None,
                        "receiver_player_name": None,
                        "sack_player_name": None,
                        "half_sack_1_player_name": None,
                        "half_sack_2_player_name": None,
                        "interception_player_name": None,
                        "fumble_recovery_1_player_name": None,
                        "fumble_recovery_1_team": None,
                        "kicker_player_name": None,
                    }
                ]
            ).to_parquet(pbp_path, index=False)

            pd.DataFrame(
                [
                    {
                        "season": 2026,
                        "week": 15,
                        "game_id": "2026_15_KC_BUF",
                        "game_type": "REG",
                        "gameday": "2026-12-17",
                        "gametime": "20:15",
                        "weekday": "Thursday",
                        "away_team": "KC",
                        "home_team": "BUF",
                        "away_score": 24,
                        "home_score": 21,
                    }
                ]
            ).to_parquet(games_path, index=False)

            pd.DataFrame([{"gsis_id": "00-0033873", "espn_id": "3139477"}]).to_parquet(
                players_path, index=False
            )

            def _make_raw(fa_has_pred: bool = True) -> dict:
                fa_no_pred_stats = []
                fa_zero_pred_stats = [
                    {
                        "seasonId": 2026,
                        "scoringPeriodId": 15,
                        "statSplitTypeId": 1,
                        "statSourceId": 1,
                        "appliedTotal": 0.0,
                    }
                ]
                return {
                    "seasonId": 2026,
                    "scoringPeriodId": 15,
                    "id": 474092901,
                    "settings": {
                        "scoringSettings": {
                            "scoringItems": [
                                (
                                    {
                                        "statId": 24,
                                        "points": 0.1,
                                        "pointsOverrides": {"2": 0.12, "1": 0.1},
                                    }
                                    if sid == "24"
                                    else (
                                        {
                                            "statId": int(sid),
                                            "points": 2.0,
                                            "pointsOverrides": {"16": 1.0},
                                        }
                                        if sid in {"99", "95", "106", "96", "98", "97"}
                                        else {"statId": int(sid), "points": 0.0}
                                    )
                                )
                                for sid in pbp_export.STAT_MAPPING
                            ]
                        }
                    },
                    "teams": [
                        {
                            "id": 1,
                            "roster": {
                                "entries": [
                                    {
                                        "lineupSlotId": 0,
                                        "playerPoolEntry": {
                                            "player": {
                                                "id": 3139477,
                                                "fullName": "Patrick Mahomes",
                                                "defaultPositionId": 1,
                                                "proTeamId": 12,
                                                "injuryStatus": "NORMAL",
                                                "stats": [
                                                    {
                                                        "seasonId": 2026,
                                                        "scoringPeriodId": 15,
                                                        "statSplitTypeId": 1,
                                                        "statSourceId": 1,
                                                        "appliedTotal": 20.0,
                                                    },
                                                    {
                                                        "seasonId": 2026,
                                                        "scoringPeriodId": 15,
                                                        "statSplitTypeId": 1,
                                                        "statSourceId": 0,
                                                        "appliedTotal": 1.0,
                                                        "stats": {"24": 10.0},
                                                    },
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
                                                "defaultPositionId": 3,
                                                "proTeamId": 0,
                                                "injuryStatus": "NORMAL",
                                                "stats": fa_zero_pred_stats
                                                if fa_has_pred
                                                else fa_no_pred_stats,
                                            }
                                        },
                                    },
                                ]
                            },
                        },
                        {
                            "id": 2,
                            "roster": {
                                "entries": [
                                    {
                                        "lineupSlotId": 4,
                                        "playerPoolEntry": {
                                            "player": {
                                                "id": 999002,
                                                "fullName": "Test Abrams",
                                                "defaultPositionId": 3,
                                                "proTeamId": 0,
                                                "injuryStatus": "NORMAL",
                                                "stats": [],
                                            }
                                        },
                                    }
                                ]
                            },
                        },
                    ],
                }

            def _make_league(away_nfl_team: str = "FA", away_pro_id: int = 0) -> dict:
                return {
                    "schemaVersion": 1,
                    "leagueId": 474092901,
                    "season": 2026,
                    "week": 15,
                    "matchupPeriod": 15,
                    "syncedAt": "2026-12-18T10:28:43+00:00",
                    "teams": [
                        {
                            "id": 1,
                            "name": "Home Team",
                            "abbrev": "HOM",
                            "roster": [
                                {
                                    "id": 3139477,
                                    "name": "Patrick Mahomes",
                                    "slot": "QB",
                                    "slotId": 0,
                                    "position": "QB",
                                    "nflTeam": "KC",
                                    "proTeamId": 12,
                                    "group": "starter",
                                    "projected": 20.0,
                                    "points": 1.0,
                                    "injuryStatus": "ACTIVE",
                                },
                                {
                                    "id": 3886598,
                                    "name": "Jauan Jennings",
                                    "slot": "WR",
                                    "slotId": 4,
                                    "position": "WR",
                                    "nflTeam": "FA",
                                    "proTeamId": 0,
                                    "group": "starter",
                                    "projected": 0.0,
                                    "points": None,
                                    "injuryStatus": "ACTIVE",
                                },
                            ],
                        },
                        {
                            "id": 2,
                            "name": "Away Team",
                            "abbrev": "AWY",
                            "roster": [
                                {
                                    "id": 999002,
                                    "name": "Test Abrams",
                                    "slot": "WR",
                                    "slotId": 4,
                                    "position": "WR",
                                    "nflTeam": away_nfl_team,
                                    "proTeamId": away_pro_id,
                                    "group": "starter",
                                    "projected": 0.0,
                                    "points": None,
                                    "injuryStatus": "ACTIVE",
                                }
                            ],
                        },
                    ],
                    "matchups": [
                        {
                            "id": 116,
                            "sides": {
                                "home": {"teamId": 1, "points": 1.0, "projected": 20.0},
                                "away": {"teamId": 2, "points": 0.0, "projected": 0.0},
                            },
                            "winTrend": {"nodes": []},
                        }
                    ],
                }

            raw_path.write_text(json.dumps(_make_raw(fa_has_pred=True)), encoding="utf-8")
            league_path.write_text(json.dumps(_make_league()), encoding="utf-8")

            ns = argparse.Namespace(
                season=2026,
                week=15,
                tag="test-fa",
                league=str(league_path),
                pbp=str(pbp_path),
                espn_raw=str(raw_path),
                games=str(games_path),
                players=str(players_path),
                expected_league_sha256=pbp_export.sha256(league_path),
                output=str(out_path),
                event_label="AUTO",
                matchup_id=[116],
                generated_at="2026-12-18T10:30:00+00:00",
            )
            with contextlib.redirect_stdout(io.StringIO()):
                result = pbp_export.export(ns)
            self.assertEqual(len(result["matchups"]), 1)
            home_audit_names = [
                pl["name"] for pl in result["matchups"][0]["projectionBaseline"]["home"]["players"]
            ]
            self.assertIn("Jauan Jennings", home_audit_names)
            pts = result["matchups"][0]["pbpCurve"]["points"]
            self.assertAlmostEqual(pts[-1]["homeScore"], 1.0, places=6)
            self.assertAlmostEqual(pts[-1]["awayScore"], 0.0, places=6)
            self.assertTrue(out_path.is_file())
            self.assertTrue((root / "pbp-manifest.json").is_file())

            # Also succeeds when FA starter has no statSourceId=1 block at all
            raw_path.write_text(json.dumps(_make_raw(fa_has_pred=False)), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                result2 = pbp_export.export(ns)
            self.assertEqual(len(result2["matchups"]), 1)

            # Non-FA invalid NFL team abbreviation must still raise strictly
            raw_xyz = _make_raw(fa_has_pred=True)
            raw_xyz["teams"][1]["roster"]["entries"][0]["playerPoolEntry"]["player"]["stats"] = [
                {
                    "seasonId": 2026,
                    "scoringPeriodId": 15,
                    "statSplitTypeId": 1,
                    "statSourceId": 1,
                    "appliedTotal": 0.0,
                }
            ]
            raw_path.write_text(json.dumps(raw_xyz), encoding="utf-8")
            league_path.write_text(
                json.dumps(_make_league(away_nfl_team="XYZ", away_pro_id=99)),
                encoding="utf-8",
            )
            ns.expected_league_sha256 = pbp_export.sha256(league_path)
            with self.assertRaisesRegex(ValueError, "Unmapped NFL team: XYZ"):
                pbp_export.export(ns)

    def test_pbp_export_completed_dnp_and_zero_proj_missing_pred(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pbp_path = root / "pbp.parquet"
            games_path = root / "games.parquet"
            players_path = root / "players.parquet"
            raw_path = root / "espn_raw.json"
            league_path = root / "league.json"
            out_path = root / "pbp-snapshot.json"

            pd.DataFrame(
                [
                    {
                        "season": 2026,
                        "week": 15,
                        "game_id": "2026_15_KC_BUF",
                        "play_id": 100,
                        "game_date": "2026-12-17",
                        "away_team": "KC",
                        "home_team": "BUF",
                        "posteam": "KC",
                        "defteam": "BUF",
                        "qtr": 1,
                        "game_seconds_remaining": 3200.0,
                        "play_type": "run",
                        "desc": "(10:00) P.Mahomes scrambles right end for 10 yards.",
                        "yards_gained": 10.0,
                        "complete_pass": 0,
                        "sack": 0,
                        "qb_scramble": 1,
                        "interception": 0,
                        "fumble": 0,
                        "fumble_lost": 0,
                        "touchdown": 0,
                        "pass_touchdown": 0,
                        "rush_touchdown": 0,
                        "two_point_attempt": 0,
                        "posteam_score": 0.0,
                        "defteam_score": 0.0,
                        "passer_player_id": None,
                        "passer_player_name": None,
                        "rusher_player_id": "00-0033873",
                        "rusher_player_name": "P.Mahomes",
                        "receiver_player_id": None,
                        "receiver_player_name": None,
                        "sack_player_name": None,
                        "half_sack_1_player_name": None,
                        "half_sack_2_player_name": None,
                        "interception_player_name": None,
                        "fumble_recovery_1_player_name": None,
                        "fumble_recovery_1_team": None,
                        "kicker_player_name": None,
                    }
                ]
            ).to_parquet(pbp_path, index=False)

            pd.DataFrame(
                [
                    {
                        "season": 2026,
                        "week": 15,
                        "game_id": "2026_15_KC_BUF",
                        "game_type": "REG",
                        "gameday": "2026-12-17",
                        "gametime": "20:15",
                        "weekday": "Thursday",
                        "away_team": "KC",
                        "home_team": "BUF",
                        "away_score": 24,
                        "home_score": 21,
                    }
                ]
            ).to_parquet(games_path, index=False)

            pd.DataFrame([{"gsis_id": "00-0033873", "espn_id": "3139477"}]).to_parquet(
                players_path, index=False
            )

            scoring_items = [
                (
                    {
                        "statId": 24,
                        "points": 0.1,
                        "pointsOverrides": {"2": 0.12, "1": 0.1},
                    }
                    if sid == "24"
                    else (
                        {
                            "statId": int(sid),
                            "points": 2.0,
                            "pointsOverrides": {"16": 1.0},
                        }
                        if sid in {"99", "95", "106", "96", "98", "97"}
                        else {"statId": int(sid), "points": 0.0}
                    )
                )
                for sid in pbp_export.STAT_MAPPING
            ]

            def _make_raw(away_stats: list[dict], away_inj: str = "OUT") -> dict:
                return {
                    "seasonId": 2026,
                    "scoringPeriodId": 15,
                    "id": 474092901,
                    "settings": {"scoringSettings": {"scoringItems": scoring_items}},
                    "teams": [
                        {
                            "id": 1,
                            "roster": {
                                "entries": [
                                    {
                                        "lineupSlotId": 0,
                                        "playerPoolEntry": {
                                            "player": {
                                                "id": 3139477,
                                                "fullName": "Patrick Mahomes",
                                                "defaultPositionId": 1,
                                                "proTeamId": 12,
                                                "injuryStatus": "NORMAL",
                                                "stats": [
                                                    {
                                                        "seasonId": 2026,
                                                        "scoringPeriodId": 15,
                                                        "statSplitTypeId": 1,
                                                        "statSourceId": 1,
                                                        "appliedTotal": 20.0,
                                                    },
                                                    {
                                                        "seasonId": 2026,
                                                        "scoringPeriodId": 15,
                                                        "statSplitTypeId": 1,
                                                        "statSourceId": 0,
                                                        "appliedTotal": 1.0,
                                                        "stats": {"24": 10.0},
                                                    },
                                                ],
                                            }
                                        },
                                    },
                                    {
                                        "lineupSlotId": 4,
                                        "playerPoolEntry": {
                                            "player": {
                                                "id": 500001,
                                                "fullName": "Zero Block WR",
                                                "defaultPositionId": 3,
                                                "proTeamId": 2,
                                                "injuryStatus": "NORMAL",
                                                "stats": [
                                                    {
                                                        "seasonId": 2026,
                                                        "scoringPeriodId": 15,
                                                        "statSplitTypeId": 1,
                                                        "statSourceId": 0,
                                                        "appliedTotal": 0.0,
                                                    }
                                                ],
                                            }
                                        },
                                    },
                                ]
                            },
                        },
                        {
                            "id": 2,
                            "roster": {
                                "entries": [
                                    {
                                        "lineupSlotId": 2,
                                        "playerPoolEntry": {
                                            "player": {
                                                "id": 500002,
                                                "fullName": "Completed DNP RB",
                                                "defaultPositionId": 2,
                                                "proTeamId": 12,
                                                "injuryStatus": away_inj,
                                                "stats": away_stats,
                                            }
                                        },
                                    }
                                ]
                            },
                        },
                    ],
                }

            def _make_league(away_proj: float = 0.0, away_inj: str = "OUT") -> dict:
                return {
                    "schemaVersion": 1,
                    "leagueId": 474092901,
                    "season": 2026,
                    "week": 15,
                    "matchupPeriod": 15,
                    "syncedAt": "2026-12-18T10:28:43+00:00",
                    "teams": [
                        {
                            "id": 1,
                            "name": "Home Team",
                            "abbrev": "HOM",
                            "roster": [
                                {
                                    "id": 3139477,
                                    "name": "Patrick Mahomes",
                                    "slot": "QB",
                                    "slotId": 0,
                                    "position": "QB",
                                    "nflTeam": "KC",
                                    "proTeamId": 12,
                                    "group": "starter",
                                    "projected": 20.0,
                                    "points": 1.0,
                                    "injuryStatus": "ACTIVE",
                                },
                                {
                                    "id": 500001,
                                    "name": "Zero Block WR",
                                    "slot": "WR",
                                    "slotId": 4,
                                    "position": "WR",
                                    "nflTeam": "BUF",
                                    "proTeamId": 2,
                                    "group": "starter",
                                    "projected": 0.0,
                                    "points": None,
                                    "injuryStatus": "ACTIVE",
                                },
                            ],
                        },
                        {
                            "id": 2,
                            "name": "Away Team",
                            "abbrev": "AWY",
                            "roster": [
                                {
                                    "id": 500002,
                                    "name": "Completed DNP RB",
                                    "slot": "RB",
                                    "slotId": 2,
                                    "position": "RB",
                                    "nflTeam": "KC",
                                    "proTeamId": 12,
                                    "group": "starter",
                                    "projected": away_proj,
                                    "points": None,
                                    "injuryStatus": away_inj,
                                }
                            ],
                        },
                    ],
                    "matchups": [
                        {
                            "id": 117,
                            "sides": {
                                "home": {"teamId": 1, "points": 1.0, "projected": 20.0},
                                "away": {"teamId": 2, "points": 0.0, "projected": away_proj},
                            },
                            "winTrend": {"nodes": []},
                        }
                    ],
                }

            # Case 1: non-FA IR/OUT starter with no statSourceId=1 and no statSourceId=0,
            # plus ACTIVE starter with 0.0 empty actual block & no statSourceId=1 -> succeeds.
            raw_path.write_text(json.dumps(_make_raw(away_stats=[], away_inj="INJURY_RESERVE")))
            league_path.write_text(
                json.dumps(_make_league(away_proj=0.0, away_inj="INJURY_RESERVE")),
                encoding="utf-8",
            )
            ns = argparse.Namespace(
                season=2026,
                week=15,
                tag="test-dnp",
                league=str(league_path),
                pbp=str(pbp_path),
                espn_raw=str(raw_path),
                games=str(games_path),
                players=str(players_path),
                expected_league_sha256=pbp_export.sha256(league_path),
                output=str(out_path),
                event_label="AUTO",
                matchup_id=[117],
                generated_at="2026-12-18T10:30:00+00:00",
            )
            with contextlib.redirect_stdout(io.StringIO()):
                res = pbp_export.export(ns)
            self.assertEqual(len(res["matchups"]), 1)

            # Case 2: ACTIVE starter with proj > 0 in completed game missing actual block fails.
            raw_path.write_text(
                json.dumps(
                    _make_raw(
                        away_stats=[
                            {
                                "seasonId": 2026,
                                "scoringPeriodId": 15,
                                "statSplitTypeId": 1,
                                "statSourceId": 1,
                                "appliedTotal": 12.0,
                            }
                        ],
                        away_inj="NORMAL",
                    )
                ),
                encoding="utf-8",
            )
            league_path.write_text(
                json.dumps(_make_league(away_proj=12.0, away_inj="ACTIVE")),
                encoding="utf-8",
            )
            ns.expected_league_sha256 = pbp_export.sha256(league_path)
            with self.assertRaisesRegex(
                ValueError, "Missing actual statSourceId=0 for completed starter: Completed DNP RB"
            ):
                pbp_export.export(ns)

    def test_direct_download_etag_head_short_circuit_and_403_fast_path(self) -> None:
        class _FakeResp:
            def __init__(self, status_code: int, content: bytes = b"", headers=None) -> None:
                self.status_code = status_code
                self._content = content
                self.headers = headers or {}

            def raise_for_status(self) -> None:
                if self.status_code >= 400:
                    raise RuntimeError(f"HTTP {self.status_code}")

            def iter_content(self, _size: int):
                if self._content:
                    yield self._content

        class _FakeRateLimitedSession:
            def __init__(self) -> None:
                self.api_calls = 0
                self.head_calls: list[tuple[str, dict[str, str]]] = []
                self.direct_get_calls: list[tuple[str, dict[str, str]]] = []
                self.etag = '"v1"'
                self.payload = b"parquet-v1"
                self.use_304 = False

            def head(self, url: str, headers=None, **_kw):
                hdrs = dict(headers or {})
                self.head_calls.append((url, hdrs))
                if self.use_304 and hdrs.get("If-None-Match") == self.etag:
                    return _FakeResp(304)
                return _FakeResp(
                    200,
                    b"",
                    {"ETag": self.etag, "Content-Length": str(len(self.payload))},
                )

            def get(self, url: str, headers=None, **_kw):
                if "api.github.com" in url:
                    self.api_calls += 1
                    return _FakeResp(403)
                self.direct_get_calls.append((url, dict(headers or {})))
                return _FakeResp(
                    200,
                    self.payload,
                    {"ETag": self.etag, "Content-Length": str(len(self.payload))},
                )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sess1 = _FakeRateLimitedSession()
            with contextlib.redirect_stdout(io.StringIO()):
                paths1, changed1, _meta1 = nflverse.ensure_parquet(root, 2026, session=sess1)
            self.assertEqual(set(paths1.keys()), {"pbp", "games", "players"})
            self.assertTrue(all(changed1.values()))
            # First table hits 403 on api.github.com; remaining tables skip api.github.com
            self.assertEqual(sess1.api_calls, 1)
            self.assertEqual(len(sess1.direct_get_calls), 3)
            meta_file = root / nflverse.CACHE_DIR / nflverse.META_CACHE_FILE
            self.assertTrue(meta_file.is_file())

            # Second run with unchanged ETag: HEAD 200 matches -> zero GET downloads
            sess2 = _FakeRateLimitedSession()
            with contextlib.redirect_stdout(io.StringIO()):
                _paths2, changed2, meta2 = nflverse.ensure_parquet(root, 2026, session=sess2)
            self.assertFalse(any(changed2.values()))
            self.assertEqual(len(sess2.head_calls), 3)
            self.assertEqual(len(sess2.direct_get_calls), 0)
            self.assertEqual(meta2["pbp"]["status"], "cached")

            # Third run with 304 Not Modified: zero GET downloads
            sess3 = _FakeRateLimitedSession()
            sess3.use_304 = True
            with contextlib.redirect_stdout(io.StringIO()):
                _paths3, changed3, _meta3 = nflverse.ensure_parquet(root, 2026, session=sess3)
            self.assertFalse(any(changed3.values()))
            self.assertEqual(len(sess3.head_calls), 3)
            self.assertEqual(len(sess3.direct_get_calls), 0)

            # Fourth run with updated ETag: GET re-downloads new payload
            sess4 = _FakeRateLimitedSession()
            sess4.etag = '"v2"'
            sess4.payload = b"parquet-v2-updated"
            with contextlib.redirect_stdout(io.StringIO()):
                paths4, changed4, _meta4 = nflverse.ensure_parquet(root, 2026, session=sess4)
            self.assertTrue(all(changed4.values()))
            self.assertEqual(len(sess4.direct_get_calls), 3)
            self.assertEqual(paths4["pbp"].read_bytes(), b"parquet-v2-updated")

    def test_optional_table_404_cooldown_in_ensure_atlas_parquet(self) -> None:
        class _FakeResp:
            def __init__(self, status_code: int, payload=None, content: bytes = b"") -> None:
                self.status_code = status_code
                self._payload = payload
                self._content = content
                self.headers: dict[str, str] = {}

            def raise_for_status(self) -> None:
                if self.status_code >= 400:
                    raise RuntimeError(f"HTTP {self.status_code}")

            def json(self):
                return self._payload

            def iter_content(self, _size: int):
                if self._content:
                    yield self._content

        class _FakeSession:
            def __init__(self) -> None:
                self.part_probes = 0

            def get(self, url: str, **_kw):
                if "releases/tags/ftn_charting" in url:
                    self.part_probes += 1
                    return _FakeResp(
                        200, {"assets": [{"id": 1, "name": "ftn_charting_2025.parquet"}]}
                    )
                if "releases/tags/" in url:
                    tag = url.rsplit("/", 1)[-1]
                    assets_by_tag = {
                        "pbp": "play_by_play_2026.parquet",
                        "schedules": "games.parquet",
                        "players": "players.parquet",
                        "stats_player": "stats_player_week_2026.parquet",
                        "snap_counts": "snap_counts_2026.parquet",
                    }
                    return _FakeResp(
                        200, {"assets": [{"id": 10, "name": assets_by_tag[tag], "size": 4}]}
                    )
                if "releases/assets/" in url:
                    return _FakeResp(200, content=b"pq01")
                return _FakeResp(404)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sess1 = _FakeSession()
            with contextlib.redirect_stdout(io.StringIO()):
                _p1, _c1, m1 = nflverse.ensure_atlas_parquet(
                    root, 2026, session=sess1, now_fn=lambda: 1000.0
                )
            self.assertEqual(sess1.part_probes, 1)
            self.assertEqual(m1["ftn_charting"]["status"], "missing_upstream")

            # Within 12h cooldown: skips probing ftn_charting
            sess2 = _FakeSession()
            with contextlib.redirect_stdout(io.StringIO()):
                _p2, _c2, m2 = nflverse.ensure_atlas_parquet(
                    root, 2026, session=sess2, now_fn=lambda: 1000.0 + 3600.0
                )
            self.assertEqual(sess2.part_probes, 0)
            self.assertEqual(m2["ftn_charting"]["reason"], "cooldown_cached_404")

            # force=True bypasses cooldown
            sess3 = _FakeSession()
            with contextlib.redirect_stdout(io.StringIO()):
                nflverse.ensure_atlas_parquet(
                    root, 2026, force=True, session=sess3, now_fn=lambda: 1000.0 + 3600.0
                )
            self.assertEqual(sess3.part_probes, 1)

            # After cooldown expires (>12h from latest probe at 4600.0): probes again
            sess4 = _FakeSession()
            with contextlib.redirect_stdout(io.StringIO()):
                nflverse.ensure_atlas_parquet(
                    root,
                    2026,
                    session=sess4,
                    now_fn=lambda: 4600.0 + nflverse.OPTIONAL_MISSING_COOLDOWN_SECONDS + 1.0,
                )
            self.assertEqual(sess4.part_probes, 1)

    def test_pbp_sync_cache_only_and_offline_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = root / nflverse.CACHE_DIR
            cache.mkdir(parents=True)
            for name in (
                "play_by_play_2026.parquet",
                "games.parquet",
                "players.parquet",
                "stats_player_week_2026.parquet",
            ):
                (cache / name).write_bytes(b"pq-data")

            buf_core = io.StringIO()
            with contextlib.redirect_stdout(buf_core):
                rc_core = refresh.main(
                    [
                        "--root",
                        str(root),
                        "--season",
                        "2026",
                        "--sync-cache-only",
                        "--tables",
                        "core",
                        "--offline",
                        "--json-only",
                    ]
                )
            self.assertEqual(rc_core, 0)
            res_core = json.loads(buf_core.getvalue().strip().removeprefix("SYNC_RESULT "))
            self.assertEqual(res_core["status"], "CACHED")
            self.assertEqual(res_core["tables"], "core")
            self.assertEqual(set(res_core["cached"]), {"pbp", "games", "players"})
            self.assertFalse((cache / nflverse.META_CACHE_FILE).exists())

            buf_atlas = io.StringIO()
            with contextlib.redirect_stdout(buf_atlas):
                rc_atlas = refresh.main(
                    [
                        "--root",
                        str(root),
                        "--season",
                        "2026",
                        "--sync-cache-only",
                        "--tables",
                        "atlas",
                        "--offline",
                        "--json-only",
                    ]
                )
            self.assertEqual(rc_atlas, 0)
            res_atlas = json.loads(buf_atlas.getvalue().strip().removeprefix("SYNC_RESULT "))
            self.assertEqual(res_atlas["status"], "CACHED")
            self.assertEqual(res_atlas["tables"], "atlas")
            self.assertIn("player_stats", res_atlas["cached"])
            self.assertIn("ftn_charting", res_atlas["degraded"])
            self.assertIn("snap_counts", res_atlas["degraded"])
            self.assertNotIn("pbp_participation", nflverse.ATLAS_TABLES)
            self.assertFalse((cache / nflverse.META_CACHE_FILE).exists())

            # Missing required cache file returns INPUT_ERROR (5)
            (cache / "play_by_play_2026.parquet").unlink()
            buf_miss = io.StringIO()
            with contextlib.redirect_stdout(buf_miss):
                rc_miss = refresh.main(
                    [
                        "--root",
                        str(root),
                        "--season",
                        "2026",
                        "--sync-cache-only",
                        "--tables",
                        "core",
                        "--offline",
                        "--json-only",
                    ]
                )
            self.assertEqual(rc_miss, 5)
            res_miss = json.loads(buf_miss.getvalue().strip().removeprefix("SYNC_RESULT "))
            self.assertEqual(res_miss["status"], "INPUT_ERROR")

    def test_pbp_refresh_cache_key_uses_league_sha_and_all_parquet_hashes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "preview-fusion" / "data"
            raw_dir = root / "espn_raw"
            cache_dir = root / nflverse.CACHE_DIR
            data_dir.mkdir(parents=True)
            raw_dir.mkdir(parents=True)
            cache_dir.mkdir(parents=True)

            pd.DataFrame([{"season": 2026, "week": 14, "play_id": 1}]).to_parquet(
                cache_dir / "play_by_play_2026.parquet"
            )
            pd.DataFrame([{"season": 2026, "week": 14, "game_id": "2026_14_A_B"}]).to_parquet(
                cache_dir / "games.parquet"
            )
            pd.DataFrame([{"gsis_id": "p1", "espn_id": "1"}]).to_parquet(
                cache_dir / "players.parquet"
            )

            league_path = data_dir / "league.json"
            league_path.write_text(
                json.dumps({"season": 2026, "week": 14, "teams": [], "matchups": []}),
                encoding="utf-8",
            )
            raw_path = raw_dir / "espn_2026w14_a.json"
            raw_path.write_text(json.dumps({"noise": 1}), encoding="utf-8")

            pbp_sha = hashlib.sha256(
                (cache_dir / "play_by_play_2026.parquet").read_bytes()
            ).hexdigest()
            games_sha = hashlib.sha256((cache_dir / "games.parquet").read_bytes()).hexdigest()
            players_sha = hashlib.sha256((cache_dir / "players.parquet").read_bytes()).hexdigest()
            league_sha = hashlib.sha256(league_path.read_bytes()).hexdigest()
            raw_sha = hashlib.sha256(raw_path.read_bytes()).hexdigest()

            snap = {
                "schemaVersion": 1,
                "season": 2026,
                "week": 14,
                "eventLabel": "AUTO",
                "matchups": [
                    {
                        "id": 105,
                        "pbpCurve": {
                            "points": [{"t": 0.0, "homeScore": 0.0, "awayScore": 0.0}],
                            "windows": [{"label": "周日", "x0": 0.0, "x1": 1.0}],
                        },
                    }
                ],
                "provenance": {
                    "parquetSha256": pbp_sha,
                    "parquetMeta": {
                        "pbp": {"sha256": pbp_sha},
                        "games": {"sha256": games_sha},
                        "players": {"sha256": players_sha},
                    },
                    "rawSha256": raw_sha,
                    "leagueSha256": league_sha,
                },
            }
            (data_dir / "pbp-snapshot.json").write_text(json.dumps(snap), encoding="utf-8")

            # 1) Mutate espn_raw noise only (rawSha256 changes, leagueSha256 unchanged) -> NO_CHANGE
            raw_path.write_text(json.dumps({"noise": 2, "lastNewsDate": 999}), encoding="utf-8")
            buf = io.StringIO()
            with (
                mock.patch("src.pbp.refresh.rebuild_baseline") as mock_rebuild,
                contextlib.redirect_stdout(buf),
            ):
                rc = refresh.main(
                    ["--root", str(root), "--season", "2026", "--offline", "--json-only"]
                )
            self.assertEqual(rc, 0)
            res = json.loads(buf.getvalue().strip().removeprefix("SYNC_RESULT "))
            self.assertEqual(res["status"], "NO_CHANGE")
            self.assertEqual(res["leagueSha256"], league_sha)
            mock_rebuild.assert_not_called()

            # 2) Mutate games.parquet (pbp parquet unchanged) -> triggers recompute
            games_orig = (cache_dir / "games.parquet").read_bytes()
            pd.DataFrame(
                [
                    {"season": 2026, "week": 14, "game_id": "2026_14_A_B"},
                    {"season": 2026, "week": 14, "game_id": "2026_14_C_D"},
                ]
            ).to_parquet(cache_dir / "games.parquet")
            buf2 = io.StringIO()
            with (
                mock.patch(
                    "src.pbp.refresh.rebuild_baseline", side_effect=RuntimeError("recompute-called")
                ) as mock_rebuild2,
                contextlib.redirect_stdout(buf2),
            ):
                rc2 = refresh.main(
                    ["--root", str(root), "--season", "2026", "--offline", "--json-only"]
                )
            self.assertEqual(rc2, 5)
            mock_rebuild2.assert_called_once()

            # 3) Restore games.parquet and mutate league.json -> triggers recompute
            (cache_dir / "games.parquet").write_bytes(games_orig)
            league_path.write_text(
                json.dumps({"season": 2026, "week": 14, "teams": [{"id": 1}], "matchups": []}),
                encoding="utf-8",
            )
            buf3 = io.StringIO()
            with (
                mock.patch(
                    "src.pbp.refresh.rebuild_baseline", side_effect=RuntimeError("recompute-called")
                ) as mock_rebuild3,
                contextlib.redirect_stdout(buf3),
            ):
                rc3 = refresh.main(
                    ["--root", str(root), "--season", "2026", "--offline", "--json-only"]
                )
            self.assertEqual(rc3, 5)
            mock_rebuild3.assert_called_once()


if __name__ == "__main__":
    unittest.main()
