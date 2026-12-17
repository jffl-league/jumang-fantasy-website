"""Play-by-play timeline and scoring event extractor (read-only DuckDB)."""

from __future__ import annotations

import contextlib
import logging
import re
import unicodedata
from datetime import datetime
from typing import Any, cast
from zoneinfo import ZoneInfo

import duckdb

from src.scoring.constants import get_nfl_pro_team_abbrev, resolve_nfl_pro_team_id

logger = logging.getLogger("NflPbpWinProbExtractor")

ET_TZ = ZoneInfo("America/New_York")
PT_TZ = ZoneInfo("America/Los_Angeles")
FG_DIST_RE = re.compile(r"(\d+)\s+yard\s+field\s+goal", re.IGNORECASE)
PAREN_GROUP_RE = re.compile(r"\(([^()]+)\)")
JERSEY_PLAYER_TOKEN_RE = re.compile(
    r"(?:(?P<team>[A-Z]{2,3})-)?(?:(?P<num>\d+)-)?(?P<init>[A-Z])\.(?P<last>[A-Za-z'\-]+(?:\s+(?:Jr\.|Sr\.|II|III|IV|V))?)"
)
INT_BY_RE = re.compile(
    r"INTERCEPTED\s+by\s+(?:(?P<num>\d+)-)?(?P<init>[A-Z])\.(?P<last>[A-Za-z'\-]+)",
    re.IGNORECASE,
)
FUMBLE_FF_RE = re.compile(
    r"FUMBLES\s*\((?:(?P<num>\d+)-)?(?P<init>[A-Z])\.(?P<last>[A-Za-z'\-]+)\)",
    re.IGNORECASE,
)
RECOVERED_BY_RE = re.compile(
    r"RECOVERED\s+by\s+(?P<team>[A-Z]{2,3})-(?:(?P<num>\d+)-)?(?P<init>[A-Z])\.(?P<last>[A-Za-z'\-]+)",
    re.IGNORECASE,
)


class SportDuckDbClient:
    """Read-only watermark marker for offline DuckDB extraction."""

    @staticmethod
    def read_sync_watermark(conn: duckdb.DuckDBPyConnection) -> str:
        return "offline-immutable-inputs"


def _norm_last_token(raw_last: str) -> str:
    cleaned = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b\.?", "", raw_last, flags=re.IGNORECASE)
    return re.sub(r"[^a-z]", "", cleaned.lower())


def build_initial_last_key(full_name: str) -> tuple[str, str] | None:
    """Build `(first_initial_lower, last_alpha_lower)` key matching PBP tokens."""
    ascii_txt = (
        unicodedata.normalize("NFKD", str(full_name or ""))
        .encode("ascii", "ignore")
        .decode("ascii")
    )
    tokens = [
        t
        for t in re.findall(r"[A-Za-z'\-]+", ascii_txt.lower())
        if t.strip("'-") not in {"", "jr", "sr", "ii", "iii", "iv", "v"}
    ]
    if len(tokens) < 2:
        return None
    first_clean = re.sub(r"[^a-z]", "", tokens[0])
    last_clean = re.sub(r"[^a-z]", "", tokens[-1])
    if not first_clean or not last_clean:
        return None
    return (first_clean[0], last_clean)


def _parse_kickoff_epoch(game_date: Any, gametime: Any) -> float:
    """Convert Eastern `(game_date, gametime)` from `games` into UTC epoch seconds."""
    date_str = str(game_date or "").strip()[:10]
    time_str = str(gametime or "13:00").strip()
    if not date_str:
        return 0.0
    parts = time_str.split(":")
    hour = int(parts[0]) if parts and parts[0].isdigit() else 13
    minute = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
    dt = datetime.fromisoformat(date_str).replace(hour=hour, minute=minute, second=0, tzinfo=ET_TZ)
    return dt.timestamp()


def _estimate_play_wall_offset_sec(
    qtr: int, game_seconds_remaining: float | None, play_idx: int, total_plays: int
) -> float:
    """Map `(qtr, game_seconds_remaining)` to monotonic broadcast seconds."""
    tie_offset = play_idx / max(1, total_plays) * 18.0
    if qtr >= 5:
        ot_rem = max(0.0, min(600.0, float(game_seconds_remaining or 300.0)))
        ot_frac = 1.0 - ot_rem / 600.0
        return 192.0 * 60.0 + ot_frac * 20.0 * 60.0 + tie_offset
    rem = (
        max(0.0, min(3600.0, float(game_seconds_remaining)))
        if game_seconds_remaining is not None
        else max(0.0, (4 - min(4, max(1, qtr))) * 900.0)
    )
    elapsed_game = 3600.0 - rem
    if elapsed_game <= 1800.0:
        wall_sec = elapsed_game / 1800.0 * (88.0 * 60.0)
    else:
        second_half = elapsed_game - 1800.0
        wall_sec = (88.0 + 16.0) * 60.0 + second_half / 1800.0 * (88.0 * 60.0)
    return wall_sec + tie_offset


def _compute_game_progress(qtr: int, game_seconds_remaining: float | None) -> float:
    """Return game completion fraction `u` in `[0.001, 0.995]`."""
    if qtr >= 5:
        ot_rem = max(0.0, min(600.0, float(game_seconds_remaining or 300.0)))
        return min(0.995, 0.95 + 0.045 * (1.0 - ot_rem / 600.0))
    if game_seconds_remaining is None:
        return min(0.99, max(0.001, (min(4, max(1, qtr)) - 0.5) / 4.0))
    rem = max(0.0, min(3600.0, float(game_seconds_remaining)))
    return min(0.995, max(0.001, (3600.0 - rem) / 3600.0))


def _extract_tackle_tokens(play_desc: str) -> list[tuple[str, str]]:
    """Extract defensive tackler `(init_lower, last_lower)` from `play_desc`."""
    results: list[tuple[str, str]] = []
    for grp in PAREN_GROUP_RE.findall(play_desc or ""):
        grp_str = str(grp).strip()
        if not grp_str or (grp_str[0].isdigit() and ":" in grp_str):
            continue
        upper = grp_str.upper()
        if upper in {
            "SHOTGUN",
            "NO HUDDLE",
            "NO HUDDLE, SHOTGUN",
            "PUNT FORMATION",
            "FIELD GOAL FORMATION",
            "KICK FORMATION",
        }:
            continue
        matches = list(JERSEY_PLAYER_TOKEN_RE.finditer(grp_str))
        if not matches:
            continue
        for m in matches:
            init_c = m.group("init").lower()
            last_c = _norm_last_token(m.group("last"))
            if init_c and last_c:
                results.append((init_c, last_c))
            if len(results) >= 2:
                break
        if results:
            break
    return results


class NflPbpWinProbExtractor:
    """Extract weekly NFL game timelines and play-level scoring events from DuckDB."""

    REQUIRED_TABLES: tuple[str, ...] = ("games", "pbp_plays", "players_season")

    @staticmethod
    def _build_pro_schedule_kickoff_index(
        pro_teams: list[dict[str, Any]] | None, week: int
    ) -> dict[tuple[int, int], float]:
        idx: dict[tuple[int, int], float] = {}
        if not pro_teams:
            return idx
        wk_key = str(int(week))
        for team in pro_teams:
            by_sp = team.get("proGamesByScoringPeriod")
            if not isinstance(by_sp, dict):
                continue
            by_sp_dict = cast(dict[str, Any], by_sp)
            games_raw = by_sp_dict.get(wk_key)
            if not isinstance(games_raw, list):
                continue
            for g in cast(list[dict[str, Any]], games_raw):
                away_id = g.get("awayProTeamId")
                home_id = g.get("homeProTeamId")
                date_ms = g.get("date")
                if away_id and home_id and date_ms:
                    with contextlib.suppress(ValueError, TypeError):
                        idx[int(away_id), int(home_id)] = float(date_ms) / 1000.0
        return idx

    @classmethod
    def extract_week_pbp_from_conn(
        cls,
        conn: duckdb.DuckDBPyConnection,
        season: int,
        week: int,
        pro_teams: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any] | None:
        """Extract weekly game timeline and plays using an open DuckDB connection."""
        watermark = SportDuckDbClient.read_sync_watermark(conn)
        sched_kickoffs = cls._build_pro_schedule_kickoff_index(pro_teams, week=week)
        gsis_to_espn: dict[str, int] = {}
        p_rows = conn.execute(
            """
            SELECT player_id, espn_id
            FROM players_season
            WHERE season <= ? AND player_id IS NOT NULL AND espn_id IS NOT NULL
            ORDER BY season ASC
            """,
            [int(season)],
        ).fetchall()
        for gsis_raw, espn_raw in p_rows:
            gsis = str(gsis_raw).strip()
            try:
                espn_id = int(float(str(espn_raw).strip()))
            except (ValueError, TypeError):
                continue
            if gsis and espn_id > 0:
                gsis_to_espn[gsis] = espn_id

        g_rows = conn.execute(
            """
            SELECT game_id, game_date, gametime, weekday, away_team, home_team,
                   away_score, home_score, is_completed
            FROM games
            WHERE season = ? AND week = ?
              AND UPPER(COALESCE(game_type, season_type, 'REG')) IN (
                  'REG', 'REGULAR SEASON', 'POST', 'POSTSEASON',
                  'WC', 'DIV', 'CON', 'SB'
              )
            ORDER BY game_date ASC, gametime ASC, game_id ASC
            """,
            [int(season), int(week)],
        ).fetchall()

        games_meta: dict[str, dict[str, Any]] = {}
        for gid, gdate, gtime, wday, away_abbr, home_abbr, away_sc, home_sc, is_comp in g_rows:
            game_id = str(gid or "").strip()
            away_tid = resolve_nfl_pro_team_id(away_abbr)
            home_tid = resolve_nfl_pro_team_id(home_abbr)
            if not game_id or not away_tid or not home_tid:
                continue
            kickoff_ts = sched_kickoffs.get(
                (away_tid, home_tid), _parse_kickoff_epoch(gdate, gtime)
            )
            games_meta[game_id] = {
                "game_id": game_id,
                "away_pro_tid": away_tid,
                "home_pro_tid": home_tid,
                "away_abbrev": get_nfl_pro_team_abbrev(away_tid),
                "home_abbrev": get_nfl_pro_team_abbrev(home_tid),
                "kickoff_ts": kickoff_ts,
                "end_ts": kickoff_ts + 193.0 * 60.0,
                "weekday": str(wday or ""),
                "away_score": away_sc,
                "home_score": home_sc,
                "is_completed": bool(is_comp) if is_comp is not None else away_sc is not None,
                "has_pbp": False,
            }

        pbp_cols = {str(r[0]) for r in conn.execute("DESCRIBE pbp_plays").fetchall()}
        pos_sc_expr = "posteam_score" if "posteam_score" in pbp_cols else "NULL"
        def_sc_expr = "defteam_score" if "defteam_score" in pbp_cols else "NULL"
        kick_name_expr = "kicker_player_name" if "kicker_player_name" in pbp_cols else "NULL"
        play_rows = conn.execute(
            f"""
            SELECT
                game_id,
                play_id,
                game_date,
                away_team,
                home_team,
                posteam,
                defteam,
                qtr,
                game_seconds_remaining,
                play_type,
                play_desc,
                yards_gained,
                complete_pass,
                sack,
                qb_scramble,
                interception,
                fumble,
                fumble_lost,
                touchdown,
                pass_touchdown,
                rush_touchdown,
                two_point_attempt,
                {pos_sc_expr},
                {def_sc_expr},
                passer_player_id,
                passer_player_name,
                rusher_player_id,
                rusher_player_name,
                receiver_player_id,
                receiver_player_name,
                sack_player_name,
                half_sack_1_player_name,
                half_sack_2_player_name,
                interception_player_name,
                fumble_recovery_1_player_name,
                fumble_recovery_1_team,
                {kick_name_expr}
            FROM pbp_plays
            WHERE season = ? AND week = ?
            ORDER BY game_id ASC, play_id ASC
            """,
            [int(season), int(week)],
        ).fetchall()
        if not play_rows:
            return None

        raw_by_game: dict[str, list[tuple[Any, ...]]] = {}
        for row in play_rows:
            gid = str(row[0] or "").strip()
            if gid:
                raw_by_game.setdefault(gid, []).append(row)

        for gid, rows in raw_by_game.items():
            if gid not in games_meta:
                first = rows[0]
                away_tid = resolve_nfl_pro_team_id(first[3])
                home_tid = resolve_nfl_pro_team_id(first[4])
                if not away_tid or not home_tid:
                    continue
                kickoff_ts = sched_kickoffs.get(
                    (away_tid, home_tid), _parse_kickoff_epoch(first[2], "13:00")
                )
                games_meta[gid] = {
                    "game_id": gid,
                    "away_pro_tid": away_tid,
                    "home_pro_tid": home_tid,
                    "away_abbrev": get_nfl_pro_team_abbrev(away_tid),
                    "home_abbrev": get_nfl_pro_team_abbrev(home_tid),
                    "kickoff_ts": kickoff_ts,
                    "end_ts": kickoff_ts + 193.0 * 60.0,
                    "weekday": "",
                    "away_score": None,
                    "home_score": None,
                    "is_completed": True,
                    "has_pbp": False,
                }

        existing_pairs = {
            (int(gm["away_pro_tid"]), int(gm["home_pro_tid"])) for gm in games_meta.values()
        }
        for (away_tid, home_tid), k_ts in sched_kickoffs.items():
            if (away_tid, home_tid) not in existing_pairs:
                away_ab = get_nfl_pro_team_abbrev(away_tid)
                home_ab = get_nfl_pro_team_abbrev(home_tid)
                syn_gid = f"{int(season)}_{int(week):02d}_{away_ab}_{home_ab}"
                games_meta[syn_gid] = {
                    "game_id": syn_gid,
                    "away_pro_tid": away_tid,
                    "home_pro_tid": home_tid,
                    "away_abbrev": away_ab,
                    "home_abbrev": home_ab,
                    "kickoff_ts": k_ts,
                    "end_ts": k_ts + 193.0 * 60.0,
                    "weekday": "",
                    "away_score": None,
                    "home_score": None,
                    "is_completed": False,
                    "has_pbp": False,
                }

        plays_out: list[dict[str, Any]] = []
        for gid, rows in raw_by_game.items():
            gmeta = games_meta.get(gid)
            if not gmeta:
                continue
            kickoff_ts = float(gmeta["kickoff_ts"])
            total_n = len(rows)
            max_wall_ts = kickoff_ts
            cum_off_yds: dict[int, float] = {
                int(gmeta["away_pro_tid"]): 0.0,
                int(gmeta["home_pro_tid"]): 0.0,
            }
            team_live_pts: dict[int, float] = {
                int(gmeta["away_pro_tid"]): 0.0,
                int(gmeta["home_pro_tid"]): 0.0,
            }
            for idx, r in enumerate(rows):
                (
                    _gid,
                    play_id,
                    _gdate,
                    _away_t,
                    _home_t,
                    posteam,
                    defteam,
                    qtr_raw,
                    g_sec_rem,
                    play_type_raw,
                    play_desc_raw,
                    yards_raw,
                    complete_pass,
                    sack,
                    qb_scramble,
                    interception,
                    fumble,
                    fumble_lost,
                    touchdown,
                    pass_td,
                    rush_td,
                    two_pt,
                    pos_score_before,
                    def_score_before,
                    passer_gsis,
                    passer_name,
                    rusher_gsis,
                    rusher_name,
                    receiver_gsis,
                    receiver_name,
                    sacker_name,
                    half_sack_1,
                    half_sack_2,
                    int_player,
                    fumble_recoverer,
                    fumble_recover_team,
                    kicker_name,
                ) = r
                ptype = str(play_type_raw or "").strip().lower()
                if ptype in ("", "no_play"):
                    continue
                pos_tid = resolve_nfl_pro_team_id(posteam)
                def_tid = resolve_nfl_pro_team_id(defteam)
                if not pos_tid or not def_tid:
                    continue
                qtr = int(qtr_raw or 1)
                sec_rem = float(g_sec_rem) if g_sec_rem is not None else None
                wall_ts = kickoff_ts + _estimate_play_wall_offset_sec(
                    qtr=qtr, game_seconds_remaining=sec_rem, play_idx=idx, total_plays=total_n
                )
                if wall_ts > max_wall_ts:
                    max_wall_ts = wall_ts
                progress = _compute_game_progress(qtr=qtr, game_seconds_remaining=sec_rem)
                desc = str(play_desc_raw or "").strip()
                desc_upper = desc.upper()
                yds = float(yards_raw or 0.0)
                if pos_score_before is not None:
                    team_live_pts[pos_tid] = max(
                        team_live_pts.get(pos_tid, 0.0), float(pos_score_before)
                    )
                if def_score_before is not None:
                    team_live_pts[def_tid] = max(
                        team_live_pts.get(def_tid, 0.0), float(def_score_before)
                    )
                if ptype in ("pass", "run") and not bool(two_pt):
                    cum_off_yds[pos_tid] = cum_off_yds.get(pos_tid, 0.0) + yds
                fg_good = False
                fg_dist = 35
                xp_good = False
                if ptype == "field_goal":
                    m_fg = FG_DIST_RE.search(desc)
                    fg_dist = int(m_fg.group(1)) if m_fg else 35
                    fg_good = "IS GOOD" in desc_upper and "NO GOOD" not in desc_upper
                elif ptype == "extra_point":
                    xp_good = "IS GOOD" in desc_upper and "NO GOOD" not in desc_upper
                two_pt_good = bool(two_pt) and "SUCCEEDS" in desc_upper
                is_safety = "SAFETY" in desc_upper and "1-POINT" not in desc_upper
                is_off_td = bool(pass_td) or bool(rush_td)
                is_def_or_ret_td = bool(touchdown) and not is_off_td
                if is_off_td:
                    team_live_pts[pos_tid] = team_live_pts.get(pos_tid, 0.0) + 6.0
                elif is_def_or_ret_td:
                    if bool(interception) or bool(fumble_lost):
                        team_live_pts[def_tid] = team_live_pts.get(def_tid, 0.0) + 6.0
                    else:
                        team_live_pts[pos_tid] = team_live_pts.get(pos_tid, 0.0) + 6.0
                elif fg_good:
                    team_live_pts[pos_tid] = team_live_pts.get(pos_tid, 0.0) + 3.0
                elif xp_good:
                    team_live_pts[pos_tid] = team_live_pts.get(pos_tid, 0.0) + 1.0
                elif two_pt_good:
                    team_live_pts[pos_tid] = team_live_pts.get(pos_tid, 0.0) + 2.0
                elif is_safety:
                    team_live_pts[def_tid] = team_live_pts.get(def_tid, 0.0) + 2.0
                ev: dict[str, Any] = {
                    "game_id": gid,
                    "play_id": int(play_id or idx),
                    "wall_ts": round(wall_ts, 2),
                    "qtr": qtr,
                    "progress": round(progress, 5),
                    "pos_tid": pos_tid,
                    "def_tid": def_tid,
                    "ptype": ptype,
                    "yards": yds,
                    "pos_cum_yds": round(cum_off_yds.get(pos_tid, 0.0), 1),
                    "pos_live_pts": round(team_live_pts.get(pos_tid, 0.0), 1),
                    "def_live_pts": round(team_live_pts.get(def_tid, 0.0), 1),
                    "passer_espn": gsis_to_espn.get(str(passer_gsis or "").strip()),
                    "passer_name": str(passer_name or ""),
                    "rusher_espn": gsis_to_espn.get(str(rusher_gsis or "").strip()),
                    "rusher_name": str(rusher_name or ""),
                    "receiver_espn": gsis_to_espn.get(str(receiver_gsis or "").strip()),
                    "receiver_name": str(receiver_name or ""),
                    "sack_player": str(sacker_name or ""),
                    "half_sacks": [str(half_sack_1 or ""), str(half_sack_2 or "")],
                    "int_player": str(int_player or ""),
                    "fumble_recoverer": str(fumble_recoverer or ""),
                    "fumble_recover_team": str(fumble_recover_team or ""),
                    "kicker_name": str(kicker_name or ""),
                    "def_team": get_nfl_pro_team_abbrev(def_tid),
                    "comp": bool(complete_pass),
                    "sack": bool(sack),
                    "scramble": bool(qb_scramble),
                    "int": bool(interception),
                    "fumble": bool(fumble),
                    "fumble_lost": bool(fumble_lost),
                    "td": bool(touchdown),
                    "pass_td": bool(pass_td),
                    "rush_td": bool(rush_td),
                    "two_pt": bool(two_pt),
                    "two_pt_good": two_pt_good,
                    "safety": is_safety,
                    "blocked": "BLOCKED" in desc_upper,
                    "fg_dist": fg_dist,
                    "fg_good": fg_good,
                    "xp_good": xp_good,
                }
                if ev["int"]:
                    m_int = INT_BY_RE.search(desc)
                    if m_int:
                        ev["int_def"] = (
                            m_int.group("init").lower(),
                            _norm_last_token(m_int.group("last")),
                        )
                if ev["fumble"]:
                    m_ff = FUMBLE_FF_RE.search(desc)
                    if m_ff:
                        ev["ff_def"] = (
                            m_ff.group("init").lower(),
                            _norm_last_token(m_ff.group("last")),
                        )
                    m_fr = RECOVERED_BY_RE.search(desc)
                    if m_fr:
                        rec_tid = resolve_nfl_pro_team_id(m_fr.group("team"))
                        if rec_tid == def_tid:
                            ev["fr_def"] = (
                                m_fr.group("init").lower(),
                                _norm_last_token(m_fr.group("last")),
                            )
                desc_without_ff = FUMBLE_FF_RE.sub("", desc)
                tacklers = _extract_tackle_tokens(desc_without_ff)
                if tacklers:
                    ev["def_tokens"] = tacklers
                plays_out.append(ev)
            gmeta["end_ts"] = round(max_wall_ts + 25.0, 2)
            gmeta["has_pbp"] = True
        if not plays_out:
            return None
        plays_out.sort(key=lambda x: (x["wall_ts"], x["game_id"], x["play_id"]))
        return {
            "season": int(season),
            "week": int(week),
            "watermark": watermark,
            "games": games_meta,
            "plays": plays_out,
        }
