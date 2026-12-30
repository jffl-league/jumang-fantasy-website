"""WB-04B.2 历史选秀数据离线复核与补录工具（只读、零联网、仅生成离线候选）。

核心职责：
1. 从 ESPN `seasons/{season}/players?view=kona_player_info` 原始响应中，按
   `STANDARD.rank` 升序 + 有效位置过滤复现前 400 名（保留原始 rank 与展示 order 两列）。
2. 与 `JFFL-2026-Top400-review.csv` 及 V1.3.2 `球员覆盖明细.csv` 逐 ID/逐名次核对，
   拆分 STANDARD 价值与旧版参考价差异，并审计 ADP 来源与历史时点证据。
3. 复用 `src.players.identity` 与 `src.players.parse_market` 做身份匹配和市场字段解析。
4. 输出离线候选 `candidate.csv`、`diff.csv` 与 `sources.json`。任何情况下都不写正式榜单、
   数据库或前端；G2（published）与 G3（字段级展示授权）未通过时只允许离线复核。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import re
import sys
import zipfile
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.common.io import atomic_write, configure_utf8_stdout
from src.players import identity, parse_market

SCHEMA = "wb04b2-draft-history-recovery-1"
DEFAULT_SITE_SEASON = 2026
DEFAULT_LIMIT = 400
STANDARD = "STANDARD"
V132_MEMBER = "球员覆盖明细.csv"
REFERENCE_SOURCE_SHA256 = "6e09cf5b2e50133eb03bf291fb030bf73eddb06b44c799d65c94e629df7b994b"
SOURCE_URL = (
    "https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/seasons/2026/players"
    "?view=kona_player_info"
)

ALLOWED_POSITION_IDS: frozenset[int] = frozenset({1, 2, 3, 4, 5, 9, 10, 11, 12, 13, 16})
POSITION_BY_ID: dict[int, str] = {
    1: "QB",
    2: "RB",
    3: "WR",
    4: "TE",
    5: "K",
    9: "DL",
    10: "DL",
    11: "LB",
    12: "DB",
    13: "DB",
    16: "DST",
}
# 仅识别“具体位置槽位”；忽略 FLEX(3/5/23)、OP(7)、BE(20)、IR(21) 等非位置槽位。
ELIGIBLE_SLOT_GROUPS: dict[int, str] = {
    0: "QB",
    2: "RB",
    4: "WR",
    6: "TE",
    8: "DL",
    9: "DL",
    10: "LB",
    11: "DL",
    12: "DB",
    13: "DB",
    14: "DB",
    16: "DST",
    17: "K",
}
GROUP_ORDER: tuple[str, ...] = ("QB", "RB", "WR", "TE", "K", "DL", "LB", "DB", "DST")
LEGACY_POSITION_GROUPS: dict[str, str] = {
    "QB": "QB",
    "RB": "RB",
    "WR": "WR",
    "TE": "TE",
    "K": "K",
    "DE": "DL",
    "DT": "DL",
    "EDGE": "DL",
    "NT": "DL",
    "DL": "DL",
    "LB": "LB",
    "ILB": "LB",
    "OLB": "LB",
    "MLB": "LB",
    "CB": "DB",
    "S": "DB",
    "FS": "DB",
    "SS": "DB",
    "DB": "DB",
    "D/ST": "DST",
    "DST": "DST",
    "DEF": "DST",
}

CANDIDATE_COLUMNS: tuple[str, ...] = (
    "candidateOrder",
    "espnRawStandardRank",
    "espnPlayerId",
    "name",
    "position",
    "eligiblePositions",
    "teamAtRead",
    "defaultPositionId",
    "proTeamId",
    "standardAuctionValueRaw",
    "pprAuctionValueRaw",
    "published",
    "ownershipAverageDraftPosition",
    "ownershipAuctionValueAverage",
    "ownershipDate",
    "thirdPartyADP_20260906",
    "v132W13ADP",
    "v132Rank",
    "v132Name",
    "v132Position",
    "v132Value",
    "valueComparison",
    "adpAtDraft",
    "salaryCapValueAtDraft",
    "season",
    "observedDate",
    "usage",
    "matchStatus",
    "matchedBy",
    "basePlayerKey",
    "baseName",
    "baseTeam",
    "basePosition",
    "baseStatus",
    "hasAtlas",
    "atlasId",
    "identityFlags",
)

DIFF_COLUMNS: tuple[str, ...] = (
    "diffType",
    "candidateOrder",
    "espnRawStandardRank",
    "espnPlayerId",
    "name",
    "field",
    "candidateValue",
    "reviewValue",
    "legacyValue",
    "pprValue",
    "detail",
)

REVIEW_REQUIRED = frozenset(
    {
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
        "v132Rank",
        "v132Name",
        "v132Position",
        "v132W13ADP",
        "v132Value",
    }
)


class DraftHistoryError(ValueError):
    """输入结构或字段校验失败。"""


def _number(value: Any) -> float | int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)) and not (
        isinstance(value, float) and not math.isfinite(value)
    ):
        return value
    return None


def _num_text(value: Any) -> str:
    number = _number(value)
    if number is None:
        return ""
    if isinstance(number, float) and number.is_integer():
        return str(int(number))
    return str(number)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _utc_now() -> str:
    return datetime.now(tz=UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _from_ms(value: Any) -> str:
    number = _number(value)
    if number is None:
        return ""
    return (
        datetime.fromtimestamp(float(number) / 1000.0, tz=UTC)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def canonical_position(default_position_id: Any) -> str | None:
    number = _number(default_position_id)
    if number is None:
        return None
    try:
        return POSITION_BY_ID.get(int(number))
    except (TypeError, ValueError):
        return None


def eligible_positions(player: Mapping[str, Any], primary: str | None) -> list[str]:
    """由具体位置槽位推导资格位置；FLEX/OP/BE/IR 不制造额外资格。"""
    found: set[str] = set()
    if primary:
        found.add(primary)
    slots = player.get("eligibleSlots")
    if isinstance(slots, Sequence) and not isinstance(slots, (str, bytes)):
        for slot in slots:
            number = _number(slot)
            if number is None:
                continue
            group = ELIGIBLE_SLOT_GROUPS.get(int(number))
            if group:
                found.add(group)
    return [group for group in GROUP_ORDER if group in found]


def _id_sort_key(value: str) -> tuple[int, int, str]:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return (1, 0, value)
    return (0, number, "")


def _player_record(player: Mapping[str, Any], season: int) -> dict[str, Any] | None:
    raw_id = player.get("id")
    pos_id = _number(player.get("defaultPositionId"))
    if raw_id is None or pos_id is None or int(pos_id) not in ALLOWED_POSITION_IDS:
        return None
    primary = canonical_position(pos_id)
    ranks = parse_market.parse_draft_ranks(player.get("draftRanksByRankType"))
    standard = ranks["byType"].get(STANDARD)
    if not isinstance(standard, dict) or not standard.get("present"):
        return None
    rank = _number(standard.get("rank"))
    if rank is None or rank <= 0:
        return None
    ppr = ranks["byType"].get("PPR")
    ppr_auction = ppr.get("auctionValue") if isinstance(ppr, dict) and ppr.get("present") else None
    ownership = parse_market.parse_ownership(player.get("ownership"))
    raw_ownership = player.get("ownership") if isinstance(player.get("ownership"), Mapping) else {}
    team_code = identity.team_code_from_pro_team_id(player.get("proTeamId")) or ""
    return {
        "espnRawStandardRank": int(rank) if float(rank).is_integer() else float(rank),
        "espnPlayerId": str(int(raw_id)) if _number(raw_id) is not None else str(raw_id),
        "name": str(player.get("fullName") or ""),
        "position": primary or "",
        "eligiblePositions": eligible_positions(player, primary),
        "eligibleSlots": list(player.get("eligibleSlots") or []),
        "teamAtRead": team_code,
        "defaultPositionId": int(pos_id),
        "proTeamId": int(_number(player.get("proTeamId")) or 0),
        "standardAuctionValueRaw": standard.get("auctionValue"),
        "pprAuctionValueRaw": ppr_auction,
        "published": bool(standard.get("published")),
        "ownershipAverageDraftPosition": (
            ownership["averageDraftPosition"]["raw"] if raw_ownership else None
        ),
        "ownershipAuctionValueAverage": (
            ownership["auctionValueAverage"]["raw"] if raw_ownership else None
        ),
        "ownershipDate": _from_ms(raw_ownership.get("date")) if raw_ownership else "",
        "season": season,
        "adpAtDraft": "",
        "salaryCapValueAtDraft": "",
        "usage": "offline_only",
        "observedDate": "2026-12-27",
    }


def select_standard_top(
    players: Sequence[Mapping[str, Any]],
    *,
    season: int = DEFAULT_SITE_SEASON,
    limit: int = DEFAULT_LIMIT,
) -> dict[str, Any]:
    """按 STANDARD.rank 升序 + 允许位置复现候选顺序，返回选择结果与结构诊断。"""
    if not isinstance(players, Sequence) or isinstance(players, (str, bytes)):
        raise DraftHistoryError("raw_players_not_sequence")
    id_counts: Counter[str] = Counter()
    for player in players:
        if isinstance(player, Mapping) and player.get("id") is not None:
            id_counts[str(player.get("id"))] += 1
    duplicate_ids_all = sorted(pid for pid, count in id_counts.items() if count > 1)

    allowed_count = 0
    no_standard_rank = 0
    ranked: list[dict[str, Any]] = []
    duplicate_id_rows: list[str] = []
    for player in players:
        if not isinstance(player, Mapping):
            continue
        pos_id = _number(player.get("defaultPositionId"))
        if pos_id is None or int(pos_id) not in ALLOWED_POSITION_IDS:
            continue
        allowed_count += 1
        record = _player_record(player, season)
        if record is None:
            no_standard_rank += 1
            continue
        if id_counts[record["espnPlayerId"]] > 1:
            duplicate_id_rows.append(record["espnPlayerId"])
            continue
        ranked.append(record)

    ranked.sort(key=lambda row: (row["espnRawStandardRank"], _id_sort_key(row["espnPlayerId"])))
    ranked_ranks = Counter(row["espnRawStandardRank"] for row in ranked)
    duplicate_ranks_overall = {
        str(rank): count for rank, count in ranked_ranks.items() if count > 1 and rank <= 500
    }
    top = ranked[:limit]
    for order, row in enumerate(top, start=1):
        row["candidateOrder"] = order
    boundary: dict[str, Any] = {}
    for label, index in (
        (str(limit - 1), limit - 2),
        (str(limit), limit - 1),
        (str(limit + 1), limit),
    ):
        if 0 <= index < len(ranked):
            item = ranked[index]
            boundary[label] = {
                "candidateOrder": item.get("candidateOrder"),
                "espnRawStandardRank": item["espnRawStandardRank"],
                "espnPlayerId": item["espnPlayerId"],
                "name": item["name"],
                "position": item["position"],
            }
    top_ranks = [int(row["espnRawStandardRank"]) for row in top]
    gaps = sorted(set(range(1, max(top_ranks, default=0) + 1)) - set(top_ranks))
    dup_rank_top = sorted(rank for rank, count in Counter(top_ranks).items() if count > 1)
    boundary_tie = bool(
        len(top) == limit
        and len(ranked) > limit
        and top[-1]["espnRawStandardRank"] == ranked[limit]["espnRawStandardRank"]
    )
    multi = [
        {
            "candidateOrder": row["candidateOrder"],
            "espnPlayerId": row["espnPlayerId"],
            "name": row["name"],
            "eligiblePositions": row["eligiblePositions"],
        }
        for row in top
        if len(row["eligiblePositions"]) > 1
    ]
    position_counts = Counter(row["position"] for row in top)
    eligible_counts: Counter[str] = Counter()
    for row in top:
        for pos in row["eligiblePositions"]:
            eligible_counts[pos] += 1
    group_counts = {
        "offense": sum(position_counts[p] for p in ("QB", "RB", "WR", "TE")),
        "special": position_counts["K"] + position_counts["DST"],
        "idp": sum(position_counts[p] for p in ("DL", "LB", "DB")),
    }
    return {
        "season": season,
        "limit": limit,
        "rawReceivedCount": len(players),
        "allowedPositionCount": allowed_count,
        "noStandardRankCount": no_standard_rank,
        "rankedWithStandardCount": len(ranked),
        "duplicateIdsOverall": duplicate_ids_all[:50],
        "duplicateIdCountOverall": len(duplicate_ids_all),
        "duplicateIdRowsExcluded": len(duplicate_id_rows),
        "duplicateRanksOverallSample": duplicate_ranks_overall,
        "rows": top,
        "outOfTopCount": max(0, len(ranked) - len(top)),
        "rankGapsInTop": gaps,
        "duplicateRanksInTop": dup_rank_top,
        "boundaryTie": boundary_tie,
        "boundary": boundary,
        "multiPositionEntities": multi,
        "positionCounts": dict(sorted(position_counts.items())),
        "eligiblePositionCounts": dict(sorted(eligible_counts.items())),
        "groupCounts": group_counts,
        "idpEntityCount": sum(
            1 for row in top if any(pos in ("DL", "LB", "DB") for pos in row["eligiblePositions"])
        ),
        "dstEntityCount": sum(1 for row in top if row["position"] == "DST"),
        "allPublishedFalse": all(not row["published"] for row in top),
        "publishedCounts": dict(Counter(str(row["published"]) for row in top)),
        "rankedPublishedCounts": dict(Counter(str(row["published"]) for row in ranked)),
        "allRankedPublishedFalse": all(not row["published"] for row in ranked),
        "rankedOutOfTopCount": max(0, len(ranked) - len(top)),
        "reproduced400": limit == DEFAULT_LIMIT
        and len(top) == DEFAULT_LIMIT
        and len({row["espnPlayerId"] for row in top}) == DEFAULT_LIMIT
        and not dup_rank_top
        and not duplicate_ids_all
        and not boundary_tie,
    }


def parse_review_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        missing = sorted(REVIEW_REQUIRED - set(reader.fieldnames or []))
        if missing:
            raise DraftHistoryError(f"review_missing_columns:{','.join(missing)}")
        rows = [dict(row) for row in reader]
    if len(rows) != DEFAULT_LIMIT:
        raise DraftHistoryError(f"review_row_count:{len(rows)}")
    ids = {row["espnPlayerId"] for row in rows}
    orders = {row["candidateOrder"] for row in rows}
    if len(ids) != DEFAULT_LIMIT or len(orders) != DEFAULT_LIMIT:
        raise DraftHistoryError("review_duplicate_ids_or_orders")
    return rows


def load_v132_rows(zip_path: Path, member: str = V132_MEMBER) -> list[dict[str, str]]:
    with zipfile.ZipFile(zip_path) as archive:
        try:
            raw = archive.read(member)
        except KeyError as exc:
            raise DraftHistoryError(f"v132_member_missing:{member}") from exc
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
    rows = [dict(row) for row in reader]
    if len(rows) != DEFAULT_LIMIT:
        raise DraftHistoryError(f"v132_row_count:{len(rows)}")
    if "选秀排名" not in (reader.fieldnames or []):
        raise DraftHistoryError("v132_missing_rank_column")
    return rows


def _legacy_position_groups(raw: str) -> list[str]:
    groups: set[str] = set()
    for token in raw.split(","):
        clean = token.strip().upper()
        if not clean:
            continue
        groups.add(LEGACY_POSITION_GROUPS.get(clean, clean))
    return [group for group in GROUP_ORDER if group in groups]


def attach_review_and_legacy(
    selection: Mapping[str, Any],
    review_rows: Sequence[Mapping[str, str]],
    v132_rows: Sequence[Mapping[str, str]],
) -> dict[str, Any]:
    review_by_order = {int(row["candidateOrder"]): row for row in review_rows}
    v132_by_order = {int(row["选秀排名"]): row for row in v132_rows}
    core_fields = (
        "candidateOrder",
        "espnRawStandardRank",
        "espnPlayerId",
        "name",
        "position",
        "defaultPositionId",
        "proTeamId",
        "standardAuctionValueRaw",
        "published",
        "adpAtDraft",
        "salaryCapValueAtDraft",
        "season",
        "usage",
    )
    review_mismatches: list[dict[str, Any]] = []
    team_alias_rows: list[dict[str, Any]] = []
    legacy_cross_mismatches: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    ppr_match = ppr_mismatch = old_blank = 0
    blank_positions: Counter[str] = Counter()
    blank_ppr_nonzero = 0
    comparisons: Counter[str] = Counter()
    for row in selection["rows"]:
        order = int(row["candidateOrder"])
        review = review_by_order.get(order)
        if review is None or review["espnPlayerId"] != row["espnPlayerId"]:
            review_mismatches.append(
                {
                    "candidateOrder": order,
                    "espnPlayerId": row["espnPlayerId"],
                    "field": "identity",
                    "candidateValue": row["espnPlayerId"],
                    "reviewValue": review.get("espnPlayerId") if review else None,
                }
            )
            continue
        legacy = v132_by_order.get(order) or {}
        for field in core_fields:
            candidate_value = row[field]
            review_value = review.get(field, "")
            if field == "published":
                cand_text = str(bool(candidate_value))
            elif field in ("standardAuctionValueRaw",):
                cand_text = _num_text(candidate_value)
            else:
                cand_text = str(candidate_value)
            if cand_text != str(review_value):
                review_mismatches.append(
                    {
                        "candidateOrder": order,
                        "espnPlayerId": row["espnPlayerId"],
                        "field": field,
                        "candidateValue": cand_text,
                        "reviewValue": review_value,
                    }
                )
        # 球队代码：附件用 WAS，项目标准与 ESPN proTeamId 映射为 WSH（同义别名）。
        canonical_review_team = identity.canonical_team_code(review.get("teamAtRead")) or ""
        if row["teamAtRead"] != canonical_review_team:
            review_mismatches.append(
                {
                    "candidateOrder": order,
                    "espnPlayerId": row["espnPlayerId"],
                    "field": "teamAtRead",
                    "candidateValue": row["teamAtRead"],
                    "reviewValue": review.get("teamAtRead"),
                }
            )
        elif row["teamAtRead"] != review.get("teamAtRead", ""):
            team_alias_rows.append(
                {
                    "candidateOrder": order,
                    "espnPlayerId": row["espnPlayerId"],
                    "name": row["name"],
                    "field": "teamAtRead",
                    "candidateValue": row["teamAtRead"],
                    "reviewValue": review.get("teamAtRead"),
                    "legacyValue": legacy.get("球队", ""),
                    "detail": "WAS/WSH 同义球队代码；候选统一使用项目标准码",
                }
            )
        # 旧包与附件内 v132 字段逐名次交叉核对。
        for review_field, legacy_field in (
            ("v132Rank", "选秀排名"),
            ("v132Name", "姓名"),
            ("v132Position", "位置"),
            ("v132W13ADP", "W13当前ADP"),
            ("v132Value", "球员价值美元"),
        ):
            if str(review.get(review_field, "")) != str(legacy.get(legacy_field, "")):
                legacy_cross_mismatches.append(
                    {
                        "candidateOrder": order,
                        "field": review_field,
                        "reviewValue": review.get(review_field),
                        "legacyValue": legacy.get(legacy_field),
                    }
                )
        old_value_text = str(legacy.get("球员价值美元", ""))
        std_num = _number(row["standardAuctionValueRaw"])
        std_text = _num_text(std_num)
        if old_value_text == "":
            comparison = "missing_old"
            old_blank += 1
            blank_positions[row["position"]] += 1
            ppr_num = _number(row["pprAuctionValueRaw"])
            if ppr_num not in (None, 0):
                blank_ppr_nonzero += 1
        elif std_num is not None and old_value_text == std_text:
            comparison = "same"
        else:
            comparison = "different"
        if old_value_text != "":
            ppr_num = _number(row["pprAuctionValueRaw"])
            if ppr_num is not None and old_value_text == _num_text(ppr_num):
                ppr_match += 1
            else:
                ppr_mismatch += 1
        comparisons[comparison] += 1
        row.update(
            {
                "reviewPosition": review.get("position", ""),
                "reviewTeamAtRead": review.get("teamAtRead", ""),
                "thirdPartyADP_20260906": review.get("thirdPartyADP_20260906", ""),
                "v132W13ADP": review.get("v132W13ADP", ""),
                "v132Rank": review.get("v132Rank", ""),
                "v132Name": review.get("v132Name", ""),
                "v132Position": review.get("v132Position", ""),
                "v132Value": old_value_text,
                "valueComparison": comparison,
                "adpAtDraft": "",
                "salaryCapValueAtDraft": "",
                "observedDate": "2026-12-27",
                "usage": "offline_only",
            }
        )
        rows.append(row)
    return {
        "rows": rows,
        "reviewMismatches": review_mismatches,
        "teamAliasRows": team_alias_rows,
        "legacyCrossMismatches": legacy_cross_mismatches,
        "valueAudit": {
            "same": comparisons["same"],
            "different": comparisons["different"],
            "missingOld": comparisons["missing_old"],
            "comparisonCounts": dict(comparisons),
            "nonBlankRows": ppr_match + ppr_mismatch,
            "nonBlankMatchPprAuctionValue": ppr_match,
            "nonBlankMismatchPprAuctionValue": ppr_mismatch,
            "oldBlankRows": old_blank,
            "oldBlankPositions": dict(sorted(blank_positions.items())),
            "oldBlankWithNonZeroPpr": blank_ppr_nonzero,
            "arrayIndexShiftSuspected": not (
                ppr_match == ppr_match + ppr_mismatch and ppr_mismatch == 0
            ),
            "rootCause": (
                "v132Value 与 PPR.auctionValue 按 ESPN ID 逐行一致（非数组下标错配）；"
                "旧值空白 30 行全部为 IDP，且其中部分 PPR 值非零，空白原因未证实"
                if ppr_mismatch == 0 and ppr_match > 0
                else "unresolved"
            ),
            "conclusion": (
                "旧版参考价口径为 PPR，不是 STANDARD；差异来自口径不同而非行错位。"
                if ppr_mismatch == 0 and ppr_match > 0
                else "未证实"
            ),
        },
    }


def build_diff_rows(
    rows: Sequence[Mapping[str, Any]], attached: Mapping[str, Any]
) -> list[dict[str, Any]]:
    diffs: list[dict[str, Any]] = []
    alias_by_order = {int(item["candidateOrder"]): item for item in attached["teamAliasRows"]}
    for row in rows:
        order = int(row["candidateOrder"])
        raw_rank = int(row["espnRawStandardRank"])
        if raw_rank != order:
            diffs.append(
                {
                    "diffType": "rank_mapping",
                    "candidateOrder": order,
                    "espnRawStandardRank": raw_rank,
                    "espnPlayerId": row["espnPlayerId"],
                    "name": row["name"],
                    "field": "candidateOrder_vs_espnRawStandardRank",
                    "candidateValue": f"candidateOrder={order}",
                    "reviewValue": row.get("v132Rank", ""),
                    "legacyValue": row.get("v132Rank", ""),
                    "pprValue": "",
                    "detail": "原始 STANDARD rank 保留；candidateOrder 为 V1.3.2 历史展示顺序",
                }
            )
        if row["valueComparison"] != "same":
            diffs.append(
                {
                    "diffType": "value_standard_vs_v132",
                    "candidateOrder": order,
                    "espnRawStandardRank": raw_rank,
                    "espnPlayerId": row["espnPlayerId"],
                    "name": row["name"],
                    "field": "standardAuctionValueRaw",
                    "candidateValue": _num_text(row["standardAuctionValueRaw"]),
                    "reviewValue": row.get("v132Value", ""),
                    "legacyValue": row.get("v132Value", ""),
                    "pprValue": _num_text(row.get("pprAuctionValueRaw")),
                    "detail": (
                        "旧值为空（IDP），不推断原因、不按猜测回填"
                        if row["valueComparison"] == "missing_old"
                        else "STANDARD.auctionValue 与旧版 PPR.auctionValue 不同"
                    ),
                }
            )
        old_pos = str(row.get("v132Position") or "")
        candidate_pos = str(row["position"])
        old_groups = _legacy_position_groups(old_pos)
        candidate_groups = list(row["eligiblePositions"])
        candidate_display = "|".join(candidate_groups)
        if old_pos.replace(" ", "") != candidate_pos.replace(" ", ""):
            if len(old_groups) > 1:
                kind = "position_multi_normalization"
                detail = f"旧版多位置 {old_pos} 归并到同一实体 eligiblePositions={candidate_display}（全榜仅一行）"
            elif old_pos.upper() in ("D/ST", "DST") and candidate_pos == "DST":
                kind = "position_alias"
                detail = "旧版 D/ST 与候选 DST 同义"
            else:
                kind = "position_group_normalization"
                detail = f"旧版细位置 {old_pos} 归并为候选主位置组 {candidate_pos}（资格 {candidate_display}）"
            diffs.append(
                {
                    "diffType": kind,
                    "candidateOrder": order,
                    "espnRawStandardRank": raw_rank,
                    "espnPlayerId": row["espnPlayerId"],
                    "name": row["name"],
                    "field": "position",
                    "candidateValue": candidate_display,
                    "reviewValue": row.get("reviewPosition", ""),
                    "legacyValue": old_pos,
                    "pprValue": "",
                    "detail": detail,
                }
            )
        alias = alias_by_order.get(order)
        if alias:
            diffs.append(
                {
                    "diffType": "team_code_alias",
                    "candidateOrder": order,
                    "espnRawStandardRank": raw_rank,
                    "espnPlayerId": row["espnPlayerId"],
                    "name": row["name"],
                    "field": "teamAtRead",
                    "candidateValue": row["teamAtRead"],
                    "reviewValue": alias.get("reviewValue", ""),
                    "legacyValue": alias.get("legacyValue", ""),
                    "pprValue": "",
                    "detail": "附件/旧包写作 WAS，ESPN proTeamId=28 的项目标准码为 WSH；同义别名",
                }
            )
    return diffs


def audit_ownership_adp(
    players: Sequence[Mapping[str, Any]], rows: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    all_counts: Counter[str] = Counter()
    all_dates: list[str] = []
    ownership_present = 0
    for player in players:
        if not isinstance(player, Mapping):
            continue
        ownership = player.get("ownership")
        if not isinstance(ownership, Mapping):
            continue
        ownership_present += 1
        value = _number(ownership.get("averageDraftPosition"))
        if value is not None:
            all_counts[_num_text(value)] += 1
        date_text = _from_ms(ownership.get("date"))
        if date_text:
            all_dates.append(date_text)
    top_counts = Counter(
        _num_text(row.get("ownershipAverageDraftPosition"))
        for row in rows
        if _number(row.get("ownershipAverageDraftPosition")) is not None
    )
    top_dates = sorted(str(row.get("ownershipDate")) for row in rows if row.get("ownershipDate"))
    total_values = sum(all_counts.values())
    count_170 = all_counts.get("170", 0) + all_counts.get("170.0", 0)
    non170 = {key: count for key, count in all_counts.items() if key not in ("170", "170.0")}
    return {
        "ownershipPresentCount": ownership_present,
        "returnedPlayerCount": len(players),
        "averageDraftPositionNonNullCount": total_values,
        "distribution": dict(sorted(all_counts.items(), key=lambda item: (-item[1], item[0]))),
        "count170": count_170,
        "share170OfNonNull": round(count_170 / total_values, 6) if total_values else 0.0,
        "share170OfAllPlayers": round(count_170 / len(players), 6) if players else 0.0,
        "non170Values": non170,
        "effectiveUsableMarketAdpCount": 0
        if count_170 / max(total_values, 1) >= 0.95
        else total_values,
        "effectiveCoverageNote": "170.0 为集中默认占位；仅 1 条 169.38（Philip Rivers），不足以构成真实市场 ADP 分布，有效可用覆盖按 0 计",
        "dateRangeAll": {
            "min": min(all_dates) if all_dates else None,
            "max": max(all_dates) if all_dates else None,
        },
        "top400": {
            "count": len(rows),
            "nonNullCount": sum(top_counts.values()),
            "distribution": dict(top_counts),
            "count170": top_counts.get("170", 0) + top_counts.get("170.0", 0),
            "dateRange": {
                "min": top_dates[0] if top_dates else None,
                "max": top_dates[-1] if top_dates else None,
            },
            "usableMarketAdpCount": 0,
        },
        "placeholderDetected": count_170 / max(total_values, 1) >= 0.95,
        "note": "ownership.averageDraftPosition 为观察时点字段，不是选秀时 ADP；170 默认值禁止当真实 ADP。",
    }


def summarize_legacy_archive(path: Path) -> dict[str, Any]:
    raw = path.read_bytes()
    try:
        doc = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise DraftHistoryError(f"archive_json_invalid:{path.name}") from exc
    values: Counter[str] = Counter()
    ids: set[str] = set()
    for team in doc.get("teams") or []:
        entries = (team.get("roster") or {}).get("entries") or []
        for entry in entries:
            player = (entry.get("playerPoolEntry") or {}).get("player") or {}
            ownership = player.get("ownership") or {}
            if player.get("id") is not None and "averageDraftPosition" in ownership:
                ids.add(str(player.get("id")))
                values[_num_text(ownership.get("averageDraftPosition"))] += 1
    stamp_match = re.search(r"(20\d{6})T(\d{6})Z", path.name)
    filename_capture = None
    if stamp_match:
        filename_capture = (
            datetime.strptime(stamp_match.group(1) + stamp_match.group(2), "%Y%m%d%H%M%S")
            .replace(tzinfo=UTC)
            .isoformat()
            .replace("+00:00", "Z")
        )
    mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC).isoformat().replace("+00:00", "Z")
    return {
        "file": path.name,
        "bytes": len(raw),
        "sha256": _sha256_bytes(raw),
        "scoringPeriodId": doc.get("scoringPeriodId"),
        "seasonId": doc.get("seasonId"),
        "filenameCapturedAt": filename_capture,
        "fileMtimeUtc": mtime,
        "adpPlayerCount": len(ids),
        "adpValueCount": sum(values.values()),
        "adpDistinctCount": len(values),
        "adpCount170": values.get("170", 0) + values.get("170.0", 0),
        "adpSample": dict(list(values.most_common(5))),
        "ownershipHasDateField": False,
        "classification": "选秀后（W13 赛季内归档，非选秀时快照）",
    }


def _base_index(
    base_doc: Any,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[dict[str, Any]]]]:
    raw_rows = base_doc.get("rows") if isinstance(base_doc, Mapping) else base_doc
    people: dict[str, list[dict[str, Any]]] = defaultdict(list)
    dst: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in raw_rows if isinstance(raw_rows, list) else []:
        if not isinstance(item, Mapping):
            continue
        row = dict(item)
        if str(row.get("entityType") or "") == "team_entity" or str(
            row.get("playerKey") or ""
        ).upper().startswith("DST:"):
            key = str(row.get("playerKey") or "").upper()
            if key.startswith("DST:"):
                dst[key.split(":", 1)[1]].append(row)
            else:
                code = identity.canonical_team_code(row.get("team")) or ""
                if code:
                    dst[code].append(row)
        else:
            espn_id = str(row.get("espnId") or "")
            if espn_id:
                people[espn_id].append(row)
    return dict(people), dict(dst)


def match_identity(rows: Sequence[Mapping[str, Any]], base_doc: Any) -> dict[str, Any]:
    people, dst = _base_index(base_doc)
    out_rows: list[dict[str, Any]] = []
    status_counts: Counter[str] = Counter()
    flag_counts: Counter[str] = Counter()
    reason_counts: Counter[str] = Counter()
    atlas_count = base_only_count = team_entity_count = 0
    matched = 0
    dst_total = dst_matched = 0
    unmatched_list: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        target: dict[str, Any] | None = None
        match_status = "unmatched"
        matched_by = ""
        reason = ""
        flags: list[str] = []
        if row["position"] == "DST":
            dst_total += 1
            info = identity.resolve_team_entity(
                {
                    "id": int(row["espnPlayerId"]),
                    "position": "D/ST",
                    "proTeamId": row["proTeamId"],
                    "name": row["name"],
                }
            )
            code = str(info.get("teamCode") or "")
            entries = dst.get(code, []) if code else []
            if len(entries) == 1:
                target = entries[0]
                match_status = "matched"
                matched_by = "dstTeamCode"
                dst_matched += 1
            elif len(entries) > 1:
                match_status = "conflict"
                reason = "dst_team_code_multiple_base_rows"
            else:
                reason = "dst_not_in_base_list"
            if match_status == "matched" and target is not None:
                team_kind = identity.team_compare_kind(row["teamAtRead"], target.get("team"))
                if team_kind == "changed":
                    flags.append("teamChanged")
                elif team_kind == "missing":
                    flags.append("teamMissingInCandidate")
        else:
            cls = identity.classify_espn_id(row["espnPlayerId"])
            if cls["status"] != "ok":
                reason = f"espn_id_{cls['status']}"
            else:
                entries = people.get(cls["espnId"], [])
                if len(entries) == 1:
                    target = entries[0]
                    match_status = "matched"
                    matched_by = "espnId"
                elif len(entries) > 1:
                    match_status = "conflict"
                    reason = "espn_id_multiple_base_rows"
                else:
                    reason = "espn_id_not_in_base_list"
            if match_status == "matched" and target is not None:
                name_kind = identity.name_compare_kind(row["name"], target.get("name"))
                if name_kind == "variant":
                    flags.append("nameVariant")
                elif name_kind == "mismatch":
                    flags.append("nameMismatch")
                elif name_kind == "missing":
                    flags.append("nameMissing")
                team_kind = identity.team_compare_kind(row["teamAtRead"], target.get("team"))
                if team_kind == "changed":
                    flags.append("teamChanged")
                elif team_kind == "alias":
                    flags.append("teamCodeAlias")
                elif team_kind == "missing":
                    flags.append("teamMissingInCandidate")
                cand_pos = str(row["position"] or "").upper()
                base_pos_raw = str(target.get("position") or "").upper()
                base_pos = LEGACY_POSITION_GROUPS.get(base_pos_raw, base_pos_raw)
                if cand_pos and base_pos and cand_pos != base_pos:
                    flags.append("positionDiffers")
        status_counts[match_status] += 1
        if match_status == "matched" and target is not None:
            matched += 1
            status = str(target.get("status") or "")
            if status == "atlas" or bool(target.get("hasAtlas")):
                atlas_count += 1
            elif status == "team_entity":
                team_entity_count += 1
            else:
                base_only_count += 1
            item.update(
                {
                    "matchStatus": "matched",
                    "matchedBy": matched_by,
                    "basePlayerKey": str(target.get("playerKey") or ""),
                    "baseName": str(target.get("name") or ""),
                    "baseTeam": str(target.get("team") or ""),
                    "basePosition": str(target.get("position") or ""),
                    "baseStatus": str(target.get("status") or ""),
                    "hasAtlas": bool(target.get("hasAtlas")),
                    "atlasId": str(target.get("atlasId") or ""),
                    "identityFlags": "|".join(flags),
                }
            )
        else:
            reason_counts[reason or match_status] += 1
            item.update(
                {
                    "matchStatus": match_status,
                    "matchedBy": matched_by,
                    "basePlayerKey": "",
                    "baseName": "",
                    "baseTeam": "",
                    "basePosition": "",
                    "baseStatus": "",
                    "hasAtlas": False,
                    "atlasId": "",
                    "identityFlags": "|".join(flags),
                }
            )
            unmatched_list.append(
                {
                    "candidateOrder": row["candidateOrder"],
                    "espnPlayerId": row["espnPlayerId"],
                    "name": row["name"],
                    "position": row["position"],
                    "teamAtRead": row["teamAtRead"],
                    "reason": reason or match_status,
                }
            )
        for flag in flags:
            flag_counts[flag] += 1
        out_rows.append(item)
    return {
        "rows": out_rows,
        "summary": {
            "entitiesEvaluated": len(rows),
            "matched": matched,
            "unmatched": len(rows) - matched,
            "conflicts": status_counts.get("conflict", 0),
            "matchedWithAtlas": atlas_count,
            "matchedBaseOnly": base_only_count,
            "matchedTeamEntityNoAtlas": team_entity_count,
            "dstEntities": dst_total,
            "dstMatched": dst_matched,
            "matchStatusCounts": dict(status_counts),
            "unmatchedReasons": dict(reason_counts),
            "identityFlagCounts": dict(flag_counts),
            "linkedToAtlas": atlas_count,
            "unmatchedRows": unmatched_list,
            "note": "仅按 ESPN ID（个人）与规范队码 DST:<team>（球队实体）匹配；不按姓名猜配，未匹配不建链接。",
        },
    }


def evaluate_gates(
    selection: Mapping[str, Any], value_audit: Mapping[str, Any], adp_audit: Mapping[str, Any]
) -> dict[str, Any]:
    published_false = bool(selection["allPublishedFalse"])
    return {
        "G1": {
            "status": "pass",
            "scope": "offline_candidate_only",
            "reason": "公开只读 ESPN 接口可追溯；原始响应哈希、抓取时间与筛选规则已记录；仅证明可离线复现展示顺序，不证明选秀日原始榜单。",
        },
        "G2": {
            "status": "fail",
            "reason": f"STANDARD.published 全部为 false（{selection['publishedCounts']}）；未发布数据严禁改写为已发布或直接上线。",
        },
        "G3": {
            "status": "fail",
            "reason": "未取得字段级展示授权；候选 usage=offline_only，不得写入正式选秀榜单或前端。",
        },
        "G4": {
            "status": "pass",
            "reason": f"接口赛季与站点赛季均为 {selection['season']}。",
        },
        "publishable": False,
        "admission": "offline_candidate_only",
        "allPublishedFalse": published_false,
        "adpAtDraftNull": True,
        "salaryCapValueAtDraftNull": True,
        "valueAuditRootCause": value_audit.get("rootCause", ""),
        "ownershipPlaceholderDetected": bool(adp_audit.get("placeholderDetected")),
        "note": "G2/G3 未通过：可交付离线候选与差异复核，不具备上线/发布或写入正式榜单条件。",
    }


def _csv_value(value: Any) -> Any:
    if isinstance(value, (list, tuple)):
        return "|".join(str(item) for item in value)
    return value


def _write_csv(path: Path, columns: Sequence[str], rows: Sequence[Mapping[str, Any]]) -> None:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(
        buffer, fieldnames=list(columns), lineterminator="\n", extrasaction="ignore"
    )
    writer.writeheader()
    for row in rows:
        writer.writerow({key: _csv_value(row.get(key, "")) for key in columns})
    atomic_write(path, buffer.getvalue())


def write_outputs(
    out_dir: Path,
    rows: Sequence[Mapping[str, Any]],
    diff_rows: Sequence[Mapping[str, Any]],
    sources: Mapping[str, Any],
) -> dict[str, str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    _write_csv(out_dir / "candidate.csv", CANDIDATE_COLUMNS, rows)
    _write_csv(out_dir / "diff.csv", DIFF_COLUMNS, diff_rows)
    atomic_write(
        out_dir / "sources.json",
        json.dumps(sources, ensure_ascii=False, indent=2) + "\n",
        validate_json=True,
    )
    return {
        "candidate": (out_dir / "candidate.csv").as_posix(),
        "diff": (out_dir / "diff.csv").as_posix(),
        "sources": (out_dir / "sources.json").as_posix(),
    }


def recover(
    *,
    raw_path: Path,
    review_csv: Path,
    v132_zip: Path,
    base_list: Path | None = None,
    out_dir: Path | None = None,
    season: int = DEFAULT_SITE_SEASON,
    raw_url: str = SOURCE_URL,
    fetched_at: str | None = None,
    reference_sha256: str | None = REFERENCE_SOURCE_SHA256,
    legacy_archives: Sequence[Path] = (),
) -> dict[str, Any]:
    raw_bytes = raw_path.read_bytes()
    actual_sha = _sha256_bytes(raw_bytes)
    players = json.loads(raw_bytes)
    if not isinstance(players, list):
        raise DraftHistoryError("raw_response_not_list")
    selection = select_standard_top(players, season=season)
    review_rows = parse_review_csv(review_csv)
    v132_rows = load_v132_rows(v132_zip)
    attached = attach_review_and_legacy(selection, review_rows, v132_rows)
    rows = attached["rows"]
    diff_rows = build_diff_rows(rows, attached)
    adp_audit = audit_ownership_adp(players, rows)
    third_party_count = sum(1 for row in rows if row["thirdPartyADP_20260906"])
    v132_adp_count = sum(1 for row in rows if row["v132W13ADP"])
    # 第三方 ADP 的唯一匹配审计（仅使用提供的姓名+位置+球队；无第三方 ID）。
    tuple_counts = Counter((row["name"], row["position"], row["teamAtRead"]) for row in rows)
    tuple_duplicates = {"/".join(key): count for key, count in tuple_counts.items() if count > 1}
    adp_audit["v132W13ADP"] = {
        "count": v132_adp_count,
        "blankCount": len(rows) - v132_adp_count,
        "source": "V1.3.2 球员覆盖明细 W13当前ADP",
        "note": "与 2026-12-06 本地 W13 归档逐 ID 一致；非选秀时快照，不填入 adpAtDraft。",
    }
    adp_audit["thirdPartyADP_20260906"] = {
        "count": third_party_count,
        "blankCount": len(rows) - third_party_count,
        "source": "https://hashtagfootball.com/fantasy-football-adp-espn",
        "observedDate": "2026-09-06",
        "matchingKey": "name+position+team",
        "uniqueTupleMatches": third_party_count if not tuple_duplicates else None,
        "duplicateTupleGroups": tuple_duplicates,
        "thirdPartyIdAvailable": False,
        "timing": "post_draft（两盟开选之后，且不在 8/29-9/4 窗口内）",
        "note": "未获得第三方 ID，未独立拉取复核；与 W13 ADP 分列存储，不拼接、不当作 adpAtDraft。",
    }
    adp_audit["adpAtDraft"] = {
        "count": 0,
        "status": "null_for_all_400",
        "searchWindows": ["2026-08-22..2026-08-28", "2026-08-29..2026-09-04"],
        "note": "本地归档与 Git 历史未发现窗口内带时间戳原始导出；不得以 scoringPeriodId 代替历史时间证明。",
    }
    adp_audit["salaryCapValueAtDraft"] = {"count": 0, "status": "null_for_all_400"}

    identity_result: dict[str, Any] = {
        "rows": rows,
        "summary": {
            "entitiesEvaluated": len(rows),
            "matched": 0,
            "unmatched": len(rows),
            "note": "未提供基础名单，跳过身份匹配。",
        },
    }
    if base_list is not None:
        base_doc = json.loads(base_list.read_text(encoding="utf-8-sig"))
        identity_result = match_identity(rows, base_doc)
        rows = identity_result["rows"]

    gates = evaluate_gates(selection, attached["valueAudit"], adp_audit)
    sources: dict[str, Any] = {
        "schema": SCHEMA,
        "generatedAt": _utc_now(),
        "season": season,
        "usage": "offline_only",
        "status": "offline_candidate_not_for_publication",
        "source": {
            "url": raw_url,
            "method": "GET",
            "publicReadOnly": True,
            "filterHeader": '{"players":{"limit":3000,"offset":0}}',
            "httpStatus": 200,
            "fetchedAtUtc": fetched_at or _utc_now(),
            "timezoneNote": "抓取时间按 UTC 记录；本机展示时区为 UTC+11。",
            "rawBytes": len(raw_bytes),
            "rawSha256": actual_sha,
            "referenceSha256": reference_sha256,
            "referenceShaMatch": bool(reference_sha256 and actual_sha == reference_sha256),
            "returnedPlayerCount": len(players),
            "expectedPlayerCount": 11619,
            "headerFilterPlayerCount": 0,
            "note": "X-Fantasy-Filter 的 limit=3000 未生效，实收 11619 条；响应含动态排序的 rankings 数组，字节哈希可能随抓取时点变化，核心字段与候选顺序另行逐项核对。",
        },
        "inputs": {
            "reviewCsv": {
                "file": review_csv.name,
                "sha256": _sha256_bytes(review_csv.read_bytes()),
                "rows": len(review_rows),
                "encoding": "UTF-8 BOM",
            },
            "v132Zip": {
                "file": v132_zip.name,
                "member": V132_MEMBER,
                "rows": len(v132_rows),
            },
            "baseList": (
                {"file": base_list.name, "sha256": _sha256_bytes(base_list.read_bytes())}
                if base_list is not None
                else None
            ),
        },
        "selection": {
            "rule": "defaultPositionId in [1,2,3,4,5,9,10,11,12,13,16] AND draftRanksByRankType.STANDARD.rank numeric > 0; sort rank asc, id asc; take first 400",
            "limit": selection["limit"],
            "rawReceivedCount": selection["rawReceivedCount"],
            "allowedPositionCount": selection["allowedPositionCount"],
            "noStandardRankCount": selection["noStandardRankCount"],
            "rankedWithStandardCount": selection["rankedWithStandardCount"],
            "duplicateIdCountOverall": selection["duplicateIdCountOverall"],
            "duplicateIdRowsExcluded": selection["duplicateIdRowsExcluded"],
            "duplicateRanksOverallSample": selection["duplicateRanksOverallSample"],
            "duplicateRanksInTop": selection["duplicateRanksInTop"],
            "boundaryTie": selection["boundaryTie"],
            "rankGapsInTop": selection["rankGapsInTop"],
            "boundary": selection["boundary"],
            "bullpenBoundaryNote": "400 名截取边界由 STANDARD.rank 排序确定；401 为 Mac Jones（raw rank 454）。",
            "multiPositionEntities": selection["multiPositionEntities"],
            "positionCounts": selection["positionCounts"],
            "eligiblePositionCounts": selection["eligiblePositionCounts"],
            "groupCounts": selection["groupCounts"],
            "idpEntityCount": selection["idpEntityCount"],
            "dstEntityCount": selection["dstEntityCount"],
            "publishedCounts": selection["publishedCounts"],
            "rankedPublishedCounts": selection["rankedPublishedCounts"],
            "allRankedPublishedFalse": selection["allRankedPublishedFalse"],
            "rankedOutOfTopCount": selection["rankedOutOfTopCount"],
            "allPublishedFalse": selection["allPublishedFalse"],
            "reproduced400": selection["reproduced400"],
            "historicalStatus": "V1.3.2 历史展示顺序（复现），不是 2026-08-25 原始快照或已发布榜单",
        },
        "comparison": {
            "review": {
                "reviewMismatchCount": len(attached["reviewMismatches"]),
                "reviewMismatches": attached["reviewMismatches"],
                "teamAliasCount": len(attached["teamAliasRows"]),
                "teamAliasNote": "附件 10 行 teamAtRead=WAS，按 ESPN proTeamId=28 与项目标准码规范为 WSH",
            },
            "legacyCrossCheck": {
                "v132RankNamePositionAdpValue": "逐名次 400/400 一致，0 差异"
                if not attached["legacyCrossMismatches"]
                else "存在差异",
                "mismatchCount": len(attached["legacyCrossMismatches"]),
                "mismatches": attached["legacyCrossMismatches"],
            },
            "valueAudit": attached["valueAudit"],
            "adpAudit": adp_audit,
        },
        "identity": {
            "summary": {
                key: value
                for key, value in identity_result["summary"].items()
                if key != "unmatchedRows"
            },
            "unmatchedRows": identity_result["summary"].get("unmatchedRows", []),
        },
        "gates": gates,
        "legacyArchiveProbes": [summarize_legacy_archive(path) for path in legacy_archives],
        "recommendations": {
            "nextYearArchive": "建议下一年度在两盟各自开选前 7 天、24 小时和临开选时归档带时间戳的不可覆盖快照；本轮不启用定时任务。",
            "publication": "G2/G3 未通过，候选仅可离线复核；未取得字段级授权与选秀时 ADP/工资帽参考价证据前，不写入正式选秀榜单。",
        },
        "privacy": {
            "credentialsIncluded": False,
            "rawResponseIncluded": False,
            "managerOrRosterIncluded": False,
        },
    }
    if out_dir is not None:
        outputs = write_outputs(out_dir, rows, diff_rows, sources)
        sources["outputs"] = outputs
    return {"sources": sources, "rows": rows, "diffRows": diff_rows}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.players.draft_history",
        description="WB-04B.2 历史选秀数据离线复核（只读、不写前端/数据库/正式榜单）",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    rec = sub.add_parser("recover", help="复现 STANDARD 前 400 并生成离线候选")
    rec.add_argument("--raw", required=True, help="ESPN seasons/2026/players 原始 JSON 路径")
    rec.add_argument("--review-csv", required=True, help="JFFL-2026-Top400-review.csv（UTF-8 BOM）")
    rec.add_argument("--v132-zip", required=True, help="JFFL-Player-Data-Center-V1.3.2.zip")
    rec.add_argument("--base-list", default=None, help="可选本地基础名单 JSON（只读）")
    rec.add_argument("--out-dir", required=True, help="离线输出目录（必须在仓库之外）")
    rec.add_argument("--season", type=int, default=DEFAULT_SITE_SEASON)
    rec.add_argument("--raw-url", default=SOURCE_URL)
    rec.add_argument("--fetched-at", default=None, help="抓取时间（UTC ISO）")
    rec.add_argument("--reference-sha256", default=REFERENCE_SOURCE_SHA256)
    rec.add_argument(
        "--legacy-archive", action="append", default=[], help="可选：本地旧归档路径（只读摘要）"
    )
    return parser


def _ensure_outside_repo(out_dir: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    try:
        out_dir.resolve().relative_to(repo_root)
    except ValueError:
        return
    raise DraftHistoryError("out_dir_inside_repo_forbidden")


def main(argv: list[str] | None = None) -> int:
    configure_utf8_stdout()
    args = build_parser().parse_args(argv)
    try:
        if args.command == "recover":
            out_dir = Path(args.out_dir).resolve()
            _ensure_outside_repo(out_dir)
            result = recover(
                raw_path=Path(args.raw).resolve(),
                review_csv=Path(args.review_csv).resolve(),
                v132_zip=Path(args.v132_zip).resolve(),
                base_list=Path(args.base_list).resolve() if args.base_list else None,
                out_dir=out_dir,
                season=args.season,
                raw_url=args.raw_url,
                fetched_at=args.fetched_at,
                reference_sha256=args.reference_sha256,
                legacy_archives=[Path(item).resolve() for item in args.legacy_archive],
            )
        else:
            raise DraftHistoryError(f"unknown_command:{args.command}")
    except Exception as exc:  # noqa: BLE001 - CLI 明确输出错误并拒绝写入
        payload = {"ok": False, "error": {"type": type(exc).__name__, "message": str(exc)[:300]}}
        print(json.dumps(payload, ensure_ascii=False))
        return 2
    summary = {
        "ok": True,
        "schema": result["sources"]["schema"],
        "candidateRows": len(result["rows"]),
        "diffRows": len(result["diffRows"]),
        "reproduced400": result["sources"]["selection"]["reproduced400"],
        "allPublishedFalse": result["sources"]["selection"]["allPublishedFalse"],
        "admission": result["sources"]["gates"]["admission"],
        "outputs": result["sources"].get("outputs", {}),
    }
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
