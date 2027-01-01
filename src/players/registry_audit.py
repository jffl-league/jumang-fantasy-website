"""WB-03A/03C 离线球员注册表审计与快照导出辅助（纯函数）。"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from src.players.identity import (
    classify_espn_id,
    is_team_entity_record,
    public_identity,
    resolve_espn_id,
    team_compare_kind,
)

THRESHOLD_UNVERIFIED_TEXT = "未入图鉴，具体门槛待核实"


def audit_snapshot_alignment(
    index: Mapping[str, Any], snapshots: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """用 Python 身份规则复算 WB-02 口径（旧统计不被改写，供 03-02 对照）。"""
    status_counts = {"team_entity": 0, "invalid_id": 0, "conflict": 0, "unmatched": 0, "linked": 0}
    valid_ids: set[str] = set()
    linked_atlas_ids: set[str] = set()
    unmatched_rows: list[dict[str, Any]] = []
    total_rows = 0
    for snapshot in snapshots:
        if not snapshot.get("ok"):
            continue
        meta = snapshot.get("meta", {})
        for row in snapshot.get("rows", []):
            total_rows += 1
            if is_team_entity_record({"name": row.get("name"), "position": row.get("position")}):
                status_counts["team_entity"] += 1
                continue
            espn_class = classify_espn_id(row.get("id"))
            if espn_class["status"] != "ok":
                status_counts["invalid_id"] += 1
                continue
            espn_id = espn_class["espnId"]
            valid_ids.add(espn_id)
            result = resolve_espn_id(
                index,
                row.get("id"),
                {"team": row.get("nflTeam") or None, "name": row.get("name") or None},
            )
            if result["status"] == "resolved":
                status_counts["linked"] += 1
                if result.get("atlasId"):
                    linked_atlas_ids.add(result["atlasId"])
            elif result["status"] == "not_found":
                status_counts["unmatched"] += 1
                unmatched_rows.append(
                    {
                        "league": snapshot["slug"],
                        "espnId": espn_id,
                        "name": row.get("name", ""),
                        "position": row.get("position"),
                        "team": row.get("nflTeam"),
                        "slot": row.get("slot"),
                        "injuryStatus": row.get("injuryStatus"),
                        "season": meta.get("season"),
                        "week": meta.get("week"),
                    }
                )
            else:
                status_counts["conflict"] += 1
    return {
        "rowCount": total_rows,
        "statusCounts": status_counts,
        "uniqueValidEspnIdCount": len(valid_ids),
        "uniqueLinkedAtlasIdCount": len(linked_atlas_ids),
        "unmatchedRows": unmatched_rows,
    }


def _snapshot_rows_by_espn(registry: Mapping[str, Any]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for snapshot in registry["_snapshots_raw"]:
        if not snapshot.get("ok"):
            continue
        meta = snapshot.get("meta", {})
        for row in snapshot.get("rows", []):
            if is_team_entity_record({"name": row.get("name"), "position": row.get("position")}):
                continue
            espn_class = classify_espn_id(row.get("id"))
            if espn_class["status"] != "ok":
                continue
            grouped.setdefault(espn_class["espnId"], []).append(
                {
                    "league": snapshot["slug"],
                    "season": meta.get("season"),
                    "week": meta.get("week"),
                    "syncedAt": meta.get("syncedAt"),
                    "name": row.get("name", ""),
                    "position": row.get("position"),
                    "nflTeam": row.get("nflTeam"),
                    "slot": row.get("slot"),
                    "slotId": row.get("slotId"),
                    "group": row.get("group"),
                    "injuryStatus": row.get("injuryStatus"),
                    "projected": row.get("projected"),
                }
            )
    return grouped


def audit_unmatched_players(registry: Mapping[str, Any]) -> dict[str, Any]:
    """对三盟快照未关联图鉴的个人 ESPN ID 去重复核，输出基础身份与缺失证据。"""
    alignment = audit_snapshot_alignment(registry["index"], registry["_snapshots_raw"])
    grouped = _snapshot_rows_by_espn(registry)
    parquet_by_espn = dict(registry.get("_parquet_all_by_espn", {}))
    nodes_by_espn = {
        node["espnId"]: node
        for node in registry["nodes"].values()
        if node["entityType"] == "player" and node["espnId"]
    }
    records: list[dict[str, Any]] = []
    unmatched_ids = sorted(
        {row["espnId"] for row in alignment["unmatchedRows"]}, key=lambda value: int(value)
    )
    season_tag = (
        str(registry.get("season")) if isinstance(registry.get("season"), int) else "current"
    )
    for espn_id in unmatched_ids:
        rows = grouped.get(espn_id, [])
        node = nodes_by_espn.get(espn_id)
        parquet_player = parquet_by_espn.get(espn_id)
        source_positions = sorted(
            {str(row["position"]).strip() for row in rows if row.get("position") not in (None, "")}
        )
        missing_position_rows = sum(1 for row in rows if row.get("position") in (None, ""))
        raw_teams = []
        for row in rows:
            raw_team = row.get("nflTeam")
            if raw_team not in raw_teams:
                raw_teams.append(raw_team)
        nflverse_team = parquet_player["latestTeam"] if parquet_player else ""
        has_missing_team = any(raw_team in (None, "") for raw_team in raw_teams)
        has_fa_team = any(str(raw_team).upper() == "FA" for raw_team in raw_teams)
        non_missing_team = next(
            (team for team in raw_teams if team not in (None, "") and str(team).upper() != "FA"),
            None,
        )
        if has_missing_team and has_fa_team:
            team_comparison = "free_agent_and_source_missing"
        elif has_missing_team:
            team_comparison = "source_missing"
        elif has_fa_team:
            team_comparison = "free_agent"
        elif non_missing_team is not None:
            relation = team_compare_kind(non_missing_team, nflverse_team)
            team_comparison = {"same": "same", "alias": "alias", "changed": "changed"}.get(
                relation, "missing"
            )
        else:
            team_comparison = "missing"
        injury_statuses = sorted(
            {str(row["injuryStatus"]) for row in rows if row.get("injuryStatus") not in (None, "")}
        )
        slots = sorted({str(row["slot"]) for row in rows if row.get("slot") not in (None, "")})
        has_ir = any(
            str(row.get("injuryStatus") or "").upper() == "INJURY_RESERVE"
            or str(row.get("slot") or "").upper() == "IR"
            for row in rows
        )
        team_states = []
        for raw_team in raw_teams:
            if raw_team in (None, ""):
                team_states.append("missing")
            elif str(raw_team).upper() == "FA":
                team_states.append("free_agent")
            else:
                team_states.append(f"team:{raw_team}")
        if has_ir:
            missing_reason = "ir_or_injury_reserve_metadata"
        elif team_comparison in ("free_agent", "source_missing"):
            missing_reason = "free_agent_or_missing_team_metadata"
        else:
            missing_reason = "active_roster_metadata_only"
        source_difference_note = ""
        defense_slots = [
            slot for slot in slots if slot in ("DL", "DE", "DT", "LB", "DB", "CB", "S")
        ]
        if missing_position_rows:
            source_difference_note = f"sourcePositionMissing rows={missing_position_rows}"
        elif defense_slots or (
            parquet_player
            and source_positions
            and parquet_player["position"]
            and parquet_player["position"] not in source_positions
        ):
            parts = []
            if parquet_player:
                parts.append(
                    "nflverse="
                    f"{parquet_player['position']}/{parquet_player['positionGroup']}/"
                    f"ngs={parquet_player['ngsPosition'] or '-'}"
                    f"(normalized={parquet_player['normalizedAtlasPosition'] or '-'})"
                )
            if source_positions:
                parts.append(f"espnSourcePositions={','.join(source_positions)}")
            if defense_slots:
                parts.append(f"sourceSlots={','.join(defense_slots)}")
            source_difference_note = "; ".join(parts)
        if node:
            association_status = "base_identity_only"
        elif any(str(item.get("espnId", "")) == espn_id for item in registry["conflicts"]):
            association_status = "conflict"
        else:
            association_status = "pending_review"
        records.append(
            {
                "espnId": espn_id,
                "name": rows[0]["name"] if rows else (parquet_player or {}).get("name", ""),
                "gsisId": (node or {}).get("gsisId") or "",
                "playerKey": (node or {}).get("playerKey") or "",
                "associationStatus": association_status,
                "atlasHas": bool(node and node.get("hasAtlas")),
                "atlasRank": None,
                "atlasTotal": None,
                "sourceLeagues": sorted({row["league"] for row in rows}),
                "rowCount": len(rows),
                "sourcePositions": source_positions,
                "missingPosition": missing_position_rows > 0,
                "missingPositionRowCount": missing_position_rows,
                "nflversePosition": (parquet_player or {}).get("position", ""),
                "nflversePositionGroup": (parquet_player or {}).get("positionGroup", ""),
                "ngsPosition": (parquet_player or {}).get("ngsPosition", ""),
                "nflverseNormalizedPosition": (parquet_player or {}).get(
                    "normalizedAtlasPosition", ""
                ),
                "nflverseStatus": (parquet_player or {}).get("status", ""),
                "sourceTeamValues": raw_teams,
                "sourceTeamStates": team_states,
                "nflverseLatestTeam": nflverse_team,
                "teamComparison": team_comparison,
                "injuryStatuses": injury_statuses,
                "slots": slots,
                "hasIrEvidence": has_ir,
                "missingReasonEvidence": missing_reason,
                "thresholdStatus": THRESHOLD_UNVERIFIED_TEXT,
                "thresholdMissingData": [
                    f"stats_player_week_{season_tag}.parquet",
                    f"snap_counts_{season_tag}.parquet",
                ],
                "evidenceLevel": "metadata_only_threshold_unverified",
                "sourceDifferenceNote": source_difference_note,
                "atlasId": (node or {}).get("atlasId", ""),
                "aliases": list((node or {}).get("aliases", [])),
                "sources": sorted(node.get("sources", [])) if node else [],
                "thresholdNote": "缺周度统计与 snap_counts，具体门槛差额未计算",
            }
        )
    return {
        "schema": "wb03-unmatched-audit-1",
        "legacyAlignment": {
            "rowCount": alignment["rowCount"],
            "statusCounts": alignment["statusCounts"],
            "uniqueValidEspnIdCount": alignment["uniqueValidEspnIdCount"],
            "uniqueLinkedAtlasIdCount": alignment["uniqueLinkedAtlasIdCount"],
            "unmatchedRowCount": len(alignment["unmatchedRows"]),
        },
        "uniqueUnmatchedPlayerCount": len(records),
        "records": records,
        "byEspnId": {record["espnId"]: record for record in records},
        "notes": [
            "未关联图鉴不等于缺少身份；20 人全部具备基础身份",
            f"hasAtlas 仅依据 {season_tag} 图鉴名录关联，不从 GSIS 推断",
            "缺周度统计与 snap_counts：未入图鉴，具体门槛待核实",
        ],
    }


def summarize_registry(registry: Mapping[str, Any]) -> dict[str, Any]:
    nodes = list(registry["nodes"].values())
    players = [node for node in nodes if node["entityType"] == "player"]
    team_entities = [node for node in nodes if node["entityType"] == "team_entity"]
    has_atlas = [node for node in players if node["hasAtlas"]]
    base_only = [node for node in players if not node["hasAtlas"]]
    observation_counts: Counter[str] = Counter()
    for node in nodes:
        for observation in node["observations"]:
            observation_counts[observation["source"]] += 1
    return {
        "schema": "wb03-registry-summary-1",
        "atlasRowCount": registry["atlas"]["rosterRowCount"],
        "atlasConflictCount": registry["index"]["diagnostics"]["conflictCount"],
        "parquet": dict(registry["parquet"]),
        "snapshots": registry["snapshots"],
        "totalNodes": len(nodes),
        "personalNodes": len(players),
        "hasAtlasNodes": len(has_atlas),
        "baseOnlyNodes": len(base_only),
        "teamEntityNodes": len(team_entities),
        "teamEntityKeys": sorted(node["playerKey"] for node in team_entities),
        "pendingRecords": len(registry["pending"]),
        "conflictRecords": len(registry["conflicts"]),
        "mappingConflictCount": registry["mapping"]["conflictCount"],
        "aliasCount": len(registry["aliasIndex"]),
        "observationsBySource": dict(sorted(observation_counts.items())),
        "nodeKeyKinds": dict(Counter(node["keyKind"] for node in nodes)),
    }


def format_unmatched_csv(records: Sequence[Mapping[str, Any]]) -> str:
    columns = [
        "espn_id",
        "player_name",
        "gsis_id",
        "player_key",
        "atlas_has",
        "association_status",
        "source_leagues",
        "row_count",
        "source_positions",
        "missing_position",
        "nflverse_position",
        "nflverse_position_group",
        "ngs_position",
        "nflverse_status",
        "espn_source_team_values",
        "espn_team_states",
        "nflverse_latest_team",
        "team_comparison",
        "injury_statuses",
        "slots",
        "missing_reason_evidence",
        "threshold_status",
        "evidence_level",
    ]

    def cell(value: Any) -> str:
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, (list, tuple)):
            text = "|".join("<missing>" if item in (None, "") else str(item) for item in value)
        elif value is None:
            text = ""
        else:
            text = str(value)
        return (
            f'"{text.replace(chr(34), chr(34) * 2)}"'
            if any(ch in text for ch in ',"\r\n')
            else text
        )

    lines = [",".join(columns)]
    for record in records:
        row = {
            "espn_id": record["espnId"],
            "player_name": record["name"],
            "gsis_id": record["gsisId"],
            "player_key": record["playerKey"],
            "atlas_has": record["atlasHas"],
            "association_status": record["associationStatus"],
            "source_leagues": record["sourceLeagues"],
            "row_count": record["rowCount"],
            "source_positions": record["sourcePositions"],
            "missing_position": record["missingPosition"],
            "nflverse_position": record["nflversePosition"],
            "nflverse_position_group": record["nflversePositionGroup"],
            "ngs_position": record["ngsPosition"],
            "nflverse_status": record["nflverseStatus"],
            "espn_source_team_values": record["sourceTeamValues"],
            "espn_team_states": record["sourceTeamStates"],
            "nflverse_latest_team": record["nflverseLatestTeam"],
            "team_comparison": record["teamComparison"],
            "injury_statuses": record["injuryStatuses"],
            "slots": record["slots"],
            "missing_reason_evidence": record["missingReasonEvidence"],
            "threshold_status": record["thresholdStatus"],
            "evidence_level": record["evidenceLevel"],
        }
        lines.append(",".join(cell(row[column]) for column in columns))
    return "\r\n".join(lines) + "\r\n"


def public_identity_snapshot(registry: Mapping[str, Any], atlas_id: str) -> dict[str, Any] | None:
    """给诊断与报告复用：返回冻结图鉴中某人的公开身份摘要。"""
    resolution = registry["index"]["byAtlasId"].get(atlas_id)
    return public_identity(resolution)
