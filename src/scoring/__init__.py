"""多盟 JFFL 计分规则解析、导出与球员得分计算引擎。"""

from src.scoring.calculator import compute_floor_ceiling, score_player_counts
from src.scoring.constants import (
    BENCH_SLOT_IDS,
    CANONICAL_SLOT_SEQUENCE,
    DEFAULT_POSITION_MAP,
    IR_SLOT_IDS,
    LINEUP_SLOT_MAP,
    NFL_ABBREV_TO_PRO_TEAM_ID,
    NFL_PRO_TEAM_ABBREV,
    NFLVERSE_TEAM_ALIAS_TO_ESPN,
    SLOT_MAP,
    STAT_MAPPING,
    get_nfl_pro_team_abbrev,
    get_player_position,
    get_roster_slot,
    resolve_nfl_pro_team_id,
)
from src.scoring.rules import (
    NflSettingsParser,
    StrictRules,
    build_scoring_document,
    write_league_scoring,
)

__all__ = [
    "BENCH_SLOT_IDS",
    "CANONICAL_SLOT_SEQUENCE",
    "DEFAULT_POSITION_MAP",
    "IR_SLOT_IDS",
    "LINEUP_SLOT_MAP",
    "NFL_ABBREV_TO_PRO_TEAM_ID",
    "NFL_PRO_TEAM_ABBREV",
    "NFLVERSE_TEAM_ALIAS_TO_ESPN",
    "NflSettingsParser",
    "SLOT_MAP",
    "STAT_MAPPING",
    "StrictRules",
    "build_scoring_document",
    "compute_floor_ceiling",
    "get_nfl_pro_team_abbrev",
    "get_player_position",
    "get_roster_slot",
    "resolve_nfl_pro_team_id",
    "score_player_counts",
    "write_league_scoring",
]
