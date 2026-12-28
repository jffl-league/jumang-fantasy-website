"""WB-04A 基础名单脱敏导出：图鉴球员 + 仅基础资料球员 + D/ST 团队实体（只读白名单）。

只输出已核实的公开身份与资料状态；不包含联盟成员、经理、范特西所属队、阵容槽位、
IR 归属、伤病状态、赛季得分或市场字段。默认不联网、不写数据库。
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.players import identity, registry

BASE_LIST_SCHEMA = "wb04a-base-list-1"
SOURCE_ATLAS = "atlas_index"
SOURCE_ROSTER = "league_roster_snapshot"
SOURCE_PARQUET = "nflverse_players_parquet"
SOURCE_ESPN_POOL = "espn_player_pool"
MARKET_ARCHIVE_NOTE = (
    "W13 ESPN 市场归档未纳入基础名单：不展示 ADP、持有率、拍卖价或预计得分，"
    "也不参与当前图鉴计分，不得标注为今日更新"
)


def _week_label(week: Any) -> str:
    return f"W{week}" if isinstance(week, int) and not isinstance(week, bool) else "当前周次"


ROW_WHITELIST: tuple[str, ...] = (
    "playerKey",
    "entityType",
    "status",
    "hasAtlas",
    "name",
    "position",
    "rawPosition",
    "positionMissing",
    "positionNote",
    "team",
    "teamState",
    "teamNote",
    "espnId",
    "gsisId",
    "atlasId",
    "atlasRank",
    "evidence",
)


def _now_iso() -> str:
    return datetime.now(tz=UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _source_types(node: Mapping[str, Any]) -> list[str]:
    types: set[str] = set()
    for source in node.get("sources") or []:
        text = str(source)
        if text.startswith("atlas-index"):
            types.add(SOURCE_ATLAS)
        elif text.startswith("snapshot:"):
            types.add(SOURCE_ROSTER)
        elif text == "nflverse-players-parquet":
            types.add(SOURCE_PARQUET)
    return sorted(types)


def _is_included(node: Mapping[str, Any]) -> bool:
    if node.get("entityType") == "team_entity":
        return True
    if node.get("hasAtlas"):
        return True
    return any(str(source).startswith("snapshot:") for source in (node.get("sources") or []))


def _obs_priority(observation: Mapping[str, Any]) -> int:
    source_type = str(observation.get("sourceType") or "")
    if source_type == "atlas_index":
        return 0
    if source_type == "league_roster_snapshot":
        return 1
    return 2


def _ordered_observations(node: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    observations = [item for item in (node.get("observations") or []) if isinstance(item, Mapping)]
    indexed = list(enumerate(observations))
    indexed.sort(key=lambda pair: (_obs_priority(pair[1]), pair[0]))
    return [item for _, item in indexed]


def _clean_text(value: Any) -> str:
    text = str(value or "").strip()
    return "" if text.upper() in ("NONE", "NULL", "NAN") else text


def _resolve_name(node: Mapping[str, Any]) -> str:
    for observation in _ordered_observations(node):
        name = _clean_text(observation.get("name"))
        if name:
            return name
    return str(node.get("playerKey") or "")


def _resolve_position(node: Mapping[str, Any]) -> tuple[str, str, bool, str | None]:
    if node.get("entityType") == "team_entity":
        return "D/ST", "D/ST", False, None
    ordered = _ordered_observations(node)
    atlas_obs = [item for item in ordered if item.get("sourceType") == "atlas_index"]
    snap_obs = [item for item in ordered if item.get("sourceType") == "league_roster_snapshot"]
    parquet_obs = [
        item for item in ordered if str(item.get("sourceType") or "").startswith("historical_")
    ]
    position = ""
    raw_position = ""
    if atlas_obs:
        position = _clean_text(atlas_obs[0].get("position")).upper()
        raw_position = _clean_text(atlas_obs[0].get("rawPosition")).upper() or position
    if not position:
        for observation in snap_obs:
            candidate = _clean_text(observation.get("position")).upper()
            if candidate:
                position = candidate
                raw_position = candidate
                break
    if position:
        return position, raw_position or position, False, None
    fallback = ""
    for observation in parquet_obs:
        candidate = _clean_text(observation.get("position")).upper()
        if candidate:
            fallback = candidate
            break
    return "", fallback, True, (f"nflverse 位置：{fallback}" if fallback else "未提供位置")


def _resolve_team(node: Mapping[str, Any]) -> tuple[str, str, str | None]:
    ordered = _ordered_observations(node)
    current_obs = [
        item
        for item in ordered
        if item.get("sourceType") in ("atlas_index", "league_roster_snapshot")
    ]
    parquet_obs = [
        item for item in ordered if str(item.get("sourceType") or "").startswith("historical_")
    ]
    candidates: list[str] = []
    for observation in current_obs:
        code = identity.canonical_team_code(observation.get("team"))
        if code and code not in candidates:
            candidates.append(code)
    historical: list[str] = []
    for observation in parquet_obs:
        code = identity.canonical_team_code(observation.get("team"))
        if code and code not in historical:
            historical.append(code)
    if candidates:
        primary = candidates[0]
        aliases = candidates[1:] or [code for code in historical if code != primary]
        note = f"其他来源：{'、'.join(aliases)}" if aliases else None
        return primary, "active", note
    raw_values = {_clean_text(observation.get("team")).upper() for observation in current_obs}
    fallback_note = f"nflverse 历史名录：{'、'.join(historical)}" if historical else None
    if "FA" in raw_values:
        return "", "free_agent", fallback_note
    return "", "missing", fallback_note or "名册快照未提供球队"


def _player_row(
    node: Mapping[str, Any],
    *,
    rank_by_atlas_id: Mapping[str, Any],
) -> dict[str, Any]:
    has_atlas = bool(node.get("hasAtlas"))
    atlas_id = _clean_text(node.get("atlasId")) or None
    rank = None
    if has_atlas and atlas_id:
        raw_rank = rank_by_atlas_id.get(atlas_id)
        if isinstance(raw_rank, int) and not isinstance(raw_rank, bool):
            rank = raw_rank
    position, raw_position, missing, note = _resolve_position(node)
    team, team_state, team_note = _resolve_team(node)
    return {
        "playerKey": str(node.get("playerKey") or ""),
        "entityType": "player",
        "status": "atlas" if has_atlas else "base_only",
        "hasAtlas": has_atlas,
        "name": _resolve_name(node),
        "position": position,
        "rawPosition": raw_position,
        "positionMissing": missing,
        "positionNote": note,
        "team": team,
        "teamState": team_state,
        "teamNote": team_note,
        "espnId": str(node.get("espnId") or ""),
        "gsisId": str(node.get("gsisId") or "") or None,
        "atlasId": atlas_id,
        "atlasRank": rank,
        "evidence": _source_types(node),
    }


def _team_row(node: Mapping[str, Any]) -> dict[str, Any]:
    code = (
        identity.canonical_team_code(node.get("teamCode"))
        or _clean_text(node.get("teamCode")).upper()
    )
    return {
        "playerKey": str(node.get("playerKey") or ""),
        "entityType": "team_entity",
        "status": "team_entity",
        "hasAtlas": False,
        "name": _resolve_name(node),
        "position": "D/ST",
        "rawPosition": "D/ST",
        "positionMissing": False,
        "positionNote": None,
        "team": code,
        "teamState": "active" if code else "missing",
        "teamNote": None,
        "espnId": str(node.get("espnId") if node.get("espnId") is not None else ""),
        "gsisId": None,
        "atlasId": None,
        "atlasRank": None,
        "evidence": _source_types(node),
    }


def _league_names(registry_doc: Mapping[str, Any]) -> list[str]:
    names: list[str] = []
    for snapshot in registry_doc.get("snapshots") or []:
        meta = snapshot.get("meta") or {}
        label = _clean_text(meta.get("leagueName")) or str(snapshot.get("slug") or "")
        if label:
            names.append(label)
    return names


def _range_label(weeks: Sequence[Any]) -> str:
    numeric = sorted({int(week) for week in weeks if isinstance(week, int) or str(week).isdigit()})
    if not numeric:
        return "常规赛"
    return f"W{numeric[0]}" if numeric[0] == numeric[-1] else f"W{numeric[0]}–W{numeric[-1]}"


def _build_sources(
    registry_doc: Mapping[str, Any],
    atlas: Mapping[str, Any] | None,
    season: int | None,
) -> list[dict[str, Any]]:
    slugs = [str(item.get("slug") or "") for item in registry_doc.get("snapshots") or []]
    slugs = [slug for slug in slugs if slug]
    league_names = _league_names(registry_doc)
    shared_label = " / ".join(league_names) if league_names else "全部已配置联盟"
    sources: list[dict[str, Any]] = []
    weeks = list((atlas or {}).get("weeksReg") or [])
    atlas_rows = (atlas or {}).get("rosterRowCount")
    if atlas_rows is None:
        atlas_rows = (registry_doc.get("atlas") or {}).get("rosterRowCount")
    sources.append(
        {
            "id": SOURCE_ATLAS,
            "type": SOURCE_ATLAS,
            "label": "球员图鉴索引（atlas-index.json）",
            "appliesTo": slugs,
            "appliesToLabel": shared_label,
            "season": (atlas or {}).get("season", season),
            "weeks": weeks,
            "week": None,
            "coverage": f"{_range_label(weeks)} · 图鉴 {atlas_rows or 0} 人",
            "observedAt": None,
            "timeNote": "时间未提供",
            "note": "图鉴覆盖已完赛周次统计（weeksReg）；与当前名册快照周次独立呈现、不互相替代；沿用原索引的门槛、位置与图鉴排名",
        }
    )
    for snapshot in registry_doc.get("snapshots") or []:
        if not snapshot.get("ok"):
            continue
        meta = snapshot.get("meta") or {}
        slug = str(snapshot.get("slug") or "")
        league_label = _clean_text(meta.get("leagueName")) or slug
        week = meta.get("week")
        week_label = _week_label(week)
        observed_at = meta.get("syncedAt") or None
        sources.append(
            {
                "id": f"snapshot:{slug}",
                "type": SOURCE_ROSTER,
                "label": f"{league_label} {week_label} 名册快照（league.json）",
                "appliesTo": [slug],
                "appliesToLabel": league_label,
                "season": meta.get("season"),
                "weeks": [],
                "week": week,
                "coverage": (
                    f"{week_label} · 名册快照 {meta.get('rowCount', 0)} 行"
                    f"（{meta.get('teamCount', 0)} 队，仅聚合计数）"
                ),
                "observedAt": observed_at,
                "timeNote": None if observed_at else "时间未提供",
                "note": "当前名册快照，用于确认已在联盟名册出现的身份、位置与 D/ST 团队实体；与图鉴已完赛统计独立呈现；不含经理、范特西所属队或阵容槽位",
            }
        )
    parquet = registry_doc.get("parquet") or {}
    if parquet.get("available"):
        observed_at = parquet.get("mtime") or None
        last_season_rows = parquet.get("lastSeasonRows", parquet.get("lastSeason2026Rows", 0))
        sources.append(
            {
                "id": SOURCE_PARQUET,
                "type": SOURCE_PARQUET,
                "label": "nflverse 历史球员名录（players.parquet）",
                "appliesTo": slugs,
                "appliesToLabel": "仅身份映射与缺项提示",
                "season": season,
                "weeks": [],
                "week": None,
                "coverage": (f"last_season={season} · {last_season_rows} 人（不单独成行）"),
                "observedAt": observed_at,
                "timeNote": None if observed_at else "时间未提供",
                "note": "仅用于身份映射与缺失位置提示；未将全部历史名录并入基础名单",
            }
        )
    return sources


def compute_data_version(payload: Mapping[str, Any]) -> str:
    ordered = {
        key: value for key, value in payload.items() if key not in ("generatedAt", "dataVersion")
    }
    canonical = json.dumps(ordered, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def build_base_list_from_registry(
    registry_doc: Mapping[str, Any],
    *,
    atlas: Mapping[str, Any] | None = None,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """由已构建的注册表生成基础名单文档（纯函数，便于离线单测）。"""
    rank_by_atlas_id: dict[str, Any] = {}
    for row in (atlas or {}).get("roster") or []:
        if isinstance(row, Mapping) and row.get("id"):
            rank_by_atlas_id[str(row.get("id"))] = row.get("rank")
    nodes = list((registry_doc.get("nodes") or {}).values())
    rows: list[dict[str, Any]] = []
    for node in nodes:
        if not _is_included(node):
            continue
        if node.get("entityType") == "team_entity":
            rows.append(_team_row(node))
        else:
            rows.append(_player_row(node, rank_by_atlas_id=rank_by_atlas_id))
    rows.sort(key=lambda row: (identity.normalize_name(row["name"]), str(row["playerKey"])))

    status_counts = Counter(row["status"] for row in rows)
    excluded_parquet_only = sum(
        1 for node in nodes if node.get("entityType") == "player" and not _is_included(node)
    )
    snapshot_meta = [
        item.get("meta") or {} for item in registry_doc.get("snapshots") or [] if item.get("ok")
    ]
    snapshot_weeks = {
        meta.get("week") for meta in snapshot_meta if isinstance(meta.get("week"), int)
    }
    week = next(iter(snapshot_weeks)) if len(snapshot_weeks) == 1 else None
    season = (atlas or {}).get("season")
    if season is None:
        season = (registry_doc.get("atlas") or {}).get("season")
    counts = {
        "all": len(rows),
        "atlas": status_counts.get("atlas", 0),
        "baseOnly": status_counts.get("base_only", 0),
        "dst": status_counts.get("team_entity", 0),
        "personal": status_counts.get("atlas", 0) + status_counts.get("base_only", 0),
        "missingPosition": sum(1 for row in rows if row["positionMissing"]),
        "freeAgentTeam": sum(1 for row in rows if row["teamState"] == "free_agent"),
        "missingTeam": sum(1 for row in rows if row["teamState"] == "missing"),
    }
    mapping = registry_doc.get("mapping") or {}
    exclusions = {
        "parquetOnlyNotListed": excluded_parquet_only,
        "parquetOnlyReason": (
            f"未被图鉴或任一联盟 {_week_label(week)} 名册快照观测的历史名录不并入基础名单"
        ),
        "conflictRecords": len(registry_doc.get("conflicts") or []),
        "mappingConflictCount": mapping.get("conflictCount", 0),
        "pendingRecords": len(registry_doc.get("pending") or []),
        "marketArchive": MARKET_ARCHIVE_NOTE,
        "sensitiveFieldsExcluded": [
            "manager",
            "fantasyTeam",
            "rosterSlot",
            "ir",
            "injuryStatus",
            "points",
            "projected",
        ],
    }
    payload: dict[str, Any] = {
        "schema": BASE_LIST_SCHEMA,
        "generatedAt": generated_at or _now_iso(),
        "season": season,
        "week": week,
        "weekLabel": f"W{week}" if isinstance(week, int) else None,
        "scope": "verified_identity",
        "counts": counts,
        "sources": _build_sources(registry_doc, atlas, season),
        "exclusions": exclusions,
        "rows": rows,
    }
    payload["dataVersion"] = compute_data_version(payload)
    return payload


def _recount_rows(rows: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    status = Counter(str(row.get("status") or "") for row in rows)
    return {
        "all": len(rows),
        "atlas": status.get("atlas", 0),
        "baseOnly": status.get("base_only", 0),
        "dst": status.get("team_entity", 0),
        "personal": status.get("atlas", 0) + status.get("base_only", 0),
        "missingPosition": sum(1 for row in rows if row.get("positionMissing")),
        "freeAgentTeam": sum(1 for row in rows if row.get("teamState") == "free_agent"),
        "missingTeam": sum(1 for row in rows if row.get("teamState") == "missing"),
    }


def _pool_source_entry(
    base_doc: Mapping[str, Any], pool_doc: Mapping[str, Any], added: int
) -> dict[str, Any]:
    slugs: list[str] = []
    shared_label = ""
    for source in base_doc.get("sources") or []:
        if not isinstance(source, Mapping):
            continue
        if source.get("type") == SOURCE_ROSTER:
            for slug in source.get("appliesTo") or []:
                if isinstance(slug, str) and slug and slug not in slugs:
                    slugs.append(slug)
        if not shared_label and source.get("appliesToLabel"):
            shared_label = str(source.get("appliesToLabel"))
    raw_source = pool_doc.get("source")
    pool_source: Mapping[str, Any] = raw_source if isinstance(raw_source, Mapping) else {}
    raw_counts = pool_doc.get("counts")
    counts: Mapping[str, Any] = raw_counts if isinstance(raw_counts, Mapping) else {}
    observed_at = str(pool_source.get("fetchedAt") or "").strip() or None
    entities = counts.get("uniqueEntities", len(pool_doc.get("rows") or []))
    return {
        "id": SOURCE_ESPN_POOL,
        "type": SOURCE_ESPN_POOL,
        "label": "ESPN 赛季球员池（seasons/players · 全量合格实体）",
        "appliesTo": slugs,
        "appliesToLabel": shared_label or "全部已配置联盟",
        "season": pool_doc.get("season", base_doc.get("season")),
        "weeks": [],
        "week": None,
        "coverage": f"合格实体 {entities} 人（本次补齐 {added} 人）",
        "observedAt": observed_at,
        "timeNote": None if observed_at else "时间未提供",
        "note": (
            "仅用于球员身份、位置与 NFL 球队等基础资料补齐（含未排名、新秀、无图鉴球员与 32 支 D/ST）；"
            "不展示选秀排名、ADP、参考价或成交价，也不作为图鉴入选门槛"
        ),
    }


def merge_pool_into_base_list(
    base_doc: Mapping[str, Any],
    pool_doc: Mapping[str, Any],
    *,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """把全量球员池按 ESPN ID 合并进基础名单（不按姓名猜配、不改写既有已核实行）。"""
    if base_doc.get("schema") != BASE_LIST_SCHEMA:
        raise ValueError("base_list_schema_mismatch")
    pool_schema = pool_doc.get("schema")
    if pool_schema not in (None, "wb04b3-pool-1"):
        raise ValueError("pool_schema_mismatch")
    rows = [dict(row) for row in (base_doc.get("rows") or []) if isinstance(row, Mapping)]
    by_espn: dict[str, dict[str, Any]] = {
        str(row.get("espnId")): row for row in rows if str(row.get("espnId") or "")
    }
    by_key: dict[str, dict[str, Any]] = {str(row.get("playerKey") or ""): row for row in rows}
    added = 0
    enriched = 0
    skipped: Counter[str] = Counter()
    for prow in pool_doc.get("rows") or []:
        if not isinstance(prow, Mapping):
            skipped["not_object"] += 1
            continue
        espn_id = str(prow.get("sourcePlayerId") or prow.get("espnId") or "").strip()
        if not espn_id:
            skipped["missing_id"] += 1
            continue
        existing = by_espn.get(espn_id)
        if existing is not None:
            evidence = list(existing.get("evidence") or [])
            if SOURCE_ESPN_POOL not in evidence:
                existing["evidence"] = [*evidence, SOURCE_ESPN_POOL]
                enriched += 1
            continue
        name = str(prow.get("name") or "").strip() or f"ESPN {espn_id}"
        primary = str(prow.get("position") or "").strip().upper()
        team = str(prow.get("teamAtRead") or "").strip().upper()
        entity_type = str(prow.get("entityType") or "player")
        if entity_type == "team_entity" or primary == "DST":
            if not team:
                skipped["dst_missing_team_code"] += 1
                continue
            key = f"DST:{team}"
            if key in by_key:
                existing = by_key[key]
                evidence = list(existing.get("evidence") or [])
                if SOURCE_ESPN_POOL not in evidence:
                    existing["evidence"] = [*evidence, SOURCE_ESPN_POOL]
                    enriched += 1
                if not existing.get("espnId"):
                    existing["espnId"] = espn_id
                continue
            row: dict[str, Any] = {
                "playerKey": key,
                "entityType": "team_entity",
                "status": "team_entity",
                "hasAtlas": False,
                "name": name,
                "position": "D/ST",
                "rawPosition": "D/ST",
                "positionMissing": False,
                "positionNote": None,
                "team": team,
                "teamState": "active",
                "teamNote": None,
                "espnId": espn_id,
                "gsisId": None,
                "atlasId": None,
                "atlasRank": None,
                "evidence": [SOURCE_ESPN_POOL],
            }
        else:
            key = f"espn:{espn_id}"
            if key in by_key:
                skipped["duplicate_key"] += 1
                continue
            position = primary
            missing_position = not position
            pro_team_id = prow.get("proTeamId")
            if team:
                team_state = "active"
                team_note: str | None = None
            elif pro_team_id in (0, None):
                team_state = "free_agent"
                team_note = "ESPN 未登记球队"
            else:
                team_state = "missing"
                team_note = "ESPN 球队未提供"
            row = {
                "playerKey": key,
                "entityType": "player",
                "status": "base_only",
                "hasAtlas": False,
                "name": name,
                "position": position,
                "rawPosition": position,
                "positionMissing": missing_position,
                "positionNote": "未提供位置" if missing_position else None,
                "team": team,
                "teamState": team_state,
                "teamNote": team_note,
                "espnId": espn_id,
                "gsisId": None,
                "atlasId": None,
                "atlasRank": None,
                "evidence": [SOURCE_ESPN_POOL],
            }
        rows.append(row)
        by_espn[espn_id] = row
        by_key[key] = row
        added += 1
    rows.sort(key=lambda row: (identity.normalize_name(row.get("name")), str(row.get("playerKey"))))
    pool_source_entry = _pool_source_entry(base_doc, pool_doc, added)
    sources = [
        dict(source) for source in (base_doc.get("sources") or []) if isinstance(source, Mapping)
    ]
    sources = [source for source in sources if source.get("type") != SOURCE_ESPN_POOL]
    sources.append(pool_source_entry)
    exclusions = dict(base_doc.get("exclusions") or {})
    raw_pool_counts = pool_doc.get("counts")
    pool_counts: Mapping[str, Any] = raw_pool_counts if isinstance(raw_pool_counts, Mapping) else {}
    exclusions["espnPool"] = {
        "rawRows": pool_counts.get("rawRows"),
        "excludedRows": pool_counts.get("excludedRows"),
        "exclusionReasons": pool_counts.get("exclusionReasons"),
        "uniqueEntities": pool_counts.get("uniqueEntities"),
        "rankedCount": pool_counts.get("ranked"),
        "unrankedCount": pool_counts.get("unranked"),
        "addedToBaseList": added,
        "enrichedExistingRows": enriched,
        "skipped": dict(sorted(skipped.items())),
    }
    payload: dict[str, Any] = {
        "schema": BASE_LIST_SCHEMA,
        "generatedAt": generated_at or base_doc.get("generatedAt"),
        "season": base_doc.get("season"),
        "week": base_doc.get("week"),
        "weekLabel": base_doc.get("weekLabel"),
        "scope": base_doc.get("scope") or "verified_identity",
        "counts": _recount_rows(rows),
        "sources": sources,
        "exclusions": exclusions,
        "rows": rows,
    }
    payload["dataVersion"] = compute_data_version(payload)
    return payload


def build_base_list(
    repo_root: Path | str,
    *,
    players_parquet: Path | str | None = None,
    generated_at: str | None = None,
    season: int | None = None,
    players_pool: Mapping[str, Any] | Path | str | None = None,
) -> dict[str, Any]:
    """读取本地仓库数据构建基础名单；只读、零网络。可选合并 ESPN 全量球员池。"""
    root = Path(repo_root)
    atlas = registry.load_atlas(root)
    registry_doc = registry.build_registry(
        root,
        players_parquet=Path(players_parquet) if players_parquet else None,
        season=season,
    )
    doc = build_base_list_from_registry(registry_doc, atlas=atlas, generated_at=generated_at)
    if players_pool is not None:
        pool_doc = (
            json.loads(Path(players_pool).read_text(encoding="utf-8-sig"))
            if isinstance(players_pool, (str, Path))
            else players_pool
        )
        doc = merge_pool_into_base_list(doc, pool_doc, generated_at=generated_at)
    return doc


def validate_base_list(doc: Mapping[str, Any]) -> list[str]:
    """白名单结构校验：返回问题列表（空列表表示通过）。"""
    errors: list[str] = []
    if doc.get("schema") != BASE_LIST_SCHEMA:
        errors.append("schema_mismatch")
    if not isinstance(doc.get("sources"), list) or not doc.get("sources"):
        errors.append("missing_sources")
    rows = doc.get("rows")
    if not isinstance(rows, list):
        return [*errors, "rows_not_list"]
    seen: set[str] = set()
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            errors.append(f"row_{index}_not_object")
            continue
        keys = set(row.keys())
        if keys != set(ROW_WHITELIST):
            extra = sorted(keys - set(ROW_WHITELIST))
            missing = sorted(set(ROW_WHITELIST) - keys)
            errors.append(f"row_{index}_keys_extra={extra}_missing={missing}")
        key = str(row.get("playerKey") or "")
        if not key:
            errors.append(f"row_{index}_missing_key")
        elif key in seen:
            errors.append(f"row_{index}_duplicate_key={key}")
        seen.add(key)
    return errors


def serialize_base_list(doc: Mapping[str, Any]) -> str:
    """紧凑序列化：全量池合并后仍控制在发布体积上限内（约 3.9MB / 1.1 万实体）。"""
    return json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n"
