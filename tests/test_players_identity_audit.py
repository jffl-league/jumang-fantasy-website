"""WB-04B.3 未匹配 39 人身份审计单元测试（离线）。"""

from __future__ import annotations

import copy
import csv
import tempfile
import unittest
from pathlib import Path
from typing import Any

from src.players import identity, identity_audit


def _pool_doc() -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for item in identity_audit.FROZEN_UNMATCHED:
        is_dst = item["position"] == "DST"
        pro_team = 17 if item["espnId"] == "-16017" else 18 if item["espnId"] == "-16018" else 1
        rows.append(
            {
                "sourcePlayerId": item["espnId"],
                "espnId": item["espnId"],
                "name": item["name"],
                "position": "D/ST" if is_dst else item["position"],
                "proTeamId": pro_team,
                "teamAtRead": identity.team_code_from_pro_team_id(pro_team),
                "espnRawStandardRank": item["legacyRank"],
                "eligiblePositions": [item["position"]],
            }
        )
    return {"schema": "wb04b3-pool-1", "rows": rows}


def _new_row(item: dict[str, Any]) -> dict[str, Any]:
    is_dst = item["position"] == "DST"
    if is_dst:
        pro_team = 17 if item["espnId"] == "-16017" else 18
        team = identity.team_code_from_pro_team_id(pro_team)
        return {
            "playerKey": f"DST:{team}",
            "entityType": "team_entity",
            "status": "team_entity",
            "hasAtlas": False,
            "name": item["name"],
            "position": "D/ST",
            "espnId": item["espnId"],
        }
    return {
        "playerKey": f"espn:{item['espnId']}",
        "entityType": "player",
        "status": "base_only",
        "hasAtlas": False,
        "name": item["name"],
        "position": item["position"],
        "espnId": item["espnId"],
    }


def _new_base(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {"schema": "wb04a-base-list-1", "rows": rows}


def _old_base(rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"schema": "wb04a-base-list-1", "rows": rows or []}


def _candidate_rows() -> list[dict[str, Any]]:
    return [
        {
            "espnPlayerId": item["espnId"],
            "name": item["name"],
            "matchStatus": "unmatched",
        }
        for item in identity_audit.FROZEN_UNMATCHED
    ]


class IdentityAuditTests(unittest.TestCase):
    def test_frozen_queue_size_and_columns(self) -> None:
        self.assertEqual(len(identity_audit.FROZEN_UNMATCHED), 39)
        self.assertEqual(len({item["espnId"] for item in identity_audit.FROZEN_UNMATCHED}), 39)
        self.assertEqual(
            list(identity_audit.AUDIT_COLUMNS),
            [
                "原展示排名",
                "espnId",
                "姓名",
                "位置",
                "旧状态",
                "原因",
                "证据路径或记录键",
                "采取措施",
                "新状态",
                "内部ID",
                "图鉴状态",
                "待办",
                "实体类型",
                "基础名单可找到",
                "匹配GSIS",
                "原始ID类型",
            ],
        )

    def test_all_39_fixed_against_merged_base(self) -> None:
        rows = [_new_row(item) for item in identity_audit.FROZEN_UNMATCHED]
        result = identity_audit.build_audit(
            pool_doc=_pool_doc(),
            old_base_doc=_old_base(),
            new_base_doc=_new_base(rows),
            candidate_rows=_candidate_rows(),
        )
        summary = result["summary"]
        self.assertEqual(summary["total"], 39)
        self.assertEqual(summary["fixed"], 39)
        self.assertEqual(summary["conflict"], 0)
        self.assertEqual(summary["pending"], 0)
        self.assertTrue(summary["sumMatchesTotal"])
        self.assertEqual(summary["newWrongAssociations"], 0)
        self.assertEqual(summary["old400"]["matched"], 0)
        self.assertEqual(summary["new400"]["matched"], 39)
        self.assertEqual(summary["new400"]["rate"], 1.0)
        self.assertEqual(summary["fullPoolCoverage"]["uniqueEntities"], 39)
        self.assertEqual(summary["fullPoolCoverage"]["matchedInNewBaseList"], 39)
        audit_rows = result["rows"]
        self.assertEqual(len(audit_rows), 39)
        for row in audit_rows:
            self.assertEqual(row["新状态"], "已修复")
            self.assertTrue(row["内部ID"])
            self.assertEqual(row["图鉴状态"], "无图鉴")
            self.assertEqual(row["基础名单可找到"], "是")
            self.assertTrue(row["匹配GSIS"].startswith("否"))
            self.assertEqual(
                row["实体类型"], "D/ST 团队实体" if row["位置"] == "DST" else "个人球员"
            )
        dst_rows = [row for row in audit_rows if row["位置"] == "DST"]
        self.assertEqual(len(dst_rows), 2)
        self.assertEqual({row["内部ID"] for row in dst_rows}, {"DST:NE", "DST:NO"})
        for row in dst_rows:
            self.assertIn("32 队", row["原因"])
            self.assertIn("proTeamId=", row["证据路径或记录键"])

    def test_pending_when_new_base_missing(self) -> None:
        rows = [_new_row(item) for item in identity_audit.FROZEN_UNMATCHED]
        dropped = rows.pop(0)
        result = identity_audit.build_audit(
            pool_doc=_pool_doc(),
            old_base_doc=_old_base(),
            new_base_doc=_new_base(rows),
        )
        summary = result["summary"]
        self.assertEqual(summary["fixed"], 38)
        self.assertEqual(summary["pending"], 1)
        self.assertTrue(summary["sumMatchesTotal"])
        pending = next(row for row in result["rows"] if row["新状态"] == "仍待核实")
        self.assertEqual(pending["espnId"], dropped["espnId"])
        self.assertEqual(pending["内部ID"], "")
        self.assertTrue(pending["待办"])
        self.assertEqual(pending["图鉴状态"], "—")

    def test_conflict_on_name_mismatch(self) -> None:
        rows = [_new_row(item) for item in identity_audit.FROZEN_UNMATCHED]
        target_id = identity_audit.FROZEN_UNMATCHED[0]["espnId"]
        for row in rows:
            if row["espnId"] == target_id:
                row["name"] = "Totally Different Player"
        result = identity_audit.build_audit(
            pool_doc=_pool_doc(),
            old_base_doc=_old_base(),
            new_base_doc=_new_base(rows),
        )
        summary = result["summary"]
        self.assertEqual(summary["conflict"], 1)
        self.assertEqual(summary["fixed"], 38)
        self.assertTrue(summary["sumMatchesTotal"])
        conflict = next(row for row in result["rows"] if row["新状态"] == "冲突")
        self.assertIn("冲突", conflict["原因"])
        self.assertIn("姓名不一致", conflict["原因"])

    def test_conflict_on_dst_status_and_old_namesake(self) -> None:
        rows = [_new_row(item) for item in identity_audit.FROZEN_UNMATCHED]
        dst_id = "-16017"
        for row in rows:
            if row["espnId"] == dst_id:
                row["status"] = "base_only"
                row["entityType"] = "player"
        first = identity_audit.FROZEN_UNMATCHED[0]
        old_rows = [
            {
                "playerKey": "espn:999999",
                "name": first["name"],
                "position": first["position"],
                "espnId": "999999",
            }
        ]
        result = identity_audit.build_audit(
            pool_doc=_pool_doc(),
            old_base_doc=_old_base(old_rows),
            new_base_doc=_new_base(rows),
        )
        statuses = {row["espnId"]: row for row in result["rows"]}
        self.assertEqual(statuses[dst_id]["新状态"], "冲突")
        self.assertIn("期望 D/ST 团队实体", statuses[dst_id]["原因"])
        self.assertEqual(statuses[first["espnId"]]["新状态"], "冲突")
        self.assertIn("不同 ESPN ID", statuses[first["espnId"]]["原因"])
        self.assertEqual(result["summary"]["conflict"], 2)

    def test_candidate_wrong_association_and_old_match_status(self) -> None:
        rows = [_new_row(item) for item in identity_audit.FROZEN_UNMATCHED]
        candidates = copy.deepcopy(_candidate_rows())
        candidates[0]["matchStatus"] = "matched"
        candidates[1]["name"] = "Somebody Unrelated"
        result = identity_audit.build_audit(
            pool_doc=_pool_doc(),
            old_base_doc=_old_base(),
            new_base_doc=_new_base(rows),
            candidate_rows=candidates,
        )
        summary = result["summary"]
        self.assertEqual(summary["old400"]["matched"], 1)
        self.assertEqual(summary["newWrongAssociations"], 1)
        self.assertEqual(summary["newWrongSamples"][0]["espnId"], candidates[1]["espnPlayerId"])

    def test_pool_missing_item_gets_upstream_cause(self) -> None:
        pool_doc = _pool_doc()
        removed = pool_doc["rows"].pop(0)
        rows = [_new_row(item) for item in identity_audit.FROZEN_UNMATCHED]
        result = identity_audit.build_audit(
            pool_doc=pool_doc,
            old_base_doc=_old_base(),
            new_base_doc=_new_base(rows),
        )
        row = next(r for r in result["rows"] if r["espnId"] == removed["sourcePlayerId"])
        self.assertTrue(row["原因"].startswith("上游缺失"))
        self.assertEqual(row["证据路径或记录键"], "espn_pool:missing")
        self.assertEqual(result["summary"]["causeCounts"].get("上游缺失"), 1)

    def test_write_audit_csv(self) -> None:
        rows = [_new_row(item) for item in identity_audit.FROZEN_UNMATCHED]
        result = identity_audit.build_audit(
            pool_doc=_pool_doc(), old_base_doc=_old_base(), new_base_doc=_new_base(rows)
        )
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "audit.csv"
            identity_audit.write_audit_csv(out, result["rows"])
            with out.open("r", encoding="utf-8-sig", newline="") as fh:
                reader = csv.DictReader(fh)
                self.assertEqual(reader.fieldnames, list(identity_audit.AUDIT_COLUMNS))
                data = list(reader)
            self.assertEqual(len(data), 39)
            self.assertEqual(data[0]["新状态"], "已修复")


if __name__ == "__main__":
    unittest.main()
