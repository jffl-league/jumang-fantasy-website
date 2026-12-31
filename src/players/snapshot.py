"""WB-04B.3 2027 选秀快照：契约校验、追加式导入、冲突隔离与按时点查询。

复用现有 SQLite 存储（同一数据库、同一 schema 入口），仅在表级追加
``draft_snapshots`` 与 ``draft_snapshot_conflicts``；不修改既有表结构。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.db.schema import connect, ensure_schema

SNAPSHOT_SCHEMA = "wb04b3-draft-snapshot-1"
SNAPSHOT_SCHEMA_VERSION = 1
QUERY_SCHEMA = "wb04b3-snapshot-query-1"
DRAFT_TYPES = ("SNAKE", "AUCTION")
PUBLISH_STATUSES = ("internal_only", "published", "retracted")
FORBIDDEN_KEYS = frozenset(
    {
        "manager",
        "managername",
        "owner",
        "owners",
        "primaryowner",
        "cookie",
        "cookies",
        "swid",
        "s2",
        "token",
        "password",
        "email",
    }
)
REQUIRED_HEADER_FIELDS = (
    "snapshotId",
    "schemaVersion",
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
    "contentHash",
    "recordCount",
    "publishStatus",
    "displayScope",
)


class SnapshotError(ValueError):
    """快照输入参数错误。"""


def _utc_now_iso() -> str:
    return datetime.now(tz=UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _parse_iso(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(UTC)


def _none_iso(value: Any) -> str | None:
    parsed = _parse_iso(value)
    if parsed is None:
        return None
    return parsed.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and (not isinstance(value, float) or value == value)
    )


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def compute_content_hash(doc: Mapping[str, Any]) -> str:
    """对快照内容（不含 contentHash 本身）计算 SHA-256，保证同内容同哈希。"""
    header = dict(doc.get("header") or {})
    header.pop("contentHash", None)
    # snapshotId 是记录标识而非内容：重试导入时若仅 ID 变化、内容相同，仍视为同一内容
    header.pop("snapshotId", None)
    payload = {
        "schema": doc.get("schema"),
        "header": header,
        "league": doc.get("league"),
        "market": doc.get("market"),
        "draftResults": doc.get("draftResults"),
    }
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def finalize_snapshot(doc: Mapping[str, Any]) -> dict[str, Any]:
    """返回补齐 recordCount / contentHash 的快照副本（用于导入样例与测试构造）。"""
    out = json.loads(json.dumps(doc, ensure_ascii=False))
    header = out.setdefault("header", {})
    raw_league = out.get("league")
    league: Mapping[str, Any] = raw_league if isinstance(raw_league, Mapping) else {}
    raw_entries = league.get("entries")
    entries: list[Any] = raw_entries if isinstance(raw_entries, list) else []
    header["recordCount"] = len(entries)
    raw_market = out.get("market")
    market: Mapping[str, Any] = raw_market if isinstance(raw_market, Mapping) else {}
    raw_market_entries = market.get("entries")
    market_entries: list[Any] = raw_market_entries if isinstance(raw_market_entries, list) else []
    header["marketRecordCount"] = len(market_entries)
    header["contentHash"] = compute_content_hash(out)
    return out


def _forbidden_paths(node: Any, trail: str = "$") -> list[str]:
    hits: list[str] = []
    if isinstance(node, Mapping):
        for key, value in node.items():
            key_text = str(key)
            if key_text.lower() in FORBIDDEN_KEYS:
                hits.append(f"{trail}.{key_text}")
            hits.extend(_forbidden_paths(value, f"{trail}.{key_text}"))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            hits.extend(_forbidden_paths(value, f"{trail}[{index}]"))
    return hits


def _validate_entries(entries: Any, *, label: str, errors: list[str]) -> list[Mapping[str, Any]]:
    if not isinstance(entries, list):
        errors.append(f"{label}_entries_not_list")
        return []
    seen: set[str] = set()
    display_ranks: dict[int, str] = {}
    clean: list[Mapping[str, Any]] = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, Mapping):
            errors.append(f"{label}_entry_{index}_not_object")
            continue
        player_id = entry.get("sourcePlayerId")
        if not isinstance(player_id, str) or not player_id.strip():
            errors.append(f"{label}_entry_{index}_missing_sourcePlayerId")
            continue
        if player_id in seen:
            errors.append(f"{label}_duplicate_sourcePlayerId:{player_id}")
        seen.add(player_id)
        if label == "league":
            raw_rank = entry.get("rawRank")
            if raw_rank is not None and not (_is_int(raw_rank) and raw_rank > 0):
                errors.append(f"{label}_entry_{index}_invalid_rawRank")
            display_rank = entry.get("displayRank")
            if display_rank is not None:
                if not (_is_int(display_rank) and display_rank > 0):
                    errors.append(f"{label}_entry_{index}_invalid_displayRank")
                elif display_rank in display_ranks:
                    errors.append(f"{label}_duplicate_displayRank:{display_rank}")
                else:
                    display_ranks[display_rank] = player_id
            eligible = entry.get("eligiblePositions")
            if eligible is not None and (
                not isinstance(eligible, list) or not all(isinstance(p, str) for p in eligible)
            ):
                errors.append(f"{label}_entry_{index}_invalid_eligiblePositions")
            team = entry.get("teamAtCaptured")
            if team is not None and not isinstance(team, str):
                errors.append(f"{label}_entry_{index}_invalid_teamAtCaptured")
            for field in ("name", "position"):
                value = entry.get(field)
                if value is not None and not isinstance(value, str):
                    errors.append(f"{label}_entry_{index}_invalid_{field}")
        else:
            for field in ("adp", "referencePrice"):
                value = entry.get(field)
                if value is not None and not _is_number(value):
                    errors.append(f"{label}_entry_{index}_invalid_{field}")
            currency = entry.get("currency")
            if currency is not None and not isinstance(currency, str):
                errors.append(f"{label}_entry_{index}_invalid_currency")
        clean.append(entry)
    return clean


def validate_snapshot(doc: Any) -> list[str]:
    """校验快照结构与契约；返回错误列表（空列表表示通过）。"""
    errors: list[str] = []
    if not isinstance(doc, Mapping):
        return ["doc_not_object"]
    if doc.get("schema") != SNAPSHOT_SCHEMA:
        errors.append("schema_mismatch")
    header = doc.get("header")
    if not isinstance(header, Mapping):
        return [*errors, "header_missing"]
    for field in REQUIRED_HEADER_FIELDS:
        if field not in header:
            errors.append(f"header_missing_{field}")
    snapshot_id = header.get("snapshotId")
    if not isinstance(snapshot_id, str) or not snapshot_id.strip():
        errors.append("header_invalid_snapshotId")
    if header.get("schemaVersion") != SNAPSHOT_SCHEMA_VERSION:
        errors.append("header_invalid_schemaVersion")
    if not _is_int(header.get("season")):
        errors.append("header_invalid_season")
    league_id = header.get("leagueId")
    if not (isinstance(league_id, str) and league_id.strip()) and not _is_int(league_id):
        errors.append("header_invalid_leagueId")
    draft_type = str(header.get("draftType") or "").upper()
    if draft_type not in DRAFT_TYPES:
        errors.append("header_invalid_draftType")
    source = header.get("source")
    if not isinstance(source, Mapping):
        errors.append("header_source_not_object")
    else:
        if not str(source.get("id") or "").strip():
            errors.append("header_source_missing_id")
        if not str(source.get("label") or "").strip():
            errors.append("header_source_missing_label")
        if source.get("traceable") is not True:
            errors.append("header_source_not_traceable")
    captured = _parse_iso(header.get("capturedAtUTC"))
    if captured is None:
        errors.append("header_invalid_capturedAtUTC")
    source_as_of = header.get("sourceAsOf")
    source_as_of_parsed: datetime | None = None
    if source_as_of is not None:
        source_as_of_parsed = _parse_iso(source_as_of)
        if source_as_of_parsed is None:
            errors.append("header_invalid_sourceAsOf")
        elif captured is not None and source_as_of_parsed > captured:
            errors.append("header_sourceAsOf_after_capturedAtUTC")
    if not str(header.get("scoringProfile") or "").strip():
        errors.append("header_missing_scoringProfile")
    budget = header.get("budget")
    if budget is not None and not (_is_number(budget) and float(budget) >= 0):
        errors.append("header_invalid_budget")
    if not (_is_int(header.get("teamCount")) and int(header["teamCount"]) > 0):
        errors.append("header_invalid_teamCount")
    if not str(header.get("dataBasis") or "").strip():
        errors.append("header_missing_dataBasis")
    publish_status = str(header.get("publishStatus") or "")
    if publish_status not in PUBLISH_STATUSES:
        errors.append("header_invalid_publishStatus")
    display_scope = header.get("displayScope")
    if not isinstance(display_scope, Mapping):
        errors.append("header_displayScope_not_object")
    else:
        surfaces = display_scope.get("surfaces")
        if (
            not isinstance(surfaces, list)
            or not surfaces
            or not all(isinstance(s, str) and s.strip() for s in surfaces)
        ):
            errors.append("header_displayScope_invalid_surfaces")
        fields = display_scope.get("fields")
        if fields is not None and (
            not isinstance(fields, list) or not all(isinstance(f, str) for f in fields)
        ):
            errors.append("header_displayScope_invalid_fields")

    freeze = header.get("freeze")
    if freeze is not None:
        if not isinstance(freeze, Mapping):
            errors.append("header_freeze_not_object")
        elif freeze.get("isFrozenBeforeDraftStart") is True:
            draft_start = _parse_iso(freeze.get("draftStartUTC"))
            basis = str(freeze.get("basis") or "").strip()
            evidence = str(freeze.get("evidence") or "").strip()
            if draft_start is None:
                errors.append("freeze_draftStartUTC_missing_or_invalid")
            if not basis or not evidence:
                errors.append("freeze_basis_or_evidence_missing")
            if draft_start is not None and captured is not None and captured > draft_start:
                errors.append("freeze_captured_after_draft_start")
            if (
                draft_start is not None
                and source_as_of_parsed is not None
                and source_as_of_parsed > draft_start
            ):
                errors.append("freeze_sourceAsOf_after_draft_start")

    revision_of = header.get("revisionOf")
    if revision_of is not None and (not isinstance(revision_of, str) or not revision_of.strip()):
        errors.append("header_invalid_revisionOf")
    elif isinstance(revision_of, str) and revision_of.strip() == str(snapshot_id or "").strip():
        errors.append("header_revisionOf_self")

    league = doc.get("league")
    if not isinstance(league, Mapping):
        errors.append("league_missing")
        league_entries: list[Mapping[str, Any]] = []
    else:
        if str(league.get("leagueId") or "") != str(league_id if league_id is not None else ""):
            errors.append("league_leagueId_mismatch_header")
        if str(league.get("draftType") or "").upper() != draft_type:
            errors.append("league_draftType_mismatch_header")
        league_entries = _validate_entries(league.get("entries"), label="league", errors=errors)
    if _is_int(header.get("recordCount")) and int(header["recordCount"]) != len(league_entries):
        errors.append("header_recordCount_mismatch")
    if not _is_int(header.get("recordCount")):
        errors.append("header_invalid_recordCount")

    market = doc.get("market")
    market_entries: list[Mapping[str, Any]] = []
    if market is not None:
        if not isinstance(market, Mapping):
            errors.append("market_not_object")
        else:
            market_entries = _validate_entries(market.get("entries"), label="market", errors=errors)
            if "recordCount" in market and _is_int(market.get("recordCount")):
                if int(market["recordCount"]) != len(market_entries):
                    errors.append("market_recordCount_mismatch")
    market_count = header.get("marketRecordCount")
    if (
        market_count is not None
        and _is_int(market_count)
        and int(market_count) != len(market_entries)
    ):
        errors.append("header_marketRecordCount_mismatch")

    draft_results = doc.get("draftResults")
    if draft_results is not None:
        if not isinstance(draft_results, list):
            errors.append("draftResults_not_list")
        else:
            seen_result: set[tuple[str, str]] = set()
            for index, row in enumerate(draft_results):
                if not isinstance(row, Mapping):
                    errors.append(f"draftResults_{index}_not_object")
                    continue
                player_id = str(row.get("sourcePlayerId") or "")
                team_id = str(row.get("teamId") or "")
                if not player_id:
                    errors.append(f"draftResults_{index}_missing_sourcePlayerId")
                key = (player_id, team_id)
                if key in seen_result:
                    errors.append(f"draftResults_duplicate:{player_id}:{team_id}")
                seen_result.add(key)

    for path in _forbidden_paths(doc):
        errors.append(f"forbidden_field:{path}")

    content_hash = header.get("contentHash")
    if not isinstance(content_hash, str) or len(content_hash) != 64:
        errors.append("header_invalid_contentHash")
    elif content_hash != compute_content_hash(doc):
        errors.append("content_hash_mismatch")
    return errors


def _connect_ready(db_path: Path) -> sqlite3.Connection:
    conn = connect(db_path)
    ensure_schema(conn)
    return conn


def _entry_map(
    doc: Mapping[str, Any],
) -> tuple[dict[str, Mapping[str, Any]], dict[str, Mapping[str, Any]]]:
    raw_league = doc.get("league")
    league: Mapping[str, Any] = raw_league if isinstance(raw_league, Mapping) else {}
    raw_market = doc.get("market")
    market: Mapping[str, Any] = raw_market if isinstance(raw_market, Mapping) else {}
    league_entries = {
        str(e.get("sourcePlayerId")): e
        for e in (league.get("entries") or [])
        if isinstance(e, Mapping) and e.get("sourcePlayerId") is not None
    }
    market_entries = {
        str(e.get("sourcePlayerId")): e
        for e in (market.get("entries") or [])
        if isinstance(e, Mapping) and e.get("sourcePlayerId") is not None
    }
    return league_entries, market_entries


def diff_snapshots(existing: Mapping[str, Any], incoming: Mapping[str, Any]) -> dict[str, Any]:
    """给出两份同键快照的内容差异摘要（按 sourcePlayerId 对比）。"""
    old_league, old_market = _entry_map(existing)
    new_league, new_market = _entry_map(incoming)

    def compare(
        old: Mapping[str, Mapping[str, Any]], new: Mapping[str, Mapping[str, Any]]
    ) -> dict[str, Any]:
        added = sorted(set(new) - set(old))
        removed = sorted(set(old) - set(new))
        changed: list[dict[str, Any]] = []
        for key in sorted(set(old) & set(new)):
            fields = sorted(set(old[key]) | set(new[key]))
            diffs = [f for f in fields if old[key].get(f) != new[key].get(f)]
            if diffs:
                changed.append({"sourcePlayerId": key, "fields": diffs})
        return {
            "added": len(added),
            "removed": len(removed),
            "changed": len(changed),
            "addedSample": added[:10],
            "removedSample": removed[:10],
            "changedSample": changed[:10],
        }

    old_header = dict(existing.get("header") or {})
    new_header = dict(incoming.get("header") or {})
    header_fields = sorted(
        field
        for field in set(old_header) | set(new_header)
        if field != "contentHash" and old_header.get(field) != new_header.get(field)
    )
    return {
        "headerChangedFields": header_fields,
        "league": compare(old_league, new_league),
        "market": compare(old_market, new_market),
    }


def _quarantine(
    conn: sqlite3.Connection,
    *,
    header: Mapping[str, Any],
    existing: Mapping[str, Any] | None,
    incoming: Mapping[str, Any],
    reason: str,
    now: str,
) -> dict[str, Any]:
    diff = diff_snapshots(existing, incoming) if existing is not None else None
    detail = {
        "reason": reason,
        "existingSnapshotId": (existing.get("header") or {}).get("snapshotId")
        if existing is not None
        else None,
        "incomingSnapshotId": (incoming.get("header") or {}).get("snapshotId"),
        "diff": diff,
    }
    conn.execute(
        """
        INSERT INTO draft_snapshot_conflicts (
            season, league_id, source_id, existing_snapshot_id, incoming_snapshot_id,
            existing_hash, incoming_hash, detail_json, quarantined_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            header.get("season"),
            str(header.get("leagueId")),
            str((header.get("source") or {}).get("id")),
            (existing.get("header") or {}).get("snapshotId") if existing is not None else None,
            (incoming.get("header") or {}).get("snapshotId"),
            (existing.get("header") or {}).get("contentHash") if existing is not None else None,
            (incoming.get("header") or {}).get("contentHash"),
            json.dumps(detail, ensure_ascii=False, sort_keys=True),
            now,
        ),
    )
    return detail


def import_snapshot(doc: Any, db_path: Path | str) -> dict[str, Any]:
    """导入快照：校验 → 幂等/冲突判定 → 追加写入；任何失败不留下半份数据。"""
    db = Path(db_path)
    errors = validate_snapshot(doc)
    raw_header = doc.get("header") if isinstance(doc, Mapping) else None
    header: Mapping[str, Any] = raw_header if isinstance(raw_header, Mapping) else {}
    if errors:
        return {
            "status": "validation_failed",
            "errors": errors,
            "written": False,
            "snapshotId": header.get("snapshotId"),
        }
    snapshot_id = str(header["snapshotId"]).strip()
    season = int(header["season"])
    league_id = str(header["leagueId"])
    source_id = str(header["source"]["id"])
    content_hash = str(header["contentHash"])
    captured_norm = _none_iso(header["capturedAtUTC"]) or str(header["capturedAtUTC"])
    source_as_of_norm = _none_iso(header.get("sourceAsOf"))
    now = _utc_now_iso()
    conn = _connect_ready(db)
    try:
        conn.execute("BEGIN IMMEDIATE")
        existing_row = conn.execute(
            "SELECT snapshot_id, content_hash, payload_json FROM draft_snapshots WHERE snapshot_id = ?",
            (snapshot_id,),
        ).fetchone()
        if existing_row is not None:
            existing_doc = json.loads(existing_row["payload_json"])
            if existing_row["content_hash"] == content_hash:
                conn.rollback()
                return {
                    "status": "idempotent",
                    "written": False,
                    "snapshotId": snapshot_id,
                    "contentHash": content_hash,
                }
            detail = _quarantine(
                conn,
                header=header,
                existing=existing_doc,
                incoming=doc,
                reason="same_snapshotId_different_content",
                now=now,
            )
            conn.commit()
            return {
                "status": "conflict_quarantined",
                "written": False,
                "snapshotId": snapshot_id,
                "existingSnapshotId": snapshot_id,
                "diff": detail["diff"],
            }
        revision_of = header.get("revisionOf")
        if revision_of:
            parent = conn.execute(
                "SELECT 1 FROM draft_snapshots WHERE snapshot_id = ?", (str(revision_of),)
            ).fetchone()
            if parent is None:
                conn.rollback()
                return {
                    "status": "validation_failed",
                    "written": False,
                    "errors": ["revisionOf_not_found"],
                    "snapshotId": snapshot_id,
                }
        same_key_rows = conn.execute(
            """
            SELECT snapshot_id, content_hash, payload_json FROM draft_snapshots
            WHERE season = ? AND league_id = ? AND source_id = ? AND captured_at_utc = ?
            ORDER BY imported_at ASC
            """,
            (season, league_id, source_id, captured_norm),
        ).fetchall()
        for row in same_key_rows:
            if row["content_hash"] == content_hash:
                conn.rollback()
                return {
                    "status": "idempotent",
                    "written": False,
                    "snapshotId": row["snapshot_id"],
                    "incomingSnapshotId": snapshot_id,
                    "contentHash": content_hash,
                    "note": "同源同时间同内容已存在，未重复写入",
                }
        if same_key_rows:
            existing_doc = json.loads(same_key_rows[0]["payload_json"])
            detail = _quarantine(
                conn,
                header=header,
                existing=existing_doc,
                incoming=doc,
                reason="same_source_time_different_content",
                now=now,
            )
            conn.commit()
            return {
                "status": "conflict_quarantined",
                "written": False,
                "snapshotId": snapshot_id,
                "existingSnapshotId": same_key_rows[0]["snapshot_id"],
                "diff": detail["diff"],
            }
        conn.execute(
            """
            INSERT INTO draft_snapshots (
                snapshot_id, season, league_id, draft_type, source_id, scoring_profile,
                captured_at_utc, source_as_of, content_hash, record_count, market_record_count,
                publish_status, display_scope_json, payload_json, revision_of, imported_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                snapshot_id,
                season,
                league_id,
                str(header["draftType"]).upper(),
                source_id,
                str(header["scoringProfile"]),
                captured_norm,
                source_as_of_norm,
                content_hash,
                int(header["recordCount"]),
                int(header.get("marketRecordCount") or 0),
                str(header["publishStatus"]),
                json.dumps(header.get("displayScope") or {}, ensure_ascii=False, sort_keys=True),
                json.dumps(doc, ensure_ascii=False, sort_keys=True),
                str(revision_of) if revision_of else None,
                now,
            ),
        )
        conn.commit()
        return {
            "status": "inserted",
            "written": True,
            "snapshotId": snapshot_id,
            "contentHash": content_hash,
            "revisionOf": str(revision_of) if revision_of else None,
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _join_entry(entry: Mapping[str, Any], market_entry: Mapping[str, Any] | None) -> dict[str, Any]:
    market = market_entry or {}
    eligible = list(entry.get("eligiblePositions") or [])
    name_raw = entry.get("name")
    if not isinstance(name_raw, str) or not name_raw.strip():
        name_raw = entry.get("playerName")
    name = name_raw.strip() if isinstance(name_raw, str) and name_raw.strip() else None
    pos_raw = entry.get("position")
    position = (
        pos_raw.strip().upper()
        if isinstance(pos_raw, str) and pos_raw.strip()
        else (str(eligible[0]).upper() if eligible else None)
    )
    return {
        "sourcePlayerId": entry.get("sourcePlayerId"),
        "rawRank": entry.get("rawRank"),
        "displayRank": entry.get("displayRank"),
        "name": name,
        "position": position,
        "eligiblePositions": eligible,
        "teamAtCaptured": entry.get("teamAtCaptured"),
        "missingReason": entry.get("missingReason"),
        "adp": market.get("adp"),
        "referencePrice": market.get("referencePrice"),
        "currency": market.get("currency"),
        "marketMissingReason": market.get("missingReason"),
    }


def query_snapshot(
    db_path: Path | str,
    *,
    season: int,
    league_id: str | None = None,
    source_id: str | None = None,
    scoring_profile: str | None = None,
    as_of: str | None = None,
    surface: str = "public-center",
) -> dict[str, Any]:
    """按赛季/联盟/来源/计分制/时点读取最近有效快照；缺失或未授权返回明确空态。"""
    db = Path(db_path)
    if not db.is_file():
        return {"schema": QUERY_SCHEMA, "state": "empty", "reason": "no_database", "rows": []}
    as_of_norm: str | None = None
    if as_of is not None:
        parsed = _parse_iso(as_of)
        if parsed is None:
            raise SnapshotError("invalid_as_of")
        as_of_norm = parsed.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    clauses = ["season = ?"]
    params: list[Any] = [int(season)]
    if league_id is not None:
        clauses.append("league_id = ?")
        params.append(str(league_id))
    if source_id is not None:
        clauses.append("source_id = ?")
        params.append(str(source_id))
    if scoring_profile is not None:
        clauses.append("scoring_profile = ?")
        params.append(str(scoring_profile))
    if as_of_norm is not None:
        clauses.append("captured_at_utc <= ?")
        params.append(as_of_norm)
    sql = (
        "SELECT snapshot_id, payload_json, publish_status, display_scope_json, content_hash "
        "FROM draft_snapshots WHERE "
        + " AND ".join(clauses)
        + " ORDER BY captured_at_utc DESC, imported_at DESC"
    )
    try:
        conn = connect(db, readonly=True)
    except sqlite3.Error:
        return {
            "schema": QUERY_SCHEMA,
            "state": "empty",
            "reason": "unreadable_database",
            "rows": [],
        }
    try:
        rows = conn.execute(sql, params).fetchall()
    except sqlite3.OperationalError:
        return {"schema": QUERY_SCHEMA, "state": "empty", "reason": "no_snapshots", "rows": []}
    finally:
        conn.close()
    if not rows:
        return {
            "schema": QUERY_SCHEMA,
            "state": "empty",
            "reason": "no_snapshot_for_query",
            "query": {
                "season": int(season),
                "leagueId": league_id,
                "sourceId": source_id,
                "scoringProfile": scoring_profile,
                "asOf": as_of_norm,
                "surface": surface,
            },
            "rows": [],
        }
    permission_denied = 0
    for row in rows:
        scope = json.loads(row["display_scope_json"] or "{}")
        surfaces = scope.get("surfaces") if isinstance(scope, Mapping) else None
        if (
            row["publish_status"] == "retracted"
            or (surface == "public-center" and row["publish_status"] != "published")
            or not isinstance(surfaces, list)
            or surface not in surfaces
        ):
            permission_denied += 1
            continue
        doc = json.loads(row["payload_json"])
        header = dict(doc.get("header") or {})
        league_entries = (doc.get("league") or {}).get("entries") or []
        market_entries = {
            str(e.get("sourcePlayerId")): e
            for e in ((doc.get("market") or {}).get("entries") or [])
            if isinstance(e, Mapping)
        }
        joined = [
            _join_entry(entry, market_entries.get(str(entry.get("sourcePlayerId"))))
            for entry in league_entries
            if isinstance(entry, Mapping)
        ]
        return {
            "schema": QUERY_SCHEMA,
            "state": "ok",
            "surface": surface,
            "snapshotId": row["snapshot_id"],
            "contentHash": row["content_hash"],
            "header": header,
            "recordCount": len(joined),
            "marketRecordCount": len(market_entries),
            "rows": joined,
            "draftResults": list(doc.get("draftResults") or []),
        }
    return {
        "schema": QUERY_SCHEMA,
        "state": "empty",
        "reason": "not_permitted_for_surface",
        "surface": surface,
        "permissionDeniedCandidates": permission_denied,
        "rows": [],
    }


def read_snapshot(db_path: Path | str, snapshot_id: str) -> dict[str, Any]:
    db = Path(db_path)
    if not db.is_file():
        return {"state": "empty", "reason": "no_database", "doc": None}
    try:
        conn = connect(db, readonly=True)
    except sqlite3.Error:
        return {"state": "empty", "reason": "unreadable_database", "doc": None}
    try:
        row = conn.execute(
            "SELECT snapshot_id, payload_json, imported_at FROM draft_snapshots WHERE snapshot_id = ?",
            (str(snapshot_id),),
        ).fetchone()
    except sqlite3.OperationalError:
        return {"state": "empty", "reason": "no_snapshots", "doc": None}
    finally:
        conn.close()
    if row is None:
        return {
            "state": "empty",
            "reason": "snapshot_not_found",
            "snapshotId": str(snapshot_id),
            "doc": None,
        }
    return {
        "state": "ok",
        "snapshotId": row["snapshot_id"],
        "importedAt": row["imported_at"],
        "doc": json.loads(row["payload_json"]),
    }


def list_conflicts(db_path: Path | str) -> list[dict[str, Any]]:
    db = Path(db_path)
    if not db.is_file():
        return []
    try:
        conn = connect(db, readonly=True)
    except sqlite3.OperationalError:
        return []
    try:
        rows = conn.execute(
            "SELECT conflict_id, season, league_id, source_id, existing_snapshot_id, "
            "incoming_snapshot_id, detail_json, quarantined_at FROM draft_snapshot_conflicts "
            "ORDER BY conflict_id ASC"
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()
    return [
        {
            "conflictId": row["conflict_id"],
            "season": row["season"],
            "leagueId": row["league_id"],
            "sourceId": row["source_id"],
            "existingSnapshotId": row["existing_snapshot_id"],
            "incomingSnapshotId": row["incoming_snapshot_id"],
            "detail": json.loads(row["detail_json"]),
            "quarantinedAt": row["quarantined_at"],
        }
        for row in rows
    ]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="WB-04B.3 2027 选秀快照内部接口")
    sub = parser.add_subparsers(dest="command", required=True)
    p_import = sub.add_parser("import", help="校验并导入快照 JSON")
    p_import.add_argument("--db", required=True)
    p_import.add_argument("--file", required=True)
    p_query = sub.add_parser("query", help="按条件读取最近有效快照")
    p_query.add_argument("--db", required=True)
    p_query.add_argument("--season", type=int, required=True)
    p_query.add_argument("--league", default=None)
    p_query.add_argument("--source", default=None)
    p_query.add_argument("--scoring-profile", default=None)
    p_query.add_argument("--as-of", default=None)
    p_query.add_argument("--surface", default="public-center")
    p_read = sub.add_parser("read", help="按 snapshotId 回读原始快照")
    p_read.add_argument("--db", required=True)
    p_read.add_argument("--snapshot-id", required=True)
    p_conf = sub.add_parser("conflicts", help="列出隔离的冲突记录")
    p_conf.add_argument("--db", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "import":
        doc = json.loads(Path(args.file).read_text(encoding="utf-8"))
        result = import_snapshot(doc, args.db)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["status"] in ("inserted", "idempotent") else 1
    if args.command == "query":
        result = query_snapshot(
            args.db,
            season=args.season,
            league_id=args.league,
            source_id=args.source,
            scoring_profile=args.scoring_profile,
            as_of=args.as_of,
            surface=args.surface,
        )
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result.get("state") == "ok" else 2
    if args.command == "read":
        result = read_snapshot(args.db, args.snapshot_id)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result.get("state") == "ok" else 2
    if args.command == "conflicts":
        print(json.dumps(list_conflicts(args.db), ensure_ascii=False))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
