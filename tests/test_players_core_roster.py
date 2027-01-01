"""WB-04B.3.1 核心名单纯计算、构建目录与发布器集成测试（临时目录 / 合成夹具 / 零联网）。"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any

from src.players import base_list, core_build, core_roster, publish
from tests import players_publish_fixture as fx

NOW = "2026-12-27T00:00:00Z"
ATLAS_TIME = "2026-12-26T00:00:00Z"
ROSTER_TIME = "2026-12-26T12:00:00Z"
DRAFT_TIME = "2026-12-25T00:00:00Z"
POOL_TIME = "2026-12-27T11:00:00Z"


def _row(
    key: str,
    espn: str,
    *,
    entity: str = "player",
    status: str = "base_only",
    name: str | None = None,
    position: str = "WR",
    team: str = "KC",
    evidence: list[str] | None = None,
    atlas_id: str | None = None,
    atlas_rank: int | None = None,
) -> dict[str, Any]:
    if entity == "team_entity":
        return {
            "playerKey": key,
            "entityType": "team_entity",
            "status": "team_entity",
            "hasAtlas": False,
            "name": name or f"{team} D/ST",
            "position": "D/ST",
            "rawPosition": "D/ST",
            "positionMissing": False,
            "positionNote": None,
            "team": team,
            "teamState": "active",
            "teamNote": None,
            "espnId": espn,
            "gsisId": None,
            "atlasId": None,
            "atlasRank": None,
            "evidence": evidence or [base_list.SOURCE_ESPN_POOL],
        }
    is_atlas = status == "atlas"
    return {
        "playerKey": key,
        "entityType": "player",
        "status": status,
        "hasAtlas": is_atlas,
        "name": name or f"Player {espn}",
        "position": position,
        "rawPosition": position,
        "positionMissing": False,
        "positionNote": None,
        "team": team,
        "teamState": "active",
        "teamNote": None,
        "espnId": espn,
        "gsisId": None,
        "atlasId": atlas_id if is_atlas else None,
        "atlasRank": atlas_rank if is_atlas else None,
        "evidence": evidence or [base_list.SOURCE_ESPN_POOL],
    }


def _base_doc(rows: list[dict[str, Any]]) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "schema": base_list.BASE_LIST_SCHEMA,
        "generatedAt": NOW,
        "season": 2026,
        "week": 15,
        "weekLabel": "W15",
        "scope": "verified_identity",
        "counts": dict(base_list._recount_rows(rows)),
        "sources": [
            {
                "id": "snapshot:alpha",
                "type": base_list.SOURCE_ROSTER,
                "label": "Alpha W15 名册快照",
                "appliesTo": ["alpha"],
                "appliesToLabel": "Alpha",
                "season": 2026,
                "weeks": [],
                "week": 15,
                "coverage": "W15",
                "observedAt": ROSTER_TIME,
                "timeNote": None,
                "note": "test",
            }
        ],
        "exclusions": {},
        "rows": rows,
    }
    doc["dataVersion"] = base_list.compute_data_version(doc)
    return doc


def _pool_row(
    espn: str,
    rank: int | None,
    *,
    entity: str = "player",
    position: str = "WR",
    team: str = "KC",
    name: str | None = None,
) -> dict[str, Any]:
    return {
        "sourcePlayerId": espn,
        "espnId": espn,
        "entityType": entity,
        "name": name or f"Player {espn}",
        "position": position,
        "eligiblePositions": [position],
        "teamAtRead": team,
        "displayRank": rank,
        "rankStatus": "ranked" if rank is not None else "unranked",
        "season": 2026,
    }


def _pool_doc(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "schema": "wb04b3-pool-1",
        "generatedAt": POOL_TIME,
        "season": 2026,
        "source": {"fetchedAt": POOL_TIME},
        "rows": rows,
    }


def _hits() -> dict[str, Any]:
    return {
        "season": 2026,
        "atlas": {"ids": ["101"], "observedAt": ATLAS_TIME},
        "rosters": [
            {
                "id": "roster:alpha:2026:W15",
                "slug": "alpha",
                "season": 2026,
                "week": 15,
                "observedAt": ROSTER_TIME,
                "label": "Alpha W15",
                "ids": ["101", "102"],
            }
        ],
        "drafts": [
            {
                "id": "draft:alpha:2026",
                "slug": "alpha",
                "season": 2026,
                "observedAt": DRAFT_TIME,
                "label": "Alpha 选秀",
                "ids": ["105"],
            }
        ],
        "adminObservedAt": NOW,
    }


def _sample_docs() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    rows = [
        _row(
            "espn:101",
            "101",
            status="atlas",
            name="Alpha QB",
            position="QB",
            evidence=[base_list.SOURCE_ATLAS, base_list.SOURCE_ROSTER, base_list.SOURCE_ESPN_POOL],
            atlas_id="00-1",
            atlas_rank=1,
        ),
        _row(
            "espn:102",
            "102",
            name="Beta WR",
            evidence=[base_list.SOURCE_ROSTER, base_list.SOURCE_ESPN_POOL],
        ),
        _row("espn:103", "103", name="Gamma RB", position="RB"),
        _row("espn:104", "104", name="Same Name"),
        _row("espn:105", "105", name="Drafted Rookie"),
        _row("espn:106", "106", name="Same Name"),
        _row("DST:NE", "-16001", entity="team_entity", team="NE"),
    ]
    pool = _pool_doc(
        [
            _pool_row("101", 3, position="QB"),
            _pool_row("102", None),
            _pool_row("103", 600, position="RB"),
            _pool_row("104", 5, name="Same Name"),
            _pool_row("105", None, name="Drafted Rookie"),
            _pool_row("106", 700, name="Same Name"),
            _pool_row(
                "-16001", None, entity="team_entity", position="DST", team="NE", name="NE D/ST"
            ),
        ]
    )
    return _base_doc(rows), pool, _hits()


class ComputeCoreRosterTests(unittest.TestCase):
    def test_protection_top_n_dedupe_and_determinism(self) -> None:
        base, pool, hits = _sample_docs()
        doc = core_roster.compute_core_roster(
            base, pool, hits, policy={"plan": "B", "topRankedLimit": 2}, generated_at=NOW
        )
        self.assertEqual(core_roster.validate_core_roster(doc), [])
        by_key = {m["playerKey"]: m for m in doc["members"]}
        self.assertEqual(
            sorted(by_key),
            ["DST:NE", "espn:101", "espn:102", "espn:104", "espn:105"],
        )
        # 未保护且不在前 500：仅因排名被排除（103=600、106=700）；同名不合并
        self.assertNotIn("espn:103", by_key)
        self.assertNotIn("espn:106", by_key)
        self.assertEqual(
            by_key["espn:101"]["reasons"], ["atlas", "legacy_base_list", "roster", "rank"]
        )
        self.assertEqual(by_key["espn:102"]["reasons"], ["legacy_base_list", "roster"])
        self.assertEqual(by_key["espn:104"]["reasons"], ["rank"])
        self.assertEqual(by_key["espn:105"]["reasons"], ["draft"])
        self.assertEqual(by_key["DST:NE"]["reasons"], ["dst"])
        # 位置与计数
        self.assertEqual(doc["counts"]["members"], len(doc["members"]))
        self.assertEqual(doc["counts"]["ranked"], 2)
        self.assertEqual(doc["counts"]["unranked"], 3)
        # 排序：有排名按展示排名升序，其次未排名按姓名；输出稳定可复现
        self.assertEqual([m["espnId"] for m in doc["members"]][:2], ["101", "104"])
        again = core_roster.compute_core_roster(
            base, pool, hits, policy={"plan": "B", "topRankedLimit": 2}, generated_at=NOW
        )
        self.assertEqual(again["members"], doc["members"])
        self.assertEqual(again["dataVersion"], doc["dataVersion"])

    def test_sticky_previous_keeps_member_when_rank_drops(self) -> None:
        base, pool, hits = _sample_docs()
        first = core_roster.compute_core_roster(
            base, pool, hits, policy={"plan": "B", "topRankedLimit": 2}, generated_at=NOW
        )
        dropped = next(m for m in first["members"] if m["playerKey"] == "espn:104")
        previous: dict[str, Any] = {
            **first,
            "members": [dict(dropped, reasons=["rank"], firstHitAt=POOL_TIME)],
        }
        previous["counts"] = core_roster._count_members(previous["members"])
        previous["dataVersion"] = core_roster.compute_core_version(previous)
        # 新排名把 104 移出前 500
        pool2 = _pool_doc([*pool["rows"][:3], _pool_row("104", 900), *pool["rows"][4:]])
        second = core_roster.compute_core_roster(
            base,
            pool2,
            hits,
            policy={"plan": "B", "topRankedLimit": 2},
            previous=previous,
            generated_at=NOW,
        )
        by_key = {m["playerKey"]: m for m in second["members"]}
        self.assertIn("espn:104", by_key)
        self.assertEqual(by_key["espn:104"]["firstHitAt"], POOL_TIME)
        self.assertEqual(second["stats"]["previousMissing"], [])

    def test_previous_member_missing_from_pool_is_reported(self) -> None:
        base, pool, hits = _sample_docs()
        ghost = {
            "playerKey": "espn:999",
            "espnId": "999",
            "entityType": "player",
            "status": "base_only",
            "name": "Ghost",
            "position": "WR",
            "team": "FA",
            "atlasRank": None,
            "displayRank": None,
            "ranked": False,
            "reasons": ["roster"],
            "sources": ["league_roster:roster:alpha:2026:W15"],
            "evidenceKeys": ["roster:alpha:2026:W15:999"],
            "season": 2026,
            "firstHitAt": ROSTER_TIME,
            "lastHitAt": ROSTER_TIME,
            "origin": "rule",
        }
        previous = {
            "schema": core_roster.CORE_SCHEMA,
            "season": 2026,
            "plan": "B",
            "counts": core_roster._count_members([ghost]),
            "stats": {},
            "members": [ghost],
        }
        previous["dataVersion"] = core_roster.compute_core_version(previous)
        doc = core_roster.compute_core_roster(
            base, pool, hits, policy={"plan": "B"}, previous=previous, generated_at=NOW
        )
        self.assertIn("espn:999", doc["stats"]["previousMissing"])
        problems = core_roster.guard_core_roster(
            doc, previous, policy={"plan": "B", "minMembers": 0}
        )
        self.assertTrue(any(item.startswith("core_previous_member_missing") for item in problems))

    def test_filter_base_list_keeps_whitelist_and_validates(self) -> None:
        base, pool, hits = _sample_docs()
        doc = core_roster.compute_core_roster(
            base, pool, hits, policy={"plan": "B", "topRankedLimit": 2}, generated_at=NOW
        )
        filtered = core_roster.filter_base_list(base, doc, generated_at=NOW)
        self.assertEqual(
            publish.validate_candidate_document(filtered, expected_season=2026, expected_week=15),
            [],
        )
        keys = {row["playerKey"] for row in filtered["rows"]}
        self.assertEqual(keys, {m["playerKey"] for m in doc["members"]})
        self.assertTrue(all(set(row) == set(base_list.ROW_WHITELIST) for row in filtered["rows"]))
        self.assertEqual(filtered["counts"]["all"], len(filtered["rows"]))
        self.assertTrue(any(s["id"] == "core_roster" for s in filtered["sources"]))
        self.assertEqual(filtered["exclusions"]["coreRoster"]["excludedRows"], 2)
        self.assertEqual(filtered["exclusions"]["coreRoster"]["sourceRows"], 7)
        self.assertNotEqual(filtered["dataVersion"], base["dataVersion"])

    def test_guard_empty_protected_missing_drop_and_conflict(self) -> None:
        base, pool, hits = _sample_docs()
        doc = core_roster.compute_core_roster(
            base, pool, hits, policy={"plan": "B", "topRankedLimit": 2}, generated_at=NOW
        )
        # 保护对象不在池中
        hits2 = {**hits, "atlas": {"ids": ["101", "888"], "observedAt": ATLAS_TIME}}
        doc2 = core_roster.compute_core_roster(
            base, pool, hits2, policy={"plan": "B", "topRankedLimit": 2}, generated_at=NOW
        )
        problems = core_roster.guard_core_roster(
            doc2, None, policy={"plan": "B", "topRankedLimit": 2}
        )
        self.assertIn("core_protected_missing:1", problems)
        # 空名单
        empty = {**doc, "members": [], "counts": core_roster._count_members([])}
        empty["dataVersion"] = core_roster.compute_core_version(empty)
        empty_problems = core_roster.guard_core_roster(empty, None, policy={"plan": "B"})
        self.assertIn("core_roster_empty", empty_problems)
        self.assertTrue(any(item.startswith("core_below_min_members") for item in empty_problems))
        # 人数骤降
        previous = {
            "schema": core_roster.CORE_SCHEMA,
            "season": 2026,
            "plan": "B",
            "members": [{"playerKey": f"espn:{i}"} for i in range(20)],
        }
        drop_problems = core_roster.guard_core_roster(
            doc, previous, policy={"plan": "B", "minMembers": 0, "maxDropRatio": 0.2}
        )
        self.assertTrue(any(item.startswith("core_mass_drop") for item in drop_problems))
        # 身份冲突：同一 ESPN ID 出现两行
        conflict = json.loads(json.dumps(doc))
        dup = dict(conflict["members"][0])
        dup["playerKey"] = "espn:101-dup"
        conflict["members"].append(dup)
        conflict["counts"] = core_roster._count_members(conflict["members"])
        conflict["dataVersion"] = core_roster.compute_core_version(conflict)
        conflict_problems = core_roster.guard_core_roster(
            conflict, None, policy={"plan": "B", "minMembers": 0}
        )
        self.assertIn("core_identity_conflict", conflict_problems)

    def test_plan_a_and_plan_c_sizes(self) -> None:
        base, pool, hits = _sample_docs()
        doc_a = core_roster.compute_core_roster(
            base, pool, hits, policy={"plan": "A"}, generated_at=NOW
        )
        self.assertEqual(doc_a["policy"]["topRankedLimit"], 400)
        doc_b = core_roster.compute_core_roster(
            base, pool, hits, policy={"plan": "B"}, generated_at=NOW
        )
        self.assertEqual(doc_b["policy"]["topRankedLimit"], 500)
        # 自定前 2 名：104 仍在，103（600）/106（700）因排名不在前 2 被排除
        doc_a2 = core_roster.compute_core_roster(
            base, pool, hits, policy={"plan": "A", "topRankedLimit": 2}, generated_at=NOW
        )
        by_key = {m["playerKey"]: m for m in doc_a2["members"]}
        self.assertIn("espn:104", by_key)
        self.assertNotIn("espn:103", by_key)
        perf = [{"espnId": "103", "rule": "perf:sim"}]
        doc_c = core_roster.compute_core_roster(
            base,
            pool,
            hits,
            policy={"plan": "C", "topRankedLimit": 2},
            plan="C",
            performance_candidates=perf,
            generated_at=NOW,
        )
        by_key_c = {m["playerKey"]: m for m in doc_c["members"]}
        self.assertIn("espn:103", by_key_c)
        self.assertEqual(by_key_c["espn:103"]["reasons"], ["performance"])
        self.assertTrue(doc_c["policy"]["simulationOnly"])


class AdmitEventsTests(unittest.TestCase):
    def _docs(self) -> tuple[dict[str, Any], dict[str, Any]]:
        base, pool, hits = _sample_docs()
        doc = core_roster.compute_core_roster(
            base, pool, hits, policy={"plan": "B"}, generated_at=NOW
        )
        pool["rows"].append(_pool_row("201", None, name="New Signee", team="KC"))
        return doc, pool

    def test_dynamic_admit_idempotent_transfer_and_pending(self) -> None:
        doc, pool = self._docs()
        events = [
            {
                "eventId": "e1",
                "type": "roster_added",
                "espnId": "201",
                "name": "New Signee",
                "league": "alpha",
                "team": "KC",
                "occurredAt": "2026-12-27T01:00:00Z",
            },
            {
                "eventId": "e5",
                "type": "roster_added",
                "name": "No Id Player",
                "league": "alpha",
            },
            {"eventId": "e6", "type": "waiver_signed", "espnId": "999", "league": "alpha"},
            {"eventId": "e7", "type": "mystery", "espnId": "201", "league": "alpha"},
        ]
        updated, report = core_roster.admit_events(
            doc, events, now="2026-12-27T02:00:00Z", pool_doc=pool
        )
        self.assertEqual(core_roster.validate_core_roster(updated), [])
        self.assertEqual(len(report["added"]), 1)
        self.assertEqual(len(report["pendingReview"]), 3)
        reasons = {p["reason"] for p in report["pendingReview"]}
        self.assertEqual(
            reasons, {"missing_player_id", "player_not_in_pool", "unsupported_event_type:mystery"}
        )
        by_key = {m["playerKey"]: m for m in updated["members"]}
        member = by_key["espn:201"]
        self.assertEqual(member["origin"], "dynamic")
        self.assertEqual(member["reasons"], ["roster", "dynamic"])
        self.assertEqual(member["firstHitAt"], "2026-12-27T01:00:00Z")
        self.assertEqual(member["evidenceKeys"], ["dynamic:e1"])
        self.assertEqual(len(updated["pendingReview"]), 3)

        # 重复同一事件：幂等，不重复建人
        again, report2 = core_roster.admit_events(
            updated,
            [events[0]],
            now="2026-12-27T03:00:00Z",
            pool_doc=pool,
        )
        self.assertEqual(report2["duplicates"][0]["eventId"], "e1")
        self.assertEqual(len(again["members"]), len(updated["members"]))
        self.assertEqual(again["dataVersion"], updated["dataVersion"])

        # 再次签约 / 转队事件：同一身份，不新增成员、不换键
        follow, report3 = core_roster.admit_events(
            updated,
            [
                {
                    "eventId": "e2",
                    "type": "waiver_signed",
                    "espnId": "201",
                    "team": "BUF",
                    "occurredAt": "2026-12-28T01:00:00Z",
                },
                {"eventId": "e3", "type": "trade", "espnId": "201", "team": "SF"},
            ],
            now="2026-12-28T02:00:00Z",
            pool_doc=pool,
        )
        self.assertEqual(len(report3["added"]), 0)
        self.assertEqual(len(report3["alreadyPresent"]), 2)
        self.assertEqual(len(follow["members"]), len(updated["members"]))
        member2 = {m["playerKey"]: m for m in follow["members"]}["espn:201"]
        self.assertEqual(member2["firstHitAt"], "2026-12-27T01:00:00Z")
        # 无 occurredAt 的事件按处理时间 now 记录，最近命中时间不早于实际事件时间
        self.assertEqual(member2["lastHitAt"], "2026-12-28T02:00:00Z")
        self.assertIn("dynamic:e2", member2["evidenceKeys"])
        self.assertEqual([m["playerKey"] for m in follow["members"]].count("espn:201"), 1)

    def test_unranked_first_signing_resync_transfer_and_cross_season_archive(self) -> None:
        doc, pool = self._docs()
        pool["rows"].append(_pool_row("202", None, name="Next Season Signee", team="BUF"))
        # 1) 未排名球员首次签约：可进入核心名单，但不伪造排名
        first, r1 = core_roster.admit_events(
            doc,
            [
                {
                    "eventId": "s1",
                    "type": "waiver_signed",
                    "espnId": "201",
                    "team": "KC",
                    "occurredAt": "2026-12-27T05:00:00Z",
                }
            ],
            now="2026-12-27T06:00:00Z",
            pool_doc=pool,
        )
        self.assertEqual(core_roster.validate_core_roster(first), [])
        self.assertEqual(len(r1["added"]), 1)
        member = {m["playerKey"]: m for m in first["members"]}["espn:201"]
        self.assertFalse(member["ranked"])
        self.assertIsNone(member["displayRank"])
        self.assertEqual(member["reasons"], ["roster", "dynamic"])
        self.assertEqual(member["origin"], "dynamic")
        # 2) 再同步：同一事件幂等、新的入阵容事件只补充证据，不重复建人
        again, r2 = core_roster.admit_events(
            first,
            [
                {
                    "eventId": "s1",
                    "type": "waiver_signed",
                    "espnId": "201",
                    "team": "KC",
                    "occurredAt": "2026-12-27T05:00:00Z",
                },
                {
                    "eventId": "s2",
                    "type": "roster_added",
                    "espnId": "201",
                    "team": "KC",
                    "occurredAt": "2026-12-27T12:00:00Z",
                },
            ],
            now="2026-12-27T13:00:00Z",
            pool_doc=pool,
        )
        self.assertEqual([d["eventId"] for d in r2["duplicates"]], ["s1"])
        self.assertEqual(len(r2["alreadyPresent"]), 1)
        self.assertEqual(len(again["members"]), len(first["members"]))
        # 3) 转队：同一身份键，不换键不新增
        traded, r3 = core_roster.admit_events(
            again,
            [
                {
                    "eventId": "s3",
                    "type": "trade",
                    "espnId": "201",
                    "team": "BUF",
                    "occurredAt": "2026-12-28T00:00:00Z",
                }
            ],
            now="2026-12-28T01:00:00Z",
            pool_doc=pool,
        )
        self.assertEqual(len(r3["added"]), 0)
        self.assertEqual(len(r3["alreadyPresent"]), 1)
        keys = [m["playerKey"] for m in traded["members"]]
        self.assertEqual(keys.count("espn:201"), 1)
        member3 = {m["playerKey"]: m for m in traded["members"]}["espn:201"]
        self.assertEqual(member3["firstHitAt"], "2026-12-27T05:00:00Z")
        self.assertIn("dynamic:s3", member3["evidenceKeys"])
        self.assertEqual(member3["reasons"], ["roster", "dynamic"])
        # 4) 跨季归档：归档副本不可变；新赛季事件推进到 2027 且保留历史成员
        archived_text = json.dumps(traded, ensure_ascii=False, sort_keys=True)
        next_season, r4 = core_roster.admit_events(
            traded,
            [
                {
                    "eventId": "s4",
                    "type": "free_agent_signed",
                    "espnId": "202",
                    "team": "BUF",
                    "occurredAt": "2027-03-10T00:00:00Z",
                }
            ],
            season=2027,
            now="2027-03-10T01:00:00Z",
            pool_doc=pool,
        )
        self.assertEqual(core_roster.validate_core_roster(next_season), [])
        self.assertEqual(next_season["season"], 2027)
        self.assertEqual(len(r4["added"]), 1)
        self.assertEqual(len(next_season["members"]), len(traded["members"]) + 1)
        self.assertIn("espn:201", {m["playerKey"] for m in next_season["members"]})
        self.assertEqual(json.dumps(traded, ensure_ascii=False, sort_keys=True), archived_text)

    def test_existing_member_event_marks_present_without_removal(self) -> None:
        doc, pool = self._docs()
        before = len(doc["members"])
        updated, report = core_roster.admit_events(
            doc,
            [{"eventId": "e9", "type": "admin_keep", "espnId": "104"}],
            now=NOW,
            pool_doc=pool,
        )
        self.assertEqual(len(updated["members"]), before)
        self.assertEqual(report["alreadyPresent"][0]["espnId"], "104")
        member = {m["playerKey"]: m for m in updated["members"]}["espn:104"]
        self.assertIn("admin_keep", member["reasons"])
        self.assertIn("dynamic", member["reasons"])
        self.assertEqual(member["origin"], "dynamic")


class CoreBuildAndPublishTests(unittest.TestCase):
    ENV_KEYS = ("JFFL_CORE_RECAP_DIR", "JFFL_BASE_LIST_DIR", "JFFL_APP_ENV")

    def setUp(self) -> None:
        self._env = {key: os.environ.get(key) for key in self.ENV_KEYS}
        for key in self.ENV_KEYS:
            os.environ.pop(key, None)
        self._tmp = tempfile.TemporaryDirectory(prefix="wb04b31_core_")
        self.base = Path(self._tmp.name).resolve()
        self.ws = fx.build_workspace(self.base)
        self.repo = self.ws["repo"]
        self.runtime = self.ws["runtime"]
        self.parquet = self.ws["parquet"]
        self.pool_doc = self._pool_doc()
        self.pool_path = self.base / "pool.json"
        self.pool_path.write_text(json.dumps(self.pool_doc, ensure_ascii=False), encoding="utf-8")
        self.recap_dir = self.base / "draft_data"
        self.recap_dir.mkdir()
        recap = {
            "schema": "wb04b3-recap-1",
            "generatedAt": "2026-12-25T00:00:00Z",
            "season": 2026,
            "leagues": {
                "alpha": {
                    "leagueId": "101",
                    "name": "Alpha Synthetic League",
                    "season": 2026,
                    "events": [
                        {
                            "sourceEventId": "p1",
                            "espnPlayerId": "3001",
                            "playerName": "Synthetic Pool WR",
                        }
                    ],
                }
            },
        }
        (self.recap_dir / "draft-recap-2026.json").write_text(
            json.dumps(recap, ensure_ascii=False), encoding="utf-8"
        )

    def tearDown(self) -> None:
        for key, value in self._env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmp.cleanup()

    def _pool_doc(self) -> dict[str, Any]:
        return {
            "schema": "wb04b3-pool-1",
            "generatedAt": "2026-12-27T00:00:00Z",
            "season": 2026,
            "source": {"fetchedAt": "2026-12-27T00:00:00Z"},
            "counts": {
                "rawRows": 6,
                "excludedRows": 0,
                "uniqueEntities": 6,
                "ranked": 1,
                "unranked": 5,
            },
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
                },
                {
                    "sourcePlayerId": "4001",
                    "name": "Synthetic Unprotected QB",
                    "position": "QB",
                    "eligiblePositions": ["QB"],
                    "teamAtRead": "MIA",
                    "proTeamId": 15,
                    "entityType": "player",
                    "rankStatus": "unranked",
                    "displayRank": None,
                    "season": 2026,
                },
                {
                    "sourcePlayerId": "-16001",
                    "name": "Synthetic Pool D/ST",
                    "position": "DST",
                    "eligiblePositions": ["DST"],
                    "teamAtRead": "NE",
                    "proTeamId": 17,
                    "entityType": "team_entity",
                    "rankStatus": "unranked",
                    "displayRank": None,
                    "season": 2026,
                },
            ],
        }

    def _publish(self, **kwargs: Any) -> dict[str, Any]:
        options: dict[str, Any] = {
            "runtime_dir": self.runtime,
            "parquet": self.parquet,
            "now": publish._parse_iso_utc("2026-12-27T00:00:00Z"),
        }
        options.update(kwargs)
        return publish.publish_base_list(self.repo, **options)

    def test_build_into_temp_dir_and_dry_run(self) -> None:
        out_dir = self.base / "core_out"
        dry = core_build.build_core_documents(
            self.repo,
            out_dir=out_dir,
            plan="B",
            pool_path=self.pool_path,
            parquet=self.parquet,
            recap_dir=self.recap_dir,
            now=NOW,
            policy_override={"minMembers": 0},
            dry_run=True,
        )
        self.assertTrue(dry["ok"], dry["problems"])
        self.assertFalse(out_dir.exists())
        self.assertEqual(dry["sourceBaseRows"], 7)
        self.assertGreaterEqual(dry["publishedRows"], 4)

        summary = core_build.build_core_documents(
            self.repo,
            out_dir=out_dir,
            plan="B",
            pool_path=self.pool_path,
            parquet=self.parquet,
            recap_dir=self.recap_dir,
            now=NOW,
            policy_override={"minMembers": 0},
        )
        self.assertTrue(summary["ok"], summary["problems"])
        core_doc = json.loads((out_dir / core_roster.CORE_FILENAME).read_text(encoding="utf-8"))
        base_doc = json.loads((out_dir / publish.BASE_LIST_FILENAME).read_text(encoding="utf-8"))
        self.assertEqual(core_roster.validate_core_roster(core_doc), [])
        self.assertEqual(
            publish.validate_candidate_document(base_doc, expected_season=2026, expected_week=15),
            [],
        )
        by_key = {m["playerKey"]: m for m in core_doc["members"]}
        # 图鉴 1001/1002、名册 2001、DST -16004、全部 DST -16001、复盘选中 3001 保留；
        # 4001 未保护且未排名 → 排除
        self.assertNotIn("espn:4001", by_key)
        self.assertIn("DST:NE", by_key)
        self.assertIn("espn:3001", by_key)
        draft_member = by_key["espn:3001"]
        self.assertIn("draft", draft_member["reasons"])
        self.assertIn("rank", draft_member["reasons"])
        # 明显低于最小成员阈值时拒绝写入
        strict = core_build.build_core_documents(
            self.repo,
            out_dir=self.base / "core_reject",
            plan="B",
            pool_path=self.pool_path,
            parquet=self.parquet,
            recap_dir=self.recap_dir,
            now=NOW,
            dry_run=True,
        )
        self.assertFalse(strict["ok"])
        self.assertTrue(any(p.startswith("core_below_min_members") for p in strict["problems"]))

    def test_publish_default_off_and_core_on(self) -> None:
        plain = self._publish(players_pool=self.pool_doc)
        self.assertEqual(plain["status"], "published")
        plain_doc = json.loads(
            (self.runtime / publish.BASE_LIST_FILENAME).read_text(encoding="utf-8")
        )
        self.assertEqual(len(plain_doc["rows"]), 7)
        self.assertFalse((self.runtime / core_roster.CORE_FILENAME).exists())

        out = self.base / "core_runtime"
        out.mkdir()
        os.environ["JFFL_CORE_RECAP_DIR"] = str(self.recap_dir)
        result = publish.publish_base_list(
            self.repo,
            runtime_dir=out,
            parquet=self.parquet,
            players_pool=self.pool_doc,
            core_policy={"minMembers": 0, "plan": "B"},
            now=publish._parse_iso_utc("2026-12-27T00:00:00Z"),
        )
        self.assertEqual(result["status"], "published", result)
        self.assertIn("coreRoster", result)
        served = json.loads((out / publish.BASE_LIST_FILENAME).read_text(encoding="utf-8"))
        keys = {row["playerKey"] for row in served["rows"]}
        self.assertIn("espn:3001", keys)
        self.assertNotIn("espn:4001", keys)
        core_doc = json.loads((out / core_roster.CORE_FILENAME).read_text(encoding="utf-8"))
        self.assertEqual(core_roster.validate_core_roster(core_doc), [])

    def test_core_requires_pool_and_keeps_previous(self) -> None:
        self.assertEqual(self._publish(players_pool=self.pool_doc)["status"], "published")
        before = (self.runtime / publish.BASE_LIST_FILENAME).read_bytes()
        kept = self._publish(core_policy=True)
        self.assertEqual(kept["status"], "kept_previous")
        self.assertEqual(kept["reason"], "core_pool_required")
        self.assertEqual((self.runtime / publish.BASE_LIST_FILENAME).read_bytes(), before)

    def test_publish_with_core_then_dynamic_event_republish(self) -> None:
        out = self.base / "runtime_dyn"
        out.mkdir()
        os.environ["JFFL_CORE_RECAP_DIR"] = str(self.recap_dir)
        now = publish._parse_iso_utc("2026-12-27T00:00:00Z")
        first = self._publish(
            runtime_dir=out,
            players_pool=self.pool_doc,
            core_policy={"minMembers": 0, "plan": "B"},
            now=now,
        )
        self.assertEqual(first["status"], "published", first)
        before_doc = json.loads((out / publish.BASE_LIST_FILENAME).read_text(encoding="utf-8"))
        self.assertNotIn("espn:4001", {row["playerKey"] for row in before_doc["rows"]})

        events_doc = {
            "season": 2026,
            "events": [
                {
                    "eventId": "dyn-1",
                    "type": "waiver_signed",
                    "espnId": "4001",
                    "league": "alpha",
                    "team": "MIA",
                    "occurredAt": "2026-12-27T06:00:00Z",
                }
            ],
        }
        _updated, report = core_build.apply_events_document(
            out / core_roster.CORE_FILENAME,
            events_doc,
            out_path=out / core_roster.CORE_FILENAME,
            pool_path=self.pool_path,
            now="2026-12-27T06:00:00Z",
        )
        self.assertEqual(len(report["added"]), 1)
        second = self._publish(
            runtime_dir=out,
            players_pool=self.pool_doc,
            core_policy={"minMembers": 0, "plan": "B"},
            now=now,
        )
        self.assertEqual(second["status"], "published", second)
        after_doc = json.loads((out / publish.BASE_LIST_FILENAME).read_text(encoding="utf-8"))
        keys = {row["playerKey"] for row in after_doc["rows"]}
        self.assertIn("espn:4001", keys)
        self.assertEqual(len(keys), 7)
        self.assertNotEqual(after_doc["dataVersion"], before_doc["dataVersion"])
        after_core = json.loads((out / core_roster.CORE_FILENAME).read_text(encoding="utf-8"))
        dynamic = {m["playerKey"]: m for m in after_core["members"]}["espn:4001"]
        self.assertEqual(dynamic["origin"], "dynamic")
        self.assertIn("dynamic:dyn-1", dynamic["evidenceKeys"])

    def _pool_with_rank_only(self) -> dict[str, Any]:
        doc = json.loads(json.dumps(self.pool_doc))
        doc["rows"].append(
            {
                "sourcePlayerId": "5001",
                "name": "Synthetic Rank Only WR",
                "position": "WR",
                "eligiblePositions": ["WR"],
                "teamAtRead": "BUF",
                "proTeamId": 2,
                "entityType": "player",
                "rankStatus": "ranked",
                "displayRank": 3,
                "published": False,
                "usage": "offline_only",
                "season": 2026,
            }
        )
        return doc

    def test_publish_gate_blocks_unauthorized_rank_only_members(self) -> None:
        pool_path = self.base / "pool_rank_only.json"
        pool_path.write_text(
            json.dumps(self._pool_with_rank_only(), ensure_ascii=False), encoding="utf-8"
        )
        common: dict[str, Any] = {
            "plan": "B",
            "pool_path": pool_path,
            "parquet": self.parquet,
            "recap_dir": self.recap_dir,
            "now": NOW,
            "policy_override": {"minMembers": 0},
            "dry_run": True,
        }
        offline = core_build.build_core_documents(self.repo, **common)
        self.assertTrue(offline["ok"], offline["problems"])
        self.assertGreaterEqual(offline["counts"]["rankOnly"], 1)
        self.assertEqual(offline["policy"]["rankSource"]["mode"], "offline_simulation")
        self.assertFalse(offline["policy"]["rankSource"]["publishable"])

        strict = core_build.build_core_documents(self.repo, publish=True, **common)
        self.assertTrue(strict["ok"], strict["problems"])
        # 排名来源未发布/未授权 → 仅凭排名准入的成员不得进入正式发布名单
        self.assertEqual(strict["counts"]["rankOnly"], 0)
        self.assertEqual(strict["policy"]["rankSource"]["mode"], "published_only")
        self.assertFalse(strict["policy"]["rankSource"]["authorized"])
        self.assertFalse(strict["policy"]["rankSource"]["publishable"])


class RankSourceAuthorizationTests(unittest.TestCase):
    """排名来源发布授权（对齐 draft_history G2/G3）与正式发布门禁。"""

    def test_unpublished_pool_is_not_authorized(self) -> None:
        _base, pool, _hits = _sample_docs()
        auth = core_roster.rank_source_authorization(pool)
        self.assertFalse(auth["authorized"])
        self.assertEqual(auth["gates"]["G2"], "fail")
        self.assertTrue(any(item.startswith("published_false_rows") for item in auth["reasons"]))

    def test_offline_only_pool_fails_g3(self) -> None:
        pool = _pool_doc([_pool_row("101", 1)])
        pool["usage"] = "offline_only"
        pool["rows"][0]["usage"] = "offline_only"
        pool["rows"][0]["published"] = True
        auth = core_roster.rank_source_authorization(pool)
        self.assertEqual(auth["gates"]["G2"], "pass")
        self.assertEqual(auth["gates"]["G3"], "fail")
        self.assertFalse(auth["authorized"])

    def test_published_pool_is_authorized(self) -> None:
        pool = _pool_doc([_pool_row("101", 1)])
        pool["rows"][0]["published"] = True
        pool["rows"][0]["usage"] = "public"
        auth = core_roster.rank_source_authorization(pool)
        self.assertTrue(auth["authorized"])
        self.assertEqual(auth["gates"], {"G2": "pass", "G3": "pass"})

    def test_published_only_mode_drops_rank_only_members(self) -> None:
        base, pool, hits = _sample_docs()
        doc = core_roster.compute_core_roster(
            base,
            pool,
            hits,
            policy={"plan": "B", "topRankedLimit": 2},
            generated_at=NOW,
            rank_source_mode="published_only",
        )
        by_key = {m["playerKey"]: m for m in doc["members"]}
        # 104 仅有排名依据，来源未获授权 → 正式发布口径下不得准入
        self.assertNotIn("espn:104", by_key)
        self.assertIn("espn:101", by_key)
        self.assertFalse(doc["policy"]["rankSource"]["authorized"])
        self.assertFalse(doc["policy"]["rankSource"]["publishable"])
        self.assertEqual(doc["rankOnlyPoolMembers"], 0)
        # 文档内已无未授权的仅排名成员 → 文档本身可发布
        self.assertTrue(doc["publishable"])
        self.assertEqual(core_roster.publish_authorization_problems(doc), [])
        self.assertGreaterEqual(doc["stats"]["rankAdmission"]["blockedMembers"], 1)
        self.assertEqual(core_roster.validate_core_roster(doc), [])

    def test_offline_simulation_keeps_members_but_is_not_publishable(self) -> None:
        base, pool, hits = _sample_docs()
        doc = core_roster.compute_core_roster(
            base, pool, hits, policy={"plan": "B", "topRankedLimit": 2}, generated_at=NOW
        )
        by_key = {m["playerKey"]: m for m in doc["members"]}
        self.assertIn("espn:104", by_key)
        self.assertEqual(doc["policy"]["rankSource"]["mode"], "offline_simulation")
        self.assertFalse(doc["policy"]["rankSource"]["publishable"])
        problems = core_roster.guard_core_roster(
            doc, None, policy={"plan": "B", "minMembers": 0}, publish=True
        )
        self.assertIn("rank_source_mode_not_publish:offline_simulation", problems)
        self.assertIn("rank_only_members_unauthorized:1", problems)

    def test_previous_rank_only_member_is_not_carried_over_when_unauthorized(self) -> None:
        base, pool, hits = _sample_docs()
        first = core_roster.compute_core_roster(
            base, pool, hits, policy={"plan": "B", "topRankedLimit": 2}, generated_at=NOW
        )
        second = core_roster.compute_core_roster(
            base,
            pool,
            hits,
            policy={"plan": "B", "topRankedLimit": 2},
            previous=first,
            generated_at=NOW,
            rank_source_mode="published_only",
        )
        by_key = {m["playerKey"]: m for m in second["members"]}
        # 上一版仅凭排名准入的成员不得因粘性绕过发布授权
        self.assertNotIn("espn:104", by_key)
        self.assertEqual(core_roster.publish_authorization_problems(second), [])


class RosterSyncIncrementTests(unittest.TestCase):
    """第五项：复用现有 ESPN 阵容同步结果做增量准入（不联网、不写库、不新增定时任务）。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="wb04b31_rostersync_")
        self.base = Path(self._tmp.name).resolve()
        self.ws = fx.build_workspace(self.base)
        self.repo = self.ws["repo"]
        self.pool_doc = _pool_doc(
            [
                _pool_row("1001", 1, position="QB", name="Synthetic Alpha QB"),
                _pool_row("1002", 2, position="WR", name="Synthetic Beta WR"),
                _pool_row("2001", None, position="RB", name="Synthetic Base RB"),
                _pool_row(
                    "-16004",
                    None,
                    entity="team_entity",
                    position="DST",
                    team="CIN",
                    name="CIN D/ST",
                ),
            ]
        )
        base_doc = _base_doc(
            [
                _row(
                    "espn:1001",
                    "1001",
                    status="atlas",
                    name="Synthetic Alpha QB",
                    position="QB",
                    evidence=[base_list.SOURCE_ATLAS, base_list.SOURCE_ESPN_POOL],
                    atlas_id="00-1",
                    atlas_rank=1,
                )
            ]
        )
        hits = {
            "season": 2026,
            "atlas": {"ids": ["1001"], "observedAt": ATLAS_TIME},
            "rosters": [],
            "drafts": [],
        }
        self.core_doc = core_roster.compute_core_roster(
            base_doc,
            self.pool_doc,
            hits,
            policy={"plan": "B", "minMembers": 0},
            generated_at=NOW,
            rank_source_mode="published_only",
        )
        self.core_path = self.base / core_roster.CORE_FILENAME
        self.core_path.write_text(json.dumps(self.core_doc, ensure_ascii=False), encoding="utf-8")
        self.pool_path = self.base / "pool.json"
        self.pool_path.write_text(json.dumps(self.pool_doc, ensure_ascii=False), encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_sync_result_reused_as_incremental_events(self) -> None:
        events = core_build.collect_roster_sync_events(
            self.repo, season=2026, now="2026-12-27T02:00:00Z"
        )
        self.assertEqual(events["source"], "espn_roster_sync")
        self.assertEqual(events["skippedLeagues"], [])
        ids = {item["espnId"] for item in events["events"]}
        self.assertEqual(ids, {"1001", "1002", "2001", "-16004"})
        self.assertTrue(
            all(str(item["eventId"]).startswith("roster-sync:") for item in events["events"])
        )

    def test_apply_roster_sync_adds_new_ids_and_is_idempotent(self) -> None:
        _updated, report = core_build.apply_roster_sync_document(
            self.core_path,
            root=self.repo,
            out_path=self.core_path,
            pool_path=self.pool_path,
            now="2026-12-27T02:00:00Z",
        )
        self.assertEqual({item["espnId"] for item in report["added"]}, {"1002", "2001", "-16004"})
        self.assertEqual(report["pendingReview"], [])
        doc = json.loads(self.core_path.read_text(encoding="utf-8"))
        self.assertEqual(core_roster.validate_core_roster(doc), [])
        keys = {item["playerKey"] for item in doc["members"]}
        self.assertIn("espn:1002", keys)
        self.assertIn("DST:CIN", keys)
        # 写回时保留上一份可发布核心名单，供降级回退
        self.assertTrue((self.base / "core-roster.prev.json").is_file())

        _again, second = core_build.apply_roster_sync_document(
            self.core_path,
            root=self.repo,
            out_path=self.core_path,
            pool_path=self.pool_path,
            now="2026-12-27T03:00:00Z",
        )
        self.assertEqual(second["added"], [])
        self.assertEqual(second["pendingReview"], [])
        # 已在核心名单内的 ID 不再生成事件：重复同步不会重复建人
        self.assertEqual(second["processed"], 0)
        after = json.loads(self.core_path.read_text(encoding="utf-8"))
        self.assertEqual(len(after["members"]), len(doc["members"]))

    def test_unknown_player_goes_to_pending_review(self) -> None:
        # 池中不存在的 ID 不得凭空建人，必须进入待核查清单且事件不丢失
        events_doc = {
            "schema": "wb04b31-events-1",
            "season": 2026,
            "events": [
                {
                    "eventId": "roster-sync:alpha:2026:9999",
                    "type": "roster_added",
                    "espnId": "9999",
                    "name": "Unknown Player",
                    "league": "alpha",
                    "occurredAt": "2026-12-27T02:00:00Z",
                }
            ],
        }
        _updated, report = core_build.apply_events_document(
            self.core_path,
            events_doc,
            out_path=None,
            pool_path=self.pool_path,
            now="2026-12-27T02:00:00Z",
        )
        self.assertEqual(report["added"], [])
        self.assertEqual(len(report["pendingReview"]), 1)
        self.assertEqual(report["pendingReview"][0]["reason"], "player_not_in_pool")


if __name__ == "__main__":
    unittest.main()
