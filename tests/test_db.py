"""离线单元测试：SQLite (WAL) 存储层、工作区幂等导入与 CLI。"""

from __future__ import annotations

import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any

from src.cli import main as cli_main
from src.db import SCHEMA_VERSION, SHARED_LEAGUE_SLUG, JfflStore, ingest_workspace
from src.db.schema import SCHEMA_SQL


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _build_synthetic_workspace(root: Path) -> None:
    _write_json(
        root / "config" / "league.json",
        {"defaultLeague": "elite", "leagues": ["elite", "rookie"]},
    )
    _write_json(root / "config" / "rules" / "common.json", {"season": 2026})
    _write_json(root / "config" / "leagues" / "elite.json", {"slug": "elite", "name": "精英盟"})
    _write_json(root / "config" / "leagues" / "rookie.json", {"slug": "rookie", "name": "新人盟"})

    shared = root / "preview-fusion" / "data"
    _write_json(
        shared / "leagues.json",
        {"schemaVersion": 1, "defaultLeague": "elite", "leagues": []},
    )
    _write_json(shared / "bye-weeks.json", {"14": ["CIN"]})
    _write_json(
        shared / "league.json",
        {"season": 2026, "week": 15, "leagueName": "精英盟", "teams": [], "matchups": []},
    )
    _write_json(
        shared / "friend-report.json",
        {"season": 2026, "week": 15, "boom": [], "bust": []},
    )
    _write_json(
        shared / "sync-status.json",
        {
            "latest": {
                "runId": "r-latest",
                "trigger": "schedule",
                "status": "OK",
                "exitCode": 0,
                "checkpoint": "B",
                "startedAt": "2026-12-16T07:00:00Z",
                "finishedAt": "2026-12-16T07:01:00Z",
                "durationSec": 60.0,
                "changed": True,
                "deployed": False,
            },
            "history": [
                {
                    "runId": "r-1",
                    "trigger": "manual",
                    "status": "OK",
                    "exitCode": 0,
                    "checkpoint": "A",
                    "startedAt": "2026-12-15T07:00:00Z",
                    "durationSec": 42.5,
                    "changed": False,
                    "deployed": False,
                },
                {
                    "runId": "r-2",
                    "trigger": "schedule",
                    "status": "FAIL",
                    "exitCode": 1,
                    "checkpoint": "C",
                    "startedAt": "2026-12-16T05:00:00Z",
                    "durationSec": 12.0,
                    "changed": False,
                    "deployed": False,
                },
            ],
        },
    )

    rookie = shared / "rookie"
    _write_json(
        rookie / "league.json",
        {"season": 2026, "week": 15, "leagueName": "新人盟", "teams": [], "matchups": []},
    )
    _write_json(rookie / "friend-report.json", {"season": 2026, "week": 15, "boom": []})

    atlas = root / "preview-fusion" / "atlas" / "data"
    _write_json(
        atlas / "atlas-index.json",
        {"schemaVersion": 1, "season": 2026, "defaultLeague": "elite", "positions": ["QB", "LB"]},
    )
    _write_json(
        atlas / "players-qb.json",
        {
            "schemaVersion": 1,
            "season": 2026,
            "position": "QB",
            "label": "四分卫",
            "players": [
                {
                    "id": "p-burrow",
                    "name": "Joe Burrow",
                    "position": "QB",
                    "rawPosition": "QB",
                    "team": "CIN",
                    "games": 13,
                    "scoresByLeague": {
                        "elite": {"total": 480.0, "ppg": 36.92},
                        "rookie": {"total": 460.0, "ppg": 35.38},
                        "salarycap": {"total": 450.0, "ppg": 34.62},
                    },
                },
                {
                    "id": "p-allen",
                    "name": "Josh Allen",
                    "position": "QB",
                    "rawPosition": "QB",
                    "team": "BUF",
                    "games": 14,
                    "scoresByLeague": {
                        "elite": {"total": 510.5, "ppg": 36.46},
                        "rookie": {"total": 440.0, "ppg": 31.43},
                        "salarycap": {"total": 490.0, "ppg": 35.0},
                    },
                },
            ],
        },
    )
    _write_json(
        atlas / "players-lb.json",
        {
            "schemaVersion": 1,
            "season": 2026,
            "position": "LB",
            "label": "线卫",
            "players": [
                {
                    "id": "p-warner",
                    "name": "Fred Warner",
                    "position": "LB",
                    "rawPosition": "ILB",
                    "team": "SF",
                    "games": 14,
                    "scoresByLeague": {
                        "elite": {"total": 210.0, "ppg": 15.0},
                        "rookie": {"total": 205.0, "ppg": 14.64},
                        "salarycap": {"total": 230.0, "ppg": 16.43},
                    },
                }
            ],
        },
    )


class TestJfflDb(unittest.TestCase):
    def test_legacy_db_without_draft_tables_upgrades_in_place(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "legacy.db"
            legacy_sql = SCHEMA_SQL.split("-- WB-04B.3")[0]
            conn = sqlite3.connect(db_path)
            conn.executescript(legacy_sql)
            conn.execute(
                "INSERT INTO meta (key, value, updated_at) VALUES (?, ?, ?)",
                ("schema_version", "1", "2026-12-01T00:00:00+00:00"),
            )
            conn.execute(
                """
                INSERT INTO league_documents
                    (league_slug, kind, season, week, sha256, payload_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "elite",
                    "league",
                    2026,
                    15,
                    "legacy-hash",
                    '{"season":2026,"week":15,"marker":"legacy"}',
                    "2026-12-01T00:00:00+00:00",
                ),
            )
            conn.commit()
            conn.close()

            with JfflStore(db_path) as store:
                summary = store.status_summary()
                self.assertEqual(summary["schemaVersion"], SCHEMA_VERSION)
                doc = store.get_document("elite", "league")
                self.assertIsNotNone(doc)
                assert doc is not None
                self.assertEqual(doc.parsed()["marker"], "legacy")

            conn = sqlite3.connect(db_path)
            try:
                tables = {
                    r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
                }
                version = conn.execute(
                    "SELECT value FROM meta WHERE key='schema_version'"
                ).fetchone()
            finally:
                conn.close()
            self.assertTrue({"draft_snapshots", "draft_snapshot_conflicts"} <= tables)
            self.assertEqual(version[0], "1")

    def test_wal_mode_and_document_snapshots(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "nested" / "test.db"
            with JfflStore(db_path) as store:
                summary = store.status_summary()
                self.assertEqual(summary["journalMode"].lower(), "wal")
                self.assertEqual(summary["schemaVersion"], SCHEMA_VERSION)

                h1 = store.upsert_document(
                    "elite",
                    "league",
                    {"season": 2026, "week": 14, "v": 1},
                    season=2026,
                    week=14,
                    archive_snapshot=True,
                )
                h2 = store.upsert_document(
                    "elite",
                    "league",
                    {"season": 2026, "week": 14, "v": 1},
                    season=2026,
                    week=14,
                    archive_snapshot=True,
                )
                self.assertEqual(h1, h2)

                store.upsert_document(
                    "elite",
                    "league",
                    {"season": 2026, "week": 15, "v": 2},
                    season=2026,
                    week=15,
                    archive_snapshot=True,
                )

                current = store.get_document("elite", "league")
                self.assertIsNotNone(current)
                assert current is not None
                self.assertEqual(current.week, 15)
                self.assertEqual(current.parsed()["v"], 2)

                snap14 = store.get_snapshot("elite", 2026, 14, "league")
                self.assertIsNotNone(snap14)
                assert snap14 is not None
                self.assertEqual(snap14.parsed()["v"], 1)

                snaps = store.list_snapshots("elite", season=2026, kind="league")
                self.assertEqual([s["week"] for s in snaps], [15, 14])

    def test_ingest_idempotent_and_atlas_queries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ws"
            db_path = Path(tmp) / "jffl.db"
            _build_synthetic_workspace(root)

            first = ingest_workspace(root, db_path=db_path)
            second = ingest_workspace(root, db_path=db_path)

            self.assertEqual(first["status"], "OK")
            self.assertEqual(first["leagues"], ["elite", "rookie"])
            self.assertEqual(first["atlasPlayers"], 3)
            self.assertEqual(first["syncRuns"], 3)
            self.assertEqual(second["atlasPlayers"], 3)

            with JfflStore(db_path) as store:
                summary = store.status_summary()
                self.assertEqual(summary["counts"]["atlas_players"], 3)
                self.assertEqual(summary["counts"]["sync_runs"], 3)
                self.assertEqual(summary["atlasSeasons"], [2026])
                self.assertIsNotNone(store.get_document(SHARED_LEAGUE_SLUG, "leagues"))
                self.assertIsNotNone(store.get_atlas_index(2026))

                # Default sort by elite_total DESC
                qb_elite = store.query_atlas_players(position="QB", league="elite")
                self.assertEqual([p["id"] for p in qb_elite["players"]], ["p-allen", "p-burrow"])

                # Sorting switches cleanly for rookie
                qb_rookie = store.query_atlas_players(position="QB", league="rookie")
                self.assertEqual([p["id"] for p in qb_rookie["players"]], ["p-burrow", "p-allen"])

                # Filters: raw_position, team, case-insensitive q, pagination
                ilb = store.query_atlas_players(raw_position="ILB")
                self.assertEqual(ilb["total"], 1)
                self.assertEqual(ilb["players"][0]["id"], "p-warner")

                cin = store.query_atlas_players(team="CIN")
                self.assertEqual([p["id"] for p in cin["players"]], ["p-burrow"])

                search = store.query_atlas_players(q="allen")
                self.assertEqual([p["id"] for p in search["players"]], ["p-allen"])

                paged = store.query_atlas_players(limit=1, offset=1)
                self.assertEqual(paged["total"], 3)
                self.assertEqual(len(paged["players"]), 1)

                player = store.get_atlas_player("p-burrow")
                self.assertIsNotNone(player)
                assert player is not None
                self.assertEqual(player["team"], "CIN")

                bundle = store.get_atlas_position_bundle("QB", season=2026)
                self.assertIsNotNone(bundle)
                assert bundle is not None
                self.assertEqual(bundle["label"], "四分卫")
                self.assertEqual([p["id"] for p in bundle["players"]], ["p-allen", "p-burrow"])

                # Invalid league falls back to elite safely (no SQL injection)
                safe = store.query_atlas_players(league="elite; DROP TABLE atlas_players;")
                self.assertEqual(safe["total"], 3)

                # Sync runs deduplicated and ordered newest first
                runs = store.list_sync_runs("elite", limit=10)
                self.assertEqual([r["runId"] for r in runs], ["r-latest", "r-2", "r-1"])

                # Upsert same runId updates instead of duplicating
                store.upsert_sync_run(
                    "elite",
                    {
                        "runId": "r-1",
                        "trigger": "manual",
                        "status": "UPDATED",
                        "exitCode": 0,
                        "startedAt": "2026-12-15T07:00:00Z",
                    },
                )
                runs_after = store.list_sync_runs("elite", limit=10)
                self.assertEqual(len(runs_after), 3)
                self.assertEqual(runs_after[-1]["status"], "UPDATED")

    def test_cli_db_ingest_and_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ws"
            db_path = Path(tmp) / "cli.db"
            _build_synthetic_workspace(root)

            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                rc_missing = cli_main(["db", "status", "--root", str(root), "--db", str(db_path)])
            self.assertEqual(rc_missing, 1)

            out_ingest = io.StringIO()
            with redirect_stdout(out_ingest):
                rc_ingest = cli_main(["db", "ingest", "--root", str(root), "--db", str(db_path)])
            self.assertEqual(rc_ingest, 0)
            res = json.loads(out_ingest.getvalue())
            self.assertEqual(res["status"], "OK")
            self.assertEqual(res["atlasPlayers"], 3)

            out_status = io.StringIO()
            with redirect_stdout(out_status):
                rc_status = cli_main(["db", "status", "--root", str(root), "--db", str(db_path)])
            self.assertEqual(rc_status, 0)
            status = json.loads(out_status.getvalue())
            self.assertEqual(status["journalMode"].lower(), "wal")
            self.assertEqual(status["counts"]["atlas_players"], 3)

    def test_ingest_incremental_skips_unchanged_docs_and_atlas_and_reingests_on_shard_change(
        self,
    ) -> None:
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ws"
            db_path = Path(tmp) / "inc.db"
            _build_synthetic_workspace(root)

            first = ingest_workspace(root, db_path=db_path)
            self.assertEqual(first["docsSkipped"], 0)
            self.assertFalse(first["atlasSkipped"])
            self.assertEqual(first["atlasPlayers"], 3)

            with mock.patch.object(
                JfflStore, "upsert_atlas_players", side_effect=AssertionError("should skip atlas")
            ):
                second = ingest_workspace(root, db_path=db_path)
            self.assertTrue(second["atlasSkipped"])
            self.assertEqual(second["atlasPlayers"], 3)
            self.assertEqual(second["docsSkipped"], first["sharedDocs"] + first["leagueDocs"])

            # Mutate a single player inside players-qb.json without touching atlas-index.json
            qb_path = root / "preview-fusion" / "atlas" / "data" / "players-qb.json"
            qb_doc = json.loads(qb_path.read_text(encoding="utf-8"))
            qb_doc["players"][0]["team"] = "PHI"
            qb_path.write_text(json.dumps(qb_doc, ensure_ascii=False), encoding="utf-8")

            third = ingest_workspace(root, db_path=db_path)
            self.assertFalse(third["atlasSkipped"])
            self.assertEqual(third["atlasPlayers"], 3)
            with JfflStore(db_path) as store:
                burrow = store.get_atlas_player("p-burrow")
                self.assertIsNotNone(burrow)
                assert burrow is not None
                self.assertEqual(burrow["team"], "PHI")

    def test_readonly_store_blocks_writes_and_raw_atlas_bundle_matches(self) -> None:
        import sqlite3
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ws"
            db_path = Path(tmp) / "ro.db"
            _build_synthetic_workspace(root)
            ingest_workspace(root, db_path=db_path)

            with mock.patch("src.db.store.ensure_schema") as mock_schema:
                with JfflStore(db_path, readonly=True) as ro:
                    mock_schema.assert_not_called()
                    self.assertTrue(ro.readonly)
                    with self.assertRaises(sqlite3.OperationalError):
                        ro.set_meta("should_fail", "1")
                    raw_pair = ro.get_atlas_position_bundle_raw("QB", season=2026)
                    self.assertIsNotNone(raw_pair)
                    assert raw_pair is not None
                    raw_json, raw_digest = raw_pair
                    parsed_raw = json.loads(raw_json)
                    parsed_dict = ro.get_atlas_position_bundle("QB", season=2026)
                    self.assertEqual(parsed_raw, parsed_dict)
                    fast_tag = ro.get_atlas_position_etag_digest("QB", season=2026)
                    self.assertIsNotNone(fast_tag)
                    assert fast_tag is not None
                    self.assertEqual(fast_tag[1], raw_digest)

    def test_ingest_selective_leagues_and_skip_atlas(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ws"
            db_path = Path(tmp) / "partial.db"
            _build_synthetic_workspace(root)

            # Only ingest elite, skip rookie & atlas
            res_one = ingest_workspace(
                root, db_path=db_path, leagues=["elite"], include_atlas=False
            )
            self.assertEqual(res_one["leagues"], ["elite"])
            self.assertTrue(res_one["atlasSkipped"])
            self.assertIsNone(res_one["atlasSeason"])

            with JfflStore(db_path) as store:
                self.assertIsNotNone(store.get_document("elite", "league"))
                self.assertIsNone(store.get_document("rookie", "league"))
                self.assertEqual(store.count_atlas_players(2026), 0)

            # Finalize shared/atlas only (empty leagues list)
            res_atlas = ingest_workspace(root, db_path=db_path, leagues=[], include_atlas=True)
            self.assertEqual(res_atlas["leagues"], [])
            self.assertFalse(res_atlas["atlasSkipped"])
            self.assertEqual(res_atlas["atlasPlayers"], 3)
            with JfflStore(db_path) as store:
                self.assertIsNone(store.get_document("rookie", "league"))
                self.assertEqual(store.count_atlas_players(2026), 3)

            # CLI --league + --skip-atlas
            out = io.StringIO()
            with redirect_stdout(out):
                rc = cli_main(
                    [
                        "db",
                        "ingest",
                        "--root",
                        str(root),
                        "--db",
                        str(db_path),
                        "--league",
                        "rookie",
                        "--skip-atlas",
                    ]
                )
            self.assertEqual(rc, 0)
            payload = json.loads(out.getvalue())
            self.assertEqual(payload["leagues"], ["rookie"])
            self.assertTrue(payload["atlasSkipped"])
            with JfflStore(db_path) as store:
                self.assertIsNotNone(store.get_document("rookie", "league"))


if __name__ == "__main__":
    unittest.main()
