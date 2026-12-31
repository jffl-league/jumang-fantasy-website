"""WB-04B.3 全量球员池与基础名单合并离线测试（零联网、零真实凭据）。"""

from __future__ import annotations

import copy
import json
import unittest
from typing import Any

from src.players import base_list, identity, pool


def _raw_player(
    pid: Any,
    name: str,
    pos: Any,
    *,
    rank: int | None = None,
    published: bool = False,
    pro_team: int = 1,
    slots: list[int] | None = None,
) -> dict[str, Any]:
    player: dict[str, Any] = {
        "id": pid,
        "fullName": name,
        "defaultPositionId": pos,
        "proTeamId": pro_team,
        "eligibleSlots": slots if slots is not None else [],
    }
    if rank is not None:
        player["draftRanksByRankType"] = {
            "STANDARD": {"rank": rank, "published": published, "auctionValue": 3}
        }
    return player


def _raw_players() -> list[dict[str, Any]]:
    return [
        _raw_player(11, "Alpha Back", 2, rank=1),
        _raw_player(12, "Beta Wide", 3, rank=2, pro_team=17),
        _raw_player(13, "Gamma Wide", 3, rank=2),
        _raw_player(14, "Delta Rookie", 3),
        _raw_player(15, "Patriots D/ST", 16, rank=10, pro_team=17),
        _raw_player(16, "Free Agent Back", 2, pro_team=0),
        _raw_player(17, "Unsigned Team Back", 2, pro_team=99),
        _raw_player(11, "Alpha Back Duplicate", 2, rank=1),
        _raw_player(90, "Coach Person", 14),
        _raw_player(91, "Team QB", 15),
        _raw_player(92, "Punter Person", 7),
        _raw_player(93, "Unspecified", 0),
        _raw_player(94, "Missing Pos", None),
        _raw_player(95, "Odd Pos", 17),
    ]


def _base_doc() -> dict[str, Any]:
    row = {
        "playerKey": "espn:11",
        "entityType": "player",
        "status": "atlas",
        "hasAtlas": True,
        "name": "Alpha Back",
        "position": "RB",
        "rawPosition": "RB",
        "positionMissing": False,
        "positionNote": None,
        "team": "ATL",
        "teamState": "active",
        "teamNote": None,
        "espnId": "11",
        "gsisId": "00-0000001",
        "atlasId": "atlas-alpha",
        "atlasRank": 5,
        "evidence": ["atlas_index"],
    }
    return {
        "schema": base_list.BASE_LIST_SCHEMA,
        "generatedAt": "2026-12-01T00:00:00Z",
        "season": 2026,
        "week": 15,
        "weekLabel": "W15",
        "scope": "verified_identity",
        "counts": {
            "all": 1,
            "atlas": 1,
            "baseOnly": 0,
            "dst": 0,
            "personal": 1,
            "missingPosition": 0,
            "freeAgentTeam": 0,
            "missingTeam": 0,
        },
        "sources": [
            {
                "id": "atlas_index",
                "type": "atlas_index",
                "label": "球员图鉴索引",
                "appliesTo": ["elite"],
                "appliesToLabel": "精英盟",
                "season": 2026,
                "weeks": [],
                "week": None,
                "coverage": "图鉴 1 人",
                "observedAt": "2026-12-01T00:00:00Z",
                "timeNote": None,
                "note": "图鉴来源",
            },
            {
                "id": "league_roster_snapshot",
                "type": "league_roster_snapshot",
                "label": "联盟名册快照",
                "appliesTo": ["elite", "salarycap"],
                "appliesToLabel": "三盟",
                "season": 2026,
                "weeks": [15],
                "week": 15,
                "coverage": "W15 名册",
                "observedAt": "2026-12-01T00:00:00Z",
                "timeNote": None,
                "note": "名册来源",
            },
        ],
        "exclusions": {"existing": 1},
        "rows": [row],
    }


def _pool_doc() -> dict[str, Any]:
    return pool.build_pool(
        _raw_players(),
        season=2026,
        source={"id": "espn_seasons_players", "fetchedAt": "2026-12-27T00:00:00Z"},
        generated_at="2026-12-27T00:00:00Z",
    )


class PoolBuildTests(unittest.TestCase):
    def test_filters_exclusions_and_counts(self) -> None:
        doc = _pool_doc()
        counts = doc["counts"]
        self.assertEqual(doc["schema"], pool.POOL_SCHEMA)
        self.assertEqual(doc["usage"], "offline_only")
        self.assertEqual(counts["rawRows"], 14)
        self.assertEqual(counts["excludedRows"], 6)
        self.assertEqual(counts["duplicatesDropped"], 1)
        self.assertEqual(counts["uniqueEntities"], 7)
        self.assertEqual(
            counts["exclusionReasons"],
            {
                "coach": 1,
                "missing_position": 1,
                "punter": 1,
                "team_qb": 1,
                "unspecified_position": 1,
                "unsupported_position_17": 1,
            },
        )
        self.assertEqual(counts["ranked"], 4)
        self.assertEqual(counts["rankedPublishedTrue"], 0)
        self.assertEqual(counts["rankedPublishedFalse"], 4)
        self.assertEqual(counts["unranked"], 3)
        self.assertEqual(counts["dstEntities"], 1)
        self.assertEqual(counts["displayRankRange"], [1, 4])
        self.assertEqual(counts["rawRankRange"], [1, 10])
        self.assertEqual(counts["rawRankGapCount"], 7)
        self.assertEqual(pool.validate_pool_doc(doc), [])

    def test_display_rank_order_ties_and_metadata(self) -> None:
        doc = _pool_doc()
        rows = doc["rows"]
        ranked = [row for row in rows if row["rankStatus"] == "ranked"]
        self.assertEqual([row["sourcePlayerId"] for row in ranked], ["11", "12", "13", "15"])
        self.assertEqual([row["displayRank"] for row in ranked], [1, 2, 3, 4])
        dst = next(row for row in rows if row["sourcePlayerId"] == "15")
        self.assertEqual(dst["entityType"], "team_entity")
        self.assertEqual(dst["positionLabel"], "D/ST")
        self.assertEqual(dst["teamAtRead"], identity.team_code_from_pro_team_id(17))
        rookie = next(row for row in rows if row["sourcePlayerId"] == "14")
        self.assertIsNone(rookie["displayRank"])
        self.assertEqual(rookie["rankStatus"], "unranked")
        free_agent = next(row for row in rows if row["sourcePlayerId"] == "16")
        self.assertEqual(free_agent["proTeamId"], 0)
        self.assertEqual(free_agent["teamAtRead"], "")

    def test_players_view_wrapped_shape_and_errors(self) -> None:
        wrapped = {"players": [{"player": _raw_player(21, "Wrapped Guy", 1, rank=1)}]}
        players = pool.load_players(wrapped)
        self.assertEqual(len(players), 1)
        doc = pool.build_pool(players, season=2026)
        self.assertEqual(doc["rows"][0]["name"], "Wrapped Guy")
        with self.assertRaises(pool.PoolError):
            pool.load_players({"unexpected": []})
        with self.assertRaises(pool.PoolError):
            pool.load_players("not-a-list")

    def test_missing_id_and_bad_inputs(self) -> None:
        players = [{"fullName": "No Id", "defaultPositionId": 1}]
        doc = pool.build_pool(players, season=2026)
        self.assertEqual(doc["counts"]["excludedRows"], 1)
        self.assertEqual(doc["counts"]["exclusionReasons"], {"missing_espn_id": 1})
        with self.assertRaises(pool.PoolError):
            pool.build_pool("bad", season=2026)  # type: ignore[arg-type]

    def test_validate_pool_detects_duplicates_and_bad_ranks(self) -> None:
        doc = _pool_doc()
        bad = copy.deepcopy(doc)
        bad["rows"][1]["sourcePlayerId"] = bad["rows"][0]["sourcePlayerId"]
        bad["rows"][2]["displayRank"] = 1
        errors = pool.validate_pool_doc(bad)
        self.assertTrue(any("duplicate_or_missing_id" in err for err in errors))
        self.assertTrue(any("duplicate_display_rank" in err for err in errors))
        with self.assertRaises(pool.PoolError):
            pool.slice_display(doc["rows"], 0)
        with self.assertRaises(pool.PoolError):
            pool.slice_display(doc["rows"], "bogus")


class SliceAndCompareTests(unittest.TestCase):
    def test_slice_display_keeps_original_ranks(self) -> None:
        rows = _pool_doc()["rows"]
        top2 = pool.slice_display(rows, 2)
        self.assertEqual([row["displayRank"] for row in top2], [1, 2])
        self.assertEqual([row["sourcePlayerId"] for row in top2], ["11", "12"])
        all_ranked = pool.slice_display(rows, "all")
        self.assertEqual(len(all_ranked), 4)
        self.assertNotIn(None, [row["displayRank"] for row in all_ranked])

    def test_compare_candidate_top(self) -> None:
        doc = _pool_doc()
        candidates = [
            {"espnPlayerId": "11", "espnRawStandardRank": "1", "name": "Alpha Back"},
            {"espnPlayerId": "12", "espnRawStandardRank": "2", "name": "Beta Wide"},
        ]
        result = pool.compare_candidate_top(candidates, doc, limit=2)
        self.assertEqual(result["compared"], 2)
        self.assertEqual(result["poolTopCount"], 2)
        self.assertEqual(result["mismatchCount"], 0)
        tampered = copy.deepcopy(candidates)
        tampered[1]["name"] = "Someone Else"
        bad = pool.compare_candidate_top(tampered, doc, limit=2)
        self.assertEqual(bad["mismatchCount"], 1)
        self.assertEqual(bad["mismatches"][0]["field"], "name")
        short = pool.compare_candidate_top(candidates[:1], doc, limit=2)
        self.assertEqual(short["compared"], 1)


class MergePoolTests(unittest.TestCase):
    def test_merge_adds_entities_without_mutating_inputs(self) -> None:
        base_doc = _base_doc()
        pool_doc = _pool_doc()
        base_before = copy.deepcopy(base_doc)
        pool_before = copy.deepcopy(pool_doc)
        merged = base_list.merge_pool_into_base_list(
            base_doc, pool_doc, generated_at="2026-12-27T01:00:00Z"
        )
        self.assertEqual(base_doc, base_before)
        self.assertEqual(pool_doc, pool_before)
        self.assertEqual(base_list.validate_base_list(merged), [])
        rows = {row["playerKey"]: row for row in merged["rows"]}
        self.assertIn("espn:11", rows)
        self.assertEqual(rows["espn:11"]["evidence"], ["atlas_index", "espn_player_pool"])
        self.assertTrue(rows["espn:11"]["hasAtlas"])
        self.assertTrue(rows["espn:11"]["entityType"] == "player")
        self.assertIn("espn:14", rows)
        self.assertEqual(rows["espn:14"]["status"], "base_only")
        self.assertFalse(rows["espn:14"]["hasAtlas"])
        self.assertEqual(rows["espn:14"]["teamState"], "active")
        self.assertEqual(rows["espn:16"]["teamState"], "free_agent")
        self.assertEqual(rows["espn:16"]["teamNote"], "ESPN 未登记球队")
        self.assertEqual(rows["espn:17"]["teamState"], "missing")
        self.assertEqual(rows["espn:17"]["teamNote"], "ESPN 球队未提供")
        dst_code = identity.team_code_from_pro_team_id(17) or ""
        dst = rows["DST:" + dst_code]
        self.assertEqual(dst["entityType"], "team_entity")
        self.assertEqual(dst["status"], "team_entity")
        self.assertEqual(dst["position"], "D/ST")
        self.assertEqual(dst["espnId"], "15")
        counts = merged["counts"]
        self.assertEqual(counts["all"], 7)
        self.assertEqual(counts["atlas"], 1)
        self.assertEqual(counts["baseOnly"], 5)
        self.assertEqual(counts["dst"], 1)
        espn_excl = merged["exclusions"]["espnPool"]
        self.assertEqual(espn_excl["uniqueEntities"], 7)
        self.assertEqual(espn_excl["addedToBaseList"], 6)
        self.assertEqual(espn_excl["enrichedExistingRows"], 1)
        sources = [s for s in merged["sources"] if s["type"] == base_list.SOURCE_ESPN_POOL]
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0]["appliesTo"], ["elite", "salarycap"])
        self.assertEqual(sources[0]["observedAt"], "2026-12-27T00:00:00Z")
        self.assertIn("不展示选秀排名、ADP、参考价或成交价", sources[0]["note"])
        self.assertNotEqual(merged["dataVersion"], base_doc.get("dataVersion"))

    def test_merge_skips_dst_without_team_and_rejects_bad_schema(self) -> None:
        base_doc = _base_doc()
        pool_doc = _pool_doc()
        dst = next(row for row in pool_doc["rows"] if row["sourcePlayerId"] == "15")
        dst["teamAtRead"] = ""
        merged = base_list.merge_pool_into_base_list(base_doc, pool_doc)
        self.assertEqual(merged["exclusions"]["espnPool"]["skipped"], {"dst_missing_team_code": 1})
        self.assertEqual(merged["counts"]["dst"], 0)
        with self.assertRaises(ValueError):
            base_list.merge_pool_into_base_list(base_doc, {"schema": "other"})
        with self.assertRaises(ValueError):
            base_list.merge_pool_into_base_list({"schema": "other"}, pool_doc)

    def test_serialize_is_compact_and_roundtrips(self) -> None:
        merged = base_list.merge_pool_into_base_list(_base_doc(), _pool_doc())
        text = base_list.serialize_base_list(merged)
        self.assertNotIn("\n  ", text)
        self.assertEqual(len(json.loads(text)["rows"]), len(merged["rows"]))

    def test_merge_is_idempotent_when_applied_twice(self) -> None:
        once = base_list.merge_pool_into_base_list(_base_doc(), _pool_doc())
        twice = base_list.merge_pool_into_base_list(once, _pool_doc())
        self.assertEqual(
            [row["playerKey"] for row in once["rows"]], [row["playerKey"] for row in twice["rows"]]
        )
        self.assertEqual(twice["exclusions"]["espnPool"]["addedToBaseList"], 0)
        self.assertEqual(
            len([s for s in twice["sources"] if s["type"] == base_list.SOURCE_ESPN_POOL]),
            1,
        )


if __name__ == "__main__":
    unittest.main()
