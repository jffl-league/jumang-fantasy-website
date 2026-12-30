"""WB-03B 位置/槽位字典与多位置资格解析（只复用仓库已验证映射，纯函数）。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from src.atlas.positions import ATLAS_POSITIONS, POSITION_LABELS_ZH
from src.common.constants import POSITION_MAP, SLOT_MAP

SLOT_ORDER: tuple[int, ...] = tuple(sorted(SLOT_MAP))

POSITION_SLOTS: dict[int, str] = {
    0: "QB",
    2: "RB",
    4: "WR",
    6: "TE",
    8: "DT",
    9: "DE",
    10: "LB",
    11: "DL",
    12: "CB",
    13: "S",
    14: "DB",
    16: "D/ST",
    17: "K",
}
LINEUP_ONLY_SLOTS: dict[int, str] = {
    3: "RB/WR",
    5: "WR/TE",
    7: "OP",
    15: "DP",
    23: "FLEX",
}
NON_POSITION_SLOTS: dict[int, str] = {20: "BE", 21: "IR"}
SUBPOSITION_TO_ATLAS: dict[str, str] = {
    "DT": "DL",
    "DE": "DL",
    "LB": "LB",
    "CB": "DB",
    "S": "DB",
}
DETAIL_TO_SUBPOSITION_GROUP: dict[str, str] = {
    "QB": "QB",
    "RB": "RB",
    "WR": "WR",
    "TE": "TE",
    "DT": "DL",
    "DE": "DL",
    "DL": "DL",
    "LB": "LB",
    "CB": "DB",
    "S": "DB",
    "DB": "DB",
    "K": "K",
    "D/ST": "D/ST",
}


def _as_slot_list(eligible_slots: Any) -> list[Any]:
    if eligible_slots is None:
        return []
    if isinstance(eligible_slots, (str, bytes)):
        return [part.strip() for part in str(eligible_slots).split(",") if part.strip()]
    if isinstance(eligible_slots, Sequence):
        return list(eligible_slots)
    return [eligible_slots]


def _slot_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def classify_slots(eligible_slots: Any) -> dict[str, Any]:
    """把 ESPN eligibleSlots 分为直接位置槽、纯阵容槽、非位置槽与未知码。

    仅直接位置槽才构成球员可用位置资格；FLEX/OP/DP 等只是阵容资格；
    BE/IR 剔除；未知枚举保留原值并计数；不以槽位个数推算多位置资格。
    """
    raw = _as_slot_list(eligible_slots)
    positions: set[str] = set()
    groups: set[str] = set()
    lineup_only: list[str] = []
    non_position: list[str] = []
    unknown: list[str] = []
    team_entity_slot = False
    normalized_raw: list[int | str] = []
    for item in raw:
        slot = _slot_int(item)
        if slot is None:
            text = str(item)
            unknown.append(text)
            normalized_raw.append(text)
            continue
        normalized_raw.append(slot)
        if slot == 16:
            team_entity_slot = True
            groups.add("D/ST")
            continue
        if slot in POSITION_SLOTS:
            label = POSITION_SLOTS[slot]
            positions.add(label)
            groups.add(DETAIL_TO_SUBPOSITION_GROUP.get(label, label))
            continue
        if slot in LINEUP_ONLY_SLOTS:
            lineup_only.append(LINEUP_ONLY_SLOTS[slot])
            continue
        if slot in NON_POSITION_SLOTS:
            non_position.append(NON_POSITION_SLOTS[slot])
            continue
        unknown.append(str(slot))
    return {
        "raw": normalized_raw,
        "positions": sorted(positions),
        "positionGroups": sorted(groups),
        "teamEntitySlot": team_entity_slot,
        "lineupOnlySlots": sorted(set(lineup_only)),
        "nonPositionSlots": sorted(set(non_position)),
        "unknownSlots": sorted(set(unknown)),
        "unknownCount": len(unknown),
        "multiPosition": len(positions) > 1,
    }


def _scope_slug(scope: Any) -> str | None:
    if not isinstance(scope, Mapping):
        return None
    league = str(scope.get("league") or "").strip()
    season_value = scope.get("season")
    season = "" if season_value is None else str(season_value)
    observed_at = str(scope.get("observedAt") or "").strip()
    if not league or not season or not observed_at:
        return None
    return f"{league}|{season}|{observed_at}"


def filter_by_eligibility(
    rows: Sequence[Mapping[str, Any]],
    selected_positions: Sequence[str] | None,
    eligibility_scope: Mapping[str, Any] | None = None,
) -> list[Mapping[str, Any]]:
    """多选并集、结果去重；仅在当前联盟/赛季/时点资格完整可信时启用。"""
    chosen = sorted({str(pos).strip().upper() for pos in (selected_positions or []) if pos})
    wanted_scope = _scope_slug(eligibility_scope)
    if not chosen or not wanted_scope:
        return list(rows)
    out: list[Mapping[str, Any]] = []
    seen: set[str] = set()
    for row in rows:
        row_key = str(row.get("id", ""))
        eligibility = row.get("eligibility") if isinstance(row, Mapping) else None
        if not isinstance(eligibility, Mapping) or eligibility.get("complete") is not True:
            continue
        if _scope_slug(eligibility.get("scope")) != wanted_scope:
            continue
        positions = {str(pos).strip().upper() for pos in eligibility.get("positions", []) if pos}
        if not positions.intersection(chosen):
            continue
        if row_key and row_key in seen:
            continue
        if row_key:
            seen.add(row_key)
        out.append(row)
    return out


def build_position_mapping_document() -> dict[str, Any]:
    slots: list[dict[str, Any]] = []
    for slot_id in SLOT_ORDER:
        label = SLOT_MAP[slot_id]
        if slot_id == 16:
            kind = "team_entity"
            entry_positions: list[str] = ["D/ST"]
            note = "球队防守组实体，不进入个人八位置图鉴"
        elif slot_id in POSITION_SLOTS:
            kind = "position"
            entry_positions = [POSITION_SLOTS[slot_id]]
            note = "直接位置槽，可作为可用资格"
        elif slot_id in LINEUP_ONLY_SLOTS:
            kind = "lineup_only"
            entry_positions = []
            note = "仅阵容资格槽（FLEX/OP/DP 等），不作为球员位置资格"
        else:
            kind = "non_position"
            entry_positions = []
            note = "非位置槽（BE/IR），资格解析剔除"
        slots.append(
            {
                "slotId": slot_id,
                "label": label,
                "kind": kind,
                "positions": entry_positions,
                "note": note,
            }
        )
    return {
        "schema": "wb03-position-map-1",
        "scope": {
            "appliesTo": "JFFL 图鉴 8 位置与三盟 ESPN eligibleSlots 离线解析",
            "atlasRosterFrozen": "2026 W15 冻结 890 人（仅主位置口径）",
            "eligibilityFilter": (
                "仅当当前联盟、赛季、观测时点具备完整可信 eligibleSlots 时启用；"
                "不将 W13 单盟资格填入 W15 三盟页面"
            ),
            "flexPolicy": "FLEX/OP/DP/RB-WR/WR-TE 仅记为阵容资格，不推定为球员位置资格",
        },
        "atlasPositions": [
            {
                "code": pos,
                "label": POSITION_LABELS_ZH.get(pos, ""),
                "group": "offense"
                if pos in ("QB", "RB", "WR", "TE")
                else ("defense" if pos in ("DL", "LB", "DB") else "special"),
            }
            for pos in ATLAS_POSITIONS
        ],
        "espnPositionIds": {str(key): value for key, value in sorted(POSITION_MAP.items())},
        "subPositionGroups": dict(SUBPOSITION_TO_ATLAS),
        "slots": slots,
        "unknownPolicy": {
            "unknownSlots": "保留原始值并计数，不猜测映射",
            "unknownTeamCode": "DST 待核对，不生成 DST:<队码>",
            "negativeNonTeamId": "不视为防守组，按非法个人 ID 处理",
            "ambiguousRawPositions": {
                "EDGE": {
                    "preserveRaw": True,
                    "atlasMapping": "DL",
                    "note": "nflverse position/ngs_position 与 ESPN 来源位置分开记录，保留差异",
                },
                "DT": {"preserveRaw": True, "atlasMapping": "DL"},
                "DE": {"preserveRaw": True, "atlasMapping": "DL"},
                "CB": {"preserveRaw": True, "atlasMapping": "DB"},
                "S": {"preserveRaw": True, "atlasMapping": "DB"},
                "DB": {"preserveRaw": True, "atlasMapping": "DB"},
            },
        },
    }
