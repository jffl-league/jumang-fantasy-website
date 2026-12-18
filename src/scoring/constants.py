"""NFL position, lineup slot, pro team, and scoring stat mapping constants."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

NFL_PRO_TEAM_ABBREV: dict[int, str] = {
    1: "ATL",
    2: "BUF",
    3: "CHI",
    4: "CIN",
    5: "CLE",
    6: "DAL",
    7: "DEN",
    8: "DET",
    9: "GB",
    10: "TEN",
    11: "IND",
    12: "KC",
    13: "LV",
    14: "LAR",
    15: "MIA",
    16: "MIN",
    17: "NE",
    18: "NO",
    19: "NYG",
    20: "NYJ",
    21: "PHI",
    22: "ARI",
    23: "PIT",
    24: "LAC",
    25: "SF",
    26: "SEA",
    27: "TB",
    28: "WSH",
    29: "CAR",
    30: "JAX",
    33: "BAL",
    34: "HOU",
}

NFLVERSE_TEAM_ALIAS_TO_ESPN: dict[str, str] = {
    "LA": "LAR",
    "STL": "LAR",
    "SL": "LAR",
    "WAS": "WSH",
    "JAC": "JAX",
    "OAK": "LV",
    "SD": "LAC",
    "BLT": "BAL",
    "CLV": "CLE",
    "ARZ": "ARI",
    "HST": "HOU",
}

NFL_ABBREV_TO_PRO_TEAM_ID: dict[str, int] = {abbr: tid for tid, abbr in NFL_PRO_TEAM_ABBREV.items()}
for _alias, _canonical in NFLVERSE_TEAM_ALIAS_TO_ESPN.items():
    if _canonical in NFL_ABBREV_TO_PRO_TEAM_ID:
        NFL_ABBREV_TO_PRO_TEAM_ID[_alias] = NFL_ABBREV_TO_PRO_TEAM_ID[_canonical]

DEFAULT_POSITION_MAP: dict[int, str] = {
    1: "QB",
    2: "RB",
    3: "WR",
    4: "TE",
    5: "K",
    9: "DT",
    10: "DE",
    11: "LB",
    12: "CB",
    13: "S",
    16: "D/ST",
}

LINEUP_SLOT_MAP: dict[int, str] = {
    0: "QB",
    2: "RB",
    3: "RB/WR",
    4: "WR",
    5: "WR/TE",
    6: "TE",
    7: "OP",
    8: "DT",
    9: "DE",
    10: "LB",
    11: "DL",
    12: "CB",
    13: "S",
    14: "DB",
    15: "DP",
    16: "D/ST",
    17: "K",
    20: "Bench",
    21: "IR",
    23: "FLEX",
}
SLOT_MAP: dict[int, str] = LINEUP_SLOT_MAP
BENCH_SLOT_IDS: frozenset[int] = frozenset({20})
IR_SLOT_IDS: frozenset[int] = frozenset({21})
CANONICAL_SLOT_SEQUENCE: tuple[str, ...] = (
    "QB",
    "RB",
    "RB",
    "WR",
    "WR",
    "TE",
    "FLEX",
    "K",
    "D/ST",
    "DL",
    "DL",
    "LB",
    "DB",
    "DB",
    "DP",
)

STAT_MAPPING: dict[str, str] = {
    "3": "Pass Yds",
    "4": "Pass TD",
    "18": "Pass 400+ Bonus",
    "19": "Pass 2PT",
    "20": "Pass INT",
    "64": "QB Sacked",
    "24": "Rush Yds",
    "25": "Rush TD",
    "26": "Rush 2PT",
    "42": "Rec Yds",
    "43": "Rec TD",
    "44": "Rec 2PT",
    "53": "Reception (PPR)",
    "57": "Rec 200+ Bonus",
    "63": "Fumble Rec TD",
    "68": "Fumble",
    "72": "Fumble Lost",
    "86": "PAT Made",
    "88": "PAT Missed",
    "85": "FG Missed",
    "80": "FG Made (0-39 yds)",
    "77": "FG Made (40-49 yds)",
    "198": "FG Made (50-59 yds)",
    "201": "FG Made (60+ yds)",
    "108": "Solo Tackles",
    "107": "Assisted Tackles",
    "109": "Total Tackles",
    "99": "Sacks",
    "113": "Passes Defended",
    "95": "Def INT",
    "106": "Forced Fumble",
    "96": "Fumble Rec",
    "98": "Safety",
    "97": "Blocked Kick",
    "103": "INT Return TD",
    "104": "Fumble Return TD",
    "93": "Blocked Kick Return TD",
    "101": "KR TD",
    "102": "PR TD",
    "114": "Kickoff Return Yds",
    "115": "Punt Return Yds",
    "206": "Def 2PT Return",
    "209": "Def 1PT Safety",
    "89": "D/ST 0 Pts Allowed",
    "90": "D/ST 1-6 Pts Allowed",
    "91": "D/ST 7-13 Pts Allowed",
    "92": "D/ST 14-17 Pts Allowed",
    "122": "D/ST 18-27 Pts Allowed",
    "123": "D/ST 28-34 Pts Allowed",
    "124": "D/ST 35-45 Pts Allowed",
    "125": "D/ST 46+ Pts Allowed",
    "128": "D/ST <100 Yds Allowed",
    "129": "D/ST 100-199 Yds Allowed",
    "130": "D/ST 200-299 Yds Allowed",
    "131": "D/ST 300-349 Yds Allowed",
    "132": "D/ST 350-399 Yds Allowed",
    "133": "D/ST 400-449 Yds Allowed",
    "134": "D/ST 450-499 Yds Allowed",
    "135": "D/ST 500-549 Yds Allowed",
    "136": "D/ST 550+ Yds Allowed",
}


def get_player_position(pos_id: Any, eligible_slots: Sequence[int] | None = None) -> str:
    """Resolve natural player position with priority on `eligibleSlots`."""
    if eligible_slots:
        slot_priority = (
            (0, "QB"),
            (2, "RB"),
            (4, "WR"),
            (6, "TE"),
            (17, "K"),
            (16, "D/ST"),
            (10, "LB"),
            (9, "DE"),
            (8, "DT"),
            (11, "DL"),
            (12, "CB"),
            (13, "S"),
            (14, "DB"),
            (15, "DP"),
        )
        for slot_id, label in slot_priority:
            if slot_id in eligible_slots:
                return label
    if isinstance(pos_id, int):
        return DEFAULT_POSITION_MAP.get(pos_id, "FLEX")
    try:
        return DEFAULT_POSITION_MAP.get(int(pos_id), "FLEX")
    except (ValueError, TypeError):
        return "FLEX"


def get_roster_slot(slot_id: int) -> str:
    """Return human-readable lineup slot label for an ESPN `lineupSlotId`."""
    return LINEUP_SLOT_MAP.get(slot_id, f"SLOT_{slot_id}")


def get_nfl_pro_team_abbrev(pro_team_id: int | None) -> str:
    """Map ESPN `proTeamId` to canonical NFL abbreviation (`'FA'` if unknown)."""
    if pro_team_id is None:
        return "FA"
    return NFL_PRO_TEAM_ABBREV.get(int(pro_team_id), "FA")


def resolve_nfl_pro_team_id(team_abbrev: str | None) -> int | None:
    """Map nflverse or ESPN team abbreviation (including aliases) to `proTeamId`."""
    if not team_abbrev:
        return None
    norm = str(team_abbrev).strip().upper()
    if not norm or norm == "FA":
        return None
    return NFL_ABBREV_TO_PRO_TEAM_ID.get(norm)
