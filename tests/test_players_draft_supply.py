"""WB-04B.4 正式 FastAPI 选秀供给集成测试（临时目录 / 隔离文件 / 零外网 / 零真实数据）。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from src.players import snapshot
from src.server.app import ServerConfig, create_app
from tests import players_publish_fixture as fx


def _recap_source() -> dict[str, Any]:
    return {
        "schema": "wb04b3-recap-1",
        "generatedAt": "2026-12-27T00:00:00Z",
        "season": 2026,
        "usage": "offline_only",
        "leagues": {
            "alpha": {
                "leagueId": "101",
                "name": "Alpha Synthetic League",
                "draftType": "SNAKE",
                "teamCount": 2,
                "rounds": 2,
                "pickCount": 2,
                "startAtUTC": "2026-08-26T04:00:00.000Z",
                "completeAtUTC": "2026-08-26T05:00:00.000Z",
                "reconciliation": {
                    "reconciled": True,
                    "diffs": [],
                    "checks": [{"item": "pickCount", "ok": True}],
                },
                "source": {
                    "detailFile": "secret_detail.json",
                    "detailSha256": "a" * 64,
                    "settingsFile": "secret_settings.json",
                    "settingsSha256": "b" * 64,
                },
                "events": [
                    {
                        "sourceEventId": "e1",
                        "sourceOrder": 1,
                        "overallPickNumber": 1,
                        "roundId": 1,
                        "roundPickNumber": 1,
                        "teamId": 1,
                        "teamAbbrev": "T1",
                        "teamName": "Team One",
                        "espnPlayerId": "1001",
                        "playerName": "Synthetic Alpha QB",
                        "position": "QB",
                        "eligiblePositions": ["QB"],
                        "bidAmount": None,
                        "source": "espn_draftDetail",
                        "internalNote": "Should Not Leak",
                    },
                    {
                        "sourceEventId": "e2",
                        "sourceOrder": 2,
                        "overallPickNumber": 2,
                        "roundId": 1,
                        "roundPickNumber": 2,
                        "teamId": 2,
                        "teamAbbrev": "T2",
                        "teamName": "Team Two",
                        "espnPlayerId": "9001",
                        "playerName": "Undrafted Rookie",
                        "position": "WR",
                        "eligiblePositions": ["WR"],
                        "bidAmount": None,
                    },
                ],
            },
            "beta": {
                "leagueId": "102",
                "name": "Beta Synthetic League",
                "draftType": "AUCTION",
                "teamCount": 1,
                "rounds": 1,
                "pickCount": 1,
                "totalBid": 10,
                "maxBid": 10,
                "completeAtUTC": "2026-08-30T15:00:00.000Z",
                "reconciliation": {"reconciled": True, "diffs": []},
                "events": [
                    {
                        "sourceEventId": "b1",
                        "sourceOrder": 1,
                        "overallPickNumber": 1,
                        "teamId": 3,
                        "teamAbbrev": "B1",
                        "teamName": "Beta Team",
                        "espnPlayerId": "2001",
                        "playerName": "Synthetic Base RB",
                        "position": "RB",
                        "eligiblePositions": ["RB"],
                        "bidAmount": 10,
                    }
                ],
            },
            "gamma": {
                "leagueId": "103",
                "name": "Gamma Synthetic League",
                "draftType": "SNAKE",
                "reconciliation": {"reconciled": True, "diffs": []},
                "events": [],
            },
        },
        "searchPool": [
            {
                "sourcePlayerId": "1001",
                "name": "Synthetic Alpha QB",
                "position": "QB",
                "eligiblePositions": ["QB"],
                "teamAtRead": "CIN",
            },
            {
                "sourcePlayerId": "9001",
                "name": "Undrafted Rookie",
                "position": "WR",
                "eligiblePositions": ["WR"],
                "teamAtRead": "FA",
            },
            {
                "sourcePlayerId": "9002",
                "name": "Undrafted Rookie",
                "position": "WR",
                "eligiblePositions": ["WR"],
                "teamAtRead": "",
            },
            {
                "sourcePlayerId": "2001",
                "name": "Synthetic Base RB",
                "position": "RB",
                "eligiblePositions": ["RB"],
                "teamAtRead": "BAL",
            },
        ],
    }


def _snapshot_doc(
    *,
    snapshot_id: str,
    league_id: str = "101",
    season: int = 2027,
    publish_status: str = "published",
    surfaces: tuple[str, ...] = ("public-center",),
    fields: list[str] | None = None,
    captured: str = "2027-08-01T10:00:00Z",
    entries: list[dict[str, Any]] | None = None,
    revision_of: str | None = None,
) -> dict[str, Any]:
    if entries is None:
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
    header: dict[str, Any] = {
        "snapshotId": snapshot_id,
        "schemaVersion": snapshot.SNAPSHOT_SCHEMA_VERSION,
        "season": season,
        "leagueId": league_id,
        "draftType": "SNAKE",
        "source": {"id": "synthetic_board", "label": "合成榜单", "traceable": True},
        "capturedAtUTC": captured,
        "sourceAsOf": captured,
        "scoringProfile": "PPR_1QB",
        "budget": 200,
        "teamCount": 2,
        "dataBasis": "pre_draft_board",
        "publishStatus": publish_status,
        "displayScope": {
            "surfaces": list(surfaces),
            "fields": fields
            if fields is not None
            else ["displayRank", "adp", "referencePrice", "currency"],
        },
        "recordCount": len(entries),
        "marketRecordCount": 2,
        "internalNote": "Should Not Leak",
    }
    if revision_of is not None:
        header["revisionOf"] = revision_of
    doc: dict[str, Any] = {
        "schema": snapshot.SNAPSHOT_SCHEMA,
        "header": header,
        "league": {"leagueId": league_id, "draftType": "SNAKE", "entries": entries},
        "market": {
            "entries": [
                {"sourcePlayerId": "1001", "adp": 1.5, "referencePrice": 55, "currency": "USD"},
                {"sourcePlayerId": "9001", "adp": 0, "referencePrice": None, "currency": "USD"},
            ]
        },
        "draftResults": [
            {"sourcePlayerId": "1001", "teamId": 1, "pickNumber": 1, "internalNote": "no"}
        ],
    }
    return snapshot.finalize_snapshot(doc)


class DraftSupplyTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="wb04b4_supply_")
        self.base = Path(self._tmp.name).resolve()
        self.ws = fx.build_workspace(self.base)
        self.repo = self.ws["repo"]
        self.site = self.ws["site"]
        self.db = self.base / "center.sqlite"
        self.draft_dir = self.base / "draft"
        self.draft_dir.mkdir()
        self.recap_path = self.draft_dir / "draft-recap-2026.json"
        self.recap_path.write_text(
            json.dumps(_recap_source(), ensure_ascii=False), encoding="utf-8"
        )
        self.app = self._make_app()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _make_app(self, *, env_name: str = "dev", draft_dir: Path | None = None) -> Any:
        config = ServerConfig(
            root=self.repo,
            db_path=self.db,
            site_dir=self.site,
            env_name=env_name,
            default_league="alpha",
            base_list_dir=self.ws["runtime"],
            draft_data_dir=draft_dir if draft_dir is not None else self.draft_dir,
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


class RecapRouteTests(DraftSupplyTestBase):
    def test_recap_filters_requested_league_and_strips_internal_fields(self) -> None:
        status, headers, doc, body = self._get(
            self.app, "/data/center/draft-recap-2026.json?league=alpha"
        )
        self.assertEqual(status, 200)
        self.assertTrue(headers["content-type"].startswith("application/json"))
        self.assertIn("etag", headers)
        self.assertEqual(doc["schema"], "wb04b3-recap-1")
        self.assertEqual(doc["state"], "ok")
        self.assertEqual(list(doc["leagues"].keys()), ["alpha"])
        self.assertNotIn("searchPool", doc)
        self.assertNotIn(b"searchPool", body)
        self.assertNotIn(b"Should Not Leak", body)
        self.assertNotIn(b"manager", body)
        self.assertNotIn(b"internalNote", body)
        self.assertNotIn(b"secret_detail", body)
        league = doc["leagues"]["alpha"]
        self.assertEqual(league["leagueId"], "101")
        self.assertEqual(league["pickCount"], 2)
        self.assertEqual(len(league["events"]), 2)
        self.assertEqual(
            league["reconciliation"],
            {
                "reconciled": True,
                "diffCount": 0,
                "checksTotal": 1,
                "checksOk": 1,
            },
        )
        ev = league["events"][0]
        self.assertEqual(ev["playerName"], "Synthetic Alpha QB")
        # 由身份池补齐当前 NFL 球队；原事件中没有该字段
        self.assertEqual(ev["currentTeam"], "CIN")
        self.assertTrue(ev["hasAtlas"])
        self.assertEqual(ev["atlasId"], "00-0000001")
        # 不返回整份 searchPool；未选中缺值保持 null/""
        self.assertEqual(league["events"][1]["currentTeam"], "FA")

    def test_recap_conditional_get_returns_304_for_same_etag(self) -> None:
        path = "/data/center/draft-recap-2026.json?league=alpha"
        status, headers, _, body = self._get(self.app, path)
        self.assertEqual(status, 200)
        etag = headers["etag"]
        self.assertTrue(body)
        st_304, headers_304, body_304 = fx.asgi_get(self.app, path, headers={"If-None-Match": etag})
        self.assertEqual(st_304, 304)
        self.assertEqual(body_304, b"")
        self.assertEqual(headers_304["etag"], etag)
        self.assertEqual(headers_304["cache-control"], "no-cache")
        # 换联盟后 ETag 不同，不允许复用上一联盟的 304
        st_other, _, body_other = fx.asgi_get(
            self.app,
            "/data/center/draft-recap-2026.json?league=beta",
            headers={"If-None-Match": etag},
        )
        self.assertEqual(st_other, 200)
        self.assertTrue(body_other)

    def test_recap_league_switch_isolation_and_unknown_league(self) -> None:
        _, _, beta, _ = self._get(self.app, "/data/center/draft-recap-2026.json?league=beta")
        self.assertEqual(list(beta["leagues"].keys()), ["beta"])
        self.assertEqual(beta["leagues"]["beta"]["totalBid"], 10)
        self.assertEqual(beta["leagues"]["beta"]["events"][0]["playerName"], "Synthetic Base RB")
        self.assertEqual(beta["leagues"]["beta"]["events"][0]["currentTeam"], "BAL")
        # beta AUCTION 事件没有 roundId/roundPickNumber；不得串入 alpha
        self.assertNotIn("Synthetic Alpha QB", json.dumps(beta, ensure_ascii=False))

        status, _, err, _ = self._get(self.app, "/data/center/draft-recap-2026.json?league=unknown")
        self.assertEqual(status, 404)
        self.assertEqual(err["state"], "error")
        self.assertEqual(err["reason"], "unknown_league")
        self.assertNotIn("Alpha Synthetic League", json.dumps(err, ensure_ascii=False))

        status2, _, err2, _ = self._get(self.app, "/data/center/draft-recap-2026.json")
        self.assertEqual(status2, 400)
        self.assertEqual(err2["reason"], "missing_league")

        status3, _, err3, _ = self._get(
            self.app, "/data/center/draft-recap-2026.json?league=..%2Falpha"
        )
        self.assertEqual(status3, 404)
        self.assertEqual(err3["reason"], "unknown_league")

    def test_recap_search_returns_selected_and_unselected_without_pool_dump(self) -> None:
        status, _, doc, body = self._get(
            self.app, "/data/center/draft-recap-2026.json?league=alpha&q=Undrafted"
        )
        self.assertEqual(status, 200)
        self.assertEqual(len(doc["leagues"]["alpha"]["events"]), 1)
        self.assertEqual(doc["search"]["selectedCount"], 1)
        # 9001 已选中；9002 未被选中
        self.assertEqual(doc["search"]["unselectedTotal"], 1)
        self.assertEqual(len(doc["search"]["unselected"]), 1)
        self.assertTrue(doc["search"]["poolAvailable"])
        self.assertLess(len(body), 4000)
        self.assertNotIn(b"searchPool", body)
        # 清空搜索恢复全部实际记录
        _, _, full, _ = self._get(self.app, "/data/center/draft-recap-2026.json?league=alpha")
        self.assertEqual(len(full["leagues"]["alpha"]["events"]), 2)
        # 无检索库时不得断言未选中为 0 人：明确 poolAvailable=false
        src = _recap_source()
        src.pop("searchPool")
        self.recap_path.write_text(json.dumps(src, ensure_ascii=False), encoding="utf-8")
        _, _, no_pool, _ = self._get(
            self.app, "/data/center/draft-recap-2026.json?league=alpha&q=Undrafted"
        )
        self.assertFalse(no_pool["search"]["poolAvailable"])
        self.assertEqual(no_pool["search"]["unselectedTotal"], 0)
        # 超长查询 400
        status, _, err, _ = self._get(
            self.app, "/data/center/draft-recap-2026.json?league=alpha&q=" + "a" * 200
        )
        self.assertEqual(status, 400)
        self.assertEqual(err["reason"], "query_too_long")

    def test_recap_missing_corrupt_and_league_mapping_mismatch(self) -> None:
        self.recap_path.unlink()
        status, _, doc, _ = self._get(self.app, "/data/center/draft-recap-2026.json?league=alpha")
        self.assertEqual(status, 200)
        self.assertEqual(doc["state"], "empty")
        self.assertEqual(doc["reason"], "recap_not_provided")
        self.assertEqual(doc["leagues"], {})

        self.recap_path.write_text("{broken", encoding="utf-8")
        status, _, err, _ = self._get(self.app, "/data/center/draft-recap-2026.json?league=alpha")
        self.assertEqual(status, 503)
        self.assertEqual(err["state"], "error")
        self.assertEqual(err["reason"], "data_file_invalid_json")

        src = _recap_source()
        src["leagues"]["alpha"]["leagueId"] = "999"
        self.recap_path.write_text(json.dumps(src, ensure_ascii=False), encoding="utf-8")
        status, _, err, _ = self._get(self.app, "/data/center/draft-recap-2026.json?league=alpha")
        self.assertEqual(status, 503)
        self.assertEqual(err["reason"], "recap_league_mapping_mismatch")

        # 配置中存在但未参与 2026 复盘的联盟（rookie/gamma-like）→ 200 空态
        src = _recap_source()
        src["leagues"].pop("alpha")
        self.recap_path.write_text(json.dumps(src, ensure_ascii=False), encoding="utf-8")
        status, _, doc, _ = self._get(self.app, "/data/center/draft-recap-2026.json?league=alpha")
        self.assertEqual(status, 200)
        self.assertEqual(doc["reason"], "league_not_in_recap")

    def test_recap_file_version_and_env_cache_isolation(self) -> None:
        _, _, first, _ = self._get(self.app, "/data/center/draft-recap-2026.json?league=alpha")
        self.assertEqual(len(first["leagues"]["alpha"]["events"]), 2)
        src = _recap_source()
        src["leagues"]["alpha"]["pickCount"] = 1
        src["leagues"]["alpha"]["events"] = src["leagues"]["alpha"]["events"][:1]
        self.recap_path.write_text(json.dumps(src, ensure_ascii=False, indent=2), encoding="utf-8")
        _, _, second, _ = self._get(self.app, "/data/center/draft-recap-2026.json?league=alpha")
        self.assertEqual(len(second["leagues"]["alpha"]["events"]), 1)
        self.assertNotEqual(first["dataVersion"], second["dataVersion"])
        # 不同环境读同一文件但缓存键隔离（不串联盟/环境）
        prod_app = self._make_app(env_name="prod")
        status, headers, prod_doc, _ = self._get(
            prod_app, "/data/center/draft-recap-2026.json?league=beta"
        )
        self.assertEqual(status, 200)
        self.assertEqual(headers["x-jffl-env"], "prod")
        self.assertIn("beta", prod_doc["leagues"])
        self.assertNotIn("alpha", prod_doc["leagues"])


class SnapshotRouteTests(DraftSupplyTestBase):
    def _import(self, doc: dict[str, Any]) -> dict[str, Any]:
        return snapshot.import_snapshot(doc, self.db)

    def test_snapshot_conditional_get_returns_304_for_same_version(self) -> None:
        self.assertEqual(self._import(_snapshot_doc(snapshot_id="snap-304"))["status"], "inserted")
        path = "/data/center/draft-snapshot-2027.json?league=alpha"
        status, headers, _, body = self._get(self.app, path)
        self.assertEqual(status, 200)
        etag = headers["etag"]
        self.assertTrue(body)
        st_304, headers_304, body_304 = fx.asgi_get(self.app, path, headers={"If-None-Match": etag})
        self.assertEqual(st_304, 304)
        self.assertEqual(body_304, b"")
        self.assertEqual(headers_304["etag"], etag)
        # 弱 ETag 写法同样命中
        st_weak, _, _ = fx.asgi_get(self.app, path, headers={"If-None-Match": f"W/{etag}"})
        self.assertEqual(st_weak, 304)
        # 计分制筛选变化时 ETag 不同，仍返回完整正文
        st_other, _, body_other = fx.asgi_get(
            self.app,
            "/data/center/draft-snapshot-2027.json?league=alpha&scoring=HALF_PPR",
            headers={"If-None-Match": etag},
        )
        self.assertEqual(st_other, 200)
        self.assertTrue(body_other)

    def test_snapshot_empty_states_and_unknown_league(self) -> None:
        status, _, doc, _ = self._get(
            self.app, "/data/center/draft-snapshot-2027.json?league=alpha"
        )
        self.assertEqual(status, 200)
        self.assertEqual(doc["state"], "empty")
        self.assertEqual(doc["schema"], "wb04b3-snapshot-query-1")
        self.assertEqual(doc["rows"], [])
        self.assertEqual(doc["league"], "alpha")

        status2, _, err, _ = self._get(self.app, "/data/center/draft-snapshot-2027.json?league=zzz")
        self.assertEqual(status2, 404)
        self.assertEqual(err["reason"], "unknown_league")
        status3, _, err3, _ = self._get(self.app, "/data/center/draft-snapshot-2027.json")
        self.assertEqual(status3, 400)
        self.assertEqual(err3["reason"], "missing_league")

    def test_snapshot_valid_published_only_public_fields_and_market_gating(self) -> None:
        doc = _snapshot_doc(snapshot_id="snap-1")
        self.assertEqual(self._import(doc)["status"], "inserted")
        status, headers, out, body = self._get(
            self.app, "/data/center/draft-snapshot-2027.json?league=alpha"
        )
        self.assertEqual(status, 200)
        self.assertIn("etag", headers)
        self.assertEqual(out["state"], "ok")
        self.assertEqual(out["snapshotId"], "snap-1")
        self.assertEqual(out["league"], "alpha")
        self.assertEqual(out["surface"], "public-center")
        self.assertEqual(out["recordCount"], 2)
        self.assertEqual(len(out["rows"]), 2)
        row0 = out["rows"][0]
        self.assertEqual(row0["name"], "Synthetic Alpha QB")
        self.assertEqual(row0["position"], "QB")
        self.assertEqual(row0["displayRank"], 1)
        self.assertEqual(row0["adp"], 1.5)
        self.assertEqual(row0["referencePrice"], 55)
        self.assertEqual(row0["currency"], "USD")
        row1 = out["rows"][1]
        self.assertIsNone(row1["displayRank"])
        self.assertEqual(row1["adp"], 0)  # 真实零保留
        self.assertEqual(row1["eligiblePositions"], ["WR", "TE"])
        self.assertNotIn(b"Should Not Leak", body)
        self.assertNotIn(b"manager", body)
        self.assertNotIn(b"internalNote", body)
        self.assertNotIn(b"owner", body)
        self.assertNotIn("freeze", out["header"])
        self.assertEqual(
            out["draftResults"], [{"sourcePlayerId": "1001", "teamId": 1, "pickNumber": 1}]
        )

        # 未授权字段（displayScope.fields 不含 market 字段）→ 不返回 adp/referencePrice/currency
        doc2 = _snapshot_doc(
            snapshot_id="snap-2",
            captured="2027-08-02T10:00:00Z",
            fields=["displayRank"],
        )
        self.assertEqual(self._import(doc2)["status"], "inserted")
        _, _, gated, body2 = self._get(
            self.app, "/data/center/draft-snapshot-2027.json?league=alpha"
        )
        self.assertEqual(gated["snapshotId"], "snap-2")
        self.assertNotIn("adp", gated["rows"][0])
        self.assertNotIn("referencePrice", gated["rows"][0])
        self.assertNotIn("currency", gated["rows"][0])
        self.assertNotIn(b'"adp"', body2)
        self.assertEqual(gated["rows"][0]["displayRank"], 1)

    def test_snapshot_ignores_internal_retracted_wrong_league_and_wrong_season(self) -> None:
        # 内部/撤回/错误联盟/错误赛季/错误 surface 都不得作为有效版本返回
        cases: list[dict[str, Any]] = [
            {"publish_status": "internal_only", "snapshot_id": "internal-1"},
            {"publish_status": "retracted", "snapshot_id": "retracted-1"},
            {"league_id": "102", "snapshot_id": "beta-1"},
            {"season": 2026, "snapshot_id": "old-season-1"},
            {"surfaces": ("internal",), "snapshot_id": "internal-surface-1"},
        ]
        for idx, kwargs in enumerate(cases):
            doc = _snapshot_doc(captured=f"2027-08-0{idx + 1}T10:00:00Z", **kwargs)
            result = self._import(doc)
            self.assertEqual(result["status"], "inserted", result)
        status, _, out, _ = self._get(
            self.app, "/data/center/draft-snapshot-2027.json?league=alpha"
        )
        self.assertEqual(status, 200)
        self.assertEqual(out["state"], "empty")
        self.assertEqual(out["reason"], "not_permitted_for_surface")

        # beta 只返回 beta 联盟的快照（season 2027 / leagueId 102）
        beta_doc = _snapshot_doc(
            snapshot_id="beta-valid",
            league_id="102",
            captured="2027-08-10T10:00:00Z",
            entries=[
                {
                    "sourcePlayerId": "2001",
                    "name": "Synthetic Base RB",
                    "position": "RB",
                    "displayRank": 1,
                    "rawRank": 1,
                    "eligiblePositions": ["RB"],
                    "teamAtCaptured": "BAL",
                }
            ],
        )
        self.assertEqual(self._import(beta_doc)["status"], "inserted")
        _, _, beta, _ = self._get(self.app, "/data/center/draft-snapshot-2027.json?league=beta")
        self.assertEqual(beta["snapshotId"], "beta-valid")
        self.assertEqual(beta["rows"][0]["sourcePlayerId"], "2001")
        # alpha 仍为空态，不串 beta
        _, _, alpha_after, _ = self._get(
            self.app, "/data/center/draft-snapshot-2027.json?league=alpha"
        )
        self.assertEqual(alpha_after["state"], "empty")

    def test_snapshot_latest_valid_version_retracted_fallback_and_cache_version(self) -> None:
        self._import(_snapshot_doc(snapshot_id="v1", captured="2027-08-01T10:00:00Z"))
        _, _, out1, _ = self._get(self.app, "/data/center/draft-snapshot-2027.json?league=alpha")
        self.assertEqual(out1["snapshotId"], "v1")
        self._import(_snapshot_doc(snapshot_id="v2", captured="2027-08-02T10:00:00Z"))
        _, _, out2, _ = self._get(self.app, "/data/center/draft-snapshot-2027.json?league=alpha")
        self.assertEqual(out2["snapshotId"], "v2")
        self.assertNotEqual(out1["dataVersion"], out2["dataVersion"])
        # v3 撤回/内部版本不得覆盖 v2
        self._import(
            _snapshot_doc(
                snapshot_id="v3", captured="2027-08-03T10:00:00Z", publish_status="internal_only"
            )
        )
        self._import(
            _snapshot_doc(
                snapshot_id="v4", captured="2027-08-04T10:00:00Z", publish_status="retracted"
            )
        )
        _, _, out3, _ = self._get(self.app, "/data/center/draft-snapshot-2027.json?league=alpha")
        self.assertEqual(out3["snapshotId"], "v2")

    def test_snapshot_source_and_scoring_filters(self) -> None:
        self._import(_snapshot_doc(snapshot_id="ppr-1", captured="2027-08-01T10:00:00Z"))
        other = _snapshot_doc(snapshot_id="half-1", captured="2027-08-02T10:00:00Z")
        other["header"]["scoringProfile"] = "HALF_PPR"
        other = snapshot.finalize_snapshot(other)
        self._import(other)
        _, _, default, _ = self._get(self.app, "/data/center/draft-snapshot-2027.json?league=alpha")
        self.assertEqual(default["snapshotId"], "half-1")
        _, _, ppr, _ = self._get(
            self.app,
            "/data/center/draft-snapshot-2027.json?league=alpha&scoring=PPR_1QB",
        )
        self.assertEqual(ppr["snapshotId"], "ppr-1")
        _, _, other_source, _ = self._get(
            self.app,
            "/data/center/draft-snapshot-2027.json?league=alpha&source=no_such_source",
        )
        self.assertEqual(other_source["state"], "empty")

    def test_snapshot_unreadable_database_returns_503_not_empty(self) -> None:
        self.db.write_bytes(b"not a sqlite database")
        status, _, err, _ = self._get(
            self.app, "/data/center/draft-snapshot-2027.json?league=alpha"
        )
        self.assertEqual(status, 503)
        self.assertEqual(err["state"], "error")


if __name__ == "__main__":
    unittest.main()
