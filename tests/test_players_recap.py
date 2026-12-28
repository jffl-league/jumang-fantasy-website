"""WB-04B.3 2026 选秀复盘离线测试（合成数据，不依赖真实经理信息）。"""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from src.players import recap


def _settings(*, name: str, date_ms: int, teams: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "settings": {"name": name, "draftSettings": {"date": date_ms, "type": "SNAKE"}},
        "teams": [
            {
                **team,
                "primaryOwner": {"id": 900, "displayName": "Owner Secret"},
                "owners": [{"id": 900}],
                "logo": "https://example.invalid/logo.png",
            }
            for team in teams
        ],
    }


def _pick(
    pick_id: int,
    player_id: int,
    team_id: int,
    overall: int,
    *,
    round_id: int = 1,
    round_pick: int = 1,
    bid: int = 0,
    keeper: bool = False,
) -> dict[str, Any]:
    return {
        "id": pick_id,
        "playerId": player_id,
        "teamId": team_id,
        "overallPickNumber": overall,
        "roundId": round_id,
        "roundPickNumber": round_pick,
        "bidAmount": bid,
        "keeper": keeper,
        "memberId": 12345,
        "nominatingTeamId": 7,
        "lineupSlotId": 20,
        "autoDraftTypeId": 0,
    }


def _pool(ids: list[int]) -> dict[str, Any]:
    rows = [
        {
            "sourcePlayerId": str(pid),
            "name": f"Player {pid}",
            "position": "RB" if idx % 2 == 0 else "WR",
            "eligiblePositions": ["RB", "WR"] if idx == 0 else ["RB" if idx % 2 == 0 else "WR"],
        }
        for idx, pid in enumerate(ids)
    ]
    return {"rows": rows}


TEAMS = [
    {"id": 1, "abbrev": "T1", "name": "Team One"},
    {"id": 2, "abbrev": "T2", "name": "Team Two"},
]


class SnakeRecapTests(unittest.TestCase):
    def setUp(self) -> None:
        self.spec = {
            "slug": "elite",
            "leagueId": recap.ELITE_LEAGUE_ID,
            "draftType": "SNAKE",
            "baseline": {
                "teamCount": 2,
                "rounds": 2,
                "pickCount": 4,
                "totalBid": None,
                "maxBid": None,
                "nonzeroBid": 0,
            },
        }
        self.detail = {
            "draftDetail": {
                "completeDate": 1787723872696,
                "drafted": True,
                "inProgress": False,
                "picks": [
                    _pick(101, 1, 1, 1, round_id=1, round_pick=1),
                    _pick(102, 2, 2, 2, round_id=1, round_pick=2),
                    _pick(103, 3, 2, 3, round_id=2, round_pick=1),
                    _pick(104, 4, 1, 4, round_id=2, round_pick=2, keeper=True),
                ],
            }
        }
        self.settings = _settings(name="测试精英盟", date_ms=1787716800000, teams=TEAMS)
        self.pool = _pool([1, 2, 3, 4])

    def _build(self, **overrides: Any) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "detail": self.detail,
            "settings": self.settings,
            "pool_by_espn": {row["sourcePlayerId"]: row for row in self.pool["rows"]},
            "season": 2026,
            "source": {"detailFile": "draftDetail_x.json"},
        }
        kwargs.update(overrides)
        spec = kwargs.pop("spec", self.spec)
        return recap.build_league_recap(spec, **kwargs)

    def test_snake_events_and_reconciliation(self) -> None:
        league = self._build()
        self.assertEqual(league["draftType"], "SNAKE")
        self.assertEqual(league["pickCount"], 4)
        self.assertEqual(league["teamCount"], 2)
        self.assertEqual(league["rounds"], 2)
        self.assertEqual(league["maxRound"], 2)
        self.assertTrue(league["reconciliation"]["reconciled"])
        self.assertEqual(league["reconciliation"]["diffs"], [])
        self.assertEqual(league["startAtUTC"], "2026-08-26T04:00:00.000Z")
        self.assertEqual(league["completeAtUTC"], "2026-08-26T05:57:52.696Z")
        self.assertIsNone(league["scheduledDateUTC"])
        self.assertIn("1787716800000", league["timeNote"])
        first = league["events"][0]
        self.assertEqual(first["overallPickNumber"], 1)
        self.assertEqual(first["roundId"], 1)
        self.assertEqual(first["roundPickNumber"], 1)
        self.assertEqual(first["teamAbbrev"], "T1")
        self.assertEqual(first["playerName"], "Player 1")
        self.assertEqual(first["position"], "RB")
        self.assertIsNone(first["bidAmount"])
        self.assertEqual(first["sourceOrder"], 1)
        self.assertFalse(first["isKeeper"])
        self.assertTrue(league["events"][3]["isKeeper"])
        self.assertEqual(league["overallRange"], [1, 4])
        self.assertEqual(league["unresolvedPlayers"], 0)
        self.assertEqual(league["unresolvedTeams"], 0)

    def test_teams_export_public_fields_only(self) -> None:
        league = self._build()
        self.assertEqual(set(league["teams"][0]), {"teamId", "abbrev", "name"})
        text = json.dumps(league, ensure_ascii=False)
        for banned in ("primaryOwner", "owners", "memberId", "nominatingTeamId", "Owner Secret"):
            self.assertNotIn(banned, text)

    def test_unresolved_player_and_bad_detail(self) -> None:
        detail = copy.deepcopy(self.detail)
        detail["draftDetail"]["picks"].append(_pick(105, 999, 1, 5, round_id=3))
        league = self._build(detail=detail)
        self.assertEqual(league["unresolvedPlayers"], 1)
        self.assertEqual(league["unresolvedTeams"], 0)
        self.assertFalse(league["reconciliation"]["reconciled"])
        bad_event = league["events"][-1]
        self.assertFalse(bad_event["poolMatched"])
        self.assertEqual(bad_event["playerName"], "ESPN 球员 999")
        with self.assertRaises(recap.RecapError):
            self._build(detail={"draftDetail": {}})
        with self.assertRaises(recap.RecapError):
            self._build(spec={**self.spec, "draftType": "OTHER"})

    def test_missing_team_marks_unresolved(self) -> None:
        detail = copy.deepcopy(self.detail)
        detail["draftDetail"]["picks"][0]["teamId"] = 404
        league = self._build(detail=detail)
        self.assertEqual(league["unresolvedTeams"], 1)
        self.assertEqual(league["events"][0]["teamName"], "队伍 404")
        self.assertFalse(league["reconciliation"]["reconciled"])

    def test_baseline_mismatch_reports_diff_without_repair(self) -> None:
        spec = copy.deepcopy(self.spec)
        spec["baseline"]["pickCount"] = 5
        league = self._build(spec=spec)
        self.assertFalse(league["reconciliation"]["reconciled"])
        diffs = league["reconciliation"]["diffs"]
        self.assertEqual([item["item"] for item in diffs], ["pickCount"])
        self.assertEqual(league["pickCount"], 4)


class AuctionRecapTests(unittest.TestCase):
    def setUp(self) -> None:
        self.spec = {
            "slug": "salarycap",
            "leagueId": recap.SALARYCAP_LEAGUE_ID,
            "draftType": "AUCTION",
            "baseline": {
                "teamCount": 2,
                "rounds": 2,
                "pickCount": 4,
                "totalBid": 77,
                "maxBid": 55,
                "nonzeroBid": 3,
            },
        }
        self.detail = {
            "draftDetail": {
                "completeDate": 1788102503969,
                "picks": [
                    _pick(201, 1, 1, 1, round_id=1, round_pick=1, bid=10),
                    _pick(202, 2, 2, 2, round_id=1, round_pick=2, bid=55),
                    _pick(203, 3, 1, 3, round_id=2, round_pick=1, bid=0),
                    _pick(204, 4, 2, 4, round_id=2, round_pick=2, bid=12),
                ],
            }
        }
        self.settings = _settings(name="测试工资帽盟", date_ms=1788091200000, teams=TEAMS)
        self.pool = _pool([1, 2, 3, 4])

    def _build(self) -> dict[str, Any]:
        return recap.build_league_recap(
            self.spec,
            detail=self.detail,
            settings=self.settings,
            pool_by_espn={row["sourcePlayerId"]: row for row in self.pool["rows"]},
            season=2026,
        )

    def test_auction_hides_snake_rounds_and_records_bids(self) -> None:
        league = self._build()
        self.assertEqual(league["draftType"], "AUCTION")
        self.assertEqual(league["pickCount"], 4)
        self.assertEqual(league["rounds"], 2)
        self.assertEqual(league["totalBid"], 77)
        self.assertEqual(league["maxBid"], 55)
        self.assertEqual(league["nonzeroBid"], 3)
        self.assertIsNone(league["startAtUTC"])
        self.assertEqual(league["scheduledDateUTC"], "2026-08-30T12:00:00.000Z")
        self.assertTrue(league["scheduledDateNote"])
        self.assertIn("仅取得结束时间", league["timeNote"])
        self.assertEqual(league["completeAtUTC"], "2026-08-30T15:08:23.969Z")
        for event in league["events"]:
            self.assertIsNone(event["roundId"])
            self.assertIsNone(event["roundPickNumber"])
            self.assertIsInstance(event["sourceOrder"], int)
            self.assertIsInstance(event["bidAmount"], int)
        self.assertEqual([event["bidAmount"] for event in league["events"]], [10, 55, 0, 12])
        self.assertEqual([event["sourceOrder"] for event in league["events"]], [1, 2, 3, 4])
        self.assertEqual(league["events"][1]["playerName"], "Player 2")
        self.assertTrue(league["reconciliation"]["reconciled"])

    def test_auction_bid_mismatch_detected(self) -> None:
        self.detail["draftDetail"]["picks"][1]["bidAmount"] = 50
        league = self._build()
        self.assertFalse(league["reconciliation"]["reconciled"])
        items = {item["item"] for item in league["reconciliation"]["diffs"]}
        self.assertEqual(items, {"totalBid", "maxBid"})


class BuildRecapTests(unittest.TestCase):
    def test_build_recap_summary_and_raw_dir(self) -> None:
        pool_doc = _pool([1, 2, 3, 4])
        detail = {
            "draftDetail": {
                "completeDate": 1787723872696,
                "picks": [_pick(1, 1, 1, 1), _pick(2, 2, 2, 2)],
            }
        }
        settings = _settings(name="测试盟", date_ms=1787716800000, teams=TEAMS)
        with tempfile.TemporaryDirectory() as tmp:
            raw_dir = Path(tmp)
            for league_id in (recap.ELITE_LEAGUE_ID, recap.SALARYCAP_LEAGUE_ID):
                (raw_dir / f"draftDetail_{league_id}.json").write_text(
                    json.dumps(detail), encoding="utf-8"
                )
                (raw_dir / f"league_settings_{league_id}.json").write_text(
                    json.dumps(settings, ensure_ascii=False), encoding="utf-8"
                )
            doc = recap.build_from_raw_dir(raw_dir, pool_doc, season=2026)
        self.assertEqual(doc["schema"], recap.RECAP_SCHEMA)
        self.assertEqual(doc["usage"], "recap_real_records")
        self.assertEqual(set(doc["leagues"]), {"elite", "salarycap"})
        self.assertIn("summary", doc)
        self.assertEqual(
            doc["leagues"]["elite"]["source"]["detailFile"],
            f"draftDetail_{recap.ELITE_LEAGUE_ID}.json",
        )
        self.assertEqual(len(doc["leagues"]["elite"]["source"]["detailSha256"]), 64)
        # 合成数据不满足真实基线，必须如实报告未通过
        self.assertFalse(doc["summary"]["reconciled"])
        elite_diffs = {item["item"] for item in doc["summary"]["leagues"]["elite"]["diffs"]}
        self.assertIn("pickCount", elite_diffs)
        self.assertIn("teamCount", elite_diffs)

    def test_build_recap_missing_slug(self) -> None:
        with self.assertRaises(recap.RecapError):
            recap.build_recap([{"spec": {}, "detail": {}, "settings": {}}], _pool([]))


if __name__ == "__main__":
    unittest.main()
