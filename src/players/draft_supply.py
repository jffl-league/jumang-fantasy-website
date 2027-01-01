"""WB-04B.4 正式 FastAPI 选秀数据只读供给：2026 复盘与 2027 快照。

约束：
- 联盟 slug 必须来自 ``config/leagues/<slug>.json`` 并通过配置解析 leagueId；未知联盟拒绝，不回落默认盟。
- 复盘只从运行时数据目录的固定文件读取（不接受客户端路径），快照只经 ``query_snapshot`` 只读查询。
- 仅输出白名单/获准展示字段：不返回 searchPool 全量、经理信息、原始 ESPN 响应、内部权限或凭据。
- 缓存按环境、联盟、赛季、文件版本 / 快照版本隔离。
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from src.common.io import sha256_text as _sha256_text
from src.players import snapshot as snapshot_mod
from src.players.draft_supply_core import (
    _ATLAS_MAP_CACHE,
    _BASE_LIST_FILE_CACHE,
    _CACHE_LOCK,
    _CORE_FILE_CACHE,
    _MAX_CACHE_ENTRIES,
    _RECAP_FILE_CACHE,
    ATLAS_REL_PATH,
    CORE_SCHEMA,
    EVENT_FIELDS,
    RECAP_SCHEMA,
    SLUG_PATTERN,
    CoreMembership,
    DraftDataError,
    UnknownLeague,
    _atlas_id_map,
    _base_list_fallback_info,
    _cache_put,
    _core_doc_info,
    _event_search_text,
    _load_json_file,
    _load_recap_source,
    _normalize_text,
    _pool_search_text,
    _public_event,
    _public_reconciliation,
    _query_tokens,
    _read_core_info,
    _tokens_match,
    load_core_members,
    resolve_core_membership,
    resolve_league,
)

RECAP_ROUTE = "/data/center/draft-recap-2026.json"
SNAPSHOT_ROUTE = "/data/center/draft-snapshot-2027.json"
SNAPSHOT_QUERY_SCHEMA = "wb04b3-snapshot-query-1"
RECAP_FILE_NAME = "draft-recap-2026.json"
CORE_FILE_NAME = "core-roster.json"
RECAP_SEASON = 2026
SNAPSHOT_SEASON = 2027
SNAPSHOT_SURFACE = "public-center"
MAX_QUERY_LENGTH = 80
MAX_SEARCH_UNSELECTED = 30

LEAGUE_FIELDS: tuple[str, ...] = (
    "leagueId",
    "name",
    "draftType",
    "teamCount",
    "rounds",
    "pickCount",
    "totalBid",
    "maxBid",
    "nonzeroBid",
    "startAtUTC",
    "completeAtUTC",
    "scheduledDateUTC",
    "scheduledDateNote",
    "timeNote",
    "overallRange",
)
SNAPSHOT_HEADER_FIELDS: tuple[str, ...] = (
    "season",
    "leagueId",
    "draftType",
    "source",
    "capturedAtUTC",
    "sourceAsOf",
    "scoringProfile",
    "budget",
    "teamCount",
    "dataBasis",
    "publishStatus",
    "recordCount",
    "marketRecordCount",
    "displayScope",
)
MARKET_FIELDS: tuple[str, ...] = ("adp", "referencePrice", "currency")
DRAFT_RESULT_FIELDS: tuple[str, ...] = (
    "sourcePlayerId",
    "teamId",
    "pickNumber",
    "round",
    "roundPickNumber",
    "overallPickNumber",
    "bidAmount",
    "isKeeper",
)

# 渲染后的响应按环境 / 联盟 / 赛季 / 版本隔离
_RECAP_PAYLOAD_CACHE: dict[tuple[Any, ...], tuple[str, str]] = {}
_SNAPSHOT_PAYLOAD_CACHE: dict[tuple[Any, ...], tuple[str, str]] = {}

__all__ = [
    "ATLAS_REL_PATH",
    "CORE_FILE_NAME",
    "CORE_SCHEMA",
    "DRAFT_RESULT_FIELDS",
    "EVENT_FIELDS",
    "LEAGUE_FIELDS",
    "MARKET_FIELDS",
    "MAX_QUERY_LENGTH",
    "MAX_SEARCH_UNSELECTED",
    "RECAP_FILE_NAME",
    "RECAP_ROUTE",
    "RECAP_SCHEMA",
    "RECAP_SEASON",
    "SLUG_PATTERN",
    "SNAPSHOT_HEADER_FIELDS",
    "SNAPSHOT_QUERY_SCHEMA",
    "SNAPSHOT_ROUTE",
    "SNAPSHOT_SEASON",
    "SNAPSHOT_SURFACE",
    "_ATLAS_MAP_CACHE",
    "_BASE_LIST_FILE_CACHE",
    "_CACHE_LOCK",
    "_CORE_FILE_CACHE",
    "_MAX_CACHE_ENTRIES",
    "_RECAP_FILE_CACHE",
    "_RECAP_PAYLOAD_CACHE",
    "_SNAPSHOT_PAYLOAD_CACHE",
    "CoreMembership",
    "DraftDataError",
    "UnknownLeague",
    "_atlas_id_map",
    "_base_list_fallback_info",
    "_cache_put",
    "_core_doc_info",
    "_event_search_text",
    "_load_json_file",
    "_load_recap_source",
    "_normalize_text",
    "_pool_search_text",
    "_public_event",
    "_public_reconciliation",
    "_query_tokens",
    "_read_core_info",
    "_tokens_match",
    "load_core_members",
    "load_recap_payload",
    "load_snapshot_payload",
    "resolve_core_membership",
    "resolve_league",
]


def _recap_unavailable(reason: str, league: str | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "schema": RECAP_SCHEMA,
        "state": "empty",
        "reason": reason,
        "season": RECAP_SEASON,
        "leagues": {},
    }
    if league is not None:
        payload["league"] = league
    return payload


def load_recap_payload(
    root: Path | str,
    *,
    draft_data_dir: Path | str | None,
    env_name: str,
    league: str | None,
    query: str | None = None,
    core_roster_path: Path | str | None = None,
    previous_core_path: Path | str | None = None,
    base_list_path: Path | str | None = None,
) -> tuple[dict[str, Any], str | None]:
    """读取并返回单个联盟的 2026 复盘（已白名单化与按需搜索）。

    核心模式（传入 ``core_roster_path``）下按 主核心名单 → 上一有效核心 → 已验证精简
    基础名单 的顺序解析成员；三者都不可用时禁用全库检索但实际选中事件照常返回，
    绝不再回落到 10,960 全量池。实际选中事件永远按真实记录返回，不因核心名单删除、
    重排或改价。
    """
    root_path = Path(root)
    slug, league_id = resolve_league(root_path, league)
    q_raw = str(query or "")
    if len(q_raw) > MAX_QUERY_LENGTH:
        raise DraftDataError("query_too_long")
    q = q_raw.strip()
    if not draft_data_dir:
        return _recap_unavailable("recap_not_provided", slug), None
    path = Path(draft_data_dir) / RECAP_FILE_NAME
    try:
        signature, source_doc, raw_sha = _load_recap_source(path)
    except FileNotFoundError:
        return _recap_unavailable("recap_not_provided", slug), None
    membership = resolve_core_membership(
        core_roster_path,
        previous_core_path=previous_core_path,
        base_list_path=base_list_path,
    )
    core_ids = membership.ids
    core_sig = membership.signature
    pool_scope = (
        "core"
        if core_ids is not None
        else ("unavailable" if membership.source != "legacy" else "legacy_pool")
    )
    cache_key = (
        str(root_path.resolve()),
        str(Path(draft_data_dir).resolve()),
        env_name,
        slug,
        signature,
        q,
        core_sig,
    )
    with _CACHE_LOCK:
        cached = _RECAP_PAYLOAD_CACHE.get(cache_key)
    if cached is not None:
        return json.loads(cached[1]), cached[0]
    raw_leagues = source_doc.get("leagues") or {}
    raw_league = raw_leagues.get(slug) if isinstance(raw_leagues, Mapping) else None
    if raw_league is None:
        payload = _recap_unavailable("league_not_in_recap", slug)
        payload["dataVersion"] = raw_sha
        return payload, raw_sha
    if str(raw_league.get("leagueId") or "") != league_id:
        raise DraftDataError("recap_league_mapping_mismatch")
    pool = source_doc.get("searchPool")
    pool_map: dict[str, Mapping[str, Any]] = {}
    pool_list = (
        [item for item in pool if isinstance(item, Mapping)] if isinstance(pool, list) else []
    )
    if core_ids is not None:
        pool_list = [
            item for item in pool_list if str(item.get("sourcePlayerId") or "").strip() in core_ids
        ]
    elif membership.source != "legacy":
        # 核心名单不可用且无精简基础名单：不得以全量池兜底公开检索
        pool_list = []
    for item in pool_list:
        pid = str(item.get("sourcePlayerId") or "").strip()
        if pid:
            pool_map[pid] = item
    pool_available = (
        isinstance(pool, list)
        and len(pool) > 0
        and (core_ids is None or len(pool_map) > 0)
        and (membership.source == "legacy" or core_ids is not None)
    )
    atlas_map = _atlas_id_map(root_path)
    raw_events = [ev for ev in (raw_league.get("events") or []) if isinstance(ev, Mapping)]
    tokens = _query_tokens(q)
    query_active = bool(tokens)
    events_all = [_public_event(ev, atlas_map=atlas_map, pool_team=pool_map) for ev in raw_events]
    if query_active:
        events_out = [ev for ev in events_all if _tokens_match(_event_search_text(ev), tokens)]
    else:
        events_out = events_all
    league_out: dict[str, Any] = {field: raw_league.get(field) for field in LEAGUE_FIELDS}
    league_out["leagueId"] = str(raw_league.get("leagueId"))
    league_out["slug"] = slug
    league_out["season"] = RECAP_SEASON
    league_out["events"] = events_out
    league_out["reconciliation"] = _public_reconciliation(raw_league.get("reconciliation"))
    raw_source = raw_league.get("source")
    if isinstance(raw_source, Mapping):
        league_out["source"] = {
            "detailSha256": raw_source.get("detailSha256"),
            "settingsSha256": raw_source.get("settingsSha256"),
        }
    payload = {
        "schema": RECAP_SCHEMA,
        "state": "ok",
        "season": RECAP_SEASON,
        "generatedAt": source_doc.get("generatedAt"),
        "dataVersion": raw_sha,
        "league": slug,
        "leagues": {slug: league_out},
    }
    core_status = membership.status()
    if core_status is not None:
        payload["coreStatus"] = core_status
    if query_active:
        drafted = {str(ev.get("espnPlayerId") or "") for ev in events_all if ev.get("espnPlayerId")}
        unselected: list[dict[str, Any]] = []
        unselected_total = 0
        if pool_available:
            for item in pool_map.values():
                pid = str(item.get("sourcePlayerId") or "")
                if pid in drafted:
                    continue
                if _tokens_match(_pool_search_text(item), tokens):
                    unselected_total += 1
                    if len(unselected) < MAX_SEARCH_UNSELECTED:
                        unselected.append(
                            {
                                "name": item.get("name"),
                                "position": item.get("position"),
                                "teamAtRead": item.get("teamAtRead"),
                            }
                        )
        payload["search"] = {
            "query": q,
            "selectedCount": len(events_out),
            "unselectedTotal": unselected_total,
            "unselected": unselected,
            "poolAvailable": pool_available,
            "scope": pool_scope,
            "poolSize": len(pool_map),
            "degraded": membership.degraded,
            "source": membership.source,
        }
    compact = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    etag = f'"{_sha256_text(compact)[:32]}"'
    _cache_put(_RECAP_PAYLOAD_CACHE, cache_key, (etag, compact))
    return payload, etag


def _filter_snapshot_header(header: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for field in SNAPSHOT_HEADER_FIELDS:
        if field not in header:
            continue
        value = header.get(field)
        if field == "source" and isinstance(value, Mapping):
            out[field] = {
                "id": value.get("id"),
                "label": value.get("label"),
                "traceable": value.get("traceable"),
            }
        elif field == "displayScope" and isinstance(value, Mapping):
            scope: dict[str, Any] = {"surfaces": value.get("surfaces")}
            if isinstance(value.get("fields"), list):
                scope["fields"] = value["fields"]
            out[field] = scope
        else:
            out[field] = value
    return out


def _allowed_market_fields(header: Mapping[str, Any]) -> set[str]:
    scope = header.get("displayScope")
    fields = scope.get("fields") if isinstance(scope, Mapping) else None
    if not isinstance(fields, list):
        return set()
    return {str(item) for item in fields if isinstance(item, str)}


def _public_snapshot_row(row: Mapping[str, Any], allowed_market: set[str]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "sourcePlayerId": row.get("sourcePlayerId"),
        "rawRank": row.get("rawRank"),
        "displayRank": row.get("displayRank"),
        "eligiblePositions": list(row.get("eligiblePositions") or []),
        "teamAtCaptured": row.get("teamAtCaptured"),
        "missingReason": row.get("missingReason"),
        "name": row.get("name"),
        "position": row.get("position"),
    }
    for field in MARKET_FIELDS:
        if field in allowed_market:
            out[field] = row.get(field)
    out["marketMissingReason"] = row.get("marketMissingReason")
    return out


def _validated_rookie_rank_ids(rows: Sequence[Mapping[str, Any]], limit: int) -> set[str]:
    """当季已验证的 Top N 排名球员：ID/姓名/位置/资格/排名均完整有效，才可自动准入。"""
    out: set[str] = set()
    for row in rows:
        rank = row.get("displayRank")
        if not isinstance(rank, int) or isinstance(rank, bool) or rank < 1 or rank > limit:
            continue
        pid = str(row.get("sourcePlayerId") or "").strip()
        name = str(row.get("name") or "").strip()
        position = str(row.get("position") or "").strip()
        eligible = row.get("eligiblePositions")
        if not pid or not name or not position:
            continue
        if not isinstance(eligible, list) or not [str(p) for p in eligible if str(p).strip()]:
            continue
        out.add(pid)
    return out


def load_snapshot_payload(
    *,
    root: Path | str,
    db_path: Path | str,
    env_name: str,
    league: str | None,
    source: str | None = None,
    scoring: str | None = None,
    core_roster_path: Path | str | None = None,
    previous_core_path: Path | str | None = None,
    base_list_path: Path | str | None = None,
) -> tuple[dict[str, Any], str | None, int]:
    """按联盟/赛季调用 query_snapshot；返回 (payload, etag, http_status)。

    核心模式下按 主核心名单 → 上一有效核心 → 已验证精简基础名单 解析成员：
    - 与快照同赛季：按核心名单投影；
    - 跨赛季（如 2026 核心过滤 2027 快照）：不得用上一年度名单排除当季已验证的
      Top N 排名新秀，按“原核心延续 ∪ 当季 Top N”自动准入投影；
    - 核心不可用且无精简基础名单：返回空行并标注降级，不暴露全量名单。
    旧调用未传 ``core_roster_path`` 时保持原有全量投影兼容。
    """
    root_path = Path(root)
    slug, league_id = resolve_league(root_path, league)
    source_id = str(source).strip() if isinstance(source, str) and source.strip() else None
    scoring_profile = str(scoring).strip() if isinstance(scoring, str) and scoring.strip() else None
    for label, value in (("source", source_id), ("scoring", scoring_profile)):
        if value is not None and (len(value) > 64 or any(ord(ch) < 32 for ch in value)):
            raise DraftDataError(f"invalid_{label}")
    membership = resolve_core_membership(
        core_roster_path,
        previous_core_path=previous_core_path,
        base_list_path=base_list_path,
    )
    core_ids = membership.ids
    core_sig = membership.signature
    result = snapshot_mod.query_snapshot(
        db_path,
        season=SNAPSHOT_SEASON,
        league_id=league_id,
        source_id=source_id,
        scoring_profile=scoring_profile,
        surface=SNAPSHOT_SURFACE,
    )
    state = result.get("state")
    if state != "ok":
        reason = str(result.get("reason") or "no_snapshot_for_query")
        if reason == "unreadable_database":
            payload = {
                "schema": SNAPSHOT_QUERY_SCHEMA,
                "state": "error",
                "reason": "snapshot_db_unreadable",
                "season": SNAPSHOT_SEASON,
                "league": slug,
                "surface": SNAPSHOT_SURFACE,
                "rows": [],
            }
            return payload, None, 503
        payload = {
            "schema": SNAPSHOT_QUERY_SCHEMA,
            "state": "empty",
            "reason": reason,
            "season": SNAPSHOT_SEASON,
            "league": slug,
            "surface": SNAPSHOT_SURFACE,
            "rows": [],
        }
        return payload, None, 200
    snapshot_id = str(result.get("snapshotId") or "")
    content_hash = str(result.get("contentHash") or "")
    if not snapshot_id or not content_hash:
        raise DraftDataError("snapshot_identity_missing")
    raw_header = result.get("header")
    header_raw: Mapping[str, Any] = raw_header if isinstance(raw_header, Mapping) else {}
    header = _filter_snapshot_header(header_raw)
    try:
        header_season = int(header_raw.get("season") or 0)
    except (TypeError, ValueError):
        header_season = 0
    # 版本/口径复核：仅返回与请求联盟、赛季、有效发布状态、展示面匹配的版本
    if (
        str(header_raw.get("leagueId")) != league_id
        or header_season != SNAPSHOT_SEASON
        or str(header_raw.get("publishStatus") or "") != "published"
    ):
        payload = {
            "schema": SNAPSHOT_QUERY_SCHEMA,
            "state": "empty",
            "reason": "snapshot_version_not_permitted",
            "season": SNAPSHOT_SEASON,
            "league": slug,
            "surface": SNAPSHOT_SURFACE,
            "rows": [],
        }
        return payload, None, 200
    allowed_market = _allowed_market_fields(header_raw)
    raw_rows = [
        _public_snapshot_row(row, allowed_market)
        for row in (result.get("rows") or [])
        if isinstance(row, Mapping)
    ]
    total_rows = len(raw_rows)
    core_status: dict[str, Any] | None = membership.status()
    cross_season = False
    if membership.source == "legacy":
        rows = raw_rows
        applied = False
    elif membership.source == "unavailable" or core_ids is None:
        rows = []
        applied = True
    else:
        cross_season = membership.season is not None and membership.season < SNAPSHOT_SEASON
        if cross_season:
            limit = membership.top_limit if membership.top_limit > 0 else 500
            rookie_ids = _validated_rookie_rank_ids(raw_rows, limit)
            effective_ids = set(core_ids) | rookie_ids
            rows = [
                row for row in raw_rows if str(row.get("sourcePlayerId") or "") in effective_ids
            ]
            if core_status is not None:
                core_status = {
                    **core_status,
                    "crossSeason": True,
                    "projectionSeason": SNAPSHOT_SEASON,
                    "rookieRankLimit": limit,
                    "rolledIn": len(rookie_ids - set(core_ids)),
                }
        else:
            rows = [row for row in raw_rows if str(row.get("sourcePlayerId") or "") in core_ids]
            if core_status is not None:
                core_status = {**core_status, "crossSeason": False}
        applied = True
    core_scope = {
        "applied": applied,
        "totalRows": total_rows,
        "visibleRows": len(rows),
        "excludedRows": total_rows - len(rows),
    }
    draft_results = []
    for item in result.get("draftResults") or []:
        if isinstance(item, Mapping):
            slim = {field: item.get(field) for field in DRAFT_RESULT_FIELDS if field in item}
            if slim:
                draft_results.append(slim)
    payload = {
        "schema": SNAPSHOT_QUERY_SCHEMA,
        "state": "ok",
        "season": SNAPSHOT_SEASON,
        "league": slug,
        "surface": SNAPSHOT_SURFACE,
        "snapshotId": snapshot_id,
        "contentHash": content_hash,
        "dataVersion": content_hash[:16],
        "header": header,
        "recordCount": int(result.get("recordCount") or 0),
        "marketRecordCount": int(result.get("marketRecordCount") or 0),
        "coreScope": core_scope,
        "rows": rows,
        "draftResults": draft_results,
    }
    if core_status is not None:
        payload["coreStatus"] = core_status
    cache_key = (
        str(root_path.resolve()),
        str(Path(db_path).resolve()),
        env_name,
        slug,
        SNAPSHOT_SEASON,
        snapshot_id,
        content_hash,
        tuple(sorted(allowed_market)),
        source_id,
        scoring_profile,
        core_sig,
    )
    with _CACHE_LOCK:
        cached = _SNAPSHOT_PAYLOAD_CACHE.get(cache_key)
    if cached is not None:
        return json.loads(cached[1]), cached[0], 200
    compact = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    etag = f'"{_sha256_text(compact)[:32]}"'
    _cache_put(_SNAPSHOT_PAYLOAD_CACHE, cache_key, (etag, compact))
    return payload, etag, 200
