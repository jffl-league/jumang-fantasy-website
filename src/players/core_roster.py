"""WB-04B.3.1 核心球员名单（纯计算）：保护集合、排名准入、过滤视图与动态补入。

设计要点：
- 全量 ESPN 球员池仍保留在受控后台（用于身份补查与快照投影），本模块只决定
  “当季允许发布与展示的核心名单”，不写数据库、不删除任何原始记录；
- 保护集合（图鉴、迁移前基础名单、联盟当前/归档名册、实际选秀记录、32 支 D/ST、
  管理员保留项）与保护名单内前 N 名排名合并为准入依据；同一身份只计一次；
- 同一赛季内成员资格具粘性：上一份有效核心名单中的成员只要仍在球员池内就保留，
  排名暂时下跌、轮空或受伤不会自动移除；动态补入事件同样只增不减；
- 身份键只用稳定 ESPN ID / DST 团队键，禁止按姓名合并；多位置球员只成一行；
- 输出确定：相同输入与规则产生相同成员与排序。
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from src.players import base_list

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


def _now_iso() -> str:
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
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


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


def _evidence_flags(row: Mapping[str, Any]) -> list[str]:
    return [str(item) for item in (row.get("evidence") or []) if isinstance(item, str)]


def _row_id(row: Mapping[str, Any]) -> str:
    espn = _clean_id(row.get("espnId") or row.get("sourcePlayerId"))
    if espn:
        return espn
    return str(row.get("playerKey") or "")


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


def _previous_members(previous: Mapping[str, Any] | None) -> dict[str, Mapping[str, Any]]:
    if not isinstance(previous, Mapping):
        return {}
    out: dict[str, Mapping[str, Any]] = {}
    for item in previous.get("members") or []:
        if isinstance(item, Mapping):
            key = str(item.get("playerKey") or "")
            if key:
                out[key] = item
    return out


def compute_core_roster(
    base_doc: Mapping[str, Any],
    pool_doc: Mapping[str, Any] | None,
    hits: Mapping[str, Any],
    *,
    policy: Mapping[str, Any] | None = None,
    plan: str | None = None,
    previous: Mapping[str, Any] | None = None,
    performance_candidates: Sequence[Mapping[str, Any]] | None = None,
    generated_at: str | None = None,
    rank_source_mode: str | None = None,
) -> dict[str, Any]:
    """由基础名单候选行与来源命中生成核心名单文档（纯函数、确定性）。

    ``rank_source_mode`` 决定排名准入口径：
    - ``published_only``：正式发布口径，排名来源未获授权时**不**准入仅凭排名的成员；
    - ``offline_simulation``（默认）：离线复核/本地模拟口径，允许未发布排名，但产物
      ``policy.rankSource.publishable`` 为 False，不得用于正式发布。
    """
    resolved = resolve_policy({**(policy or {}), **({"plan": plan} if plan else {})})
    limit = int(resolved["topRankedLimit"])
    plan_code = resolved["plan"]
    stamp = _iso_or_none(generated_at) or _now_iso()
    season_raw = base_doc.get("season")
    season = season_raw if _valid_int(season_raw) else None
    rows = [row for row in (base_doc.get("rows") or []) if isinstance(row, Mapping)]

    mode_raw = (
        str(rank_source_mode or resolved["rankSource"].get("mode") or DEFAULT_RANK_SOURCE_MODE)
        .strip()
        .lower()
    )
    mode = mode_raw if mode_raw in RANK_SOURCE_MODES else DEFAULT_RANK_SOURCE_MODE
    rank_auth = rank_source_authorization(pool_doc)
    rank_admission_allowed = mode == "offline_simulation" or bool(rank_auth["authorized"])
    blocked_rank_ids: set[str] = set()

    ranks = _pool_rank_map(pool_doc)
    pool_row_map = _pool_row_map(pool_doc)
    ranked_ids = sorted(ranks, key=lambda pid: (ranks[pid], pid))
    top_ids = set(ranked_ids[:limit])
    pool_time = _pool_observed_at(pool_doc)

    atlas_value = hits.get("atlas")
    atlas_raw: Mapping[str, Any] = atlas_value if isinstance(atlas_value, Mapping) else {}
    atlas_ids = _id_set(atlas_raw.get("ids"))
    atlas_time = _iso_or_none(atlas_raw.get("observedAt"))
    roster_hits = [item for item in (hits.get("rosters") or []) if isinstance(item, Mapping)]
    draft_hits = [item for item in (hits.get("drafts") or []) if isinstance(item, Mapping)]
    admin_items = list(resolved["adminKeep"])
    admin_map = {item["espnId"]: item for item in admin_items}
    dst_value = hits.get("dst")
    dst_raw: Mapping[str, Any] = dst_value if isinstance(dst_value, Mapping) else {}
    dst_ids = _id_set(dst_raw.get("ids"))
    dst_time = _iso_or_none(dst_raw.get("observedAt")) or pool_time

    perf_map: dict[str, str] = {}
    perf_time = stamp
    for item in performance_candidates or []:
        if not isinstance(item, Mapping):
            continue
        pid = _clean_id(item.get("espnId") or item.get("sourcePlayerId"))
        if pid:
            perf_map[pid] = str(item.get("rule") or item.get("reason") or "perf")

    prev_map = _previous_members(previous)
    prev_by_espn: dict[str, Mapping[str, Any]] = {}
    for item in prev_map.values():
        pid = _clean_id(item.get("espnId"))
        if pid:
            prev_by_espn[pid] = item

    row_keys = {str(row.get("playerKey") or "") for row in rows}
    row_espn = {_row_id(row) for row in rows if _row_id(row)}
    members: list[dict[str, Any]] = []
    missing_protected: list[str] = []
    matched_prev_keys: set[str] = set()

    for row in rows:
        key = str(row.get("playerKey") or "")
        espn = _row_id(row)
        entity = str(row.get("entityType") or "player")
        evidence = _evidence_flags(row)
        reasons: list[str] = []
        sources: list[str] = []
        keys: list[str] = []
        times: list[str | None] = []

        is_atlas = (
            bool(row.get("atlasId")) or row.get("status") == "atlas" or "atlas_index" in evidence
        )
        if is_atlas or (espn and espn in atlas_ids):
            _record_hit(
                reasons,
                sources,
                keys,
                times,
                "atlas",
                "atlas_index",
                f"atlas:{espn or key}",
                atlas_time,
            )
        if any(
            flag in ("atlas_index", "league_roster_snapshot", "nflverse_players_parquet")
            for flag in evidence
        ):
            _record_hit(
                reasons,
                sources,
                keys,
                times,
                "legacy_base_list",
                "registry_base_list",
                f"base_registry:{key}",
                None,
            )
        for hit in roster_hits:
            hit_ids = _id_set(hit.get("ids"))
            if espn and espn in hit_ids:
                hit_id = str(hit.get("id") or "roster")
                _record_hit(
                    reasons,
                    sources,
                    keys,
                    times,
                    "roster",
                    f"league_roster:{hit_id}",
                    f"{hit_id}:{espn}",
                    _iso_or_none(hit.get("observedAt")),
                )
        for hit in draft_hits:
            hit_ids = _id_set(hit.get("ids"))
            if espn and espn in hit_ids:
                hit_id = str(hit.get("id") or "draft")
                _record_hit(
                    reasons,
                    sources,
                    keys,
                    times,
                    "draft",
                    f"draft_recap:{hit_id}",
                    f"{hit_id}:{espn}",
                    _iso_or_none(hit.get("observedAt")),
                )
        if entity == "team_entity" or (espn and espn in dst_ids):
            _record_hit(
                reasons,
                sources,
                keys,
                times,
                "dst",
                "espn_player_pool",
                f"dst:{row.get('team') or key}",
                dst_time,
            )
        if espn and espn in top_ids:
            if rank_admission_allowed:
                rank = ranks.get(espn)
                _record_hit(
                    reasons,
                    sources,
                    keys,
                    times,
                    "rank",
                    "espn_player_pool",
                    f"rank:{season or ''}:{limit}:{rank}",
                    pool_time,
                )
            else:
                blocked_rank_ids.add(espn)
        admin = admin_map.get(espn)
        if admin is not None:
            note = admin.get("note") or ""
            _record_hit(
                reasons,
                sources,
                keys,
                times,
                "admin_keep",
                "admin_keep",
                f"admin:{espn}{':' + note if note else ''}",
                _iso_or_none(hits.get("adminObservedAt")) or stamp,
            )
        if espn and espn in perf_map:
            _record_hit(
                reasons,
                sources,
                keys,
                times,
                "performance",
                "performance_candidate",
                f"perf:{perf_map[espn]}:{espn}",
                perf_time,
            )

        prev = prev_map.get(key) or (prev_by_espn.get(espn) if espn else None)
        if prev is not None:
            for code in prev.get("reasons") or []:
                if isinstance(code, str) and code:
                    if code not in reasons:
                        reasons.append(code)
            for src in prev.get("sources") or []:
                if isinstance(src, str) and src and src not in sources:
                    sources.append(src)
            for ev_key in prev.get("evidenceKeys") or []:
                if isinstance(ev_key, str) and ev_key and ev_key not in keys:
                    keys.append(ev_key)
            if prev.get("firstHitAt"):
                times.append(str(prev.get("firstHitAt")))
            if prev.get("lastHitAt"):
                times.append(str(prev.get("lastHitAt")))
            if prev.get("origin") == "dynamic" and "dynamic" not in reasons:
                reasons.append("dynamic")
            matched_prev_keys.add(key)

        if not rank_admission_allowed and "rank" in reasons:
            # 排名来源未获正式发布授权：既不新准入，也不允许沿用上一版仅凭排名的资格
            reasons = [code for code in reasons if code != "rank"]
            keys = [item for item in keys if not str(item).startswith("rank:")]
            if espn:
                blocked_rank_ids.add(espn)

        if not reasons:
            continue
        is_dynamic = prev is not None and prev.get("origin") == "dynamic" or "dynamic" in reasons
        ordered_reasons = [code for code in REASON_CODES if code in reasons] + sorted(
            code for code in reasons if code not in REASON_CODES
        )
        first_hit = _min_iso(times) or stamp
        last_hit = _max_iso(times) or first_hit
        display_rank = ranks.get(espn) if espn else None
        pool_row = pool_row_map.get(espn) if espn else None
        pool_pos = str((pool_row or {}).get("position") or "").strip().upper()
        if entity == "team_entity" or pool_pos == "DST":
            position_value = "D/ST"
        else:
            # 正式发布以 ESPN 球员池的当前位置为准；旧基础名单位置来自图鉴口径，
            # 仅作为池缺位置时的兜底（避免同一成员在保护统计与发布名单中出现位置漂移）。
            position_value = pool_pos or str(row.get("position") or "").strip().upper()
        members.append(
            {
                "playerKey": key,
                "espnId": espn,
                "entityType": entity,
                "status": str(row.get("status") or ""),
                "name": str(row.get("name") or ""),
                "position": position_value,
                "team": str(row.get("team") or ""),
                "atlasRank": row.get("atlasRank") if _valid_int(row.get("atlasRank")) else None,
                "displayRank": display_rank if _valid_int(display_rank) else None,
                "ranked": _valid_int(display_rank),
                "reasons": ordered_reasons,
                "sources": sorted(sources),
                "evidenceKeys": sorted(keys),
                "season": season,
                "firstHitAt": first_hit,
                "lastHitAt": last_hit,
                "origin": "dynamic" if is_dynamic else "rule",
            }
        )

    # 上一份有效核心名单中未出现在当前候选行里的成员：记录为保护丢失（供守卫拒写）
    previous_missing: list[str] = []
    for key, prev in prev_map.items():
        pid = _clean_id(prev.get("espnId"))
        if key not in row_keys and (not pid or pid not in row_espn):
            previous_missing.append(key or pid)

    protected_all: set[str] = set(atlas_ids) | dst_ids
    for hit in roster_hits:
        protected_all |= _id_set(hit.get("ids"))
    for hit in draft_hits:
        protected_all |= _id_set(hit.get("ids"))
    protected_all |= set(admin_map)
    protected_all |= {pid for pid, prev in prev_by_espn.items() if prev.get("origin") == "dynamic"}
    for pid in sorted(protected_all):
        if pid and pid not in row_espn:
            missing_protected.append(pid)

    members.sort(key=_member_sort_key)
    counts = _count_members(members)
    rank_only_pool = sum(
        1
        for item in members
        if item["reasons"] == ["rank"] and "rookie_class" not in item["sources"]
    )
    # 文档级可发布性：正式发布口径下不含未获授权的仅排名成员即可发布
    doc_publishable = mode == "published_only" and (
        bool(rank_auth["authorized"]) or rank_only_pool == 0
    )
    stats: dict[str, Any] = {
        "poolRows": len(rows),
        "uniquePoolIds": len(row_espn),
        "excludedRows": len(rows) - len(members),
        "rankedPool": len(ranks),
        "rankLimit": limit,
        "topRankedSelected": len(top_ids),
        "atlasIds": len(atlas_ids),
        "rosterHitIds": len({pid for hit in roster_hits for pid in _id_set(hit.get("ids"))}),
        "draftHitIds": len({pid for hit in draft_hits for pid in _id_set(hit.get("ids"))}),
        "dstIds": len([m for m in members if m["entityType"] == "team_entity"]),
        "adminKeepCount": len(admin_map),
        "performanceCandidates": len(perf_map),
        "previousMembers": len(prev_map),
        "previousMissing": sorted(previous_missing),
        "missingProtected": sorted(missing_protected),
        "duplicatesDropped": 0,
        "rankSource": rank_auth,
        "rankAdmission": {
            "mode": mode,
            "allowed": bool(rank_admission_allowed),
            "blockedMembers": len(blocked_rank_ids),
        },
    }
    doc: dict[str, Any] = {
        "schema": CORE_SCHEMA,
        "generatedAt": stamp,
        "season": season,
        "week": base_doc.get("week"),
        "weekLabel": base_doc.get("weekLabel"),
        "plan": plan_code,
        "policy": {
            "plan": plan_code,
            "topRankedLimit": limit,
            "minMembers": int(resolved["minMembers"]),
            "maxDropRatio": float(resolved["maxDropRatio"]),
            "adminKeep": [item["espnId"] for item in admin_items],
            "performanceEnabled": bool(resolved["performance"].get("enabled")),
            "simulationOnly": plan_code == "C",
            "rankSource": {
                "mode": mode,
                "authorized": bool(rank_auth["authorized"]),
                "publishable": bool(rank_auth["authorized"] and mode == "published_only"),
                "gates": dict(rank_auth["gates"]),
                "rankedRows": rank_auth["rankedRows"],
                "publishedFalseRows": rank_auth["publishedFalseRows"],
                "offlineOnlyRows": rank_auth["offlineOnlyRows"],
                "reasons": list(rank_auth["reasons"]),
                "note": (
                    "排名来源未获发布授权（G2/G3 未通过）时，仅凭排名准入的成员不得进入"
                    "正式发布名单；离线模拟产物 publishable=false，不得上线。"
                ),
            },
        },
        "counts": counts,
        "stats": stats,
        "sources": _hit_source_summary(hits, pool_doc, atlas_ids, roster_hits, draft_hits),
        "members": members,
        "dynamicEvents": list(previous.get("dynamicEvents") or [])
        if isinstance(previous, Mapping)
        else [],
        "pendingReview": list(previous.get("pendingReview") or [])
        if isinstance(previous, Mapping)
        else [],
        "publishable": doc_publishable,
        "rankOnlyPoolMembers": rank_only_pool,
    }
    doc["dataVersion"] = compute_core_version(doc)
    return doc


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


def filter_base_list(
    base_doc: Mapping[str, Any],
    core_doc: Mapping[str, Any],
    *,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """按核心名单过滤基础名单发布视图：行结构与白名单不变，计数与版本重算。"""
    if base_doc.get("schema") != base_list.BASE_LIST_SCHEMA:
        raise CoreRosterError("base_list_schema_mismatch")
    if core_doc.get("schema") != CORE_SCHEMA:
        raise CoreRosterError("core_roster_schema_mismatch")
    member_keys = {
        str(item.get("playerKey") or "")
        for item in (core_doc.get("members") or [])
        if isinstance(item, Mapping)
    }
    rows = [
        dict(row)
        for row in (base_doc.get("rows") or [])
        if isinstance(row, Mapping) and str(row.get("playerKey") or "") in member_keys
    ]
    counts = base_list._recount_rows(rows)
    sources = [dict(item) for item in (base_doc.get("sources") or []) if isinstance(item, Mapping)]
    sources = [item for item in sources if item.get("id") != "core_roster"]
    counts_value = core_doc.get("counts")
    core_counts: Mapping[str, Any] = counts_value if isinstance(counts_value, Mapping) else {}
    policy_value = core_doc.get("policy")
    policy: Mapping[str, Any] = policy_value if isinstance(policy_value, Mapping) else {}
    roster_source = next((s for s in sources if s.get("type") == base_list.SOURCE_ROSTER), None)
    applies = list(roster_source.get("appliesTo") or []) if roster_source else []
    applies_label = (
        str(roster_source.get("appliesToLabel") or "全部已配置联盟")
        if roster_source
        else "全部已配置联盟"
    )
    sources.append(
        {
            "id": "core_roster",
            "type": "core_roster",
            "label": "当季核心球员名单（WB-04B.3.1 精简发布视图）",
            "appliesTo": applies,
            "appliesToLabel": applies_label,
            "season": core_doc.get("season"),
            "weeks": [],
            "week": core_doc.get("week"),
            "coverage": (
                f"核心名单 {core_counts.get('members', len(rows))} 人"
                f"（有效排名 {core_counts.get('ranked', 0)} / 未排名 {core_counts.get('unranked', 0)}）"
            ),
            "observedAt": core_doc.get("generatedAt"),
            "timeNote": None,
            "note": (
                "仅发布允许展示的核心名单；全量 ESPN 原始池保留于受控后台用于身份补查与快照投影，"
                "不进入公开 JSON、浏览器索引或搜索缓存；保护对象与动态补入规则见 core-roster.json"
            ),
        }
    )
    exclusions = dict(base_doc.get("exclusions") or {})
    rank_source_value = policy.get("rankSource")
    total_rows = len([row for row in (base_doc.get("rows") or []) if isinstance(row, Mapping)])
    exclusions["coreRoster"] = {
        "schema": CORE_SCHEMA,
        "plan": core_doc.get("plan"),
        "dataVersion": core_doc.get("dataVersion"),
        "generatedAt": core_doc.get("generatedAt"),
        "publishable": bool(core_doc.get("publishable")),
        "rankSource": dict(rank_source_value) if isinstance(rank_source_value, Mapping) else None,
        "sourceRows": total_rows,
        "publishedRows": len(rows),
        "excludedRows": total_rows - len(rows),
        "counts": {
            "members": core_counts.get("members", len(rows)),
            "ranked": core_counts.get("ranked", 0),
            "unranked": core_counts.get("unranked", 0),
            "protected": core_counts.get("protected", 0),
            "rankOnly": core_counts.get("rankOnly", 0),
            "dynamic": core_counts.get("dynamic", 0),
        },
        "policy": {
            "plan": policy.get("plan"),
            "topRankedLimit": policy.get("topRankedLimit"),
        },
        "note": (
            "发布视图仅保留核心名单成员；被排除的原始池记录未被删除，仍保留在受控后台与原始归档中，"
            "可通过稳定 ESPN ID 补查或经动态准入重新进入"
        ),
    }
    payload: dict[str, Any] = {
        "schema": base_list.BASE_LIST_SCHEMA,
        "generatedAt": generated_at or base_doc.get("generatedAt"),
        "season": base_doc.get("season"),
        "week": base_doc.get("week"),
        "weekLabel": base_doc.get("weekLabel"),
        "scope": base_doc.get("scope") or "verified_identity",
        "counts": counts,
        "sources": sources,
        "exclusions": exclusions,
        "rows": rows,
    }
    payload["dataVersion"] = base_list.compute_data_version(payload)
    return payload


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


def _slim_event(event: Mapping[str, Any]) -> dict[str, Any]:
    fields = ("eventId", "type", "espnId", "name", "league", "team", "occurredAt", "note")
    return {field: event.get(field) for field in fields if field in event}


def admit_events(
    core_doc: Mapping[str, Any],
    events: Sequence[Mapping[str, Any]],
    *,
    season: int | None = None,
    now: str | None = None,
    pool_doc: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """动态补入：按 ESPN ID 增量并入核心名单；重复事件幂等，无法关联者入待核查清单。"""
    errors = validate_core_roster(core_doc)
    if any(
        not item.startswith(("members_empty", "counts_mismatch", "data_version_mismatch"))
        for item in errors
    ):
        raise CoreRosterError(f"core_roster_invalid:{errors[0]}")
    doc = json.loads(json.dumps(core_doc, ensure_ascii=False))
    if season is not None and _valid_int(season):
        doc["season"] = season
    stamp = _iso_or_none(now) or _now_iso()
    pool_rows = _pool_row_map(pool_doc)
    ranks = _pool_rank_map(pool_doc)
    members: list[dict[str, Any]] = list(doc.get("members") or [])
    by_key = {str(item.get("playerKey")): item for item in members}
    by_espn = {
        _clean_id(item.get("espnId")): item for item in members if _clean_id(item.get("espnId"))
    }
    event_log: list[dict[str, Any]] = list(doc.get("dynamicEvents") or [])
    known_events = {str(item.get("eventId")) for item in event_log if isinstance(item, Mapping)}
    pending: list[dict[str, Any]] = list(doc.get("pendingReview") or [])
    report: dict[str, Any] = {
        "processed": 0,
        "added": [],
        "alreadyPresent": [],
        "duplicates": [],
        "pendingReview": [],
    }
    for raw in events:
        if not isinstance(raw, Mapping):
            report["pendingReview"].append({"reason": "event_not_object", "event": None})
            continue
        report["processed"] += 1
        event_id = str(raw.get("eventId") or raw.get("id") or "").strip()
        event_type = str(raw.get("type") or raw.get("eventType") or "").strip().lower()
        espn = _clean_id(raw.get("espnId") or raw.get("playerId"))
        if not event_id:
            item = {"reason": "missing_event_id", "event": _slim_event(raw)}
            pending.append(item)
            report["pendingReview"].append(item)
            continue
        if event_type not in EVENT_TYPE_REASONS:
            item = {"reason": f"unsupported_event_type:{event_type}", "event": _slim_event(raw)}
            pending.append(item)
            report["pendingReview"].append(item)
            continue
        if event_id in known_events:
            report["duplicates"].append({"eventId": event_id, "espnId": espn})
            continue
        if not espn:
            item = {"reason": "missing_player_id", "event": _slim_event(raw)}
            pending.append(item)
            report["pendingReview"].append(item)
            known_events.add(event_id)
            continue
        occurred = _iso_or_none(raw.get("occurredAt") or raw.get("eventTime")) or stamp
        reason_code = EVENT_TYPE_REASONS[event_type]
        existing = by_espn.get(espn)
        if existing is not None:
            reasons = list(existing.get("reasons") or [])
            if reason_code not in reasons:
                reasons.append(reason_code)
            if "dynamic" not in reasons:
                reasons.append("dynamic")
            existing["reasons"] = [code for code in REASON_CODES if code in reasons] + sorted(
                code for code in reasons if code not in REASON_CODES
            )
            evidence = list(existing.get("evidenceKeys") or [])
            ev_key = f"dynamic:{event_id}"
            if ev_key not in evidence:
                evidence.append(ev_key)
            existing["evidenceKeys"] = sorted(evidence)
            first = existing.get("firstHitAt")
            existing["firstHitAt"] = _min_iso([first, occurred]) or occurred
            existing["lastHitAt"] = _max_iso([existing.get("lastHitAt"), occurred]) or occurred
            if not existing.get("origin") == "dynamic":
                existing["origin"] = "dynamic"
            event_log.append(
                {
                    "eventId": event_id,
                    "type": event_type,
                    "espnId": espn,
                    "outcome": "already_present",
                    "at": stamp,
                }
            )
            known_events.add(event_id)
            report["alreadyPresent"].append(
                {
                    "eventId": event_id,
                    "espnId": espn,
                    "name": existing.get("name"),
                    "reason": reason_code,
                }
            )
            continue
        pool_row = pool_rows.get(espn)
        if pool_row is None:
            item = {"reason": "player_not_in_pool", "event": _slim_event(raw)}
            pending.append(item)
            report["pendingReview"].append(item)
            known_events.add(event_id)
            continue
        entity = str(pool_row.get("entityType") or "player")
        team = str(pool_row.get("teamAtRead") or "").strip().upper()
        if entity == "team_entity" or str(pool_row.get("position") or "").upper() == "DST":
            key = f"DST:{team}" if team else f"espn:{espn}"
            entity = "team_entity"
            status = "team_entity"
            position = "D/ST"
        else:
            key = f"espn:{espn}"
            status = "base_only"
            position = str(pool_row.get("position") or "").strip().upper()
        if key in by_key:
            existing = by_key[key]
            report["alreadyPresent"].append(
                {
                    "eventId": event_id,
                    "espnId": espn,
                    "name": existing.get("name"),
                    "reason": reason_code,
                }
            )
            known_events.add(event_id)
            continue
        rank = ranks.get(espn)
        member = {
            "playerKey": key,
            "espnId": espn,
            "entityType": entity,
            "status": status,
            "name": str(pool_row.get("name") or raw.get("name") or f"ESPN {espn}"),
            "position": position,
            "team": team,
            "atlasRank": None,
            "displayRank": rank if _valid_int(rank) else None,
            "ranked": _valid_int(rank),
            "reasons": [code for code in REASON_CODES if code in (reason_code, "dynamic")],
            "sources": ["dynamic_event"],
            "evidenceKeys": [f"dynamic:{event_id}"],
            "season": doc.get("season"),
            "firstHitAt": occurred,
            "lastHitAt": occurred,
            "origin": "dynamic",
        }
        members.append(member)
        by_key[key] = member
        by_espn[espn] = member
        event_log.append(
            {
                "eventId": event_id,
                "type": event_type,
                "espnId": espn,
                "outcome": "added",
                "at": stamp,
            }
        )
        known_events.add(event_id)
        report["added"].append(
            {
                "eventId": event_id,
                "espnId": espn,
                "name": member["name"],
                "reason": reason_code,
                "playerKey": key,
            }
        )
    members.sort(key=_member_sort_key)
    doc["members"] = members
    doc["counts"] = _count_members(members)
    doc["dynamicEvents"] = event_log
    doc["pendingReview"] = pending
    stats = dict(doc.get("stats") or {})
    stats["previousMissing"] = []
    stats["missingProtected"] = []
    doc["stats"] = stats
    doc["updatedAt"] = stamp
    doc["dataVersion"] = compute_core_version(doc)
    if (
        not report["added"]
        and not report["alreadyPresent"]
        and not report["pendingReview"]
        and not report["duplicates"]
    ):
        doc["dataVersion"] = core_doc.get("dataVersion", doc["dataVersion"])
    report["counts"] = doc["counts"]
    report["dataVersion"] = doc["dataVersion"]
    report["pendingTotal"] = len(pending)
    return doc, report


def admit_rookie_class(
    core_doc: Mapping[str, Any],
    rookies: Sequence[Mapping[str, Any]],
    *,
    season: int,
    rank_limit: int = 500,
    now: str | None = None,
    rank_source_authorized: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """跨赛季新秀准入：把当季已验证的 Top N 排名新秀并入当季核心名单。

    仅接受带有稳定 ESPN ID、姓名、位置与有效展示排名（1..rank_limit）的球员；
    不按姓名合并，不因上一赛季核心名单过滤当季新秀；重复执行幂等。

    ``rank_source_authorized=False`` 表示当季新秀排名来源尚未取得发布授权：此时
    一律不准入，全部进入 ``pendingReview``，并在 ``policy.rankSource.rookieAuthorized``
    记录为 False（正式发布门禁会据此拒绝）。
    """
    errors = validate_core_roster(core_doc)
    if any(
        not item.startswith(("members_empty", "counts_mismatch", "data_version_mismatch"))
        for item in errors
    ):
        raise CoreRosterError(f"core_roster_invalid:{errors[0]}")
    if not _valid_int(season) or season < 1:
        raise CoreRosterError("season_invalid")
    current_season_raw = core_doc.get("season")
    current_season = current_season_raw if _valid_int(current_season_raw) else None
    if current_season is not None and season < current_season:
        raise CoreRosterError(f"season_regression:{season}<{current_season}")
    limit = _positive_int(rank_limit)
    if limit is None:
        limit = 500
    doc = json.loads(json.dumps(core_doc, ensure_ascii=False))
    stamp = _iso_or_none(now) or _now_iso()
    policy_value = doc.get("policy")
    policy_doc: dict[str, Any] = dict(policy_value) if isinstance(policy_value, Mapping) else {}
    rank_value = policy_doc.get("rankSource")
    rank_source_doc: dict[str, Any] = dict(rank_value) if isinstance(rank_value, Mapping) else {}
    rank_source_doc["rookieAuthorized"] = bool(rank_source_authorized)
    rank_source_doc["rookieSeason"] = season
    rank_source_doc["rookieRankLimit"] = limit
    policy_doc["rankSource"] = rank_source_doc
    doc["policy"] = policy_doc
    members: list[dict[str, Any]] = list(doc.get("members") or [])
    by_key = {str(item.get("playerKey")): item for item in members}
    by_espn = {
        _clean_id(item.get("espnId")): item for item in members if _clean_id(item.get("espnId"))
    }
    event_log: list[dict[str, Any]] = list(doc.get("dynamicEvents") or [])
    pending: list[dict[str, Any]] = list(doc.get("pendingReview") or [])
    report: dict[str, Any] = {
        "season": season,
        "rankLimit": limit,
        "rankSourceAuthorized": bool(rank_source_authorized),
        "added": [],
        "alreadyPresent": [],
        "skipped": [],
    }
    if not rank_source_authorized:
        for raw in rookies:
            if not isinstance(raw, Mapping):
                continue
            item = {
                "reason": "rank_source_unauthorized",
                "event": {
                    "type": "rookie_class",
                    "espnId": _clean_id(
                        raw.get("espnId") or raw.get("sourcePlayerId") or raw.get("id")
                    ),
                    "name": str(raw.get("name") or raw.get("playerName") or ""),
                    "season": season,
                },
            }
            pending.append(item)
            report["skipped"].append({**item["event"], "reason": "rank_source_unauthorized"})
        doc["pendingReview"] = pending
        doc["updatedAt"] = stamp
        doc["dataVersion"] = compute_core_version(doc)
        report["counts"] = doc.get("counts")
        report["dataVersion"] = doc["dataVersion"]
        report["pendingTotal"] = len(pending)
        return doc, report
    for raw in rookies:
        if not isinstance(raw, Mapping):
            report["skipped"].append({"reason": "rookie_not_object"})
            continue
        espn = _clean_id(raw.get("espnId") or raw.get("sourcePlayerId") or raw.get("id"))
        name = str(raw.get("name") or raw.get("playerName") or "").strip()
        position = str(raw.get("position") or "").strip().upper()
        rank_raw = raw.get("displayRank")
        rank = _positive_int(rank_raw)
        if rank is None:
            rank_raw = raw.get("rank")
            rank = _positive_int(rank_raw)
        if not espn or not espn.isdigit():
            report["skipped"].append({"espnId": espn, "reason": "invalid_player_id"})
            continue
        if not name or not position or rank is None or rank > limit:
            report["skipped"].append(
                {"espnId": espn, "name": name, "rank": rank, "reason": "rank_or_identity_invalid"}
            )
            continue
        if espn in by_espn:
            existing = by_espn[espn]
            reasons = list(existing.get("reasons") or [])
            if "rank" not in reasons:
                reasons.append("rank")
            existing["reasons"] = [code for code in REASON_CODES if code in reasons] + sorted(
                code for code in reasons if code not in REASON_CODES
            )
            report["alreadyPresent"].append({"espnId": espn, "name": existing.get("name")})
            continue
        key = f"espn:{espn}"
        if key in by_key:
            report["alreadyPresent"].append({"espnId": espn, "name": name})
            continue
        team = str(raw.get("team") or raw.get("teamAtRead") or "").strip().upper()
        member = {
            "playerKey": key,
            "espnId": espn,
            "entityType": "player",
            "status": "base_only",
            "name": name,
            "position": position,
            "team": team,
            "atlasRank": None,
            "displayRank": rank,
            "ranked": True,
            "reasons": ["rank"],
            "sources": ["rookie_class"],
            "evidenceKeys": [f"rank:{season}:{limit}:{rank}"],
            "season": season,
            "firstHitAt": stamp,
            "lastHitAt": stamp,
            "origin": "rule",
        }
        members.append(member)
        by_key[key] = member
        by_espn[espn] = member
        event_log.append(
            {
                "eventId": f"rookie:{season}:{espn}",
                "type": "rookie_class",
                "espnId": espn,
                "outcome": "added",
                "at": stamp,
            }
        )
        report["added"].append(
            {"espnId": espn, "name": name, "rank": rank, "playerKey": key, "season": season}
        )
    # 已有成员按上赛季排名准入但新赛季不再入榜时不移除（同赛季内粘性）；只推进赛季与新增
    doc["season"] = season
    members.sort(key=_member_sort_key)
    doc["members"] = members
    doc["counts"] = _count_members(members)
    doc["dynamicEvents"] = event_log
    doc["pendingReview"] = pending
    stats = dict(doc.get("stats") or {})
    stats["previousMissing"] = []
    stats["missingProtected"] = []
    doc["stats"] = stats
    doc["updatedAt"] = stamp
    doc["dataVersion"] = compute_core_version(doc)
    report["counts"] = doc["counts"]
    report["dataVersion"] = doc["dataVersion"]
    report["pendingTotal"] = len(pending)
    return doc, report


def validate_events_doc(doc: Mapping[str, Any]) -> list[str]:
    """校验外来事件文件结构：至少包含 events 列表。"""
    if not isinstance(doc, Mapping):
        return ["not_object"]
    if not isinstance(doc.get("events"), list):
        return ["events_not_list"]
    return []


if __name__ == "__main__":  # pragma: no cover - CLI 转发入口
    from src.players.core_build import main as _cli_main

    raise SystemExit(_cli_main())
