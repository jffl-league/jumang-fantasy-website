"""WB-04A 基础名单脱敏导出离线测试（零联网、零真实凭据）。"""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any

from src.players import base_list, cli, registry

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).with_name("fixtures")
UNMATCHED_FIXTURE = FIXTURES / "wb03_unmatched20_players.json"


def _build_fixture_parquet() -> Path | None:
    try:
        import pyarrow as pa  # type: ignore[import-untyped]
        import pyarrow.parquet as pq  # type: ignore[import-untyped]
    except Exception:
        return None
    payload = json.loads(UNMATCHED_FIXTURE.read_text(encoding="utf-8"))
    # Test-only conflict: this W15 atlas + roster ID also has a synthetic
    # historical team. The 20 unmatched rows alone cannot exercise this case.
    payload["rows"].append(
        {
            "gsis_id": "00-0031388",
            "espn_id": "16716",
            "display_name": "Aaron Donald",
            "position": "DE",
            "position_group": "DL",
            "ngs_position": "DE",
            "latest_team": "BAL",  # Deliberately synthetic, never exported.
            "status": "ACT",
            "last_season": 2026,
        }
    )
    fd, path = tempfile.mkstemp(prefix="wb04a_unmatched20_", suffix=".parquet")
    os.close(fd)
    pq.write_table(pa.Table.from_pylist(payload["rows"]), path)
    return Path(path)


def _find_parquet() -> Path | None:
    return _build_fixture_parquet()


def _synthetic_node(key: str, **overrides: Any) -> dict[str, Any]:
    node: dict[str, Any] = {
        "entityType": "player",
        "playerKey": key,
        "keyKind": "gsis",
        "gsisId": key,
        "espnId": "",
        "atlasId": "",
        "hasAtlas": False,
        "atlasPosition": None,
        "aliases": [],
        "sources": [],
        "observations": [],
    }
    node.update(overrides)
    return node


def _obs(source: str, source_type: str, **fields: Any) -> dict[str, Any]:
    base = {
        "source": source,
        "sourceType": source_type,
        "season": 2026,
        "week": None,
        "observedAt": None,
        "name": "",
        "team": "",
        "position": None,
        "rawPosition": None,
    }
    base.update(fields)
    return base


class TestBaseListDocument(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.parquet = _find_parquet()
        cls.doc = base_list.build_base_list(
            REPO_ROOT, players_parquet=cls.parquet, generated_at="2026-12-26T00:00:00Z"
        )
        cls.rows = cls.doc["rows"]
        cls.by_key = {row["playerKey"]: row for row in cls.rows}

    def test_schema_whitelist_and_unique_keys(self) -> None:
        self.assertEqual(self.doc["schema"], base_list.BASE_LIST_SCHEMA)
        self.assertEqual(base_list.validate_base_list(self.doc), [])
        keys = [row["playerKey"] for row in self.rows]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(
            set(self.rows[0].keys()), set(base_list.ROW_WHITELIST), "row keys must be whitelisted"
        )

    def test_counts_are_derived_from_rows(self) -> None:
        counts = self.doc["counts"]
        self.assertEqual(counts["all"], len(self.rows))
        self.assertEqual(counts["personal"], counts["atlas"] + counts["baseOnly"])
        self.assertEqual(counts["all"], counts["personal"] + counts["dst"])
        self.assertEqual(counts["atlas"], 890, "W15 固定样本断言 890")
        self.assertEqual(
            counts["baseOnly"],
            sum(1 for row in self.rows if row["status"] == "base_only"),
        )
        self.assertEqual(
            counts["dst"], sum(1 for row in self.rows if row["status"] == "team_entity")
        )

    def test_included_set_is_verified_identities_only(self) -> None:
        reg = registry.build_registry(REPO_ROOT, players_parquet=self.parquet)
        expected: set[str] = set()
        parquet_only: set[str] = set()
        for node in reg["nodes"].values():
            sources = node.get("sources") or []
            if (
                node["entityType"] == "team_entity"
                or node.get("hasAtlas")
                or any(str(source).startswith("snapshot:") for source in sources)
            ):
                expected.add(node["playerKey"])
            elif node["entityType"] == "player":
                parquet_only.add(node["playerKey"])
        self.assertEqual(set(self.by_key), expected)
        self.assertFalse(parquet_only & set(self.by_key), "历史 parquet 名录不得整表并入")
        self.assertEqual(self.doc["exclusions"]["parquetOnlyNotListed"], len(parquet_only))

    def test_base_only_rows_follow_actual_has_atlas(self) -> None:
        base_only = [row for row in self.rows if row["status"] == "base_only"]
        self.assertGreater(len(base_only), 0)
        for row in base_only:
            self.assertFalse(row["hasAtlas"])
            self.assertIsNone(row["atlasRank"])
            self.assertIsNone(row["atlasId"])
            self.assertIn("league_roster_snapshot", row["evidence"])
        for row in self.rows:
            if row["entityType"] != "player":
                continue
            self.assertEqual(row["status"] == "atlas", row["hasAtlas"])
            if row["hasAtlas"]:
                self.assertIsInstance(row["atlasRank"], int)
            else:
                self.assertIsNone(row["atlasRank"])

    def test_two_byron_young_are_independent(self) -> None:
        byrons = [row for row in self.rows if row["name"] == "Byron Young"]
        self.assertEqual(len(byrons), 2)
        self.assertEqual(len({row["playerKey"] for row in byrons}), 2)
        self.assertEqual(len({row["espnId"] for row in byrons}), 2)
        self.assertEqual(len({row["atlasRank"] for row in byrons}), 2)

    def test_same_person_multiple_sources_appears_once(self) -> None:
        repeated = [
            row for row in self.rows if len(row["evidence"]) >= 3 and row["entityType"] == "player"
        ]
        self.assertGreater(len(repeated), 0)
        espn_ids = [
            row["espnId"] for row in self.rows if row["espnId"] and row["entityType"] == "player"
        ]
        self.assertEqual(len(espn_ids), len(set(espn_ids)))

    def test_missing_position_is_explicit(self) -> None:
        # 2026-12-30 整合 Prod 最新名册快照后，所有入榜球员均带位置，缺位置行数为 0
        missing = [row for row in self.rows if row["positionMissing"]]
        self.assertEqual(len(missing), 0)
        for row in self.rows:
            if row["positionMissing"]:
                self.assertEqual(row["position"], "")
                self.assertIsNotNone(row["positionNote"])
            else:
                self.assertNotEqual(row["position"], "")
                self.assertIsNone(row["positionNote"])
        derwin = self.by_key.get("00-0034790")
        self.assertIsNotNone(derwin)
        assert derwin is not None
        self.assertFalse(derwin["positionMissing"])
        self.assertFalse(derwin["hasAtlas"])
        self.assertEqual(derwin["position"], "S")
        self.assertEqual(derwin["rawPosition"], "S")

    def test_synthetic_missing_position_and_team_states_are_explicit(self) -> None:
        # 保留缺位置与 missing 球队状态的纯函数覆盖，不依赖实时名册快照
        missing_node = {
            "playerKey": "00-0099991",
            "entityType": "player",
            "playerKeyKind": "gsis",
            "hasAtlas": False,
            "sources": ["snapshot:elite"],
            "observations": [
                {
                    "sourceType": "league_roster_snapshot",
                    "name": "No Position",
                    "position": "",
                    "team": "",
                },
                {
                    "sourceType": "historical_parquet",
                    "name": "No Position",
                    "position": "FS",
                    "team": "LAC",
                },
            ],
        }
        free_agent_node = {
            "playerKey": "00-0099992",
            "entityType": "player",
            "playerKeyKind": "gsis",
            "hasAtlas": False,
            "sources": ["snapshot:elite"],
            "observations": [
                {
                    "sourceType": "league_roster_snapshot",
                    "name": "Free Agent",
                    "position": "WR",
                    "team": "FA",
                }
            ],
        }
        doc = base_list.build_base_list_from_registry(
            {"nodes": {"a": missing_node, "b": free_agent_node}, "snapshots": []},
            generated_at="2026-12-26T00:00:00Z",
        )
        by_key = {row["playerKey"]: row for row in doc["rows"]}
        missing = by_key["00-0099991"]
        self.assertTrue(missing["positionMissing"])
        self.assertEqual(missing["position"], "")
        self.assertEqual(missing["teamState"], "missing")
        self.assertEqual(missing["team"], "")
        self.assertIn("nflverse", str(missing["positionNote"]))
        self.assertIn("LAC", str(missing["teamNote"]))
        free_agent = by_key["00-0099992"]
        self.assertFalse(free_agent["positionMissing"])
        self.assertEqual(free_agent["teamState"], "free_agent")
        self.assertIn("FA", str(free_agent["team"] or "FA"))
        self.assertEqual(doc["counts"]["missingPosition"], 1)

    def test_free_agent_and_missing_team_are_separate_states(self) -> None:
        states = {row["teamState"] for row in self.rows}
        # 2026-12-30 整合后实际快照仅含 active / free_agent；missing 分支由合成用例覆盖
        self.assertTrue({"active", "free_agent"} <= states)
        self.assertEqual(states, {"active", "free_agent"})
        for row in self.rows:
            if row["teamState"] == "free_agent":
                self.assertEqual(row["team"], "")
                self.assertTrue(row["teamNote"])
            else:
                self.assertRegex(row["team"], r"^[A-Z]{2,3}$")
                self.assertNotIn(row["team"], {"FA", "NONE", "LA", "WAS"})

    def test_team_aliases_are_canonical(self) -> None:
        teams = {row["team"] for row in self.rows if row["team"]}
        self.assertIn("LAR", teams)
        self.assertNotIn("LA", teams)
        self.assertNotIn("WAS", teams)
        aliased = [row for row in self.rows if row["teamNote"] and "其他来源" in row["teamNote"]]
        self.assertGreater(len(aliased), 0)

    def test_dst_team_entities_keep_negative_ids_and_keys(self) -> None:
        teams = [row for row in self.rows if row["entityType"] == "team_entity"]
        # 2026-12-30 整合后的名册快照覆盖 25 支 NFL 球队（LAC 未出现在该快照中）
        self.assertEqual(len(teams), 25)
        self.assertNotIn("LAC", {row["team"] for row in teams})
        for row in teams:
            self.assertEqual(row["status"], "team_entity")
            self.assertTrue(row["playerKey"].startswith("DST:"))
            self.assertRegex(row["espnId"], r"^-\d+$")
            self.assertNotEqual(row["espnId"], row["espnId"].lstrip("-"))
            self.assertEqual(row["position"], "D/ST")
            self.assertIsNone(row["gsisId"])
            self.assertIsNone(row["atlasRank"])
            self.assertFalse(row["hasAtlas"])
            self.assertEqual(row["playerKey"], f"DST:{row['team']}")
        persons = [row for row in self.rows if row["entityType"] == "player"]
        self.assertFalse(
            [row for row in persons if row["position"] == "D/ST" or row["status"] == "team_entity"]
        )

    def test_sources_cover_type_scope_season_and_observation_time(self) -> None:
        sources = self.doc["sources"]
        types = {source["type"] for source in sources}
        self.assertIn(base_list.SOURCE_ATLAS, types)
        self.assertIn(base_list.SOURCE_ROSTER, types)
        for source in sources:
            self.assertIn("appliesToLabel", source)
            self.assertEqual(source["season"], 2026)
            self.assertTrue(source["coverage"])
            if source["observedAt"] is None:
                self.assertEqual(source["timeNote"], "时间未提供")
        self.assertEqual(self.doc["week"], 15)
        self.assertEqual(self.doc["weekLabel"], "W15")

    def test_no_sensitive_fields_or_names(self) -> None:
        text = base_list.serialize_base_list(self.doc)
        banned_keys = {
            "manager",
            "managers",
            "owner",
            "ownerName",
            "teamName",
            "fantasyTeam",
            "rosterId",
            "slot",
            "slotId",
            "slotName",
            "ir",
            "injuryStatus",
            "projected",
            "points",
            "total",
            "ppg",
        }

        def walk(node: Any) -> None:
            if isinstance(node, dict):
                self.assertFalse(banned_keys & set(node.keys()))
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for item in node:
                    walk(item)

        walk(self.doc)
        for slug in ("", "rookie/", "salarycap/"):
            path = REPO_ROOT / "preview-fusion" / "data" / f"{slug}league.json"
            league = json.loads(path.read_text(encoding="utf-8"))
            for team in league.get("teams") or []:
                name = str(team.get("name") or "")
                if len(name) >= 4:
                    self.assertNotIn(name, text)
                for manager in team.get("managers") or []:
                    manager_name = str(manager.get("name") or "")
                    if len(manager_name) >= 4:
                        self.assertNotIn(manager_name, text)
        self.assertIn("W13", self.doc["exclusions"]["marketArchive"])

    def test_data_version_is_deterministic_and_time_independent(self) -> None:
        again = base_list.build_base_list(
            REPO_ROOT, players_parquet=self.parquet, generated_at="2027-01-01T00:00:00Z"
        )
        self.assertEqual(again["dataVersion"], self.doc["dataVersion"])
        self.assertEqual(again["rows"], self.rows)

    def test_validator_flags_extra_field(self) -> None:
        tampered = json.loads(json.dumps(self.doc))
        tampered["rows"][0]["manager"] = "leak"
        self.assertTrue(base_list.validate_base_list(tampered))


class TestBaseListFromSyntheticRegistry(unittest.TestCase):
    def _registry_doc(self) -> dict[str, Any]:
        nodes = {
            "00-0000001": _synthetic_node(
                "00-0000001",
                espnId="9001",
                atlasId="00-0000001",
                hasAtlas=True,
                atlasPosition="QB",
                sources=["atlas-index-2026", "nflverse-players-parquet"],
                observations=[
                    _obs(
                        "atlas-index-2026",
                        "atlas_index",
                        name="Alpha Atlas",
                        team="LA",
                        position="QB",
                        rawPosition="QB",
                        season=2026,
                    ),
                    _obs(
                        "nflverse-players-parquet",
                        "historical_roster_metadata",
                        name="Alpha Atlas",
                        team="BAL",
                        position="QB",
                    ),
                ],
            ),
            "00-0000002": _synthetic_node(
                "00-0000002",
                espnId="9002",
                sources=["snapshot:elite", "nflverse-players-parquet"],
                observations=[
                    _obs(
                        "snapshot:elite",
                        "league_roster_snapshot",
                        name="Beta Base",
                        team="FA",
                        position=None,
                        season=2026,
                        week=15,
                    ),
                    _obs(
                        "nflverse-players-parquet",
                        "historical_roster_metadata",
                        name="Beta Base",
                        team="SEA",
                        position="FS",
                    ),
                ],
            ),
            "00-0000009": _synthetic_node(
                "00-0000009",
                espnId="9009",
                sources=["nflverse-players-parquet"],
                observations=[
                    _obs(
                        "nflverse-players-parquet",
                        "historical_roster_metadata",
                        name="Gamma History",
                        team="DAL",
                        position="WR",
                    )
                ],
            ),
            "DST:DAL": {
                "entityType": "team_entity",
                "playerKey": "DST:DAL",
                "keyKind": "dst_team_code",
                "gsisId": "",
                "espnId": -12012,
                "teamCode": "DAL",
                "atlasId": "",
                "hasAtlas": False,
                "atlasPosition": None,
                "aliases": [],
                "sources": ["snapshot:elite"],
                "observations": [
                    _obs(
                        "snapshot:elite",
                        "league_roster_snapshot",
                        name="Cowboys D/ST",
                        team="DAL",
                        position="D/ST",
                        season=2026,
                        week=15,
                    )
                ],
            },
        }
        return {
            "schema": "wb03-registry-1",
            "atlas": {"season": 2026, "rosterRowCount": 1},
            "parquet": {
                "available": True,
                "lastSeasonRows": 2,
                "mtime": "2026-12-01T00:00:00Z",
            },
            "snapshots": [
                {
                    "slug": "elite",
                    "ok": True,
                    "reason": "",
                    "meta": {
                        "leagueId": 1,
                        "leagueName": "测试盟",
                        "season": 2026,
                        "week": 15,
                        "syncedAt": "2026-12-16T00:00:00+00:00",
                        "teamCount": 1,
                        "rowCount": 2,
                    },
                }
            ],
            "mapping": {"conflictCount": 0},
            "nodes": nodes,
            "conflicts": [{"espnId": "777"}],
            "pending": [],
        }

    def test_derives_from_has_atlas_and_flags_conflicts(self) -> None:
        atlas = {
            "season": 2026,
            "weeksReg": [1, 15],
            "rosterRowCount": 1,
            "roster": [{"id": "00-0000001", "rank": 7, "team": "LA"}],
        }
        doc = base_list.build_base_list_from_registry(
            self._registry_doc(), atlas=atlas, generated_at="2026-12-26T00:00:00Z"
        )
        self.assertEqual(base_list.validate_base_list(doc), [])
        rows = {row["playerKey"]: row for row in doc["rows"]}
        self.assertEqual(set(rows), {"00-0000001", "00-0000002", "DST:DAL"})
        self.assertEqual(rows["00-0000001"]["status"], "atlas")
        self.assertEqual(rows["00-0000001"]["atlasRank"], 7)
        self.assertEqual(rows["00-0000001"]["team"], "LAR")
        self.assertEqual(rows["00-0000001"]["teamNote"], "其他来源：BAL")
        self.assertEqual(rows["00-0000002"]["status"], "base_only")
        self.assertFalse(rows["00-0000002"]["hasAtlas"])
        self.assertIsNone(rows["00-0000002"]["atlasRank"])
        self.assertEqual(rows["00-0000002"]["teamState"], "free_agent")
        self.assertTrue(rows["00-0000002"]["positionMissing"])
        self.assertEqual(rows["00-0000002"]["positionNote"], "nflverse 位置：FS")
        self.assertEqual(rows["DST:DAL"]["espnId"], "-12012")
        self.assertTrue(rows["DST:DAL"]["hasAtlas"] is False)
        self.assertEqual(doc["exclusions"]["parquetOnlyNotListed"], 1)
        self.assertEqual(doc["exclusions"]["conflictRecords"], 1)
        self.assertEqual(doc["counts"]["all"], 3)

    def test_missing_position_without_history_uses_plain_note(self) -> None:
        reg = self._registry_doc()
        del reg["nodes"]["00-0000002"]["observations"][1]
        reg["nodes"]["00-0000002"]["sources"] = ["snapshot:elite"]
        doc = base_list.build_base_list_from_registry(
            reg, atlas={"season": 2026, "weeksReg": [15], "rosterRowCount": 1, "roster": []}
        )
        row = {item["playerKey"]: item for item in doc["rows"]}["00-0000002"]
        self.assertTrue(row["positionMissing"])
        self.assertEqual(row["positionNote"], "未提供位置")
        self.assertEqual(row["teamState"], "free_agent")
        self.assertIsNone(row["teamNote"])


class TestBaseListCli(unittest.TestCase):
    def test_cli_writes_outside_repo_and_rejects_inside_repo(self) -> None:
        parquet = _find_parquet()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "base-list.json"
            argv = ["--root", str(REPO_ROOT), "--base-list-out", str(out)]
            if parquet is not None:
                argv += ["--parquet", str(parquet)]
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                code = cli.main(argv)
            self.assertEqual(code, 0)
            self.assertTrue(out.is_file())
            payload = json.loads(buffer.getvalue())
            self.assertEqual(payload["baseList"]["status"], "written")
            doc = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(base_list.validate_base_list(doc), [])

        inside = REPO_ROOT / "_wb04a_should_fail.json"
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = cli.main(["--root", str(REPO_ROOT), "--base-list-out", str(inside)])
        self.assertEqual(code, 2)
        self.assertFalse(inside.exists())
        self.assertFalse(json.loads(buffer.getvalue())["ok"])
