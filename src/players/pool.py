"""WB-04B.3 全量球员池：取消底层 400 人截断的数据口径与覆盖统计。

离线纯函数模块：输入 ESPN ``kona_player_info`` 原始球员数组（或原始响应 JSON），
输出合格实体全量池（含已排名 / 未排名 / 新秀 / 无比赛数据 / D/ST），不联网、不读写数据库。
仅生成仓库外离线数据；``usage`` 固定 ``offline_only``，不得直接写入公开静态产物。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.common.io import atomic_write
from src.players import identity
from src.players.draft_history import (
    ALLOWED_POSITION_IDS,
    GROUP_ORDER,
    canonical_position,
    eligible_positions,
)

POOL_SCHEMA = "wb04b3-pool-1"
DEFAULT_DISPLAY_LIMIT = 400
DISPLAY_RANGES: tuple[int, ...] = (100, 200, 300, 400, 500)
REPO_ROOT = Path(__file__).resolve().parents[2]
OFFLINE_NOTE = (
    "2026 STANDARD 排名来自 ESPN 未发布字段（published=false），仅用于离线复核与本地演示，"
    "不得写入公开静态产物、不得冒充已发布选秀榜"
)


class PoolError(ValueError):
    """输入结构或参数校验失败。"""


def _number(value: Any) -> int | float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)) and not (isinstance(value, float) and value != value):
        return value
    return None


def _int_or_none(value: Any) -> int | None:
    number = _number(value)
    if number is None:
        return None
    if isinstance(number, float) and not number.is_integer():
        return None
    return int(number)


def _id_key(value: str) -> tuple[int, int, str]:
    try:
        return (0, int(value), "")
    except (TypeError, ValueError):
        return (1, 0, value)


def _utc_now() -> str:
    return datetime.now(tz=UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def load_players(raw: Any) -> list[Mapping[str, Any]]:
    """兼容平铺数组与 ``{"players":[{"player":{...}}]}`` 两种 ESPN 结构。"""
    items: Any = raw
    if isinstance(raw, Mapping):
        players_field = raw.get("players")
        if isinstance(players_field, list):
            items = players_field
        else:
            raise PoolError("unrecognized_raw_structure")
    if not isinstance(items, Sequence) or isinstance(items, (str, bytes)):
        raise PoolError("raw_players_not_sequence")
    players: list[Mapping[str, Any]] = []
    for item in items:
        if not isinstance(item, Mapping):
            continue
        nested = item.get("player")
        players.append(nested if isinstance(nested, Mapping) else item)
    return players


def exclusion_reason(player: Mapping[str, Any]) -> str | None:
    """返回排除原因；合格位置返回 None。教练(14)/团队 QB(15)/弃踢手(7)显式排除。"""
    pos_id = _int_or_none(player.get("defaultPositionId"))
    if pos_id is None:
        return "missing_position"
    if pos_id in ALLOWED_POSITION_IDS:
        return None
    if pos_id == 14:
        return "coach"
    if pos_id == 15:
        return "team_qb"
    if pos_id == 7:
        return "punter"
    if pos_id in (0, -1):
        return "unspecified_position"
    return f"unsupported_position_{pos_id}"


def _standard_block(player: Mapping[str, Any]) -> Mapping[str, Any] | None:
    ranks = player.get("draftRanksByRankType")
    if not isinstance(ranks, Mapping):
        return None
    standard = ranks.get("STANDARD")
    return standard if isinstance(standard, Mapping) else None


def _entity_record(player: Mapping[str, Any], season: int) -> dict[str, Any]:
    raw_id = player.get("id")
    if raw_id is None or isinstance(raw_id, bool):
        raise PoolError("missing_espn_id")
    player_id = str(int(raw_id)) if _int_or_none(raw_id) is not None else str(raw_id).strip()
    if not player_id:
        raise PoolError("missing_espn_id")
    pos_id = _int_or_none(player.get("defaultPositionId"))
    primary = canonical_position(pos_id) or ""
    is_dst = pos_id == 16
    standard = _standard_block(player)
    raw_rank = _int_or_none(standard.get("rank")) if standard is not None else None
    if raw_rank is not None and raw_rank <= 0:
        raw_rank = None
    published = bool(standard.get("published")) if standard is not None else None
    auction_value = standard.get("auctionValue") if standard is not None else None
    team_code = identity.team_code_from_pro_team_id(player.get("proTeamId")) or ""
    pro_team_id = _int_or_none(player.get("proTeamId")) or 0
    name = str(player.get("fullName") or "").strip()
    return {
        "sourcePlayerId": player_id,
        "espnId": player_id,
        "entityType": "team_entity" if is_dst else "player",
        "name": name or f"{'D/ST' if is_dst else 'Player'} {player_id}",
        "position": primary,
        "positionLabel": "D/ST" if is_dst else primary,
        "eligiblePositions": eligible_positions(player, primary),
        "eligibleSlots": [
            slot for slot in (player.get("eligibleSlots") or []) if _int_or_none(slot) is not None
        ],
        "teamAtRead": team_code,
        "proTeamId": pro_team_id,
        "defaultPositionId": int(pos_id) if pos_id is not None else None,
        "espnRawStandardRank": raw_rank,
        "displayRank": None,
        "rankStatus": "ranked" if raw_rank is not None else "unranked",
        "published": published,
        "standardAuctionValueRaw": auction_value,
        "season": season,
        "usage": "offline_only",
    }


def build_pool(
    players: Sequence[Mapping[str, Any]],
    *,
    season: int,
    source: Mapping[str, Any] | None = None,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """全量池构建：全部合格位置实体（含未排名），无 400 / 任何数量截断。"""
    if not isinstance(players, Sequence) or isinstance(players, (str, bytes)):
        raise PoolError("raw_players_not_sequence")
    reasons: Counter[str] = Counter()
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    duplicate_ids: list[str] = []
    for player in players:
        if not isinstance(player, Mapping):
            reasons["not_object"] += 1
            continue
        reason = exclusion_reason(player)
        if reason is not None:
            reasons[reason] += 1
            continue
        try:
            record = _entity_record(player, season)
        except PoolError as err:
            reasons[str(err)] += 1
            continue
        if record["espnId"] in seen:
            duplicate_ids.append(record["espnId"])
            continue
        seen.add(record["espnId"])
        rows.append(record)

    ranked = [row for row in rows if row["rankStatus"] == "ranked"]
    ranked.sort(
        key=lambda row: (
            int(row["espnRawStandardRank"]),
            _id_key(row["sourcePlayerId"]),
        )
    )
    for order, row in enumerate(ranked, start=1):
        row["displayRank"] = order
    unranked = [row for row in rows if row["rankStatus"] == "unranked"]
    unranked.sort(key=lambda row: (str(row["name"]).casefold(), _id_key(row["sourcePlayerId"])))
    ordered = [*ranked, *unranked]

    sample = next((r for r in ranked if r["eligiblePositions"].__len__() > 1), None)
    top400 = ranked[:DEFAULT_DISPLAY_LIMIT]
    rank_values = [int(row["espnRawStandardRank"]) for row in ranked]
    rank_gaps = sorted(set(range(1, max(rank_values, default=0) + 1)) - set(rank_values))
    primary_counts = Counter(row["position"] for row in ordered)
    eligible_counts: Counter[str] = Counter()
    for row in ordered:
        for pos in row["eligiblePositions"]:
            eligible_counts[pos] += 1
    group_of = {
        "QB": "offense",
        "RB": "offense",
        "WR": "offense",
        "TE": "offense",
        "K": "kicker",
        "DL": "idp",
        "LB": "idp",
        "DB": "idp",
        "DST": "dst",
    }
    group_counts: Counter[str] = Counter(group_of.get(row["position"], "other") for row in ordered)
    multi = [row for row in ordered if len(row["eligiblePositions"]) > 1]
    published_true = sum(1 for row in ranked if row["published"] is True)
    counts: dict[str, Any] = {
        "rawRows": len(players),
        "excludedRows": sum(reasons.values()),
        "eligibleRawRows": len(players) - sum(reasons.values()),
        "uniqueEntities": len(ordered),
        "duplicatesDropped": len(duplicate_ids),
        "duplicateIds": sorted(set(duplicate_ids)),
        "ranked": len(ranked),
        "unranked": len(unranked),
        "rankedPublishedTrue": published_true,
        "rankedPublishedFalse": sum(1 for row in ranked if row["published"] is False),
        "displayRankCount": len(ranked),
        "displayRankRange": [1, len(ranked)] if ranked else [],
        "rawRankRange": [min(rank_values), max(rank_values)] if rank_values else [],
        "rawRankGapCount": len(rank_gaps),
        "rawRankGapSample": rank_gaps[:13],
        "top400Entities": len(top400),
        "top400MultiPosition": sum(1 for row in top400 if len(row["eligiblePositions"]) > 1),
        "multiPositionEntities": len(multi),
        "dstEntities": sum(1 for row in ordered if row["entityType"] == "team_entity"),
        "positionCounts": {
            pos: primary_counts.get(pos, 0) for pos in GROUP_ORDER if primary_counts.get(pos)
        },
        "eligiblePositionCounts": {
            pos: eligible_counts.get(pos, 0) for pos in GROUP_ORDER if eligible_counts.get(pos)
        },
        "groupCounts": {
            key: group_counts.get(key, 0) for key in ("offense", "kicker", "idp", "dst")
        },
        "exclusionReasons": dict(sorted(reasons.items())),
        "multiPositionSample": (
            {
                "sourcePlayerId": sample["sourcePlayerId"],
                "name": sample["name"],
                "position": sample["position"],
                "eligiblePositions": sample["eligiblePositions"],
                "displayRank": sample["displayRank"],
            }
            if sample
            else None
        ),
    }
    payload: dict[str, Any] = {
        "schema": POOL_SCHEMA,
        "generatedAt": generated_at or _utc_now(),
        "season": season,
        "usage": "offline_only",
        "displayDefault": DEFAULT_DISPLAY_LIMIT,
        "displayRanges": list(DISPLAY_RANGES),
        "note": OFFLINE_NOTE,
        "source": dict(source or {}),
        "counts": counts,
        "rows": ordered,
    }
    return payload


def validate_pool_doc(doc: Mapping[str, Any]) -> list[str]:
    errors: list[str] = []
    if doc.get("schema") != POOL_SCHEMA:
        errors.append("schema_mismatch")
    if not isinstance(doc.get("season"), int) or isinstance(doc.get("season"), bool):
        errors.append("season_not_int")
    rows = doc.get("rows")
    if not isinstance(rows, list):
        return [*errors, "rows_not_list"]
    seen: set[str] = set()
    ranks: set[int] = set()
    for row in rows:
        if not isinstance(row, Mapping):
            errors.append("row_not_object")
            continue
        pid = str(row.get("sourcePlayerId") or "")
        if not pid or pid in seen:
            errors.append(f"row_duplicate_or_missing_id:{pid}")
        seen.add(pid)
        display_rank = row.get("displayRank")
        if display_rank is not None:
            if not isinstance(display_rank, int) or display_rank <= 0:
                errors.append(f"row_invalid_display_rank:{pid}")
            elif display_rank in ranks:
                errors.append(f"row_duplicate_display_rank:{display_rank}")
            else:
                ranks.add(display_rank)
    return errors


def slice_display(
    rows: Sequence[Mapping[str, Any]], range_key: str | int
) -> list[Mapping[str, Any]]:
    """按原展示排名截取范围（再做位置筛选），不重新编号；'all' 返回全部已排名。"""
    ranked = sorted(
        (row for row in rows if isinstance(row.get("displayRank"), int)),
        key=lambda row: int(row["displayRank"]),
    )
    if str(range_key).strip().lower() in ("all", "全部"):
        return ranked
    try:
        limit = int(range_key)
    except (TypeError, ValueError) as err:
        raise PoolError("invalid_range") from err
    if limit <= 0:
        raise PoolError("invalid_range")
    return [row for row in ranked if int(row["displayRank"]) <= limit]


def compare_candidate_top(
    candidate_rows: Sequence[Mapping[str, Any]],
    pool_doc: Mapping[str, Any],
    *,
    limit: int = DEFAULT_DISPLAY_LIMIT,
) -> dict[str, Any]:
    """把 WB-04B.2 候选前 400 与全量池前 400 对账（ID/原始 rank/位置/姓名）。"""
    pool_top = [
        row
        for row in (pool_doc.get("rows") or [])
        if isinstance(row.get("displayRank"), int) and row["displayRank"] <= limit
    ]
    pool_top.sort(key=lambda row: int(row["displayRank"]))
    mismatches: list[dict[str, Any]] = []
    for index, candidate in enumerate(candidate_rows[:limit]):
        expected = pool_top[index] if index < len(pool_top) else None
        if expected is None:
            mismatches.append({"order": index + 1, "reason": "missing_in_pool"})
            continue
        cand_id = str(candidate.get("espnPlayerId") or candidate.get("espnId") or "")
        checks = {
            "espnPlayerId": (cand_id, str(expected.get("sourcePlayerId") or "")),
            "espnRawStandardRank": (
                str(candidate.get("espnRawStandardRank")),
                str(expected.get("espnRawStandardRank")),
            ),
            "name": (str(candidate.get("name") or ""), str(expected.get("name") or "")),
        }
        for field, (left, right) in checks.items():
            if left != right:
                mismatches.append(
                    {"order": index + 1, "field": field, "candidate": left, "pool": right}
                )
    return {
        "compared": min(limit, len(candidate_rows)),
        "poolTopCount": len(pool_top),
        "mismatchCount": len(mismatches),
        "mismatches": mismatches[:20],
    }


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _ensure_outside_repo(path: Path) -> None:
    resolved = path.resolve()
    try:
        resolved.relative_to(REPO_ROOT)
    except ValueError:
        return
    raise PoolError("output_must_be_outside_repo")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="WB-04B.3 全量球员池构建（离线）")
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build", help="读取 ESPN 原始响应并输出全量池 JSON")
    build.add_argument("--raw", required=True, help="ESPN seasons/2026/players 原始响应 JSON")
    build.add_argument("--season", type=int, default=2026)
    build.add_argument("--out", required=True, help="输出 JSON（必须位于仓库外）")
    build.add_argument(
        "--source-meta", default=None, help="可选来源元数据 JSON（URL/抓取时间/哈希）"
    )
    build.add_argument("--fetched-at", default=None, help="可选抓取时间（ISO-8601）")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command != "build":
        return 2
    raw_path = Path(args.raw).resolve()
    raw_bytes = raw_path.read_bytes()
    raw = json.loads(raw_bytes.decode("utf-8"))
    players = load_players(raw)
    source: dict[str, Any] = {
        "url": "https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/seasons/2026/players?view=kona_player_info",
        "rawFile": raw_path.name,
        "rawSha256": sha256_bytes(raw_bytes),
        "rawBytes": len(raw_bytes),
    }
    if args.source_meta:
        meta = json.loads(Path(args.source_meta).read_text(encoding="utf-8"))
        if isinstance(meta, Mapping):
            source.update(meta)
    if args.fetched_at:
        source["fetchedAt"] = args.fetched_at
    doc = build_pool(players, season=args.season, source=source)
    out_path = Path(args.out).resolve()
    _ensure_outside_repo(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(doc, ensure_ascii=False, indent=1) + "\n"
    atomic_write(out_path, text, validate_json=True)
    print(
        json.dumps(
            {"status": "ok", "out": str(out_path), "counts": doc["counts"]}, ensure_ascii=False
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
