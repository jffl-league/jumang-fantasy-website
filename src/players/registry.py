"""WB-03A/03C 离线球员注册表：基础身份、来源快照与图鉴资格分层（只读本地文件）。"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.atlas.positions import normalize_atlas_position
from src.common.config import list_configured_leagues, resolve_league_context
from src.common.io import sha256_file
from src.players.identity import (
    build_identity_index,
    classify_espn_id,
    is_gsis_id,
    is_team_entity_record,
    public_identity,
    resolve_espn_id,
    resolve_personal_key,
    resolve_team_entity,
    team_compare_kind,
)

ATLAS_REL_PATH = Path("preview-fusion/atlas/data/atlas-index.json")
THRESHOLD_UNVERIFIED_TEXT = "未入图鉴，具体门槛待核实"


def resolve_target_season(repo_root: Path, *, fallback: Any = None) -> int | None:
    """从配置读取目标 NFL 赛季（不使用自然年份）；配置缺失时可回退到数据自带赛季。"""
    try:
        raw = json.loads((repo_root / "config" / "league.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    season = raw.get("defaultSeason") if isinstance(raw, Mapping) else None
    if isinstance(season, int) and not isinstance(season, bool):
        return season
    if isinstance(fallback, int) and not isinstance(fallback, bool):
        return fallback
    return None


def discover_snapshot_sources(repo_root: Path) -> tuple[dict[str, Any], ...]:
    """按 config/leagues/*.json 动态发现联盟快照路径与 leagueId，避免与配置漂移。"""
    sources: list[dict[str, Any]] = []
    resolved_root = repo_root.resolve()
    for slug in list_configured_leagues(repo_root):
        ctx = resolve_league_context(repo_root, league=slug)
        league_file = ctx.data_dir / "league.json"
        try:
            rel_path = league_file.relative_to(resolved_root).as_posix()
        except ValueError:
            rel_path = league_file.as_posix()
        league_id = ctx.config.get("defaultLeagueId", ctx.config.get("leagueId"))
        sources.append({"slug": slug, "path": rel_path, "leagueId": league_id})
    return tuple(sources)


def _utc_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=UTC).isoformat()


def load_atlas(repo_root: Path) -> dict[str, Any]:
    path = repo_root / ATLAS_REL_PATH
    raw = json.loads(path.read_text(encoding="utf-8"))
    roster = raw.get("roster") if isinstance(raw, Mapping) else []
    if not isinstance(roster, list):
        roster = []
    position_counts = Counter(str(row.get("pos", "")) for row in roster if isinstance(row, Mapping))
    return {
        "sourcePath": ATLAS_REL_PATH.as_posix(),
        "sha256": sha256_file(path),
        "bytes": path.stat().st_size,
        "season": raw.get("season"),
        "weeksReg": raw.get("weeksReg") or [],
        "defaultLeague": raw.get("defaultLeague"),
        "roster": roster,
        "positionCounts": dict(sorted(position_counts.items())),
    }


def load_parquet_players(parquet_path: Path | None, *, season: int | None = None) -> dict[str, Any]:
    """读取本地 players.parquet；按目标赛季筛选当前名录，历史行仅作身份映射参考。"""
    if parquet_path is None or not parquet_path.is_file():
        return {
            "available": False,
            "reason": "missing_players_parquet",
            "path": parquet_path.as_posix() if parquet_path else "",
            "season": season,
            "totalRows": 0,
            "lastSeasonRows": 0,
            "mtime": "",
            "players": [],
        }
    try:
        import pyarrow.parquet as pq  # type: ignore[import-untyped]
    except Exception as err:  # pragma: no cover - dependency guard
        return {
            "available": False,
            "reason": f"pyarrow_unavailable:{type(err).__name__}",
            "path": parquet_path.as_posix(),
            "season": season,
            "totalRows": 0,
            "lastSeasonRows": 0,
            "mtime": "",
            "players": [],
        }
    table = pq.read_table(parquet_path)
    columns = [
        "gsis_id",
        "espn_id",
        "display_name",
        "position",
        "position_group",
        "ngs_position",
        "latest_team",
        "status",
        "last_season",
    ]
    data = table.to_pydict()
    total_rows = table.num_rows
    players: list[dict[str, Any]] = []
    all_players: list[dict[str, Any]] = []
    target_season = season
    for index in range(total_rows):
        row = {column: data[column][index] for column in columns if column in data}
        last_season = row.get("last_season")
        position = row.get("position")
        position_group = row.get("position_group")
        ngs_position = row.get("ngs_position")
        normalized = normalize_atlas_position(position, position_group, ngs_position=ngs_position)
        record = {
            "gsisId": row.get("gsis_id") or "",
            "espnId": row.get("espn_id") or "",
            "name": row.get("display_name") or "",
            "position": position or "",
            "positionGroup": position_group or "",
            "ngsPosition": ngs_position or "",
            "normalizedAtlasPosition": normalized or "",
            "latestTeam": row.get("latest_team") or "",
            "status": row.get("status") or "",
            "lastSeason": last_season,
        }
        all_players.append(record)
        if (
            isinstance(target_season, int)
            and not isinstance(target_season, bool)
            and last_season == target_season
        ):
            players.append(record)
    players.sort(key=lambda item: str(item["gsisId"]))
    stat = parquet_path.stat()
    return {
        "available": True,
        "reason": "",
        "path": parquet_path.as_posix(),
        "season": target_season,
        "totalRows": total_rows,
        "lastSeasonRows": len(players),
        "mtime": _utc_iso(stat.st_mtime),
        "players": players,
        "allPlayers": all_players,
    }


def load_snapshots(repo_root: Path) -> list[dict[str, Any]]:
    """读取已配置联盟的派生快照；不返回联盟球队名、经理或任何账号字段。"""
    results: list[dict[str, Any]] = []
    for spec in discover_snapshot_sources(repo_root):
        path = repo_root / str(spec["path"])
        base: dict[str, Any] = {
            "slug": spec["slug"],
            "path": spec["path"],
            "expectedLeagueId": spec.get("leagueId"),
            "ok": False,
            "reason": "",
            "meta": {},
            "rows": [],
        }
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except Exception as err:
            base["reason"] = f"read_error:{type(err).__name__}"
            results.append(base)
            continue
        teams = doc.get("teams") if isinstance(doc, Mapping) else None
        if not isinstance(teams, list):
            base["reason"] = "corrupt_structure:teams_not_list"
            results.append(base)
            continue
        rows: list[dict[str, Any]] = []
        for team_index, team in enumerate(teams):
            roster = team.get("roster") if isinstance(team, Mapping) else None
            if not isinstance(roster, list):
                continue
            for roster_index, entry in enumerate(roster):
                if not isinstance(entry, Mapping):
                    continue
                rows.append(
                    {
                        "teamIndex": team_index,
                        "rosterIndex": roster_index,
                        "id": entry.get("id"),
                        "name": entry.get("name", ""),
                        "position": entry.get("position"),
                        "nflTeam": entry.get("nflTeam"),
                        "slotId": entry.get("slotId"),
                        "slot": entry.get("slot"),
                        "group": entry.get("group"),
                        "injuryStatus": entry.get("injuryStatus"),
                        "projected": entry.get("projected"),
                        "points": entry.get("points"),
                    }
                )
        base["ok"] = True
        base["meta"] = {
            "leagueId": doc.get("leagueId"),
            "leagueName": doc.get("leagueName", ""),
            "season": doc.get("season"),
            "week": doc.get("week"),
            "syncedAt": doc.get("syncedAt"),
            "teamCount": len(teams),
            "rowCount": len(rows),
        }
        base["rows"] = rows
        results.append(base)
    return results


def build_key_mapping(evidence: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """汇总 GSIS<->ESPN 有效证据，唯一映射才自动关联，多候选进入冲突。"""
    espn_to_gsis: dict[str, set[str]] = {}
    gsis_to_espn: dict[str, set[str]] = {}
    for item in evidence:
        gsis_raw = item.get("gsisId")
        gsis = gsis_raw.strip() if isinstance(gsis_raw, str) else ""
        espn_class = classify_espn_id(item.get("espnId"))
        if not is_gsis_id(gsis) or espn_class["status"] != "ok":
            continue
        espn = espn_class["espnId"]
        espn_to_gsis.setdefault(espn, set()).add(gsis)
        gsis_to_espn.setdefault(gsis, set()).add(espn)
    conflicts: list[dict[str, Any]] = []
    conflict_espn: set[str] = set()
    conflict_gsis: set[str] = set()
    for espn, gsis_values in sorted(espn_to_gsis.items()):
        if len(gsis_values) > 1:
            conflict_espn.add(espn)
            conflict_gsis.update(gsis_values)
            conflicts.append(
                {
                    "type": "espn_id_multiple_gsis_ids",
                    "espnId": espn,
                    "gsisIds": sorted(gsis_values),
                    "reason": "multiple_gsis_ids",
                }
            )
    for gsis, espn_values in sorted(gsis_to_espn.items()):
        if len(espn_values) > 1:
            conflict_gsis.add(gsis)
            conflict_espn.update(espn_values)
            conflicts.append(
                {
                    "type": "gsis_id_multiple_espn_ids",
                    "gsisId": gsis,
                    "espnIds": sorted(espn_values),
                    "reason": "multiple_espn_ids",
                }
            )
    return {
        "espnToGsis": {
            espn: next(iter(values))
            for espn, values in sorted(espn_to_gsis.items())
            if len(values) == 1
        },
        "gsisToEspn": {
            gsis: next(iter(values))
            for gsis, values in sorted(gsis_to_espn.items())
            if len(values) == 1
        },
        "conflictEspnIds": sorted(conflict_espn),
        "conflictGsisIds": sorted(conflict_gsis),
        "conflicts": conflicts,
    }


def _resolve_pair(gsis_raw: Any, espn_raw: Any, mapping: Mapping[str, Any]) -> dict[str, Any]:
    """把 (GSIS, ESPN) 归并为唯一基础身份键；不一致或冲突不自动关联。"""
    gsis = gsis_raw.strip() if isinstance(gsis_raw, str) and is_gsis_id(gsis_raw) else ""
    espn_class = classify_espn_id(espn_raw)
    espn = espn_class["espnId"] if espn_class["status"] == "ok" else ""
    if gsis and gsis in mapping["conflictGsisIds"]:
        return {"status": "conflict", "reason": "gsis_id_multiple_espn_ids", "playerKey": ""}
    if espn and espn in mapping["conflictEspnIds"]:
        return {"status": "conflict", "reason": "espn_id_multiple_gsis_ids", "playerKey": ""}
    if gsis and espn:
        mapped_espn = mapping["espnToGsis"].get(espn)
        mapped_gsis = mapping["gsisToEspn"].get(gsis)
        if mapped_espn and mapped_espn != gsis:
            return {"status": "conflict", "reason": "pair_mapping_disagrees", "playerKey": ""}
        if mapped_gsis and mapped_gsis != espn:
            return {"status": "conflict", "reason": "pair_mapping_disagrees", "playerKey": ""}
    if gsis:
        return {
            "status": "ok",
            "keyKind": "gsis",
            "playerKey": gsis,
            "gsisId": gsis,
            "espnId": espn,
            "reason": "",
        }
    if not espn:
        base = resolve_personal_key(gsis_raw if isinstance(gsis_raw, str) else "", espn_raw)
        return {
            "status": "pending",
            "keyKind": "pending",
            "playerKey": "",
            "gsisId": "",
            "espnId": "",
            "reason": base["reason"],
        }
    mapped = mapping["espnToGsis"].get(espn)
    if mapped:
        return {
            "status": "ok",
            "keyKind": "gsis",
            "playerKey": mapped,
            "gsisId": "",
            "espnId": espn,
            "reason": "resolved_via_espn_alias",
        }
    return {
        "status": "ok",
        "keyKind": "espn",
        "playerKey": f"espn:{espn}",
        "gsisId": "",
        "espnId": espn,
        "reason": "gsis_missing",
    }


def _new_player_node(player_key: str, key_kind: str) -> dict[str, Any]:
    return {
        "entityType": "player",
        "playerKey": player_key,
        "keyKind": key_kind,
        "gsisId": "",
        "espnId": "",
        "atlasId": "",
        "hasAtlas": False,
        "atlasPosition": None,
        "aliases": [],
        "sources": [],
        "observations": [],
    }


def _add_observation(node: dict[str, Any], observation: dict[str, Any]) -> None:
    node["observations"].append(observation)
    source = observation["source"]
    if source not in node["sources"]:
        node["sources"].append(source)


def build_registry(
    repo_root: Path,
    *,
    players_parquet: Path | None = None,
    season: int | None = None,
) -> dict[str, Any]:
    """构建统一基础球员注册表（内存结构，不写数据库、不联网）。"""
    atlas = load_atlas(repo_root)
    resolved_season = season if isinstance(season, int) and not isinstance(season, bool) else None
    if resolved_season is None:
        resolved_season = resolve_target_season(repo_root, fallback=atlas.get("season"))
    atlas_source = (
        f"atlas-index-{resolved_season}" if isinstance(resolved_season, int) else "atlas-index"
    )
    parquet = load_parquet_players(players_parquet, season=resolved_season)
    snapshots = load_snapshots(repo_root)
    index = build_identity_index(atlas["roster"])

    evidence: list[dict[str, Any]] = []
    for row in atlas["roster"]:
        evidence.append({"gsisId": row.get("id"), "espnId": row.get("espnId")})
    for player in parquet.get("allPlayers", parquet["players"]):
        evidence.append({"gsisId": player["gsisId"], "espnId": player["espnId"]})
    mapping = build_key_mapping(evidence)

    nodes: dict[str, dict[str, Any]] = {}
    conflicts: list[dict[str, Any]] = []
    pending: list[dict[str, Any]] = []
    alias_index: dict[str, str] = {}

    def ensure_node(resolved: Mapping[str, Any]) -> tuple[dict[str, Any] | None, str]:
        if resolved["status"] == "pending":
            return None, "pending"
        if resolved["status"] == "conflict":
            return None, "conflict"
        key = resolved["playerKey"]
        if key not in nodes:
            nodes[key] = _new_player_node(key, resolved["keyKind"])
        node = nodes[key]
        if resolved.get("gsisId") and not node["gsisId"]:
            node["gsisId"] = resolved["gsisId"]
        if resolved.get("espnId") and not node["espnId"]:
            node["espnId"] = resolved["espnId"]
        if node["gsisId"] and node["espnId"]:
            alias = f"espn:{node['espnId']}"
            if alias != node["playerKey"] and alias not in node["aliases"]:
                node["aliases"].append(alias)
        return node, "ok"

    # 1) Atlas 主表（目标赛季图鉴名录）
    for row in atlas["roster"]:
        resolved = _resolve_pair(row.get("id"), row.get("espnId"), mapping)
        node, state = ensure_node(resolved)
        if node is None:
            pending.append(
                {
                    "source": atlas_source,
                    "kind": "atlas_row",
                    "espnId": row.get("espnId"),
                    "name": row.get("name", ""),
                    "state": state,
                    "reason": resolved.get("reason", ""),
                }
            )
            continue
        node["hasAtlas"] = True
        node["atlasId"] = str(row.get("id") or "")
        node["atlasPosition"] = row.get("pos")
        _add_observation(
            node,
            {
                "source": atlas_source,
                "sourceType": "atlas_index",
                "season": atlas.get("season"),
                "week": None,
                "observedAt": None,
                "name": row.get("name", ""),
                "team": row.get("team", ""),
                "position": row.get("pos"),
                "rawPosition": row.get("rawPos"),
                "eligibleSlots": None,
                "status": None,
            },
        )

    # 2) nflverse players.parquet（按目标赛季筛选当前名录；其余仅作历史身份映射）
    for player in parquet["players"]:
        resolved = _resolve_pair(player["gsisId"], player["espnId"], mapping)
        node, state = ensure_node(resolved)
        if node is None:
            pending.append(
                {
                    "source": "nflverse-players-parquet",
                    "kind": "parquet_row",
                    "espnId": player["espnId"],
                    "gsisId": player["gsisId"],
                    "name": player["name"],
                    "state": state,
                    "reason": resolved.get("reason", ""),
                }
            )
            continue
        if not node["espnId"] and player["espnId"]:
            node["espnId"] = str(player["espnId"])
        _add_observation(
            node,
            {
                "source": "nflverse-players-parquet",
                "sourceType": "historical_roster_metadata",
                "season": player["lastSeason"],
                "week": None,
                "observedAt": parquet["mtime"] or None,
                "name": player["name"],
                "team": player["latestTeam"],
                "position": player["position"],
                "rawPosition": player["position"],
                "positionGroup": player["positionGroup"],
                "ngsPosition": player["ngsPosition"],
                "normalizedAtlasPosition": player["normalizedAtlasPosition"],
                "eligibleSlots": None,
                "status": player["status"],
            },
        )

    # 3) 各联盟名册派生快照（分别观测，不合并为同一时点在册名单）
    for snapshot in snapshots:
        if not snapshot["ok"]:
            pending.append(
                {
                    "source": f"snapshot:{snapshot['slug']}",
                    "kind": "snapshot_source",
                    "state": "unread",
                    "reason": snapshot["reason"],
                }
            )
            continue
        meta = snapshot["meta"]
        source = f"snapshot:{snapshot['slug']}"
        for row in snapshot["rows"]:
            team_like = is_team_entity_record(
                {"name": row.get("name"), "position": row.get("position")}
            )
            if team_like:
                team = resolve_team_entity(
                    {
                        "id": row.get("id"),
                        "name": row.get("name"),
                        "position": row.get("position"),
                        "nflTeam": row.get("nflTeam"),
                    }
                )
                if team["status"] != "ok":
                    pending.append(
                        {
                            "source": source,
                            "kind": "team_entity_pending",
                            "espnId": row.get("id"),
                            "name": row.get("name", ""),
                            "state": "pending",
                            "reason": team["reason"],
                        }
                    )
                    continue
                key = team["playerKey"]
                if key not in nodes:
                    nodes[key] = {
                        "entityType": "team_entity",
                        "playerKey": key,
                        "keyKind": "dst_team_code",
                        "gsisId": "",
                        "espnId": team["originalEspnId"],
                        "teamCode": team["teamCode"],
                        "atlasId": "",
                        "hasAtlas": False,
                        "atlasPosition": None,
                        "aliases": [],
                        "sources": [],
                        "observations": [],
                    }
                _add_observation(
                    nodes[key],
                    {
                        "source": source,
                        "sourceType": "league_roster_snapshot",
                        "leagueId": meta.get("leagueId"),
                        "season": meta.get("season"),
                        "week": meta.get("week"),
                        "observedAt": meta.get("syncedAt"),
                        "name": row.get("name", ""),
                        "team": row.get("nflTeam"),
                        "position": row.get("position"),
                        "rawPosition": row.get("position"),
                        "eligibleSlots": None,
                        "status": row.get("injuryStatus"),
                        "slotId": row.get("slotId"),
                        "slot": row.get("slot"),
                        "group": row.get("group"),
                        "projected": row.get("projected"),
                        "points": row.get("points"),
                    },
                )
                continue
            espn_class = classify_espn_id(row.get("id"))
            if espn_class["status"] != "ok":
                pending.append(
                    {
                        "source": source,
                        "kind": "snapshot_row",
                        "espnId": row.get("id"),
                        "name": row.get("name", ""),
                        "state": "pending",
                        "reason": f"invalid_id:{espn_class['status']}:{espn_class['reason']}",
                    }
                )
                continue
            espn = espn_class["espnId"]
            mapped_gsis = mapping["espnToGsis"].get(espn, "")
            resolved = _resolve_pair(mapped_gsis, espn, mapping)
            node, state = ensure_node(resolved)
            if node is None:
                record = {
                    "source": source,
                    "kind": "snapshot_row",
                    "espnId": espn,
                    "name": row.get("name", ""),
                    "state": state,
                    "reason": resolved.get("reason", ""),
                    "season": meta.get("season"),
                    "week": meta.get("week"),
                }
                if state == "conflict":
                    conflicts.append(record)
                else:
                    pending.append(record)
                continue
            if not node["espnId"]:
                node["espnId"] = espn
            _add_observation(
                node,
                {
                    "source": source,
                    "sourceType": "league_roster_snapshot",
                    "leagueId": meta.get("leagueId"),
                    "season": meta.get("season"),
                    "week": meta.get("week"),
                    "observedAt": meta.get("syncedAt"),
                    "name": row.get("name", ""),
                    "team": row.get("nflTeam"),
                    "position": row.get("position"),
                    "rawPosition": row.get("position"),
                    "eligibleSlots": None,
                    "status": row.get("injuryStatus"),
                    "slotId": row.get("slotId"),
                    "slot": row.get("slot"),
                    "group": row.get("group"),
                    "projected": row.get("projected"),
                    "points": row.get("points"),
                },
            )

    all_by_espn: dict[str, dict[str, Any]] = {}
    for player in parquet.get("allPlayers", []):
        espn_key = str(player.get("espnId") or "")
        if not espn_key or classify_espn_id(espn_key)["status"] != "ok":
            continue
        current = all_by_espn.get(espn_key)
        current_season = current.get("lastSeason") if current else None
        season_value = player.get("lastSeason")
        if current is None or (
            isinstance(season_value, int)
            and (not isinstance(current_season, int) or season_value > current_season)
        ):
            all_by_espn[espn_key] = player
    parquet_source = "nflverse-players-parquet"
    for node in nodes.values():
        if node["entityType"] != "player" or parquet_source in node["sources"]:
            continue
        player = all_by_espn.get(str(node.get("espnId") or ""))
        if not player:
            continue
        _add_observation(
            node,
            {
                "source": parquet_source,
                "sourceType": "historical_roster_metadata_prior_season",
                "season": player["lastSeason"],
                "week": None,
                "observedAt": parquet["mtime"] or None,
                "name": player["name"],
                "team": player["latestTeam"],
                "position": player["position"],
                "rawPosition": player["position"],
                "positionGroup": player["positionGroup"],
                "ngsPosition": player["ngsPosition"],
                "normalizedAtlasPosition": player["normalizedAtlasPosition"],
                "eligibleSlots": None,
                "status": player["status"],
            },
        )

    for key, node in nodes.items():
        node["sources"] = sorted(node["sources"])
        node["aliases"] = sorted(set(node["aliases"]))
        for alias in node["aliases"]:
            alias_index[alias] = key
    return {
        "schema": "wb03-registry-1",
        "season": resolved_season,
        "atlas": {
            "sourcePath": atlas["sourcePath"],
            "sha256": atlas["sha256"],
            "bytes": atlas["bytes"],
            "season": atlas["season"],
            "rosterRowCount": len(atlas["roster"]),
            "positionCounts": atlas["positionCounts"],
        },
        "parquet": {
            key: value for key, value in parquet.items() if key not in ("players", "allPlayers")
        },
        "snapshots": [
            {
                "slug": snapshot["slug"],
                "path": snapshot["path"],
                "ok": snapshot["ok"],
                "reason": snapshot["reason"],
                "meta": snapshot["meta"],
            }
            for snapshot in snapshots
        ],
        "mapping": {
            "espnToGsisCount": len(mapping["espnToGsis"]),
            "gsisToEspnCount": len(mapping["gsisToEspn"]),
            "conflictCount": len(mapping["conflicts"]),
            "conflicts": mapping["conflicts"],
        },
        "nodes": nodes,
        "aliasIndex": dict(sorted(alias_index.items())),
        "conflicts": conflicts,
        "pending": pending,
        "index": index,
        "_snapshots_raw": snapshots,
        "_parquet_all_by_espn": all_by_espn,
    }


def resolve_registry_key(registry: Mapping[str, Any], key: str) -> str | None:
    """按主键或别名解析 unified player_key。"""
    if key in registry["nodes"]:
        return key
    return registry.get("aliasIndex", {}).get(key)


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
