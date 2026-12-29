"""2026 历史选秀参考榜（archive_reference）只读运行时适配器。

- 与真实选秀复盘（recap）及 2027 赛季快照（snapshot）明确区分；绝不跨年回填。
- 直接读取 ``top400.json`` 同构文件，绝不改写 ``usage`` / ``publishable`` / ``published``。
- 正式发布门禁 G1–G4 独立核实：G2/G3 未通过时正式路径仅返回明确空态（200, state=empty），
  不返回任何离线榜单行；仅当管理员在本地非 prod 环境显式开启
  ``JFFL_ARCHIVE_REFERENCE_PREVIEW=1`` 时才返回全部可用行供本地隔离预览。
- 存档可用不足 400 人时如实返回 ``availableCount``，不伪造或补齐缺失顺位。
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

REFERENCE_SCHEMA = "jffl-draft-reference-1"
REFERENCE_FILE_NAME = "draft-reference-2026.json"
REFERENCE_PREVIEW_ENV = "JFFL_ARCHIVE_REFERENCE_PREVIEW"
REFERENCE_PREVIEW_ENV_NAME = "dev"
RUNTIME_ENV_MARKERS = ("dev", "prod")
REFERENCE_SEASON = 2026
EXPECTED_COUNT = 400
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_ID_LENGTH = 32

TITLE = "2026 选秀参考排名"
SOURCE_TEXT = "JFFL V1.3.2 历史存档 · 原榜参考 ESPN Live Draft Trends · 非选秀日核验快照"
FREEZE_NOTE = "2026-12-20 为交付包冻结日，非选秀日核验时点；不得当作开选当天 ADP 或工资帽价格。"

_PROJECTED_FIELDS = (
    "displayRank",
    "name",
    "archiveTeam",
    "archivePosition",
    "position",
    "eligiblePositions",
    "archiveKey",
    "espnId",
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
        target = base / REFERENCE_FILE_NAME
        if _is_link(target) or not target.is_file():
            return None
        resolved = target.resolve()
        if resolved.parent != base:
            return None
        return resolved
    except OSError:
        return None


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
) -> tuple[dict[str, Any], str | None]:
    """读取历史参考榜。返回 ``(payload, etag)``；正式空态也以 HTTP 200 + state=empty 表达。"""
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
    complete_notice = (
        f"历史存档当前可用 {len(rows)}/{expected} 行，按原始 displayRank 返回，"
        "未伪造或补齐缺失顺位。"
        if len(rows) < expected
        else ""
    )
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
