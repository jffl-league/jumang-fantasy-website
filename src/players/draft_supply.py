"""WB-04B.4 正式 FastAPI 选秀数据只读供给：2026 复盘与 2027 快照。

约束：
- 联盟 slug 必须来自 ``config/leagues/<slug>.json`` 并通过配置解析 leagueId；未知联盟拒绝，不回落默认盟。
- 复盘只从运行时数据目录的固定文件读取（不接受客户端路径），快照只经 ``query_snapshot`` 只读查询。
- 仅输出白名单/获准展示字段：不返回 searchPool 全量、经理信息、原始 ESPN 响应、内部权限或凭据。
- 缓存按环境、联盟、赛季、文件版本 / 快照版本隔离。
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import unicodedata
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from src.common.config import list_configured_leagues, load_league_config
from src.players import snapshot as snapshot_mod

RECAP_ROUTE = "/data/center/draft-recap-2026.json"
SNAPSHOT_ROUTE = "/data/center/draft-snapshot-2027.json"
RECAP_SCHEMA = "wb04b3-recap-1"
SNAPSHOT_QUERY_SCHEMA = "wb04b3-snapshot-query-1"
RECAP_FILE_NAME = "draft-recap-2026.json"
RECAP_SEASON = 2026
SNAPSHOT_SEASON = 2027
SNAPSHOT_SURFACE = "public-center"
ATLAS_REL_PATH = Path("preview-fusion/atlas/data/atlas-index.json")
SLUG_PATTERN = re.compile(r"^[a-z0-9_-]{1,32}$")
MAX_QUERY_LENGTH = 80
MAX_SEARCH_UNSELECTED = 30
_MAX_CACHE_ENTRIES = 96

EVENT_FIELDS: tuple[str, ...] = (
    "sourceEventId",
    "sourceOrder",
    "overallPickNumber",
    "roundId",
    "roundPickNumber",
    "teamId",
    "teamAbbrev",
    "teamName",
    "espnPlayerId",
    "playerName",
    "position",
    "eligiblePositions",
    "bidAmount",
    "isKeeper",
)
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

_CACHE_LOCK = threading.Lock()
_RECAP_FILE_CACHE: dict[tuple[str, int, int], tuple[dict[str, Any], str]] = {}
_ATLAS_MAP_CACHE: dict[tuple[str, int, int], dict[str, str]] = {}
# 渲染后的响应按环境 / 联盟 / 赛季 / 版本隔离
_RECAP_PAYLOAD_CACHE: dict[tuple[Any, ...], tuple[str, str]] = {}
_SNAPSHOT_PAYLOAD_CACHE: dict[tuple[Any, ...], tuple[str, str]] = {}


class UnknownLeague(ValueError):
    """联盟 slug 未在配置中声明或格式非法。"""


class DraftDataError(ValueError):
    """运行时数据不可读或合同不匹配（服务端错误，可重试）。"""


def _cache_put(cache: dict[Any, Any], key: Any, value: Any) -> None:
    with _CACHE_LOCK:
        cache[key] = value
        if len(cache) > _MAX_CACHE_ENTRIES:
            overflow = len(cache) - _MAX_CACHE_ENTRIES
            for old_key in list(cache.keys())[:overflow]:
                cache.pop(old_key, None)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def resolve_league(root: Path | str, slug: Any) -> tuple[str, str]:
    """按现有联盟配置解析 slug → (slug, ESPN leagueId 字符串)；未知联盟抛出 UnknownLeague。"""
    raw = str(slug or "").strip().lower()
    if not SLUG_PATTERN.match(raw):
        raise UnknownLeague(str(slug))
    root_path = Path(root)
    if raw not in set(list_configured_leagues(root_path)):
        raise UnknownLeague(raw)
    config = load_league_config(root_path, league=raw)
    league_id = config.get("defaultLeagueId", config.get("leagueId"))
    if league_id is None or isinstance(league_id, bool) or not str(league_id).strip():
        raise UnknownLeague(raw)
    return raw, str(league_id).strip()


def _normalize_text(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower()
    out = []
    for ch in text:
        if ch.isalnum() or ch == "/":
            out.append(ch)
        else:
            out.append(" ")
    return " ".join("".join(out).split())


def _query_tokens(query: Any) -> list[str]:
    norm = _normalize_text(query)
    return norm.split(" ") if norm else []


def _tokens_match(haystack: str, tokens: Sequence[str]) -> bool:
    if not tokens:
        return True
    words = haystack.split(" ") if haystack else []
    return all(
        any(word.startswith(token) or (len(token) >= 3 and token in word) for word in words)
        for token in tokens
    )


def _event_search_text(event: Mapping[str, Any]) -> str:
    eligible = event.get("eligiblePositions")
    eligible_text = " ".join(str(p) for p in eligible) if isinstance(eligible, list) else ""
    return _normalize_text(
        " ".join(
            [
                str(event.get("playerName") or ""),
                str(event.get("position") or ""),
                str(event.get("teamName") or ""),
                str(event.get("teamAbbrev") or ""),
                eligible_text,
            ]
        )
    )


def _pool_search_text(item: Mapping[str, Any]) -> str:
    eligible = item.get("eligiblePositions")
    eligible_text = " ".join(str(p) for p in eligible) if isinstance(eligible, list) else ""
    return _normalize_text(
        " ".join(
            [
                str(item.get("name") or ""),
                str(item.get("position") or ""),
                str(item.get("teamAtRead") or ""),
                eligible_text,
            ]
        )
    )


def _load_json_file(path: Path) -> tuple[bytes, dict[str, Any]]:
    if path.is_symlink():
        raise DraftDataError("data_file_symlink")
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raise
    except OSError as err:
        raise DraftDataError("data_file_unreadable") from err
    try:
        doc = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as err:
        raise DraftDataError("data_file_invalid_json") from err
    if not isinstance(doc, dict):
        raise DraftDataError("data_file_not_object")
    return raw, doc


def _load_recap_source(path: Path) -> tuple[tuple[str, int, int], dict[str, Any], str]:
    try:
        stat = path.stat()
    except FileNotFoundError:
        raise
    except OSError as err:
        raise DraftDataError("data_file_unreadable") from err
    signature = (str(path.resolve()), int(stat.st_mtime_ns), int(stat.st_size))
    with _CACHE_LOCK:
        cached = _RECAP_FILE_CACHE.get(signature)
    if cached is not None:
        return signature, cached[0], cached[1]
    raw, doc = _load_json_file(path)
    if doc.get("schema") != RECAP_SCHEMA or not isinstance(doc.get("leagues"), Mapping):
        raise DraftDataError("recap_schema_invalid")
    for slug, league in doc["leagues"].items():
        if not isinstance(league, Mapping) or not isinstance(league.get("events"), list):
            raise DraftDataError(f"recap_league_invalid:{slug}")
    raw_sha = hashlib.sha256(raw).hexdigest()
    _cache_put(_RECAP_FILE_CACHE, signature, (doc, raw_sha))
    return signature, doc, raw_sha


def _atlas_id_map(root: Path) -> dict[str, str]:
    path = root / ATLAS_REL_PATH
    try:
        stat = path.stat()
    except OSError:
        return {}
    signature = (str(path.resolve()), int(stat.st_mtime_ns), int(stat.st_size))
    with _CACHE_LOCK:
        cached = _ATLAS_MAP_CACHE.get(signature)
    if cached is not None:
        return cached
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    mapping: dict[str, str] = {}
    roster = doc.get("roster") if isinstance(doc, Mapping) else None
    if isinstance(roster, list):
        for item in roster:
            if not isinstance(item, Mapping):
                continue
            espn_id = str(item.get("espnId") or "").strip()
            atlas_id = str(item.get("id") or "").strip()
            if espn_id and atlas_id:
                mapping[espn_id] = atlas_id
    _cache_put(_ATLAS_MAP_CACHE, signature, mapping)
    return mapping


def _public_event(
    event: Mapping[str, Any],
    *,
    atlas_map: Mapping[str, str],
    pool_team: Mapping[str, Any],
) -> dict[str, Any]:
    out: dict[str, Any] = {field: event.get(field) for field in EVENT_FIELDS}
    eligible = event.get("eligiblePositions")
    out["eligiblePositions"] = list(eligible) if isinstance(eligible, list) else []
    espn_id = str(event.get("espnPlayerId") or "").strip()
    atlas_id = atlas_map.get(espn_id) if espn_id else None
    out["hasAtlas"] = bool(atlas_id)
    out["atlasId"] = atlas_id
    pool_row = pool_team.get(espn_id)
    out["currentTeam"] = (
        str(pool_row.get("teamAtRead") or "").strip().upper() or None
        if isinstance(pool_row, Mapping)
        else None
    )
    return out


def _public_reconciliation(raw: Any) -> dict[str, Any]:
    rec = raw if isinstance(raw, Mapping) else {}
    diffs = rec.get("diffs")
    diff_count = len(diffs) if isinstance(diffs, list) else 0
    checks = rec.get("checks")
    checks_total = len(checks) if isinstance(checks, list) else 0
    checks_ok = (
        sum(1 for item in checks if isinstance(item, Mapping) and item.get("ok") is True)
        if isinstance(checks, list)
        else 0
    )
    return {
        "reconciled": bool(rec.get("reconciled")) and diff_count == 0,
        "diffCount": diff_count,
        "checksTotal": checks_total,
        "checksOk": checks_ok,
    }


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
) -> tuple[dict[str, Any], str | None]:
    """读取并返回单个联盟的 2026 复盘（已白名单化与按需搜索）。"""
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
    cache_key = (
        str(root_path.resolve()),
        str(Path(draft_data_dir).resolve()),
        env_name,
        slug,
        signature,
        q,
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
    pool_available = isinstance(pool, list) and len(pool) > 0
    if isinstance(pool, list):
        for item in pool:
            if isinstance(item, Mapping):
                pid = str(item.get("sourcePlayerId") or "").strip()
                if pid:
                    pool_map[pid] = item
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


def load_snapshot_payload(
    *,
    root: Path | str,
    db_path: Path | str,
    env_name: str,
    league: str | None,
    source: str | None = None,
    scoring: str | None = None,
) -> tuple[dict[str, Any], str | None, int]:
    """按联盟/赛季调用 query_snapshot；返回 (payload, etag, http_status)。"""
    root_path = Path(root)
    slug, league_id = resolve_league(root_path, league)
    source_id = str(source).strip() if isinstance(source, str) and source.strip() else None
    scoring_profile = str(scoring).strip() if isinstance(scoring, str) and scoring.strip() else None
    for label, value in (("source", source_id), ("scoring", scoring_profile)):
        if value is not None and (len(value) > 64 or any(ord(ch) < 32 for ch in value)):
            raise DraftDataError(f"invalid_{label}")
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
    rows = [
        _public_snapshot_row(row, allowed_market)
        for row in (result.get("rows") or [])
        if isinstance(row, Mapping)
    ]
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
        "rows": rows,
        "draftResults": draft_results,
    }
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
    )
    with _CACHE_LOCK:
        cached = _SNAPSHOT_PAYLOAD_CACHE.get(cache_key)
    if cached is not None:
        return json.loads(cached[1]), cached[0], 200
    compact = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    etag = f'"{_sha256_text(compact)[:32]}"'
    _cache_put(_SNAPSHOT_PAYLOAD_CACHE, cache_key, (etag, compact))
    return payload, etag, 200
