"""WB-03C ESPN 市场字段离线解析测试（合成数据 + 可选本地真实归档，零联网）。"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from src.players import parse_market as pm

REPO_ROOT = Path(__file__).resolve().parents[1]
REAL_ARCHIVE_CANDIDATES = (
    os.environ.get("WB03_MARKET_ARCHIVE", ""),
    str(REPO_ROOT / "espn_raw_w13.json"),
    str(REPO_ROOT.parent / "espn_raw_w13.json"),
)


def _find_real_archive() -> Path | None:
    for candidate in REAL_ARCHIVE_CANDIDATES:
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    return None


def _player(pid: Any, **overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": pid,
        "fullName": "Synthetic Player",
        "defaultPositionId": 2,
        "proTeamId": 4,
        "active": True,
        "eligibleSlots": [2, 20, 21],
        "ownership": {
            "averageDraftPosition": 12.5,
            "auctionValueAverage": 0,
            "percentOwned": 50.0,
            "percentStarted": 10.0,
            "percentChange": 0.0,
        },
        "draftRanksByRankType": {
            "STANDARD": {
                "rank": 12,
                "auctionValue": 20,
                "rankType": "STANDARD",
                "rankSourceId": 0,
                "published": False,
                "slotId": 0,
            },
            "PPR": {
                "rank": 9,
                "auctionValue": 30,
                "rankType": "PPR",
                "rankSourceId": 0,
                "published": False,
                "slotId": 0,
            },
        },
        "stats": [
            {
                "seasonId": 2026,
                "scoringPeriodId": 13,
                "statSplitTypeId": 1,
                "statSourceId": 1,
                "appliedTotal": 20.5,
            },
            {
                "seasonId": 2026,
                "scoringPeriodId": 12,
                "statSplitTypeId": 1,
                "statSourceId": 0,
                "appliedTotal": 14.25,
            },
            {
                "seasonId": 2026,
                "scoringPeriodId": 0,
                "statSplitTypeId": 0,
                "statSourceId": 0,
                "appliedTotal": 180.0,
            },
            {
                "seasonId": 2025,
                "scoringPeriodId": 0,
                "statSplitTypeId": 0,
                "statSourceId": 0,
                "appliedTotal": 150.0,
            },
        ],
        "injuryStatus": "ACTIVE",
    }
    base.update(overrides)
    return base


def _entry(
    player: dict[str, Any] | None,
    *,
    slot: int = 20,
    injury: str | None = "NORMAL",
    status: str = "ACTIVE",
) -> dict[str, Any]:
    pool: dict[str, Any] = {"appliedStatTotal": 0}
    if player is not None:
        pool["player"] = player
    entry: dict[str, Any] = {
        "lineupSlotId": slot,
        "status": status,
        "playerPoolEntry": pool,
    }
    if injury is not None:
        entry["injuryStatus"] = injury
    return entry


def _doc(
    teams: list[list[dict[str, Any]]],
    *,
    league_id: int = 9001,
    season: int = 2026,
    period: int = 13,
    draft_detail: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "id": league_id,
        "seasonId": season,
        "scoringPeriodId": period,
        "teams": [
            {"id": index + 1, "roster": {"entries": entries}} for index, entries in enumerate(teams)
        ],
        "settings": {"isPublic": True, "draftSettings": {"type": "SNAKE", "auctionBudget": 200}},
        "draftDetail": draft_detail
        if draft_detail is not None
        else {"drafted": True, "inProgress": False},
    }


class TestFieldParsers(unittest.TestCase):
    def test_ownership_missing_zero_negative_and_percent_rules(self) -> None:
        parsed = pm.parse_ownership(
            {
                "averageDraftPosition": -3,
                "auctionValueAverage": 0,
                "percentOwned": 0,
                "percentStarted": 12.5,
            }
        )
        adp = parsed["averageDraftPosition"]
        self.assertEqual(adp["kind"], "negative")
        self.assertFalse(adp["validRank"])
        self.assertEqual(adp["raw"], -3)
        self.assertEqual(parsed["auctionValueAverage"]["kind"], "zero")
        self.assertTrue(parsed["auctionValueAverage"]["present"])
        self.assertEqual(parsed["percentOwned"]["kind"], "zero")
        self.assertTrue(parsed["percentOwned"]["present"])
        self.assertEqual(parsed["percentStarted"]["raw"], 12.5)
        change = parsed["percentChange"]
        self.assertFalse(change["present"])
        self.assertEqual(change["kind"], "missing")
        self.assertEqual(change["window"], "unverified")
        self.assertEqual(change["unit"], "espn_raw_number")
        empty = pm.parse_ownership(None)
        self.assertEqual(empty["averageDraftPosition"]["kind"], "missing")
        self.assertFalse(empty["averageDraftPosition"]["validRank"])
        self.assertNotIn("adp", empty)
        self.assertTrue(
            pm.parse_ownership({"averageDraftPosition": 1.5})["averageDraftPosition"]["validRank"]
        )

    def test_draft_ranks_keep_each_type_independently(self) -> None:
        ranks = pm.parse_draft_ranks(
            {
                "STANDARD": {
                    "rank": 1,
                    "auctionValue": 57,
                    "rankType": "STANDARD",
                    "rankSourceId": 0,
                    "published": False,
                    "slotId": 0,
                },
                "PPR": {
                    "rank": 2,
                    "auctionValue": 61,
                    "rankType": "PPR",
                    "rankSourceId": 7,
                    "published": True,
                    "slotId": 3,
                },
            }
        )
        standard = ranks["byType"]["STANDARD"]
        ppr = ranks["byType"]["PPR"]
        self.assertEqual(standard["auctionValue"], 57)
        self.assertEqual(ppr["auctionValue"], 61)
        self.assertEqual(ppr["rankSourceId"], 7)
        self.assertTrue(ppr["published"])
        self.assertEqual(ranks["missingExpectedTypes"], ["ELIMINATION", "SUPERFLEX"])
        self.assertNotIn("ELIMINATION", ranks["byType"])
        self.assertEqual(pm.parse_draft_ranks(None)["byType"], {})

    def test_stat_buckets_are_isolated_and_duplicate_keys_diagnosed(self) -> None:
        stats = [
            {
                "seasonId": 2026,
                "scoringPeriodId": 0,
                "statSplitTypeId": 0,
                "statSourceId": 0,
                "appliedTotal": 100,
            },
            {
                "seasonId": 2026,
                "scoringPeriodId": 0,
                "statSplitTypeId": 0,
                "statSourceId": 1,
                "appliedTotal": 110,
            },
            {
                "seasonId": 2026,
                "scoringPeriodId": 13,
                "statSplitTypeId": 1,
                "statSourceId": 0,
                "appliedTotal": 15,
            },
            {
                "seasonId": 2026,
                "scoringPeriodId": 12,
                "statSplitTypeId": 1,
                "statSourceId": 0,
                "appliedTotal": 9,
            },
            {
                "seasonId": 2026,
                "scoringPeriodId": 13,
                "statSplitTypeId": 1,
                "statSourceId": 1,
                "appliedTotal": 18,
            },
            {
                "seasonId": 2025,
                "scoringPeriodId": 0,
                "statSplitTypeId": 0,
                "statSourceId": 0,
                "appliedTotal": 90,
            },
            {
                "seasonId": 2026,
                "scoringPeriodId": 0,
                "statSplitTypeId": 2,
                "statSourceId": 1,
                "appliedTotal": 111,
            },
            {
                "seasonId": 2026,
                "scoringPeriodId": 12,
                "statSplitTypeId": 1,
                "statSourceId": 0,
                "appliedTotal": 9.5,
            },
        ]
        parsed = pm.parse_stats(stats, snapshot_season=2026, snapshot_period=13)
        categories = [bucket["category"] for bucket in parsed["buckets"]]
        self.assertEqual(
            categories,
            [
                "season_actual_total",
                "season_projection_split0",
                "weekly_actual",
                "weekly_actual_prior_period",
                "weekly_projection",
                "previous_season_season_actual_total",
                "season_projection_split2",
            ],
        )
        self.assertEqual(parsed["duplicateKeyCount"], 1)
        self.assertEqual(parsed["duplicateKeys"][0]["key"], "2026|12|1|0")
        self.assertEqual(parsed["duplicateKeys"][0]["firstAppliedTotal"], 9)
        self.assertEqual(parsed["duplicateKeys"][0]["duplicateAppliedTotal"], 9.5)
        # 不产生任何合计字段
        self.assertNotIn("total", parsed)
        zero_blocks = pm.parse_stats("bad", snapshot_season=2026, snapshot_period=13)
        self.assertEqual(zero_blocks["bucketCount"], 0)

    def test_sensitive_scanner_and_draft_detail_notes(self) -> None:
        self.assertEqual(pm.scan_sensitive_fields({"players": [{"espnId": "1"}]}), [])
        findings = pm.scan_sensitive_fields(
            {"members": [], "roster": {"acquired": [{"owner": "x"}]}}
        )
        self.assertEqual(findings, ["$.members", "$.roster.acquired[0].owner"])
        detail = pm._parse_draft_detail({"draftDetail": {"drafted": True, "inProgress": False}})
        self.assertFalse(detail["pickLevelAvailable"])
        self.assertEqual(detail["keys"], ["drafted", "inProgress"])
        self.assertTrue(
            pm._parse_draft_detail({"draftDetail": {"drafted": False, "picks": []}})[
                "pickLevelAvailable"
            ]
        )


class TestParseArchiveSynthetic(unittest.TestCase):
    def _sample_doc(self) -> dict[str, Any]:
        personal = _player(
            101,
            fullName="Synthetic Runner",
            stats=[
                {
                    "seasonId": 2026,
                    "scoringPeriodId": 0,
                    "statSplitTypeId": 0,
                    "statSourceId": 0,
                    "appliedTotal": 180.0,
                },
                {
                    "seasonId": 2026,
                    "scoringPeriodId": 13,
                    "statSplitTypeId": 1,
                    "statSourceId": 1,
                    "appliedTotal": 20.5,
                },
            ],
        )
        personal2 = _player(
            202, fullName="Second Player", defaultPositionId=4, eligibleSlots=[4, 25, 20]
        )
        personal2["injuryStatus"] = "QUESTIONABLE"
        dst = _player(
            -16016,
            fullName="Vikings D/ST",
            defaultPositionId=16,
            proTeamId=16,
            eligibleSlots=[16, 20, 21],
        )
        del dst["injuryStatus"]
        dst["ownership"] = {}
        dst["draftRanksByRankType"] = {}
        dst["stats"] = []
        unknown_dst = _player(
            -99999,
            fullName="Mystery D/ST",
            defaultPositionId=16,
            proTeamId=999,
            eligibleSlots=[16, 20],
        )
        del unknown_dst["injuryStatus"]
        bad_personal = _player(0, fullName="Zero Id", eligibleSlots=[2, 20])
        teams = [
            [
                _entry(personal, slot=2, injury="NORMAL"),
                _entry(dst, slot=16, injury=None),
                _entry(None, slot=20),
            ],
            [
                _entry(personal2, slot=20, injury="QUESTIONABLE"),
                _entry(unknown_dst, slot=16, injury=None),
                _entry(bad_personal, slot=20),
                _entry(personal, slot=20, injury="NORMAL"),
            ],
        ]
        return _doc(teams, league_id=9001, season=2026, period=13)

    def test_nested_roster_parse_counts_entities_and_diagnostics(self) -> None:
        doc = self._sample_doc()
        doc["members"] = [{"owner": "someone"}]
        parsed = pm.parse_archive(doc, source="unit", source_file="synthetic.json")
        self.assertEqual(parsed["schema"], "wb03-market-snapshot-1")
        meta = parsed["meta"]
        self.assertEqual(meta["leagueId"], 9001)
        self.assertEqual(meta["season"], 2026)
        self.assertEqual(meta["scoringPeriodId"], 13)
        self.assertIsNone(meta["observedAt"])
        self.assertIn("不留", meta["observedAtNote"].replace("不以本机时间冒充", "不留"))
        self.assertEqual(
            meta["settingsSummary"], {"isPublic": True, "draftType": "SNAKE", "auctionBudget": 200}
        )
        self.assertFalse(meta["draftDetail"]["pickLevelAvailable"])
        self.assertEqual(meta["diagnostics"]["rosterEntryCount"], 7)
        self.assertEqual(meta["diagnostics"]["missingPlayerPayloadCount"], 1)
        self.assertEqual(meta["diagnostics"]["invalidPersonalIdCount"], 1)
        self.assertEqual(meta["diagnostics"]["duplicateRowCount"], 1)
        self.assertEqual(meta["diagnostics"]["duplicateIds"], ["101"])
        self.assertEqual(meta["diagnostics"]["unknownSlots"], ["25"])
        players = parsed["players"]
        self.assertEqual(len(players), 6)
        by_type = {}
        for item in players:
            by_type.setdefault(item["entityType"], []).append(item)
        self.assertEqual(len(by_type["team_entity"]), 2)
        self.assertEqual(len(by_type["player"]), 3)
        self.assertEqual(len(by_type["invalid_player_id"]), 1)
        dst = next(item for item in players if item["espnId"] == -16016)
        self.assertEqual(dst["playerKey"], "DST:MIN")
        self.assertEqual(dst["identityStatus"], "ok")
        self.assertTrue(dst["injury"]["teamEntityMissingNotAnomaly"])
        self.assertIsNone(dst["injury"]["playerInjuryStatus"])
        self.assertTrue(dst["eligibleSlots"]["teamEntitySlot"])
        self.assertEqual(dst["eligibleSlots"]["positions"], [])
        self.assertEqual(dst["eligibleSlots"]["positionGroups"], ["D/ST"])
        unknown = next(item for item in players if item["espnId"] == -99999)
        self.assertEqual(unknown["identityStatus"], "pending_review")
        self.assertEqual(unknown["playerKey"], "")
        first = next(item for item in players if item["espnId"] == "101")
        self.assertEqual(first["playerKey"], "espn:101")
        self.assertEqual(first["sources"]["source"], "unit")
        self.assertEqual(first["ownership"]["auctionValueAverage"]["kind"], "zero")
        self.assertEqual(first["rosterSlot"], {"slotId": 2, "slot": "RB", "status": "ACTIVE"})
        self.assertEqual(first["injury"]["playerInjuryStatus"], "ACTIVE")
        self.assertEqual(first["injury"]["rosterEntryInjuryStatus"], "NORMAL")
        self.assertIsNone(first["nflverseStatus"])
        self.assertEqual(pm.scan_sensitive_fields(parsed), [])
        self.assertNotIn("members", json.dumps(parsed))
        # 同一 espnId 在册两次：保留两条原始记录并计数，不在解析阶段去重
        self.assertEqual(meta["diagnostics"]["duplicateRowCount"], 1)

    def test_summary_counts_and_dictionary_for_synthetic_sample(self) -> None:
        parsed = pm.parse_archive(self._sample_doc(), source="unit")
        summary = pm.summarize_market_snapshot(parsed)
        self.assertEqual(summary["schema"], "wb03-market-summary-1")
        counts = summary["counts"]
        self.assertEqual(counts["teams"], 2)
        self.assertEqual(counts["rosterEntries"], 7)
        self.assertEqual(counts["teamEntities"], 2)
        self.assertEqual(counts["personalPlayers"], 3)
        self.assertEqual(counts["invalidPersonalId"], 1)
        self.assertEqual(counts["missingPlayerPayload"], 1)
        self.assertEqual(
            summary["draftRanks"]["standardVsPprAuctionValue"], {"compared": 5, "diff": 5}
        )
        self.assertEqual(summary["adp"]["positive"], 5)
        self.assertEqual(summary["auctionValueAverage"]["kinds"], {"missing": 1, "zero": 5})
        self.assertIsNone(summary["sample"]["gibbs"])
        markdown = pm.format_market_dictionary_markdown(summary)
        self.assertIn("## 字段覆盖与规则", markdown)
        self.assertIn("禁止混用四类", markdown)
        self.assertIn("真实 0", markdown)
        self.assertIn("不叠加", markdown)
        self.assertNotIn("members", markdown)

    def test_corrupt_empty_and_unreadable_inputs_are_reported(self) -> None:
        with self.assertRaises(pm.MarketParseError) as ctx:
            pm.parse_archive(None)
        self.assertEqual(ctx.exception.reason, "corrupt_structure")
        with self.assertRaises(pm.MarketParseError) as ctx:
            pm.parse_archive({"teams": "not-array"})
        self.assertEqual(ctx.exception.detail, "teams_not_array")
        with self.assertRaises(pm.MarketParseError) as ctx:
            pm.parse_archive(_doc([[]]))
        self.assertEqual(ctx.exception.reason, "empty_sample")
        with self.assertRaises(pm.MarketParseError) as ctx:
            pm.parse_archive({"teams": [{"roster": {"entries": "bad"}}]})
        self.assertEqual(ctx.exception.reason, "empty_sample")
        broken = _doc([[{"lineupSlotId": 20, "playerPoolEntry": {}}]])
        parsed = pm.parse_archive(broken)
        self.assertEqual(parsed["players"], [])
        self.assertEqual(parsed["meta"]["diagnostics"]["missingPlayerPayloadCount"], 1)

    def test_load_archive_file_errors_are_explicit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            good = root / "ok.json"
            good.write_text(json.dumps({"teams": []}), encoding="utf-8")
            self.assertEqual(pm.load_archive(good), {"teams": []})
            with self.assertRaises(pm.MarketParseError) as ctx:
                pm.load_archive(root / "missing.json")
            self.assertEqual(ctx.exception.reason, "archive_missing")
            empty = root / "empty.json"
            empty.write_text("", encoding="utf-8")
            with self.assertRaises(pm.MarketParseError) as ctx:
                pm.load_archive(empty)
            self.assertEqual(ctx.exception.reason, "archive_empty")
            corrupt = root / "corrupt.json"
            corrupt.write_text("{not-json", encoding="utf-8")
            with self.assertRaises(pm.MarketParseError) as ctx:
                pm.load_archive(corrupt)
            self.assertEqual(ctx.exception.reason, "invalid_json")
            array = root / "array.json"
            array.write_text("[1, 2]", encoding="utf-8")
            with self.assertRaises(pm.MarketParseError) as ctx:
                pm.load_archive(array)
            self.assertEqual(ctx.exception.reason, "corrupt_structure")
            with mock.patch.object(Path, "open", side_effect=PermissionError("denied")):
                with self.assertRaises(pm.MarketParseError) as ctx:
                    pm.load_archive(good)
            self.assertEqual(ctx.exception.reason, "permission_denied")
        # 损坏归档不会影响已有有效解析结果，也不写入任何文件
        with tempfile.TemporaryDirectory() as tmp:
            previous_cwd = os.getcwd()
            try:
                os.chdir(tmp)
                parsed = pm.parse_archive(self._sample_doc(), source="unit")
                summary = pm.summarize_market_snapshot(parsed)
                self.assertEqual(summary["counts"]["rosterEntries"], 7)
                self.assertEqual(os.listdir(tmp), [])
            finally:
                os.chdir(previous_cwd)


class TestSnapshotStoreIsolation(unittest.TestCase):
    def test_idempotent_import_late_old_snapshot_and_scope_isolation(self) -> None:
        doc = _doc(
            [[_entry(_player(101)), _entry(_player(202, fullName="Second"))]], league_id=9001
        )
        store = pm.MarketSnapshotStore()
        parsed = pm.parse_archive(doc, source="unit")
        first = store.ingest(parsed)
        self.assertEqual(first["status"], "inserted")
        self.assertEqual(store.row_count(), 2)
        self.assertEqual(store.ingest(parsed)["status"], "unchanged")
        self.assertEqual(store.row_count(), 2)
        # 同键同观测时间但内容不同：保留既有快照，不覆盖
        changed = json.loads(json.dumps(doc))
        changed["teams"][0]["roster"]["entries"][0]["playerPoolEntry"]["player"]["ownership"][
            "auctionValueAverage"
        ] = 33
        parsed_changed = pm.parse_archive(changed, source="unit")
        conflict = store.ingest(parsed_changed)
        self.assertEqual(conflict["status"], "conflict_same_period_kept_existing")
        self.assertEqual(store.row_count(), 2)
        self.assertEqual(
            store.all_player_records()[0]["ownership"]["auctionValueAverage"]["raw"], 0
        )
        # 有观测时间时：新观测替换当前视图，晚到的旧观测被跳过
        newer = pm.parse_archive(
            changed,
            source="unit_time",
            observed_at="2026-12-18T09:00:00Z",
        )
        self.assertEqual(store.ingest(newer)["status"], "inserted")
        late_doc = json.loads(json.dumps(changed))
        late_doc["teams"][0]["roster"]["entries"][0]["playerPoolEntry"]["player"]["ownership"][
            "auctionValueAverage"
        ] = 77
        late_old = pm.parse_archive(
            late_doc, source="unit_time", observed_at="2026-12-18T08:00:00Z"
        )
        self.assertEqual(store.ingest(late_old)["status"], "stale_skipped")
        self.assertEqual(store.ingest(newer)["status"], "unchanged")
        even_newer = pm.parse_archive(
            late_doc, source="unit_time", observed_at="2026-12-18T10:00:00Z"
        )
        self.assertEqual(store.ingest(even_newer)["status"], "replaced_newer")
        timed_rows = [
            row
            for row in store.all_player_records()
            if row["espnId"] == "101" and row["sources"]["source"] == "unit_time"
        ]
        self.assertEqual(len(timed_rows), 1)
        self.assertEqual(timed_rows[0]["ownership"]["auctionValueAverage"]["raw"], 77)
        self.assertEqual(timed_rows[0]["sources"]["observedAt"], "2026-12-18T10:00:00Z")
        # 不同赛季 / 联盟 / 周次 / 来源隔离
        base_rows = store.row_count()
        for changed_doc, source in (
            (_doc([[_entry(_player(101))]], league_id=9001, season=2025), "unit"),
            (_doc([[_entry(_player(101))]], league_id=9002), "unit"),
            (_doc([[_entry(_player(101))]], league_id=9001, period=14), "unit"),
            (_doc([[_entry(_player(101))]], league_id=9001), "unit_other_source"),
        ):
            result = store.ingest(pm.parse_archive(changed_doc, source=source))
            self.assertEqual(result["status"], "inserted")
            self.assertEqual(store.row_count(), base_rows + 1)
            base_rows = store.row_count()
        self.assertEqual(len(store.snapshots()), 6)

    def test_synthetic_temp_sqlite_idempotency_and_cleanup(self) -> None:
        doc = _doc([[_entry(_player(101)), _entry(_player(202))]], league_id=9001)
        parsed = pm.parse_archive(doc, source="unit")
        store = pm.MarketSnapshotStore()
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "wb03_synthetic.db"
            connection = sqlite3.connect(db_path)
            try:
                connection.execute(
                    "CREATE TABLE market_observation ("
                    "source TEXT, league_id INTEGER, season INTEGER, period INTEGER, espn_id TEXT, "
                    "adp REAL, PRIMARY KEY (source, league_id, season, period, espn_id))"
                )
                for _ in range(3):
                    result = store.ingest(parsed)
                    if result["status"] == "inserted":
                        for row in parsed["players"]:
                            connection.execute(
                                "INSERT OR IGNORE INTO market_observation VALUES (?, ?, ?, ?, ?, ?)",
                                (
                                    parsed["meta"]["source"],
                                    parsed["meta"]["leagueId"],
                                    parsed["meta"]["season"],
                                    parsed["meta"]["scoringPeriodId"],
                                    row["espnId"],
                                    row["ownership"]["averageDraftPosition"]["raw"],
                                ),
                            )
                    connection.commit()
                count = connection.execute("SELECT COUNT(*) FROM market_observation").fetchone()[0]
                self.assertEqual(count, 2)
                stored = connection.execute(
                    "SELECT espn_id, adp FROM market_observation ORDER BY espn_id"
                ).fetchall()
                self.assertEqual([row[0] for row in stored], ["101", "202"])
                self.assertEqual(stored[0][1], 12.5)
            finally:
                connection.close()
            self.assertTrue(db_path.exists())
            self.assertTrue(all(db_path.parent.iterdir()))
        self.assertFalse(db_path.exists())
        self.assertFalse(db_path.parent.exists())

    def test_source_tree_has_no_network_or_database_dependencies(self) -> None:
        for name in ("identity.py", "registry.py", "lineup.py", "parse_market.py"):
            source = (REPO_ROOT / "src" / "players" / name).read_text(encoding="utf-8")
            for forbidden in ("import requests", "urllib", "http.client", "socket", "sqlite3"):
                self.assertNotIn(forbidden, source, f"{name} should not use {forbidden}")
            self.assertNotIn("SCHEMA_VERSION", source, name)


class TestRealW13Archive(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.archive = _find_real_archive()
        if cls.archive is None:
            raise unittest.SkipTest(
                "local ESPN W13 archive not present; real-archive acceptance skipped"
            )
        cls.parsed = pm.parse_archive(
            pm.load_archive(cls.archive),
            source="espn_raw_w13",
            source_file=cls.archive.name,
        )
        cls.summary = pm.summarize_market_snapshot(cls.parsed)
        cls.by_id = {str(item["espnId"]): item for item in cls.parsed["players"]}

    def test_double_acceptance_counts(self) -> None:
        summary = self.summary
        counts = summary["counts"]
        self.assertEqual(counts["teams"], 16)
        self.assertEqual(counts["rosterEntries"], 371)
        self.assertEqual(counts["teamEntities"], 19)
        self.assertEqual(counts["personalPlayers"], 352)
        self.assertEqual(counts["invalidPersonalId"], 0)
        self.assertEqual(counts["missingPlayerPayload"], 0)
        self.assertEqual(counts["duplicateRows"], 0)
        self.assertEqual(counts["unknownSlots"], ["25"])
        self.assertEqual(summary["adp"]["positive"], 371)
        self.assertEqual(summary["adp"]["nonPositive"], 0)
        self.assertEqual(summary["auctionValueAverage"]["kinds"], {"positive": 258, "zero": 113})
        ranks = summary["draftRanks"]
        self.assertEqual(ranks["types"], ["STANDARD", "PPR", "ELIMINATION", "SUPERFLEX"])
        for rank_type in ranks["types"]:
            self.assertEqual(ranks["typeCounts"][rank_type], 371, rank_type)
            self.assertEqual(ranks["published"][rank_type], {"False": 371}, rank_type)
            self.assertEqual(ranks["rankSourceIds"][rank_type], {"0": 371}, rank_type)
        self.assertTrue(ranks["allTypesPublishedFalse"])
        self.assertEqual(ranks["standardVsPprAuctionValue"], {"compared": 371, "diff": 99})
        self.assertEqual(
            summary["percent"],
            {
                "present": {"percentOwned": 371, "percentStarted": 371, "percentChange": 371},
                "zero": {"percentOwned": 0, "percentStarted": 0, "percentChange": 39},
            },
        )
        self.assertEqual(summary["stats"]["duplicateStatKeyCount"], 0)
        self.assertEqual(
            summary["stats"]["categoryCounts"],
            {
                "previous_season_season_actual_total": 319,
                "previous_season_season_projection_split0": 318,
                "season_actual_total": 352,
                "season_projection_split0": 350,
                "season_projection_split2": 338,
                "weekly_actual": 25,
                "weekly_actual_prior_period": 350,
                "weekly_projection": 700,
            },
        )
        meta = self.parsed["meta"]
        self.assertEqual(meta["leagueId"], 1669256142)
        self.assertEqual(meta["season"], 2026)
        self.assertEqual(meta["scoringPeriodId"], 13)
        self.assertIsNone(meta["observedAt"])
        self.assertEqual(meta["draftDetail"]["drafted"], True)
        self.assertEqual(meta["draftDetail"]["inProgress"], False)
        self.assertFalse(meta["draftDetail"]["pickLevelAvailable"])
        self.assertEqual(summary["privacy"]["sensitiveFindings"], 0)

    def test_gibbs_independent_fields_and_entity_split(self) -> None:
        gibbs = self.by_id["4429795"]
        ownership = gibbs["ownership"]
        self.assertEqual(gibbs["entityType"], "player")
        self.assertEqual(gibbs["playerKey"], "espn:4429795")
        self.assertEqual(ownership["averageDraftPosition"]["raw"], 1.66)
        self.assertEqual(ownership["auctionValueAverage"]["raw"], 75.23)
        self.assertEqual(ownership["percentOwned"]["raw"], 99.95)
        self.assertEqual(ownership["percentStarted"]["raw"], 99.03)
        self.assertEqual(ownership["percentChange"]["raw"], 0.0)
        self.assertEqual(ownership["percentChange"]["kind"], "zero")
        standard = gibbs["draftRanks"]["byType"]["STANDARD"]
        self.assertEqual(standard["auctionValue"], 57)
        self.assertEqual(standard["rank"], 1)
        self.assertFalse(standard["published"])
        self.assertNotEqual(ownership["auctionValueAverage"]["raw"], standard["auctionValue"])
        self.assertEqual(gibbs["eligibleSlots"]["positions"], ["RB"])
        self.assertEqual(set(gibbs["eligibleSlots"]["lineupOnlySlots"]), {"FLEX", "OP", "RB/WR"})
        self.assertFalse(gibbs["eligibleSlots"]["multiPosition"])
        sample = self.summary["sample"]["gibbs"]
        self.assertEqual(sample["averageDraftPosition"], 1.66)
        self.assertEqual(sample["auctionValueAverage"], 75.23)
        self.assertEqual(sample["standardDraftRankAuctionValue"], 57)
        # 19 个球队防守组不进入个人键命名空间、缺球员伤病不算异常
        dst_rows = [item for item in self.parsed["players"] if item["entityType"] == "team_entity"]
        self.assertEqual(len(dst_rows), 19)
        for row in dst_rows:
            self.assertTrue(str(row["playerKey"]).startswith("DST:"), row["espnId"])
            self.assertTrue(row["injury"]["teamEntityMissingNotAnomaly"])
        self.assertTrue(
            all(
                not str(item["playerKey"]).startswith("DST:")
                for item in self.parsed["players"]
                if item["entityType"] == "player"
            )
        )

    def test_actual_and_projected_buckets_never_mix(self) -> None:
        gibbs = self.by_id["4429795"]
        buckets = gibbs["stats"]["buckets"]
        self.assertEqual(gibbs["stats"]["duplicateKeyCount"], 0)
        for bucket in buckets:
            if bucket["sourceKind"] == "projected":
                self.assertEqual(bucket["statSourceId"], 1)
                self.assertNotIn(
                    bucket["category"],
                    ("season_actual_total", "weekly_actual", "weekly_actual_prior_period"),
                )
            if bucket["sourceKind"] == "actual":
                self.assertEqual(bucket["statSourceId"], 0)
                self.assertNotIn(
                    bucket["category"],
                    ("weekly_projection", "season_projection_split0", "season_projection_split2"),
                )
        categories = {bucket["category"] for bucket in buckets}
        self.assertIn("season_actual_total", categories)
        self.assertIn("season_projection_split0", categories)
        self.assertIn("season_projection_split2", categories)
        self.assertIn("weekly_projection", categories)
        # weekly actual only exists for the current period; prior weeks labeled separately
        for bucket in buckets:
            if bucket["category"] == "weekly_actual":
                self.assertEqual(bucket["scoringPeriodId"], 13)
            if bucket["category"] == "weekly_actual_prior_period":
                self.assertNotEqual(bucket["scoringPeriodId"], 13)
        self.assertEqual(pm.scan_sensitive_fields(self.parsed), [])
        self.assertNotIn("members", json.dumps(self.parsed, ensure_ascii=False)[:2000])


if __name__ == "__main__":
    unittest.main()
