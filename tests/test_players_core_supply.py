"""WB-04B.3.1-R1 核心名单供给集成测试：显式启用、降级回退链、跨赛季准入与发布授权。

覆盖要点：
- 核心模式必须显式启用（Dev 启用 / Prod 不启用），未启用时完全保持 B.4 legacy 行为；
- 核心名单缺失 / 损坏 / 生成失败时按 主名单 → 上一份有效核心名单 → 已验证精简基础名单
  回退，三者都不可用时降级并**绝不**回落到 10,960 全量公开名单；
- 2027 快照与 2026 核心名单跨赛季时，当季已验证 Top N 新秀自动准入；
- 排名来源未获发布授权（G2/G3 未通过）或仅排名成员无授权依据时，名单不得对外提供。
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from src.players import core_roster, draft_supply, publish, snapshot
from src.server.app import ServerConfig, create_app
from tests import players_publish_fixture as fx
from tests.test_players_draft_supply import _recap_source, _snapshot_doc

BASE_LIST_SCHEMA = "wb04a-base-list-1"


def _member(
    espn: str,
    name: str,
    *,
    reasons: tuple[str, ...] = ("atlas",),
    sources: tuple[str, ...] = ("atlas_index",),
    rank: int | None = None,
) -> dict[str, Any]:
    return {
        "playerKey": f"espn:{espn}",
        "espnId": espn,
        "entityType": "player",
        "status": "atlas",
        "name": name,
        "position": "QB",
        "team": "CIN",
        "atlasRank": None,
        "displayRank": rank,
        "ranked": rank is not None,
        "reasons": list(reasons),
        "sources": list(sources),
        "evidenceKeys": [f"atlas:{espn}"],
        "season": 2026,
        "firstHitAt": "2026-12-01T00:00:00Z",
        "lastHitAt": "2026-12-01T00:00:00Z",
        "origin": "rule",
    }


def _core_doc(
    members: list[dict[str, Any]],
    *,
    season: int = 2026,
    mode: str = "published_only",
    authorized: bool = True,
    rookie_authorized: bool = True,
    limit: int = 500,
) -> dict[str, Any]:
    return {
        "schema": core_roster.CORE_SCHEMA,
        "generatedAt": "2026-12-27T00:00:00Z",
        "season": season,
        "plan": "B",
        "policy": {
            "plan": "B",
            "topRankedLimit": limit,
            "rankSource": {
                "mode": mode,
                "authorized": authorized,
                "rookieAuthorized": rookie_authorized,
            },
        },
        "counts": {"members": len(members)},
        "members": members,
    }


def _filtered_base_list(espn_ids: list[str], *, publishable: bool = True) -> dict[str, Any]:
    rows = [
        {
            "playerKey": f"espn:{espn}",
            "espnId": espn,
            "entityType": "player",
            "name": f"Synthetic {espn}",
            "position": "QB",
            "team": "CIN",
        }
        for espn in espn_ids
    ]
    return {
        "schema": BASE_LIST_SCHEMA,
        "generatedAt": "2026-12-27T00:00:00Z",
        "season": 2026,
        "rows": rows,
        "sources": [{"id": "core_roster", "type": "core_roster", "label": "核心名单"}],
        "exclusions": {
            "coreRoster": {
                "schema": core_roster.CORE_SCHEMA,
                "plan": "B",
                "publishedRows": len(rows),
                "publishable": publishable,
                "policy": {"plan": "B", "topRankedLimit": 500},
            }
        },
    }


class CoreSupplyTests(unittest.TestCase):
    def setUp(self) -> None:
        draft_supply._CORE_FILE_CACHE.clear()
        draft_supply._BASE_LIST_FILE_CACHE.clear()
        draft_supply._RECAP_PAYLOAD_CACHE.clear()
        draft_supply._SNAPSHOT_PAYLOAD_CACHE.clear()
        self._tmp = tempfile.TemporaryDirectory(prefix="wb04b31_supply_")
        self.base = Path(self._tmp.name).resolve()
        self.ws = fx.build_workspace(self.base)
        self.repo = self.ws["repo"]
        self.site = self.ws["site"]
        self.runtime = self.ws["runtime"]
        self.runtime.mkdir(parents=True, exist_ok=True)
        self.db = self.base / "center.sqlite"
        self.draft_dir = self.base / "draft"
        self.draft_dir.mkdir()
        (self.draft_dir / "draft-recap-2026.json").write_text(
            json.dumps(_recap_source(), ensure_ascii=False), encoding="utf-8"
        )
        self.core_path = self.runtime / core_roster.CORE_FILENAME
        self.prev_path = self.runtime / core_roster.CORE_PREV_FILENAME
        self.base_list_path = self.runtime / "base-list.json"
        self.core_path.write_text(
            json.dumps(
                _core_doc(
                    [
                        _member("1001", "Synthetic Alpha QB"),
                        _member("2001", "Synthetic Base RB"),
                    ]
                ),
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _app(self, *, enabled: bool = True) -> Any:
        config = ServerConfig(
            root=self.repo,
            db_path=self.db,
            site_dir=self.site,
            env_name="dev",
            default_league="alpha",
            base_list_dir=self.runtime,
            draft_data_dir=self.draft_dir,
            core_roster_enabled=enabled,
        )
        return create_app(config)

    def _get(self, app: Any, path: str) -> tuple[int, dict[str, str], Any, bytes]:
        status, headers, body = fx.asgi_get(app, path)
        parsed: Any = None
        if body:
            try:
                parsed = json.loads(body)
            except ValueError:
                parsed = body
        return status, headers, parsed, body

    # ---------- 显式启用 ----------

    def test_core_mode_disabled_keeps_legacy_pool(self) -> None:
        app = self._app(enabled=False)
        _status, _headers, doc, _body = self._get(
            app, "/data/center/draft-recap-2026.json?league=alpha&q=Undrafted"
        )
        self.assertEqual(doc["search"]["scope"], "legacy_pool")
        self.assertEqual(doc["search"]["poolSize"], 4)
        self.assertNotIn("coreStatus", doc)

    def test_recap_search_scoped_to_core_but_events_untouched(self) -> None:
        app = self._app()
        status, _headers, doc, body = self._get(
            app, "/data/center/draft-recap-2026.json?league=alpha&q=Undrafted"
        )
        self.assertEqual(status, 200)
        # 实际选中的 9001 不在核心名单，但复盘必须按真实事件展示（不删签位、不改顺位）
        self.assertEqual(len(doc["leagues"]["alpha"]["events"]), 1)
        self.assertEqual(doc["leagues"]["alpha"]["events"][0]["espnPlayerId"], "9001")
        self.assertEqual(doc["search"]["selectedCount"], 1)
        # 未选中检索仅限核心名单：9002 不在核心名单 → 不出现
        self.assertEqual(doc["search"]["unselectedTotal"], 0)
        self.assertEqual(doc["search"]["unselected"], [])
        self.assertEqual(doc["search"]["scope"], "core")
        self.assertEqual(doc["search"]["poolSize"], 2)
        self.assertFalse(doc["search"]["degraded"])
        self.assertEqual(doc["coreStatus"]["source"], "core")
        self.assertNotIn(b"searchPool", body)

    def test_snapshot_projection_filters_to_core(self) -> None:
        self.core_path.write_text(
            json.dumps(
                _core_doc([_member("1001", "Synthetic Alpha QB")], season=2027),
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        entries = [
            {
                "sourcePlayerId": "1001",
                "name": "Synthetic Alpha QB",
                "position": "QB",
                "rawRank": 1,
                "displayRank": 1,
                "eligiblePositions": ["QB"],
                "teamAtCaptured": "CIN",
                "missingReason": None,
            },
            {
                "sourcePlayerId": "3001",
                "name": "Synthetic Pool WR",
                "position": "WR",
                "rawRank": 2,
                "displayRank": 2,
                "eligiblePositions": ["WR"],
                "teamAtCaptured": "BUF",
                "missingReason": None,
            },
            {
                "sourcePlayerId": "9001",
                "name": "Undrafted Rookie",
                "position": "WR",
                "rawRank": None,
                "displayRank": None,
                "eligiblePositions": ["WR", "TE"],
                "teamAtCaptured": None,
                "missingReason": "unranked",
            },
        ]
        snapshot.import_snapshot(_snapshot_doc(snapshot_id="snap-core", entries=entries), self.db)
        app = self._app()
        status, _headers, doc, body = self._get(
            app, "/data/center/draft-snapshot-2027.json?league=alpha"
        )
        self.assertEqual(status, 200)
        self.assertEqual([row["sourcePlayerId"] for row in doc["rows"]], ["1001"])
        self.assertEqual(
            doc["coreScope"],
            {"applied": True, "totalRows": 3, "visibleRows": 1, "excludedRows": 2},
        )
        self.assertFalse(doc["coreStatus"]["crossSeason"])
        self.assertNotIn(b"3001", body)
        # 原始快照仍完整保留在数据库，可按不同表面/时点查询（后台能力不被覆盖）
        raw = snapshot.query_snapshot(
            self.db, season=2027, league_id="101", surface="public-center"
        )
        self.assertEqual(raw["state"], "ok")
        self.assertEqual(
            sorted(row["sourcePlayerId"] for row in raw["rows"]), ["1001", "3001", "9001"]
        )

    # ---------- 降级回退链 ----------

    def test_missing_core_file_uses_previous_core(self) -> None:
        self.core_path.unlink()
        self.prev_path.write_text(
            json.dumps(
                _core_doc([_member("2001", "Synthetic Base RB")]),
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        app = self._app()
        _status, _headers, doc, _body = self._get(
            app, "/data/center/draft-recap-2026.json?league=alpha&q=Synthetic"
        )
        self.assertEqual(doc["search"]["scope"], "core")
        self.assertEqual(doc["search"]["poolSize"], 1)
        self.assertTrue(doc["search"]["degraded"])
        self.assertEqual(doc["search"]["source"], "previous")
        self.assertEqual(doc["coreStatus"]["reason"], "core_file_missing")

    def test_invalid_core_file_uses_previous_core(self) -> None:
        self.core_path.write_text(
            json.dumps({"schema": "wrong-schema", "members": [{"espnId": "1001"}]}),
            encoding="utf-8",
        )
        self.prev_path.write_text(
            json.dumps(
                _core_doc([_member("2001", "Synthetic Base RB")]),
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        app = self._app()
        _status, _headers, doc, _body = self._get(
            app, "/data/center/draft-recap-2026.json?league=alpha&q=Synthetic"
        )
        self.assertEqual(doc["search"]["source"], "previous")
        self.assertEqual(doc["coreStatus"]["reason"], "core_file_invalid")

    def test_missing_core_and_previous_uses_validated_base_list(self) -> None:
        self.core_path.unlink()
        self.base_list_path.write_text(
            json.dumps(_filtered_base_list(["1001", "2001"]), ensure_ascii=False),
            encoding="utf-8",
        )
        app = self._app()
        _status, _headers, doc, _body = self._get(
            app, "/data/center/draft-recap-2026.json?league=alpha&q=Synthetic"
        )
        self.assertEqual(doc["search"]["scope"], "core")
        self.assertEqual(doc["search"]["poolSize"], 2)
        self.assertEqual(doc["search"]["source"], "base_list")
        self.assertEqual(doc["coreStatus"]["reason"], "core_unavailable_using_base_list")

    def test_unverified_base_list_is_not_used_as_fallback(self) -> None:
        self.core_path.unlink()
        # 未经核心过滤（无 core_roster 来源 / 无一致 publishedRows）的基础名单不得兜底
        self.base_list_path.write_text(
            json.dumps(
                {
                    "schema": BASE_LIST_SCHEMA,
                    "season": 2026,
                    "rows": [{"playerKey": "espn:1001", "espnId": "1001"}],
                    "sources": [],
                    "exclusions": {},
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        app = self._app()
        _status, _headers, doc, _body = self._get(
            app, "/data/center/draft-recap-2026.json?league=alpha&q=Synthetic"
        )
        self.assertEqual(doc["search"]["scope"], "unavailable")
        self.assertEqual(doc["search"]["poolSize"], 0)

    def test_all_sources_unavailable_never_exposes_full_pool(self) -> None:
        self.core_path.unlink()
        entries = [
            {
                "sourcePlayerId": "1001",
                "name": "A",
                "position": "QB",
                "rawRank": 1,
                "displayRank": 1,
                "eligiblePositions": ["QB"],
                "teamAtCaptured": "CIN",
            },
            {
                "sourcePlayerId": "9001",
                "name": "B",
                "position": "WR",
                "rawRank": None,
                "displayRank": None,
                "eligiblePositions": ["WR"],
                "teamAtCaptured": None,
            },
        ]
        snapshot.import_snapshot(_snapshot_doc(snapshot_id="snap-all", entries=entries), self.db)
        app = self._app()
        _status, _headers, recap, body = self._get(
            app, "/data/center/draft-recap-2026.json?league=alpha&q=Undrafted"
        )
        self.assertEqual(recap["search"]["scope"], "unavailable")
        self.assertFalse(recap["search"]["poolAvailable"])
        self.assertEqual(recap["search"]["poolSize"], 0)
        self.assertEqual(recap["search"]["unselectedTotal"], 0)
        self.assertTrue(recap["search"]["degraded"])
        self.assertEqual(recap["search"]["source"], "unavailable")
        # 真实选秀事件仍照常返回（不因核心名单不可用而丢失事实数据）
        self.assertEqual(len(recap["leagues"]["alpha"]["events"]), 1)
        self.assertNotIn(b"9002", body)

        status, _headers, snap, _body = self._get(
            app, "/data/center/draft-snapshot-2027.json?league=alpha"
        )
        self.assertEqual(status, 200)
        self.assertEqual(snap["rows"], [])
        self.assertTrue(snap["coreStatus"]["degraded"])
        self.assertEqual(snap["coreStatus"]["source"], "unavailable")
        self.assertEqual(snap["coreScope"]["visibleRows"], 0)

    # ---------- 发布授权 ----------

    def test_offline_simulation_core_doc_is_not_served(self) -> None:
        self.core_path.write_text(
            json.dumps(
                _core_doc([_member("1001", "Synthetic Alpha QB")], mode="offline_simulation"),
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        app = self._app()
        _status, _headers, doc, _body = self._get(
            app, "/data/center/draft-recap-2026.json?league=alpha&q=Synthetic"
        )
        self.assertEqual(doc["search"]["scope"], "unavailable")
        self.assertEqual(doc["search"]["poolSize"], 0)

    def test_unauthorized_rank_only_members_are_rejected(self) -> None:
        self.core_path.write_text(
            json.dumps(
                _core_doc(
                    [
                        _member("1001", "Synthetic Alpha QB"),
                        _member(
                            "9002",
                            "Undrafted Rookie",
                            reasons=("rank",),
                            sources=("espn_player_pool",),
                            rank=42,
                        ),
                    ],
                    authorized=False,
                ),
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        app = self._app()
        _status, _headers, doc, _body = self._get(
            app, "/data/center/draft-recap-2026.json?league=alpha&q=Synthetic"
        )
        self.assertEqual(doc["search"]["scope"], "unavailable")
        self.assertEqual(doc["search"]["poolSize"], 0)

    def test_authorized_rank_only_members_are_served(self) -> None:
        self.core_path.write_text(
            json.dumps(
                _core_doc(
                    [
                        _member("1001", "Synthetic Alpha QB"),
                        _member(
                            "9002",
                            "Undrafted Rookie",
                            reasons=("rank",),
                            sources=("espn_player_pool",),
                            rank=42,
                        ),
                    ],
                    authorized=True,
                ),
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        app = self._app()
        _status, _headers, doc, _body = self._get(
            app, "/data/center/draft-recap-2026.json?league=alpha&q=Undrafted"
        )
        self.assertEqual(doc["search"]["scope"], "core")
        self.assertEqual(doc["search"]["poolSize"], 2)
        self.assertEqual(doc["search"]["unselectedTotal"], 1)

    def test_core_roster_file_not_served_by_http(self) -> None:
        app = self._app()
        status, _headers, _doc, body = self._get(app, "/data/center/core-roster.json")
        self.assertIn(status, (403, 404))
        self.assertNotIn(b"members", body)


class CrossSeasonSnapshotTests(unittest.TestCase):
    def setUp(self) -> None:
        draft_supply._CORE_FILE_CACHE.clear()
        draft_supply._BASE_LIST_FILE_CACHE.clear()
        draft_supply._RECAP_PAYLOAD_CACHE.clear()
        draft_supply._SNAPSHOT_PAYLOAD_CACHE.clear()
        self._tmp = tempfile.TemporaryDirectory(prefix="wb04b31_cross_")
        self.base = Path(self._tmp.name).resolve()
        self.ws = fx.build_workspace(self.base)
        self.repo = self.ws["repo"]
        self.site = self.ws["site"]
        self.runtime = self.ws["runtime"]
        self.runtime.mkdir(parents=True, exist_ok=True)
        self.db = self.base / "center.sqlite"
        self.draft_dir = self.base / "draft"
        self.draft_dir.mkdir()
        (self.draft_dir / "draft-recap-2026.json").write_text(
            json.dumps(_recap_source(), ensure_ascii=False), encoding="utf-8"
        )
        self.core_path = self.runtime / core_roster.CORE_FILENAME
        self.core_path.write_text(
            json.dumps(
                _core_doc([_member("1001", "Synthetic Alpha QB")], season=2026),
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _app(self) -> Any:
        config = ServerConfig(
            root=self.repo,
            db_path=self.db,
            site_dir=self.site,
            env_name="dev",
            default_league="alpha",
            base_list_dir=self.runtime,
            draft_data_dir=self.draft_dir,
            core_roster_enabled=True,
        )
        return create_app(config)

    def _get(self, app: Any, path: str) -> tuple[int, Any]:
        status, _headers, body = fx.asgi_get(app, path)
        return status, json.loads(body) if body else None

    def test_cross_season_admits_validated_top_rookies(self) -> None:
        entries = [
            {
                "sourcePlayerId": "1001",
                "name": "Synthetic Alpha QB",
                "position": "QB",
                "rawRank": 1,
                "displayRank": 1,
                "eligiblePositions": ["QB"],
                "teamAtCaptured": "CIN",
                "missingReason": None,
            },
            {
                "sourcePlayerId": "7001",
                "name": "2027 Rookie WR",
                "position": "WR",
                "rawRank": 2,
                "displayRank": 2,
                "eligiblePositions": ["WR"],
                "teamAtCaptured": "BUF",
                "missingReason": None,
            },
            {
                "sourcePlayerId": "7002",
                "name": "2027 Rookie RB",
                "position": "RB",
                "rawRank": 900,
                "displayRank": 900,
                "eligiblePositions": ["RB"],
                "teamAtCaptured": "DET",
                "missingReason": None,
            },
        ]
        snapshot.import_snapshot(_snapshot_doc(snapshot_id="snap-x", entries=entries), self.db)
        status, doc = self._get(self._app(), "/data/center/draft-snapshot-2027.json?league=alpha")
        self.assertEqual(status, 200)
        ids = [row["sourcePlayerId"] for row in doc["rows"]]
        # 上一赛季核心名单不得错误过滤当季已验证的 Top 500 新秀
        self.assertEqual(ids, ["1001", "7001"])
        self.assertTrue(doc["coreStatus"]["crossSeason"])
        self.assertEqual(doc["coreStatus"]["projectionSeason"], 2027)
        self.assertEqual(doc["coreStatus"]["rookieRankLimit"], 500)
        self.assertEqual(doc["coreStatus"]["rolledIn"], 1)
        self.assertEqual(doc["coreScope"]["visibleRows"], 2)

    def test_cross_season_skips_invalid_rookie_rows(self) -> None:
        entries = [
            {
                "sourcePlayerId": "7001",
                "name": "2027 Rookie WR",
                "position": "WR",
                "rawRank": 2,
                "displayRank": 2,
                "eligiblePositions": ["WR"],
                "teamAtCaptured": "BUF",
                "missingReason": None,
            },
            {
                # 缺少资格位置 → 身份不完整，不得自动准入
                "sourcePlayerId": "7003",
                "name": "2027 Rookie TE",
                "position": "TE",
                "rawRank": 3,
                "displayRank": 3,
                "eligiblePositions": [],
                "teamAtCaptured": "KC",
                "missingReason": None,
            },
            {
                # 排名超出 Top N → 不准入
                "sourcePlayerId": "7004",
                "name": "2027 Deep RB",
                "position": "RB",
                "rawRank": 800,
                "displayRank": 800,
                "eligiblePositions": ["RB"],
                "teamAtCaptured": "DET",
                "missingReason": None,
            },
        ]
        snapshot.import_snapshot(_snapshot_doc(snapshot_id="snap-y", entries=entries), self.db)
        status, doc = self._get(self._app(), "/data/center/draft-snapshot-2027.json?league=alpha")
        self.assertEqual(status, 200)
        self.assertEqual([row["sourcePlayerId"] for row in doc["rows"]], ["7001"])
        self.assertEqual(doc["coreStatus"]["rolledIn"], 1)


class CoreBaseListRouteTests(unittest.TestCase):
    """核心模式下的基础名单路由：活动名单非核心过滤版且核心不可用时必须 503，不得给全量名单。"""

    def setUp(self) -> None:
        draft_supply._CORE_FILE_CACHE.clear()
        draft_supply._BASE_LIST_FILE_CACHE.clear()
        self._tmp = tempfile.TemporaryDirectory(prefix="wb04b31_baselist_")
        self.base = Path(self._tmp.name).resolve()
        self.ws = fx.build_workspace(self.base)
        self.repo = self.ws["repo"]
        self.site = self.ws["site"]
        self.runtime = self.ws["runtime"]
        self.runtime.mkdir(parents=True, exist_ok=True)
        self.db = self.base / "center.sqlite"
        self.draft_dir = self.base / "draft"
        self.draft_dir.mkdir()
        pool_doc = {
            "schema": "wb04b3-pool-1",
            "generatedAt": "2026-12-27T00:00:00Z",
            "season": 2026,
            "source": {"fetchedAt": "2026-12-27T00:00:00Z"},
            "rows": [
                {
                    "sourcePlayerId": "3001",
                    "name": "Synthetic Pool WR",
                    "position": "WR",
                    "eligiblePositions": ["WR"],
                    "teamAtRead": "BUF",
                    "proTeamId": 2,
                    "entityType": "player",
                    "rankStatus": "ranked",
                    "displayRank": 10,
                    "season": 2026,
                }
            ],
        }
        result = publish.publish_base_list(
            self.repo,
            runtime_dir=self.runtime,
            parquet=self.ws["parquet"],
            players_pool=pool_doc,
            now=publish._parse_iso_utc("2026-12-27T00:00:00Z"),
        )
        self.assertEqual(result["status"], "published", result)
        self.assertFalse((self.runtime / core_roster.CORE_FILENAME).exists())

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _app(self) -> Any:
        config = ServerConfig(
            root=self.repo,
            db_path=self.db,
            site_dir=self.site,
            env_name="dev",
            default_league="alpha",
            base_list_dir=self.runtime,
            draft_data_dir=self.draft_dir,
            core_roster_enabled=True,
        )
        return create_app(config)

    def test_base_list_returns_503_when_core_unavailable(self) -> None:
        status, headers, body = fx.asgi_get(self._app(), "/data/center/base-list.json")
        self.assertEqual(status, 503)
        self.assertEqual(headers.get("x-jffl-core-status"), "unavailable")
        doc = json.loads(body)
        self.assertEqual(doc["schema"], "wb04b31-core-unavailable")
        self.assertEqual(doc["state"], "degraded")
        self.assertEqual(doc["reason"], "core_roster_unavailable")
        # 绝不以全量名单兜底
        self.assertNotIn(b"rows", body)

    def test_base_list_served_when_core_disabled(self) -> None:
        config = ServerConfig(
            root=self.repo,
            db_path=self.db,
            site_dir=self.site,
            env_name="dev",
            default_league="alpha",
            base_list_dir=self.runtime,
            draft_data_dir=self.draft_dir,
            core_roster_enabled=False,
        )
        status, _headers, body = fx.asgi_get(create_app(config), "/data/center/base-list.json")
        self.assertEqual(status, 200)
        doc = json.loads(body)
        self.assertGreater(len(doc["rows"]), 0)
        self.assertNotIn("coreRoster", doc.get("exclusions") or {})


class RookieAdmissionTests(unittest.TestCase):
    """``core_roster.admit_rookie_class`` 跨赛季准入纯计算测试。"""

    def _base_doc(self) -> dict[str, Any]:
        return _core_doc([_member("1001", "Synthetic Alpha QB")], season=2026)

    def test_rookies_enter_regardless_of_previous_season_list(self) -> None:
        doc, report = core_roster.admit_rookie_class(
            self._base_doc(),
            [
                {
                    "sourcePlayerId": "7001",
                    "name": "2027 Rookie WR",
                    "position": "WR",
                    "displayRank": 2,
                    "team": "BUF",
                }
            ],
            season=2027,
            now="2027-03-01T00:00:00Z",
        )
        self.assertEqual(len(report["added"]), 1)
        self.assertEqual(doc["season"], 2027)
        keys = {item["playerKey"] for item in doc["members"]}
        self.assertIn("espn:7001", keys)
        self.assertIn("espn:1001", keys)
        self.assertEqual(core_roster.validate_core_roster(doc), [])

    def test_rookie_admission_is_idempotent(self) -> None:
        rookies = [
            {
                "sourcePlayerId": "7001",
                "name": "2027 Rookie WR",
                "position": "WR",
                "displayRank": 2,
            }
        ]
        first, _ = core_roster.admit_rookie_class(
            self._base_doc(), rookies, season=2027, now="2027-03-01T00:00:00Z"
        )
        second, report = core_roster.admit_rookie_class(
            first, rookies, season=2027, now="2027-03-02T00:00:00Z"
        )
        self.assertEqual(report["added"], [])
        self.assertEqual(len(report["alreadyPresent"]), 1)
        self.assertEqual(len(second["members"]), len(first["members"]))

    def test_invalid_rookie_identity_is_skipped(self) -> None:
        _doc, report = core_roster.admit_rookie_class(
            self._base_doc(),
            [
                {"sourcePlayerId": "abc", "name": "X", "position": "WR", "displayRank": 1},
                {"sourcePlayerId": "7002", "name": "", "position": "WR", "displayRank": 2},
                {"sourcePlayerId": "7003", "name": "Y", "position": "WR", "displayRank": 501},
            ],
            season=2027,
            now="2027-03-01T00:00:00Z",
        )
        self.assertEqual(report["added"], [])
        self.assertEqual(len(report["skipped"]), 3)

    def test_season_regression_is_rejected(self) -> None:
        with self.assertRaises(core_roster.CoreRosterError):
            core_roster.admit_rookie_class(self._base_doc(), [], season=2025)

    def test_unauthorized_rookie_rank_source_is_blocked(self) -> None:
        doc, report = core_roster.admit_rookie_class(
            self._base_doc(),
            [
                {
                    "sourcePlayerId": "7001",
                    "name": "2027 Rookie WR",
                    "position": "WR",
                    "displayRank": 2,
                }
            ],
            season=2027,
            now="2027-03-01T00:00:00Z",
            rank_source_authorized=False,
        )
        self.assertEqual(report["added"], [])
        self.assertEqual(len(report["skipped"]), 1)
        self.assertEqual(report["skipped"][0]["reason"], "rank_source_unauthorized")
        self.assertEqual(len(doc["members"]), 1)
        self.assertEqual(len(doc["pendingReview"]), 1)
        self.assertIs(doc["policy"]["rankSource"]["rookieAuthorized"], False)
        # 未准入任何仅排名新秀成员，发布门禁不因“空准入”误报
        self.assertEqual(core_roster.publish_authorization_problems(doc), [])

    def test_authorized_rookie_members_pass_publish_gate(self) -> None:
        doc, _report = core_roster.admit_rookie_class(
            self._base_doc(),
            [
                {
                    "sourcePlayerId": "7001",
                    "name": "2027 Rookie WR",
                    "position": "WR",
                    "displayRank": 2,
                }
            ],
            season=2027,
            now="2027-03-01T00:00:00Z",
            rank_source_authorized=True,
        )
        self.assertEqual(core_roster.publish_authorization_problems(doc), [])


if __name__ == "__main__":
    unittest.main()
