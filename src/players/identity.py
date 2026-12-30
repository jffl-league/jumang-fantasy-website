"""WB-03A 统一球员身份规则（`center-identity.js` 的 Python 同构实现 + 基础身份键）。

纯函数模块：不读写文件、不联网、不接触凭据；供注册表、离线审计与测试复用。
"""

from __future__ import annotations

import json
import math
import re
import unicodedata
from collections.abc import Mapping, Sequence
from typing import Any

from src.common.constants import PRO_TEAM

SCHEMA = "wb02-identity-index-1"
SOURCE_TEAM_ALIASES: dict[str, str] = {
    "LAR": "LA",
    "WSH": "WAS",
    "JAC": "JAX",
    "LVR": "LV",
    "ARZ": "ARI",
    "HST": "HOU",
    "CLV": "CLE",
}
TEAM_ENTITY_POSITIONS: frozenset[str] = frozenset({"D/ST", "DST", "DEF"})
GENERATIONAL_SUFFIXES: frozenset[str] = frozenset({"jr", "sr", "ii", "iii", "iv", "v"})
MAX_SAFE_INTEGER = 2**53 - 1
GSIS_ID_PATTERN = re.compile(r"^00-\d{7}$")
NEGATIVE_INT_PATTERN = re.compile(r"^-\d+$")

NFL_TEAM_CODES: frozenset[str] = frozenset(PRO_TEAM.values())
_TEAM_CODE_ALIASES: dict[str, str] = {
    "LA": "LAR",
    "WAS": "WSH",
    "LVR": "LV",
    "ARZ": "ARI",
    "HST": "HOU",
    "CLV": "CLE",
    "JAC": "JAX",
}
_TEAM_CODE_BY_ID: dict[int, str] = {int(key): str(value) for key, value in PRO_TEAM.items()}


def normalize_atlas_id(value: Any) -> str:
    """官方图鉴 ID 仅接受字符串，等价 JS `normalizeAtlasId`。"""
    return value.strip() if isinstance(value, str) else ""


def _string(value: Any) -> str:
    return "" if value is None else str(value)


def is_team_entity_record(record: Any) -> bool:
    """判断记录是否声明为球队实体（位置 D/ST 或显式团队标记）。"""
    if not isinstance(record, Mapping):
        return False
    if record.get("isTeamEntity") is True or record.get("entityType") in ("team", "team_entity"):
        return True
    pos_value: Any = None
    for key in ("position", "pos", "rawPos"):
        candidate = record.get(key)
        if candidate is not None:
            pos_value = candidate
            break
    pos = _string(pos_value).strip().upper()
    if pos in TEAM_ENTITY_POSITIONS:
        return True
    name = _string(record.get("name")).strip().upper()
    return name == "D/ST" or bool(re.search(r"\bD/ST\s*$", name))


def classify_espn_id(value: Any) -> dict[str, str]:
    """校验个人 ESPN ID；返回 `{status, espnId, reason}`（与 JS 同构）。"""
    if value is None:
        return {"status": "missing", "espnId": "", "reason": "missing"}
    if isinstance(value, bool):
        return {"status": "invalid", "espnId": "", "reason": "boolean"}
    if isinstance(value, (int, float)):
        if isinstance(value, float) and math.isnan(value):
            return {"status": "invalid", "espnId": "", "reason": "not_a_number"}
        if isinstance(value, float) and math.isinf(value):
            return {"status": "invalid", "espnId": "", "reason": "not_finite"}
        if value == 0:
            return {"status": "invalid", "espnId": "", "reason": "zero"}
        if value < 0:
            return {"status": "invalid", "espnId": "", "reason": "negative"}
        if isinstance(value, float) and not value.is_integer():
            return {"status": "invalid", "espnId": "", "reason": "decimal"}
        numeric = int(value)
        if numeric > MAX_SAFE_INTEGER:
            return {"status": "invalid", "espnId": "", "reason": "out_of_safe_range"}
        return {"status": "ok", "espnId": str(numeric), "reason": ""}
    if isinstance(value, str):
        if not value.strip():
            return {"status": "missing", "espnId": "", "reason": "blank"}
        if value != value.strip():
            return {"status": "invalid", "espnId": "", "reason": "surrounding_whitespace"}
        if re.match(r"^[+-]", value):
            return {"status": "invalid", "espnId": "", "reason": "sign_prefix"}
        if re.match(r"^\d+[eE][+-]?\d+$", value):
            return {"status": "invalid", "espnId": "", "reason": "scientific_notation"}
        if re.match(r"^\d*\.\d+$|^\d+\.\d*$", value):
            return {"status": "invalid", "espnId": "", "reason": "decimal"}
        if not re.match(r"^\d+$", value):
            return {"status": "invalid", "espnId": "", "reason": "non_decimal"}
        numeric = int(value)
        if numeric == 0:
            return {"status": "invalid", "espnId": "", "reason": "zero"}
        if numeric > MAX_SAFE_INTEGER:
            return {"status": "invalid", "espnId": "", "reason": "out_of_safe_range"}
        return {"status": "ok", "espnId": str(numeric), "reason": ""}
    return {"status": "invalid", "espnId": "", "reason": "unsupported_type"}


def classify_source_id(value: Any, record: Any = None) -> dict[str, str]:
    if is_team_entity_record(record):
        return {"status": "team_entity", "espnId": "", "reason": "explicit_team_marker"}
    return classify_espn_id(value)


def normalize_name(value: Any) -> str:
    text = unicodedata.normalize("NFKD", _string(value))
    text = "".join(ch for ch in text if not 0x0300 <= ord(ch) <= 0x036F)
    text = text.lower().replace("\u2019", "").replace("'", "").replace("`", "").replace(".", "")
    text = "".join(ch if ch.isalnum() else " " for ch in text)
    return " ".join(text.split())


def normalize_team(value: Any) -> str:
    return _string(value).strip().upper()


def _strip_suffix_tokens(tokens: list[str]) -> list[str]:
    out = list(tokens)
    while len(out) > 1 and out[-1] in GENERATIONAL_SUFFIXES:
        out.pop()
    return out


def name_compare_kind(source_name: Any, atlas_name: Any) -> str:
    source = normalize_name(source_name)
    atlas = normalize_name(atlas_name)
    if not source or not atlas:
        return "missing"
    if source == atlas:
        return "same"
    source_tokens = _strip_suffix_tokens(source.split(" "))
    atlas_tokens = _strip_suffix_tokens(atlas.split(" "))
    if " ".join(source_tokens) == " ".join(atlas_tokens):
        return "variant"
    if len(source_tokens) == len(atlas_tokens):
        compatible = True
        for token, other in zip(source_tokens, atlas_tokens, strict=True):
            if token == other:
                continue
            if not (
                min(len(token), len(other)) >= 3
                and (token.startswith(other) or other.startswith(token))
            ):
                compatible = False
                break
        if compatible:
            return "variant"
    return "mismatch"


def team_compare_kind(source_team: Any, atlas_team: Any) -> str:
    source = normalize_team(source_team)
    atlas = normalize_team(atlas_team)
    if not source or not atlas:
        return "missing"
    if source == atlas:
        return "same"
    if SOURCE_TEAM_ALIASES.get(source) == atlas or SOURCE_TEAM_ALIASES.get(atlas) == source:
        return "alias"
    return "changed"


def canonical_team_code(value: Any) -> str | None:
    """把已知 NFL 队码/别名归一为 PRO_TEAM 标准码；未知返回 None。"""
    code = normalize_team(value)
    if not code:
        return None
    if code in NFL_TEAM_CODES:
        return code
    return _TEAM_CODE_ALIASES.get(code)


def team_code_from_pro_team_id(value: Any) -> str | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        numeric = int(value)
    except (TypeError, ValueError):
        return None
    return _TEAM_CODE_BY_ID.get(numeric)


def is_gsis_id(value: Any) -> bool:
    return isinstance(value, str) and bool(GSIS_ID_PATTERN.match(value.strip()))


def is_negative_team_id(value: Any) -> int | None:
    """校验球队实体的负 ID；禁止取绝对值，非负或非整数返回 None。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value < 0 else None
    if isinstance(value, float) and value.is_integer():
        return int(value) if value < 0 else None
    if isinstance(value, str) and NEGATIVE_INT_PATTERN.match(value.strip()):
        return int(value.strip())
    return None


def resolve_personal_key(gsis_id: Any, espn_id: Any) -> dict[str, Any]:
    """基础个人身份键：GSIS 优先；否则唯一合法个人 ESPN ID；缺失进入待核对。"""
    gsis_raw = gsis_id.strip() if isinstance(gsis_id, str) else ""
    gsis_valid = bool(GSIS_ID_PATTERN.match(gsis_raw))
    espn_class = classify_espn_id(espn_id)
    espn_valid = espn_class["status"] == "ok"
    if gsis_valid:
        return {
            "status": "ok",
            "keyKind": "gsis",
            "playerKey": gsis_raw,
            "gsisId": gsis_raw,
            "espnId": espn_class["espnId"] if espn_valid else "",
            "aliases": [f"espn:{espn_class['espnId']}"] if espn_valid else [],
            "reason": "",
        }
    if espn_valid:
        return {
            "status": "ok",
            "keyKind": "espn",
            "playerKey": f"espn:{espn_class['espnId']}",
            "gsisId": "",
            "espnId": espn_class["espnId"],
            "aliases": [],
            "reason": "gsis_missing",
        }
    reasons = []
    if gsis_raw:
        reasons.append("gsis_invalid_format")
    else:
        reasons.append("gsis_missing")
    reasons.append(f"espn_{espn_class['status']}:{espn_class['reason']}")
    return {
        "status": "pending",
        "keyKind": "pending",
        "playerKey": "",
        "gsisId": "",
        "espnId": "",
        "aliases": [],
        "reason": ";".join(reasons),
    }


def resolve_team_entity(record: Any) -> dict[str, Any]:
    """球队实体身份：先判类型，再校验负 ID 与队码，生成 `DST:<队码>` 键。"""
    if not is_team_entity_record(record):
        return {
            "entityType": "not_team_entity",
            "isDst": False,
            "playerKey": "",
            "teamCode": "",
            "originalEspnId": None,
            "status": "not_team_entity",
            "reason": "",
        }
    raw_id = record.get("id") if isinstance(record, Mapping) else None
    team_raw = ""
    if isinstance(record, Mapping):
        for key in ("nflTeam", "team", "proTeam"):
            candidate = record.get(key)
            if candidate not in (None, ""):
                team_raw = _string(candidate)
                break
        if not team_raw:
            team_code = team_code_from_pro_team_id(record.get("proTeamId"))
            team_raw = team_code or ""
    team_code = canonical_team_code(team_raw)
    negative_id = is_negative_team_id(raw_id)
    if negative_id is None:
        return {
            "entityType": "team_entity",
            "isDst": True,
            "playerKey": "",
            "teamCode": team_code or "",
            "originalEspnId": raw_id,
            "status": "pending_review",
            "reason": "team_id_not_negative_integer",
        }
    if not team_code:
        return {
            "entityType": "team_entity",
            "isDst": True,
            "playerKey": "",
            "teamCode": "",
            "originalEspnId": negative_id,
            "status": "pending_review",
            "reason": "unknown_or_missing_team_code",
        }
    return {
        "entityType": "team_entity",
        "isDst": True,
        "playerKey": f"DST:{team_code}",
        "teamCode": team_code,
        "originalEspnId": negative_id,
        "status": "ok",
        "reason": "",
    }


def public_identity(identity: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not identity:
        return None
    return {
        "atlasId": identity.get("atlasId", ""),
        "espnId": identity.get("espnId") or None,
        "espnStatus": identity.get("espnStatus", "missing"),
        "name": identity.get("name", ""),
        "team": identity.get("team", ""),
        "pos": identity.get("pos", ""),
        "rawPos": identity.get("rawPos", ""),
        "conflict": bool(identity.get("conflict", False)),
        "conflictReasons": list(identity.get("conflictReasons", [])),
        "duplicateRowCount": identity.get("duplicateRowCount", 0),
    }


def _normalize_row_info(raw: Any, index: int) -> dict[str, Any]:
    record = raw if isinstance(raw, Mapping) else {}
    team_entity = is_team_entity_record(record)
    if team_entity:
        espn_class = {"status": "team_entity", "espnId": "", "reason": "explicit_team_marker"}
    else:
        espn_class = classify_espn_id(record.get("espnId"))
    return {
        "index": index,
        "raw": record,
        "teamEntity": team_entity,
        "espnClass": espn_class,
        "name": _string(record.get("name")).strip(),
        "team": _string(record.get("team")).strip(),
        "pos": _string(record.get("pos")).strip(),
        "rawPos": _string(record.get("rawPos")).strip(),
    }


def _row_signature(info: Mapping[str, Any]) -> str:
    espn_class = info["espnClass"]
    return json.dumps(
        [
            espn_class["status"],
            espn_class["espnId"],
            info["name"],
            info["team"],
            info["pos"],
            info["rawPos"],
        ],
        ensure_ascii=False,
    )


def build_identity_index(roster: Any) -> dict[str, Any]:
    """按官方图鉴 890 名录构建双向身份索引（与 JS `buildIdentityIndex` 同构）。"""
    rows = (
        list(roster)
        if isinstance(roster, Sequence) and not isinstance(roster, (str, bytes))
        else []
    )
    grouped: dict[str, list[int]] = {}
    missing_atlas_rows: list[int] = []
    for index, item in enumerate(rows):
        raw = item if isinstance(item, Mapping) else {}
        atlas_id = normalize_atlas_id(raw.get("id"))
        if not atlas_id:
            missing_atlas_rows.append(index)
            continue
        grouped.setdefault(atlas_id, []).append(index)

    diagnostics: dict[str, Any] = {
        "totalRows": len(rows),
        "missingAtlasIdRows": len(missing_atlas_rows),
        "missingAtlasRowIndexes": missing_atlas_rows,
        "duplicateAtlasGroups": [],
        "conflicts": [],
        "sameNameGroups": [],
    }
    by_atlas_id: dict[str, dict[str, Any]] = {}
    espn_buckets: dict[str, set[str]] = {}
    atlas_ids = sorted(grouped)

    for atlas_id in atlas_ids:
        infos = [
            _normalize_row_info(rows[i] if i < len(rows) else {}, i) for i in grouped[atlas_id]
        ]
        infos.sort(key=_row_signature)
        primary = infos[0]
        duplicate_count = len(infos)
        if duplicate_count > 1:
            diagnostics["duplicateAtlasGroups"].append(
                {
                    "atlasId": atlas_id,
                    "rowCount": duplicate_count,
                    "extraRowCount": duplicate_count - 1,
                    "sourceIndexes": sorted(info["index"] for info in infos),
                }
            )
        signatures = {_row_signature(info) for info in infos}
        team_entity = bool(primary["teamEntity"])
        valid_espn_ids = sorted(
            {
                info["espnClass"]["espnId"]
                for info in infos
                if not info["teamEntity"] and info["espnClass"]["status"] == "ok"
            }
        )
        invalid_reasons = sorted(
            {
                info["espnClass"]["reason"]
                for info in infos
                if info["espnClass"]["status"] == "invalid"
            }
        )
        has_missing_espn = any(info["espnClass"]["status"] == "missing" for info in infos)
        conflict_reasons: list[str] = []
        if team_entity:
            if not all(info["teamEntity"] for info in infos):
                conflict_reasons.append("mixed_team_entity_rows")
        else:
            if len(valid_espn_ids) > 1:
                conflict_reasons.append("atlas_id_multiple_espn_ids")
            if len(signatures) > 1:
                conflict_reasons.append("duplicate_atlas_id_rows_disagree")
            if valid_espn_ids and (invalid_reasons or has_missing_espn):
                extra = "atlas_id_espn_presence_disagrees"
                if extra not in conflict_reasons:
                    conflict_reasons.append(extra)
        espn_status = "missing"
        espn_id = ""
        if team_entity:
            espn_status = "team_entity"
        elif len(valid_espn_ids) > 1:
            espn_status = "conflict"
        elif len(valid_espn_ids) == 1:
            espn_status = "conflict" if conflict_reasons else "ok"
            espn_id = valid_espn_ids[0]
        elif invalid_reasons:
            espn_status = "invalid"
        conflict = bool(conflict_reasons)
        identity: dict[str, Any] = {
            "atlasId": atlas_id,
            "name": primary["name"],
            "team": primary["team"],
            "pos": primary["pos"],
            "rawPos": primary["rawPos"],
            "espnId": espn_id,
            "espnIds": valid_espn_ids,
            "espnStatus": espn_status,
            "conflict": conflict,
            "conflictReasons": conflict_reasons,
            "duplicateRowCount": duplicate_count,
            "sourceIndexes": sorted(info["index"] for info in infos),
            "teamEntity": team_entity,
        }
        by_atlas_id[atlas_id] = identity
        if not team_entity:
            for valid_id in valid_espn_ids:
                espn_buckets.setdefault(valid_id, set()).add(atlas_id)
        if conflict:
            diagnostics["conflicts"].append(
                {
                    "type": "atlas_id",
                    "atlasId": atlas_id,
                    "reasons": list(conflict_reasons),
                    "espnIds": list(valid_espn_ids),
                }
            )

    by_espn_id: dict[str, dict[str, Any]] = {}
    for espn_id in sorted(espn_buckets):
        atlas_ids_for_espn = sorted(espn_buckets[espn_id])
        identities = [by_atlas_id[aid] for aid in atlas_ids_for_espn]
        if len(atlas_ids_for_espn) > 1:
            for identity in identities:
                if "espn_id_multiple_atlas_ids" not in identity["conflictReasons"]:
                    identity["conflictReasons"].append("espn_id_multiple_atlas_ids")
                identity["conflict"] = True
                identity["espnStatus"] = "conflict"
                diagnostics["conflicts"].append(
                    {
                        "type": "espn_id",
                        "espnId": espn_id,
                        "atlasIds": list(atlas_ids_for_espn),
                        "reasons": ["espn_id_multiple_atlas_ids"],
                    }
                )
        is_conflict = any(identity["conflict"] for identity in identities)
        if is_conflict:
            for identity in identities:
                identity["conflict"] = True
                if identity["espnStatus"] != "team_entity":
                    identity["espnStatus"] = "conflict"
            by_espn_id[espn_id] = {
                "status": "conflict",
                "espnId": espn_id,
                "atlasIds": atlas_ids_for_espn,
                "candidates": [public_identity(identity) for identity in identities],
            }
        else:
            by_espn_id[espn_id] = {
                "status": "resolved",
                "espnId": espn_id,
                "atlasId": atlas_ids_for_espn[0],
                "atlasIds": atlas_ids_for_espn,
            }

    name_word_index: dict[str, set[str]] = {}
    same_name_buckets: dict[str, list[str]] = {}
    for atlas_id in atlas_ids:
        identity = by_atlas_id[atlas_id]
        normalized_name = normalize_name(identity["name"])
        if not normalized_name:
            continue
        same_name_buckets.setdefault(normalized_name, []).append(atlas_id)
        for word in normalized_name.split(" "):
            name_word_index.setdefault(word, set()).add(atlas_id)
    for normalized_name in sorted(same_name_buckets):
        ids = same_name_buckets[normalized_name]
        if len(ids) > 1:
            diagnostics["sameNameGroups"].append(
                {"normalizedName": normalized_name, "atlasIds": sorted(ids)}
            )

    unique_espn_id_count = sum(1 for bucket in by_espn_id.values() if bucket.get("atlasIds"))
    missing_espn_count = 0
    invalid_espn_count = 0
    team_entity_count = 0
    for identity in by_atlas_id.values():
        if identity["teamEntity"]:
            team_entity_count += 1
        elif identity["espnStatus"] == "missing":
            missing_espn_count += 1
        elif identity["espnStatus"] == "invalid":
            invalid_espn_count += 1

    def _conflict_sort_key(item: Mapping[str, Any]) -> str:
        key = item.get("atlasId") or item.get("espnId") or ""
        return f"{item.get('type', '')}|{key}|{','.join(item.get('reasons', []))}"

    diagnostics["conflicts"] = sorted(diagnostics["conflicts"], key=_conflict_sort_key)
    diagnostics.update(
        {
            "uniqueAtlasIdCount": len(by_atlas_id),
            "uniqueEspnIdCount": unique_espn_id_count,
            "missingEspnIdCount": missing_espn_count,
            "invalidEspnIdCount": invalid_espn_count,
            "teamEntityCount": team_entity_count,
            "duplicateAtlasGroupCount": len(diagnostics["duplicateAtlasGroups"]),
            "duplicateAtlasExtraRowCount": sum(
                group["extraRowCount"] for group in diagnostics["duplicateAtlasGroups"]
            ),
            "conflictCount": len(diagnostics["conflicts"]),
            "sameNameGroupCount": len(diagnostics["sameNameGroups"]),
        }
    )
    return {
        "schema": SCHEMA,
        "totalRows": len(rows),
        "byAtlasId": by_atlas_id,
        "byEspnId": by_espn_id,
        "nameWordIndex": {word: sorted(ids) for word, ids in name_word_index.items()},
        "nameWords": sorted(name_word_index),
        "diagnostics": diagnostics,
    }


def resolve_atlas_id(index: Mapping[str, Any] | None, atlas_id_value: Any) -> dict[str, Any]:
    atlas_id = normalize_atlas_id(atlas_id_value)
    if not atlas_id:
        return {
            "status": "invalid",
            "atlasId": "",
            "espnId": None,
            "conflict": False,
            "conflictReasons": [],
            "identity": None,
        }
    by_atlas = index.get("byAtlasId") if isinstance(index, Mapping) else None
    identity = by_atlas.get(atlas_id) if isinstance(by_atlas, Mapping) else None
    if not identity:
        return {
            "status": "not_found",
            "atlasId": atlas_id,
            "espnId": None,
            "conflict": False,
            "conflictReasons": [],
            "identity": None,
        }
    return {
        "status": "conflict" if identity.get("conflict") else "resolved",
        "atlasId": identity.get("atlasId", ""),
        "espnId": identity.get("espnId") or None,
        "espnStatus": identity.get("espnStatus", "missing"),
        "conflict": bool(identity.get("conflict", False)),
        "conflictReasons": list(identity.get("conflictReasons", [])),
        "identity": public_identity(identity),
    }


def _review_flags(identity: Mapping[str, Any], opts: Mapping[str, Any]) -> dict[str, Any]:
    flags: list[str] = []
    team_value = opts.get("team")
    name_value = opts.get("name")
    team_provided = team_value is not None and team_value != ""
    name_provided = name_value is not None and name_value != ""
    source_team = None
    team_kind = None
    if team_provided:
        source_team = normalize_team(team_value)
        team_kind = team_compare_kind(source_team, identity.get("team"))
        if team_kind == "alias":
            flags.append("teamCodeAlias")
        elif team_kind == "changed":
            flags.append("teamChanged")
    name_kind = "missing"
    if name_provided:
        name_kind = name_compare_kind(name_value, identity.get("name"))
        if name_kind == "mismatch":
            flags.append("nameMismatch")
    return {"flags": flags, "sourceTeam": source_team, "teamKind": team_kind, "nameKind": name_kind}


def resolve_espn_id(
    index: Mapping[str, Any] | None,
    value: Any,
    opts: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    options = dict(opts or {})
    record = options.get("record") if isinstance(options.get("record"), Mapping) else None
    espn_class = classify_source_id(value, record)
    if espn_class["status"] == "team_entity":
        return {
            "status": "team_entity",
            "espnId": None,
            "atlasId": None,
            "conflict": False,
            "reason": espn_class["reason"],
            "candidates": [],
            "identity": None,
            "flags": [],
        }
    if espn_class["status"] in ("missing", "invalid"):
        return {
            "status": espn_class["status"],
            "espnId": None,
            "atlasId": None,
            "conflict": False,
            "reason": espn_class["reason"],
            "candidates": [],
            "identity": None,
            "flags": [],
        }
    espn_id = espn_class["espnId"]
    by_espn = index.get("byEspnId") if isinstance(index, Mapping) else None
    bucket = by_espn.get(espn_id) if isinstance(by_espn, Mapping) else None
    if not bucket:
        return {
            "status": "not_found",
            "espnId": espn_id,
            "atlasId": None,
            "conflict": False,
            "candidates": [],
            "identity": None,
            "flags": [],
        }
    if bucket.get("status") == "conflict":
        candidates = []
        for candidate in bucket.get("candidates", []):
            if candidate:
                copy = dict(candidate)
                copy["conflictReasons"] = list(candidate.get("conflictReasons", []))
                candidates.append(copy)
            else:
                candidates.append(None)
        return {
            "status": "conflict",
            "espnId": espn_id,
            "atlasId": None,
            "conflict": True,
            "candidates": candidates,
            "identity": None,
            "flags": [],
        }
    raw_by_atlas = index.get("byAtlasId") if isinstance(index, Mapping) else None
    by_atlas: Mapping[str, Any] = raw_by_atlas if isinstance(raw_by_atlas, Mapping) else {}
    identity = by_atlas.get(bucket.get("atlasId"))
    if not isinstance(identity, Mapping) or identity.get("conflict"):
        candidates = [
            public_identity(by_atlas.get(atlas_id)) for atlas_id in bucket.get("atlasIds", [])
        ]
        return {
            "status": "conflict",
            "espnId": espn_id,
            "atlasId": None,
            "conflict": True,
            "candidates": [item for item in candidates if item],
            "identity": None,
            "flags": [],
        }
    context = dict(options)
    if record:
        if context.get("team") is None:
            team = record.get("nflTeam")
            context["team"] = team if team is not None else record.get("team")
        if context.get("name") is None:
            context["name"] = record.get("name")
    review = _review_flags(identity, context)
    return {
        "status": "resolved",
        "espnId": espn_id,
        "atlasId": identity["atlasId"],
        "conflict": False,
        "identity": public_identity(identity),
        "flags": review["flags"],
        "needsReview": "teamChanged" in review["flags"] or "nameMismatch" in review["flags"],
        "sourceTeam": review["sourceTeam"],
        "teamCompare": review["teamKind"],
        "nameCompare": review["nameKind"],
    }


def find_name_candidates(index: Mapping[str, Any] | None, query: Any) -> list[dict[str, Any]]:
    if not isinstance(index, Mapping) or not isinstance(index.get("nameWords"), Sequence):
        return []
    tokens = [token for token in normalize_name(query).split(" ") if token]
    if not tokens:
        return []
    matched_ids: set[str] | None = None
    word_index = index.get("nameWordIndex", {})
    for token in tokens:
        ids: set[str] = set()
        for word in index.get("nameWords", []):
            if word.startswith(token) or (len(token) >= 3 and token in word):
                ids.update(word_index.get(word, []))
        if not ids:
            return []
        matched_ids = ids if matched_ids is None else matched_ids & ids
        if not matched_ids:
            return []
    by_atlas = index.get("byAtlasId", {})
    out: list[dict[str, Any]] = []
    for atlas_id in sorted(matched_ids or set()):
        item = public_identity(by_atlas.get(atlas_id))
        if item:
            out.append(item)
    return out
