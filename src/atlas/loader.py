"""图鉴常规赛周数据读取、评分轴输入构建与联盟计分汇总（从 builder.py 拆分）。"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from src.atlas.positions import (
    extract_weekly_atomic_counts,
    normalize_atlas_position,
    resolve_atlas_raw_position,
)
from src.scoring.calculator import compute_floor_ceiling, score_player_counts


def _safe_div(num: float, den: float) -> float | None:
    if den <= 0:
        return None
    return round(num / den, 4)


def _mean_non_null(vals: list[Any]) -> float | None:
    nums = [float(v) for v in vals if v is not None and v == v]
    if not nums:
        return None
    return round(sum(nums) / len(nums), 4)


def _load_reg_player_weeks(
    stats_path: Path,
    season: int,
    players_meta: Mapping[str, Mapping[str, Any]] | None = None,
) -> tuple[dict[str, dict[str, Any]], set[int]]:
    """按球员汇总 stats_player_week_YYYY 常规赛周记录、赛季计数及 wopr 均值。"""
    wanted = [
        "player_id",
        "player_display_name",
        "position",
        "position_group",
        "headshot_url",
        "season",
        "week",
        "season_type",
        "team",
        "opponent_team",
        "attempts",
        "passing_yards",
        "passing_tds",
        "passing_interceptions",
        "sacks_suffered",
        "carries",
        "rushing_yards",
        "rushing_tds",
        "receptions",
        "targets",
        "receiving_yards",
        "receiving_tds",
        "fumbles_total",
        "fumbles_lost_total",
        "fumble_recovery_tds",
        "fumble_recovery_opp",
        "passing_2pt_conversions",
        "rushing_2pt_conversions",
        "receiving_2pt_conversions",
        "kickoff_return_yards",
        "punt_return_yards",
        "target_share",
        "wopr",
        "def_tackles_solo",
        "def_tackle_assists",
        "def_tackles_for_loss",
        "def_sacks",
        "def_qb_hits",
        "def_interceptions",
        "def_pass_defended",
        "def_fumbles_forced",
        "def_safeties",
        "def_tds",
        "def_2pt_made",
        "def_punt_blocks",
        "def_pat_blocks",
        "def_fg_blocks",
        "fg_made",
        "fg_att",
        "fg_missed",
        "fg_blocked",
        "fg_made_0_19",
        "fg_made_20_29",
        "fg_made_30_39",
        "fg_made_40_49",
        "fg_made_50_59",
        "fg_made_60_",
        "pat_made",
        "pat_att",
        "pat_missed",
        "pat_blocked",
    ]
    avail = set(pq.ParquetFile(stats_path).schema_arrow.names)
    cols = [c for c in wanted if c in avail]
    tbl = pq.read_table(stats_path, columns=cols)
    data = {c: tbl[c].to_pylist() for c in cols}
    n_rows = tbl.num_rows

    players: dict[str, dict[str, Any]] = {}
    weeks_seen: set[int] = set()

    for idx in range(n_rows):
        if data.get("season") and int(data["season"][idx] or 0) != season:
            continue
        stype = str(data["season_type"][idx] or "") if "season_type" in data else "REG"
        if stype.strip().upper() != "REG":
            continue

        row = {c: data[c][idx] for c in cols}
        pid = str(row.get("player_id") or "").strip()
        if not pid:
            continue
        meta = (players_meta or {}).get(pid) or {}
        raw_ngs = meta.get("ngsPosition")
        raw_depth = meta.get("depthChartPosition")
        ngs_pos = str(raw_ngs).strip() if raw_ngs is not None and str(raw_ngs).strip() else None
        depth_pos = (
            str(raw_depth).strip() if raw_depth is not None and str(raw_depth).strip() else None
        )
        atlas_pos = normalize_atlas_position(
            row.get("position"),
            row.get("position_group"),
            ngs_position=ngs_pos,
            depth_chart_position=depth_pos,
        )
        if not atlas_pos:
            continue
        raw_pos = resolve_atlas_raw_position(
            row.get("position"),
            atlas_pos,
            ngs_position=ngs_pos,
            depth_chart_position=depth_pos,
        )

        week_num = int(row.get("week") or 0)
        if week_num <= 0:
            continue
        weeks_seen.add(week_num)

        p = players.setdefault(
            pid,
            {
                "playerId": pid,
                "name": str(row.get("player_display_name") or pid),
                "rawPosition": raw_pos,
                "atlasPosition": atlas_pos,
                "team": str(row.get("team") or ""),
                "headshot": str(row.get("headshot_url") or ""),
                "weekly": [],
                "totals": {
                    "attempts": 0.0,
                    "pass_yards": 0.0,
                    "pass_td": 0.0,
                    "pass_int": 0.0,
                    "sacked": 0.0,
                    "carries": 0.0,
                    "rush_yards": 0.0,
                    "rush_td": 0.0,
                    "receptions": 0.0,
                    "targets": 0.0,
                    "rec_yards": 0.0,
                    "rec_td": 0.0,
                    "fumble_lost": 0.0,
                    "solo_tackles": 0.0,
                    "assisted_tackles": 0.0,
                    "tfl": 0.0,
                    "sacks": 0.0,
                    "qb_hits": 0.0,
                    "passes_defended": 0.0,
                    "def_int": 0.0,
                    "forced_fumble": 0.0,
                    "fumble_rec": 0.0,
                    "fg_made": 0.0,
                    "fg_att": 0.0,
                    "pat_made": 0.0,
                    "pat_att": 0.0,
                },
                "_target_shares": [],
                "_woprs": [],
            },
        )
        if row.get("team"):
            p["team"] = str(row["team"])
        if row.get("headshot_url"):
            p["headshot"] = str(row["headshot_url"])

        counts = extract_weekly_atomic_counts(row)
        p["weekly"].append(
            {
                "week": week_num,
                "team": str(row.get("team") or ""),
                "opp": str(row.get("opponent_team") or ""),
                "counts": counts,
            }
        )
        t = p["totals"]
        t["attempts"] += float(row.get("attempts") or 0.0)
        t["pass_yards"] += float(row.get("passing_yards") or 0.0)
        t["pass_td"] += float(row.get("passing_tds") or 0.0)
        t["pass_int"] += float(row.get("passing_interceptions") or 0.0)
        t["sacked"] += float(row.get("sacks_suffered") or 0.0)
        t["carries"] += float(row.get("carries") or 0.0)
        t["rush_yards"] += float(row.get("rushing_yards") or 0.0)
        t["rush_td"] += float(row.get("rushing_tds") or 0.0)
        t["receptions"] += float(row.get("receptions") or 0.0)
        t["targets"] += float(row.get("targets") or 0.0)
        t["rec_yards"] += float(row.get("receiving_yards") or 0.0)
        t["rec_td"] += float(row.get("receiving_tds") or 0.0)
        t["fumble_lost"] += float(row.get("fumbles_lost_total") or 0.0)
        t["solo_tackles"] += float(row.get("def_tackles_solo") or 0.0)
        t["assisted_tackles"] += float(row.get("def_tackle_assists") or 0.0)
        t["tfl"] += float(row.get("def_tackles_for_loss") or 0.0)
        t["sacks"] += float(row.get("def_sacks") or 0.0)
        t["qb_hits"] += float(row.get("def_qb_hits") or 0.0)
        t["passes_defended"] += float(row.get("def_pass_defended") or 0.0)
        t["def_int"] += float(row.get("def_interceptions") or 0.0)
        t["forced_fumble"] += float(row.get("def_fumbles_forced") or 0.0)
        t["fumble_rec"] += float(row.get("fumble_recovery_opp") or 0.0)
        t["fg_made"] += float(row.get("fg_made") or 0.0)
        t["fg_att"] += float(row.get("fg_att") or 0.0)
        t["pat_made"] += float(row.get("pat_made") or 0.0)
        t["pat_att"] += float(row.get("pat_att") or 0.0)
        p["_target_shares"].append(row.get("target_share"))
        p["_woprs"].append(row.get("wopr"))

    for p in players.values():
        p["weekly"].sort(key=lambda w: w["week"])
        p["games"] = len(p["weekly"])
        p["targetShare"] = _mean_non_null(p.pop("_target_shares"))
        p["wopr"] = _mean_non_null(p.pop("_woprs"))

    return players, weeks_seen


def _build_axis_inputs(
    pos: str,
    p: Mapping[str, Any],
    *,
    panel: Mapping[str, Any],
    snaps: Mapping[str, Any],
    default_score: Mapping[str, Any],
    team_rb_touches: Mapping[str, float],
) -> dict[str, tuple[float | None, int]]:
    g = int(p["games"])
    t = p["totals"]
    tv = lambda key: float(t.get(key, 0.0))  # noqa: E731
    p25 = default_score.get("p25")
    p90 = default_score.get("p90")
    fc_sample = int(default_score.get("games") or g)

    if pos == "QB":
        dbs = int(panel.get("dropbacks") or (tv("attempts") + tv("sacked")))
        to_cnt = tv("pass_int") + tv("fumble_lost")
        return {
            "pass_att_pg": (_safe_div(tv("attempts"), g), g),
            "pass_yds_pg": (_safe_div(tv("pass_yards"), g), g),
            "pass_td_pg": (_safe_div(tv("pass_td"), g), g),
            "rush_yds_pg": (_safe_div(tv("rush_yards"), g), g),
            "rush_td_pg": (_safe_div(tv("rush_td"), g), g),
            "turnover_rate": (_safe_div(to_cnt, dbs), dbs),
            "fantasy_p25": (p25, fc_sample),
            "fantasy_p90": (p90, fc_sample),
            "epa_per_db": (panel.get("epaPerDb"), dbs),
            "cpoe": (panel.get("cpoe"), int(panel.get("passAttemptsPbp") or 0)),
            "deep_rate": (panel.get("deepRate"), int(panel.get("passAttemptsPbp") or 0)),
            "pa_epa": (panel.get("paEpa"), int(panel.get("paCount") or 0)),
            "blitz_epa": (panel.get("blitzEpa"), int(panel.get("blitzCount") or 0)),
            "oop_epa": (panel.get("oopEpa"), int(panel.get("oopCount") or 0)),
            "sack_rate": (panel.get("sackRate"), dbs),
            "scramble_rate": (panel.get("scrambleRate"), dbs),
        }

    if pos == "RB":
        car = int(panel.get("carriesPbp") or tv("carries"))
        touches = tv("carries") + tv("receptions")
        tm_rb = team_rb_touches.get(str(p["team"]), 0.0)
        tar = int(tv("targets"))
        return {
            "carries_pg": (_safe_div(tv("carries"), g), g),
            "backfield_share": (_safe_div(touches, tm_rb), int(touches)),
            "rush_yds_pg": (_safe_div(tv("rush_yards"), g), g),
            "rec_contrib_pg": (_safe_div(tv("receptions") + tv("rec_yards") / 10.0, g), g),
            "explosive_runs_pg": (_safe_div(float(panel.get("explosive10Plus") or 0), g), g),
            "gl_carries_pg": (_safe_div(float(panel.get("glCarries") or 0), g), g),
            "fantasy_p25": (p25, fc_sample),
            "fantasy_p90": (p90, fc_sample),
            "ypc": (panel.get("ypc"), car),
            "epa_per_rush": (panel.get("epaPerRush"), car),
            "success_rate": (panel.get("successRate"), car),
            "stuffed_rate": (panel.get("stuffedRate"), car),
            "big_run_rate": (panel.get("bigRunRate"), car),
            "yds_per_target": (_safe_div(tv("rec_yards"), tar), tar),
            "heavy_box_ypc": (panel.get("heavyBoxYpc"), int(panel.get("heavyBoxCarries") or 0)),
            "light_box_ypc": (panel.get("lightBoxYpc"), int(panel.get("lightBoxCarries") or 0)),
        }

    if pos in ("WR", "TE"):
        tar = int(tv("targets"))
        rec = int(tv("receptions"))
        base_map = {
            "targets_pg": (_safe_div(tar, g), g),
            "target_share": (p.get("targetShare"), tar),
            "rec_pg": (_safe_div(rec, g), g),
            "rec_yds_pg": (_safe_div(tv("rec_yards"), g), g),
            "fantasy_p25": (p25, fc_sample),
            "fantasy_p90": (p90, fc_sample),
            "adot": (panel.get("adot"), int(panel.get("targetsPbp") or tar)),
            "yds_per_target": (_safe_div(tv("rec_yards"), tar), tar),
            "drop_rate": (panel.get("dropRate"), int(panel.get("catchableTargets") or 0)),
            "yac_oe": (panel.get("yacOe"), int(panel.get("yacOeCount") or 0)),
            "contested_rate": (panel.get("contestedRate"), int(panel.get("contestedTargets") or 0)),
            "epa_per_target": (panel.get("epaPerTarget"), int(panel.get("targetsPbp") or tar)),
            "wopr": (p.get("wopr"), tar),
        }
        if pos == "WR":
            base_map["big_rec_pg"] = (_safe_div(float(panel.get("bigRec20Plus") or 0), g), g)
            base_map["rz_targets_pg"] = (_safe_div(float(panel.get("rzTargets") or 0), g), g)
            base_map["ypr"] = (_safe_div(tv("rec_yards"), rec), rec)
        else:
            base_map["rz_targets_pg"] = (_safe_div(float(panel.get("rzTargets") or 0), g), g)
            base_map["ez_targets_pg"] = (_safe_div(float(panel.get("ezTargets") or 0), g), g)
            base_map["rz_conv_rate"] = (panel.get("rzConvRate"), int(panel.get("rzTargets") or 0))
        return base_map

    if pos in ("DL", "LB", "DB"):
        dsnaps = int(snaps.get("defSnaps") or 0)
        tot_tkl = tv("solo_tackles") + tv("assisted_tackles")
        fumble_ev = tv("forced_fumble") + tv("fumble_rec")
        turnovers = tv("def_int") + fumble_ev
        per_100 = lambda cnt: (_safe_div(cnt * 100.0, dsnaps), dsnaps)  # noqa: E731
        common_def = {
            "def_snaps_pg": (_safe_div(dsnaps, g), g),
            "solo_pg": (_safe_div(tv("solo_tackles"), g), g),
            "assist_pg": (_safe_div(tv("assisted_tackles"), g), g),
            "fantasy_p25": (p25, fc_sample),
            "fantasy_p90": (p90, fc_sample),
            "def_snap_pct": (snaps.get("defSnapPct"), g),
            "tackles_per_100": per_100(tot_tkl),
            "run_tackle_rate": (panel.get("runTackleRate"), dsnaps),
            "pass_tackle_rate": (panel.get("passTackleRate"), dsnaps),
            "tfl_per_100": per_100(tv("tfl")),
            "qb_hits_per_100": per_100(tv("qb_hits")),
            "turnover_per_100": per_100(turnovers),
        }
        if pos == "DL":
            common_def.update(
                {
                    "tfl_pg": (_safe_div(tv("tfl"), g), g),
                    "sacks_pg": (_safe_div(tv("sacks"), g), g),
                    "qb_hits_pg": (_safe_div(tv("qb_hits"), g), g),
                    "run_tfl_rate": (panel.get("runTflRate"), int(panel.get("tflTotal") or 0)),
                    "sacks_per_100": per_100(tv("sacks")),
                }
            )
        elif pos == "LB":
            common_def.update(
                {
                    "tfl_pg": (_safe_div(tv("tfl"), g), g),
                    "sacks_pg": (_safe_div(tv("sacks"), g), g),
                    "turnovers_pg": (_safe_div(turnovers, g), g),
                    "pd_per_100": per_100(tv("passes_defended")),
                }
            )
        else:
            common_def.update(
                {
                    "pd_pg": (_safe_div(tv("passes_defended"), g), g),
                    "int_pg": (_safe_div(tv("def_int"), g), g),
                    "fumble_events_pg": (_safe_div(fumble_ev, g), g),
                    "pd_per_100": per_100(tv("passes_defended")),
                    "int_per_100": per_100(tv("def_int")),
                }
            )
        return common_def

    # K
    fg50_att = int(panel.get("fg50Att") or 0)
    fg50_made = int(panel.get("fg50Made") or 0)
    return {
        "fg_pct": (_safe_div(tv("fg_made"), tv("fg_att")), int(tv("fg_att"))),
        "pat_pct": (_safe_div(tv("pat_made"), tv("pat_att")), int(tv("pat_att"))),
        "fg_50_pct": (_safe_div(fg50_made, fg50_att), fg50_att),
        "fg_att_pg": (_safe_div(tv("fg_att"), g), g),
        "fantasy_p25": (p25, fc_sample),
        "fantasy_p90": (p90, fc_sample),
    }


def _compute_scores_by_league(
    player: Mapping[str, Any],
    scoring_map: Mapping[str, Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    raw_pos = str(player.get("rawPosition") or player.get("atlasPosition") or "")
    out: dict[str, dict[str, Any]] = {}
    for slug, league_info in scoring_map.items():
        rules = league_info["rules"]
        pts_list = [
            score_player_counts(w["counts"], rules, position=raw_pos) for w in player["weekly"]
        ]
        dist = compute_floor_ceiling(pts_list)
        total = round(sum(pts_list), 2)
        n_games = len(pts_list)
        out[slug] = {
            "total": total,
            "ppg": round(total / n_games, 2) if n_games else 0.0,
            "games": n_games,
            "p25": dist["p25"],
            "p50": dist["p50"],
            "p90": dist["p90"],
        }
    return out
