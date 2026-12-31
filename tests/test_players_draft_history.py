"""WB-04B.2 历史选秀复核工具离线测试（零联网、零真实凭据、临时目录隔离）。"""

from __future__ import annotations

import contextlib
import csv
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from typing import Any

from src.players import draft_history as dh

SEASON = 2026


def _player(
    pid: int,
    rank: int | None,
    *,
    pos_id: int = 2,
    name: str | None = None,
    pro_team_id: int = 1,
    slots: list[int] | None = None,
    auction: Any = 10,
    ppr_auction: Any = 12,
    published: bool = False,
    adp: Any = 170.0,
    ownership: bool = True,
) -> dict[str, Any]:
    player: dict[str, Any] = {
        "id": pid,
        "fullName": name or f"Player {pid}",
        "defaultPositionId": pos_id,
        "proTeamId": pro_team_id,
        "eligibleSlots": slots if slots is not None else [20, 21],
        "draftRanksByRankType": {
            "STANDARD": {"rank": rank, "auctionValue": auction, "published": published},
            "PPR": {"rank": rank, "auctionValue": ppr_auction, "published": published},
        },
    }
    if ownership:
        player["ownership"] = {
            "averageDraftPosition": adp,
            "auctionValueAverage": 0.0,
            "date": 1798363819232,
        }
    return player


def _write_review_file(path: Path, selection: dict[str, Any]) -> None:
    columns = [
        "candidateOrder",
        "espnRawStandardRank",
        "espnPlayerId",
        "name",
        "position",
        "teamAtRead",
        "defaultPositionId",
        "proTeamId",
        "standardAuctionValueRaw",
        "published",
        "thirdPartyADP_20260906",
        "adpAtDraft",
        "salaryCapValueAtDraft",
        "season",
        "observedDate",
        "usage",
        "v132Rank",
        "v132Name",
        "v132Position",
        "v132W13ADP",
        "v132Value",
        "valueComparison",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns)
        writer.writeheader()
        for row in selection["rows"]:
            order = int(row["candidateOrder"])
            std = dh._num_text(row["standardAuctionValueRaw"])
            if order <= 100:
                old_value = std
            elif order <= 130:
                old_value = str((dh._number(row["standardAuctionValueRaw"]) or 0) + 1)
            elif order <= 140:
                old_value = ""
            else:
                old_value = std
            writer.writerow(
                {
                    "candidateOrder": order,
                    "espnRawStandardRank": row["espnRawStandardRank"],
                    "espnPlayerId": row["espnPlayerId"],
                    "name": row["name"],
                    "position": row["position"],
                    "teamAtRead": row["teamAtRead"],
                    "defaultPositionId": row["defaultPositionId"],
                    "proTeamId": row["proTeamId"],
                    "standardAuctionValueRaw": std,
                    "published": str(row["published"]),
                    "thirdPartyADP_20260906": "12.3" if order % 2 else "",
                    "adpAtDraft": "",
                    "salaryCapValueAtDraft": "",
                    "season": SEASON,
                    "observedDate": "2026-12-27",
                    "usage": "offline_only",
                    "v132Rank": order,
                    "v132Name": row["name"],
                    "v132Position": _legacy_position(row["position"]),
                    "v132W13ADP": "50.0" if order % 3 == 0 else "",
                    "v132Value": old_value,
                    "valueComparison": "",
                }
            )


def _legacy_position(position: str) -> str:
    return {"DL": "DE", "DB": "CB", "DST": "D/ST"}.get(position, position)


def _write_v132_zip(path: Path, selection: dict[str, Any]) -> None:
    columns = [
        "选秀排名",
        "姓名",
        "球队",
        "位置",
        "榜单ID",
        "图鉴ID",
        "图鉴状态",
        "W14总分",
        "W14场均",
        "W13当前ADP",
        "球员价值美元",
        "2025赛季总分",
    ]
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=columns)
    writer.writeheader()
    for row in selection["rows"]:
        order = int(row["candidateOrder"])
        std = dh._num_text(row["standardAuctionValueRaw"])
        if order <= 100:
            old_value = std
        elif order <= 130:
            old_value = str((dh._number(row["standardAuctionValueRaw"]) or 0) + 1)
        elif order <= 140:
            old_value = ""
        else:
            old_value = std
        writer.writerow(
            {
                "选秀排名": order,
                "姓名": row["name"],
                "球队": row["teamAtRead"],
                "位置": _legacy_position(row["position"]),
                "榜单ID": f"p{order}",
                "图鉴ID": "",
                "图鉴状态": "未匹配",
                "W14总分": "",
                "W14场均": "",
                "W13当前ADP": "50.0" if order % 3 == 0 else "",
                "球员价值美元": old_value,
                "2025赛季总分": "",
            }
        )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(dh.V132_MEMBER, buffer.getvalue().encode("utf-8-sig"))


def _full_players(count: int = 401) -> list[dict[str, Any]]:
    positions = [1, 2, 3, 4, 5, 9, 10, 11, 12, 13, 16]
    players = []
    for index in range(1, count + 1):
        pos_id = positions[(index - 1) % len(positions)]
        pid = 900000 + index
        slots = [20, 21]
        name = f"Synthetic {index:03d}"
        if pos_id == 16:
            pid = -16000 - index
            slots = [16, 20, 21]
        if index == 10:
            pos_id = 3
            pid = 900010
            slots = [3, 4, 5, 23, 7, 20, 21, 12, 14, 15]
            name = "Synthetic Multi"
        players.append(
            _player(
                pid,
                index,
                pos_id=pos_id,
                name=name,
                slots=slots,
                auction=(index % 7),
                ppr_auction=(index % 5),
            )
        )
    return players


class SelectionTest(unittest.TestCase):
    def test_standard_order_keeps_raw_rank_and_display_order_with_gaps(self) -> None:
        players = [
            _player(101, 5, name="Five"),
            _player(102, 1, name="One"),
            _player(103, 4, name="Four"),
            _player(104, 2, name="Two"),
            _player(105, 9, name="Nine"),
        ]
        result = dh.select_standard_top(players, limit=4)
        self.assertTrue(result["reproduced400"] is False)
        self.assertEqual([r["espnRawStandardRank"] for r in result["rows"]], [1, 2, 4, 5])
        self.assertEqual([r["candidateOrder"] for r in result["rows"]], [1, 2, 3, 4])
        self.assertEqual(result["rankGapsInTop"], [3])
        self.assertEqual(result["boundary"]["5"]["name"], "Nine")
        self.assertEqual(result["duplicateIdCountOverall"], 0)

    def test_position_filter_excludes_coach_team_qb_and_unknown(self) -> None:
        players = [
            _player(201, 1, pos_id=15),  # coach / non-roster
            _player(202, 2, pos_id=14),
            _player(203, 3, pos_id=17),
            _player(204, 4, pos_id=-1),
            _player(205, 5, pos_id=1, slots=[0, 7, 20, 21]),
        ]
        result = dh.select_standard_top(players)
        self.assertEqual(result["allowedPositionCount"], 1)
        self.assertEqual(result["rows"][0]["name"], "Player 205")
        self.assertEqual(result["rows"][0]["position"], "QB")

    def test_dst_negative_id_preserved(self) -> None:
        players = [_player(-16017, 1, pos_id=16, slots=[16, 20, 21], name="Patriots D/ST")]
        result = dh.select_standard_top(players)
        row = result["rows"][0]
        self.assertEqual(row["espnPlayerId"], "-16017")
        self.assertEqual(row["position"], "DST")
        self.assertEqual(row["eligiblePositions"], ["DST"])
        self.assertEqual(result["dstEntityCount"], 1)

    def test_multi_position_entity_hits_wr_and_db_but_one_row(self) -> None:
        players = [
            _player(
                301,
                187,
                pos_id=3,
                name="Travis Hunter",
                slots=[3, 4, 5, 23, 7, 20, 21, 12, 14, 15],
            )
        ]
        result = dh.select_standard_top(players)
        row = result["rows"][0]
        self.assertEqual(row["position"], "WR")
        self.assertEqual(row["eligiblePositions"], ["WR", "DB"])
        self.assertEqual(len(result["rows"]), 1)
        self.assertEqual(result["multiPositionEntities"][0]["name"], "Travis Hunter")
        self.assertEqual(result["positionCounts"], {"WR": 1})
        self.assertEqual(result["eligiblePositionCounts"], {"WR": 1, "DB": 1})
        self.assertEqual(result["idpEntityCount"], 1)
        self.assertEqual(result["groupCounts"], {"offense": 1, "special": 0, "idp": 0})
        self.assertEqual(result["idpEntityCount"], 1)

    def test_missing_standard_rank_counted_not_filled(self) -> None:
        players = [
            _player(401, 1),
            _player(402, None),
            _player(403, 2),
            {**_player(404, None), "draftRanksByRankType": {}},
        ]
        result = dh.select_standard_top(players)
        self.assertEqual(result["allowedPositionCount"], 4)
        self.assertEqual(result["noStandardRankCount"], 2)
        self.assertEqual(result["rankedWithStandardCount"], 2)
        self.assertEqual([r["espnPlayerId"] for r in result["rows"]], ["401", "403"])

    def test_duplicate_id_reported_and_rows_excluded(self) -> None:
        players = [
            _player(501, 1),
            _player(501, 2),
            _player(502, 3),
            _player(503, 4),
        ]
        result = dh.select_standard_top(players, limit=2)
        self.assertEqual(result["duplicateIdCountOverall"], 1)
        self.assertEqual(result["duplicateIdRowsExcluded"], 2)
        self.assertEqual([r["espnPlayerId"] for r in result["rows"]], ["502", "503"])
        self.assertFalse(result["reproduced400"])

    def test_duplicate_rank_tie_reported(self) -> None:
        players = [
            _player(601, 1),
            _player(602, 2),
            _player(603, 2),
            _player(604, 3),
        ]
        result = dh.select_standard_top(players, limit=2)
        self.assertEqual(result["duplicateRanksInTop"], [])
        self.assertTrue(result["boundaryTie"])
        self.assertEqual(result["duplicateRanksOverallSample"], {"2": 2})
        self.assertEqual(result["rows"][1]["espnPlayerId"], "602")
        self.assertEqual(result["boundary"]["3"]["espnPlayerId"], "603")
        self.assertFalse(result["reproduced400"])

    def test_published_false_marked_and_gate_blocks_publication(self) -> None:
        players = [_player(701, 1, published=False), _player(702, 2, published=False)]
        result = dh.select_standard_top(players)
        gates = dh.evaluate_gates(result, {}, {"placeholderDetected": True})
        self.assertTrue(result["allPublishedFalse"])
        self.assertEqual(gates["G2"]["status"], "fail")
        self.assertEqual(gates["G3"]["status"], "fail")
        self.assertFalse(gates["publishable"])
        self.assertEqual(gates["admission"], "offline_candidate_only")

    def test_published_true_does_not_override_missing_authorization(self) -> None:
        players = [_player(703, 1, published=True)]
        result = dh.select_standard_top(players)
        gates = dh.evaluate_gates(result, {}, {"placeholderDetected": False})
        self.assertFalse(result["allPublishedFalse"])
        self.assertEqual(gates["G2"]["status"], "fail")
        self.assertEqual(gates["G3"]["status"], "fail")
        self.assertFalse(gates["publishable"])


class ValueAndAdpTest(unittest.TestCase):
    def _selection(self) -> dict[str, Any]:
        players = [
            _player(801, 1, pos_id=2, auction=57, ppr_auction=57, name="Same"),
            _player(802, 2, pos_id=3, auction=56, ppr_auction=55, name="Diff"),
            _player(803, 3, pos_id=11, auction=4, ppr_auction=4, name="Blank IDP"),
            _player(804, 4, pos_id=2, auction=0, ppr_auction=3, name="Legacy zero"),
        ]
        return dh.select_standard_top(players)

    def test_value_comparison_same_diff_blank_and_ppr_root_cause(self) -> None:
        selection = self._selection()
        rows = selection["rows"]
        review_rows = [
            _review_like(row, old_value=old_value, tag=tag)
            for row, old_value, tag in zip(
                rows,
                ["57", "55", "", "3"],
                ["Same", "Diff", "Blank IDP", "Legacy zero"],
                strict=True,
            )
        ]
        v132_rows = [
            {
                "选秀排名": str(i),
                "姓名": r["v132Name"],
                "位置": "RB" if i in (1, 4) else ("WR" if i == 2 else "LB"),
                "W13当前ADP": "",
                "球员价值美元": r["v132Value"],
            }
            for i, r in enumerate(review_rows, start=1)
        ]
        attached = dh.attach_review_and_legacy(selection, review_rows, v132_rows)
        audit = attached["valueAudit"]
        self.assertEqual(audit["same"], 1)
        self.assertEqual(audit["different"], 2)
        self.assertEqual(audit["missingOld"], 1)
        self.assertEqual(audit["nonBlankMatchPprAuctionValue"], 3)
        self.assertEqual(audit["nonBlankMismatchPprAuctionValue"], 0)
        self.assertFalse(audit["arrayIndexShiftSuspected"])
        self.assertEqual(audit["oldBlankPositions"], {"LB": 1})
        self.assertEqual(attached["reviewMismatches"], [])
        self.assertEqual(attached["legacyCrossMismatches"], [])
        self.assertEqual(rows[3]["standardAuctionValueRaw"], 0)
        self.assertEqual(rows[3]["pprAuctionValueRaw"], 3)

    def test_diff_rows_zero_and_missing_old_are_explicit(self) -> None:
        selection = self._selection()
        rows = selection["rows"]
        review_rows = [
            _review_like(row, old_value=old_value, tag=tag)
            for row, old_value, tag in zip(
                rows,
                ["57", "55", "", "3"],
                ["Same", "Diff", "Blank IDP", "Legacy zero"],
                strict=True,
            )
        ]
        v132_rows = [
            {
                "选秀排名": str(i),
                "姓名": r["v132Name"],
                "位置": r["v132Position"],
                "W13当前ADP": "",
                "球员价值美元": r["v132Value"],
            }
            for i, r in enumerate(review_rows, start=1)
        ]
        attached = dh.attach_review_and_legacy(selection, review_rows, v132_rows)
        diffs = dh.build_diff_rows(attached["rows"], attached)
        value_diffs = [d for d in diffs if d["diffType"] == "value_standard_vs_v132"]
        self.assertEqual(len(value_diffs), 3)
        by_name = {d["name"]: d for d in value_diffs}
        self.assertEqual(by_name["Diff"]["candidateValue"], "56")
        self.assertEqual(by_name["Diff"]["pprValue"], "55")
        self.assertEqual(by_name["Blank IDP"]["candidateValue"], "4")
        self.assertEqual(by_name["Blank IDP"]["legacyValue"], "")
        self.assertIn("旧值为空", by_name["Blank IDP"]["detail"])

    def test_ownership_adp_default_distribution_and_top400(self) -> None:
        players = [
            {
                **_player(i, i, adp=170.0),
                "ownership": {"averageDraftPosition": 170.0, "date": 1798363819232},
            }
            for i in range(1, 51)
        ]
        players.append(
            {
                **_player(99, 99, adp=169.38),
                "ownership": {"averageDraftPosition": 169.38, "date": 1798363819232},
            }
        )
        players.append(_player(100, 100, ownership=False))
        selection = dh.select_standard_top(players, limit=50)
        audit = dh.audit_ownership_adp(players, selection["rows"])
        self.assertEqual(audit["ownershipPresentCount"], 51)
        self.assertEqual(audit["count170"], 50)
        self.assertEqual(audit["non170Values"], {"169.38": 1})
        self.assertTrue(audit["placeholderDetected"])
        self.assertEqual(audit["effectiveUsableMarketAdpCount"], 0)
        self.assertEqual(audit["top400"]["count170"], 50)
        self.assertEqual(audit["top400"]["usableMarketAdpCount"], 0)
        self.assertNotIn("169.38", audit["top400"]["distribution"])

    def test_historical_sources_are_not_merged_into_draft_adp(self) -> None:
        players = [_player(1101, 1)]
        selection = dh.select_standard_top(players)
        audit = dh.audit_ownership_adp(players, selection["rows"])
        # 独立来源字段由 recover 装配；这里验证时间隔离的契约常量与纯函数不会写入选秀时字段。
        self.assertNotIn("adpAtDraft", audit)
        self.assertNotIn("salaryCapValueAtDraft", audit)
        self.assertTrue(
            all("adpAtDraft" in row and row["adpAtDraft"] == "" for row in selection["rows"])
        )


def _review_like(row: dict[str, Any], *, old_value: str, tag: str) -> dict[str, str]:
    return {
        "candidateOrder": str(row["candidateOrder"]),
        "espnRawStandardRank": str(row["espnRawStandardRank"]),
        "espnPlayerId": row["espnPlayerId"],
        "name": tag,
        "position": row["position"],
        "teamAtRead": row["teamAtRead"],
        "defaultPositionId": str(row["defaultPositionId"]),
        "proTeamId": str(row["proTeamId"]),
        "standardAuctionValueRaw": dh._num_text(row["standardAuctionValueRaw"]),
        "published": str(row["published"]),
        "thirdPartyADP_20260906": "12.3",
        "adpAtDraft": "",
        "salaryCapValueAtDraft": "",
        "season": str(SEASON),
        "observedDate": "2026-12-27",
        "usage": "offline_only",
        "v132Rank": str(row["candidateOrder"]),
        "v132Name": tag,
        "v132Position": "RB"
        if row["candidateOrder"] in (1, 4)
        else ("WR" if row["candidateOrder"] == 2 else "LB"),
        "v132W13ADP": "",
        "v132Value": old_value,
        "valueComparison": "",
    }


class IdentityAndArchiveTest(unittest.TestCase):
    def _rows(self) -> list[dict[str, Any]]:
        selection = dh.select_standard_top(
            [
                _player(1201, 1, name="Same Player"),
                _player(
                    -16017, 2, pos_id=16, slots=[16, 20, 21], name="Patriots D/ST", pro_team_id=17
                ),
                _player(1202, 3, name="Name Guessing Forbidden"),
                _player(1203, 4, name="Suffix Player Jr."),
            ]
        )
        return selection["rows"]

    def test_identity_matches_by_espn_id_and_dst_code_never_by_name(self) -> None:
        base_doc = {
            "rows": [
                {
                    "playerKey": "00-0001",
                    "entityType": "player",
                    "status": "atlas",
                    "hasAtlas": True,
                    "name": "Same Player",
                    "position": "RB",
                    "team": "ATL",
                    "espnId": "1201",
                    "atlasId": "00-0001",
                },
                {
                    "playerKey": "DST:NE",
                    "entityType": "team_entity",
                    "status": "team_entity",
                    "hasAtlas": False,
                    "name": "Patriots D/ST",
                    "position": "D/ST",
                    "team": "NE",
                    "espnId": "-16017",
                    "atlasId": "",
                },
                {
                    "playerKey": "00-0002",
                    "entityType": "player",
                    "status": "base_only",
                    "hasAtlas": False,
                    "name": "Name Guessing Forbidden",
                    "position": "RB",
                    "team": "ATL",
                    "espnId": "999999",
                    "atlasId": "",
                },
                {
                    "playerKey": "00-0003",
                    "entityType": "player",
                    "status": "base_only",
                    "hasAtlas": False,
                    "name": "Suffix Player",
                    "position": "RB",
                    "team": "ATL",
                    "espnId": "1203",
                    "atlasId": "",
                },
            ]
        }
        result = dh.match_identity(self._rows(), base_doc)
        rows = {row["name"]: row for row in result["rows"]}
        self.assertEqual(rows["Same Player"]["matchStatus"], "matched")
        self.assertEqual(rows["Same Player"]["matchedBy"], "espnId")
        self.assertEqual(rows["Patriots D/ST"]["matchStatus"], "matched")
        self.assertEqual(rows["Patriots D/ST"]["matchedBy"], "dstTeamCode")
        self.assertEqual(rows["Name Guessing Forbidden"]["matchStatus"], "unmatched")
        self.assertEqual(rows["Name Guessing Forbidden"]["basePlayerKey"], "")
        self.assertEqual(result["summary"]["matched"], 3)
        self.assertEqual(result["summary"]["unmatched"], 1)
        self.assertEqual(result["summary"]["matchedWithAtlas"], 1)
        self.assertIn("nameVariant", result["summary"]["identityFlagCounts"])

    def test_archive_summary_reports_adp_frequencies_without_date_fields(self) -> None:
        doc = {
            "seasonId": 2026,
            "scoringPeriodId": 13,
            "teams": [
                {
                    "roster": {
                        "entries": [
                            {
                                "playerPoolEntry": {
                                    "player": {"id": 1, "ownership": {"averageDraftPosition": 1.66}}
                                }
                            },
                            {
                                "playerPoolEntry": {
                                    "player": {
                                        "id": 2,
                                        "ownership": {"averageDraftPosition": 170.0},
                                    }
                                }
                            },
                            {
                                "playerPoolEntry": {
                                    "player": {
                                        "id": 3,
                                        "ownership": {"averageDraftPosition": 170.0},
                                    }
                                }
                            },
                        ]
                    }
                }
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "espn_2026w13_fc06c1283493_20261208T123031Z.json"
            path.write_text(json.dumps(doc), encoding="utf-8")
            summary = dh.summarize_legacy_archive(path)
        self.assertEqual(summary["adpPlayerCount"], 3)
        self.assertEqual(summary["adpCount170"], 2)
        self.assertEqual(summary["filenameCapturedAt"], "2026-12-08T12:30:31Z")
        self.assertFalse(summary["ownershipHasDateField"])
        self.assertIn("选秀后", summary["classification"])

    def test_legacy_archive_wrong_shape_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "not_json.json"
            path.write_text("{bad", encoding="utf-8")
            with self.assertRaises(dh.DraftHistoryError):
                dh.summarize_legacy_archive(path)


class EndToEndCliTest(unittest.TestCase):
    def test_cli_recover_outputs_offline_candidate_and_blocks_publish(self) -> None:
        players = _full_players(401)
        selection = dh.select_standard_top(players)
        self.assertTrue(selection["reproduced400"])
        self.assertEqual(selection["boundary"]["401"]["espnRawStandardRank"], 401)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw_path = root / "raw.json"
            raw_path.write_text(json.dumps(players, ensure_ascii=False), encoding="utf-8")
            review_path = root / "review.csv"
            _write_review_file(review_path, selection)
            zip_path = root / "v132.zip"
            _write_v132_zip(zip_path, selection)
            out_dir = root / "out"
            with contextlib.redirect_stdout(io.StringIO()):
                code = dh.main(
                    [
                        "recover",
                        "--raw",
                        str(raw_path),
                        "--review-csv",
                        str(review_path),
                        "--v132-zip",
                        str(zip_path),
                        "--out-dir",
                        str(out_dir),
                        "--fetched-at",
                        "2026-12-27T11:12:18Z",
                        "--reference-sha256",
                        "",
                    ]
                )
            self.assertEqual(code, 0)
            self.assertTrue((out_dir / "candidate.csv").is_file())
            self.assertTrue((out_dir / "diff.csv").is_file())
            self.assertTrue((out_dir / "sources.json").is_file())
            sources = json.loads((out_dir / "sources.json").read_text(encoding="utf-8"))
            with (out_dir / "candidate.csv").open(encoding="utf-8", newline="") as fh:
                candidate = list(csv.DictReader(fh))
            with (out_dir / "diff.csv").open(encoding="utf-8", newline="") as fh:
                diffs = list(csv.DictReader(fh))
        self.assertEqual(len(candidate), 400)
        self.assertEqual(candidate[0]["candidateOrder"], "1")
        self.assertEqual(candidate[0]["espnRawStandardRank"], "1")
        self.assertEqual(candidate[-1]["candidateOrder"], "400")
        self.assertEqual(candidate[-1]["espnRawStandardRank"], "400")
        self.assertEqual(sum(1 for row in candidate if row["published"] == "False"), 400)
        self.assertTrue(all(row["adpAtDraft"] == "" for row in candidate))
        self.assertTrue(all(row["salaryCapValueAtDraft"] == "" for row in candidate))
        self.assertTrue(all(row["usage"] == "offline_only" for row in candidate))
        self.assertEqual(candidate[9]["name"], "Synthetic Multi")
        self.assertEqual(candidate[9]["eligiblePositions"], "WR|DB")
        self.assertEqual(sources["gates"]["admission"], "offline_candidate_only")
        self.assertFalse(sources["gates"]["publishable"])
        self.assertEqual(sources["selection"]["publishedCounts"], {"False": 400})
        self.assertEqual(sources["comparison"]["valueAudit"]["same"], 360)
        self.assertEqual(sources["comparison"]["valueAudit"]["different"], 30)
        self.assertEqual(sources["comparison"]["valueAudit"]["missingOld"], 10)
        self.assertEqual(sources["comparison"]["adpAudit"]["ownershipPresentCount"], 401)
        self.assertEqual(sources["comparison"]["adpAudit"]["top400"]["count170"], 400)
        self.assertIn("value_standard_vs_v132", {row["diffType"] for row in diffs})
        self.assertIn("position_group_normalization", {row["diffType"] for row in diffs})

    def test_cli_refuses_out_dir_inside_repo(self) -> None:
        repo_out = Path(__file__).resolve().parents[1] / "_should_not_exist"
        with contextlib.redirect_stdout(io.StringIO()):
            code = dh.main(
                [
                    "recover",
                    "--raw",
                    "missing.json",
                    "--review-csv",
                    "missing.csv",
                    "--v132-zip",
                    "missing.zip",
                    "--out-dir",
                    str(repo_out),
                ]
            )
        self.assertEqual(code, 2)
        self.assertFalse(repo_out.exists())

    def test_parse_review_rejects_wrong_row_count(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "review.csv"
            path.write_text(",".join(sorted(dh.REVIEW_REQUIRED)) + "\n", encoding="utf-8-sig")
            with self.assertRaises(dh.DraftHistoryError):
                dh.parse_review_csv(path)


if __name__ == "__main__":
    unittest.main()
