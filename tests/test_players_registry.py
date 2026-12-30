"""WB-03A/03B 统一身份、基础名单、位置资格与 DST 实体离线测试（零联网）。"""

from __future__ import annotations

import contextlib
import csv
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any

from src.common import config
from src.common.constants import SLOT_MAP
from src.db.schema import SCHEMA_VERSION
from src.players import cli, identity, lineup, registry

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).with_name("fixtures")
VECTORS = json.loads((FIXTURES / "wb03_shared_vectors.json").read_text(encoding="utf-8"))
THRESHOLD_TEXT = "未入图鉴，具体门槛待核实"


def _assert_subset(actual: dict[str, Any], expected: dict[str, Any], label: str = "") -> None:
    for key, value in expected.items():
        if key not in actual:
            raise AssertionError(f"{label}: missing key {key}")
        if actual[key] != value:
            raise AssertionError(f"{label}: key {key} expected {value!r}, got {actual[key]!r}")


UNMATCHED_FIXTURE = FIXTURES / "wb03_unmatched20_players.json"


def _build_fixture_parquet() -> Path | None:
    """CI 无本地 nflverse 缓存时，用 20 人公开身份元数据子集构造临时 parquet。"""
    try:
        import pyarrow as pa  # type: ignore[import-untyped]
        import pyarrow.parquet as pq  # type: ignore[import-untyped]
    except Exception:
        return None
    payload = json.loads(UNMATCHED_FIXTURE.read_text(encoding="utf-8"))
    fd, path = tempfile.mkstemp(prefix="wb03_unmatched20_", suffix=".parquet")
    os.close(fd)
    pq.write_table(pa.Table.from_pylist(payload["rows"]), path)
    return Path(path)


def _find_players_parquet() -> tuple[Path | None, bool]:
    """返回 (parquet 路径, 是否为完整本地缓存)。"""
    candidates = [
        os.environ.get("WB03_PLAYERS_PARQUET", ""),
        str(REPO_ROOT / "_pbp_cache" / "players.parquet"),
        str(REPO_ROOT.parent / "_pbp_cache" / "players.parquet"),
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return Path(candidate), True
    return _build_fixture_parquet(), False


class TestSharedIdentityVectors(unittest.TestCase):
    def test_classify_espn_id_matches_js_contract(self) -> None:
        for item in VECTORS["classifyEspnId"]:
            with self.subTest(label=item["label"]):
                self.assertEqual(identity.classify_espn_id(item["input"]), item["expected"])

    def test_classify_source_id_matches_js_contract(self) -> None:
        for item in VECTORS["classifySourceId"]:
            with self.subTest(label=item["label"]):
                self.assertEqual(
                    identity.classify_source_id(item["input"], item["record"]), item["expected"]
                )

    def test_team_alias_and_name_compare_match_js_contract(self) -> None:
        for item in VECTORS["teamCompare"]:
            with self.subTest(source=item["source"], atlas=item["atlas"]):
                self.assertEqual(
                    identity.team_compare_kind(item["source"], item["atlas"]), item["expected"]
                )
        for item in VECTORS["nameCompare"]:
            with self.subTest(source=item["source"], atlas=item["atlas"]):
                self.assertEqual(
                    identity.name_compare_kind(item["source"], item["atlas"]), item["expected"]
                )

    def test_identity_index_conflicts_same_names_and_resolution(self) -> None:
        index = identity.build_identity_index(VECTORS["identityIndex"]["roster"])
        diagnostics = index["diagnostics"]
        self.assertEqual(index["schema"], "wb02-identity-index-1")
        # 同一冲突 espn_id 会为两个 atlasId 各记录一条诊断
        self.assertEqual(diagnostics["conflictCount"], 2)
        self.assertEqual(diagnostics["sameNameGroupCount"], 3)
        self.assertEqual(diagnostics["uniqueAtlasIdCount"], 6)
        self.assertEqual(diagnostics["uniqueEspnIdCount"], 5)
        self.assertEqual(diagnostics["missingAtlasIdRows"], 0)
        for item in VECTORS["identityIndex"]["cases"]:
            with self.subTest(label=item["label"]):
                expected = item["expected"]
                if item["method"] == "resolveEspnId":
                    opts = {"record": item["record"]} if item.get("record") else {}
                    result = identity.resolve_espn_id(index, item["input"], opts)
                    self.assertEqual(result["status"], expected["status"])
                    if "atlasId" in expected:
                        self.assertEqual(result["atlasId"], expected["atlasId"])
                    if "candidateAtlasIds" in expected:
                        self.assertEqual(
                            sorted(c["atlasId"] for c in result["candidates"]),
                            expected["candidateAtlasIds"],
                        )
                elif item["method"] == "findNameCandidates":
                    self.assertEqual(
                        sorted(
                            c["atlasId"]
                            for c in identity.find_name_candidates(index, item["input"])
                        ),
                        expected["atlasIds"],
                    )
                else:
                    result = identity.resolve_atlas_id(index, item["input"])
                    self.assertEqual(result["status"], expected["status"])
                    if "espnId" in expected:
                        self.assertEqual(result["espnId"], expected["espnId"])

    def test_team_entity_resolution_contract(self) -> None:
        for item in VECTORS["teamEntity"]:
            with self.subTest(label=item["label"]):
                result = identity.resolve_team_entity(item["record"])
                _assert_subset(result, item["expected"], item["label"])

    def test_personal_key_contract(self) -> None:
        for item in VECTORS["personalKey"]:
            with self.subTest(label=item["label"]):
                result = identity.resolve_personal_key(item["gsisId"], item["espnId"])
                _assert_subset(result, item["expected"], item["label"])


class TestLineupSlotsAndEligibility(unittest.TestCase):
    def test_slot_classification_shared_vectors(self) -> None:
        for item in VECTORS["slotClassification"]:
            with self.subTest(label=item["label"]):
                result = lineup.classify_slots(item["slots"])
                _assert_subset(result, item["expected"], item["label"])

    def test_eligibility_multi_select_union_dedup_by_scope(self) -> None:
        fixture = VECTORS["eligibilityFilter"]
        selected = [tuple(case["selected"]) for case in fixture["cases"]]
        for case, chosen in zip(fixture["cases"], selected, strict=True):
            with self.subTest(selected=chosen):
                rows = lineup.filter_by_eligibility(fixture["rows"], list(chosen), fixture["scope"])
                self.assertEqual([row["id"] for row in rows], case["expectedIds"])
        # 无完整可信 scope 时不启用资格筛选（原样返回）
        rows = lineup.filter_by_eligibility(fixture["rows"], ["DE"], None)
        self.assertEqual([row["id"] for row in rows], ["syn-1", "syn-2", "syn-3", "syn-4"])

    def test_position_mapping_document_separates_slots_and_keeps_rare_codes(self) -> None:
        doc = lineup.build_position_mapping_document()
        self.assertEqual(doc["schema"], "wb03-position-map-1")
        self.assertEqual(len(doc["slots"]), len(SLOT_MAP))
        by_id = {slot["slotId"]: slot for slot in doc["slots"]}
        self.assertEqual(by_id[16]["kind"], "team_entity")
        self.assertEqual(by_id[16]["positions"], ["D/ST"])
        self.assertEqual(by_id[20]["kind"], "non_position")
        self.assertEqual(by_id[23]["kind"], "lineup_only")
        self.assertEqual(by_id[10]["positions"], ["LB"])
        self.assertEqual(
            doc["unknownPolicy"]["ambiguousRawPositions"]["EDGE"]["atlasMapping"], "DL"
        )
        self.assertEqual(doc["unknownPolicy"]["ambiguousRawPositions"]["CB"]["atlasMapping"], "DB")
        self.assertEqual(doc["subPositionGroups"]["DE"], "DL")
        self.assertEqual(doc["subPositionGroups"]["S"], "DB")
        # 八位置枚举保持不变
        self.assertEqual(
            [pos["code"] for pos in doc["atlasPositions"]],
            ["QB", "RB", "WR", "TE", "DL", "LB", "DB", "K"],
        )


class TestRegistryAgainstFrozenData(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.parquet, cls.full_parquet = _find_players_parquet()
        fixture_path = cls.parquet
        if fixture_path is not None and not cls.full_parquet:
            cls.addClassCleanup(fixture_path.unlink, missing_ok=True)
        cls.registry = registry.build_registry(REPO_ROOT, players_parquet=cls.parquet)
        cls.summary = registry.summarize_registry(cls.registry)
        cls.audit = registry.audit_unmatched_players(cls.registry)
        cls.records_by_id = {record["espnId"]: record for record in cls.audit["records"]}

    def test_legacy_wb02_alignment_recomputed_identically(self) -> None:
        alignment = self.audit["legacyAlignment"]
        # 2026-12-30 整合 Prod 最新快照（week 15 名册更新）后的对齐结果
        self.assertEqual(alignment["rowCount"], 1009)
        self.assertEqual(
            alignment["statusCounts"],
            {"team_entity": 56, "invalid_id": 0, "conflict": 0, "unmatched": 30, "linked": 923},
        )
        self.assertEqual(alignment["uniqueValidEspnIdCount"], 413)
        self.assertEqual(alignment["uniqueLinkedAtlasIdCount"], 395)

    def test_atlas_890_retained_and_base_list_conditions_separated(self) -> None:
        self.assertEqual(self.summary["atlasRowCount"], 890)
        self.assertEqual(self.summary["hasAtlasNodes"], 890)
        self.assertEqual(self.summary["conflictRecords"], 0)
        self.assertEqual(self.summary["mappingConflictCount"], 0)
        self.assertEqual(
            self.summary["nodeKeyKinds"].get("dst_team_code"), self.summary["teamEntityNodes"]
        )
        for node in self.registry["nodes"].values():
            if node["entityType"] == "player":
                self.assertNotEqual(node["playerKey"], "")
                self.assertTrue(
                    identity.is_gsis_id(node["playerKey"]) or node["playerKey"].startswith("espn:"),
                    node["playerKey"],
                )
            else:
                self.assertTrue(node["playerKey"].startswith("DST:"), node["playerKey"])
        if self.full_parquet:
            # 上游 nflverse players.parquet 会随版本变动，只断言结构不变量，不绑死实时行数
            self.assertEqual(
                self.summary["totalNodes"],
                self.summary["personalNodes"] + self.summary["teamEntityNodes"],
            )
            self.assertEqual(
                self.summary["baseOnlyNodes"],
                self.summary["personalNodes"] - self.summary["hasAtlasNodes"],
            )
            team_codes = [
                node["teamCode"]
                for node in self.registry["nodes"].values()
                if node["entityType"] == "team_entity"
            ]
            self.assertEqual(len(team_codes), len(set(team_codes)))
            self.assertTrue(set(team_codes) <= identity.NFL_TEAM_CODES)
            self.assertGreaterEqual(len(team_codes), 20)
            self.assertLessEqual(len(team_codes), 32)
            self.assertGreaterEqual(self.summary["pendingRecords"], 0)

    def test_atlas_entries_never_demoted_by_base_registry(self) -> None:
        burrow = registry.public_identity_snapshot(self.registry, "00-0036442")
        self.assertIsNotNone(burrow)
        assert burrow is not None
        self.assertEqual(burrow["name"], "Joe Burrow")
        self.assertEqual(burrow["pos"], "QB")
        self.assertEqual(burrow["espnStatus"], "ok")
        node = self.registry["nodes"]["00-0036442"]
        self.assertEqual(node["playerKey"], "00-0036442")
        self.assertTrue(node["hasAtlas"])
        self.assertEqual(node["atlasPosition"], "QB")
        self.assertIn("espn:3915511", node["aliases"])
        self.assertEqual(self.registry["aliasIndex"].get("espn:3915511"), "00-0036442")
        self.assertEqual(registry.resolve_registry_key(self.registry, "espn:3915511"), "00-0036442")
        # 未入图鉴的个人仍拥有基础身份节点（仅基础资料，无图鉴字段）
        mixon = next(
            item for item in self.registry["nodes"].values() if item.get("espnId") == "3116385"
        )
        self.assertFalse(mixon["hasAtlas"])
        self.assertEqual(mixon["playerKey"], "00-0033897")
        self.assertEqual(self.registry["aliasIndex"].get("espn:3116385"), "00-0033897")

    def test_unmatched_20_players_have_base_identity_but_no_atlas_reason_claims(self) -> None:
        audit = self.audit
        # 2026-12-30 整合 Prod 最新快照后未匹配球员由 20 人变为 18 人（2 人进入名册）
        self.assertEqual(audit["uniqueUnmatchedPlayerCount"], 18)
        self.assertEqual(len(audit["records"]), 18)
        for record in audit["records"]:
            with self.subTest(espnId=record["espnId"]):
                self.assertFalse(record["atlasHas"])
                self.assertIsNone(record["atlasRank"])
                self.assertIsNone(record["atlasTotal"])
                self.assertEqual(record["associationStatus"], "base_identity_only")
                # 无 gsis 的未匹配球员以 espn:<id> 作为基础身份键，其余必须为 gsis
                self.assertTrue(
                    identity.is_gsis_id(record["playerKey"])
                    or record["playerKey"] == f"espn:{record['espnId']}"
                )
                self.assertEqual(record["thresholdStatus"], THRESHOLD_TEXT)
                self.assertEqual(record["evidenceLevel"], "metadata_only_threshold_unverified")
                self.assertIn("stats_player_week_2026.parquet", record["thresholdMissingData"])
                self.assertIn("snap_counts_2026.parquet", record["thresholdMissingData"])
                for forbidden in ("members", "owners", "owner", "acquisitionDate"):
                    self.assertNotIn(forbidden, record)

    def test_specific_unmatched_players_keep_source_differences(self) -> None:
        records = self.records_by_id
        # Joe Mixon 已进入 2026-12-30 整合后的名册快照：保留基础身份但无图鉴
        mixon = self.registry["nodes"]["00-0033897"]
        self.assertEqual(mixon["espnId"], "3116385")
        self.assertFalse(mixon["hasAtlas"])
        self.assertIn("espn:3116385", mixon["aliases"])
        self.assertNotIn("3116385", records)

        jennings = records["3886598"]
        self.assertEqual(jennings["name"], "Jauan Jennings")
        self.assertEqual(jennings["teamComparison"], "free_agent")
        self.assertEqual(jennings["sourceTeamValues"], ["FA"])
        self.assertEqual(jennings["nflverseLatestTeam"], "MIN")

        aiyuk = records["4360438"]
        self.assertEqual(aiyuk["teamComparison"], "free_agent")
        self.assertEqual(aiyuk["sourceTeamValues"], ["FA"])
        self.assertEqual(aiyuk["nflverseLatestTeam"], "WAS")

        ferguson = records["4570037"]
        self.assertEqual(ferguson["teamComparison"], "alias")
        self.assertEqual(ferguson["sourceTeamValues"], ["LAR"])
        self.assertEqual(ferguson["nflverseLatestTeam"], "LA")

        derwin = records["3691739"]
        self.assertEqual(derwin["name"], "Derwin James Jr.")
        self.assertFalse(derwin["missingPosition"])
        self.assertEqual(derwin["missingPositionRowCount"], 0)
        self.assertEqual(derwin["nflversePosition"], "FS")
        self.assertEqual(derwin["missingReasonEvidence"], "ir_or_injury_reserve_metadata")
        self.assertEqual(derwin["slots"], ["IR"])

        parsons = records["4361423"]
        self.assertEqual(parsons["nflversePosition"], "LB")
        self.assertEqual(parsons["ngsPosition"], "EDGE")
        self.assertEqual(parsons["nflverseNormalizedPosition"], "DL")
        self.assertEqual(parsons["slots"], ["DE", "DL"])
        self.assertIn("DL", parsons["sourceDifferenceNote"])

        lamar = records["3916387"]
        self.assertEqual(lamar["rowCount"], 3)
        self.assertEqual(set(lamar["sourceLeagues"]), {"elite", "rookie", "salarycap"})
        self.assertEqual(lamar["missingReasonEvidence"], "ir_or_injury_reserve_metadata")
        self.assertEqual(records["4047646"]["name"], "A.J. Brown")
        self.assertEqual(records["4047646"]["rowCount"], 3)

    def test_unmatched_csv_has_whitelist_only_and_crlf(self) -> None:
        text = registry.format_unmatched_csv(self.audit["records"])
        self.assertTrue(text.endswith("\r\n"))
        rows = list(csv.reader(io.StringIO(text)))
        self.assertEqual(len(rows), 19)
        header = rows[0]
        self.assertEqual(len(header), 23)
        self.assertNotIn("team_name", header)
        for column in ("espn_id", "player_key", "association_status", "threshold_status"):
            self.assertIn(column, header)
        lowered = text.lower()
        for forbidden in ("members", "owner", "swid", "espn_s2", "acquisitiondate"):
            self.assertNotIn(forbidden, lowered)

    def test_summary_and_public_identity_do_not_expose_private_fields(self) -> None:
        blob = json.dumps(self.summary, ensure_ascii=False).lower()
        for forbidden in ("members", "owner", "swid", "espn_s2", "cookie"):
            self.assertNotIn(forbidden, blob)
        self.assertEqual(self.summary["observationsBySource"].get("atlas-index-2026"), 890)


class TestRegistryWithSyntheticWorkspace(unittest.TestCase):
    def test_snapshot_sources_follow_league_config(self) -> None:
        sources = registry.discover_snapshot_sources(REPO_ROOT)
        self.assertEqual([s["slug"] for s in sources], config.list_configured_leagues(REPO_ROOT))
        for spec in sources:
            cfg = config.load_league_config(REPO_ROOT, spec["slug"])
            self.assertEqual(spec["leagueId"], cfg.get("defaultLeagueId"))
            self.assertTrue((REPO_ROOT / spec["path"]).parent.is_dir())

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_dir = root / "config" / "leagues"
            cfg_dir.mkdir(parents=True)
            (root / "config" / "league.json").write_text(
                json.dumps({"defaultLeague": "alpha"}), encoding="utf-8"
            )
            (cfg_dir / "alpha.json").write_text(
                json.dumps({"slug": "alpha", "defaultLeagueId": 42}), encoding="utf-8"
            )
            (cfg_dir / "beta.json").write_text(
                json.dumps(
                    {
                        "slug": "beta",
                        "defaultLeagueId": 43,
                        "paths": {"dataDir": "preview-fusion/data/beta"},
                    }
                ),
                encoding="utf-8",
            )
            synthetic = registry.discover_snapshot_sources(root)
            self.assertEqual([s["slug"] for s in synthetic], ["alpha", "beta"])
            self.assertEqual(synthetic[1]["path"], "preview-fusion/data/beta/league.json")
            self.assertEqual(synthetic[1]["leagueId"], 43)

    def test_missing_data_is_reported_not_crashed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            atlas_dir = root / "preview-fusion" / "atlas" / "data"
            atlas_dir.mkdir(parents=True)
            (atlas_dir / "atlas-index.json").write_text(
                json.dumps(
                    {
                        "schema": "atlas-index-1",
                        "season": 2026,
                        "week": 15,
                        "roster": [
                            {
                                "id": "00-0000001",
                                "espnId": "1001",
                                "name": "Synthetic Player",
                                "pos": "QB",
                                "rawPos": "QB",
                                "team": "CIN",
                            },
                            {
                                "id": "00-0000002",
                                "espnId": "1002",
                                "name": "Synthetic Edge",
                                "pos": "DL",
                                "rawPos": "DE",
                                "team": "DET",
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )
            registry_obj = registry.build_registry(root)
            summary = registry.summarize_registry(registry_obj)
            self.assertFalse(summary["parquet"]["available"])
            self.assertEqual(summary["hasAtlasNodes"], 2)
            self.assertEqual(summary["baseOnlyNodes"], 0)
            self.assertEqual(summary["snapshots"][0]["ok"], False)
            self.assertEqual(
                identity.resolve_team_entity({"id": -1, "name": "X", "position": "RB"})["isDst"],
                False,
            )


class TestCliAndDbBoundary(unittest.TestCase):
    def _synthetic_root(self, tmp: Path) -> Path:
        atlas_dir = tmp / "preview-fusion" / "atlas" / "data"
        atlas_dir.mkdir(parents=True)
        (atlas_dir / "atlas-index.json").write_text(
            json.dumps(
                {
                    "schema": "atlas-index-1",
                    "season": 2026,
                    "week": 15,
                    "roster": [
                        {
                            "id": "00-0000001",
                            "espnId": "1001",
                            "name": "Synthetic Player",
                            "pos": "QB",
                            "rawPos": "QB",
                            "team": "CIN",
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        return tmp

    def test_cli_writes_only_on_success_and_failure_keeps_existing_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = self._synthetic_root(base / "repo")
            out_dir = base / "out"
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                code = cli.main(["--root", str(root), "--out-dir", str(out_dir)])
            self.assertEqual(code, 0)
            payload = json.loads(buffer.getvalue())
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["market"]["status"], "skipped")
            self.assertEqual(
                set(payload["written"]),
                {
                    "WB-03_未入图鉴20人复核.csv",
                    "WB-03_位置与资格映射.json",
                    "WB-03_身份注册表明细汇总.json",
                },
            )
            self.assertTrue((out_dir / "WB-03_位置与资格映射.json").is_file())
            market_file = out_dir / "WB-03_市场字段字典与覆盖.md"
            self.assertFalse(market_file.exists())

            # 1) 归档缺失：失败退出、不写出任何市场文件、不清空已有产物
            sentinel = out_dir / "WB-03_市场字典_哨兵.md"
            sentinel.write_text("KEEP", encoding="utf-8")
            before = sorted(p.name for p in out_dir.iterdir())
            buffer_fail = io.StringIO()
            with contextlib.redirect_stdout(buffer_fail):
                fail_code = cli.main(
                    [
                        "--root",
                        str(root),
                        "--market-archive",
                        str(base / "missing.json"),
                        "--out-dir",
                        str(out_dir),
                    ]
                )
            self.assertEqual(fail_code, 2)
            fail_payload = json.loads(buffer_fail.getvalue())
            self.assertFalse(fail_payload["ok"])
            self.assertEqual(fail_payload["error"]["reason"], "archive_missing")
            self.assertEqual(sorted(p.name for p in out_dir.iterdir()), before)
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "KEEP")
            self.assertFalse(market_file.exists())

    def test_db_schema_version_not_bumped_in_wb03(self) -> None:
        self.assertEqual(SCHEMA_VERSION, 1)


if __name__ == "__main__":
    unittest.main()
