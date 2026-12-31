"""WB-04B.3 2027 选秀快照契约、导入、冲突隔离与查询离线测试。"""

from __future__ import annotations

import contextlib
import copy
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from typing import Any

from src.db.schema import connect
from src.players import snapshot


def _base_doc(
    *,
    snapshot_id: str = "snap-1",
    season: int = 2027,
    league_id: str = "league-1",
    draft_type: str = "SNAKE",
    source_id: str = "mock_draft_board",
    scoring_profile: str = "PPR_1QB",
    captured: str = "2027-08-01T10:00:00Z",
    source_as_of: str | None = "2027-08-01T09:00:00Z",
    publish_status: str = "published",
    surfaces: tuple[str, ...] = ("public-center",),
    entries: list[dict[str, Any]] | None = None,
    market_entries: list[dict[str, Any]] | None = None,
    draft_results: list[dict[str, Any]] | None = None,
    freeze: dict[str, Any] | None = None,
    revision_of: str | None = None,
    budget: Any = 200,
) -> dict[str, Any]:
    header: dict[str, Any] = {
        "snapshotId": snapshot_id,
        "schemaVersion": snapshot.SNAPSHOT_SCHEMA_VERSION,
        "season": season,
        "leagueId": league_id,
        "draftType": draft_type,
        "source": {"id": source_id, "label": "模拟选秀榜", "traceable": True},
        "capturedAtUTC": captured,
        "sourceAsOf": source_as_of,
        "scoringProfile": scoring_profile,
        "budget": budget,
        "teamCount": 2,
        "dataBasis": "pre_draft_board",
        "publishStatus": publish_status,
        "displayScope": {"surfaces": list(surfaces), "fields": ["displayRank", "adp"]},
    }
    if freeze is not None:
        header["freeze"] = freeze
    if revision_of is not None:
        header["revisionOf"] = revision_of
    if entries is None:
        entries = [
            {
                "sourcePlayerId": "101",
                "rawRank": 1,
                "displayRank": 1,
                "eligiblePositions": ["RB"],
                "teamAtCaptured": "T1",
                "missingReason": None,
            },
            {
                "sourcePlayerId": "102",
                "rawRank": 2,
                "displayRank": 2,
                "eligiblePositions": ["WR"],
                "teamAtCaptured": "T2",
                "missingReason": None,
            },
        ]
    if market_entries is None:
        market_entries = [
            {"sourcePlayerId": "101", "adp": 1.5, "referencePrice": 55, "currency": "USD"},
            {"sourcePlayerId": "102", "adp": 2.5, "referencePrice": 48, "currency": "USD"},
        ]
    doc: dict[str, Any] = {
        "schema": snapshot.SNAPSHOT_SCHEMA,
        "header": header,
        "league": {"leagueId": league_id, "draftType": draft_type, "entries": entries},
        "market": {"entries": market_entries},
    }
    if draft_results is not None:
        doc["draftResults"] = draft_results
    return snapshot.finalize_snapshot(doc)


class SnapshotValidationTests(unittest.TestCase):
    def test_valid_doc_passes_and_hash_is_stable(self) -> None:
        doc = _base_doc()
        self.assertEqual(snapshot.validate_snapshot(doc), [])
        self.assertEqual(doc["header"]["recordCount"], 2)
        self.assertEqual(doc["header"]["marketRecordCount"], 2)
        again = snapshot.finalize_snapshot(doc)
        self.assertEqual(doc["header"]["contentHash"], again["header"]["contentHash"])
        self.assertEqual(len(doc["header"]["contentHash"]), 64)

    def test_tamper_and_mismatched_counts_fail(self) -> None:
        doc = _base_doc()
        tampered = copy.deepcopy(doc)
        tampered["header"]["teamCount"] = 99
        errors = snapshot.validate_snapshot(tampered)
        self.assertIn("content_hash_mismatch", errors)
        bad_count = copy.deepcopy(doc)
        bad_count["header"]["recordCount"] = 5
        self.assertIn("header_recordCount_mismatch", snapshot.validate_snapshot(bad_count))
        bad_market = copy.deepcopy(doc)
        bad_market["header"]["marketRecordCount"] = 5
        self.assertIn("header_marketRecordCount_mismatch", snapshot.validate_snapshot(bad_market))
        bad_schema = copy.deepcopy(doc)
        bad_schema["schema"] = "old"
        self.assertIn("schema_mismatch", snapshot.validate_snapshot(bad_schema))
        self.assertEqual(snapshot.validate_snapshot("nope"), ["doc_not_object"])

    def test_required_header_fields_and_types(self) -> None:
        doc = _base_doc()
        for field in ("snapshotId", "season", "draftType", "source", "capturedAtUTC"):
            broken = copy.deepcopy(doc)
            broken["header"].pop(field)
            errors = snapshot.validate_snapshot(broken)
            self.assertIn(f"header_missing_{field}", errors)
        bad_draft = copy.deepcopy(doc)
        bad_draft["header"]["draftType"] = "LINEAR"
        bad_draft["league"]["draftType"] = "LINEAR"
        self.assertIn("header_invalid_draftType", snapshot.validate_snapshot(bad_draft))
        bad_source = copy.deepcopy(doc)
        bad_source["header"]["source"]["traceable"] = False
        self.assertIn("header_source_not_traceable", snapshot.validate_snapshot(bad_source))
        bad_time = copy.deepcopy(doc)
        bad_time["header"]["sourceAsOf"] = "2027-08-02T00:00:00Z"
        self.assertIn("header_sourceAsOf_after_capturedAtUTC", snapshot.validate_snapshot(bad_time))
        naive = copy.deepcopy(doc)
        naive["header"]["capturedAtUTC"] = "2027-08-01T10:00:00"
        self.assertIn("header_invalid_capturedAtUTC", snapshot.validate_snapshot(naive))

    def test_entry_validation(self) -> None:
        doc = _base_doc()
        dup = copy.deepcopy(doc)
        dup["league"]["entries"].append(dict(dup["league"]["entries"][0]))
        dup = snapshot.finalize_snapshot(dup)
        errors = snapshot.validate_snapshot(dup)
        self.assertTrue(any("duplicate_sourcePlayerId" in err for err in errors))
        dup_rank = _base_doc(
            entries=[
                {"sourcePlayerId": "101", "displayRank": 1},
                {"sourcePlayerId": "102", "displayRank": 1},
            ]
        )
        self.assertTrue(
            any("duplicate_displayRank" in err for err in snapshot.validate_snapshot(dup_rank))
        )
        bad_ids = _base_doc(entries=[{"displayRank": 1}])
        self.assertTrue(
            any("missing_sourcePlayerId" in err for err in snapshot.validate_snapshot(bad_ids))
        )

    def test_forbidden_fields_rejected(self) -> None:
        doc = _base_doc(
            entries=[
                {"sourcePlayerId": "101", "displayRank": 1, "owner": "secret"},
            ]
        )
        errors = snapshot.validate_snapshot(doc)
        self.assertTrue(any(err.startswith("forbidden_field:") for err in errors))
        for key in ("manager", "ManagerName", "cookie", "SWID", "s2", "token", "password", "email"):
            bad = copy.deepcopy(_base_doc())
            bad["header"]["source"][key] = "x"
            bad = snapshot.finalize_snapshot(bad)
            self.assertTrue(
                any(err.startswith("forbidden_field:") for err in snapshot.validate_snapshot(bad)),
                key,
            )

    def test_freeze_rules(self) -> None:
        good_freeze = {
            "isFrozenBeforeDraftStart": True,
            "draftStartUTC": "2027-08-02T04:00:00Z",
            "basis": "pre_draft_board",
            "evidence": "captured before draft start",
        }
        self.assertEqual(snapshot.validate_snapshot(_base_doc(freeze=good_freeze)), [])
        after_start = _base_doc(
            freeze=good_freeze,
            captured="2027-08-02T05:00:00Z",
            source_as_of="2027-08-02T04:30:00Z",
        )
        errors = snapshot.validate_snapshot(after_start)
        self.assertIn("freeze_captured_after_draft_start", errors)
        self.assertIn("freeze_sourceAsOf_after_draft_start", errors)
        no_evidence = _base_doc(freeze={**good_freeze, "basis": "", "evidence": ""})
        self.assertIn("freeze_basis_or_evidence_missing", snapshot.validate_snapshot(no_evidence))
        bad_start = _base_doc(freeze={**good_freeze, "draftStartUTC": "not-a-date"})
        self.assertIn(
            "freeze_draftStartUTC_missing_or_invalid", snapshot.validate_snapshot(bad_start)
        )

    def test_revision_of_validation(self) -> None:
        self.assertEqual(snapshot.validate_snapshot(_base_doc(revision_of="snap-0")), [])
        self.assertIn(
            "header_revisionOf_self",
            snapshot.validate_snapshot(_base_doc(snapshot_id="snap-1", revision_of="snap-1")),
        )
        bad = _base_doc()
        bad["header"]["revisionOf"] = 123
        self.assertIn("header_invalid_revisionOf", snapshot.validate_snapshot(bad))


class SnapshotStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Path(self._tmp.name) / "test.db"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_query_before_database_or_snapshot(self) -> None:
        result = snapshot.query_snapshot(self.db, season=2027)
        self.assertEqual(result["state"], "empty")
        self.assertEqual(result["reason"], "no_database")
        self.assertFalse(self.db.exists())
        doc = _base_doc()
        self.assertEqual(snapshot.import_snapshot(doc, self.db)["status"], "inserted")
        # 库存在但表不存在/无匹配
        with tempfile.TemporaryDirectory() as other:
            empty_db = Path(other) / "empty.db"
            sqlite3.connect(empty_db).close()
            empty = snapshot.query_snapshot(empty_db, season=2027)
            self.assertEqual(empty["state"], "empty")
            self.assertEqual(empty["reason"], "no_snapshots")
        missing = snapshot.query_snapshot(self.db, season=2030)
        self.assertEqual(missing["state"], "empty")
        self.assertEqual(missing["reason"], "no_snapshot_for_query")

    def test_import_idempotent_conflict_and_original_preserved(self) -> None:
        doc = _base_doc()
        first = snapshot.import_snapshot(doc, self.db)
        self.assertEqual(first["status"], "inserted")
        self.assertTrue(first["written"])
        second = snapshot.import_snapshot(doc, self.db)
        self.assertEqual(second["status"], "idempotent")
        self.assertFalse(second["written"])
        changed = _base_doc(
            entries=[
                {"sourcePlayerId": "101", "rawRank": 1, "displayRank": 2},
                {"sourcePlayerId": "102", "rawRank": 2, "displayRank": 1},
            ]
        )
        conflict = snapshot.import_snapshot(changed, self.db)
        self.assertEqual(conflict["status"], "conflict_quarantined")
        self.assertFalse(conflict["written"])
        self.assertEqual(conflict["diff"]["headerChangedFields"], [])
        self.assertGreaterEqual(conflict["diff"]["league"]["changed"], 2)
        read = snapshot.read_snapshot(self.db, "snap-1")
        self.assertEqual(read["state"], "ok")
        self.assertEqual(read["doc"]["league"]["entries"][0]["displayRank"], 1)
        conflicts = snapshot.list_conflicts(self.db)
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(conflicts[0]["detail"]["reason"], "same_snapshotId_different_content")
        self.assertEqual(conflicts[0]["incomingSnapshotId"], "snap-1")
        count = self._count_rows("draft_snapshots")
        self.assertEqual(count, 1)

    def test_same_source_time_different_content_conflict(self) -> None:
        snapshot.import_snapshot(_base_doc(snapshot_id="snap-a"), self.db)
        other = _base_doc(snapshot_id="snap-b")
        other["league"]["entries"][0]["displayRank"] = 2
        other["league"]["entries"][1]["displayRank"] = 1
        other = snapshot.finalize_snapshot(other)
        result = snapshot.import_snapshot(other, self.db)
        self.assertEqual(result["status"], "conflict_quarantined")
        self.assertEqual(result["existingSnapshotId"], "snap-a")
        self.assertEqual(self._count_rows("draft_snapshots"), 1)
        conflicts = snapshot.list_conflicts(self.db)
        self.assertEqual(conflicts[0]["detail"]["reason"], "same_source_time_different_content")

    def test_same_key_different_id_same_content_is_idempotent(self) -> None:
        snapshot.import_snapshot(_base_doc(snapshot_id="snap-a"), self.db)
        alias = _base_doc(snapshot_id="snap-a-alias")
        result = snapshot.import_snapshot(alias, self.db)
        self.assertEqual(result["status"], "idempotent")
        self.assertEqual(result["snapshotId"], "snap-a")
        self.assertEqual(self._count_rows("draft_snapshots"), 1)

    def test_out_of_order_multi_timepoint_query(self) -> None:
        later = _base_doc(
            snapshot_id="snap-2",
            captured="2027-08-03T10:00:00Z",
            source_as_of="2027-08-03T09:00:00Z",
        )
        earlier = _base_doc(snapshot_id="snap-1", captured="2027-08-01T10:00:00Z")
        self.assertEqual(snapshot.import_snapshot(later, self.db)["status"], "inserted")
        self.assertEqual(snapshot.import_snapshot(earlier, self.db)["status"], "inserted")
        latest = snapshot.query_snapshot(self.db, season=2027)
        self.assertEqual(latest["state"], "ok")
        self.assertEqual(latest["snapshotId"], "snap-2")
        self.assertEqual(latest["recordCount"], 2)
        self.assertEqual(latest["rows"][0]["adp"], 1.5)
        self.assertEqual(latest["rows"][0]["referencePrice"], 55)
        self.assertEqual(latest["rows"][0]["displayRank"], 1)
        as_of = snapshot.query_snapshot(self.db, season=2027, as_of="2027-08-02T00:00:00Z")
        self.assertEqual(as_of["snapshotId"], "snap-1")
        exact = snapshot.query_snapshot(self.db, season=2027, as_of="2027-08-01T10:00:00Z")
        self.assertEqual(exact["snapshotId"], "snap-1")
        before = snapshot.query_snapshot(self.db, season=2027, as_of="2027-07-01T00:00:00Z")
        self.assertEqual(before["state"], "empty")
        self.assertEqual(before["reason"], "no_snapshot_for_query")
        with self.assertRaises(snapshot.SnapshotError):
            snapshot.query_snapshot(self.db, season=2027, as_of="bad-date")

    def test_filters_and_missing_reasons_join(self) -> None:
        doc = _base_doc(
            market_entries=[{"sourcePlayerId": "101", "adp": None, "missingReason": "no_adp"}],
            entries=[
                {
                    "sourcePlayerId": "101",
                    "rawRank": 1,
                    "displayRank": 1,
                    "missingReason": None,
                },
                {
                    "sourcePlayerId": "103",
                    "rawRank": None,
                    "displayRank": None,
                    "missingReason": "not_on_board",
                },
            ],
        )
        snapshot.import_snapshot(doc, self.db)
        result = snapshot.query_snapshot(
            self.db,
            season=2027,
            league_id="league-1",
            source_id="mock_draft_board",
            scoring_profile="PPR_1QB",
        )
        self.assertEqual(result["state"], "ok")
        self.assertEqual(result["recordCount"], 2)
        self.assertEqual(result["marketRecordCount"], 1)
        self.assertEqual(result["rows"][0]["adp"], None)
        self.assertEqual(result["rows"][0]["marketMissingReason"], "no_adp")
        self.assertEqual(result["rows"][1]["missingReason"], "not_on_board")
        self.assertIsNone(result["rows"][1]["adp"])
        other = snapshot.query_snapshot(self.db, season=2027, scoring_profile="HALF_PPR")
        self.assertEqual(other["state"], "empty")
        other_league = snapshot.query_snapshot(self.db, season=2027, league_id="nope")
        self.assertEqual(other_league["state"], "empty")

    def test_surface_permission_retracted_and_fallback(self) -> None:
        internal = _base_doc(
            snapshot_id="snap-1",
            publish_status="internal_only",
            surfaces=("internal",),
        )
        snapshot.import_snapshot(internal, self.db)
        denied = snapshot.query_snapshot(self.db, season=2027, surface="public-center")
        self.assertEqual(denied["state"], "empty")
        self.assertEqual(denied["reason"], "not_permitted_for_surface")
        self.assertEqual(denied["permissionDeniedCandidates"], 1)
        internal_ok = snapshot.query_snapshot(self.db, season=2027, surface="internal")
        self.assertEqual(internal_ok["state"], "ok")
        # 发布新版本后撤回，应回退到上一份已发布版本
        published = _base_doc(
            snapshot_id="snap-2",
            captured="2027-08-02T10:00:00Z",
            source_as_of="2027-08-02T09:00:00Z",
        )
        snapshot.import_snapshot(published, self.db)
        newer = _base_doc(
            snapshot_id="snap-3",
            captured="2027-08-03T10:00:00Z",
            source_as_of="2027-08-03T09:00:00Z",
            publish_status="retracted",
        )
        snapshot.import_snapshot(newer, self.db)
        result = snapshot.query_snapshot(self.db, season=2027)
        self.assertEqual(result["state"], "ok")
        self.assertEqual(result["snapshotId"], "snap-2")
        only_retracted = _base_doc(
            snapshot_id="snap-r",
            league_id="league-retracted",
            publish_status="retracted",
        )
        snapshot.import_snapshot(only_retracted, self.db)
        retracted_only = snapshot.query_snapshot(self.db, season=2027, league_id="league-retracted")
        self.assertEqual(retracted_only["state"], "empty")
        self.assertEqual(retracted_only["reason"], "not_permitted_for_surface")

    def test_revision_keeps_old_version_and_requires_parent(self) -> None:
        original = _base_doc(snapshot_id="snap-1")
        snapshot.import_snapshot(original, self.db)
        orphan = _base_doc(snapshot_id="snap-orphan", revision_of="missing-parent")
        rejected = snapshot.import_snapshot(orphan, self.db)
        self.assertEqual(rejected["status"], "validation_failed")
        self.assertIn("revisionOf_not_found", rejected["errors"])
        self.assertEqual(self._count_rows("draft_snapshots"), 1)
        revised = _base_doc(
            snapshot_id="snap-2",
            captured="2027-08-02T10:00:00Z",
            source_as_of="2027-08-02T09:00:00Z",
            revision_of="snap-1",
            entries=[
                {"sourcePlayerId": "101", "rawRank": 1, "displayRank": 1},
                {"sourcePlayerId": "102", "rawRank": 2, "displayRank": 2},
                {"sourcePlayerId": "103", "rawRank": 3, "displayRank": 3},
            ],
        )
        inserted = snapshot.import_snapshot(revised, self.db)
        self.assertEqual(inserted["status"], "inserted")
        self.assertEqual(inserted["revisionOf"], "snap-1")
        self.assertEqual(self._count_rows("draft_snapshots"), 2)
        old = snapshot.read_snapshot(self.db, "snap-1")
        new = snapshot.read_snapshot(self.db, "snap-2")
        self.assertEqual(old["state"], "ok")
        self.assertEqual(old["doc"]["header"]["recordCount"], 2)
        self.assertEqual(new["doc"]["header"]["revisionOf"], "snap-1")
        self.assertEqual(new["doc"]["header"]["recordCount"], 3)
        query = snapshot.query_snapshot(self.db, season=2027)
        self.assertEqual(query["snapshotId"], "snap-2")

    def test_validation_failure_writes_nothing(self) -> None:
        bad = _base_doc()
        bad["header"]["publishStatus"] = "public"
        bad = snapshot.finalize_snapshot(bad)
        result = snapshot.import_snapshot(bad, self.db)
        self.assertEqual(result["status"], "validation_failed")
        self.assertIn("header_invalid_publishStatus", result["errors"])
        self.assertFalse(self.db.exists())
        self.assertEqual(snapshot.read_snapshot(self.db, "snap-1")["state"], "empty")

    def test_schema_version_unchanged_and_new_tables_only(self) -> None:
        snapshot.import_snapshot(_base_doc(), self.db)
        conn = connect(self.db, readonly=True)
        try:
            version = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
            tables = {
                row[0]
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
            }
        finally:
            conn.close()
        self.assertEqual(version["value"], "1")
        self.assertTrue({"draft_snapshots", "draft_snapshot_conflicts"} <= tables)
        self.assertEqual(self._count_rows("draft_snapshot_conflicts"), 0)

    def test_cli_import_query_read_conflicts(self) -> None:
        path = Path(self._tmp.name) / "in.json"
        path.write_text(json.dumps(_base_doc(), ensure_ascii=False), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = snapshot.main(["import", "--db", str(self.db), "--file", str(path)])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["status"], "inserted")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = snapshot.main(["query", "--db", str(self.db), "--season", "2027"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["state"], "ok")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = snapshot.main(["read", "--db", str(self.db), "--snapshot-id", "snap-1"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["snapshotId"], "snap-1")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = snapshot.main(["conflicts", "--db", str(self.db)])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue()), [])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = snapshot.main(["query", "--db", str(self.db), "--season", "2099"])
        self.assertEqual(code, 2)

    def _count_rows(self, table: str) -> int:
        if not self.db.is_file():
            return 0
        conn = connect(self.db, readonly=True)
        try:
            return int(conn.execute(f"SELECT COUNT(*) AS c FROM {table}").fetchone()["c"])
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
