"""ESPN / NFL 位置、槽位、球队缩写与对账容差常量。"""

from __future__ import annotations

from datetime import timedelta, timezone

# 北京时间固定 UTC+8（中国无夏令时），避免依赖系统 tzdata
BJT = timezone(timedelta(hours=8))

POSITION_MAP: dict[int, str] = {
    1: "QB",
    2: "RB",
    3: "WR",
    4: "TE",
    5: "K",
    8: "DT",
    9: "DE",
    10: "LB",
    11: "CB",
    12: "S",
    16: "D/ST",
}

PBP_POSITION_MAP: dict[int, str] = {
    1: "QB",
    2: "RB",
    3: "WR",
    4: "TE",
    5: "K",
    16: "D/ST",
}

REPORT_POS_ABBR: dict[int, str] = {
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

SLOT_MAP: dict[int, str] = {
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
    20: "BE",
    21: "IR",
    23: "FLEX",
}

PBP_SLOT_MAP: dict[int, str] = {**SLOT_MAP, 20: "Bench"}

BENCH_SLOTS: set[int] = {20}
IR_SLOTS: set[int] = {21}
NON_SCORING_SLOTS: set[int] = BENCH_SLOTS | IR_SLOTS

# ESPN 用 NORMAL 表示无伤病，league.json 用 ACTIVE
INJURY_MAP: dict[str, str] = {"NORMAL": "ACTIVE"}
PROJ_EPSILON = 0.05  # 预测分微小波动不值得重建整张长图
RECON_TOLERANCE = 0.05  # 比分与首发合计的对账容差（ESPN appliedTotal 为两位小数）
BYE_FILE = "bye-weeks.json"
IGNORE_FIELDS: set[str] = {"syncedAt", "lastSync", "standingsUpdatedAt"}

PRO_TEAM: dict[int, str] = {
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
