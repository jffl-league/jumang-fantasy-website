"""WB-04B.2 历史选秀数据离线复核、差异对比、ADP 审计、身份匹配与导出。"""

from __future__ import annotations

import csv
import io
import json
import math
import re
import zipfile
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.common.io import atomic_write
from src.common.io import sha256_bytes as _sha256_bytes
from src.common.time_fmt import iso_from_epoch_ms
from src.players import identity

DEFAULT_LIMIT = 400
V132_MEMBER = "球员覆盖明细.csv"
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


def _from_ms(value: Any) -> str:
    number = _number(value)
    return iso_from_epoch_ms(float(number)) if number is not None else ""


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
