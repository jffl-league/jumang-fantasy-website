"""WB-03C ESPN 市场字段离线解析（只读、脱敏、内存结果，不写库不改分）。"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from src.common.constants import POSITION_MAP, SLOT_MAP
from src.players.identity import (
    classify_espn_id,
    is_team_entity_record,
    resolve_team_entity,
    team_code_from_pro_team_id,
)
from src.players.lineup import classify_slots

SCHEMA = "wb03-market-snapshot-1"
SENSITIVE_KEYS: frozenset[str] = frozenset(
    {
        "members",
        "member",
        "owners",
        "owner",
        "primaryowner",
        "managers",
        "manager",
        "email",
        "swid",
        "espn_s2",
        "cookie",
        "cookies",
        "password",
        "token",
        "authorization",
        "acquisitiondate",
        "acquisitiontype",
        "pendingtransactionids",
        "outlooks",
        "seasonoutlook",
        "lastnewsdate",
        "lastvideodate",
    }
)
DRAFT_RANK_TYPES = ("STANDARD", "PPR", "ELIMINATION", "SUPERFLEX")


class MarketParseError(ValueError):
    """归档结构或样本不可用。"""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}:{detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _value_kind(value: Any, *, zero_kind: str = "zero") -> str:
    if value is None:
        return "missing"
    numeric = _number(value)
    if numeric is None:
        return "non_numeric"
    if numeric > 0:
        return "positive"
    if numeric == 0:
        return zero_kind
    return "negative"


def parse_ownership(ownership: Any) -> dict[str, Any]:
    raw = ownership if isinstance(ownership, Mapping) else {}
    adp_raw = raw.get("averageDraftPosition")
    auction_raw = raw.get("auctionValueAverage")
    percent_owned = raw.get("percentOwned")
    percent_started = raw.get("percentStarted")
    percent_change = raw.get("percentChange")
    adp_num = _number(adp_raw)
    return {
        "averageDraftPosition": {
            "raw": adp_raw,
            "present": "averageDraftPosition" in raw,
            "validRank": bool(adp_num is not None and adp_num > 0),
            "kind": _value_kind(adp_raw),
            "note": "非正值不作为有效顺位；不等于选秀日 ADP 或 Live Draft Trends 排名",
        },
        "auctionValueAverage": {
            "raw": auction_raw,
            "present": "auctionValueAverage" in raw,
            "kind": _value_kind(auction_raw),
            "note": "独立字段；0 暂不解读成有效报价",
        },
        "percentOwned": {
            "raw": percent_owned,
            "present": "percentOwned" in raw,
            "kind": _value_kind(percent_owned),
            "unit": "espn_raw_number",
        },
        "percentStarted": {
            "raw": percent_started,
            "present": "percentStarted" in raw,
            "kind": _value_kind(percent_started),
            "unit": "espn_raw_number",
        },
        "percentChange": {
            "raw": percent_change,
            "present": "percentChange" in raw,
            "kind": _value_kind(percent_change),
            "unit": "espn_raw_number",
            "window": "unverified",
            "note": "变化窗口未核实，不标为近七日",
        },
    }


def parse_draft_ranks(draft_ranks: Any) -> dict[str, Any]:
    raw = draft_ranks if isinstance(draft_ranks, Mapping) else {}
    out: dict[str, Any] = {}
    for rank_type, block in raw.items():
        if not isinstance(block, Mapping):
            out[str(rank_type)] = {"raw": block, "present": False}
            continue
        out[str(rank_type)] = {
            "present": True,
            "rank": block.get("rank"),
            "auctionValue": block.get("auctionValue"),
            "rankType": block.get("rankType", rank_type),
            "rankSourceId": block.get("rankSourceId"),
            "published": block.get("published"),
            "slotId": block.get("slotId"),
        }
    return {
        "types": sorted(out),
        "byType": out,
        "missingExpectedTypes": [item for item in DRAFT_RANK_TYPES if item not in out],
    }


def classify_stat_block(
    block: Mapping[str, Any], *, snapshot_season: Any, snapshot_period: Any
) -> dict[str, Any]:
    season_id = block.get("seasonId")
    period = block.get("scoringPeriodId")
    split = block.get("statSplitTypeId")
    source = block.get("statSourceId")
    source_kind = "actual" if source == 0 else ("projected" if source == 1 else "unknown")
    if season_id == snapshot_season:
        season_relation = "current"
    elif (
        isinstance(season_id, int)
        and isinstance(snapshot_season, int)
        and season_id < snapshot_season
    ):
        season_relation = "previous"
    else:
        season_relation = "other"
    if source_kind == "actual":
        if period == 0 and split == 0:
            category = "season_actual_total"
        elif isinstance(period, int) and period > 0:
            category = "weekly_actual"
        else:
            category = "actual_other_split"
    elif source_kind == "projected":
        if period == 0 and split == 0:
            category = "season_projection_split0"
        elif period == 0 and split == 2:
            category = "season_projection_split2"
        elif isinstance(period, int) and period > 0:
            category = "weekly_projection"
        else:
            category = "projection_other_split"
    else:
        category = "unknown_source"
    if season_relation == "previous":
        category = f"previous_season_{category}"
    elif season_relation == "other":
        category = f"other_season_{category}"
    if (
        source_kind == "actual"
        and period != snapshot_period
        and isinstance(period, int)
        and period > 0
        and category.startswith("weekly")
    ):
        category = f"{category}_prior_period"
    return {
        "seasonId": season_id,
        "scoringPeriodId": period,
        "statSplitTypeId": split,
        "statSourceId": source,
        "sourceKind": source_kind,
        "seasonRelation": season_relation,
        "category": category,
        "appliedTotal": block.get("appliedTotal"),
        "appliedTotalCeiling": block.get("appliedTotalCeiling"),
    }


def parse_stats(stats: Any, *, snapshot_season: Any, snapshot_period: Any) -> dict[str, Any]:
    raw = stats if isinstance(stats, Sequence) and not isinstance(stats, (str, bytes)) else []
    buckets: list[dict[str, Any]] = []
    seen: dict[tuple[Any, Any, Any, Any], int] = {}
    duplicate_keys: list[dict[str, Any]] = []
    for block in raw:
        if not isinstance(block, Mapping):
            continue
        parsed = classify_stat_block(
            block, snapshot_season=snapshot_season, snapshot_period=snapshot_period
        )
        key = (
            parsed["seasonId"],
            parsed["scoringPeriodId"],
            parsed["statSplitTypeId"],
            parsed["statSourceId"],
        )
        if key in seen:
            duplicate_keys.append(
                {
                    "key": "|".join(str(part) for part in key),
                    "firstAppliedTotal": buckets[seen[key]]["appliedTotal"],
                    "duplicateAppliedTotal": parsed["appliedTotal"],
                }
            )
            continue
        seen[key] = len(buckets)
        buckets.append(parsed)
    return {
        "buckets": buckets,
        "bucketCount": len(buckets),
        "duplicateKeys": duplicate_keys,
        "duplicateKeyCount": len(duplicate_keys),
        "note": "按原始键隔离，不叠加累计块与周分，不改写 JFFL 计分",
    }


def _parse_injury(
    player: Mapping[str, Any], entry: Mapping[str, Any], team_entity: bool
) -> dict[str, Any]:
    player_status = player.get("injuryStatus")
    entry_status = entry.get("injuryStatus")
    return {
        "playerInjuryStatus": player_status,
        "rosterEntryInjuryStatus": entry_status,
        "playerPresent": "injuryStatus" in player,
        "teamEntityMissingNotAnomaly": bool(team_entity and player_status is None),
        "note": "ESPN 球员伤病、名单槽位与 nflverse 状态为三套不同语义，分别记录",
    }


def _parse_draft_detail(doc: Mapping[str, Any]) -> dict[str, Any]:
    detail = doc.get("draftDetail")
    if not isinstance(detail, Mapping):
        return {
            "present": False,
            "drafted": None,
            "inProgress": None,
            "pickLevelAvailable": False,
            "note": "draftDetail.drafted=true 不能证明取得逐签结果",
        }
    keys = sorted(str(key) for key in detail)
    pick_keys = [key for key in keys if "pick" in key.lower() or "selection" in key.lower()]
    return {
        "present": True,
        "drafted": detail.get("drafted"),
        "inProgress": detail.get("inProgress"),
        "keys": keys,
        "pickLevelAvailable": bool(pick_keys),
        "note": "仅记录草稿状态；不包含逐签明细",
    }


def scan_sensitive_fields(value: Any, path: str = "$") -> list[str]:
    """递归检查输出是否包含禁止导出的字段键。"""
    findings: list[str] = []
    if isinstance(value, Mapping):
        for key, item in value.items():
            key_text = str(key)
            if key_text.lower() in SENSITIVE_KEYS:
                findings.append(f"{path}.{key_text}")
            findings.extend(scan_sensitive_fields(item, f"{path}.{key_text}"))
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        for index, item in enumerate(value):
            findings.extend(scan_sensitive_fields(item, f"{path}[{index}]"))
    return findings


def load_archive(path: Path | str, *, max_bytes: int = 64 * 1024 * 1024) -> Any:
    """只读加载本地归档 JSON；失败以明确原因抛出，不联网、不替换已有结果。"""
    file_path = Path(path)
    if not file_path.is_file():
        raise MarketParseError("archive_missing", file_path.name)
    try:
        size = file_path.stat().st_size
    except OSError as exc:
        raise MarketParseError("archive_unreadable", type(exc).__name__) from exc
    if size == 0:
        raise MarketParseError("archive_empty", file_path.name)
    if size > max_bytes:
        raise MarketParseError("archive_too_large", str(size))
    try:
        with file_path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except PermissionError as exc:
        raise MarketParseError("permission_denied", file_path.name) from exc
    except json.JSONDecodeError as exc:
        raise MarketParseError("invalid_json", f"line={exc.lineno}") from exc
    except OSError as exc:
        raise MarketParseError("archive_unreadable", type(exc).__name__) from exc
    if not isinstance(data, dict):
        raise MarketParseError("corrupt_structure", "root_not_object")
    return data


def parse_archive(
    doc: Any,
    *,
    source: str = "espn_raw_w13",
    source_file: str = "",
    observed_at: str | None = None,
) -> dict[str, Any]:
    """解析一份 ESPN 完整联盟响应（只提取白名单字段，不持久化）。"""
    if not isinstance(doc, Mapping):
        raise MarketParseError("corrupt_structure", "root_not_object")
    teams = doc.get("teams")
    if not isinstance(teams, list):
        raise MarketParseError("corrupt_structure", "teams_not_array")
    snapshot_season = doc.get("seasonId")
    snapshot_period = doc.get("scoringPeriodId")
    league_id = doc.get("id")
    players: list[dict[str, Any]] = []
    diagnostics: dict[str, Any] = {
        "teamsCount": len(teams),
        "rosterEntryCount": 0,
        "missingPlayerPayloadCount": 0,
        "invalidPersonalIdCount": 0,
        "duplicateRowCount": 0,
        "duplicateIds": [],
        "unknownSlots": [],
        "nesting": "teams[].roster.entries[].playerPoolEntry.player",
    }
    seen_ids: Counter[str] = Counter()
    unknown_slots: set[str] = set()
    for team in teams:
        if not isinstance(team, Mapping):
            continue
        roster = team.get("roster")
        entries: list[Any]
        if isinstance(roster, Mapping):
            raw_entries = roster.get("entries")
            entries = raw_entries if isinstance(raw_entries, list) else []
        elif isinstance(roster, list):
            entries = roster
        else:
            entries = []
        for entry in entries:
            if not isinstance(entry, Mapping):
                continue
            diagnostics["rosterEntryCount"] += 1
            pool_entry = entry.get("playerPoolEntry")
            player = pool_entry.get("player") if isinstance(pool_entry, Mapping) else None
            if not isinstance(player, Mapping):
                diagnostics["missingPlayerPayloadCount"] += 1
                continue
            raw_id = player.get("id")
            full_name = str(player.get("fullName") or "").strip()
            raw_position_id = player.get("defaultPositionId")
            position_label = (
                POSITION_MAP.get(raw_position_id, "") if isinstance(raw_position_id, int) else ""
            )
            team_entity = bool(
                player.get("defaultPositionId") == 16
                or is_team_entity_record({"name": full_name, "position": position_label})
            )
            if team_entity:
                resolved = resolve_team_entity(
                    {
                        "id": raw_id,
                        "name": full_name,
                        "position": "D/ST",
                        "proTeamId": player.get("proTeamId"),
                    }
                )
                identity_status = resolved["status"]
                espn_id: Any = (
                    resolved["originalEspnId"] if resolved["originalEspnId"] is not None else raw_id
                )
                player_key = resolved["playerKey"]
                team_code = resolved["teamCode"]
                entity_type = "team_entity"
            else:
                id_class = classify_espn_id(raw_id)
                player_key = ""
                team_code = team_code_from_pro_team_id(player.get("proTeamId")) or ""
                if id_class["status"] == "ok":
                    espn_id = id_class["espnId"]
                    identity_status = "ok"
                    player_key = f"espn:{espn_id}"
                    entity_type = "player"
                else:
                    espn_id = raw_id
                    identity_status = f"invalid_id:{id_class['reason']}"
                    entity_type = "invalid_player_id"
                    diagnostics["invalidPersonalIdCount"] += 1
            raw_slot_id = entry.get("lineupSlotId")
            slots_info = classify_slots(player.get("eligibleSlots"))
            for slot in slots_info["unknownSlots"]:
                unknown_slots.add(slot)
            if str(espn_id) in seen_ids:
                diagnostics["duplicateRowCount"] += 1
            seen_ids[str(espn_id)] += 1
            record = {
                "espnId": espn_id,
                "entityType": entity_type,
                "identityStatus": identity_status,
                "playerKey": player_key,
                "name": full_name,
                "positionId": player.get("defaultPositionId"),
                "position": (
                    "D/ST"
                    if team_entity
                    else (
                        POSITION_MAP.get(raw_position_id, "")
                        if isinstance(raw_position_id, int)
                        else ""
                    )
                ),
                "proTeamId": player.get("proTeamId"),
                "teamCode": team_code,
                "eligibleSlots": {
                    "raw": slots_info["raw"],
                    "positions": slots_info["positions"],
                    "positionGroups": slots_info["positionGroups"],
                    "teamEntitySlot": slots_info["teamEntitySlot"],
                    "lineupOnlySlots": slots_info["lineupOnlySlots"],
                    "nonPositionSlots": slots_info["nonPositionSlots"],
                    "unknownSlots": slots_info["unknownSlots"],
                    "multiPosition": slots_info["multiPosition"],
                },
                "ownership": parse_ownership(player.get("ownership")),
                "draftRanks": parse_draft_ranks(player.get("draftRanksByRankType")),
                "stats": parse_stats(
                    player.get("stats"),
                    snapshot_season=snapshot_season,
                    snapshot_period=snapshot_period,
                ),
                "injury": _parse_injury(player, entry, team_entity),
                "rosterSlot": {
                    "slotId": raw_slot_id,
                    "slot": SLOT_MAP.get(raw_slot_id) if isinstance(raw_slot_id, int) else None,
                    "status": entry.get("status"),
                },
                "nflverseStatus": None,
                "sources": {
                    "source": source,
                    "leagueId": league_id,
                    "season": snapshot_season,
                    "scoringPeriodId": snapshot_period,
                    "observedAt": observed_at,
                },
            }
            players.append(record)
    if diagnostics["rosterEntryCount"] == 0:
        raise MarketParseError("empty_sample", "zero_roster_entries")
    diagnostics["duplicateIds"] = sorted(key for key, count in seen_ids.items() if count > 1)
    diagnostics["unknownSlots"] = sorted(unknown_slots)
    parsed = {
        "schema": SCHEMA,
        "meta": {
            "source": source,
            "sourceFile": source_file,
            "leagueId": league_id,
            "season": snapshot_season,
            "scoringPeriodId": snapshot_period,
            "observedAt": observed_at,
            "observedAtNote": "归档无观测时间字段时留空，不以本机时间冒充",
            "settingsSummary": {
                "isPublic": (doc.get("settings") or {}).get("isPublic")
                if isinstance(doc.get("settings"), Mapping)
                else None,
                "draftType": ((doc.get("settings") or {}).get("draftSettings") or {}).get("type")
                if isinstance(doc.get("settings"), Mapping)
                and isinstance((doc.get("settings") or {}).get("draftSettings"), Mapping)
                else None,
                "auctionBudget": ((doc.get("settings") or {}).get("draftSettings") or {}).get(
                    "auctionBudget"
                )
                if isinstance(doc.get("settings"), Mapping)
                and isinstance((doc.get("settings") or {}).get("draftSettings"), Mapping)
                else None,
            },
            "draftDetail": _parse_draft_detail(doc),
            "diagnostics": diagnostics,
        },
        "players": players,
    }
    findings = scan_sensitive_fields(parsed)
    if findings:
        raise MarketParseError("sensitive_field_in_output", ",".join(findings[:5]))
    return parsed


def _snapshot_key(parsed: Mapping[str, Any]) -> tuple[Any, ...]:
    meta = parsed.get("meta", {})
    return (
        meta.get("source"),
        meta.get("leagueId"),
        meta.get("season"),
        meta.get("scoringPeriodId"),
    )


def _snapshot_digest(parsed: Mapping[str, Any]) -> str:
    payload = json.dumps(parsed.get("players", []), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _is_newer(incoming: Mapping[str, Any], existing: Mapping[str, Any]) -> bool:
    new_meta = incoming.get("meta", {})
    old_meta = existing.get("meta", {})
    new_obs = new_meta.get("observedAt")
    old_obs = old_meta.get("observedAt")
    if isinstance(new_obs, str) and isinstance(old_obs, str) and new_obs and old_obs:
        if new_obs != old_obs:
            return new_obs > old_obs
    new_period = new_meta.get("scoringPeriodId")
    old_period = old_meta.get("scoringPeriodId")
    if isinstance(new_period, int) and isinstance(old_period, int) and new_period != old_period:
        return new_period > old_period
    return False


def _is_stale_observed(incoming: Mapping[str, Any], existing: Mapping[str, Any]) -> bool:
    new_obs = incoming.get("meta", {}).get("observedAt")
    old_obs = existing.get("meta", {}).get("observedAt")
    if isinstance(new_obs, str) and isinstance(old_obs, str) and new_obs and old_obs:
        return new_obs < old_obs
    return False


class MarketSnapshotStore:
    """内存快照存储：同源同赛季同联盟同周幂等；旧快照不覆盖新观测。"""

    def __init__(self) -> None:
        self._snapshots: dict[tuple[Any, ...], dict[str, Any]] = {}
        self._digests: dict[tuple[Any, ...], str] = {}

    def ingest(self, parsed: Mapping[str, Any]) -> dict[str, Any]:
        key = _snapshot_key(parsed)
        digest = _snapshot_digest(parsed)
        existing = self._snapshots.get(key)
        if existing is None:
            self._snapshots[key] = dict(parsed)
            self._digests[key] = digest
            return {"status": "inserted", "key": list(key), "rows": len(parsed.get("players", []))}
        if self._digests.get(key) == digest:
            return {
                "status": "unchanged",
                "key": list(key),
                "rows": len(existing.get("players", [])),
            }
        if _is_newer(parsed, existing):
            self._snapshots[key] = dict(parsed)
            self._digests[key] = digest
            return {"status": "replaced_newer", "key": list(key)}
        if _is_stale_observed(parsed, existing):
            return {
                "status": "stale_skipped",
                "key": list(key),
                "reason": "older_observed_at_does_not_overwrite_newer",
            }
        return {
            "status": "conflict_same_period_kept_existing",
            "key": list(key),
            "reason": "same_source_league_season_period_content_differs",
        }

    def snapshots(self) -> list[dict[str, Any]]:
        return [self._snapshots[key] for key in sorted(self._snapshots, key=str)]

    def all_player_records(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for key in sorted(self._snapshots, key=str):
            rows.extend(self._snapshots[key].get("players", []))
        return rows

    def row_count(self) -> int:
        return sum(len(item.get("players", [])) for item in self._snapshots.values())


def summarize_market_snapshot(parsed: Mapping[str, Any]) -> dict[str, Any]:
    players = parsed.get("players", [])
    meta = parsed.get("meta", {})
    personal = [item for item in players if item.get("entityType") == "player"]
    team_entities = [item for item in players if item.get("entityType") == "team_entity"]
    adp_kinds = Counter(item["ownership"]["averageDraftPosition"]["kind"] for item in players)
    adp_positive = sum(
        1 for item in players if item["ownership"]["averageDraftPosition"]["validRank"]
    )
    auction_kinds = Counter(item["ownership"]["auctionValueAverage"]["kind"] for item in players)
    percent_present = {
        field: sum(1 for item in players if item["ownership"][field]["present"])
        for field in ("percentOwned", "percentStarted", "percentChange")
    }
    percent_zero = {
        field: sum(
            1
            for item in players
            if item["ownership"][field]["kind"] == "zero" and item["ownership"][field]["present"]
        )
        for field in ("percentOwned", "percentStarted", "percentChange")
    }
    rank_type_counts: Counter[str] = Counter()
    published_counts: dict[str, Counter[str]] = {
        rank_type: Counter() for rank_type in DRAFT_RANK_TYPES
    }
    rank_source_counts: dict[str, Counter[str]] = {
        rank_type: Counter() for rank_type in DRAFT_RANK_TYPES
    }
    for item in players:
        by_type = item["draftRanks"]["byType"]
        for rank_type in DRAFT_RANK_TYPES:
            block = by_type.get(rank_type)
            if block and block.get("present"):
                rank_type_counts[rank_type] += 1
                published_counts[rank_type][str(block.get("published"))] += 1
                rank_source_counts[rank_type][str(block.get("rankSourceId"))] += 1
    standard_ppr_diff = 0
    compared = 0
    for item in players:
        by_type = item["draftRanks"]["byType"]
        standard = by_type.get("STANDARD")
        ppr = by_type.get("PPR")
        if standard and ppr and standard.get("present") and ppr.get("present"):
            compared += 1
            if standard.get("auctionValue") != ppr.get("auctionValue"):
                standard_ppr_diff += 1
    stat_category_counts: Counter[str] = Counter()
    duplicate_stat_key_total = 0
    for item in personal:
        duplicate_stat_key_total += item["stats"]["duplicateKeyCount"]
        for bucket in item["stats"]["buckets"]:
            stat_category_counts[bucket["category"]] += 1
    gibbs = next((item for item in players if str(item.get("espnId")) == "4429795"), None)
    gibbs_sample = None
    if gibbs:
        standard = gibbs["draftRanks"]["byType"].get("STANDARD") or {}
        gibbs_sample = {
            "espnId": "4429795",
            "name": gibbs.get("name"),
            "averageDraftPosition": gibbs["ownership"]["averageDraftPosition"]["raw"],
            "auctionValueAverage": gibbs["ownership"]["auctionValueAverage"]["raw"],
            "standardDraftRankAuctionValue": standard.get("auctionValue"),
            "standardRank": standard.get("rank"),
            "independentFields": True,
        }
    draft_detail = meta.get("draftDetail", {})
    return {
        "schema": "wb03-market-summary-1",
        "meta": {
            "source": meta.get("source"),
            "sourceFile": meta.get("sourceFile"),
            "leagueId": meta.get("leagueId"),
            "season": meta.get("season"),
            "scoringPeriodId": meta.get("scoringPeriodId"),
            "observedAt": meta.get("observedAt"),
        },
        "counts": {
            "teams": meta.get("diagnostics", {}).get("teamsCount"),
            "rosterEntries": meta.get("diagnostics", {}).get("rosterEntryCount"),
            "teamEntities": len(team_entities),
            "personalPlayers": len(personal),
            "invalidPersonalId": meta.get("diagnostics", {}).get("invalidPersonalIdCount"),
            "missingPlayerPayload": meta.get("diagnostics", {}).get("missingPlayerPayloadCount"),
            "duplicateRows": meta.get("diagnostics", {}).get("duplicateRowCount"),
            "duplicateIds": meta.get("diagnostics", {}).get("duplicateIds"),
            "unknownSlots": meta.get("diagnostics", {}).get("unknownSlots"),
        },
        "adp": {
            "positive": adp_positive,
            "nonPositive": len(players) - adp_positive,
            "kinds": dict(sorted(adp_kinds.items())),
        },
        "auctionValueAverage": {"kinds": dict(sorted(auction_kinds.items()))},
        "draftRanks": {
            "types": list(DRAFT_RANK_TYPES),
            "typeCounts": {key: rank_type_counts[key] for key in DRAFT_RANK_TYPES},
            "published": {
                key: dict(sorted(published_counts[key].items())) for key in DRAFT_RANK_TYPES
            },
            "rankSourceIds": {
                key: dict(sorted(rank_source_counts[key].items())) for key in DRAFT_RANK_TYPES
            },
            "standardVsPprAuctionValue": {"compared": compared, "diff": standard_ppr_diff},
            "allTypesPublishedFalse": all(
                count == 0 or only_key == "False"
                for counter in published_counts.values()
                for only_key, count in counter.items()
            ),
            "note": "逐类型保留；published=false 不推断排名无效或已获公开许可；不混用各类型",
        },
        "percent": {"present": percent_present, "zero": percent_zero},
        "stats": {
            "categoryCounts": dict(sorted(stat_category_counts.items())),
            "duplicateStatKeyCount": duplicate_stat_key_total,
            "note": "赛季累计/前季/周度/实际 0/预测 1 隔离，不叠加",
        },
        "draftDetail": draft_detail,
        "sample": {"gibbs": gibbs_sample},
        "privacy": {"sensitiveFindings": 0, "exportedFields": "player_public_market_only"},
    }


def format_market_dictionary_markdown(summary: Mapping[str, Any]) -> str:
    """生成 WB-03C 字段字典与覆盖报告的静态 Markdown 片段（不含玩家明细）。"""
    counts = summary["counts"]
    adp = summary["adp"]
    auction = summary["auctionValueAverage"]["kinds"]
    ranks = summary["draftRanks"]
    gibbs = (summary.get("sample") or {}).get("gibbs") or {}
    lines = [
        "## 样本与来源",
        "",
        f"- 来源样本：`{summary['meta'].get('sourceFile')}`（`{summary['meta'].get('source')}`，"
        f"联盟 `{summary['meta'].get('leagueId')}`，赛季 {summary['meta'].get('season')}，"
        f"周次 {summary['meta'].get('scoringPeriodId')}）；观测时间："
        f"{summary['meta'].get('observedAt') or '归档未提供（留空，不以本机时间冒充）'}",
        f"- 规模：{counts['teams']} 队、{counts['rosterEntries']} 条在册记录，其中 "
        f"{counts['teamEntities']} 条 D/ST；个人球员 {counts['personalPlayers']} 条。",
        "- 原始归档仅作只读解析；真实市场明细不落库、不进 `dist/`、不提交 Git。",
        "- 观测范围：仅覆盖该归档的单一联盟、赛季与周次；不得与 W15 三盟页面数字相加或互相填充。",
        "",
        "## 字段覆盖与规则",
        "",
        "| 字段组 | 覆盖/计数 | 规则与限制 | 是否允许展示 |",
        "|---|---|---|---|",
        f"| `ownership.averageDraftPosition` | 正值 {adp['positive']}；非正值 {adp['nonPositive']}；"
        f"缺失 {adp['kinds'].get('missing', 0)} | 保留原值与原周次；非正值不作有效顺位；不充当"
        "选秀日 ADP 或 Live Draft Trends 排名 | 仅作归档参考并标注来源/周次；禁止称选秀日 ADP 或总榜排名 |",
        f"| `ownership.auctionValueAverage` | 正数 {auction.get('positive', 0)}；0 {auction.get('zero', 0)}；"
        f"缺失 {auction.get('missing', 0)} | 独立字段；区分缺失/原始 0/正数；0 不解读为有效报价 |"
        " 可展示原始值；0/缺失明确标注，不与参考价互填 |",
        f"| `draftRanksByRankType` | STANDARD/PPR/ELIMINATION/SUPERFLEX 各 {ranks['typeCounts'].get('STANDARD', 0)} 条；"
        f"published 全为 false；STANDARD 与 PPR 的 auctionValue 差异 {ranks['standardVsPprAuctionValue']['diff']}/{ranks['standardVsPprAuctionValue']['compared']} |"
        " 逐类型保留 rank/auctionValue/rankType/rankSourceId/published/slotId；禁止混用四类；"
        "published=false 不推断无效或已获许可 | 允许分类型展示参考价；未确认口径前不得选任一套作正式榜 |",
        f"| `percentOwned` / `percentStarted` / `percentChange` | 出现 {summary['percent']['present']['percentOwned']}"
        f" / {summary['percent']['present']['percentStarted']} / {summary['percent']['present']['percentChange']} 条；"
        f"真实 0：{summary['percent']['zero']['percentOwned']} / {summary['percent']['zero']['percentStarted']} /"
        f" {summary['percent']['zero']['percentChange']} | 保留原始单位与 0 值；变化窗口未核实，不标“近七日” |"
        " 持有率/首发率可展示原始数值并注单位；`percentChange` 暂不作为趋势展示 |",
        f"| `stats` | 桶类别：{', '.join(f'{k}={v}' for k, v in summary['stats']['categoryCounts'].items())}；"
        f"同键重复 {summary['stats']['duplicateStatKeyCount']} | 以 (seasonId, scoringPeriodId, statSplitTypeId, statSourceId) 隔离；"
        "实际 0 与预测 1 分开；不叠加赛季累计与周分 | 仅可原样分桶展示，预测与实际分栏；不得替代 JFFL 计分结果 |",
        "| `injuryStatus` / 名单槽位 / nflverse status | 归档仅含 ESPN 两套字段；nflverse 状态本步为 null |"
        " 三套语义分别记录；D/ST 缺球员伤病例外，不算异常 | 可展示并标注来源与语义；缺失显示为空，不推断 |",
        f"| `draftDetail` | drafted={summary['draftDetail'].get('drafted')}；"
        f"逐签结果可用={summary['draftDetail'].get('pickLevelAvailable')} | drafted=true 不能证明取得逐签结果；"
        "实际选秀记录、市场排名、ADP 分别建模 | 仅可展示草稿状态；不得展示或宣称逐签结果 |",
        "",
        "## 独立字段样例（Gibbs）",
        "",
        f"- `averageDraftPosition` = {gibbs.get('averageDraftPosition')}；"
        f"`auctionValueAverage` = {gibbs.get('auctionValueAverage')}；"
        f"`STANDARD.auctionValue` = {gibbs.get('standardDraftRankAuctionValue')}（各自独立，不互相填充）。",
        "",
        "## 待确认项",
        "",
        "- 归档缺失观测时间：需在后续归档/存储中记录抓取时间与来源版本，当前留空。",
        "- `percentChange` 的单位与统计窗口未核实，暂不标“近七日”。",
        "- `published=false` 与 `rankSourceId=0` 的业务含义未公开确认，不推断排名无效或授权状态。",
        "- `draftRanksByRankType` 四类口径的正式展示用途与优先级未确认，禁止混用。",
        "- `auctionValueAverage` 的币种/预算口径及是否随联盟设置变化未确认。",
        "- 同周多次观测的保留粒度与旧观测展示策略待负责人确认（建议 append-only，展示默认取最新完整观测）。",
        "",
        "## 数据缺失与异常处理",
        "",
        "- 缺归档、空样本、损坏、无权限：命令行清楚标记并退出，失败不覆盖已有有效输出；原图鉴保持可用。",
        "- 同源重复导入不增行；晚到旧周快照不覆盖新观测；不同赛季/联盟/周次按快照键隔离。",
        "- 未知槽位保留原始值并计数；非法个人 ID 单独诊断；隐私白名单扫描必须为 0 命中。",
    ]
    return "\n".join(lines) + "\n"
