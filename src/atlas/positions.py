"""图鉴 8 位置标准归并、合格池门槛、轴线规格及周度原子计数映射。"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.atlas.ratings import AxisSpec

ATLAS_POSITIONS: tuple[str, ...] = ("QB", "RB", "WR", "TE", "DL", "LB", "DB", "K")

POSITION_LABELS_ZH: dict[str, str] = {
    "QB": "四分卫",
    "RB": "跑卫",
    "WR": "外接手",
    "TE": "近端锋",
    "DL": "防守前线",
    "LB": "线卫",
    "DB": "防守后卫",
    "K": "踢球手",
}

_RAW_TO_ATLAS_POS: dict[str, str] = {
    "QB": "QB",
    "RB": "RB",
    "WR": "WR",
    "TE": "TE",
    "K": "K",
    "DL": "DL",
    "DE": "DL",
    "LDE": "DL",
    "RDE": "DL",
    "ED": "DL",
    "RUSHER": "DL",
    "DT": "DL",
    "NT": "DL",
    "IDL": "DL",
    "NG": "DL",
    "EDGE": "DL",
    "LB": "LB",
    "ILB": "LB",
    "LILB": "LB",
    "RILB": "LB",
    "MLB": "LB",
    "OLB": "LB",
    "LOLB": "LB",
    "ROLB": "LB",
    "WILL": "LB",
    "MIKE": "LB",
    "SAM": "LB",
    "DB": "DB",
    "CB": "DB",
    "NCB": "DB",
    "SCB": "DB",
    "LCB": "DB",
    "RCB": "DB",
    "S": "DB",
    "SS": "DB",
    "FS": "DB",
    "SAF": "DB",
}

_NGS_EDGE_POSITIONS: frozenset[str] = frozenset({"EDGE"})
_DEPTH_EDGE_POSITIONS: frozenset[str] = frozenset({"EDGE", "LEO", "RUSH"})
_NGS_IDL_POSITIONS: frozenset[str] = frozenset({"INTERIOR_LINE", "INT_DL", "IDL", "DT", "NT"})
_NGS_CB_POSITIONS: frozenset[str] = frozenset({"SLOT_CB", "CB"})
_DEPTH_CB_POSITIONS: frozenset[str] = frozenset({"CB", "NCB", "SCB", "LCB", "RCB"})
_NGS_S_POSITIONS: frozenset[str] = frozenset({"SAFETY", "FS", "SS", "S"})
_DEPTH_S_POSITIONS: frozenset[str] = frozenset({"FS", "SS", "S", "SAF"})

QUALIFICATION_RULES: dict[str, dict[str, int]] = {
    "QB": {"minGames": 5, "minAttempts": 100},
    "RB": {"minGames": 5, "minTouches": 35},
    "WR": {"minGames": 5, "minTargets": 25},
    "TE": {"minGames": 5, "minTargets": 20},
    "DL": {"minGames": 5, "minDefSnaps": 180, "fallbackEvents": 10},
    "LB": {"minGames": 5, "minDefSnaps": 180, "fallbackEvents": 15},
    "DB": {"minGames": 5, "minDefSnaps": 180, "fallbackEvents": 15},
    "K": {"minGames": 5, "minFgAtt": 8},
}

FLOOR_CEILING_MIN_GAMES = 8

# 标准 JFFL PPR + IDP + K 规则兜底（仅当某盟尚未生成 scoring.json 与 espn_raw 时使用）
DEFAULT_JFFL_SCORING_RULES: dict[str, float] = {
    "Pass Yds": 0.08,
    "Pass TD": 6.0,
    "Pass 400+ Bonus": 5.0,
    "Pass 2PT": 4.0,
    "Pass INT": -3.5,
    "QB Sacked": -0.75,
    "Rush Yds (RB)": 0.2,
    "Rush Yds (Other)": 0.16,
    "Rush TD": 4.0,
    "Rush 2PT": 4.0,
    "Rec Yds": 0.18,
    "Rec TD": 6.0,
    "Rec 2PT": 4.0,
    "Reception (PPR)": 1.0,
    "Rec 200+ Bonus": 5.0,
    "Fumble Rec TD": 6.0,
    "Fumble": -2.0,
    "Fumble Lost": -2.0,
    "PAT Made": 1.0,
    "PAT Missed": -2.0,
    "FG Missed": -2.0,
    "FG Made (0-39 yds)": 3.0,
    "FG Made (40-49 yds)": 4.0,
    "FG Made (50-59 yds)": 5.0,
    "FG Made (60+ yds)": 10.0,
    "Solo Tackles": 1.5,
    "Assisted Tackles": 0.55,
    "Total Tackles": 0.5,
    "Sacks": 5.0,
    "Passes Defended": 3.5,
    "Def INT": 10.0,
    "Forced Fumble": 6.0,
    "Fumble Rec": 8.0,
    "Safety": 8.0,
    "Blocked Kick": 4.0,
    "INT Return TD": 6.0,
    "Fumble Return TD": 6.0,
    "Def 2PT Return": 2.0,
    "Def 1PT Safety": 1.0,
}

POSITION_AXIS_SPECS: dict[str, tuple[AxisSpec, ...]] = {
    "QB": (
        AxisSpec("pass_att_pg", "传球用量", "basic", "num", 5, description="场均传球尝试次数"),
        AxisSpec("pass_yds_pg", "传球产出", "basic", "num", 5, description="场均传球码数"),
        AxisSpec("pass_td_pg", "传球达阵", "basic", "num", 5, description="场均传球达阵"),
        AxisSpec("rush_yds_pg", "冲球产出", "basic", "num", 5, description="场均冲球码数"),
        AxisSpec("rush_td_pg", "冲球达阵", "basic", "num", 5, description="场均冲球达阵"),
        AxisSpec(
            "turnover_rate",
            "失误率",
            "basic",
            "pct",
            100,
            lower_is_better=True,
            description="(抄截+丢球)/回撤档，越低越好",
        ),
        AxisSpec(
            "fantasy_p25",
            "得分下限",
            "basic",
            "pts",
            FLOOR_CEILING_MIN_GAMES,
            description="按所选联盟规则实际单场得分 P25",
            dynamic_scoring=True,
        ),
        AxisSpec(
            "fantasy_p90",
            "得分上限",
            "basic",
            "pts",
            FLOOR_CEILING_MIN_GAMES,
            description="按所选联盟规则实际单场得分 P90",
            dynamic_scoring=True,
        ),
        AxisSpec("epa_per_db", "回撤效率", "advanced", "num", 100, description="每次回撤 EPA 均值"),
        AxisSpec("cpoe", "传球精准度", "advanced", "num", 100, description="完成率超预期 CPOE (%)"),
        AxisSpec(
            "deep_rate", "深远传球", "advanced", "pct", 100, description="空中 20+ 码传球占比"
        ),
        AxisSpec(
            "pa_epa",
            "假跑效率",
            "advanced",
            "num",
            20,
            description="FTN 假跑真传(Play Action)每次EPA",
        ),
        AxisSpec(
            "blitz_epa", "抗突袭", "advanced", "num", 25, description="面对5+突袭者每次回撤EPA"
        ),
        AxisSpec("oop_epa", "移动出袋", "advanced", "num", 15, description="离开口袋出手每档EPA"),
        AxisSpec(
            "sack_rate",
            "被擒杀率",
            "advanced",
            "pct",
            100,
            lower_is_better=True,
            description="被擒杀档 ÷ 总回撤档，越低越好",
        ),
        AxisSpec(
            "scramble_rate",
            "自主冲球",
            "advanced",
            "pct",
            100,
            description="临时冲球 scramble 占回撤比例",
        ),
    ),
    "RB": (
        AxisSpec("carries_pg", "冲球用量", "basic", "num", 5, description="场均冲球次数"),
        AxisSpec(
            "backfield_share",
            "后场占比",
            "basic",
            "pct",
            35,
            description="个人触球占同队跑卫总触球比例",
        ),
        AxisSpec("rush_yds_pg", "冲球产出", "basic", "num", 5, description="场均冲球码数"),
        AxisSpec(
            "rec_contrib_pg",
            "接球贡献",
            "basic",
            "num",
            5,
            description="场均接球次 + 场均接球码/10",
        ),
        AxisSpec(
            "explosive_runs_pg", "长冲次数", "basic", "num", 5, description="场均 10+ 码冲球次数"
        ),
        AxisSpec(
            "gl_carries_pg", "门线机会", "basic", "num", 5, description="场均对方 5 码线内冲球"
        ),
        AxisSpec(
            "fantasy_p25",
            "得分下限",
            "basic",
            "pts",
            FLOOR_CEILING_MIN_GAMES,
            description="按所选联盟规则实际单场得分 P25",
            dynamic_scoring=True,
        ),
        AxisSpec(
            "fantasy_p90",
            "得分上限",
            "basic",
            "pts",
            FLOOR_CEILING_MIN_GAMES,
            description="按所选联盟规则实际单场得分 P90",
            dynamic_scoring=True,
        ),
        AxisSpec("ypc", "冲球均码", "advanced", "num", 40, description="每次冲球平均推进码数"),
        AxisSpec(
            "epa_per_rush", "每冲EPA", "advanced", "num", 40, description="每次冲球期望得分贡献"
        ),
        AxisSpec("success_rate", "成功率", "advanced", "pct", 40, description="EPA > 0 的冲球占比"),
        AxisSpec(
            "stuffed_rate",
            "受阻率",
            "advanced",
            "pct",
            40,
            lower_is_better=True,
            description="推进 <= 0 码冲球占比，越低越好",
        ),
        AxisSpec(
            "big_run_rate", "长冲率", "advanced", "pct", 40, description="推进 15+ 码爆发冲球占比"
        ),
        AxisSpec(
            "yds_per_target", "每目标码", "advanced", "num", 12, description="每次接球目标产出码数"
        ),
        AxisSpec(
            "heavy_box_ypc",
            "8+人Box",
            "advanced",
            "num",
            15,
            description="面对 8+ 防守箱体冲球均码",
        ),
        AxisSpec(
            "light_box_ypc",
            "≤6人Box",
            "advanced",
            "num",
            15,
            description="面对 <=6 防守箱体冲球均码",
        ),
    ),
    "WR": (
        AxisSpec("targets_pg", "目标球量", "basic", "num", 5, description="场均被针对目标次数"),
        AxisSpec("target_share", "目标占比", "basic", "pct", 25, description="全队目标占有率"),
        AxisSpec("rec_pg", "接球产出", "basic", "num", 5, description="场均完成接球次数"),
        AxisSpec("rec_yds_pg", "码数产出", "basic", "num", 5, description="场均接球码数"),
        AxisSpec("big_rec_pg", "大码接球", "basic", "num", 5, description="场均 20+ 码接球"),
        AxisSpec(
            "rz_targets_pg", "红区目标", "basic", "num", 5, description="场均对方 20 码线内目标"
        ),
        AxisSpec(
            "fantasy_p25",
            "得分下限",
            "basic",
            "pts",
            FLOOR_CEILING_MIN_GAMES,
            description="按所选联盟规则实际单场得分 P25",
            dynamic_scoring=True,
        ),
        AxisSpec(
            "fantasy_p90",
            "得分上限",
            "basic",
            "pts",
            FLOOR_CEILING_MIN_GAMES,
            description="按所选联盟规则实际单场得分 P90",
            dynamic_scoring=True,
        ),
        AxisSpec("adot", "平均纵深", "advanced", "num", 25, description="平均目标空中纵深 aDOT"),
        AxisSpec(
            "yds_per_target", "每目标码", "advanced", "num", 25, description="每次目标产出码数 YPT"
        ),
        AxisSpec("ypr", "接球均码", "advanced", "num", 15, description="每次完成接球平均码数"),
        AxisSpec(
            "drop_rate",
            "漏接率",
            "advanced",
            "pct",
            15,
            lower_is_better=True,
            description="FTN 脱手/可接目标，越低越好",
        ),
        AxisSpec(
            "yac_oe", "超预期YAC", "advanced", "num", 15, description="接球后推进超越模型均值(码)"
        ),
        AxisSpec(
            "contested_rate",
            "对抗接球",
            "advanced",
            "pct",
            10,
            description="受身体对抗目标成功接球率",
        ),
        AxisSpec(
            "epa_per_target", "每目标EPA", "advanced", "num", 25, description="每次传球目标EPA均值"
        ),
        AxisSpec("wopr", "机会权重", "advanced", "num", 25, description="WOPR 综合球权占比"),
    ),
    "TE": (
        AxisSpec("targets_pg", "目标球量", "basic", "num", 5, description="场均被针对目标次数"),
        AxisSpec("target_share", "目标占比", "basic", "pct", 20, description="全队目标占有率"),
        AxisSpec("rec_pg", "接球产出", "basic", "num", 5, description="场均完成接球次数"),
        AxisSpec("rec_yds_pg", "码数产出", "basic", "num", 5, description="场均接球码数"),
        AxisSpec(
            "rz_targets_pg", "红区机会", "basic", "num", 5, description="场均对方 20 码线内目标"
        ),
        AxisSpec("ez_targets_pg", "达阵区", "basic", "num", 5, description="场均直指端区目标"),
        AxisSpec(
            "fantasy_p25",
            "得分下限",
            "basic",
            "pts",
            FLOOR_CEILING_MIN_GAMES,
            description="按所选联盟规则实际单场得分 P25",
            dynamic_scoring=True,
        ),
        AxisSpec(
            "fantasy_p90",
            "得分上限",
            "basic",
            "pts",
            FLOOR_CEILING_MIN_GAMES,
            description="按所选联盟规则实际单场得分 P90",
            dynamic_scoring=True,
        ),
        AxisSpec("adot", "平均纵深", "advanced", "num", 20, description="平均目标空中纵深 aDOT"),
        AxisSpec(
            "yds_per_target", "每目标码", "advanced", "num", 20, description="每次目标产出码数 YPT"
        ),
        AxisSpec(
            "drop_rate",
            "漏接率",
            "advanced",
            "pct",
            12,
            lower_is_better=True,
            description="FTN 脱手/可接目标，越低越好",
        ),
        AxisSpec(
            "contested_rate",
            "对抗接球",
            "advanced",
            "pct",
            8,
            description="受身体对抗目标成功接球率",
        ),
        AxisSpec(
            "yac_oe", "超预期YAC", "advanced", "num", 12, description="接球后推进超越模型均值(码)"
        ),
        AxisSpec(
            "rz_conv_rate", "红区终结", "advanced", "pct", 5, description="红区接球达阵 ÷ 红区目标"
        ),
        AxisSpec(
            "epa_per_target", "每目标EPA", "advanced", "num", 20, description="每次传球目标EPA均值"
        ),
        AxisSpec("wopr", "机会权重", "advanced", "num", 20, description="WOPR 综合球权占比"),
    ),
    "DL": (
        AxisSpec("def_snaps_pg", "防守上场", "basic", "num", 5, description="场均防守端上场档数"),
        AxisSpec("solo_pg", "场均独擒", "basic", "num", 5, description="场均独立擒抱"),
        AxisSpec("assist_pg", "场均协擒", "basic", "num", 5, description="场均协助擒抱"),
        AxisSpec("tfl_pg", "场均TFL", "basic", "num", 5, description="场均失码擒抱 TFL"),
        AxisSpec("sacks_pg", "场均擒杀", "basic", "num", 5, description="场均擒杀四分卫"),
        AxisSpec("qb_hits_pg", "场均撞击", "basic", "num", 5, description="场均四分卫撞击 QB Hits"),
        AxisSpec(
            "fantasy_p25",
            "得分下限",
            "basic",
            "pts",
            FLOOR_CEILING_MIN_GAMES,
            description="按所选联盟规则实际单场得分 P25",
            dynamic_scoring=True,
        ),
        AxisSpec(
            "fantasy_p90",
            "得分上限",
            "basic",
            "pts",
            FLOOR_CEILING_MIN_GAMES,
            description="按所选联盟规则实际单场得分 P90",
            dynamic_scoring=True,
        ),
        AxisSpec("def_snap_pct", "出勤比例", "advanced", "pct", 5, description="防守上场时间占比"),
        AxisSpec(
            "tackles_per_100", "百档擒抱", "advanced", "num", 180, description="每百防守档总擒抱"
        ),
        AxisSpec(
            "run_tackle_rate",
            "防跑参与",
            "advanced",
            "pct",
            180,
            description="防跑档在总擒抱中的占比",
        ),
        AxisSpec(
            "run_tfl_rate", "防跑TFL", "advanced", "pct", 5, description="防跑 TFL 占总 TFL 比例"
        ),
        AxisSpec("tfl_per_100", "百档TFL", "advanced", "num", 180, description="每百防守档 TFL"),
        AxisSpec(
            "qb_hits_per_100", "QB撞击", "advanced", "num", 180, description="每百防守档 QB Hits"
        ),
        AxisSpec(
            "sacks_per_100", "百档擒杀", "advanced", "num", 180, description="每百防守档擒杀数"
        ),
        AxisSpec(
            "turnover_per_100",
            "球权事件率",
            "advanced",
            "num",
            180,
            description="每百防守档(抄截+造/收掉球)",
        ),
    ),
    "LB": (
        AxisSpec("def_snaps_pg", "防守上场", "basic", "num", 5, description="场均防守端上场档数"),
        AxisSpec("solo_pg", "场均独擒", "basic", "num", 5, description="场均独立擒抱"),
        AxisSpec("assist_pg", "场均协擒", "basic", "num", 5, description="场均协助擒抱"),
        AxisSpec("tfl_pg", "场均TFL", "basic", "num", 5, description="场均失码擒抱"),
        AxisSpec("sacks_pg", "场均擒杀", "basic", "num", 5, description="场均擒杀四分卫"),
        AxisSpec(
            "turnovers_pg", "场均造失误", "basic", "num", 5, description="场均抄截+造掉球+回收掉球"
        ),
        AxisSpec(
            "fantasy_p25",
            "得分下限",
            "basic",
            "pts",
            FLOOR_CEILING_MIN_GAMES,
            description="按所选联盟规则实际单场得分 P25",
            dynamic_scoring=True,
        ),
        AxisSpec(
            "fantasy_p90",
            "得分上限",
            "basic",
            "pts",
            FLOOR_CEILING_MIN_GAMES,
            description="按所选联盟规则实际单场得分 P90",
            dynamic_scoring=True,
        ),
        AxisSpec("def_snap_pct", "出勤比例", "advanced", "pct", 5, description="防守上场时间占比"),
        AxisSpec(
            "tackles_per_100", "百档擒抱", "advanced", "num", 180, description="每百防守档总擒抱"
        ),
        AxisSpec(
            "run_tackle_rate",
            "防跑参与",
            "advanced",
            "pct",
            180,
            description="防跑事件占全部擒抱比例",
        ),
        AxisSpec(
            "pass_tackle_rate",
            "防传参与",
            "advanced",
            "pct",
            180,
            description="传球完成后的防传擒抱占比",
        ),
        AxisSpec("tfl_per_100", "百档TFL", "advanced", "num", 180, description="每百防守档 TFL"),
        AxisSpec(
            "qb_hits_per_100", "QB撞击", "advanced", "num", 180, description="每百防守档 QB Hits"
        ),
        AxisSpec(
            "pd_per_100", "百档破传", "advanced", "num", 180, description="每百防守档破坏传球"
        ),
        AxisSpec(
            "turnover_per_100",
            "球权事件率",
            "advanced",
            "num",
            180,
            description="每百防守档制造球权事件",
        ),
    ),
    "DB": (
        AxisSpec("def_snaps_pg", "防守上场", "basic", "num", 5, description="场均防守端上场档数"),
        AxisSpec("solo_pg", "场均独擒", "basic", "num", 5, description="场均独立擒抱"),
        AxisSpec("assist_pg", "场均协擒", "basic", "num", 5, description="场均协助擒抱"),
        AxisSpec(
            "pd_pg", "场均破传", "basic", "num", 5, description="场均破坏传球 Passes Defended"
        ),
        AxisSpec("int_pg", "场均抄截", "basic", "num", 5, description="场均抄截 Interceptions"),
        AxisSpec(
            "fumble_events_pg", "掉球事件", "basic", "num", 5, description="场均造掉球+回收对方掉球"
        ),
        AxisSpec(
            "fantasy_p25",
            "得分下限",
            "basic",
            "pts",
            FLOOR_CEILING_MIN_GAMES,
            description="按所选联盟规则实际单场得分 P25",
            dynamic_scoring=True,
        ),
        AxisSpec(
            "fantasy_p90",
            "得分上限",
            "basic",
            "pts",
            FLOOR_CEILING_MIN_GAMES,
            description="按所选联盟规则实际单场得分 P90",
            dynamic_scoring=True,
        ),
        AxisSpec("def_snap_pct", "出勤比例", "advanced", "pct", 5, description="防守上场时间占比"),
        AxisSpec(
            "tackles_per_100", "百档擒抱", "advanced", "num", 180, description="每百防守档总擒抱"
        ),
        AxisSpec(
            "run_tackle_rate",
            "防跑参与",
            "advanced",
            "pct",
            180,
            description="防跑擒抱占全部擒抱比例",
        ),
        AxisSpec(
            "pass_tackle_rate",
            "接后擒抱",
            "advanced",
            "pct",
            180,
            description="防接球后擒抱占全部擒抱比例",
        ),
        AxisSpec("tfl_per_100", "百档TFL", "advanced", "num", 180, description="每百防守档 TFL"),
        AxisSpec(
            "pd_per_100", "百档破传", "advanced", "num", 180, description="每百防守档破坏传球"
        ),
        AxisSpec("int_per_100", "百档抄截", "advanced", "num", 180, description="每百防守档抄截"),
        AxisSpec(
            "turnover_per_100",
            "球权事件率",
            "advanced",
            "num",
            180,
            description="每百防守档制造球权事件",
        ),
    ),
    "K": (
        AxisSpec("fg_pct", "FG 准度", "card", "pct", 8, description="任意球命中率（含被封堵）"),
        AxisSpec("pat_pct", "PAT 准度", "card", "pct", 10, description="附加分踢球命中率"),
        AxisSpec("fg_50_pct", "50+ 准度", "card", "pct", 4, description="50 码及以上长射命中率"),
        AxisSpec("fg_att_pg", "场均尝试", "card", "num", 5, description="场均任意球射门次数"),
        AxisSpec(
            "fantasy_p25",
            "得分下限",
            "card",
            "pts",
            FLOOR_CEILING_MIN_GAMES,
            description="按所选联盟规则实际单场得分 P25",
            dynamic_scoring=True,
        ),
        AxisSpec(
            "fantasy_p90",
            "得分上限",
            "card",
            "pts",
            FLOOR_CEILING_MIN_GAMES,
            description="按所选联盟规则实际单场得分 P90",
            dynamic_scoring=True,
        ),
    ),
}


def normalize_atlas_position(
    pos: str | None,
    pos_group: str | None = None,
    *,
    ngs_position: str | None = None,
    depth_chart_position: str | None = None,
) -> str | None:
    """将 nflverse 细粒度位置映射至图鉴 8 大标准位置，优先依据 NGS/深度表纠正 3-4 EDGE。"""
    ngs = (ngs_position or "").strip().upper()
    depth = (depth_chart_position or "").strip().upper()

    if ngs in _NGS_EDGE_POSITIONS or depth in _DEPTH_EDGE_POSITIONS:
        return "DL"
    if ngs in _NGS_IDL_POSITIONS:
        return "DL"
    if ngs in _NGS_CB_POSITIONS or depth in _DEPTH_CB_POSITIONS:
        return "DB"
    if ngs in _NGS_S_POSITIONS or depth in _DEPTH_S_POSITIONS:
        return "DB"

    for candidate in (pos, depth_chart_position, ngs_position, pos_group):
        if candidate is None:
            continue
        key = str(candidate).strip().upper()
        if key in _RAW_TO_ATLAS_POS:
            return _RAW_TO_ATLAS_POS[key]
    return None


def resolve_atlas_raw_position(
    raw_pos: str | None,
    atlas_pos: str,
    *,
    ngs_position: str | None = None,
    depth_chart_position: str | None = None,
) -> str:
    """保留与标准位置一致的原始位置标签；被 NGS/深度表纠偏时更新为对应细分标签。"""
    cleaned = (raw_pos or "").strip().upper()
    if cleaned in _RAW_TO_ATLAS_POS and _RAW_TO_ATLAS_POS[cleaned] == atlas_pos:
        return cleaned

    ngs = (ngs_position or "").strip().upper()
    depth = (depth_chart_position or "").strip().upper()
    if atlas_pos == "DL":
        if ngs in _NGS_EDGE_POSITIONS or depth in _DEPTH_EDGE_POSITIONS:
            return "EDGE"
        if ngs in _NGS_IDL_POSITIONS:
            return "DT"
        return "DL"
    if atlas_pos == "DB":
        if ngs in _NGS_CB_POSITIONS or depth in _DEPTH_CB_POSITIONS:
            return "CB"
        if ngs in _NGS_S_POSITIONS or depth in _DEPTH_S_POSITIONS:
            return "S"
        return "DB"
    return atlas_pos


def _num_val(val: Any) -> float:
    if val is None:
        return 0.0
    try:
        num = float(val)
    except (TypeError, ValueError):
        return 0.0
    return num if num == num else 0.0


def _compact_num(val: float) -> int | float:
    if abs(val - round(val)) < 1e-9:
        return int(round(val))
    return round(val, 4)


def extract_weekly_atomic_counts(row: Mapping[str, Any]) -> dict[str, int | float]:
    """将 stats_player_week 单周行映射为 `src/scoring/calculator.py` 兼容的零冗余原子计数。"""
    fg_0_39 = (
        _num_val(row.get("fg_made_0_19"))
        + _num_val(row.get("fg_made_20_29"))
        + _num_val(row.get("fg_made_30_39"))
    )
    fg_missed = _num_val(row.get("fg_missed")) + _num_val(row.get("fg_blocked"))
    pat_missed = _num_val(row.get("pat_missed")) + _num_val(row.get("pat_blocked"))
    blocked_kick = (
        _num_val(row.get("def_punt_blocks"))
        + _num_val(row.get("def_pat_blocks"))
        + _num_val(row.get("def_fg_blocks"))
    )

    raw_counts: dict[str, float] = {
        "pass_yards": _num_val(row.get("passing_yards")),
        "pass_td": _num_val(row.get("passing_tds")),
        "pass_2pt": _num_val(row.get("passing_2pt_conversions")),
        "pass_int": _num_val(row.get("passing_interceptions")),
        "sacked": _num_val(row.get("sacks_suffered")),
        "rush_yards": _num_val(row.get("rushing_yards")),
        "rush_td": _num_val(row.get("rushing_tds")),
        "rush_2pt": _num_val(row.get("rushing_2pt_conversions")),
        "receptions": _num_val(row.get("receptions")),
        "rec_yards": _num_val(row.get("receiving_yards")),
        "rec_td": _num_val(row.get("receiving_tds")),
        "rec_2pt": _num_val(row.get("receiving_2pt_conversions")),
        "fumble": _num_val(row.get("fumbles_total")),
        "fumble_lost": _num_val(row.get("fumbles_lost_total")),
        "fumble_rec_td": _num_val(row.get("fumble_recovery_tds")),
        "kr_yards": _num_val(row.get("kickoff_return_yards")),
        "pr_yards": _num_val(row.get("punt_return_yards")),
        "pat_made": _num_val(row.get("pat_made")),
        "pat_missed": pat_missed,
        "fg_missed": fg_missed,
        "fg_0_39": fg_0_39,
        "fg_40_49": _num_val(row.get("fg_made_40_49")),
        "fg_50_59": _num_val(row.get("fg_made_50_59")),
        "fg_60_plus": _num_val(row.get("fg_made_60_")),
        "solo_tackles": _num_val(row.get("def_tackles_solo")),
        # 注意：stats_player_week 中 def_tackle_assists 为 NFL 官方助攻擒抱，而非 def_tackles_with_assist
        "assisted_tackles": _num_val(row.get("def_tackle_assists")),
        "sacks": _num_val(row.get("def_sacks")),
        "passes_defended": _num_val(row.get("def_pass_defended")),
        "def_int": _num_val(row.get("def_interceptions")),
        "forced_fumble": _num_val(row.get("def_fumbles_forced")),
        "fumble_rec": _num_val(row.get("fumble_recovery_opp")),
        "safety": _num_val(row.get("def_safeties")),
        "blocked_kick": blocked_kick,
        "int_ret_td": _num_val(row.get("def_tds")),
        "def_2pt_ret": _num_val(row.get("def_2pt_made")),
    }
    return {k: _compact_num(v) for k, v in raw_counts.items() if abs(v) > 1e-12}


def is_player_qualified(
    atlas_pos: str,
    *,
    games: int,
    totals: Mapping[str, float],
    def_snaps: int | None = None,
    has_snap_table: bool = False,
) -> bool:
    """判定球员是否达到同位置图鉴展示与评级基准门槛。"""
    rule = QUALIFICATION_RULES.get(atlas_pos)
    if not rule or games < rule["minGames"]:
        return False
    if atlas_pos == "QB":
        return totals.get("attempts", 0.0) >= rule["minAttempts"]
    if atlas_pos == "RB":
        return (totals.get("carries", 0.0) + totals.get("receptions", 0.0)) >= rule["minTouches"]
    if atlas_pos in ("WR", "TE"):
        return totals.get("targets", 0.0) >= rule["minTargets"]
    if atlas_pos == "K":
        return totals.get("fg_att", 0.0) >= rule["minFgAtt"]
    if atlas_pos in ("DL", "LB", "DB"):
        def_events = (
            totals.get("solo_tackles", 0.0)
            + totals.get("assisted_tackles", 0.0)
            + totals.get("tfl", 0.0)
            + totals.get("sacks", 0.0)
            + totals.get("qb_hits", 0.0)
            + totals.get("passes_defended", 0.0)
            + totals.get("def_int", 0.0)
            + totals.get("forced_fumble", 0.0)
            + totals.get("fumble_rec", 0.0)
        )
        if has_snap_table and def_snaps is not None and def_snaps > 0:
            return def_snaps >= rule["minDefSnaps"]
        return def_events >= rule["fallbackEvents"]
    return False
