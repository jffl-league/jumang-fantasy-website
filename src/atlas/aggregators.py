"""DuckDB 逐档/FTN/Snap/赛程聚合器（为图鉴 8 位置面板提供确定性底座）。"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq


def _sql_path(path: Path) -> str:
    return path.resolve().as_posix().replace("'", "''")


def _r(val: Any, ndigits: int = 4) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    if f != f:
        return None
    return round(f, ndigits)


def _i(val: Any) -> int:
    if val is None:
        return 0
    try:
        return int(val)
    except (TypeError, ValueError):
        return 0


def load_players_meta(players_path: Path) -> dict[str, dict[str, Any]]:
    """读取 players.parquet 主档案与 ID 映射（gsis_id / espn_id / pfr_id / headshot）。"""
    wanted = [
        "gsis_id",
        "display_name",
        "position",
        "position_group",
        "ngs_position",
        "ngs_position_group",
        "depth_chart_position",
        "latest_team",
        "espn_id",
        "pfr_id",
        "headshot",
        "jersey_number",
        "years_of_experience",
        "draft_year",
        "draft_round",
        "draft_pick",
        "height",
        "weight",
        "college_name",
    ]
    avail = set(pq.ParquetFile(players_path).schema_arrow.names)
    cols = [c for c in wanted if c in avail]
    tbl = pq.read_table(players_path, columns=cols)
    rows = {c: tbl[c].to_pylist() for c in cols}
    gsis_list = rows.get("gsis_id") or []
    out: dict[str, dict[str, Any]] = {}
    for idx, raw_id in enumerate(gsis_list):
        if raw_id is None:
            continue
        gid = str(raw_id).strip()
        if not gid:
            continue
        entry: dict[str, Any] = {"gsisId": gid}
        for field, out_key in (
            ("display_name", "name"),
            ("position", "rawPosition"),
            ("ngs_position", "ngsPosition"),
            ("ngs_position_group", "ngsPositionGroup"),
            ("depth_chart_position", "depthChartPosition"),
            ("latest_team", "latestTeam"),
            ("espn_id", "espnId"),
            ("pfr_id", "pfrId"),
            ("headshot", "headshot"),
            ("jersey_number", "jersey"),
            ("years_of_experience", "experience"),
            ("draft_year", "draftYear"),
            ("draft_round", "draftRound"),
            ("draft_pick", "draftPick"),
            ("height", "height"),
            ("weight", "weight"),
            ("college_name", "college"),
        ):
            if field in rows:
                val = rows[field][idx]
                if val is not None and str(val).strip() != "":
                    entry[out_key] = val
        out[gid] = entry
    return out


def load_snap_totals(
    con: Any,
    snap_path: Path | None,
    players_meta: Mapping[str, Mapping[str, Any]],
    season: int,
) -> dict[str, dict[str, Any]]:
    """从 snap_counts 聚合并按 pfr_id (+ 姓名/球队兜底) 映射攻防出勤档数。"""
    if snap_path is None or not snap_path.is_file():
        return {}

    pfr_to_gsis: dict[str, str] = {}
    name_team_to_gsis: dict[tuple[str, str], str] = {}
    for gid, info in players_meta.items():
        pfr = str(info.get("pfrId") or "").strip()
        if pfr:
            pfr_to_gsis[pfr] = gid
        nm = str(info.get("name") or "").strip().lower()
        tm = str(info.get("latestTeam") or "").strip().upper()
        if nm and tm:
            name_team_to_gsis[(nm, tm)] = gid

    sql = f"""
        SELECT
            pfr_player_id,
            ANY_VALUE(player) AS player_name,
            ANY_VALUE(team) AS team,
            COUNT(DISTINCT week) AS snap_games,
            COALESCE(SUM(offense_snaps), 0) AS off_snaps,
            COALESCE(SUM(defense_snaps), 0) AS def_snaps,
            COALESCE(SUM(st_snaps), 0) AS st_snaps,
            AVG(CASE WHEN COALESCE(offense_snaps, 0) > 0 THEN offense_pct END) AS avg_off_pct,
            AVG(CASE WHEN COALESCE(defense_snaps, 0) > 0 THEN defense_pct END) AS avg_def_pct
        FROM read_parquet('{_sql_path(snap_path)}')
        WHERE season = {int(season)} AND UPPER(COALESCE(game_type, '')) = 'REG'
        GROUP BY pfr_player_id
    """
    out: dict[str, dict[str, Any]] = {}
    for pfr_id, pname, team, sgames, osnaps, dsnaps, stsnaps, opct, dpct in con.sql(sql).fetchall():
        pfr_key = str(pfr_id or "").strip()
        gid = pfr_to_gsis.get(pfr_key)
        if not gid and pname and team:
            gid = name_team_to_gsis.get((str(pname).strip().lower(), str(team).strip().upper()))
        if not gid:
            continue
        cur = out.get(gid)
        if cur is None:
            out[gid] = {
                "snapGames": _i(sgames),
                "offSnaps": _i(osnaps),
                "defSnaps": _i(dsnaps),
                "stSnaps": _i(stsnaps),
                "offSnapPct": _r(opct),
                "defSnapPct": _r(dpct),
            }
        else:
            cur["snapGames"] = max(cur["snapGames"], _i(sgames))
            cur["offSnaps"] += _i(osnaps)
            cur["defSnaps"] += _i(dsnaps)
            cur["stSnaps"] += _i(stsnaps)
    return out


def _ftn_cte(ftn_path: Path | None, season: int) -> str:
    if ftn_path is not None and ftn_path.is_file():
        return f"""
        ftn AS (
            SELECT
                nflverse_game_id,
                nflverse_play_id,
                CAST(COALESCE(is_play_action, FALSE) AS BOOLEAN) AS is_play_action,
                CAST(COALESCE(is_screen_pass, FALSE) AS BOOLEAN) AS is_screen_pass,
                CAST(COALESCE(is_rpo, FALSE) AS BOOLEAN) AS is_rpo,
                CAST(COALESCE(is_qb_out_of_pocket, FALSE) AS BOOLEAN) AS is_qb_out_of_pocket,
                CAST(COALESCE(is_contested_ball, FALSE) AS BOOLEAN) AS is_contested_ball,
                CAST(COALESCE(is_drop, FALSE) AS BOOLEAN) AS is_drop,
                CAST(COALESCE(is_catchable_ball, FALSE) AS BOOLEAN) AS is_catchable_ball,
                COALESCE(n_defense_box, 0) AS n_defense_box,
                COALESCE(n_pass_rushers, 0) AS n_pass_rushers,
                COALESCE(n_blitzers, 0) AS n_blitzers
            FROM read_parquet('{_sql_path(ftn_path)}')
            WHERE season = {int(season)}
        )
        """
    return """
        ftn AS (
            SELECT
                '' AS nflverse_game_id,
                -1 AS nflverse_play_id,
                FALSE AS is_play_action,
                FALSE AS is_screen_pass,
                FALSE AS is_rpo,
                FALSE AS is_qb_out_of_pocket,
                FALSE AS is_contested_ball,
                FALSE AS is_drop,
                FALSE AS is_catchable_ball,
                0 AS n_defense_box,
                0 AS n_pass_rushers,
                0 AS n_blitzers
            WHERE FALSE
        )
    """


def _base_reg_pbp_cte(pbp_path: Path, season: int) -> str:
    return f"""
        pbp_reg AS (
            SELECT *
            FROM read_parquet('{_sql_path(pbp_path)}')
            WHERE season = {int(season)}
              AND UPPER(COALESCE(season_type, '')) = 'REG'
              AND COALESCE(play_type, '') != 'no_play'
              AND COALESCE(two_point_attempt, 0) != 1
        )
    """


def aggregate_qb_panels(
    con: Any, pbp_path: Path, ftn_path: Path | None, season: int
) -> dict[str, dict[str, Any]]:
    """聚合四分卫回撤、15 区域传球网格、FTN 口袋/假跑/抗突袭与头号连线接球手。"""
    sql = f"""
    WITH {_base_reg_pbp_cte(pbp_path, season)},
    {_ftn_cte(ftn_path, season)},
    qb_plays AS (
        SELECT
            COALESCE(b.passer_player_id, b.rusher_player_id) AS qid,
            b.passer_player_id IS NOT NULL AND COALESCE(b.pass_attempt, 0) = 1 AS is_pass_att,
            COALESCE(b.complete_pass, 0) = 1 AS is_comp,
            COALESCE(b.sack, 0) = 1 AS is_sack,
            COALESCE(b.qb_scramble, 0) = 1 AS is_scramble,
            COALESCE(b.interception, 0) = 1 AS is_int,
            b.air_yards,
            b.passing_yards,
            b.yards_after_catch,
            b.pass_location,
            b.epa,
            b.cpoe,
            b.yardline_100,
            b.rushing_yards,
            b.rush_touchdown,
            b.pass_touchdown,
            f.is_play_action,
            f.is_screen_pass,
            f.is_rpo,
            f.is_qb_out_of_pocket,
            f.n_blitzers,
            f.n_pass_rushers
        FROM pbp_reg b
        LEFT JOIN ftn f
          ON b.game_id = f.nflverse_game_id AND b.play_id = f.nflverse_play_id
        WHERE (
            (b.passer_player_id IS NOT NULL AND (COALESCE(b.qb_dropback, 0) = 1 OR COALESCE(b.pass_attempt, 0) = 1 OR COALESCE(b.sack, 0) = 1))
            OR (b.rusher_player_id IS NOT NULL AND COALESCE(b.qb_scramble, 0) = 1)
        )
    )
    SELECT
        qid,
        COUNT(*) AS dropbacks,
        SUM(CASE WHEN is_pass_att AND NOT is_sack THEN 1 ELSE 0 END) AS pass_att,
        SUM(CASE WHEN is_sack THEN 1 ELSE 0 END) AS sacks,
        SUM(CASE WHEN is_scramble THEN 1 ELSE 0 END) AS scrambles,
        AVG(epa) AS epa_per_db,
        AVG(CASE WHEN is_pass_att AND NOT is_sack THEN cpoe END) AS cpoe,
        AVG(CASE WHEN is_pass_att AND NOT is_sack AND air_yards IS NOT NULL THEN CASE WHEN air_yards >= 20 THEN 1.0 ELSE 0.0 END END) AS deep_rate,
        SUM(CASE WHEN is_play_action THEN 1 ELSE 0 END) AS pa_cnt,
        AVG(CASE WHEN is_play_action THEN epa END) AS pa_epa,
        SUM(CASE WHEN (n_blitzers >= 5 OR n_pass_rushers >= 5) THEN 1 ELSE 0 END) AS blitz_cnt,
        AVG(CASE WHEN (n_blitzers >= 5 OR n_pass_rushers >= 5) THEN epa END) AS blitz_epa,
        SUM(CASE WHEN is_qb_out_of_pocket THEN 1 ELSE 0 END) AS oop_cnt,
        AVG(CASE WHEN is_qb_out_of_pocket THEN epa END) AS oop_epa,
        SUM(CASE WHEN is_screen_pass THEN 1 ELSE 0 END) AS screen_cnt,
        SUM(CASE WHEN is_rpo THEN 1 ELSE 0 END) AS rpo_cnt,
        SUM(CASE WHEN is_scramble THEN COALESCE(rushing_yards, 0) ELSE 0 END) AS scramble_yds
    FROM qb_plays
    WHERE qid IS NOT NULL
    GROUP BY qid
    """
    out: dict[str, dict[str, Any]] = {}
    for row in con.sql(sql).fetchall():
        (
            qid,
            dbs,
            patt,
            sacks,
            scrambles,
            epa_db,
            cpoe,
            deep_r,
            pa_cnt,
            pa_epa,
            blitz_cnt,
            blitz_epa,
            oop_cnt,
            oop_epa,
            screen_cnt,
            rpo_cnt,
            scr_yds,
        ) = row
        db_n = max(1, _i(dbs))
        out[str(qid)] = {
            "dropbacks": _i(dbs),
            "passAttemptsPbp": _i(patt),
            "sacksPbp": _i(sacks),
            "scrambles": _i(scrambles),
            "scrambleYards": _i(scr_yds),
            "sackRate": _r(_i(sacks) / db_n),
            "scrambleRate": _r(_i(scrambles) / db_n),
            "epaPerDb": _r(epa_db),
            "cpoe": _r(cpoe),
            "deepRate": _r(deep_r),
            "paCount": _i(pa_cnt),
            "paEpa": _r(pa_epa),
            "blitzCount": _i(blitz_cnt),
            "blitzEpa": _r(blitz_epa),
            "oopCount": _i(oop_cnt),
            "oopEpa": _r(oop_epa),
            "screenCount": _i(screen_cnt),
            "rpoCount": _i(rpo_cnt),
            "zones": [],
            "topReceivers": [],
        }

    zone_sql = f"""
    WITH {_base_reg_pbp_cte(pbp_path, season)}
    SELECT
        passer_player_id AS qid,
        LOWER(pass_location) AS dir,
        CASE
            WHEN air_yards < 0 THEN 'behind'
            WHEN air_yards < 10 THEN '0_9'
            WHEN air_yards < 20 THEN '10_19'
            WHEN air_yards < 30 THEN '20_29'
            ELSE '30_plus'
        END AS depth_bin,
        COUNT(*) AS att,
        SUM(CASE WHEN complete_pass = 1 THEN 1 ELSE 0 END) AS comp,
        SUM(COALESCE(passing_yards, 0)) AS yds,
        SUM(CASE WHEN pass_touchdown = 1 THEN 1 ELSE 0 END) AS td,
        SUM(CASE WHEN interception = 1 THEN 1 ELSE 0 END) AS ints,
        AVG(epa) AS epa,
        AVG(cpoe) AS cpoe
    FROM pbp_reg
    WHERE passer_player_id IS NOT NULL
      AND COALESCE(pass_attempt, 0) = 1
      AND COALESCE(sack, 0) != 1
      AND air_yards IS NOT NULL
      AND LOWER(COALESCE(pass_location, '')) IN ('left', 'middle', 'right')
    GROUP BY 1, 2, 3
    """
    for qid, loc, dbin, att, comp, yds, td, ints, epa, cpoe in con.sql(zone_sql).fetchall():
        entry = out.get(str(qid))
        if entry is None:
            continue
        entry["zones"].append(
            {
                "dir": loc,
                "depth": dbin,
                "att": _i(att),
                "comp": _i(comp),
                "yds": _i(yds),
                "td": _i(td),
                "int": _i(ints),
                "epa": _r(epa),
                "cpoe": _r(cpoe),
            }
        )

    rec_sql = f"""
    WITH {_base_reg_pbp_cte(pbp_path, season)}
    SELECT
        passer_player_id AS qid,
        receiver_player_id AS rid,
        ANY_VALUE(receiver_player_name) AS rname,
        COUNT(*) AS targets,
        SUM(CASE WHEN complete_pass = 1 THEN 1 ELSE 0 END) AS rec,
        SUM(COALESCE(receiving_yards, 0)) AS yds,
        SUM(CASE WHEN pass_touchdown = 1 THEN 1 ELSE 0 END) AS td
    FROM pbp_reg
    WHERE passer_player_id IS NOT NULL
      AND receiver_player_id IS NOT NULL
      AND COALESCE(pass_attempt, 0) = 1
      AND COALESCE(sack, 0) != 1
    GROUP BY 1, 2
    ORDER BY 1, 4 DESC
    """
    for qid, rid, rname, tar, rec, yds, td in con.sql(rec_sql).fetchall():
        entry = out.get(str(qid))
        if entry is not None and len(entry["topReceivers"]) < 6:
            entry["topReceivers"].append(
                {
                    "playerId": str(rid),
                    "name": str(rname or rid),
                    "targets": _i(tar),
                    "rec": _i(rec),
                    "yds": _i(yds),
                    "td": _i(td),
                }
            )
    return out


def aggregate_rb_panels(
    con: Any,
    pbp_path: Path,
    stats_path: Path,
    ftn_path: Path | None,
    season: int,
) -> tuple[dict[str, dict[str, Any]], dict[str, float]]:
    """聚合跑卫 7 方向冲球网格、FTN 防守箱体人数拆解、门线/爆发冲球及球队后场占比分母。"""
    team_sql = f"""
    SELECT
        team,
        SUM(COALESCE(carries, 0) + COALESCE(receptions, 0)) AS rb_touches
    FROM read_parquet('{_sql_path(stats_path)}')
    WHERE season = {int(season)}
      AND UPPER(COALESCE(season_type, '')) = 'REG'
      AND UPPER(COALESCE(position, '')) = 'RB'
    GROUP BY team
    """
    team_rb_touches = {str(tm): float(cnt or 0) for tm, cnt in con.sql(team_sql).fetchall() if tm}

    sql = f"""
    WITH {_base_reg_pbp_cte(pbp_path, season)},
    {_ftn_cte(ftn_path, season)}
    SELECT
        b.rusher_player_id AS pid,
        COUNT(*) AS carries,
        SUM(COALESCE(b.rushing_yards, 0)) AS rush_yds,
        AVG(b.epa) AS epa_per_rush,
        AVG(CASE WHEN b.epa > 0 THEN 1.0 ELSE 0.0 END) AS success_rate,
        AVG(CASE WHEN COALESCE(b.rushing_yards, 0) <= 0 THEN 1.0 ELSE 0.0 END) AS stuffed_rate,
        AVG(CASE WHEN COALESCE(b.rushing_yards, 0) >= 15 THEN 1.0 ELSE 0.0 END) AS big_run_rate,
        SUM(CASE WHEN COALESCE(b.rushing_yards, 0) >= 10 THEN 1 ELSE 0 END) AS exp_10,
        SUM(CASE WHEN COALESCE(b.rushing_yards, 0) >= 15 THEN 1 ELSE 0 END) AS exp_15,
        SUM(CASE WHEN b.yardline_100 <= 20 THEN 1 ELSE 0 END) AS rz_carries,
        SUM(CASE WHEN b.yardline_100 <= 5 THEN 1 ELSE 0 END) AS gl_carries,
        SUM(CASE WHEN f.n_defense_box >= 8 THEN 1 ELSE 0 END) AS heavy_cnt,
        AVG(CASE WHEN f.n_defense_box >= 8 THEN COALESCE(b.rushing_yards, 0) END) AS heavy_ypc,
        SUM(CASE WHEN f.n_defense_box BETWEEN 1 AND 6 THEN 1 ELSE 0 END) AS light_cnt,
        AVG(CASE WHEN f.n_defense_box BETWEEN 1 AND 6 THEN COALESCE(b.rushing_yards, 0) END) AS light_ypc
    FROM pbp_reg b
    LEFT JOIN ftn f
      ON b.game_id = f.nflverse_game_id AND b.play_id = f.nflverse_play_id
    WHERE b.rusher_player_id IS NOT NULL AND COALESCE(b.rush_attempt, 0) = 1
    GROUP BY 1
    """
    out: dict[str, dict[str, Any]] = {}
    for row in con.sql(sql).fetchall():
        (
            pid,
            carries,
            ryds,
            epa_r,
            succ,
            stuff,
            big_r,
            exp10,
            exp15,
            rz_c,
            gl_c,
            h_cnt,
            h_ypc,
            l_cnt,
            l_ypc,
        ) = row
        c_n = max(1, _i(carries))
        out[str(pid)] = {
            "carriesPbp": _i(carries),
            "ypc": _r(_i(ryds) / c_n),
            "epaPerRush": _r(epa_r),
            "successRate": _r(succ),
            "stuffedRate": _r(stuff),
            "bigRunRate": _r(big_r),
            "explosive10Plus": _i(exp10),
            "explosive15Plus": _i(exp15),
            "rzCarries": _i(rz_c),
            "glCarries": _i(gl_c),
            "heavyBoxCarries": _i(h_cnt),
            "heavyBoxYpc": _r(h_ypc),
            "lightBoxCarries": _i(l_cnt),
            "lightBoxYpc": _r(l_ypc),
            "directions": [],
        }

    dir_sql = f"""
    WITH {_base_reg_pbp_cte(pbp_path, season)}
    SELECT
        rusher_player_id AS pid,
        CASE
            WHEN LOWER(COALESCE(run_location, '')) = 'middle' THEN 'middle'
            WHEN LOWER(COALESCE(run_location, '')) IN ('left', 'right')
             AND LOWER(COALESCE(run_gap, '')) IN ('end', 'tackle', 'guard')
            THEN LOWER(run_location) || '_' || LOWER(run_gap)
            ELSE LOWER(COALESCE(run_location, 'other'))
        END AS lane,
        COUNT(*) AS carries,
        SUM(COALESCE(rushing_yards, 0)) AS yds,
        SUM(CASE WHEN rush_touchdown = 1 THEN 1 ELSE 0 END) AS td,
        AVG(epa) AS epa,
        AVG(CASE WHEN epa > 0 THEN 1.0 ELSE 0.0 END) AS success_rate
    FROM pbp_reg
    WHERE rusher_player_id IS NOT NULL AND COALESCE(rush_attempt, 0) = 1
    GROUP BY 1, 2
    """
    for pid, lane, carries, yds, td, epa, succ in con.sql(dir_sql).fetchall():
        entry = out.get(str(pid))
        if entry is not None:
            entry["directions"].append(
                {
                    "lane": lane,
                    "carries": _i(carries),
                    "yds": _i(yds),
                    "td": _i(td),
                    "epa": _r(epa),
                    "successRate": _r(succ),
                }
            )
    return out, team_rb_touches


def aggregate_receiver_panels(
    con: Any, pbp_path: Path, ftn_path: Path | None, season: int
) -> dict[str, dict[str, Any]]:
    """聚合接球手（WR/TE）15 区域目标分布、YAC 超预期、红区/端区漏斗与 FTN 对抗/脱手标签。"""
    sql = f"""
    WITH {_base_reg_pbp_cte(pbp_path, season)},
    {_ftn_cte(ftn_path, season)}
    SELECT
        b.receiver_player_id AS pid,
        COUNT(*) AS targets,
        SUM(CASE WHEN b.complete_pass = 1 THEN 1 ELSE 0 END) AS rec,
        SUM(COALESCE(b.receiving_yards, 0)) AS yds,
        AVG(b.air_yards) AS adot,
        AVG(b.epa) AS epa_per_target,
        AVG(CASE WHEN b.complete_pass = 1 THEN COALESCE(b.yards_after_catch, 0) END) AS yac_per_rec,
        COUNT(CASE WHEN b.complete_pass = 1 AND b.yards_after_catch IS NOT NULL AND b.xyac_mean_yardage IS NOT NULL THEN 1 END) AS yac_oe_cnt,
        AVG(CASE WHEN b.complete_pass = 1 AND b.yards_after_catch IS NOT NULL AND b.xyac_mean_yardage IS NOT NULL THEN b.yards_after_catch - b.xyac_mean_yardage END) AS yac_oe,
        SUM(CASE WHEN COALESCE(b.receiving_yards, 0) >= 20 THEN 1 ELSE 0 END) AS big_20,
        SUM(CASE WHEN b.yardline_100 <= 20 THEN 1 ELSE 0 END) AS rz_targets,
        SUM(CASE WHEN b.yardline_100 <= 20 AND COALESCE(b.pass_touchdown, 0) = 1 THEN 1 ELSE 0 END) AS rz_tds,
        SUM(CASE WHEN b.air_yards IS NOT NULL AND b.yardline_100 IS NOT NULL AND b.air_yards >= b.yardline_100 THEN 1 ELSE 0 END) AS ez_targets,
        SUM(CASE WHEN f.is_catchable_ball THEN 1 ELSE 0 END) AS catchable_cnt,
        SUM(CASE WHEN f.is_catchable_ball AND f.is_drop THEN 1 ELSE 0 END) AS drop_cnt,
        SUM(CASE WHEN f.is_contested_ball THEN 1 ELSE 0 END) AS contested_cnt,
        SUM(CASE WHEN f.is_contested_ball AND b.complete_pass = 1 THEN 1 ELSE 0 END) AS contested_rec
    FROM pbp_reg b
    LEFT JOIN ftn f
      ON b.game_id = f.nflverse_game_id AND b.play_id = f.nflverse_play_id
    WHERE b.receiver_player_id IS NOT NULL AND COALESCE(b.pass_attempt, 0) = 1
    GROUP BY 1
    """
    out: dict[str, dict[str, Any]] = {}
    for row in con.sql(sql).fetchall():
        (
            pid,
            tar,
            rec,
            yds,
            adot,
            epa_t,
            yac_rec,
            yac_oe_cnt,
            yac_oe,
            big20,
            rz_tar,
            rz_td,
            ez_tar,
            catchable_n,
            drop_n,
            cont_n,
            cont_rec,
        ) = row
        t_n = _i(tar)
        c_n = _i(catchable_n)
        ct_n = _i(cont_n)
        out[str(pid)] = {
            "targetsPbp": t_n,
            "recPbp": _i(rec),
            "recYardsPbp": _i(yds),
            "adot": _r(adot),
            "epaPerTarget": _r(epa_t),
            "yacPerRec": _r(yac_rec),
            "yacOeCount": _i(yac_oe_cnt),
            "yacOe": _r(yac_oe),
            "bigRec20Plus": _i(big20),
            "rzTargets": _i(rz_tar),
            "rzTds": _i(rz_td),
            "rzConvRate": _r(_i(rz_td) / _i(rz_tar)) if _i(rz_tar) > 0 else None,
            "ezTargets": _i(ez_tar),
            "catchableTargets": c_n,
            "drops": _i(drop_n),
            "dropRate": _r(_i(drop_n) / c_n) if c_n > 0 else None,
            "contestedTargets": ct_n,
            "contestedCatches": _i(cont_rec),
            "contestedRate": _r(_i(cont_rec) / ct_n) if ct_n > 0 else None,
            "manZoneDegraded": True,
            "zones": [],
        }

    zone_sql = f"""
    WITH {_base_reg_pbp_cte(pbp_path, season)}
    SELECT
        receiver_player_id AS pid,
        LOWER(pass_location) AS dir,
        CASE
            WHEN air_yards < 0 THEN 'behind'
            WHEN air_yards < 10 THEN '0_9'
            WHEN air_yards < 20 THEN '10_19'
            WHEN air_yards < 30 THEN '20_29'
            ELSE '30_plus'
        END AS depth_bin,
        COUNT(*) AS tar,
        SUM(CASE WHEN complete_pass = 1 THEN 1 ELSE 0 END) AS rec,
        SUM(COALESCE(receiving_yards, 0)) AS yds,
        SUM(CASE WHEN pass_touchdown = 1 THEN 1 ELSE 0 END) AS td,
        AVG(epa) AS epa
    FROM pbp_reg
    WHERE receiver_player_id IS NOT NULL
      AND COALESCE(pass_attempt, 0) = 1
      AND air_yards IS NOT NULL
      AND LOWER(COALESCE(pass_location, '')) IN ('left', 'middle', 'right')
    GROUP BY 1, 2, 3
    """
    for pid, loc, dbin, tar, rec, yds, td, epa in con.sql(zone_sql).fetchall():
        entry = out.get(str(pid))
        if entry is not None:
            entry["zones"].append(
                {
                    "dir": loc,
                    "depth": dbin,
                    "tar": _i(tar),
                    "rec": _i(rec),
                    "yds": _i(yds),
                    "td": _i(td),
                    "epa": _r(epa),
                }
            )
    return out


def aggregate_idp_panels(con: Any, pbp_path: Path, season: int) -> dict[str, dict[str, Any]]:
    """聚合防守球员（DL/LB/DB）防跑 vs 防传事件、TFL 拆解及高光回合摘要。"""
    sql = f"""
    WITH {_base_reg_pbp_cte(pbp_path, season)},
    events AS (
        SELECT solo_tackle_1_player_id AS pid, play_type, down, complete_pass, 1 AS solo, 0 AS ast, 0 AS tfl, 0.0 AS sack, 0 AS hit, 0 AS pd, 0 AS ints, 0 AS ff, 0 AS fr FROM pbp_reg WHERE solo_tackle_1_player_id IS NOT NULL
        UNION ALL
        SELECT solo_tackle_2_player_id AS pid, play_type, down, complete_pass, 1, 0, 0, 0.0, 0, 0, 0, 0, 0 FROM pbp_reg WHERE solo_tackle_2_player_id IS NOT NULL
        UNION ALL
        SELECT assist_tackle_1_player_id AS pid, play_type, down, complete_pass, 0, 1, 0, 0.0, 0, 0, 0, 0, 0 FROM pbp_reg WHERE assist_tackle_1_player_id IS NOT NULL
        UNION ALL
        SELECT assist_tackle_2_player_id AS pid, play_type, down, complete_pass, 0, 1, 0, 0.0, 0, 0, 0, 0, 0 FROM pbp_reg WHERE assist_tackle_2_player_id IS NOT NULL
        UNION ALL
        SELECT tackle_for_loss_1_player_id AS pid, play_type, down, complete_pass, 0, 0, 1, 0.0, 0, 0, 0, 0, 0 FROM pbp_reg WHERE tackle_for_loss_1_player_id IS NOT NULL
        UNION ALL
        SELECT sack_player_id AS pid, play_type, down, complete_pass, 0, 0, 0, 1.0, 0, 0, 0, 0, 0 FROM pbp_reg WHERE sack_player_id IS NOT NULL
        UNION ALL
        SELECT half_sack_1_player_id AS pid, play_type, down, complete_pass, 0, 0, 0, 0.5, 0, 0, 0, 0, 0 FROM pbp_reg WHERE half_sack_1_player_id IS NOT NULL
        UNION ALL
        SELECT half_sack_2_player_id AS pid, play_type, down, complete_pass, 0, 0, 0, 0.5, 0, 0, 0, 0, 0 FROM pbp_reg WHERE half_sack_2_player_id IS NOT NULL
        UNION ALL
        SELECT qb_hit_1_player_id AS pid, play_type, down, complete_pass, 0, 0, 0, 0.0, 1, 0, 0, 0, 0 FROM pbp_reg WHERE qb_hit_1_player_id IS NOT NULL
        UNION ALL
        SELECT qb_hit_2_player_id AS pid, play_type, down, complete_pass, 0, 0, 0, 0.0, 1, 0, 0, 0, 0 FROM pbp_reg WHERE qb_hit_2_player_id IS NOT NULL
        UNION ALL
        SELECT pass_defense_1_player_id AS pid, play_type, down, complete_pass, 0, 0, 0, 0.0, 0, 1, 0, 0, 0 FROM pbp_reg WHERE pass_defense_1_player_id IS NOT NULL
        UNION ALL
        SELECT interception_player_id AS pid, play_type, down, complete_pass, 0, 0, 0, 0.0, 0, 0, 1, 0, 0 FROM pbp_reg WHERE interception_player_id IS NOT NULL
        UNION ALL
        SELECT forced_fumble_player_1_player_id AS pid, play_type, down, complete_pass, 0, 0, 0, 0.0, 0, 0, 0, 1, 0 FROM pbp_reg WHERE forced_fumble_player_1_player_id IS NOT NULL
        UNION ALL
        SELECT fumble_recovery_1_player_id AS pid, play_type, down, complete_pass, 0, 0, 0, 0.0, 0, 0, 0, 0, 1 FROM pbp_reg WHERE fumble_recovery_1_player_id IS NOT NULL
    )
    SELECT
        pid,
        SUM(solo + ast) AS total_tackles,
        SUM(CASE WHEN play_type = 'run' THEN solo + ast ELSE 0 END) AS run_tackles,
        SUM(CASE WHEN play_type = 'pass' AND COALESCE(complete_pass, 0) = 1 THEN solo + ast ELSE 0 END) AS pass_tackles,
        SUM(tfl) AS tfl_total,
        SUM(CASE WHEN play_type = 'run' THEN tfl ELSE 0 END) AS run_tfl,
        SUM(hit) AS qb_hits,
        SUM(sack) AS sacks,
        SUM(pd) AS pds,
        SUM(ints) AS ints,
        SUM(ff) AS ffs,
        SUM(fr) AS frs,
        SUM(CASE WHEN down = 3 THEN solo + ast + tfl + hit + pd + ints + ff + fr ELSE 0 END) AS third_down_events
    FROM events
    GROUP BY pid
    """
    out: dict[str, dict[str, Any]] = {}
    for row in con.sql(sql).fetchall():
        (
            pid,
            tot_tkl,
            run_tkl,
            pass_tkl,
            tfl_tot,
            run_tfl,
            hits,
            sacks,
            pds,
            ints,
            ffs,
            frs,
            d3,
        ) = row
        tt = _i(tot_tkl)
        tf = _i(tfl_tot)
        out[str(pid)] = {
            "tacklesPbp": tt,
            "runTackles": _i(run_tkl),
            "passTackles": _i(pass_tkl),
            "runTackleRate": _r(_i(run_tkl) / tt) if tt > 0 else None,
            "passTackleRate": _r(_i(pass_tkl) / tt) if tt > 0 else None,
            "tflTotal": tf,
            "runTfl": _i(run_tfl),
            "runTflRate": _r(_i(run_tfl) / tf) if tf > 0 else None,
            "qbHits": _i(hits),
            "sacksPbp": _r(sacks, 1),
            "pdPbp": _i(pds),
            "intPbp": _i(ints),
            "ffPbp": _i(ffs),
            "frPbp": _i(frs),
            "thirdDownEvents": _i(d3),
        }
    return out


def aggregate_kicker_panels(
    con: Any, pbp_path: Path, games_path: Path, season: int
) -> dict[str, dict[str, Any]]:
    """聚合踢球手逐脚射门明细、距离分档、室内外天候表现与球队 40 码内四档决策。"""
    sql = f"""
    WITH {_base_reg_pbp_cte(pbp_path, season)},
    gm AS (
        SELECT game_id, roof, temp, wind
        FROM read_parquet('{_sql_path(games_path)}')
        WHERE season = {int(season)}
    )
    SELECT
        b.kicker_player_id AS pid,
        b.week,
        b.play_type,
        b.kick_distance,
        b.field_goal_result,
        b.extra_point_result,
        b.posteam,
        g.roof,
        g.temp,
        g.wind
    FROM pbp_reg b
    LEFT JOIN gm g ON b.game_id = g.game_id
    WHERE b.kicker_player_id IS NOT NULL
      AND b.play_type IN ('field_goal', 'extra_point')
    ORDER BY b.kicker_player_id, b.week, b.kick_distance
    """
    out: dict[str, dict[str, Any]] = {}
    for pid, wk, ptype, dist, fg_res, xp_res, team, roof, temp, wind in con.sql(sql).fetchall():
        key = str(pid)
        entry = out.setdefault(
            key,
            {
                "team": str(team or ""),
                "fgMade": 0,
                "fgAtt": 0,
                "fg50Made": 0,
                "fg50Att": 0,
                "patMade": 0,
                "patAtt": 0,
                "bands": {
                    "0_29": {"made": 0, "att": 0},
                    "30_39": {"made": 0, "att": 0},
                    "40_49": {"made": 0, "att": 0},
                    "50_59": {"made": 0, "att": 0},
                    "60_plus": {"made": 0, "att": 0},
                },
                "kicks": [],
            },
        )
        d = _i(dist)
        is_dome = str(roof or "").lower() in ("dome", "closed")
        if ptype == "field_goal":
            entry["fgAtt"] += 1
            made = str(fg_res or "").lower() == "made"
            if made:
                entry["fgMade"] += 1
            if d >= 50:
                entry["fg50Att"] += 1
                if made:
                    entry["fg50Made"] += 1
            band = (
                "0_29"
                if d < 30
                else (
                    "30_39"
                    if d < 40
                    else ("40_49" if d < 50 else ("50_59" if d < 60 else "60_plus"))
                )
            )
            entry["bands"][band]["att"] += 1
            if made:
                entry["bands"][band]["made"] += 1
            entry["kicks"].append(
                {
                    "week": _i(wk),
                    "type": "FG",
                    "dist": d,
                    "result": str(fg_res or "missed"),
                    "dome": is_dome,
                    "temp": _i(temp) if temp is not None else None,
                    "wind": _i(wind) if wind is not None else None,
                }
            )
        else:
            entry["patAtt"] += 1
            if str(xp_res or "").lower() == "good":
                entry["patMade"] += 1
    return out
