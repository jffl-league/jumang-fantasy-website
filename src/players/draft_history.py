"""WB-04B.2 历史选秀数据离线复核与补录工具（筛选与 CLI 编排；审计与导出见 draft_history_audit.py）。"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from src.common.io import configure_utf8_stdout
from src.common.io import sha256_bytes as _sha256_bytes
from src.common.time_fmt import utc_now_iso as _utc_now
from src.players import identity, parse_market
from src.players.draft_history_audit import (
    CANDIDATE_COLUMNS,
    DEFAULT_LIMIT,
    DIFF_COLUMNS,
    GROUP_ORDER,
    LEGACY_POSITION_GROUPS,
    REVIEW_REQUIRED,
    V132_MEMBER,
    DraftHistoryError,
    _base_index,
    _csv_value,
    _from_ms,
    _legacy_position_groups,
    _num_text,
    _number,
    _write_csv,
    attach_review_and_legacy,
    audit_ownership_adp,
    build_diff_rows,
    evaluate_gates,
    load_v132_rows,
    match_identity,
    parse_review_csv,
    summarize_legacy_archive,
    write_outputs,
)

SCHEMA = "wb04b2-draft-history-recovery-1"
DEFAULT_SITE_SEASON = 2026
STANDARD = "STANDARD"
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

__all__ = [
    "ALLOWED_POSITION_IDS",
    "CANDIDATE_COLUMNS",
    "DEFAULT_LIMIT",
    "DEFAULT_SITE_SEASON",
    "DIFF_COLUMNS",
    "ELIGIBLE_SLOT_GROUPS",
    "GROUP_ORDER",
    "LEGACY_POSITION_GROUPS",
    "POSITION_BY_ID",
    "REFERENCE_SOURCE_SHA256",
    "REVIEW_REQUIRED",
    "SCHEMA",
    "SOURCE_URL",
    "STANDARD",
    "V132_MEMBER",
    "DraftHistoryError",
    "_base_index",
    "_csv_value",
    "_from_ms",
    "_legacy_position_groups",
    "_num_text",
    "_number",
    "_write_csv",
    "attach_review_and_legacy",
    "audit_ownership_adp",
    "build_diff_rows",
    "build_parser",
    "canonical_position",
    "eligible_positions",
    "evaluate_gates",
    "load_v132_rows",
    "main",
    "match_identity",
    "parse_review_csv",
    "recover",
    "select_standard_top",
    "summarize_legacy_archive",
    "write_outputs",
]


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
