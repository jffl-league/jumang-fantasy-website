"""2026 常规赛 nflverse 6+1 表覆盖率体检与缺表/缺字段优雅降级分析。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from src.pbp.nflverse import (
    ASSET_NAME,
    ATLAS_TABLES,
    OPTIONAL_TABLES,
    _rel_display_path,
    ensure_atlas_parquet,
    resolve_pbp_cache_dir,
)

REQUIRED_ATLAS_TABLES: tuple[str, ...] = ("pbp", "games", "players", "player_stats")

EXPECTED_COLUMNS: dict[str, tuple[str, ...]] = {
    "pbp": (
        "game_id",
        "season",
        "week",
        "season_type",
        "play_id",
        "play_type",
        "passer_player_id",
        "rusher_player_id",
        "receiver_player_id",
        "air_yards",
        "yards_after_catch",
        "epa",
        "cpoe",
        "pass_location",
        "run_location",
        "run_gap",
        "yardline_100",
        "down",
        "ydstogo",
        "qb_dropback",
        "qb_scramble",
        "sack",
        "interception",
        "touchdown",
        "field_goal_result",
        "kick_distance",
    ),
    "games": ("game_id", "season", "week", "game_type", "home_team", "away_team", "gameday"),
    "players": (
        "gsis_id",
        "espn_id",
        "pfr_id",
        "display_name",
        "position",
        "position_group",
        "latest_team",
        "headshot",
    ),
    "player_stats": (
        "player_id",
        "player_display_name",
        "position",
        "position_group",
        "team",
        "season",
        "week",
        "season_type",
        "passing_yards",
        "rushing_yards",
        "receiving_yards",
        "receptions",
        "targets",
        "def_tackles_solo",
        "def_tackles_with_assist",
        "def_sacks",
        "def_interceptions",
        "fg_made",
        "fg_att",
        "pat_made",
    ),
    "pbp_participation": (
        "nflverse_game_id",
        "play_id",
        "offense_players",
        "defense_players",
        "offense_formation",
        "defense_coverage_type",
        "defense_man_zone_type",
        "was_pressure",
        "number_of_pass_rushers",
        "route",
        "time_to_throw",
    ),
    "ftn_charting": (
        "nflverse_game_id",
        "nflverse_play_id",
        "season",
        "week",
        "is_play_action",
        "is_screen_pass",
        "is_rpo",
        "is_motion",
        "is_drop",
        "is_catchable_ball",
        "is_contested_ball",
        "n_blitzers",
        "n_pass_rushers",
        "n_defense_box",
        "is_qb_out_of_pocket",
        "is_throw_away",
    ),
    "snap_counts": (
        "game_id",
        "pfr_player_id",
        "player",
        "position",
        "team",
        "season",
        "week",
        "game_type",
        "offense_snaps",
        "offense_pct",
        "defense_snaps",
        "defense_pct",
        "st_snaps",
        "st_pct",
    ),
}

_LIGHTWEIGHT_READ_COLS: dict[str, tuple[str, ...]] = {
    "pbp": ("season", "week", "season_type"),
    "games": ("season", "week", "game_type"),
    "players": ("gsis_id", "espn_id", "pfr_id"),
    "player_stats": ("season", "week", "season_type", "player_id", "position", "position_group"),
    "pbp_participation": ("nflverse_game_id", "season", "week"),
    "ftn_charting": ("season", "week"),
    "snap_counts": ("season", "week", "game_type"),
}


def _col_coverage(schema_names: list[str], expected: tuple[str, ...]) -> tuple[list[str], float]:
    present_set = set(schema_names)
    missing = [c for c in expected if c not in present_set]
    cov = round((len(expected) - len(missing)) / len(expected), 4) if expected else 1.0
    return missing, cov


def _is_reg_value(val: Any) -> bool:
    if val is None:
        return False
    return str(val).strip().upper() == "REG"


def _int_or_none(val: Any) -> int | None:
    if val is None:
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def inspect_table(
    key: str,
    path: Path | None,
    season: int,
    *,
    meta_entry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """检查单张 parquet 文件的行数、常规赛周次、关键列覆盖率与可选 ID/位置统计。"""
    expected = EXPECTED_COLUMNS[key]
    meta = dict(meta_entry or {})
    optional = key in OPTIONAL_TABLES

    if path is None or not path.is_file():
        return {
            "table": key,
            "optional": optional,
            "status": str(
                meta.get("status") or ("missing_local" if optional else "missing_required")
            ),
            "file": str(meta.get("file") or ""),
            "sha256": "",
            "bytes": 0,
            "rowsTotal": 0,
            "rowsSeason": 0,
            "rowsReg": 0,
            "weeksReg": [],
            "missingColumns": list(expected),
            "columnCoverage": 0.0,
            "reason": str(meta.get("reason") or ""),
        }

    import pyarrow.parquet as pq

    pf = pq.ParquetFile(path)
    schema_names = list(pf.schema_arrow.names)
    rows_total = int(pf.metadata.num_rows) if pf.metadata is not None else 0
    missing_cols, col_cov = _col_coverage(schema_names, expected)

    wanted = [c for c in _LIGHTWEIGHT_READ_COLS.get(key, ()) if c in schema_names]
    cols_dict: dict[str, list[Any]] = {}
    if wanted:
        table = pq.read_table(path, columns=wanted)
        cols_dict = {name: table[name].to_pylist() for name in wanted}
        n_rows = table.num_rows
    else:
        n_rows = rows_total

    if key == "players":
        gsis_vals = cols_dict.get("gsis_id") or []
        espn_vals = cols_dict.get("espn_id") or []
        pfr_vals = cols_dict.get("pfr_id") or []
        espn_non_null = sum(1 for v in espn_vals if v is not None and str(v).strip() != "")
        pfr_non_null = sum(1 for v in pfr_vals if v is not None and str(v).strip() != "")
        gsis_non_null = sum(1 for v in gsis_vals if v is not None and str(v).strip() != "")
        denom = rows_total or 1
        return {
            "table": key,
            "optional": optional,
            "status": "ok" if rows_total > 0 else "empty_season",
            "file": str(meta.get("file") or path.name),
            "sha256": str(meta.get("sha256") or ""),
            "bytes": int(meta.get("bytes") or path.stat().st_size),
            "rowsTotal": rows_total,
            "rowsSeason": rows_total,
            "rowsReg": rows_total,
            "weeksReg": [],
            "missingColumns": missing_cols,
            "columnCoverage": col_cov,
            "gsisIdNonNull": gsis_non_null,
            "espnIdNonNull": espn_non_null,
            "espnIdCoverage": round(espn_non_null / denom, 4) if rows_total else 0.0,
            "pfrIdNonNull": pfr_non_null,
            "pfrIdCoverage": round(pfr_non_null / denom, 4) if rows_total else 0.0,
        }

    season_vals = cols_dict.get("season")
    week_vals = cols_dict.get("week")
    type_vals = cols_dict.get("season_type") or cols_dict.get("game_type")

    rows_season = 0
    rows_reg = 0
    weeks_reg_set: set[int] = set()
    reg_indices: list[int] = []

    for idx in range(n_rows):
        if season_vals is not None and _int_or_none(season_vals[idx]) != season:
            continue
        rows_season += 1
        is_reg = True if type_vals is None else _is_reg_value(type_vals[idx])
        if is_reg:
            rows_reg += 1
            reg_indices.append(idx)
            if week_vals is not None:
                wk = _int_or_none(week_vals[idx])
                if wk is not None and wk > 0:
                    weeks_reg_set.add(wk)

    result: dict[str, Any] = {
        "table": key,
        "optional": optional,
        "status": "ok" if rows_season > 0 else "empty_season",
        "file": str(meta.get("file") or path.name),
        "sha256": str(meta.get("sha256") or ""),
        "bytes": int(meta.get("bytes") or path.stat().st_size),
        "rowsTotal": rows_total,
        "rowsSeason": rows_season,
        "rowsReg": rows_reg,
        "weeksReg": sorted(weeks_reg_set),
        "missingColumns": missing_cols,
        "columnCoverage": col_cov,
    }

    if key == "player_stats":
        pids = cols_dict.get("player_id") or []
        pos_list = cols_dict.get("position") or []
        pos_groups = cols_dict.get("position_group") or []
        players_by_pos: dict[str, set[str]] = {}
        all_players: set[str] = set()
        for idx in reg_indices:
            pid = str(pids[idx]).strip() if idx < len(pids) and pids[idx] is not None else ""
            if not pid:
                continue
            all_players.add(pid)
            pos_raw = (
                str(pos_list[idx]).strip()
                if idx < len(pos_list) and pos_list[idx] is not None
                else ""
            ) or (
                str(pos_groups[idx]).strip()
                if idx < len(pos_groups) and pos_groups[idx] is not None
                else "UNK"
            )
            players_by_pos.setdefault(pos_raw, set()).add(pid)
        result["distinctPlayersReg"] = len(all_players)
        result["positionCounts"] = {k: len(v) for k, v in sorted(players_by_pos.items())}

    return result


def evaluate_capabilities(tables_report: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """纯函数：根据 7 张表体检结果评估图鉴功能就绪度与缺表优雅降级方案。"""
    pbp = tables_report.get("pbp", {})
    games = tables_report.get("games", {})
    players = tables_report.get("players", {})
    pstats = tables_report.get("player_stats", {})
    part = tables_report.get("pbp_participation", {})
    ftn = tables_report.get("ftn_charting", {})
    snaps = tables_report.get("snap_counts", {})

    core_ok = all(t.get("status") == "ok" for t in (pstats, players, games))
    pbp_ok = pbp.get("status") == "ok"
    ftn_ok = ftn.get("status") == "ok"
    snaps_ok = snaps.get("status") == "ok"
    part_ok = part.get("status") == "ok"

    espn_cov = float(players.get("espnIdCoverage") or 0.0)
    id_status = (
        "ready"
        if players.get("status") == "ok" and espn_cov >= 0.3
        else ("degraded" if players.get("status") == "ok" else "unavailable")
    )

    if part_ok:
        part_cap = {
            "status": "ready",
            "note": "pbp_participation 可用，支持防守盯人/区域与进攻阵型路线覆盖分析",
        }
    elif pbp_ok or ftn_ok:
        part_cap = {
            "status": "degraded",
            "note": (
                f"pbp_participation 暂缺（{part.get('status', 'unavailable')}），"
                "自动降级为 pbp + ftn_charting + snap_counts 联合统计"
            ),
        }
    else:
        part_cap = {
            "status": "unavailable",
            "note": "pbp_participation 与回退表均不可用",
        }

    return {
        "core_scoring_and_weekly_stats": {
            "status": "ready" if core_ok else "unavailable",
            "note": (
                f"8 位置周度原子数据与 JFFL 计分重算就绪（W{min(pstats['weeksReg'])}–W{max(pstats['weeksReg'])}）"
                if core_ok and pstats.get("weeksReg")
                else ("核心基础表就绪" if core_ok else "缺少 player_stats / players / games 核心表")
            ),
        },
        "pbp_efficiency_and_zones": {
            "status": "ready" if pbp_ok else "unavailable",
            "note": (
                f"逐档传球方向/红区漏斗/EPA+CPOE 就绪（{pbp.get('rowsReg', 0)} 档常规赛）"
                if pbp_ok
                else "pbp 逐档表缺失或该赛季暂无数据"
            ),
        },
        "ftn_charting_tags": {
            "status": "ready" if ftn_ok else "degraded",
            "note": (
                f"假跑真传/RPO/脱手/突袭标签就绪（{ftn.get('rowsReg', 0)} 档）"
                if ftn_ok
                else f"ftn_charting 暂缺（{ftn.get('status', 'unavailable')}），仅隐藏 FTN 细分标签并降级展示"
            ),
        },
        "snap_counts_usage": {
            "status": "ready" if snaps_ok else "degraded",
            "note": (
                f"攻防出勤率与 Snap% 就绪（{snaps.get('rowsReg', 0)} 条常规赛记录）"
                if snaps_ok
                else f"snap_counts 暂缺（{snaps.get('status', 'unavailable')}），出勤率字段降级为缺失占位"
            ),
        },
        "participation_coverage_and_routes": part_cap,
        "id_crosswalk": {
            "status": id_status,
            "note": f"players ID 映射就绪（espn_id 覆盖率 {espn_cov * 100:.1f}%，pfr_id 覆盖率 {float(players.get('pfrIdCoverage') or 0.0) * 100:.1f}%）",
        },
    }


def inspect_season(
    root: Path,
    season: int,
    *,
    offline: bool = False,
    force: bool = False,
) -> dict[str, Any]:
    """执行指定赛季的 nflverse 全表缓存/体检，并返回结构化能力报告。"""
    paths: dict[str, Path] = {}
    changed: dict[str, bool] = {}
    meta: dict[str, Any] = {}
    cache_dir = resolve_pbp_cache_dir(root)

    if offline:
        for key in ATLAS_TABLES:
            name = ASSET_NAME[key].format(season=season)
            dest = cache_dir / name
            if dest.is_file():
                p_map, c_map, m_map = ensure_atlas_parquet(
                    root, season, force=force, offline=True, tables=(key,)
                )
                paths.update(p_map)
                changed.update(c_map)
                meta.update(m_map)
            else:
                meta[key] = {
                    "file": _rel_display_path(root, dest),
                    "status": "missing_local",
                    "optional": key in OPTIONAL_TABLES,
                }
    else:
        import requests

        session = requests.Session()
        rl_state: dict[str, bool] = {"apiRateLimited": False}
        try:
            for key in ATLAS_TABLES:
                try:
                    p_map, c_map, m_map = ensure_atlas_parquet(
                        root,
                        season,
                        force=force,
                        offline=False,
                        tables=(key,),
                        session=session,
                        rate_limit_state=rl_state,
                    )
                    paths.update(p_map)
                    changed.update(c_map)
                    meta.update(m_map)
                except Exception as exc:
                    meta[key] = {
                        "file": _rel_display_path(
                            root, cache_dir / ASSET_NAME[key].format(season=season)
                        ),
                        "status": "missing_required",
                        "optional": key in OPTIONAL_TABLES,
                        "reason": f"{type(exc).__name__}: {exc}",
                    }
        finally:
            close_fn = getattr(session, "close", None)
            if callable(close_fn):
                close_fn()

    tables_report = {
        key: inspect_table(key, paths.get(key), season, meta_entry=meta.get(key))
        for key in ATLAS_TABLES
    }
    capabilities = evaluate_capabilities(tables_report)
    missing_required = [
        key for key in REQUIRED_ATLAS_TABLES if tables_report[key].get("status") != "ok"
    ]
    degraded_features = [cap for cap, info in capabilities.items() if info.get("status") != "ready"]
    return {
        "season": season,
        "offline": offline,
        "readyForAtlas": len(missing_required) == 0,
        "missingRequired": missing_required,
        "degradedFeatures": degraded_features,
        "changed": changed,
        "tables": tables_report,
        "capabilities": capabilities,
    }


def format_inspect_report(report: dict[str, Any]) -> str:
    """渲染人类可读的 Atlas 数据完整性体检摘要。"""
    lines = [
        f"=== JFFL Atlas 数据完整性体检 (season={report['season']}, offline={report['offline']}) ===",
        f"就绪状态: {'READY (允许降级)' if report['readyForAtlas'] else 'NOT_READY'} | 缺失核心表: {report['missingRequired'] or '无'}",
        "",
        "表级检查：",
    ]
    for key in ATLAS_TABLES:
        t = report["tables"][key]
        weeks = t.get("weeksReg") or []
        wk_text = f"W{min(weeks)}–W{max(weeks)}({len(weeks)}周)" if weeks else "-"
        opt_tag = "可选" if t.get("optional") else "必需"
        cov_pct = f"{float(t.get('columnCoverage') or 0.0) * 100:.0f}%"
        lines.append(
            f"  - {key:<18} [{opt_tag}] status={t.get('status'):<16} reg={t.get('rowsReg', 0):>6} weeks={wk_text:<14} cols={cov_pct}"
        )
    lines.append("")
    lines.append("能力评估与降级说明：")
    for name, cap in report["capabilities"].items():
        lines.append(f"  - {name:<34} [{cap['status']:<11}] {cap['note']}")
    return "\n".join(lines)
