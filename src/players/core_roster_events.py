"""WB-04B.3.1 核心名单动态补入事件与新秀批次准入（纯计算）。"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from src.common.time_fmt import utc_now_iso as _now_iso
from src.players.core_roster_policy import (
    EVENT_TYPE_REASONS,
    REASON_CODES,
    CoreRosterError,
    _clean_id,
    _count_members,
    _iso_or_none,
    _max_iso,
    _member_sort_key,
    _min_iso,
    _pool_rank_map,
    _pool_row_map,
    _positive_int,
    _valid_int,
    compute_core_version,
    validate_core_roster,
)


def _slim_event(event: Mapping[str, Any]) -> dict[str, Any]:
    fields = ("eventId", "type", "espnId", "name", "league", "team", "occurredAt", "note")
    return {field: event.get(field) for field in fields if field in event}


def admit_events(
    core_doc: Mapping[str, Any],
    events: Sequence[Mapping[str, Any]],
    *,
    season: int | None = None,
    now: str | None = None,
    pool_doc: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """动态补入：按 ESPN ID 增量并入核心名单；重复事件幂等，无法关联者入待核查清单。"""
    errors = validate_core_roster(core_doc)
    if any(
        not item.startswith(("members_empty", "counts_mismatch", "data_version_mismatch"))
        for item in errors
    ):
        raise CoreRosterError(f"core_roster_invalid:{errors[0]}")
    doc = json.loads(json.dumps(core_doc, ensure_ascii=False))
    if season is not None and _valid_int(season):
        doc["season"] = season
    stamp = _iso_or_none(now) or _now_iso()
    pool_rows = _pool_row_map(pool_doc)
    ranks = _pool_rank_map(pool_doc)
    members: list[dict[str, Any]] = list(doc.get("members") or [])
    by_key = {str(item.get("playerKey")): item for item in members}
    by_espn = {
        _clean_id(item.get("espnId")): item for item in members if _clean_id(item.get("espnId"))
    }
    event_log: list[dict[str, Any]] = list(doc.get("dynamicEvents") or [])
    known_events = {str(item.get("eventId")) for item in event_log if isinstance(item, Mapping)}
    pending: list[dict[str, Any]] = list(doc.get("pendingReview") or [])
    report: dict[str, Any] = {
        "processed": 0,
        "added": [],
        "alreadyPresent": [],
        "duplicates": [],
        "pendingReview": [],
    }
    for raw in events:
        if not isinstance(raw, Mapping):
            report["pendingReview"].append({"reason": "event_not_object", "event": None})
            continue
        report["processed"] += 1
        event_id = str(raw.get("eventId") or raw.get("id") or "").strip()
        event_type = str(raw.get("type") or raw.get("eventType") or "").strip().lower()
        espn = _clean_id(raw.get("espnId") or raw.get("playerId"))
        if not event_id:
            item = {"reason": "missing_event_id", "event": _slim_event(raw)}
            pending.append(item)
            report["pendingReview"].append(item)
            continue
        if event_type not in EVENT_TYPE_REASONS:
            item = {"reason": f"unsupported_event_type:{event_type}", "event": _slim_event(raw)}
            pending.append(item)
            report["pendingReview"].append(item)
            continue
        if event_id in known_events:
            report["duplicates"].append({"eventId": event_id, "espnId": espn})
            continue
        if not espn:
            item = {"reason": "missing_player_id", "event": _slim_event(raw)}
            pending.append(item)
            report["pendingReview"].append(item)
            known_events.add(event_id)
            continue
        occurred = _iso_or_none(raw.get("occurredAt") or raw.get("eventTime")) or stamp
        reason_code = EVENT_TYPE_REASONS[event_type]
        existing = by_espn.get(espn)
        if existing is not None:
            reasons = list(existing.get("reasons") or [])
            if reason_code not in reasons:
                reasons.append(reason_code)
            if "dynamic" not in reasons:
                reasons.append("dynamic")
            existing["reasons"] = [code for code in REASON_CODES if code in reasons] + sorted(
                code for code in reasons if code not in REASON_CODES
            )
            evidence = list(existing.get("evidenceKeys") or [])
            ev_key = f"dynamic:{event_id}"
            if ev_key not in evidence:
                evidence.append(ev_key)
            existing["evidenceKeys"] = sorted(evidence)
            first = existing.get("firstHitAt")
            existing["firstHitAt"] = _min_iso([first, occurred]) or occurred
            existing["lastHitAt"] = _max_iso([existing.get("lastHitAt"), occurred]) or occurred
            if not existing.get("origin") == "dynamic":
                existing["origin"] = "dynamic"
            event_log.append(
                {
                    "eventId": event_id,
                    "type": event_type,
                    "espnId": espn,
                    "outcome": "already_present",
                    "at": stamp,
                }
            )
            known_events.add(event_id)
            report["alreadyPresent"].append(
                {
                    "eventId": event_id,
                    "espnId": espn,
                    "name": existing.get("name"),
                    "reason": reason_code,
                }
            )
            continue
        pool_row = pool_rows.get(espn)
        if pool_row is None:
            item = {"reason": "player_not_in_pool", "event": _slim_event(raw)}
            pending.append(item)
            report["pendingReview"].append(item)
            known_events.add(event_id)
            continue
        entity = str(pool_row.get("entityType") or "player")
        team = str(pool_row.get("teamAtRead") or "").strip().upper()
        if entity == "team_entity" or str(pool_row.get("position") or "").upper() == "DST":
            key = f"DST:{team}" if team else f"espn:{espn}"
            entity = "team_entity"
            status = "team_entity"
            position = "D/ST"
        else:
            key = f"espn:{espn}"
            status = "base_only"
            position = str(pool_row.get("position") or "").strip().upper()
        if key in by_key:
            existing = by_key[key]
            report["alreadyPresent"].append(
                {
                    "eventId": event_id,
                    "espnId": espn,
                    "name": existing.get("name"),
                    "reason": reason_code,
                }
            )
            known_events.add(event_id)
            continue
        rank = ranks.get(espn)
        member = {
            "playerKey": key,
            "espnId": espn,
            "entityType": entity,
            "status": status,
            "name": str(pool_row.get("name") or raw.get("name") or f"ESPN {espn}"),
            "position": position,
            "team": team,
            "atlasRank": None,
            "displayRank": rank if _valid_int(rank) else None,
            "ranked": _valid_int(rank),
            "reasons": [code for code in REASON_CODES if code in (reason_code, "dynamic")],
            "sources": ["dynamic_event"],
            "evidenceKeys": [f"dynamic:{event_id}"],
            "season": doc.get("season"),
            "firstHitAt": occurred,
            "lastHitAt": occurred,
            "origin": "dynamic",
        }
        members.append(member)
        by_key[key] = member
        by_espn[espn] = member
        event_log.append(
            {
                "eventId": event_id,
                "type": event_type,
                "espnId": espn,
                "outcome": "added",
                "at": stamp,
            }
        )
        known_events.add(event_id)
        report["added"].append(
            {
                "eventId": event_id,
                "espnId": espn,
                "name": member["name"],
                "reason": reason_code,
                "playerKey": key,
            }
        )
    members.sort(key=_member_sort_key)
    doc["members"] = members
    doc["counts"] = _count_members(members)
    doc["dynamicEvents"] = event_log
    doc["pendingReview"] = pending
    stats = dict(doc.get("stats") or {})
    stats["previousMissing"] = []
    stats["missingProtected"] = []
    doc["stats"] = stats
    doc["updatedAt"] = stamp
    doc["dataVersion"] = compute_core_version(doc)
    if (
        not report["added"]
        and not report["alreadyPresent"]
        and not report["pendingReview"]
        and not report["duplicates"]
    ):
        doc["dataVersion"] = core_doc.get("dataVersion", doc["dataVersion"])
    report["counts"] = doc["counts"]
    report["dataVersion"] = doc["dataVersion"]
    report["pendingTotal"] = len(pending)
    return doc, report


def admit_rookie_class(
    core_doc: Mapping[str, Any],
    rookies: Sequence[Mapping[str, Any]],
    *,
    season: int,
    rank_limit: int = 500,
    now: str | None = None,
    rank_source_authorized: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """跨赛季新秀准入：把当季已验证的 Top N 排名新秀并入当季核心名单。

    仅接受带有稳定 ESPN ID、姓名、位置与有效展示排名（1..rank_limit）的球员；
    不按姓名合并，不因上一赛季核心名单过滤当季新秀；重复执行幂等。

    ``rank_source_authorized=False`` 表示当季新秀排名来源尚未取得发布授权：此时
    一律不准入，全部进入 ``pendingReview``，并在 ``policy.rankSource.rookieAuthorized``
    记录为 False（正式发布门禁会据此拒绝）。
    """
    errors = validate_core_roster(core_doc)
    if any(
        not item.startswith(("members_empty", "counts_mismatch", "data_version_mismatch"))
        for item in errors
    ):
        raise CoreRosterError(f"core_roster_invalid:{errors[0]}")
    if not _valid_int(season) or season < 1:
        raise CoreRosterError("season_invalid")
    current_season_raw = core_doc.get("season")
    current_season = current_season_raw if _valid_int(current_season_raw) else None
    if current_season is not None and season < current_season:
        raise CoreRosterError(f"season_regression:{season}<{current_season}")
    limit = _positive_int(rank_limit)
    if limit is None:
        limit = 500
    doc = json.loads(json.dumps(core_doc, ensure_ascii=False))
    stamp = _iso_or_none(now) or _now_iso()
    policy_value = doc.get("policy")
    policy_doc: dict[str, Any] = dict(policy_value) if isinstance(policy_value, Mapping) else {}
    rank_value = policy_doc.get("rankSource")
    rank_source_doc: dict[str, Any] = dict(rank_value) if isinstance(rank_value, Mapping) else {}
    rank_source_doc["rookieAuthorized"] = bool(rank_source_authorized)
    rank_source_doc["rookieSeason"] = season
    rank_source_doc["rookieRankLimit"] = limit
    policy_doc["rankSource"] = rank_source_doc
    doc["policy"] = policy_doc
    members: list[dict[str, Any]] = list(doc.get("members") or [])
    by_key = {str(item.get("playerKey")): item for item in members}
    by_espn = {
        _clean_id(item.get("espnId")): item for item in members if _clean_id(item.get("espnId"))
    }
    event_log: list[dict[str, Any]] = list(doc.get("dynamicEvents") or [])
    pending: list[dict[str, Any]] = list(doc.get("pendingReview") or [])
    report: dict[str, Any] = {
        "season": season,
        "rankLimit": limit,
        "rankSourceAuthorized": bool(rank_source_authorized),
        "added": [],
        "alreadyPresent": [],
        "skipped": [],
    }
    if not rank_source_authorized:
        for raw in rookies:
            if not isinstance(raw, Mapping):
                continue
            item = {
                "reason": "rank_source_unauthorized",
                "event": {
                    "type": "rookie_class",
                    "espnId": _clean_id(
                        raw.get("espnId") or raw.get("sourcePlayerId") or raw.get("id")
                    ),
                    "name": str(raw.get("name") or raw.get("playerName") or ""),
                    "season": season,
                },
            }
            pending.append(item)
            report["skipped"].append({**item["event"], "reason": "rank_source_unauthorized"})
        doc["pendingReview"] = pending
        doc["updatedAt"] = stamp
        doc["dataVersion"] = compute_core_version(doc)
        report["counts"] = doc.get("counts")
        report["dataVersion"] = doc["dataVersion"]
        report["pendingTotal"] = len(pending)
        return doc, report
    for raw in rookies:
        if not isinstance(raw, Mapping):
            report["skipped"].append({"reason": "rookie_not_object"})
            continue
        espn = _clean_id(raw.get("espnId") or raw.get("sourcePlayerId") or raw.get("id"))
        name = str(raw.get("name") or raw.get("playerName") or "").strip()
        position = str(raw.get("position") or "").strip().upper()
        rank_raw = raw.get("displayRank")
        rank = _positive_int(rank_raw)
        if rank is None:
            rank_raw = raw.get("rank")
            rank = _positive_int(rank_raw)
        if not espn or not espn.isdigit():
            report["skipped"].append({"espnId": espn, "reason": "invalid_player_id"})
            continue
        if not name or not position or rank is None or rank > limit:
            report["skipped"].append(
                {"espnId": espn, "name": name, "rank": rank, "reason": "rank_or_identity_invalid"}
            )
            continue
        if espn in by_espn:
            existing = by_espn[espn]
            reasons = list(existing.get("reasons") or [])
            if "rank" not in reasons:
                reasons.append("rank")
            existing["reasons"] = [code for code in REASON_CODES if code in reasons] + sorted(
                code for code in reasons if code not in REASON_CODES
            )
            report["alreadyPresent"].append({"espnId": espn, "name": existing.get("name")})
            continue
        key = f"espn:{espn}"
        if key in by_key:
            report["alreadyPresent"].append({"espnId": espn, "name": name})
            continue
        team = str(raw.get("team") or raw.get("teamAtRead") or "").strip().upper()
        member = {
            "playerKey": key,
            "espnId": espn,
            "entityType": "player",
            "status": "base_only",
            "name": name,
            "position": position,
            "team": team,
            "atlasRank": None,
            "displayRank": rank,
            "ranked": True,
            "reasons": ["rank"],
            "sources": ["rookie_class"],
            "evidenceKeys": [f"rank:{season}:{limit}:{rank}"],
            "season": season,
            "firstHitAt": stamp,
            "lastHitAt": stamp,
            "origin": "rule",
        }
        members.append(member)
        by_key[key] = member
        by_espn[espn] = member
        event_log.append(
            {
                "eventId": f"rookie:{season}:{espn}",
                "type": "rookie_class",
                "espnId": espn,
                "outcome": "added",
                "at": stamp,
            }
        )
        report["added"].append(
            {"espnId": espn, "name": name, "rank": rank, "playerKey": key, "season": season}
        )
    # 已有成员按上赛季排名准入但新赛季不再入榜时不移除（同赛季内粘性）；只推进赛季与新增
    doc["season"] = season
    members.sort(key=_member_sort_key)
    doc["members"] = members
    doc["counts"] = _count_members(members)
    doc["dynamicEvents"] = event_log
    doc["pendingReview"] = pending
    stats = dict(doc.get("stats") or {})
    stats["previousMissing"] = []
    stats["missingProtected"] = []
    doc["stats"] = stats
    doc["updatedAt"] = stamp
    doc["dataVersion"] = compute_core_version(doc)
    report["counts"] = doc["counts"]
    report["dataVersion"] = doc["dataVersion"]
    report["pendingTotal"] = len(pending)
    return doc, report


def validate_events_doc(doc: Mapping[str, Any]) -> list[str]:
    """校验外来事件文件结构：至少包含 events 列表。"""
    if not isinstance(doc, Mapping):
        return ["not_object"]
    if not isinstance(doc.get("events"), list):
        return ["events_not_list"]
    return []


if __name__ == "__main__":  # pragma: no cover - CLI 转发入口
    from src.players.core_build import main as _cli_main

    raise SystemExit(_cli_main())
