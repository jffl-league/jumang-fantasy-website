"""WB-04B.3.1 核心球员名单（纯计算）：保护集合、排名准入、过滤视图与门面重导出。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from src.common.time_fmt import parse_iso_utc as _parse_iso
from src.common.time_fmt import utc_now_iso as _now_iso
from src.players import base_list
from src.players.core_roster_events import (
    _slim_event,
    admit_events,
    admit_rookie_class,
    validate_events_doc,
)
from src.players.core_roster_policy import (
    CORE_FILENAME,
    CORE_PREV_FILENAME,
    CORE_SCHEMA,
    DEFAULT_POLICY,
    DEFAULT_RANK_SOURCE_MODE,
    EVENT_TYPE_REASONS,
    MAX_CORE_BYTES,
    MEMBER_KEYS,
    PLAN_TOP_LIMITS,
    PLANS,
    PROTECTED_REASONS,
    RANK_SOURCE_MODES,
    REASON_CODES,
    REASON_LABELS,
    CoreRosterError,
    _clean_id,
    _count_members,
    _hit_source_summary,
    _id_set,
    _iso_or_none,
    _max_iso,
    _member_sort_key,
    _min_iso,
    _normalize_name,
    _pool_observed_at,
    _pool_rank_map,
    _pool_row_map,
    _positive_int,
    _record_hit,
    _valid_int,
    compute_core_version,
    guard_core_roster,
    publish_authorization_problems,
    rank_source_authorization,
    resolve_policy,
    validate_core_roster,
)

__all__ = [
    "CORE_FILENAME",
    "CORE_PREV_FILENAME",
    "CORE_SCHEMA",
    "DEFAULT_POLICY",
    "DEFAULT_RANK_SOURCE_MODE",
    "EVENT_TYPE_REASONS",
    "MAX_CORE_BYTES",
    "MEMBER_KEYS",
    "PLAN_TOP_LIMITS",
    "PLANS",
    "PROTECTED_REASONS",
    "RANK_SOURCE_MODES",
    "REASON_CODES",
    "REASON_LABELS",
    "CoreRosterError",
    "_clean_id",
    "_hit_source_summary",
    "_id_set",
    "_iso_or_none",
    "_max_iso",
    "_min_iso",
    "_normalize_name",
    "_parse_iso",
    "_now_iso",
    "_positive_int",
    "_record_hit",
    "_slim_event",
    "_valid_int",
    "admit_events",
    "admit_rookie_class",
    "compute_core_roster",
    "compute_core_version",
    "filter_base_list",
    "guard_core_roster",
    "publish_authorization_problems",
    "rank_source_authorization",
    "resolve_policy",
    "validate_core_roster",
    "validate_events_doc",
]


def _evidence_flags(row: Mapping[str, Any]) -> list[str]:
    return [str(item) for item in (row.get("evidence") or []) if isinstance(item, str)]


def _row_id(row: Mapping[str, Any]) -> str:
    espn = _clean_id(row.get("espnId") or row.get("sourcePlayerId"))
    if espn:
        return espn
    return str(row.get("playerKey") or "")


def _previous_members(previous: Mapping[str, Any] | None) -> dict[str, Mapping[str, Any]]:
    if not isinstance(previous, Mapping):
        return {}
    out: dict[str, Mapping[str, Any]] = {}
    for item in previous.get("members") or []:
        if isinstance(item, Mapping):
            key = str(item.get("playerKey") or "")
            if key:
                out[key] = item
    return out


def compute_core_roster(
    base_doc: Mapping[str, Any],
    pool_doc: Mapping[str, Any] | None,
    hits: Mapping[str, Any],
    *,
    policy: Mapping[str, Any] | None = None,
    plan: str | None = None,
    previous: Mapping[str, Any] | None = None,
    performance_candidates: Sequence[Mapping[str, Any]] | None = None,
    generated_at: str | None = None,
    rank_source_mode: str | None = None,
) -> dict[str, Any]:
    """由基础名单候选行与来源命中生成核心名单文档（纯函数、确定性）。

    ``rank_source_mode`` 决定排名准入口径：
    - ``published_only``：正式发布口径，排名来源未获授权时**不**准入仅凭排名的成员；
    - ``offline_simulation``（默认）：离线复核/本地模拟口径，允许未发布排名，但产物
      ``policy.rankSource.publishable`` 为 False，不得用于正式发布。
    """
    resolved = resolve_policy({**(policy or {}), **({"plan": plan} if plan else {})})
    limit = int(resolved["topRankedLimit"])
    plan_code = resolved["plan"]
    stamp = _iso_or_none(generated_at) or _now_iso()
    season_raw = base_doc.get("season")
    season = season_raw if _valid_int(season_raw) else None
    rows = [row for row in (base_doc.get("rows") or []) if isinstance(row, Mapping)]

    mode_raw = (
        str(rank_source_mode or resolved["rankSource"].get("mode") or DEFAULT_RANK_SOURCE_MODE)
        .strip()
        .lower()
    )
    mode = mode_raw if mode_raw in RANK_SOURCE_MODES else DEFAULT_RANK_SOURCE_MODE
    rank_auth = rank_source_authorization(pool_doc)
    rank_admission_allowed = mode == "offline_simulation" or bool(rank_auth["authorized"])
    blocked_rank_ids: set[str] = set()

    ranks = _pool_rank_map(pool_doc)
    pool_row_map = _pool_row_map(pool_doc)
    ranked_ids = sorted(ranks, key=lambda pid: (ranks[pid], pid))
    top_ids = set(ranked_ids[:limit])
    pool_time = _pool_observed_at(pool_doc)

    atlas_value = hits.get("atlas")
    atlas_raw: Mapping[str, Any] = atlas_value if isinstance(atlas_value, Mapping) else {}
    atlas_ids = _id_set(atlas_raw.get("ids"))
    atlas_time = _iso_or_none(atlas_raw.get("observedAt"))
    roster_hits = [item for item in (hits.get("rosters") or []) if isinstance(item, Mapping)]
    draft_hits = [item for item in (hits.get("drafts") or []) if isinstance(item, Mapping)]
    admin_items = list(resolved["adminKeep"])
    admin_map = {item["espnId"]: item for item in admin_items}
    dst_value = hits.get("dst")
    dst_raw: Mapping[str, Any] = dst_value if isinstance(dst_value, Mapping) else {}
    dst_ids = _id_set(dst_raw.get("ids"))
    dst_time = _iso_or_none(dst_raw.get("observedAt")) or pool_time

    perf_map: dict[str, str] = {}
    perf_time = stamp
    for item in performance_candidates or []:
        if not isinstance(item, Mapping):
            continue
        pid = _clean_id(item.get("espnId") or item.get("sourcePlayerId"))
        if pid:
            perf_map[pid] = str(item.get("rule") or item.get("reason") or "perf")

    prev_map = _previous_members(previous)
    prev_by_espn: dict[str, Mapping[str, Any]] = {}
    for item in prev_map.values():
        pid = _clean_id(item.get("espnId"))
        if pid:
            prev_by_espn[pid] = item

    row_keys = {str(row.get("playerKey") or "") for row in rows}
    row_espn = {_row_id(row) for row in rows if _row_id(row)}
    members: list[dict[str, Any]] = []
    missing_protected: list[str] = []
    matched_prev_keys: set[str] = set()

    for row in rows:
        key = str(row.get("playerKey") or "")
        espn = _row_id(row)
        entity = str(row.get("entityType") or "player")
        evidence = _evidence_flags(row)
        reasons: list[str] = []
        sources: list[str] = []
        keys: list[str] = []
        times: list[str | None] = []

        is_atlas = (
            bool(row.get("atlasId")) or row.get("status") == "atlas" or "atlas_index" in evidence
        )
        if is_atlas or (espn and espn in atlas_ids):
            _record_hit(
                reasons,
                sources,
                keys,
                times,
                "atlas",
                "atlas_index",
                f"atlas:{espn or key}",
                atlas_time,
            )
        if any(
            flag in ("atlas_index", "league_roster_snapshot", "nflverse_players_parquet")
            for flag in evidence
        ):
            _record_hit(
                reasons,
                sources,
                keys,
                times,
                "legacy_base_list",
                "registry_base_list",
                f"base_registry:{key}",
                None,
            )
        for hit in roster_hits:
            hit_ids = _id_set(hit.get("ids"))
            if espn and espn in hit_ids:
                hit_id = str(hit.get("id") or "roster")
                _record_hit(
                    reasons,
                    sources,
                    keys,
                    times,
                    "roster",
                    f"league_roster:{hit_id}",
                    f"{hit_id}:{espn}",
                    _iso_or_none(hit.get("observedAt")),
                )
        for hit in draft_hits:
            hit_ids = _id_set(hit.get("ids"))
            if espn and espn in hit_ids:
                hit_id = str(hit.get("id") or "draft")
                _record_hit(
                    reasons,
                    sources,
                    keys,
                    times,
                    "draft",
                    f"draft_recap:{hit_id}",
                    f"{hit_id}:{espn}",
                    _iso_or_none(hit.get("observedAt")),
                )
        if entity == "team_entity" or (espn and espn in dst_ids):
            _record_hit(
                reasons,
                sources,
                keys,
                times,
                "dst",
                "espn_player_pool",
                f"dst:{row.get('team') or key}",
                dst_time,
            )
        if espn and espn in top_ids:
            if rank_admission_allowed:
                rank = ranks.get(espn)
                _record_hit(
                    reasons,
                    sources,
                    keys,
                    times,
                    "rank",
                    "espn_player_pool",
                    f"rank:{season or ''}:{limit}:{rank}",
                    pool_time,
                )
            else:
                blocked_rank_ids.add(espn)
        admin = admin_map.get(espn)
        if admin is not None:
            note = admin.get("note") or ""
            _record_hit(
                reasons,
                sources,
                keys,
                times,
                "admin_keep",
                "admin_keep",
                f"admin:{espn}{':' + note if note else ''}",
                _iso_or_none(hits.get("adminObservedAt")) or stamp,
            )
        if espn and espn in perf_map:
            _record_hit(
                reasons,
                sources,
                keys,
                times,
                "performance",
                "performance_candidate",
                f"perf:{perf_map[espn]}:{espn}",
                perf_time,
            )

        prev = prev_map.get(key) or (prev_by_espn.get(espn) if espn else None)
        if prev is not None:
            for code in prev.get("reasons") or []:
                if isinstance(code, str) and code:
                    if code not in reasons:
                        reasons.append(code)
            for src in prev.get("sources") or []:
                if isinstance(src, str) and src and src not in sources:
                    sources.append(src)
            for ev_key in prev.get("evidenceKeys") or []:
                if isinstance(ev_key, str) and ev_key and ev_key not in keys:
                    keys.append(ev_key)
            if prev.get("firstHitAt"):
                times.append(str(prev.get("firstHitAt")))
            if prev.get("lastHitAt"):
                times.append(str(prev.get("lastHitAt")))
            if prev.get("origin") == "dynamic" and "dynamic" not in reasons:
                reasons.append("dynamic")
            matched_prev_keys.add(key)

        if not rank_admission_allowed and "rank" in reasons:
            # 排名来源未获正式发布授权：既不新准入，也不允许沿用上一版仅凭排名的资格
            reasons = [code for code in reasons if code != "rank"]
            keys = [item for item in keys if not str(item).startswith("rank:")]
            if espn:
                blocked_rank_ids.add(espn)

        if not reasons:
            continue
        is_dynamic = prev is not None and prev.get("origin") == "dynamic" or "dynamic" in reasons
        ordered_reasons = [code for code in REASON_CODES if code in reasons] + sorted(
            code for code in reasons if code not in REASON_CODES
        )
        first_hit = _min_iso(times) or stamp
        last_hit = _max_iso(times) or first_hit
        display_rank = ranks.get(espn) if espn else None
        pool_row = pool_row_map.get(espn) if espn else None
        pool_pos = str((pool_row or {}).get("position") or "").strip().upper()
        if entity == "team_entity" or pool_pos == "DST":
            position_value = "D/ST"
        else:
            # 正式发布以 ESPN 球员池的当前位置为准；旧基础名单位置来自图鉴口径，
            # 仅作为池缺位置时的兜底（避免同一成员在保护统计与发布名单中出现位置漂移）。
            position_value = pool_pos or str(row.get("position") or "").strip().upper()
        members.append(
            {
                "playerKey": key,
                "espnId": espn,
                "entityType": entity,
                "status": str(row.get("status") or ""),
                "name": str(row.get("name") or ""),
                "position": position_value,
                "team": str(row.get("team") or ""),
                "atlasRank": row.get("atlasRank") if _valid_int(row.get("atlasRank")) else None,
                "displayRank": display_rank if _valid_int(display_rank) else None,
                "ranked": _valid_int(display_rank),
                "reasons": ordered_reasons,
                "sources": sorted(sources),
                "evidenceKeys": sorted(keys),
                "season": season,
                "firstHitAt": first_hit,
                "lastHitAt": last_hit,
                "origin": "dynamic" if is_dynamic else "rule",
            }
        )

    # 上一份有效核心名单中未出现在当前候选行里的成员：记录为保护丢失（供守卫拒写）
    previous_missing: list[str] = []
    for key, prev in prev_map.items():
        pid = _clean_id(prev.get("espnId"))
        if key not in row_keys and (not pid or pid not in row_espn):
            previous_missing.append(key or pid)

    protected_all: set[str] = set(atlas_ids) | dst_ids
    for hit in roster_hits:
        protected_all |= _id_set(hit.get("ids"))
    for hit in draft_hits:
        protected_all |= _id_set(hit.get("ids"))
    protected_all |= set(admin_map)
    protected_all |= {pid for pid, prev in prev_by_espn.items() if prev.get("origin") == "dynamic"}
    for pid in sorted(protected_all):
        if pid and pid not in row_espn:
            missing_protected.append(pid)

    members.sort(key=_member_sort_key)
    counts = _count_members(members)
    rank_only_pool = sum(
        1
        for item in members
        if item["reasons"] == ["rank"] and "rookie_class" not in item["sources"]
    )
    # 文档级可发布性：正式发布口径下不含未获授权的仅排名成员即可发布
    doc_publishable = mode == "published_only" and (
        bool(rank_auth["authorized"]) or rank_only_pool == 0
    )
    stats: dict[str, Any] = {
        "poolRows": len(rows),
        "uniquePoolIds": len(row_espn),
        "excludedRows": len(rows) - len(members),
        "rankedPool": len(ranks),
        "rankLimit": limit,
        "topRankedSelected": len(top_ids),
        "atlasIds": len(atlas_ids),
        "rosterHitIds": len({pid for hit in roster_hits for pid in _id_set(hit.get("ids"))}),
        "draftHitIds": len({pid for hit in draft_hits for pid in _id_set(hit.get("ids"))}),
        "dstIds": len([m for m in members if m["entityType"] == "team_entity"]),
        "adminKeepCount": len(admin_map),
        "performanceCandidates": len(perf_map),
        "previousMembers": len(prev_map),
        "previousMissing": sorted(previous_missing),
        "missingProtected": sorted(missing_protected),
        "duplicatesDropped": 0,
        "rankSource": rank_auth,
        "rankAdmission": {
            "mode": mode,
            "allowed": bool(rank_admission_allowed),
            "blockedMembers": len(blocked_rank_ids),
        },
    }
    doc: dict[str, Any] = {
        "schema": CORE_SCHEMA,
        "generatedAt": stamp,
        "season": season,
        "week": base_doc.get("week"),
        "weekLabel": base_doc.get("weekLabel"),
        "plan": plan_code,
        "policy": {
            "plan": plan_code,
            "topRankedLimit": limit,
            "minMembers": int(resolved["minMembers"]),
            "maxDropRatio": float(resolved["maxDropRatio"]),
            "adminKeep": [item["espnId"] for item in admin_items],
            "performanceEnabled": bool(resolved["performance"].get("enabled")),
            "simulationOnly": plan_code == "C",
            "rankSource": {
                "mode": mode,
                "authorized": bool(rank_auth["authorized"]),
                "publishable": bool(rank_auth["authorized"] and mode == "published_only"),
                "gates": dict(rank_auth["gates"]),
                "rankedRows": rank_auth["rankedRows"],
                "publishedFalseRows": rank_auth["publishedFalseRows"],
                "offlineOnlyRows": rank_auth["offlineOnlyRows"],
                "reasons": list(rank_auth["reasons"]),
                "note": (
                    "排名来源未获发布授权（G2/G3 未通过）时，仅凭排名准入的成员不得进入"
                    "正式发布名单；离线模拟产物 publishable=false，不得上线。"
                ),
            },
        },
        "counts": counts,
        "stats": stats,
        "sources": _hit_source_summary(hits, pool_doc, atlas_ids, roster_hits, draft_hits),
        "members": members,
        "dynamicEvents": list(previous.get("dynamicEvents") or [])
        if isinstance(previous, Mapping)
        else [],
        "pendingReview": list(previous.get("pendingReview") or [])
        if isinstance(previous, Mapping)
        else [],
        "publishable": doc_publishable,
        "rankOnlyPoolMembers": rank_only_pool,
    }
    doc["dataVersion"] = compute_core_version(doc)
    return doc


def filter_base_list(
    base_doc: Mapping[str, Any],
    core_doc: Mapping[str, Any],
    *,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """按核心名单过滤基础名单发布视图：行结构与白名单不变，计数与版本重算。"""
    if base_doc.get("schema") != base_list.BASE_LIST_SCHEMA:
        raise CoreRosterError("base_list_schema_mismatch")
    if core_doc.get("schema") != CORE_SCHEMA:
        raise CoreRosterError("core_roster_schema_mismatch")
    member_keys = {
        str(item.get("playerKey") or "")
        for item in (core_doc.get("members") or [])
        if isinstance(item, Mapping)
    }
    rows = [
        dict(row)
        for row in (base_doc.get("rows") or [])
        if isinstance(row, Mapping) and str(row.get("playerKey") or "") in member_keys
    ]
    counts = base_list._recount_rows(rows)
    sources = [dict(item) for item in (base_doc.get("sources") or []) if isinstance(item, Mapping)]
    sources = [item for item in sources if item.get("id") != "core_roster"]
    counts_value = core_doc.get("counts")
    core_counts: Mapping[str, Any] = counts_value if isinstance(counts_value, Mapping) else {}
    policy_value = core_doc.get("policy")
    policy: Mapping[str, Any] = policy_value if isinstance(policy_value, Mapping) else {}
    roster_source = next((s for s in sources if s.get("type") == base_list.SOURCE_ROSTER), None)
    applies = list(roster_source.get("appliesTo") or []) if roster_source else []
    applies_label = (
        str(roster_source.get("appliesToLabel") or "全部已配置联盟")
        if roster_source
        else "全部已配置联盟"
    )
    sources.append(
        {
            "id": "core_roster",
            "type": "core_roster",
            "label": "当季核心球员名单（WB-04B.3.1 精简发布视图）",
            "appliesTo": applies,
            "appliesToLabel": applies_label,
            "season": core_doc.get("season"),
            "weeks": [],
            "week": core_doc.get("week"),
            "coverage": (
                f"核心名单 {core_counts.get('members', len(rows))} 人"
                f"（有效排名 {core_counts.get('ranked', 0)} / 未排名 {core_counts.get('unranked', 0)}）"
            ),
            "observedAt": core_doc.get("generatedAt"),
            "timeNote": None,
            "note": (
                "仅发布允许展示的核心名单；全量 ESPN 原始池保留于受控后台用于身份补查与快照投影，"
                "不进入公开 JSON、浏览器索引或搜索缓存；保护对象与动态补入规则见 core-roster.json"
            ),
        }
    )
    exclusions = dict(base_doc.get("exclusions") or {})
    rank_source_value = policy.get("rankSource")
    total_rows = len([row for row in (base_doc.get("rows") or []) if isinstance(row, Mapping)])
    exclusions["coreRoster"] = {
        "schema": CORE_SCHEMA,
        "plan": core_doc.get("plan"),
        "dataVersion": core_doc.get("dataVersion"),
        "generatedAt": core_doc.get("generatedAt"),
        "publishable": bool(core_doc.get("publishable")),
        "rankSource": dict(rank_source_value) if isinstance(rank_source_value, Mapping) else None,
        "sourceRows": total_rows,
        "publishedRows": len(rows),
        "excludedRows": total_rows - len(rows),
        "counts": {
            "members": core_counts.get("members", len(rows)),
            "ranked": core_counts.get("ranked", 0),
            "unranked": core_counts.get("unranked", 0),
            "protected": core_counts.get("protected", 0),
            "rankOnly": core_counts.get("rankOnly", 0),
            "dynamic": core_counts.get("dynamic", 0),
        },
        "policy": {
            "plan": policy.get("plan"),
            "topRankedLimit": policy.get("topRankedLimit"),
        },
        "note": (
            "发布视图仅保留核心名单成员；被排除的原始池记录未被删除，仍保留在受控后台与原始归档中，"
            "可通过稳定 ESPN ID 补查或经动态准入重新进入"
        ),
    }
    payload: dict[str, Any] = {
        "schema": base_list.BASE_LIST_SCHEMA,
        "generatedAt": generated_at or base_doc.get("generatedAt"),
        "season": base_doc.get("season"),
        "week": base_doc.get("week"),
        "weekLabel": base_doc.get("weekLabel"),
        "scope": base_doc.get("scope") or "verified_identity",
        "counts": counts,
        "sources": sources,
        "exclusions": exclusions,
        "rows": rows,
    }
    payload["dataVersion"] = base_list.compute_data_version(payload)
    return payload
