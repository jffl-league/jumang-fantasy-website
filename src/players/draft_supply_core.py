"""WB-04B.4 选秀数据供给核心：异常、缓存、检索匹配、文件读取与核心名单解析。"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.common.config import list_configured_leagues, load_league_config

RECAP_SCHEMA = "wb04b3-recap-1"
CORE_SCHEMA = "wb04b31-core-roster-1"
ATLAS_REL_PATH = Path("preview-fusion/atlas/data/atlas-index.json")
SLUG_PATTERN = re.compile(r"^[a-z0-9_-]{1,32}$")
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

_CACHE_LOCK = threading.Lock()
_CORE_FILE_CACHE: dict[tuple[str, int, int], dict[str, Any] | None] = {}
_BASE_LIST_FILE_CACHE: dict[tuple[str, int, int], dict[str, Any] | None] = {}
_RECAP_FILE_CACHE: dict[tuple[str, int, int], tuple[dict[str, Any], str]] = {}
_ATLAS_MAP_CACHE: dict[tuple[str, int, int], dict[str, str]] = {}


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


def _core_doc_info(doc: Any) -> dict[str, Any] | None:
    """核心名单最小有效性校验（schema/赛季/成员/ESPN ID 非空/计数一致/发布授权）。"""
    if not isinstance(doc, Mapping) or doc.get("schema") != CORE_SCHEMA:
        return None
    season = doc.get("season")
    if not isinstance(season, int) or isinstance(season, bool):
        return None
    members = doc.get("members")
    if not isinstance(members, list) or not members:
        return None
    ids: set[str] = set()
    for item in members:
        if not isinstance(item, Mapping):
            return None
        espn = str(item.get("espnId") or "").strip()
        if espn:
            ids.add(espn)
        key = str(item.get("playerKey") or "").strip()
        if key.startswith("espn:"):
            ids.add(key[len("espn:") :])
    if len(ids) != len(members):
        return None
    counts = doc.get("counts")
    if isinstance(counts, Mapping):
        member_count = counts.get("members")
        if isinstance(member_count, int) and not isinstance(member_count, bool):
            if member_count != len(members):
                return None
    # 正式发布授权：排名来源未发布/未获授权（对齐 G2/G3）时，含仅排名成员的名单不得对外提供
    from src.players import core_roster as _core_roster

    if _core_roster.publish_authorization_problems(doc):
        return None
    policy_raw = doc.get("policy")
    policy: Mapping[str, Any] = policy_raw if isinstance(policy_raw, Mapping) else {}
    raw_limit = policy.get("topRankedLimit")
    limit = (
        raw_limit
        if isinstance(raw_limit, int) and not isinstance(raw_limit, bool) and raw_limit > 0
        else 500
    )
    plan = str(doc.get("plan") or policy.get("plan") or "")
    return {
        "ids": frozenset(ids),
        "season": season,
        "topLimit": limit,
        "plan": plan or None,
        "members": len(ids),
    }


def _read_core_info(path: Path | str | None) -> tuple[dict[str, Any] | None, str, str]:
    """读取核心名单；返回 (info, signature, error)。error ∈ missing/invalid/''。"""
    if path is None or not str(path).strip():
        return None, "absent", "missing"
    target = Path(path)
    try:
        if target.is_symlink():
            return None, "symlink", "invalid"
        stat = target.stat()
    except OSError:
        return None, "missing", "missing"
    sig = f"{int(stat.st_mtime_ns)}:{int(stat.st_size)}"
    cache_key = (str(target.resolve()), int(stat.st_mtime_ns), int(stat.st_size))
    with _CACHE_LOCK:
        if cache_key in _CORE_FILE_CACHE:
            return _CORE_FILE_CACHE[cache_key], sig, ""
    try:
        doc = json.loads(target.read_bytes().decode("utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        with _CACHE_LOCK:
            _CORE_FILE_CACHE[cache_key] = None
        return None, sig, "invalid"
    info = _core_doc_info(doc)
    with _CACHE_LOCK:
        _CORE_FILE_CACHE[cache_key] = info
    return info, sig, "" if info is not None else "invalid"


def _base_list_fallback_info(path: Path | str | None) -> tuple[dict[str, Any] | None, str]:
    """已验证的精简基础名单：必须带 core_roster 来源与一致的 coreRoster 排除元数据。"""
    if path is None or not str(path).strip():
        return None, "absent"
    target = Path(path)
    try:
        if target.is_symlink():
            return None, "symlink"
        stat = target.stat()
    except OSError:
        return None, "missing"
    sig = f"{int(stat.st_mtime_ns)}:{int(stat.st_size)}"
    cache_key = (str(target.resolve()), int(stat.st_mtime_ns), int(stat.st_size))
    with _CACHE_LOCK:
        if cache_key in _BASE_LIST_FILE_CACHE:
            return _BASE_LIST_FILE_CACHE[cache_key], sig
    info: dict[str, Any] | None = None
    try:
        doc = json.loads(target.read_bytes().decode("utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        doc = None
    if isinstance(doc, Mapping) and doc.get("schema") == "wb04a-base-list-1":
        rows = doc.get("rows")
        sources = doc.get("sources")
        exclusions = doc.get("exclusions") if isinstance(doc.get("exclusions"), Mapping) else {}
        core_meta = exclusions.get("coreRoster") if isinstance(exclusions, Mapping) else None
        has_core_source = isinstance(sources, list) and any(
            isinstance(item, Mapping) and item.get("type") == "core_roster" for item in sources
        )
        season = doc.get("season")
        if (
            isinstance(rows, list)
            and rows
            and isinstance(core_meta, Mapping)
            and has_core_source
            and isinstance(season, int)
            and not isinstance(season, bool)
            and core_meta.get("publishedRows") == len(rows)
            and core_meta.get("publishable") is True
        ):
            ids: set[str] = set()
            valid_rows = True
            for row in rows:
                if not isinstance(row, Mapping):
                    valid_rows = False
                    break
                espn = str(row.get("espnId") or "").strip()
                key = str(row.get("playerKey") or "").strip()
                if not espn and key.startswith("espn:"):
                    espn = key[len("espn:") :]
                if not espn:
                    valid_rows = False
                    break
                ids.add(espn)
            if valid_rows and ids:
                policy_raw = core_meta.get("policy")
                policy: Mapping[str, Any] = policy_raw if isinstance(policy_raw, Mapping) else {}
                raw_limit = policy.get("topRankedLimit")
                limit = (
                    raw_limit
                    if isinstance(raw_limit, int)
                    and not isinstance(raw_limit, bool)
                    and raw_limit > 0
                    else 500
                )
                info = {
                    "ids": frozenset(ids),
                    "season": season,
                    "topLimit": limit,
                    "plan": str(core_meta.get("plan") or "") or None,
                    "members": len(ids),
                }
    with _CACHE_LOCK:
        _BASE_LIST_FILE_CACHE[cache_key] = info
    return info, sig


@dataclass(frozen=True)
class CoreMembership:
    ids: frozenset[str] | None
    signature: str
    source: str
    degraded: bool
    reason: str | None
    season: int | None
    top_limit: int
    plan: str | None
    members: int

    def status(self) -> dict[str, Any] | None:
        if self.source == "legacy":
            return None
        return {
            "source": self.source,
            "degraded": self.degraded,
            "reason": self.reason,
            "season": self.season,
            "topRankedLimit": self.top_limit,
            "plan": self.plan,
            "members": self.members,
        }


def resolve_core_membership(
    core_roster_path: Path | str | None,
    *,
    previous_core_path: Path | str | None = None,
    base_list_path: Path | str | None = None,
) -> CoreMembership:
    """解析核心名单：主文件 → 上一份有效核心名单 → 已验证精简基础名单 → 不可用。"""
    if core_roster_path is None or not str(core_roster_path).strip():
        return CoreMembership(None, "", "legacy", False, None, None, 500, None, 0)
    primary = Path(core_roster_path)
    info, sig, err = _read_core_info(primary)
    if info is not None:
        return CoreMembership(
            info["ids"],
            f"core:{sig}",
            "core",
            False,
            None,
            info["season"],
            info["topLimit"],
            info["plan"],
            info["members"],
        )
    previous = (
        Path(previous_core_path)
        if previous_core_path
        else primary.with_name(f"{primary.stem}.prev{primary.suffix or '.json'}")
    )
    prev_info, prev_sig, _ = _read_core_info(previous)
    if prev_info is not None:
        return CoreMembership(
            prev_info["ids"],
            f"previous:{prev_sig}",
            "previous",
            True,
            "core_file_missing" if err == "missing" else "core_file_invalid",
            prev_info["season"],
            prev_info["topLimit"],
            prev_info["plan"],
            prev_info["members"],
        )
    base_target = Path(base_list_path) if base_list_path else primary.parent / "base-list.json"
    base_info, base_sig = _base_list_fallback_info(base_target)
    if base_info is not None:
        return CoreMembership(
            base_info["ids"],
            f"base_list:{base_sig}",
            "base_list",
            True,
            "core_unavailable_using_base_list",
            base_info["season"],
            base_info["topLimit"],
            base_info["plan"],
            base_info["members"],
        )
    return CoreMembership(
        None,
        f"unavailable:{err}:{sig}",
        "unavailable",
        True,
        "core_roster_unavailable",
        None,
        500,
        None,
        0,
    )


def load_core_members(
    core_roster_path: Path | str | None,
    *,
    previous_core_path: Path | str | None = None,
    base_list_path: Path | str | None = None,
) -> tuple[frozenset[str] | None, str]:
    """兼容辅助：返回有效核心成员集合与签名；核心不可用时返回 (None, signature)。"""
    membership = resolve_core_membership(
        core_roster_path,
        previous_core_path=previous_core_path,
        base_list_path=base_list_path,
    )
    return membership.ids, membership.signature
