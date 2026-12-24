import contextlib
import io
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import pyarrow as pa
import pyarrow.parquet as pq

from src import cli as root_cli
from src.atlas import evaluate_capabilities, format_inspect_report, inspect_season
from src.pbp import nflverse


def _write_table(path: Path, data: dict[str, list[object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.table(data), path)


def _seed_synthetic_atlas_cache(
    root: Path, season: int = 2026, *, include_optional: bool = True
) -> Path:
    cache = root / nflverse.CACHE_DIR
    cache.mkdir(parents=True, exist_ok=True)

    _write_table(
        cache / nflverse.ASSET_NAME["pbp"].format(season=season),
        {
            "game_id": [f"{season}_01_KC_BUF", f"{season}_02_KC_CIN", f"{season}_19_KC_BUF"],
            "season": [season, season, season],
            "week": [1, 2, 19],
            "season_type": ["REG", "REG", "POST"],
            "play_id": [1, 2, 3],
            "play_type": ["pass", "run", "pass"],
            "passer_player_id": ["P1", None, "P1"],
            "rusher_player_id": [None, "P2", None],
            "receiver_player_id": ["P3", None, "P3"],
            "air_yards": [12.0, None, 8.0],
            "yards_after_catch": [4.0, None, 2.0],
            "epa": [0.85, 0.35, -0.2],
            "cpoe": [4.2, None, -1.5],
            "pass_location": ["middle", None, "right"],
            "run_location": [None, "left", None],
            "run_gap": [None, "guard", None],
            "yardline_100": [35, 12, 40],
            "down": [1, 2, 3],
            "ydstogo": [10, 4, 7],
            "qb_dropback": [1, 0, 1],
            "qb_scramble": [0, 0, 0],
            "sack": [0, 0, 0],
            "interception": [0, 0, 0],
            "touchdown": [0, 1, 0],
            "field_goal_result": [None, None, None],
            "kick_distance": [None, None, None],
        },
    )
    _write_table(
        cache / nflverse.ASSET_NAME["games"].format(season=season),
        {
            "game_id": [f"{season}_01_KC_BUF", f"{season}_02_KC_CIN", f"{season}_19_KC_BUF"],
            "season": [season, season, season],
            "week": [1, 2, 19],
            "game_type": ["REG", "REG", "DIV"],
            "home_team": ["BUF", "CIN", "BUF"],
            "away_team": ["KC", "KC", "KC"],
            "gameday": ["2026-09-10", "2026-09-17", "2027-01-16"],
        },
    )
    _write_table(
        cache / nflverse.ASSET_NAME["players"].format(season=season),
        {
            "gsis_id": ["P1", "P2", "P3", "P4"],
            "espn_id": ["1001", "1002", None, "1004"],
            "pfr_id": ["MahP00", "PacI00", "KelT00", None],
            "display_name": ["Player One", "Player Two", "Player Three", "Player Four"],
            "position": ["QB", "RB", "TE", "K"],
            "position_group": ["QB", "RB", "TE", "SPEC"],
            "latest_team": ["KC", "KC", "KC", "KC"],
            "headshot": ["https://example.com/1.png", "", "", ""],
        },
    )
    _write_table(
        cache / nflverse.ASSET_NAME["player_stats"].format(season=season),
        {
            "player_id": ["P1", "P2", "P4", "P1"],
            "player_display_name": ["P1", "P2", "P4", "P1"],
            "position": ["QB", "RB", "K", "QB"],
            "position_group": ["QB", "RB", "SPEC", "QB"],
            "team": ["KC", "KC", "KC", "KC"],
            "season": [season, season, season, season],
            "week": [1, 2, 2, 19],
            "season_type": ["REG", "REG", "REG", "POST"],
            "passing_yards": [300, 0, 0, 220],
            "rushing_yards": [15, 95, 0, 10],
            "receiving_yards": [0, 20, 0, 0],
            "receptions": [0, 3, 0, 0],
            "targets": [0, 4, 0, 0],
            "def_tackles_solo": [0, 0, 0, 0],
            "def_tackles_with_assist": [0, 0, 0, 0],
            "def_sacks": [0.0, 0.0, 0.0, 0.0],
            "def_interceptions": [0, 0, 0, 0],
            "fg_made": [0, 0, 2, 0],
            "fg_att": [0, 0, 2, 0],
            "pat_made": [0, 0, 3, 0],
        },
    )
    if include_optional:
        _write_table(
            cache / nflverse.ASSET_NAME["ftn_charting"].format(season=season),
            {
                "nflverse_game_id": [f"{season}_01_KC_BUF"],
                "nflverse_play_id": [1],
                "season": [season],
                "week": [1],
                "is_play_action": [True],
                "is_screen_pass": [False],
                "is_rpo": [False],
                "is_motion": [True],
                "is_drop": [False],
                "is_catchable_ball": [True],
                "is_contested_ball": [False],
                "n_blitzers": [1],
                "n_pass_rushers": [4],
                "n_defense_box": [6],
                "is_qb_out_of_pocket": [False],
                "is_throw_away": [False],
            },
        )
        _write_table(
            cache / nflverse.ASSET_NAME["snap_counts"].format(season=season),
            {
                "game_id": [f"{season}_01_KC_BUF"],
                "pfr_player_id": ["MahP00"],
                "player": ["Player One"],
                "position": ["QB"],
                "team": ["KC"],
                "season": [season],
                "week": [1],
                "game_type": ["REG"],
                "offense_snaps": [65],
                "offense_pct": [1.0],
                "defense_snaps": [0],
                "defense_pct": [0.0],
                "st_snaps": [0],
                "st_pct": [0.0],
            },
        )
    return cache


class TestAtlasInspect(unittest.TestCase):
    def test_ensure_parquet_default_remains_core_three_tables(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _seed_synthetic_atlas_cache(root, season=2026)
            paths, changed, meta = nflverse.ensure_parquet(root, 2026, False, offline=True)
            self.assertEqual(set(paths.keys()), {"pbp", "games", "players"})
            self.assertFalse(any(changed.values()))
            self.assertEqual(meta["pbp"]["status"], "cached")

    def test_ensure_atlas_parquet_gracefully_degrades_on_404_optional_table(self) -> None:
        class _FakeResp:
            def __init__(
                self, status_code: int, payload: object = None, content: bytes = b""
            ) -> None:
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
            def get(self, url: str, **_kw):
                if "releases/tags/ftn_charting" in url:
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
                        200,
                        {"assets": [{"id": 10, "name": assets_by_tag[tag], "size": 4}]},
                    )
                if "releases/assets/" in url:
                    return _FakeResp(200, content=b"pq01")
                return _FakeResp(404)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_requests = types.SimpleNamespace(Session=_FakeSession)
            with (
                mock.patch.dict(sys.modules, {"requests": fake_requests}),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                paths, _changed, meta = nflverse.ensure_atlas_parquet(root, 2026)

            self.assertIn("player_stats", paths)
            self.assertIn("snap_counts", paths)
            self.assertNotIn("ftn_charting", paths)
            self.assertNotIn("pbp_participation", nflverse.ATLAS_TABLES)
            self.assertEqual(meta["ftn_charting"]["status"], "missing_upstream")
            self.assertTrue(meta["ftn_charting"]["optional"])

    def test_inspect_season_and_cli_with_six_tables_and_offline_missing_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _seed_synthetic_atlas_cache(root, season=2026, include_optional=True)

            report = inspect_season(root, 2026, offline=True)
            self.assertTrue(report["readyForAtlas"])
            self.assertEqual(report["missingRequired"], [])
            self.assertEqual(report["tables"]["pbp"]["rowsReg"], 2)
            self.assertEqual(report["tables"]["pbp"]["weeksReg"], [1, 2])
            self.assertEqual(report["tables"]["pbp"]["columnCoverage"], 1.0)
            self.assertEqual(report["tables"]["player_stats"]["distinctPlayersReg"], 3)
            self.assertEqual(
                report["tables"]["player_stats"]["positionCounts"],
                {"K": 1, "QB": 1, "RB": 1},
            )
            self.assertEqual(report["tables"]["players"]["espnIdCoverage"], 0.75)
            self.assertNotIn("pbp_participation", report["tables"])
            self.assertNotIn("participation_coverage_and_routes", report["capabilities"])
            self.assertEqual(report["degradedFeatures"], [])
            text = format_inspect_report(report)
            self.assertIn("READY", text)
            self.assertNotIn("pbp_participation", text)

            # Removing optional table without meta cache reports missing_local
            ftn_file = root / nflverse.CACHE_DIR / "ftn_charting_2026.parquet"
            ftn_file.unlink()
            rep_local = inspect_season(root, 2026, offline=True)
            self.assertEqual(rep_local["tables"]["ftn_charting"]["status"], "missing_local")
            self.assertIn("ftn_charting_tags", rep_local["degradedFeatures"])

            # With cached missingStatus=missing_upstream, offline inspect preserves it
            meta_file = root / nflverse.CACHE_DIR / nflverse.META_CACHE_FILE
            meta_file.write_text(
                json.dumps(
                    {
                        "schemaVersion": 1,
                        "files": {
                            "ftn_charting_2026.parquet": {
                                "missingAt": 1797930987.0,
                                "missingStatus": "missing_upstream",
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            rep_upstream = inspect_season(root, 2026, offline=True)
            self.assertEqual(rep_upstream["tables"]["ftn_charting"]["status"], "missing_upstream")
            self.assertIn(
                "missing_upstream", rep_upstream["capabilities"]["ftn_charting_tags"]["note"]
            )

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = root_cli.main(
                    [
                        "atlas",
                        "inspect",
                        "--root",
                        str(root),
                        "--season",
                        "2026",
                        "--offline",
                        "--json-only",
                    ]
                )
            self.assertEqual(rc, 0)
            parsed = json.loads(buf.getvalue().strip())
            self.assertTrue(parsed["readyForAtlas"])

    def test_inspect_season_fails_when_required_player_stats_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = _seed_synthetic_atlas_cache(root, season=2026, include_optional=False)
            (cache / nflverse.ASSET_NAME["player_stats"].format(season=2026)).unlink()

            report = inspect_season(root, 2026, offline=True)
            self.assertFalse(report["readyForAtlas"])
            self.assertEqual(report["missingRequired"], ["player_stats"])
            caps = evaluate_capabilities(report["tables"])
            self.assertEqual(caps["core_scoring_and_weekly_stats"]["status"], "unavailable")

            with contextlib.redirect_stdout(io.StringIO()):
                rc = root_cli.main(
                    ["atlas", "inspect", "--root", str(root), "--season", "2026", "--offline"]
                )
            self.assertEqual(rc, 1)

    def test_resolve_pbp_cache_dir_and_download_retry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            shared = Path(tmp) / "shared_cache"
            self.assertEqual(
                nflverse.resolve_pbp_cache_dir(root), (root / nflverse.CACHE_DIR).resolve()
            )
            with mock.patch.dict("os.environ", {"JFFL_PBP_CACHE_DIR": str(shared)}):
                self.assertEqual(nflverse.resolve_pbp_cache_dir(root), shared.resolve())

        # Transient error retries and succeeds on 3rd attempt
        attempts = 0
        sleeps: list[float] = []

        def flaky() -> bool:
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                raise OSError("SSL timeout")
            return True

        with contextlib.redirect_stderr(io.StringIO()):
            self.assertTrue(
                nflverse._run_with_retry(
                    flaky, label="games.parquet", retries=3, sleep_fn=sleeps.append
                )
            )
        self.assertEqual(attempts, 3)
        self.assertEqual(sleeps, [2.0, 5.0])

        # AssetNotFoundError (404) fails fast without retrying
        nf_attempts = 0

        def not_found() -> bool:
            nonlocal nf_attempts
            nf_attempts += 1
            raise nflverse.AssetNotFoundError("HTTP 404")

        with self.assertRaises(nflverse.AssetNotFoundError):
            nflverse._run_with_retry(
                not_found, label="ftn_charting_2026.parquet", retries=3, sleep_fn=sleeps.append
            )
        self.assertEqual(nf_attempts, 1)


if __name__ == "__main__":
    unittest.main()
