"""2026 历史选秀参考榜（archive_reference）只读运行时适配器。

- 与真实选秀复盘（recap）及 2027 赛季快照（snapshot）明确区分；绝不跨年回填。
- 直接读取 ``top400.json`` 同构文件，绝不改写 ``usage`` / ``publishable`` / ``published``。
- 正式发布门禁 G1–G4 独立核实：G2/G3 未通过时正式路径仅返回明确空态（200, state=empty），
  不返回任何离线榜单行；仅当管理员在本地非 prod 环境显式开启
  ``JFFL_ARCHIVE_REFERENCE_PREVIEW=1`` 时才返回全部可用行供本地隔离预览。
- WB-12.1-F：新增独立的 2026 历史参考榜批次批准路径，以项目负责人对指定冻结批次的
  批次级确认（绑定 season/dataType/文件 SHA-256/批准用途/允许字段/适用环境/有效期）
  替代逐行 published=true 的内部测试准入口径；该路径只输出 state=approved 的内部
  测试展示态，不伪装为 ESPN 官方发布或外部公开再发布授权，也不影响 2027 正式快照。
- WB-12.1-G：新增「正式公开展示批准」路径（纯批准文件驱动、无新增环境变量）：同目录存在
  approvedUsage=public_historical_reference、publicDisplayAllowed=true、allowedEnvironments
  明确包含当前环境（dev/prod）且 sha256 匹配冻结文件的批准记录时，返回 state=ok 的正式
  历史参考榜；保留原始 G1–G4 审计结果、ESPN published 真实值与 draftDayVerified=false。
  内部测试批准（internal_test_display）仍仅限 Dev 且需显式开关，不因环境范围扩大而升级。
- 存档可用不足 400 人时如实返回 ``availableCount``，不伪造或补齐缺失顺位。
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

REFERENCE_SCHEMA = "jffl-draft-reference-1"
REFERENCE_FILE_NAME = "draft-reference-2026.json"
REFERENCE_APPROVAL_FILE_NAME = "draft-reference-2026.approval.json"
REFERENCE_APPROVAL_SCHEMA = "jffl-draft-reference-approval-1"
REFERENCE_APPROVAL_ENV = "JFFL_ARCHIVE_REFERENCE_APPROVAL_2026"
REFERENCE_APPROVAL_DATA_TYPE = "historical_reference"
REFERENCE_APPROVAL_USAGE_INTERNAL = "internal_test_display"
REFERENCE_APPROVAL_USAGE = REFERENCE_APPROVAL_USAGE_INTERNAL
REFERENCE_APPROVAL_USAGE_PUBLIC = "public_historical_reference"
REFERENCE_APPROVAL_USAGES = (
    REFERENCE_APPROVAL_USAGE_INTERNAL,
    REFERENCE_APPROVAL_USAGE_PUBLIC,
)
REFERENCE_APPROVAL_REQUIRED_DERIVED = (
    "referenceRound",
    "pickAssociation",
    "sourceNote",
    "versionNote",
)
REFERENCE_APPROVAL_EXPIRY_CAP = date(2027, 4, 30)
REFERENCE_PREVIEW_ENV = "JFFL_ARCHIVE_REFERENCE_PREVIEW"
REFERENCE_PREVIEW_ENV_NAME = "dev"
RUNTIME_ENV_MARKERS = ("dev", "prod")
KNOWN_ENVIRONMENTS = RUNTIME_ENV_MARKERS
REFERENCE_SEASON = 2026
EXPECTED_COUNT = 400
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_APPROVAL_BYTES = 64 * 1024
MAX_ID_LENGTH = 32

TITLE = "2026 选秀历史参考榜"
SOURCE_TEXT = "JFFL V1.3.2 历史存档及补充排名 · 原榜参考 ESPN Live Draft Trends · 非选秀日核验快照"
FREEZE_NOTE = "2026-12-20 为交付包冻结日，非选秀日核验时点；不得当作开选当天 ADP 或工资帽价格。"

_PROJECTED_FIELDS = (
    "displayRank",
    "espnRawStandardRank",
    "espnId",
    "name",
    "position",
    "eligiblePositions",
    "archiveTeam",
    "archivePosition",
    "archiveKey",
)


class ReferenceDataError(ValueError):
    """历史参考榜文件损坏或结构非法。"""


def _base_meta() -> dict[str, Any]:
    return {
        "schema": REFERENCE_SCHEMA,
        "mode": "archive_reference",
        "season": REFERENCE_SEASON,
        "title": TITLE,
        "sourceText": SOURCE_TEXT,
        "archiveDate": "2026-12-20",
        "freezeNote": FREEZE_NOTE,
        "draftDayVerified": False,
    }


def _project_row(row: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in _PROJECTED_FIELDS:
        if key not in row:
            continue
        value = row[key]
        if key == "displayRank":
            out[key] = int(value)
        elif key == "espnRawStandardRank":
            # 可选字段：仅接受整数型原始 STANDARD 排名；缺失或非法类型不伪造。
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            if int(value) != value:
                continue
            out[key] = int(value)
        elif key == "espnId":
            out[key] = str(value).strip()
        elif key == "eligiblePositions":
            out[key] = [str(p).strip().upper() for p in (value or []) if str(p).strip()]
        else:
            out[key] = str(value if value is not None else "").strip()
    out["espnId"] = str(row.get("espnId", "")).strip()
    return out


def _validate_doc(doc: Any) -> list[dict[str, Any]]:
    if not isinstance(doc, dict) or not isinstance(doc.get("rows"), list):
        raise ReferenceDataError("reference_schema_invalid")
    rows: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    seen_ranks: set[int] = set()
    for raw in doc["rows"]:
        if not isinstance(raw, dict):
            raise ReferenceDataError("reference_row_invalid")
        rank = raw.get("displayRank")
        if isinstance(rank, bool) or not isinstance(rank, (int, float)):
            raise ReferenceDataError("reference_rank_invalid")
        if not 1 <= rank <= 500 or int(rank) != rank:
            raise ReferenceDataError("reference_rank_invalid")
        display_rank = int(rank)
        espn_id = str(raw.get("espnId", "")).strip()
        name = str(raw.get("name") or "").strip()
        if not espn_id or len(espn_id) > MAX_ID_LENGTH or not name:
            raise ReferenceDataError("reference_identity_missing")
        if espn_id in seen_ids or display_rank in seen_ranks:
            raise ReferenceDataError("reference_duplicate_key")
        seen_ids.add(espn_id)
        seen_ranks.add(display_rank)
        rows.append(_project_row(raw))
    rows.sort(key=lambda r: int(r["displayRank"]))
    return rows


def evaluate_reference_gates(doc: Mapping[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    """按 G1–G4 评估历史参考榜正式展示条件（只读评估，不改写任何输入标记）。"""
    raw_rows_val = doc.get("rows")
    raw_rows: list[Any] = list(raw_rows_val) if isinstance(raw_rows_val, list) else []
    usage = str(doc.get("usage") or "").strip().lower()
    offline_rows = sum(
        1
        for r in raw_rows
        if isinstance(r, Mapping) and str(r.get("usage") or usage).strip().lower() == "offline_only"
    )
    published_true = sum(
        1 for r in raw_rows if isinstance(r, Mapping) and r.get("published") is True
    )
    g1_ok = bool(str(doc.get("source") or "").strip()) and bool(
        str(doc.get("archiveDate") or "").strip()
    )
    g2_ok = bool(raw_rows) and published_true == len(raw_rows)
    g3_ok = usage != "offline_only" and offline_rows == 0
    g4_ok = doc.get("season") == REFERENCE_SEASON
    missing_evidence: list[str] = []
    if not g2_ok:
        missing_evidence.append(
            f"字段级发布凭据缺失：仅 {published_true}/{len(raw_rows)} 行具备 published=true 的正式发布记录"
        )
    if not g3_ok:
        missing_evidence.append(
            f"字段级公开展示授权与用途凭据缺失：池级 usage={usage or '未标注'}、"
            f"offline_only 行数 {offline_rows}/{len(raw_rows)}"
        )
    if not g4_ok:
        missing_evidence.append("赛季口径非 2026，禁止跨年回填到 2026 参考榜")
    if not bool(doc.get("draftDayVerified")):
        missing_evidence.append(
            "如主张选秀日快照属性需补充选秀日时点核验；否则须始终以「非选秀日核验快照」历史参考名义展示"
        )
    return {
        "G1": {
            "status": "pass" if g1_ok else "fail",
            "reason": "已记录存档来源、冻结日期与文件 SHA256，可离线追溯展示顺序；不单独证明选秀日快照或公开展示授权。",
        },
        "G2": {
            "status": "pass" if g2_ok else "fail",
            "reason": "全部行具备 published=true 发布记录"
            if g2_ok
            else f"published=true 仅 {published_true}/{len(raw_rows)}；未发布数据不得冒充已发布榜单上线。",
        },
        "G3": {
            "status": "pass" if g3_ok else "fail",
            "reason": "无 offline_only 行且池级用途非 offline_only"
            if g3_ok
            else f"池级 usage={usage or '未标注'}、offline_only 行 {offline_rows} 行，字段级公开展示授权未证明。",
        },
        "G4": {
            "status": "pass" if g4_ok else "fail",
            "reason": f"存档赛季 {doc.get('season')} 与参考榜赛季 {REFERENCE_SEASON} 一致。",
        },
        "publishable": g1_ok and g2_ok and g3_ok and g4_ok,
        "admission": "public_allowed"
        if (g1_ok and g2_ok and g3_ok and g4_ok)
        else "offline_reference_only",
        "sourcePublishableFlag": doc.get("publishable"),
        "usage": doc.get("usage"),
        "publishedTrueCount": published_true,
        "offlineOnlyRows": offline_rows,
        "missingEvidence": missing_evidence,
    }


def _is_link(path: Path) -> bool:
    """符号链接（POSIX symlink / Windows symlink 或 junction）一律视为越界风险。"""
    try:
        if path.is_symlink():
            return True
        is_junction = getattr(os.path, "isjunction", None)
        return bool(is_junction and is_junction(path))
    except OSError:
        return False


def _first_symlink_component(path: Path) -> Path | None:
    """返回路径中第一个已存在的链接组件（防止通过目录链接越界读取其他环境）。"""
    parts = path.parts
    if not parts:
        return None
    current = Path(parts[0])
    for part in parts[1:]:
        current = current / part
        try:
            if _is_link(current):
                return current
        except OSError:
            return None
        if not current.exists():
            break
    return None


def _path_has_cross_env(parts: tuple[str, ...], env_name: str) -> bool:
    """路径中出现 dev/prod 运行时目录标记时，必须与当前环境一致，禁止跨环境读取。"""
    markers = [p.lower() for p in parts if p.lower() in RUNTIME_ENV_MARKERS]
    if not markers:
        return False
    target = env_name.strip().lower()
    return any(marker != target for marker in markers)


def _resolve_file(
    root: Path | str | None,
    draft_data_dir: Path | str | None,
    site_dir: Path | str | None,
    env_name: str,
    *,
    file_name: str = REFERENCE_FILE_NAME,
) -> Path | None:
    if not draft_data_dir:
        return None
    try:
        raw = str(draft_data_dir).strip()
        if not raw:
            return None
        lexical = Path(os.path.abspath(str(Path(raw).expanduser())))
        if _first_symlink_component(lexical) is not None:
            return None
        base = lexical.resolve()
        scopes: list[tuple[Path, Path]] = []
        if root is not None:
            root_abs = Path(os.path.abspath(str(root)))
            scopes.append((root_abs, root_abs.resolve()))
        if site_dir is not None:
            site_raw = str(site_dir).strip()
            if site_raw:
                site_abs = Path(os.path.abspath(str(Path(site_raw).expanduser())))
                scopes.append((site_abs, site_abs.resolve()))
        for scope_abs, scope_resolved in scopes:
            if base == scope_resolved or base.is_relative_to(scope_resolved):
                return None
            if lexical == scope_abs or lexical.is_relative_to(scope_abs):
                return None
        if _path_has_cross_env(base.parts, str(env_name)):
            return None
        target = base / file_name
        if _is_link(target) or not target.is_file():
            return None
        resolved = target.resolve()
        if resolved.parent != base:
            return None
        return resolved
    except OSError:
        return None


def _parse_approval_date(value: Any) -> date | None:
    if not isinstance(value, str) or len(value.strip()) != 10:
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return None


def _evaluate_approval_record(
    record: Any,
    *,
    digest: str,
    env_name: str,
    today: date | None = None,
) -> dict[str, Any]:
    """校验 2026 历史参考榜批准记录（内部测试 / 正式公开展示两种用途，只读）。"""
    if not isinstance(record, Mapping):
        raise ReferenceDataError("reference_approval_invalid")
    if record.get("schema") != REFERENCE_APPROVAL_SCHEMA:
        raise ReferenceDataError("reference_approval_invalid")
    season_raw = record.get("season")
    if isinstance(season_raw, bool) or season_raw != REFERENCE_SEASON:
        raise ReferenceDataError("reference_approval_scope_invalid")
    if str(record.get("dataType") or "").strip() != REFERENCE_APPROVAL_DATA_TYPE:
        raise ReferenceDataError("reference_approval_scope_invalid")
    if str(record.get("targetFile") or "").strip() != REFERENCE_FILE_NAME:
        raise ReferenceDataError("reference_approval_scope_invalid")
    usage = str(record.get("approvedUsage") or "").strip()
    if usage not in REFERENCE_APPROVAL_USAGES:
        raise ReferenceDataError("reference_approval_usage_not_allowed")
    public_display = record.get("publicDisplayAllowed")
    if usage == REFERENCE_APPROVAL_USAGE_INTERNAL:
        if public_display is not False:
            raise ReferenceDataError("reference_approval_public_display_forbidden")
        required_text = ("approvalId", "dataVersion", "source", "approvedBy", "approvedScope")
    else:
        if public_display is not True:
            raise ReferenceDataError("reference_approval_public_display_required")
        required_text = (
            "approvalId",
            "dataVersion",
            "source",
            "approvedBy",
            "approvedScope",
            "approvalBasis",
        )
    for key in required_text:
        if not str(record.get(key) or "").strip():
            raise ReferenceDataError("reference_approval_invalid")
    fields_raw = record.get("approvedFields")
    if not isinstance(fields_raw, list) or any(not isinstance(x, str) for x in fields_raw):
        raise ReferenceDataError("reference_approval_invalid")
    if set(fields_raw) != set(_PROJECTED_FIELDS):
        raise ReferenceDataError("reference_approval_fields_invalid")
    derived_raw = record.get("approvedDerivedFields")
    if not isinstance(derived_raw, list) or any(not isinstance(x, str) for x in derived_raw):
        raise ReferenceDataError("reference_approval_invalid")
    if set(derived_raw) != set(REFERENCE_APPROVAL_REQUIRED_DERIVED):
        raise ReferenceDataError("reference_approval_fields_invalid")
    envs_raw = record.get("allowedEnvironments")
    if not isinstance(envs_raw, list) or any(not isinstance(x, str) for x in envs_raw):
        raise ReferenceDataError("reference_approval_invalid")
    allowed_envs = [x.strip() for x in envs_raw if x.strip()]
    current_env = str(env_name).strip()
    if usage == REFERENCE_APPROVAL_USAGE_INTERNAL:
        # 内部测试批准永远只允许 dev；出现 prod/未知环境直接拒绝。
        if (
            current_env != REFERENCE_PREVIEW_ENV_NAME
            or current_env not in allowed_envs
            or set(allowed_envs) != {REFERENCE_PREVIEW_ENV_NAME}
        ):
            raise ReferenceDataError("reference_approval_env_not_allowed")
    else:
        # 正式公开展示：只允许经明确批准的已知环境（dev/prod），未知环境默认拒绝。
        if (
            not allowed_envs
            or any(env not in KNOWN_ENVIRONMENTS for env in allowed_envs)
            or current_env not in KNOWN_ENVIRONMENTS
            or current_env not in allowed_envs
        ):
            raise ReferenceDataError("reference_approval_env_not_allowed")
    approved_at = _parse_approval_date(record.get("approvedAt"))
    expires_at = _parse_approval_date(record.get("expiresAt"))
    if (
        approved_at is None
        or expires_at is None
        or expires_at < approved_at
        or expires_at > REFERENCE_APPROVAL_EXPIRY_CAP
    ):
        raise ReferenceDataError("reference_approval_invalid")
    recorded_sha = str(record.get("sha256") or "").strip().lower()
    if len(recorded_sha) != 64 or any(c not in "0123456789abcdef" for c in recorded_sha):
        raise ReferenceDataError("reference_approval_invalid")
    if recorded_sha != digest:
        raise ReferenceDataError("reference_approval_hash_mismatch")
    today_date = today or datetime.now(UTC).date()
    status = "expired" if today_date > expires_at else "active"
    excluded_raw = record.get("excludedFields")
    excluded = (
        [str(x) for x in excluded_raw if isinstance(x, str)]
        if isinstance(excluded_raw, list)
        else []
    )
    result: dict[str, Any] = {
        "schema": REFERENCE_APPROVAL_SCHEMA,
        "approvalId": str(record["approvalId"]).strip(),
        "season": REFERENCE_SEASON,
        "dataType": REFERENCE_APPROVAL_DATA_TYPE,
        "dataVersion": str(record["dataVersion"]).strip(),
        "sha256": recorded_sha,
        "source": str(record["source"]).strip(),
        "approvedUsage": usage,
        "approvedScope": str(record["approvedScope"]).strip(),
        "approvedFields": [str(x) for x in fields_raw],
        "approvedDerivedFields": [str(x) for x in derived_raw],
        "excludedFields": excluded,
        "allowedEnvironments": allowed_envs,
        "publicDisplayAllowed": usage == REFERENCE_APPROVAL_USAGE_PUBLIC,
        "approvedBy": str(record["approvedBy"]).strip(),
        "approvedAt": approved_at.isoformat(),
        "expiresAt": expires_at.isoformat(),
        "status": status,
    }
    if usage == REFERENCE_APPROVAL_USAGE_PUBLIC:
        result["approvalBasis"] = str(record["approvalBasis"]).strip()
    return result


def _empty_payload(
    reason: str, meta: Mapping[str, Any], extra: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        **_base_meta(),
        **meta,
        "state": "empty",
        "reason": reason,
        "previewOnly": False,
        "expectedCount": meta.get("expectedCount", EXPECTED_COUNT),
        "availableCount": 0,
        "rows": [],
    }
    if extra:
        payload.update(extra)
    return payload


def load_reference_payload(
    root: Path | str,
    *,
    draft_data_dir: Path | str | None,
    site_dir: Path | str | None,
    env_name: str,
    preview_enabled: bool = False,
    season: int | None = None,
    approval_enabled: bool = False,
    today: date | None = None,
) -> tuple[dict[str, Any], str | None]:
    """读取历史参考榜。返回 ``(payload, etag)``；正式空态也以 HTTP 200 + state=empty 表达。

    ``approval_enabled`` 仅用于 ``internal_test_display`` 内部测试批准路径（只允许显式 dev，
    返回 ``state=approved``）；正式公开展示批准（``public_historical_reference``）为纯批准文件
    驱动，Dev/Prod 共用，无需环境变量开关，返回 ``state=ok``。两条路径均保留原始 G1–G4 审计结果。
    """
    target_season = REFERENCE_SEASON if season is None else int(season)
    if target_season != REFERENCE_SEASON:
        return _empty_payload(
            "unsupported_reference_season", {"referenceSeason": target_season}
        ), None
    path = _resolve_file(root, draft_data_dir, site_dir, env_name)
    if path is None:
        return _empty_payload("reference_not_provided", {}), None
    raw_bytes = path.read_bytes()
    if len(raw_bytes) > MAX_FILE_BYTES:
        raise ReferenceDataError("reference_file_too_large")
    digest = hashlib.sha256(raw_bytes).hexdigest()
    try:
        doc = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ReferenceDataError("reference_json_invalid") from exc
    rows = _validate_doc(doc)
    highest = max((r["displayRank"] for r in rows), default=0)
    expected = doc.get("expectedCount", 500 if highest > EXPECTED_COUNT else EXPECTED_COUNT)
    if type(expected) is not int or expected not in (400, 500) or highest > expected:
        raise ReferenceDataError("reference_expected_count_invalid")
    gates = evaluate_reference_gates(doc, rows)
    meta = {
        "source": str(doc.get("source") or ""),
        "archiveDate": str(doc.get("archiveDate") or "2026-12-20"),
        "draftDayVerified": bool(doc.get("draftDayVerified")),
        # 保留原始候选标记：候选/扩展数据不得被表述为官方正式发布数据。
        "candidateOnly": bool(doc.get("candidateOnly")),
        "archiveTotal": len(rows),
        "expectedCount": expected,
        "complete": len(rows) == expected,
        "gates": gates,
        "publishable": bool(gates["publishable"]),
        "dataVersion": digest[:16],
        "sha256": digest,
    }
    if expected == 500:
        meta["sourceText"] = "前400沿用历史存档，401–500按 ESPN STANDARD 排序扩展，非选秀日快照"
        meta["draftDayVerified"] = False
    complete_notice = (
        f"历史存档当前可用 {len(rows)}/{expected} 行，按原始 displayRank 返回，"
        "未伪造或补齐缺失顺位。"
        if len(rows) < expected
        else ""
    )

    # 2026 历史参考榜批准记录：纯批准文件驱动，不依赖新增环境变量。
    # - public_historical_reference：Dev/Prod 共用校验，通过后返回 state=ok 正式展示态；
    # - internal_test_display：仅显式 dev + 内部批准开关，返回 state=approved 内部测试态；
    # - 其他用途/结构/环境/哈希不符一律拒绝返回候选行。
    response_digest = digest
    approval_meta: dict[str, Any] | None = None
    current_env = str(env_name).strip()
    if current_env in KNOWN_ENVIRONMENTS:
        approval_path = _resolve_file(
            root,
            draft_data_dir,
            site_dir,
            env_name,
            file_name=REFERENCE_APPROVAL_FILE_NAME,
        )
        if approval_path is not None:
            approval_bytes = approval_path.read_bytes()
            response_digest = hashlib.sha256(digest.encode("ascii") + approval_bytes).hexdigest()
            if len(approval_bytes) > MAX_APPROVAL_BYTES:
                raise ReferenceDataError("reference_approval_invalid")
            try:
                approval_doc = json.loads(approval_bytes.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ReferenceDataError("reference_approval_invalid") from exc
            usage_raw = (
                str(approval_doc.get("approvedUsage") or "").strip()
                if isinstance(approval_doc, Mapping)
                else ""
            )
            if usage_raw == REFERENCE_APPROVAL_USAGE_PUBLIC:
                approval_meta = _evaluate_approval_record(
                    approval_doc,
                    digest=digest,
                    env_name=env_name,
                    today=today,
                )
            elif usage_raw == REFERENCE_APPROVAL_USAGE_INTERNAL:
                if approval_enabled and current_env == REFERENCE_PREVIEW_ENV_NAME:
                    approval_meta = _evaluate_approval_record(
                        approval_doc,
                        digest=digest,
                        env_name=env_name,
                        today=today,
                    )
            else:
                raise ReferenceDataError("reference_approval_usage_not_allowed")
    if approval_meta is not None:
        if approval_meta["status"] == "expired":
            return _empty_payload(
                "reference_approval_expired",
                {**meta, "publishable": False},
                {"approval": approval_meta, "approvalOnly": False},
            ), digest
        if approval_meta["approvedUsage"] == REFERENCE_APPROVAL_USAGE_PUBLIC:
            payload = {
                **_base_meta(),
                **meta,
                "state": "ok",
                "previewOnly": False,
                "approvalOnly": True,
                "publishable": False,
                "reason": "public_historical_reference_approved",
                "expectedCount": meta.get("expectedCount", EXPECTED_COUNT),
                "availableCount": len(rows),
                "completeNotice": complete_notice,
                "notice": (
                    "2026 选秀历史参考榜：历史存档及补充排名，非选秀日核验快照，非ADP；"
                    "已通过项目正式公开展示批准，不代表 ESPN 官方发布。"
                ),
                "approval": approval_meta,
                "rows": rows,
            }
            return payload, response_digest
        payload = {
            **_base_meta(),
            **meta,
            "state": "approved",
            "previewOnly": False,
            "approvalOnly": True,
            "publishable": False,
            "reason": "historical_reference_batch_approved",
            "expectedCount": meta.get("expectedCount", EXPECTED_COUNT),
            "availableCount": len(rows),
            "completeNotice": complete_notice,
            "notice": (
                "2026 选秀历史参考榜：项目内部历史参考版本（批次批准），仅供选秀分析参考及获准范围内测试验收；"
                "非选秀日核验快照，不代表 ESPN 官方发布。"
            ),
            "approval": approval_meta,
            "rows": rows,
        }
        return payload, response_digest

    allow_local_preview = (
        bool(preview_enabled) and str(env_name).strip() == REFERENCE_PREVIEW_ENV_NAME
    )
    if not allow_local_preview and (not gates["publishable"] or doc.get("candidateOnly")):
        return _empty_payload(
            "reference_publish_blocked",
            {**meta, "publishable": False},
            {
                "notice": (
                    "历史参考榜正式展示未开放：G2（published 发布记录）与 G3（字段级展示授权 / 非 offline_only）"
                    "未通过，未修改任何发布标记；请先在本地隔离预览核对，或完成正式授权导入。"
                )
            },
        ), digest
    payload = {
        **_base_meta(),
        **meta,
        "state": "ok" if not allow_local_preview else "preview",
        "previewOnly": allow_local_preview,
        "publishable": False if allow_local_preview else bool(gates["publishable"]),
        "reason": "local_isolated_preview" if allow_local_preview else "authorized_archive",
        "expectedCount": meta.get("expectedCount", EXPECTED_COUNT),
        "availableCount": len(rows),
        "completeNotice": complete_notice,
        "notice": (
            "本地隔离预览：原存档 usage=offline_only、publishable=false 保持不变；仅供本地对照验收，非正式发布。"
            if allow_local_preview
            else ""
        ),
        "rows": rows,
    }
    return payload, digest
