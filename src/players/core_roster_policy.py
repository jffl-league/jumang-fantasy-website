"""WB-04B.3.1 核心名单策略、排名来源授权、指纹校验与文档守卫（纯函数）。"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from src.common.time_fmt import parse_iso_utc as _parse_iso

CORE_SCHEMA = "wb04b31-core-roster-1"
CORE_FILENAME = "core-roster.json"
CORE_PREV_FILENAME = "core-roster.prev.json"
PLANS: tuple[str, ...] = ("A", "B", "C")
PLAN_TOP_LIMITS: dict[str, int] = {"A": 400, "B": 500, "C": 500}
DEFAULT_POLICY: dict[str, Any] = {
    "plan": "B",
    "topRankedLimit": 500,
    "minMembers": 800,
    "maxDropRatio": 0.2,
    "adminKeep": [],
    "performance": {"enabled": False},
}
REASON_CODES: tuple[str, ...] = (
    "atlas",
    "legacy_base_list",
    "roster",
    "draft",
    "dst",
    "rank",
    "admin_keep",
    "dynamic",
    "performance",
)
REASON_LABELS: dict[str, str] = {
    "atlas": "图鉴球员",
    "legacy_base_list": "迁移前基础名单",
    "roster": "联盟名册（含赛季中曾入阵容或签约）",
    "draft": "历史选秀实际选中",
    "dst": "32 支 D/ST 团队实体",
    "rank": "有效排名前 N",
    "admin_keep": "管理员明确保留",
    "dynamic": "赛季中动态补入",
    "performance": "表现候选（仅模拟）",
}
# 受保护原因（不含按排名准入，用于统计“保护命中”与“仅排名准入”）
PROTECTED_REASONS = frozenset(REASON_CODES) - {"rank"}
EVENT_TYPE_REASONS: dict[str, str] = {
    "draft_selected": "draft",
    "waiver_signed": "roster",
    "roster_added": "roster",
    "free_agent_signed": "roster",
    "trade": "roster",
    "atlas_updated": "atlas",
    "admin_keep": "admin_keep",
}
MEMBER_KEYS: tuple[str, ...] = (
    "playerKey",
    "espnId",
    "entityType",
    "status",
    "name",
    "position",
    "team",
    "atlasRank",
    "displayRank",
    "ranked",
    "reasons",
    "sources",
    "evidenceKeys",
    "season",
    "firstHitAt",
    "lastHitAt",
    "origin",
)
MAX_CORE_BYTES = 4 * 1024 * 1024
# 排名来源准入模式：
# - published_only：正式发布口径，排名来源必须已发布且已获字段级展示授权（对齐 G2/G3）；
# - offline_simulation：离线复核/本地模拟口径，允许使用未发布排名，但产物一律不可发布。
RANK_SOURCE_MODES: tuple[str, ...] = ("published_only", "offline_simulation")
DEFAULT_RANK_SOURCE_MODE = "offline_simulation"


class CoreRosterError(ValueError):
    """核心名单输入或文档不符合约定。"""


def _iso_or_none(value: Any) -> str | None:
    parsed = _parse_iso(value)
    if parsed is None:
        return None
    return parsed.isoformat(timespec="seconds").replace("+00:00", "Z")


def _min_iso(values: Sequence[str | None]) -> str | None:
    parsed = [(item, _parse_iso(item)) for item in values]
    valid = [(raw, dt) for raw, dt in parsed if raw is not None and dt is not None]
    if not valid:
        return None
    return min(valid, key=lambda pair: pair[1])[0]


def _max_iso(values: Sequence[str | None]) -> str | None:
    parsed = [(item, _parse_iso(item)) for item in values]
    valid = [(raw, dt) for raw, dt in parsed if raw is not None and dt is not None]
    if not valid:
        return None
    return max(valid, key=lambda pair: pair[1])[0]


def _clean_id(value: Any) -> str:
    if value is None or isinstance(value, bool):
        return ""
    text = str(value).strip()
    if text.endswith(".0") and text[:-2].lstrip("-").isdigit():
        text = text[:-2]
    return text


def _normalize_name(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    return " ".join(text.lower().split())


def _id_set(raw: Any) -> set[str]:
    if isinstance(raw, (list, tuple, set, frozenset)):
        return {_clean_id(item) for item in raw if _clean_id(item)}
    return set()


def _valid_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _positive_int(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return int(value)
    return None


def _record_hit(
    reasons: list[str],
    sources: list[str],
    keys: list[str],
    times: list[str | None],
    code: str,
    source: str | None,
    evidence_key: str,
    when: str | None,
) -> None:
    if code not in reasons:
        reasons.append(code)
    if source and source not in sources:
        sources.append(source)
    if evidence_key and evidence_key not in keys:
        keys.append(evidence_key)
    if when:
        times.append(when)


def resolve_policy(raw: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """规整策略：未显式给 topRankedLimit 时按方案取默认（A=400，B/C=500）。"""
    source = dict(raw or {})
    plan = str(source.get("plan") or DEFAULT_POLICY["plan"]).strip().upper()
    if plan not in PLANS:
        plan = "B"
    limit_raw = source.get("topRankedLimit")
    limit_value = _positive_int(limit_raw)
    limit = limit_value if limit_value is not None else PLAN_TOP_LIMITS[plan]
    min_members_raw = source.get("minMembers", DEFAULT_POLICY["minMembers"])
    min_members = (
        int(min_members_raw)
        if isinstance(min_members_raw, int)
        and not isinstance(min_members_raw, bool)
        and min_members_raw >= 0
        else int(DEFAULT_POLICY["minMembers"])
    )
    drop_raw = source.get("maxDropRatio", DEFAULT_POLICY["maxDropRatio"])
    max_drop = (
        float(drop_raw)
        if isinstance(drop_raw, (int, float))
        and not isinstance(drop_raw, bool)
        and 0 <= drop_raw < 1
        else DEFAULT_POLICY["maxDropRatio"]
    )
    admin_keep = []
    for item in source.get("adminKeep") or []:
        if isinstance(item, Mapping):
            espn = _clean_id(item.get("espnId"))
            if espn:
                admin_keep.append({"espnId": espn, "note": str(item.get("note") or "")})
        else:
            espn = _clean_id(item)
            if espn:
                admin_keep.append({"espnId": espn, "note": ""})
    perf_raw = source.get("performance")
    perf = dict(perf_raw) if isinstance(perf_raw, Mapping) else {"enabled": False}
    perf["enabled"] = bool(perf.get("enabled"))
    rank_raw = source.get("rankSource")
    rank_source = dict(rank_raw) if isinstance(rank_raw, Mapping) else {}
    mode = str(rank_source.get("mode") or "").strip().lower()
    rank_source["mode"] = mode if mode in RANK_SOURCE_MODES else ""
    return {
        "plan": plan,
        "topRankedLimit": limit,
        "minMembers": min_members,
        "maxDropRatio": max_drop,
        "adminKeep": admin_keep,
        "performance": perf,
        "rankSource": rank_source,
    }


def rank_source_authorization(pool_doc: Mapping[str, Any] | None) -> dict[str, Any]:
    """评估排名来源是否具备正式发布授权（对齐 draft_history 的 G2/G3）。

    判定口径：
    - G2：所有带展示排名的行必须 ``published is True``（未发布字段不得冒充已发布榜单）；
    - G3：不得存在 ``usage=offline_only`` 的行，池级 ``usage`` 也不得为 ``offline_only``。
    任一不满足即 ``authorized=False``，此时仅凭排名准入的成员不得进入正式发布名单。
    """
    rows = (
        [row for row in ((pool_doc or {}).get("rows") or []) if isinstance(row, Mapping)]
        if isinstance(pool_doc, Mapping)
        else []
    )
    ranked = [row for row in rows if _positive_int(row.get("displayRank")) is not None]
    published_true = sum(1 for row in ranked if row.get("published") is True)
    published_false = len(ranked) - published_true
    offline_only = sum(
        1 for row in ranked if str(row.get("usage") or "").strip().lower() == "offline_only"
    )
    pool_usage = ""
    if isinstance(pool_doc, Mapping):
        pool_usage = str(pool_doc.get("usage") or "").strip().lower()
    g2_pass = bool(ranked) and published_false == 0
    g3_pass = offline_only == 0 and pool_usage != "offline_only"
    reasons: list[str] = []
    if not ranked:
        reasons.append("no_ranked_rows")
    if published_false:
        reasons.append(f"published_false_rows:{published_false}")
    if offline_only:
        reasons.append(f"offline_only_rows:{offline_only}")
    if pool_usage == "offline_only":
        reasons.append("pool_usage_offline_only")
    return {
        "authorized": bool(g2_pass and g3_pass),
        "rankedRows": len(ranked),
        "publishedTrueRows": published_true,
        "publishedFalseRows": published_false,
        "offlineOnlyRows": offline_only,
        "poolUsage": pool_usage or None,
        "gates": {"G2": "pass" if g2_pass else "fail", "G3": "pass" if g3_pass else "fail"},
        "reasons": reasons,
    }


def publish_authorization_problems(doc: Mapping[str, Any]) -> list[str]:
    """正式发布授权检查：排名来源未获授权时，仅凭排名准入的成员不得进入发布名单。

    对齐 ``draft_history.evaluate_gates`` 的 G2（published）/G3（字段级展示授权）；
    跨赛季新秀（``sources`` 含 ``rookie_class``）按 ``policy.rankSource.rookieAuthorized``
    单独判定，不与 ESPN 球员池排名来源混用。
    """
    problems: list[str] = []
    if not isinstance(doc, Mapping):
        return ["not_object"]
    policy_value = doc.get("policy")
    policy: Mapping[str, Any] = policy_value if isinstance(policy_value, Mapping) else {}
    rank_value = policy.get("rankSource")
    rank_source: Mapping[str, Any] = rank_value if isinstance(rank_value, Mapping) else {}
    mode = str(rank_source.get("mode") or "").strip().lower()
    authorized = rank_source.get("authorized") is True
    rookie_authorized = rank_source.get("rookieAuthorized") is True
    pool_rank_only = 0
    rookie_rank_only = 0
    for item in doc.get("members") or []:
        if not isinstance(item, Mapping):
            continue
        reasons = [str(code) for code in (item.get("reasons") or [])]
        if reasons != ["rank"]:
            continue
        sources = [str(src) for src in (item.get("sources") or [])]
        if "rookie_class" in sources:
            rookie_rank_only += 1
        else:
            pool_rank_only += 1
    if mode != "published_only":
        problems.append(f"rank_source_mode_not_publish:{mode or 'unset'}")
    if pool_rank_only and not authorized:
        problems.append(f"rank_only_members_unauthorized:{pool_rank_only}")
    if rookie_rank_only and not rookie_authorized:
        problems.append(f"rookie_rank_only_members_unauthorized:{rookie_rank_only}")
    return problems


def _hit_source_summary(
    hits: Mapping[str, Any],
    pool_doc: Mapping[str, Any] | None,
    atlas_ids: set[str],
    roster_hits: Sequence[Mapping[str, Any]],
    draft_hits: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    atlas_value = hits.get("atlas")
    atlas_raw: Mapping[str, Any] = atlas_value if isinstance(atlas_value, Mapping) else {}
    if atlas_ids or atlas_raw:
        out.append(
            {
                "id": "atlas_index",
                "label": "球员图鉴索引（atlas-index.json）",
                "count": len(atlas_ids),
                "observedAt": _iso_or_none(atlas_raw.get("observedAt")),
            }
        )
    for hit in roster_hits:
        out.append(
            {
                "id": str(hit.get("id") or "roster"),
                "label": str(hit.get("label") or f"联盟名册快照（{hit.get('slug') or '—'}）"),
                "count": len(_id_set(hit.get("ids"))),
                "observedAt": _iso_or_none(hit.get("observedAt")),
                "season": hit.get("season"),
                "week": hit.get("week"),
            }
        )
    for hit in draft_hits:
        out.append(
            {
                "id": str(hit.get("id") or "draft"),
                "label": str(hit.get("label") or "2026 选秀复盘实际选中"),
                "count": len(_id_set(hit.get("ids"))),
                "observedAt": _iso_or_none(hit.get("observedAt")),
                "season": hit.get("season"),
            }
        )
    out.append(
        {
            "id": "espn_player_pool",
            "label": "ESPN 赛季球员池（受控后台，全量读取与按 ID 补查）",
            "count": len(pool_doc.get("rows") or []) if isinstance(pool_doc, Mapping) else 0,
            "observedAt": _pool_observed_at(pool_doc),
        }
    )
    return out


def compute_core_version(doc: Mapping[str, Any]) -> str:
    """内容版本：忽略生成/更新时间与自身版本号，相同成员与规则得到相同版本。"""
    ordered = {
        key: value
        for key, value in doc.items()
        if key not in ("generatedAt", "updatedAt", "dataVersion")
    }
    canonical = json.dumps(ordered, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def validate_core_roster(doc: Mapping[str, Any]) -> list[str]:
    """核心名单结构校验；返回问题列表（空列表表示通过）。"""
    errors: list[str] = []
    if not isinstance(doc, Mapping):
        return ["not_object"]
    if doc.get("schema") != CORE_SCHEMA:
        errors.append("schema_mismatch")
    if not _valid_int(doc.get("season")):
        errors.append("season_invalid")
    if doc.get("plan") not in PLANS:
        errors.append("plan_invalid")
    members = doc.get("members")
    if not isinstance(members, list):
        return [*errors, "members_not_list"]
    if not members:
        errors.append("members_empty")
    seen_keys: set[str] = set()
    seen_espn: set[str] = set()
    for index, item in enumerate(members):
        if not isinstance(item, Mapping):
            errors.append(f"member_{index}_not_object")
            continue
        missing = [key for key in MEMBER_KEYS if key not in item]
        if missing:
            errors.append(f"member_{index}_keys_missing={missing}")
            continue
        key = str(item.get("playerKey") or "")
        espn = _clean_id(item.get("espnId"))
        if not key:
            errors.append(f"member_{index}_missing_key")
        elif key in seen_keys:
            errors.append(f"duplicate_player_key:{key}")
        seen_keys.add(key)
        if espn:
            if espn in seen_espn:
                errors.append(f"duplicate_espn_id:{espn}")
            seen_espn.add(espn)
        reasons = item.get("reasons")
        if (
            not isinstance(reasons, list)
            or not reasons
            or any(not isinstance(r, str) or not r for r in reasons)
        ):
            errors.append(f"member_{index}_reasons_invalid")
        if not isinstance(item.get("evidenceKeys"), list) or not item.get("evidenceKeys"):
            errors.append(f"member_{index}_evidence_missing")
        if item.get("origin") not in ("rule", "dynamic"):
            errors.append(f"member_{index}_origin_invalid")
        if _parse_iso(item.get("firstHitAt")) is None or _parse_iso(item.get("lastHitAt")) is None:
            errors.append(f"member_{index}_time_invalid")
        ranked = item.get("ranked")
        rank = item.get("displayRank")
        rank_int = rank if _valid_int(rank) else None
        if ranked is True and rank_int is None:
            errors.append(f"member_{index}_ranked_without_rank")
        if ranked is False and rank is not None:
            errors.append(f"member_{index}_unranked_with_rank")
        if reasons == ["rank"]:
            # 仅凭排名准入（无其他保护来源）：正式发布要求可核验身份 + 排名来源证据
            if (
                item.get("entityType") != "player"
                or not espn
                or not str(espn).lstrip("-").isdigit()
                or not str(item.get("name") or "").strip()
                or not str(item.get("position") or "").strip()
                or rank_int is None
                or rank_int < 1
                or ranked is not True
            ):
                errors.append(f"member_{index}_rank_identity_incomplete")
            keys = item.get("evidenceKeys")
            if not isinstance(keys, list) or not any(
                isinstance(key, str) and key.startswith("rank:") and key.endswith(f":{rank}")
                for key in keys
            ):
                errors.append(f"member_{index}_rank_evidence_missing")
    computed = _count_members([m for m in members if isinstance(m, Mapping)])
    counts = doc.get("counts")
    if not isinstance(counts, Mapping) or dict(counts) != computed:
        errors.append("counts_mismatch")
    if doc.get("dataVersion") != compute_core_version(doc):
        errors.append("data_version_mismatch")
    return errors


def guard_core_roster(
    core_doc: Mapping[str, Any],
    previous: Mapping[str, Any] | None,
    *,
    policy: Mapping[str, Any] | None = None,
    publish: bool = False,
) -> list[str]:
    """写入前守卫：空名单、保护丢失、身份冲突、人数异常骤降均拒绝并保留上一版。

    ``publish=True`` 时额外执行正式发布授权检查（排名来源 G2/G3），未获授权的
    仅排名成员不得写入发布产物。
    """
    problems = validate_core_roster(core_doc)
    codes: list[str] = []
    if any(item.startswith("duplicate_") for item in problems):
        codes.append("core_identity_conflict")
    structural = [
        item
        for item in problems
        if not item.startswith("duplicate_")
        and item != "counts_mismatch"
        and item != "data_version_mismatch"
    ]
    if structural:
        codes.extend([f"core_invalid:{structural[0]}"])
    if "members_empty" in problems or not (core_doc.get("members") or []):
        codes.append("core_roster_empty")
    if publish:
        codes.extend(publish_authorization_problems(core_doc))
    stats_value = core_doc.get("stats")
    stats: Mapping[str, Any] = stats_value if isinstance(stats_value, Mapping) else {}
    missing = stats.get("missingProtected") or []
    if missing:
        codes.append(f"core_protected_missing:{len(missing)}")
    previous_missing = stats.get("previousMissing") or []
    if previous_missing:
        codes.append(f"core_previous_member_missing:{len(previous_missing)}")
    doc_policy = core_doc.get("policy")
    policy_src = (
        policy if policy is not None else (doc_policy if isinstance(doc_policy, Mapping) else None)
    )
    resolved = resolve_policy(policy_src)
    member_count = len(core_doc.get("members") or [])
    if member_count < int(resolved["minMembers"]):
        codes.append(f"core_below_min_members:{member_count}")
    if isinstance(previous, Mapping) and previous.get("season") == core_doc.get("season"):
        prev_count = len(previous.get("members") or [])
        if prev_count > 0:
            drop = (prev_count - member_count) / prev_count
            if drop > float(resolved["maxDropRatio"]):
                codes.append(f"core_mass_drop:{prev_count}->{member_count}")
    return codes


def _pool_rank_map(pool_doc: Mapping[str, Any] | None) -> dict[str, int]:
    ranks: dict[str, int] = {}
    if not isinstance(pool_doc, Mapping):
        return ranks
    for row in pool_doc.get("rows") or []:
        if not isinstance(row, Mapping):
            continue
        pid = _clean_id(row.get("sourcePlayerId") or row.get("espnId"))
        rank = _positive_int(row.get("displayRank"))
        if pid and rank is not None:
            ranks[pid] = rank
    return ranks


def _pool_row_map(pool_doc: Mapping[str, Any] | None) -> dict[str, Mapping[str, Any]]:
    out: dict[str, Mapping[str, Any]] = {}
    if not isinstance(pool_doc, Mapping):
        return out
    for row in pool_doc.get("rows") or []:
        if not isinstance(row, Mapping):
            continue
        pid = _clean_id(row.get("sourcePlayerId") or row.get("espnId"))
        if pid and pid not in out:
            out[pid] = row
    return out


def _pool_observed_at(pool_doc: Mapping[str, Any] | None) -> str | None:
    if not isinstance(pool_doc, Mapping):
        return None
    source = pool_doc.get("source")
    if isinstance(source, Mapping):
        fetched = _iso_or_none(source.get("fetchedAt"))
        if fetched:
            return fetched
    return _iso_or_none(pool_doc.get("generatedAt"))


def _member_sort_key(member: Mapping[str, Any]) -> tuple[Any, ...]:
    ranked = bool(member.get("ranked"))
    rank = member.get("displayRank")
    rank_value = rank if _valid_int(rank) else 10**9
    if ranked:
        return (0, rank_value, _normalize_name(member.get("name")), str(member.get("playerKey")))
    return (1, 0, _normalize_name(member.get("name")), str(member.get("playerKey")))


def _count_members(members: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    entity_counts = Counter(str(item.get("entityType") or "") for item in members)
    position_counts: Counter[str] = Counter()
    for item in members:
        raw_pos = str(item.get("position") or "未提供").strip().upper() or "未提供"
        position_counts["D/ST" if raw_pos in ("DST", "D/ST") else raw_pos] += 1
    reason_counts: Counter[str] = Counter()
    protected = 0
    rank_only = 0
    dynamic = 0
    for item in members:
        reasons = [str(code) for code in (item.get("reasons") or [])]
        for code in reasons:
            reason_counts[code] += 1
        if any(code in PROTECTED_REASONS for code in reasons):
            protected += 1
        elif reasons == ["rank"]:
            rank_only += 1
        if item.get("origin") == "dynamic" or "dynamic" in reasons:
            dynamic += 1
    ranked = sum(1 for item in members if item.get("ranked") is True)
    return {
        "members": len(members),
        "ranked": ranked,
        "unranked": len(members) - ranked,
        "protected": protected,
        "rankOnly": rank_only,
        "dynamic": dynamic,
        "entityTypes": dict(sorted(entity_counts.items())),
        "positions": dict(sorted(position_counts.items())),
        "reasons": dict(sorted(reason_counts.items())),
    }
