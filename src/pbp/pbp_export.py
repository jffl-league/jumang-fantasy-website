#!/usr/bin/env python3
"""Offline static PBP exporter. Python >=3.11; pandas, pyarrow, duckdb, tzdata.
Embedded source comes from the user-supplied Jumang_fantasy repository.
No HTTP, credentials, LLM, production-site or database writes.
See README.md for provenance, limits and invocation.
"""
from __future__ import annotations
import argparse, contextlib, hashlib, json, logging, math, re, sys, unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, cast
from collections.abc import Sequence
from itertools import zip_longest
from zoneinfo import ZoneInfo
import pandas as pd
import duckdb
get_logger = logging.getLogger
class SportDuckDbClient:
    @staticmethod
    def read_sync_watermark(conn):
        return "offline-immutable-inputs"


# ===== Embedded source: parsers/constants.py =====
"""NFL position, lineup slot, pro team, and scoring stat mapping constants."""
NFL_PRO_TEAM_ABBREV: dict[int, str] = {1: 'ATL', 2: 'BUF', 3: 'CHI', 4: 'CIN', 5: 'CLE', 6: 'DAL', 7: 'DEN', 8: 'DET', 9: 'GB', 10: 'TEN', 11: 'IND', 12: 'KC', 13: 'LV', 14: 'LAR', 15: 'MIA', 16: 'MIN', 17: 'NE', 18: 'NO', 19: 'NYG', 20: 'NYJ', 21: 'PHI', 22: 'ARI', 23: 'PIT', 24: 'LAC', 25: 'SF', 26: 'SEA', 27: 'TB', 28: 'WSH', 29: 'CAR', 30: 'JAX', 33: 'BAL', 34: 'HOU'}
NFLVERSE_TEAM_ALIAS_TO_ESPN: dict[str, str] = {'LA': 'LAR', 'STL': 'LAR', 'SL': 'LAR', 'WAS': 'WSH', 'JAC': 'JAX', 'OAK': 'LV', 'SD': 'LAC', 'BLT': 'BAL', 'CLV': 'CLE', 'ARZ': 'ARI', 'HST': 'HOU'}
NFL_ABBREV_TO_PRO_TEAM_ID: dict[str, int] = {abbr: tid for tid, abbr in NFL_PRO_TEAM_ABBREV.items()}
for _alias, _canonical in NFLVERSE_TEAM_ALIAS_TO_ESPN.items():
    if _canonical in NFL_ABBREV_TO_PRO_TEAM_ID:
        NFL_ABBREV_TO_PRO_TEAM_ID[_alias] = NFL_ABBREV_TO_PRO_TEAM_ID[_canonical]
DEFAULT_POSITION_MAP: dict[int, str] = {1: 'QB', 2: 'RB', 3: 'WR', 4: 'TE', 5: 'K', 8: 'DT', 9: 'DE', 10: 'LB', 11: 'CB', 12: 'S', 16: 'D/ST'}
LINEUP_SLOT_MAP: dict[int, str] = {0: 'QB', 2: 'RB', 3: 'RB/WR', 4: 'WR', 5: 'WR/TE', 6: 'TE', 7: 'OP', 8: 'DT', 9: 'DE', 10: 'LB', 11: 'DL', 12: 'CB', 13: 'S', 14: 'DB', 15: 'DP', 16: 'D/ST', 17: 'K', 20: 'Bench', 21: 'IR', 23: 'FLEX'}
SLOT_MAP: dict[int, str] = LINEUP_SLOT_MAP
BENCH_SLOT_IDS: frozenset[int] = frozenset({20})
IR_SLOT_IDS: frozenset[int] = frozenset({21})
CANONICAL_SLOT_SEQUENCE: tuple[str, ...] = ('QB', 'RB', 'RB', 'WR', 'WR', 'TE', 'FLEX', 'K', 'D/ST', 'DL', 'DL', 'LB', 'DB', 'DB', 'DP')
STAT_MAPPING: dict[str, str] = {'3': 'Pass Yds', '4': 'Pass TD', '18': 'Pass 400+ Bonus', '19': 'Pass 2PT', '20': 'Pass INT', '64': 'QB Sacked', '24': 'Rush Yds', '25': 'Rush TD', '26': 'Rush 2PT', '42': 'Rec Yds', '43': 'Rec TD', '44': 'Rec 2PT', '53': 'Reception (PPR)', '57': 'Rec 200+ Bonus', '63': 'Fumble Rec TD', '68': 'Fumble', '72': 'Fumble Lost', '86': 'PAT Made', '88': 'PAT Missed', '85': 'FG Missed', '80': 'FG Made (0-39 yds)', '77': 'FG Made (40-49 yds)', '198': 'FG Made (50-59 yds)', '201': 'FG Made (60+ yds)', '108': 'Solo Tackles', '107': 'Assisted Tackles', '109': 'Total Tackles', '99': 'Sacks', '113': 'Passes Defended', '95': 'Def INT', '106': 'Forced Fumble', '96': 'Fumble Rec', '98': 'Safety', '97': 'Blocked Kick', '103': 'INT Return TD', '104': 'Fumble Return TD', '93': 'Blocked Kick Return TD', '101': 'KR TD', '102': 'PR TD', '114': 'Kickoff Return Yds', '115': 'Punt Return Yds', '206': 'Def 2PT Return', '209': 'Def 1PT Safety', '89': 'D/ST 0 Pts Allowed', '90': 'D/ST 1-6 Pts Allowed', '91': 'D/ST 7-13 Pts Allowed', '92': 'D/ST 14-17 Pts Allowed', '122': 'D/ST 18-27 Pts Allowed', '123': 'D/ST 28-34 Pts Allowed', '124': 'D/ST 35-45 Pts Allowed', '125': 'D/ST 46+ Pts Allowed', '128': 'D/ST <100 Yds Allowed', '129': 'D/ST 100-199 Yds Allowed', '130': 'D/ST 200-299 Yds Allowed', '131': 'D/ST 300-349 Yds Allowed', '132': 'D/ST 350-399 Yds Allowed', '133': 'D/ST 400-449 Yds Allowed', '134': 'D/ST 450-499 Yds Allowed', '135': 'D/ST 500-549 Yds Allowed', '136': 'D/ST 550+ Yds Allowed'}

def get_player_position(pos_id: Any, eligible_slots: Sequence[int] | None=None) -> str:
    """Resolve natural player position with priority on `eligibleSlots`."""
    if eligible_slots:
        slot_priority = ((0, 'QB'), (2, 'RB'), (4, 'WR'), (6, 'TE'), (17, 'K'), (16, 'D/ST'), (10, 'LB'), (9, 'DE'), (8, 'DT'), (11, 'DL'), (12, 'CB'), (13, 'S'), (14, 'DB'), (15, 'DP'))
        for slot_id, label in slot_priority:
            if slot_id in eligible_slots:
                return label
    if isinstance(pos_id, int):
        return DEFAULT_POSITION_MAP.get(pos_id, 'FLEX')
    try:
        return DEFAULT_POSITION_MAP.get(int(pos_id), 'FLEX')
    except (ValueError, TypeError):
        return 'FLEX'

def get_roster_slot(slot_id: int) -> str:
    """Return human-readable lineup slot label for an ESPN `lineupSlotId`."""
    return LINEUP_SLOT_MAP.get(slot_id, f'SLOT_{slot_id}')

def get_nfl_pro_team_abbrev(pro_team_id: int | None) -> str:
    """Map ESPN `proTeamId` to canonical NFL abbreviation (`'FA'` if unknown)."""
    if pro_team_id is None:
        return 'FA'
    return NFL_PRO_TEAM_ABBREV.get(int(pro_team_id), 'FA')

def resolve_nfl_pro_team_id(team_abbrev: str | None) -> int | None:
    """Map nflverse or ESPN team abbreviation (including aliases) to `proTeamId`."""
    if not team_abbrev:
        return None
    norm = str(team_abbrev).strip().upper()
    if not norm or norm == 'FA':
        return None
    return NFL_ABBREV_TO_PRO_TEAM_ID.get(norm)


# ===== Embedded source: parsers/pbp_winprob_extractor.py =====
"""Play-by-play timeline and scoring event extractor (read-only DuckDB)."""
logger = get_logger('NflPbpWinProbExtractor')
ET_TZ = ZoneInfo('America/New_York')
PT_TZ = ZoneInfo('America/Los_Angeles')
FG_DIST_RE = re.compile('(\\d+)\\s+yard\\s+field\\s+goal', re.IGNORECASE)
PAREN_GROUP_RE = re.compile('\\(([^()]+)\\)')
JERSEY_PLAYER_TOKEN_RE = re.compile("(?:(?P<team>[A-Z]{2,3})-)?(?:(?P<num>\\d+)-)?(?P<init>[A-Z])\\.(?P<last>[A-Za-z'\\-]+(?:\\s+(?:Jr\\.|Sr\\.|II|III|IV|V))?)")
INT_BY_RE = re.compile("INTERCEPTED\\s+by\\s+(?:(?P<num>\\d+)-)?(?P<init>[A-Z])\\.(?P<last>[A-Za-z'\\-]+)", re.IGNORECASE)
FUMBLE_FF_RE = re.compile("FUMBLES\\s*\\((?:(?P<num>\\d+)-)?(?P<init>[A-Z])\\.(?P<last>[A-Za-z'\\-]+)\\)", re.IGNORECASE)
RECOVERED_BY_RE = re.compile("RECOVERED\\s+by\\s+(?P<team>[A-Z]{2,3})-(?:(?P<num>\\d+)-)?(?P<init>[A-Z])\\.(?P<last>[A-Za-z'\\-]+)", re.IGNORECASE)

def _norm_last_token(raw_last: str) -> str:
    cleaned = re.sub('\\b(jr|sr|ii|iii|iv|v)\\b\\.?', '', raw_last, flags=re.IGNORECASE)
    return re.sub('[^a-z]', '', cleaned.lower())

def build_initial_last_key(full_name: str) -> tuple[str, str] | None:
    """Build `(first_initial_lower, last_alpha_lower)` key matching PBP tokens."""
    ascii_txt = unicodedata.normalize('NFKD', str(full_name or '')).encode('ascii', 'ignore').decode('ascii')
    tokens = [t for t in re.findall("[A-Za-z'\\-]+", ascii_txt.lower()) if t.strip("'-") not in {'', 'jr', 'sr', 'ii', 'iii', 'iv', 'v'}]
    if len(tokens) < 2:
        return None
    first_clean = re.sub('[^a-z]', '', tokens[0])
    last_clean = re.sub('[^a-z]', '', tokens[-1])
    if not first_clean or not last_clean:
        return None
    return (first_clean[0], last_clean)

def _parse_kickoff_epoch(game_date: Any, gametime: Any) -> float:
    """Convert Eastern `(game_date, gametime)` from `games` into UTC epoch seconds."""
    date_str = str(game_date or '').strip()[:10]
    time_str = str(gametime or '13:00').strip()
    if not date_str:
        return 0.0
    parts = time_str.split(':')
    hour = int(parts[0]) if parts and parts[0].isdigit() else 13
    minute = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
    dt = datetime.fromisoformat(date_str).replace(hour=hour, minute=minute, second=0, tzinfo=ET_TZ)
    return dt.timestamp()

def _estimate_play_wall_offset_sec(qtr: int, game_seconds_remaining: float | None, play_idx: int, total_plays: int) -> float:
    """Map `(qtr, game_seconds_remaining)` to monotonic broadcast seconds."""
    tie_offset = play_idx / max(1, total_plays) * 18.0
    if qtr >= 5:
        ot_rem = max(0.0, min(600.0, float(game_seconds_remaining or 300.0)))
        ot_frac = 1.0 - ot_rem / 600.0
        return 192.0 * 60.0 + ot_frac * 20.0 * 60.0 + tie_offset
    rem = max(0.0, min(3600.0, float(game_seconds_remaining))) if game_seconds_remaining is not None else max(0.0, (4 - min(4, max(1, qtr))) * 900.0)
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
    for grp in PAREN_GROUP_RE.findall(play_desc or ''):
        grp_str = str(grp).strip()
        if not grp_str or (grp_str[0].isdigit() and ':' in grp_str):
            continue
        upper = grp_str.upper()
        if upper in {'SHOTGUN', 'NO HUDDLE', 'NO HUDDLE, SHOTGUN', 'PUNT FORMATION', 'FIELD GOAL FORMATION', 'KICK FORMATION'}:
            continue
        matches = list(JERSEY_PLAYER_TOKEN_RE.finditer(grp_str))
        if not matches:
            continue
        for m in matches:
            init_c = m.group('init').lower()
            last_c = _norm_last_token(m.group('last'))
            if init_c and last_c:
                results.append((init_c, last_c))
            if len(results) >= 2:
                break
        if results:
            break
    return results

class NflPbpWinProbExtractor:
    """Extract weekly NFL game timelines and play-level scoring events from DuckDB."""
    REQUIRED_TABLES: tuple[str, ...] = ('games', 'pbp_plays', 'players_season')

    @staticmethod
    def _build_pro_schedule_kickoff_index(pro_teams: list[dict[str, Any]] | None, week: int) -> dict[tuple[int, int], float]:
        idx: dict[tuple[int, int], float] = {}
        if not pro_teams:
            return idx
        wk_key = str(int(week))
        for team in pro_teams:
            by_sp = team.get('proGamesByScoringPeriod')
            if not isinstance(by_sp, dict):
                continue
            by_sp_dict = cast(dict[str, Any], by_sp)
            games_raw = by_sp_dict.get(wk_key)
            if not isinstance(games_raw, list):
                continue
            for g in cast(list[dict[str, Any]], games_raw):
                away_id = g.get('awayProTeamId')
                home_id = g.get('homeProTeamId')
                date_ms = g.get('date')
                if away_id and home_id and date_ms:
                    with contextlib.suppress(ValueError, TypeError):
                        idx[int(away_id), int(home_id)] = float(date_ms) / 1000.0
        return idx

    @classmethod
    def extract_week_pbp_from_conn(cls, conn: duckdb.DuckDBPyConnection, season: int, week: int, pro_teams: list[dict[str, Any]] | None=None) -> dict[str, Any] | None:
        """Extract weekly game timeline and plays using an open DuckDB connection."""
        watermark = SportDuckDbClient.read_sync_watermark(conn)
        sched_kickoffs = cls._build_pro_schedule_kickoff_index(pro_teams, week=week)
        gsis_to_espn: dict[str, int] = {}
        p_rows = conn.execute('\n            SELECT player_id, espn_id\n            FROM players_season\n            WHERE season <= ? AND player_id IS NOT NULL AND espn_id IS NOT NULL\n            ORDER BY season ASC\n            ', [int(season)]).fetchall()
        for gsis_raw, espn_raw in p_rows:
            gsis = str(gsis_raw).strip()
            try:
                espn_id = int(float(str(espn_raw).strip()))
            except (ValueError, TypeError):
                continue
            if gsis and espn_id > 0:
                gsis_to_espn[gsis] = espn_id
        g_rows = conn.execute("\n            SELECT game_id, game_date, gametime, weekday, away_team, home_team,\n                   away_score, home_score, is_completed\n            FROM games\n            WHERE season = ? AND week = ?\n              AND UPPER(COALESCE(game_type, season_type, 'REG')) IN (\n                  'REG', 'REGULAR SEASON', 'POST', 'POSTSEASON',\n                  'WC', 'DIV', 'CON', 'SB'\n              )\n            ORDER BY game_date ASC, gametime ASC, game_id ASC\n            ", [int(season), int(week)]).fetchall()
        games_meta: dict[str, dict[str, Any]] = {}
        for gid, gdate, gtime, wday, away_abbr, home_abbr, away_sc, home_sc, is_comp in g_rows:
            game_id = str(gid or '').strip()
            away_tid = resolve_nfl_pro_team_id(away_abbr)
            home_tid = resolve_nfl_pro_team_id(home_abbr)
            if not game_id or not away_tid or (not home_tid):
                continue
            kickoff_ts = sched_kickoffs.get((away_tid, home_tid), _parse_kickoff_epoch(gdate, gtime))
            games_meta[game_id] = {'game_id': game_id, 'away_pro_tid': away_tid, 'home_pro_tid': home_tid, 'away_abbrev': get_nfl_pro_team_abbrev(away_tid), 'home_abbrev': get_nfl_pro_team_abbrev(home_tid), 'kickoff_ts': kickoff_ts, 'end_ts': kickoff_ts + 193.0 * 60.0, 'weekday': str(wday or ''), 'away_score': away_sc, 'home_score': home_sc, 'is_completed': bool(is_comp) if is_comp is not None else away_sc is not None, 'has_pbp': False}
        pbp_cols = {str(r[0]) for r in conn.execute('DESCRIBE pbp_plays').fetchall()}
        pos_sc_expr = 'posteam_score' if 'posteam_score' in pbp_cols else 'NULL'
        def_sc_expr = 'defteam_score' if 'defteam_score' in pbp_cols else 'NULL'
        kick_name_expr = 'kicker_player_name' if 'kicker_player_name' in pbp_cols else 'NULL'
        play_rows = conn.execute(f'\n            SELECT\n                game_id,\n                play_id,\n                game_date,\n                away_team,\n                home_team,\n                posteam,\n                defteam,\n                qtr,\n                game_seconds_remaining,\n                play_type,\n                play_desc,\n                yards_gained,\n                complete_pass,\n                sack,\n                qb_scramble,\n                interception,\n                fumble,\n                fumble_lost,\n                touchdown,\n                pass_touchdown,\n                rush_touchdown,\n                two_point_attempt,\n                {pos_sc_expr},\n                {def_sc_expr},\n                passer_player_id,\n                passer_player_name,\n                rusher_player_id,\n                rusher_player_name,\n                receiver_player_id,\n                receiver_player_name,\n                sack_player_name,\n                half_sack_1_player_name,\n                half_sack_2_player_name,\n                interception_player_name,\n                fumble_recovery_1_player_name,\n                fumble_recovery_1_team,\n                {kick_name_expr}\n            FROM pbp_plays\n            WHERE season = ? AND week = ?\n            ORDER BY game_id ASC, play_id ASC\n            ', [int(season), int(week)]).fetchall()
        if not play_rows:
            return None
        raw_by_game: dict[str, list[tuple[Any, ...]]] = {}
        for row in play_rows:
            gid = str(row[0] or '').strip()
            if gid:
                raw_by_game.setdefault(gid, []).append(row)
        for gid, rows in raw_by_game.items():
            if gid not in games_meta:
                first = rows[0]
                away_tid = resolve_nfl_pro_team_id(first[3])
                home_tid = resolve_nfl_pro_team_id(first[4])
                if not away_tid or not home_tid:
                    continue
                kickoff_ts = sched_kickoffs.get((away_tid, home_tid), _parse_kickoff_epoch(first[2], '13:00'))
                games_meta[gid] = {'game_id': gid, 'away_pro_tid': away_tid, 'home_pro_tid': home_tid, 'away_abbrev': get_nfl_pro_team_abbrev(away_tid), 'home_abbrev': get_nfl_pro_team_abbrev(home_tid), 'kickoff_ts': kickoff_ts, 'end_ts': kickoff_ts + 193.0 * 60.0, 'weekday': '', 'away_score': None, 'home_score': None, 'is_completed': True, 'has_pbp': False}
        existing_pairs = {(int(gm['away_pro_tid']), int(gm['home_pro_tid'])) for gm in games_meta.values()}
        for (away_tid, home_tid), k_ts in sched_kickoffs.items():
            if (away_tid, home_tid) not in existing_pairs:
                away_ab = get_nfl_pro_team_abbrev(away_tid)
                home_ab = get_nfl_pro_team_abbrev(home_tid)
                syn_gid = f'{int(season)}_{int(week):02d}_{away_ab}_{home_ab}'
                games_meta[syn_gid] = {'game_id': syn_gid, 'away_pro_tid': away_tid, 'home_pro_tid': home_tid, 'away_abbrev': away_ab, 'home_abbrev': home_ab, 'kickoff_ts': k_ts, 'end_ts': k_ts + 193.0 * 60.0, 'weekday': '', 'away_score': None, 'home_score': None, 'is_completed': False, 'has_pbp': False}
        plays_out: list[dict[str, Any]] = []
        for gid, rows in raw_by_game.items():
            gmeta = games_meta.get(gid)
            if not gmeta:
                continue
            kickoff_ts = float(gmeta['kickoff_ts'])
            total_n = len(rows)
            max_wall_ts = kickoff_ts
            cum_off_yds: dict[int, float] = {int(gmeta['away_pro_tid']): 0.0, int(gmeta['home_pro_tid']): 0.0}
            team_live_pts: dict[int, float] = {int(gmeta['away_pro_tid']): 0.0, int(gmeta['home_pro_tid']): 0.0}
            for idx, r in enumerate(rows):
                _gid, play_id, _gdate, _away_t, _home_t, posteam, defteam, qtr_raw, g_sec_rem, play_type_raw, play_desc_raw, yards_raw, complete_pass, sack, qb_scramble, interception, fumble, fumble_lost, touchdown, pass_td, rush_td, two_pt, pos_score_before, def_score_before, passer_gsis, passer_name, rusher_gsis, rusher_name, receiver_gsis, receiver_name, sacker_name, half_sack_1, half_sack_2, int_player, fumble_recoverer, fumble_recover_team, kicker_name = r
                ptype = str(play_type_raw or '').strip().lower()
                if ptype in ('', 'no_play'):
                    continue
                pos_tid = resolve_nfl_pro_team_id(posteam)
                def_tid = resolve_nfl_pro_team_id(defteam)
                if not pos_tid or not def_tid:
                    continue
                qtr = int(qtr_raw or 1)
                sec_rem = float(g_sec_rem) if g_sec_rem is not None else None
                wall_ts = kickoff_ts + _estimate_play_wall_offset_sec(qtr=qtr, game_seconds_remaining=sec_rem, play_idx=idx, total_plays=total_n)
                if wall_ts > max_wall_ts:
                    max_wall_ts = wall_ts
                progress = _compute_game_progress(qtr=qtr, game_seconds_remaining=sec_rem)
                desc = str(play_desc_raw or '').strip()
                desc_upper = desc.upper()
                yds = float(yards_raw or 0.0)
                if pos_score_before is not None:
                    team_live_pts[pos_tid] = max(team_live_pts.get(pos_tid, 0.0), float(pos_score_before))
                if def_score_before is not None:
                    team_live_pts[def_tid] = max(team_live_pts.get(def_tid, 0.0), float(def_score_before))
                if ptype in ('pass', 'run') and (not bool(two_pt)):
                    cum_off_yds[pos_tid] = cum_off_yds.get(pos_tid, 0.0) + yds
                fg_good = False
                fg_dist = 35
                xp_good = False
                if ptype == 'field_goal':
                    m_fg = FG_DIST_RE.search(desc)
                    fg_dist = int(m_fg.group(1)) if m_fg else 35
                    fg_good = 'IS GOOD' in desc_upper and 'NO GOOD' not in desc_upper
                elif ptype == 'extra_point':
                    xp_good = 'IS GOOD' in desc_upper and 'NO GOOD' not in desc_upper
                two_pt_good = bool(two_pt) and 'SUCCEEDS' in desc_upper
                is_safety = 'SAFETY' in desc_upper and '1-POINT' not in desc_upper
                is_off_td = bool(pass_td) or bool(rush_td)
                is_def_or_ret_td = bool(touchdown) and (not is_off_td)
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
                ev: dict[str, Any] = {'game_id': gid, 'play_id': int(play_id or idx), 'wall_ts': round(wall_ts, 2), 'qtr': qtr, 'progress': round(progress, 5), 'pos_tid': pos_tid, 'def_tid': def_tid, 'ptype': ptype, 'yards': yds, 'pos_cum_yds': round(cum_off_yds.get(pos_tid, 0.0), 1), 'pos_live_pts': round(team_live_pts.get(pos_tid, 0.0), 1), 'def_live_pts': round(team_live_pts.get(def_tid, 0.0), 1), 'passer_espn': gsis_to_espn.get(str(passer_gsis or '').strip()), 'passer_name': str(passer_name or ''), 'rusher_espn': gsis_to_espn.get(str(rusher_gsis or '').strip()), 'rusher_name': str(rusher_name or ''), 'receiver_espn': gsis_to_espn.get(str(receiver_gsis or '').strip()), 'receiver_name': str(receiver_name or ''),
                        'sack_player': str(sacker_name or ''), 'half_sacks': [str(half_sack_1 or ''), str(half_sack_2 or '')],
                        'int_player': str(int_player or ''), 'fumble_recoverer': str(fumble_recoverer or ''), 'fumble_recover_team': str(fumble_recover_team or ''), 'kicker_name': str(kicker_name or ''),
                        'def_team': get_nfl_pro_team_abbrev(def_tid), 'comp': bool(complete_pass), 'sack': bool(sack), 'scramble': bool(qb_scramble), 'int': bool(interception), 'fumble': bool(fumble), 'fumble_lost': bool(fumble_lost), 'td': bool(touchdown), 'pass_td': bool(pass_td), 'rush_td': bool(rush_td), 'two_pt': bool(two_pt), 'two_pt_good': two_pt_good, 'safety': is_safety, 'blocked': 'BLOCKED' in desc_upper, 'fg_dist': fg_dist, 'fg_good': fg_good, 'xp_good': xp_good}
                if ev['int']:
                    m_int = INT_BY_RE.search(desc)
                    if m_int:
                        ev['int_def'] = (m_int.group('init').lower(), _norm_last_token(m_int.group('last')))
                if ev['fumble']:
                    m_ff = FUMBLE_FF_RE.search(desc)
                    if m_ff:
                        ev['ff_def'] = (m_ff.group('init').lower(), _norm_last_token(m_ff.group('last')))
                    m_fr = RECOVERED_BY_RE.search(desc)
                    if m_fr:
                        rec_tid = resolve_nfl_pro_team_id(m_fr.group('team'))
                        if rec_tid == def_tid:
                            ev['fr_def'] = (m_fr.group('init').lower(), _norm_last_token(m_fr.group('last')))
                desc_without_ff = FUMBLE_FF_RE.sub('', desc)
                tacklers = _extract_tackle_tokens(desc_without_ff)
                if tacklers:
                    ev['def_tokens'] = tacklers
                plays_out.append(ev)
            gmeta['end_ts'] = round(max_wall_ts + 25.0, 2)
            gmeta['has_pbp'] = True
        if not plays_out:
            return None
        plays_out.sort(key=lambda x: (x['wall_ts'], x['game_id'], x['play_id']))
        return {'season': int(season), 'week': int(week), 'watermark': watermark, 'games': games_meta, 'plays': plays_out}


# ===== Embedded source: evaluators/win_prob_evaluator.py =====
"""NFL Play-by-Play high-frequency win-probability curve & WPA key-play engine."""
logger = get_logger('NflWinProbEvaluator')
PT_TZ = ZoneInfo('America/Los_Angeles')
INACTIVE_INJURY_STATUSES: frozenset[str] = frozenset({'OUT', 'INJURY_RESERVE', 'IR', 'SUSPENSION', 'DOUBTFUL'})
DST_NAME_TO_ABBREV: dict[str, str] = {'falcons': 'ATL', 'bills': 'BUF', 'bears': 'CHI', 'bengals': 'CIN', 'browns': 'CLE', 'cowboys': 'DAL', 'broncos': 'DEN', 'lions': 'DET', 'packers': 'GB', 'titans': 'TEN', 'colts': 'IND', 'chiefs': 'KC', 'raiders': 'LV', 'rams': 'LAR', 'dolphins': 'MIA', 'vikings': 'MIN', 'patriots': 'NE', 'saints': 'NO', 'giants': 'NYG', 'jets': 'NYJ', 'eagles': 'PHI', 'cardinals': 'ARI', 'steelers': 'PIT', 'chargers': 'LAC', '49ers': 'SF', 'seahawks': 'SEA', 'buccaneers': 'TB', 'commanders': 'WSH', 'panthers': 'CAR', 'jaguars': 'JAX', 'ravens': 'BAL', 'texans': 'HOU'}
WEEKDAY_CN: dict[int, str] = {0: '周一', 1: '周二', 2: '周三', 3: '周四', 4: '周五', 5: '周六', 6: '周日'}
POS_SIGMA_PRIORS: dict[str, tuple[float, float]] = {'QB': (7.5, 0.3), 'RB': (6.2, 0.42), 'WR': (6.5, 0.46), 'TE': (5.2, 0.46), 'K': (3.8, 0.42), 'D/ST': (6.2, 0.38), 'LB': (4.8, 0.34), 'DL': (5.2, 0.48), 'DE': (5.2, 0.48), 'DT': (5.0, 0.48), 'DB': (5.0, 0.44), 'CB': (5.0, 0.45), 'S': (5.0, 0.43), 'DP': (5.0, 0.4)}

def _norm_cdf(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))

def _eval_dst_pts_bracket(pts_allowed: float, rules: dict[str, float]) -> float:
    if not any((k.startswith('D/ST ') and 'Pts Allowed' in k for k in rules)):
        return 0.0
    p = round(max(0.0, pts_allowed))
    if p == 0:
        return float(rules.get('D/ST 0 Pts Allowed', 0.0))
    if p <= 6:
        return float(rules.get('D/ST 1-6 Pts Allowed', 0.0))
    if p <= 13:
        return float(rules.get('D/ST 7-13 Pts Allowed', 0.0))
    if p <= 17:
        return float(rules.get('D/ST 14-17 Pts Allowed', 0.0))
    if p <= 27:
        return float(rules.get('D/ST 18-27 Pts Allowed', 0.0))
    if p <= 34:
        return float(rules.get('D/ST 28-34 Pts Allowed', 0.0))
    if p <= 45:
        return float(rules.get('D/ST 35-45 Pts Allowed', 0.0))
    return float(rules.get('D/ST 46+ Pts Allowed', 0.0))

def _eval_dst_yds_bracket(yds_allowed: float, rules: dict[str, float]) -> float:
    if not any((k.startswith('D/ST ') and 'Yds Allowed' in k for k in rules)):
        return 0.0
    y = max(0.0, yds_allowed)
    if y < 100:
        return float(rules.get('D/ST <100 Yds Allowed', 0.0))
    if y < 200:
        return float(rules.get('D/ST 100-199 Yds Allowed', 0.0))
    if y < 300:
        return float(rules.get('D/ST 200-299 Yds Allowed', 0.0))
    if y < 350:
        return float(rules.get('D/ST 300-349 Yds Allowed', 0.0))
    if y < 400:
        return float(rules.get('D/ST 350-399 Yds Allowed', 0.0))
    if y < 450:
        return float(rules.get('D/ST 400-449 Yds Allowed', 0.0))
    if y < 500:
        return float(rules.get('D/ST 450-499 Yds Allowed', 0.0))
    if y < 550:
        return float(rules.get('D/ST 500-549 Yds Allowed', 0.0))
    return float(rules.get('D/ST 550+ Yds Allowed', 0.0))

def _eval_dst_total_bracket(pts_allowed: float, yds_allowed: float, rules: dict[str, float]) -> float:
    return _eval_dst_pts_bracket(pts_allowed, rules) + _eval_dst_yds_bracket(yds_allowed, rules)

def _infer_starter_pro_tid(starter: dict[str, Any], pid_to_pro_tid: dict[int, int] | None=None) -> int | None:
    raw_tid = starter.get('pro_team_id')
    if raw_tid is not None:
        try:
            tid = int(raw_tid)
            if tid > 0:
                return tid
        except (ValueError, TypeError):
            pass
    pid = starter.get('id')
    if pid is not None:
        try:
            pid_int = int(pid)
            if pid_to_pro_tid and pid_int in pid_to_pro_tid:
                return pid_to_pro_tid[pid_int]
            if pid_int <= -16000:
                cand = abs(pid_int) - 16000
                if cand > 0:
                    return cand
        except (ValueError, TypeError):
            pass
    nm_low = str(starter.get('name') or '').lower()
    for mascot, abbr in DST_NAME_TO_ABBREV.items():
        if mascot in nm_low:
            return resolve_nfl_pro_team_id(abbr)
    return None

def _estimate_starter_sigma(starter: dict[str, Any], player_sigmas: dict[int, float] | None=None) -> float:
    pid = starter.get('id')
    if player_sigmas and pid is not None:
        try:
            custom = player_sigmas.get(int(pid))
            if custom is not None and custom > 1.0:
                return float(custom)
        except (ValueError, TypeError):
            pass
    pos = str(starter.get('position') or starter.get('slot') or 'FLEX').upper()
    floor_s, cv = POS_SIGMA_PRIORS.get(pos, (5.8, 0.42))
    proj = max(0.0, float(starter.get('proj') or 0.0))
    actual = float(starter.get('actual') or 0.0)
    if proj <= 0.0 and actual == 0.0 and (not starter.get('has_played')):
        return 0.5
    return max(floor_s, cv * max(proj, 6.0))

def _format_window_label(kickoff_ts: float) -> str:
    dt = datetime.fromtimestamp(kickoff_ts, tz=PT_TZ)
    wd = WEEKDAY_CN.get(dt.weekday(), f'{dt.month}/{dt.day}')
    hr = dt.hour
    if dt.weekday() == 6:
        if hr < 8:
            return '周日早欧战'
        if hr < 12:
            return '周日早场'
        if hr < 16:
            return '周日下午'
        return '周日夜赛'
    if hr >= 16:
        return f'{wd}夜赛'
    if hr < 12:
        return f'{wd}早场'
    return f'{wd}午场'

def _short_player_label(full_name: str) -> str:
    parts = [p for p in str(full_name or '').strip().split() if p]
    if not parts:
        return ''
    if 'D/ST' in full_name:
        return parts[0] + ' D/ST'
    if len(parts) == 1:
        return parts[0]
    last = parts[-2] if parts[-1] in {'Jr.', 'Sr.', 'II', 'III', 'IV'} and len(parts) >= 3 else parts[-1]
    return f'{parts[0][0]}.{last}'

def _def_player_label(raw_name: str) -> str:
    """nflverse 防守球员名常已是 A.Singleton 形式，避免二次缩写成 A.A.Singleton。"""
    text = str(raw_name or '').strip()
    if not text:
        return ''
    first = text.split()[0]
    return text if '.' in first else _short_player_label(text)

def _fantasy_impact_role(impact_label: str) -> str:
    """从本档 Fantasy 得分标签判定该球员角色，用于决定事件文案主语。

    统一规则（2026-12-09 用户确认）：哪名球员让本对局 Fantasy 得分发生变化，
    哪名球员就是事件主语。必须先判定防守标签，避免「传球破坏」误命中
    `'传球'` 而被归类为 `'passer'`。
    """
    text = str(impact_label or '')
    if any(
        k in text
        for k in (
            '单人擒抱',
            '联合擒抱',
            '传球破坏',
            '独享擒杀',
            '联合擒杀',
            '防守抄截',
            'Pick-6',
            '迫使掉球',
            '拾回掉球',
            '防守组',
            '安全分',
            '封盖踢球',
            '防守/特勤TD',
        )
    ):
        return 'defender'
    if any(k in text for k in ('传TD', '传球', '被擒杀', '2PT传成')):
        return 'passer'
    if any(k in text for k in ('接球', '接TD', '2PT接成')):
        return 'receiver'
    if any(k in text for k in ('冲球', '冲TD', '2PT冲成')):
        return 'rusher'
    if any(k in text for k in ('FG命中', 'FG偏出', 'PAT命中', 'PAT失手')):
        return 'kicker'
    return 'other'


def _format_defender_action_label(
    actor: str,
    impact_label: str,
    *,
    ptype: str = '',
    comp: bool = False,
    passer: str = '',
    receiver: str = '',
    rusher: str = '',
    yards: int = 0,
) -> str:
    """为 IDP / 防守组得分回合生成准确的防守事件文案。"""
    text = str(impact_label or '')
    carrier = (receiver or passer) if (ptype == 'pass' and comp) else (rusher or receiver or passer)
    if '传球破坏' in text:
        if receiver:
            return f'{actor} 破坏传球（目标 {receiver}）'
        if passer:
            return f'{actor} 破坏 {passer} 的传球'
        return f'{actor} 传球破坏'
    if '单人擒抱' in text:
        return f'{actor} 单人擒抱 {carrier}' if carrier else f'{actor} 单人擒抱'
    if '联合擒抱' in text:
        return f'{actor} 联合擒抱 {carrier}' if carrier else f'{actor} 联合擒抱'
    if '迫使掉球' in text:
        return f'{actor} 迫使 {carrier} 掉球' if carrier else f'{actor} 迫使掉球'
    if any(k in text for k in ('独享擒杀', '联合擒杀', '防守组擒杀')):
        return f'{actor} 擒杀 {passer}，损失 {abs(yards)} 码' if passer else f'{actor} 完成擒杀'
    if any(k in text for k in ('Pick-6', '防守抄截', '防守组抄截')):
        return f'{actor} 抄截 {passer} 的传球' if passer else f'{actor} 完成抄截'
    if any(k in text for k in ('拾回掉球', '防守组夺球')):
        return f'{actor} 拾回 {carrier} 的掉球' if carrier else f'{actor} 拾回掉球'
    if '安全分' in text:
        return f'{actor} 制造安全分'
    if '封盖踢球' in text:
        return f'{actor} 封盖踢球'
    return f'{actor} 防守关键回合'


def _build_td_jump_label(
    actor: str,
    role: str,
    actor_pts: float,
    impact_label: str,
    ev: dict[str, Any],
    *,
    passer_l: str = '',
    receiver_l: str = '',
    rusher_l: str = '',
) -> tuple[str, int]:
    """构建达阵回合的事件文案与正负符号（1 / -1）。"""
    yds = int(ev.get('yards') or 0)
    sign = 1 if actor_pts >= 0 else -1
    if ev.get('pass_td'):
        if role == 'receiver':
            return (f'{actor} 接球推进 {yds} 码达阵', 1)
        if role == 'passer':
            return (f'{actor} 传给 {receiver_l or "接球球员"}，{yds} 码达阵', 1)
        if role == 'defender':
            return (
                _format_defender_action_label(
                    actor,
                    impact_label,
                    ptype='pass',
                    comp=True,
                    passer=passer_l,
                    receiver=receiver_l,
                    rusher=rusher_l,
                    yards=yds,
                ),
                sign,
            )
        return (f'{actor} 参与 {yds} 码达阵', sign)
    if ev.get('rush_td'):
        if role == 'rusher':
            return (f'{actor} 冲球 {yds} 码达阵', 1)
        if role == 'defender':
            return (
                _format_defender_action_label(
                    actor,
                    impact_label,
                    ptype='run',
                    comp=False,
                    passer=passer_l,
                    receiver=receiver_l,
                    rusher=rusher_l,
                    yards=yds,
                ),
                sign,
            )
        return (f'{actor} 参与 {yds} 码冲球达阵', sign)
    if actor_pts < 0:
        if ev.get('int') or '被抄截' in impact_label:
            return (f'{actor} 传球被抄截回攻达阵', -1)
        if ev.get('fumble') or ev.get('fumble_lost') or '掉球' in impact_label:
            return (f'{actor} 掉球被回攻达阵', -1)
        return (f'{actor} 失误送出防守/特勤达阵', -1)
    if 'Pick-6' in impact_label:
        return (f'{actor} 抄截回攻达阵', 1)
    if '拾回掉球TD' in impact_label:
        return (f'{actor} 拾回掉球回攻达阵', 1)
    return (f'{actor} 防守/特勤达阵', 1)


def _build_non_td_jump_label(
    actor: str,
    role: str,
    impact_label: str,
    ev: dict[str, Any],
    *,
    named_def: str,
    def_short: str,
    passer_l: str,
    receiver_l: str,
    rusher_l: str,
    nfl_ev: str,
) -> str:
    """构建非达阵关键回合的事件文案，按 Fantasy 得分角色匹配动作模板。"""
    yds = int(ev.get('yards') or 0)
    ptype = str(ev.get('ptype') or '')
    if named_def and ev.get('int'):
        return f'{def_short} 抄截 {passer_l} 的传球'
    if named_def and ev.get('sack'):
        return f'{def_short} 擒杀 {passer_l}，损失 {abs(yds)} 码'
    if named_def and ev.get('fumble_lost'):
        return f'{def_short} 拾回 {rusher_l or passer_l or nfl_ev} 的掉球'
    if ev.get('int'):
        return f'{str(ev.get("def_team") or "NFL")} D/ST 抄截 {passer_l} 的传球'
    if ev.get('sack'):
        return f'{str(ev.get("def_team") or "NFL")} D/ST 擒杀 {passer_l}，损失 {abs(yds)} 码'
    if ev.get('fumble_lost'):
        return f'{str(ev.get("def_team") or "NFL")} D/ST 拾回 {rusher_l or passer_l or nfl_ev} 的掉球'
    if role == 'defender':
        return _format_defender_action_label(
            actor,
            impact_label,
            ptype=ptype,
            comp=bool(ev.get('comp')),
            passer=passer_l,
            receiver=receiver_l,
            rusher=rusher_l,
            yards=yds,
        )
    if ptype == 'pass':
        if role == 'receiver':
            return f'{actor} 接球推进 {yds} 码'
        if role == 'passer' and ev.get('comp'):
            return f'{actor} 传给 {receiver_l or "接球球员"}，推进 {yds} 码'
        if role == 'passer':
            target = f'，目标 {receiver_l}' if receiver_l else ''
            return f'{actor} 传球未完成{target}'
        if '掉球' in impact_label:
            return f'{actor} 掉球失误'
        return f'{actor} 关键回合（传球）'
    if ptype == 'run':
        if role == 'rusher':
            return f'{actor} 冲球 {yds} 码'
        if '掉球' in impact_label:
            return f'{actor} 冲球掉球'
        return f'{actor} 关键回合（冲球）'
    if ptype == 'field_goal' and ev.get('fg_good'):
        kicker_l = _def_player_label(str(ev.get('kicker_name') or ''))
        return f'{actor or kicker_l or nfl_ev} 命中 {int(ev.get("fg_dist") or 0)} 码射门'
    if ptype == 'field_goal' and role == 'kicker':
        return f'{actor} {int(ev.get("fg_dist") or 0)} 码射门偏出'
    return f'{actor} 关键回合（{ptype or "未知"}）'

class NflWinProbEvaluator:
    """Compute high-frequency NFL matchup win-probability curves from PBP."""
    ESPN_TEAM_REM_CV: float = 0.49
    CACHE_SCHEMA_VERSION: int = 3

    @classmethod
    def build_week_wp_trends(cls, matchups: list[dict[str, Any]], scoring_rules: dict[str, float] | None, week_pbp: dict[str, Any] | None, parsed_teams: list[dict[str, Any]] | None=None, pregame_proj_map: dict[int, float] | None=None, player_sigmas: dict[int, float] | None=None) -> dict[str, Any] | None:
        """Build per-matchup WP curves, key plays, and league Top 10 WPA plays."""
        if not matchups or not week_pbp:
            return None
        games_meta = cast(dict[str, dict[str, Any]], week_pbp.get('games') or {})
        plays = cast(list[dict[str, Any]], week_pbp.get('plays') or [])
        if not games_meta or not plays:
            return None
        pid_to_pro_tid: dict[int, int] = {}
        if parsed_teams:
            for t in parsed_teams:
                combined = list(t.get('starters') or []) + list(t.get('bench') or [])
                for p in combined:
                    pid_raw = p.get('id')
                    ptid_raw = p.get('pro_team_id')
                    if pid_raw is not None and ptid_raw:
                        with contextlib.suppress(ValueError, TypeError):
                            pid_to_pro_tid[int(pid_raw)] = int(ptid_raw)
        rules = scoring_rules or {}
        windows = cls._cluster_slate_windows(games_meta)
        if not windows:
            return None
        team_to_game: dict[int, str] = {}
        pending_team_to_game: dict[int, str] = {}
        opponent_pro_tid: dict[int, int] = {}
        for gid, gm in games_meta.items():
            a_tid = int(gm['away_pro_tid'])
            h_tid = int(gm['home_pro_tid'])
            if gm.get('has_pbp'):
                team_to_game[a_tid] = gid
                team_to_game[h_tid] = gid
                opponent_pro_tid[a_tid] = h_tid
                opponent_pro_tid[h_tid] = a_tid
            elif not gm.get('is_completed'):
                pending_team_to_game[a_tid] = gid
                pending_team_to_game[h_tid] = gid
        pending_pro_tids = set(pending_team_to_game.keys())
        all_starters_by_key: dict[str, dict[str, Any]] = {}
        matchup_rosters: dict[str, dict[str, list[dict[str, Any]]]] = {}
        for m in matchups:
            mid_str = str(m.get('matchup_id'))
            a_list, h_list = cls._extract_matchup_starters(m, pid_to_pro_tid=pid_to_pro_tid, pregame_proj_map=pregame_proj_map, player_sigmas=player_sigmas, pending_pro_tids=pending_pro_tids)
            matchup_rosters[mid_str] = {'away': a_list, 'home': h_list}
            for s in a_list + h_list:
                all_starters_by_key[s['uid']] = s
        play_impacts, final_event_totals, final_opp_allowed = cls._score_plays_for_starters(plays=plays, starters_by_uid=all_starters_by_key, team_to_game=team_to_game, opponent_pro_tid=opponent_pro_tid, rules=rules)
        out_matchups: dict[str, dict[str, Any]] = {}
        league_swings: list[dict[str, Any]] = []
        for m in matchups:
            mid_str = str(m.get('matchup_id'))
            rosters = matchup_rosters.get(mid_str)
            if not rosters:
                continue
            chart_data = cls._simulate_single_matchup(matchup=m, away_starters=rosters['away'], home_starters=rosters['home'], games_meta=games_meta, team_to_game=team_to_game, pending_team_to_game=pending_team_to_game, opponent_pro_tid=opponent_pro_tid, windows=windows, plays=plays, play_impacts=play_impacts, final_event_totals=final_event_totals, final_opp_allowed=final_opp_allowed, rules=rules)
            if chart_data:
                raw_cands = cast(list[dict[str, Any]], chart_data.pop('top_candidates', []) or [])
                away_abbr = str(m.get('away_abbr') or 'AWAY')
                home_abbr = str(m.get('home_abbr') or 'HOME')
                away_name = str(m.get('away_name') or away_abbr)
                home_name = str(m.get('home_name') or home_abbr)
                away_logo = str(m.get('away_logo') or '')
                home_logo = str(m.get('home_logo') or '')
                for cand in raw_cands:
                    actor_side = str(cand.get('actor_side') or cand.get('beneficiary') or 'away')
                    prev_awp = float(cand.get('prev_away_wp', float(cand['away_wp']) - float(cand['delta_wp'])))
                    cur_awp = float(cand['away_wp'])
                    d_awp = float(cand['delta_wp'])
                    if actor_side == 'away':
                        actor_name, actor_abbr, actor_logo = (away_name, away_abbr, away_logo)
                        opp_name, opp_abbr = (home_name, home_abbr)
                        wp_before = round(prev_awp, 4)
                        wp_after = round(cur_awp, 4)
                        actor_d_wp = round(d_awp, 4)
                    else:
                        actor_name, actor_abbr, actor_logo = (home_name, home_abbr, home_logo)
                        opp_name, opp_abbr = (away_name, away_abbr)
                        wp_before = round(1.0 - prev_awp, 4)
                        wp_after = round(1.0 - cur_awp, 4)
                        actor_d_wp = round(-d_awp, 4)
                    league_swings.append({'matchup_id': m.get('matchup_id'), 'actor_side': actor_side, 'actor_team_name': actor_name, 'actor_team_abbr': actor_abbr, 'actor_team_logo': actor_logo, 'opp_team_name': opp_name, 'opp_team_abbr': opp_abbr, 'win_short': cand.get('win_short', ''), 'nfl_game': cand.get('nfl_game', ''), 'label': cand.get('label', ''), 'pts': float(cand.get('pts') or 0.0), 'actor_wp_before': wp_before, 'actor_wp_after': wp_after, 'actor_delta_wp': actor_d_wp})
                out_matchups[mid_str] = chart_data
        if not out_matchups:
            return None
        league_swings.sort(key=lambda item: (abs(float(item['actor_delta_wp'])), abs(float(item['pts']))), reverse=True)
        top_plays = league_swings[:10]
        return {'schema_version': cls.CACHE_SCHEMA_VERSION, 'season': week_pbp.get('season'), 'week': week_pbp.get('week'), 'watermark': week_pbp.get('watermark'), 'matchups': out_matchups, 'top_plays': top_plays}

    @staticmethod
    def _cluster_slate_windows(games_meta: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        valid_games = sorted((gm for gm in games_meta.values() if gm.get('has_pbp') or not gm.get('is_completed')), key=lambda g: (float(g['kickoff_ts']), str(g['game_id'])))
        if not valid_games:
            return []
        clusters: list[dict[str, Any]] = []
        for gm in valid_games:
            k_ts = float(gm['kickoff_ts'])
            e_ts = float(gm['end_ts'])
            has_p = bool(gm.get('has_pbp'))
            if clusters and k_ts - float(clusters[-1]['first_kickoff_ts']) <= 4500.0:
                clusters[-1]['end_ts'] = max(float(clusters[-1]['end_ts']), e_ts)
                cast(list[str], clusters[-1]['game_ids']).append(str(gm['game_id']))
                clusters[-1]['has_pbp'] = bool(clusters[-1]['has_pbp']) or has_p
            else:
                clusters.append({'start_ts': k_ts, 'first_kickoff_ts': k_ts, 'end_ts': e_ts, 'label': _format_window_label(k_ts), 'game_ids': [str(gm['game_id'])], 'has_pbp': has_p})
        seen_labels: dict[str, int] = {}
        for c in clusters:
            lbl = str(c['label'])
            seen_labels[lbl] = seen_labels.get(lbl, 0) + 1
        if any((cnt > 1 for cnt in seen_labels.values())):
            idx_tracker: dict[str, int] = {}
            for c in clusters:
                lbl = str(c['label'])
                if seen_labels[lbl] > 1:
                    idx_tracker[lbl] = idx_tracker.get(lbl, 0) + 1
                    c['label'] = f'{lbl}{idx_tracker[lbl]}'
        return clusters

    @staticmethod
    def _extract_matchup_starters(m: dict[str, Any], pid_to_pro_tid: dict[int, int], pregame_proj_map: dict[int, float] | None, player_sigmas: dict[int, float] | None, pending_pro_tids: set[int] | None=None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        away_raw: list[tuple[int, dict[str, Any]]] = []
        home_raw: list[tuple[int, dict[str, Any]]] = []
        for idx, duel in enumerate(cast(list[dict[str, Any]], m.get('duels') or [])):
            pa = duel.get('away_player')
            ph = duel.get('home_player')
            if isinstance(pa, dict):
                away_raw.append((idx, cast(dict[str, Any], pa)))
            if isinstance(ph, dict):
                home_raw.append((idx, cast(dict[str, Any], ph)))

        def _build_side(items: list[tuple[int, dict[str, Any]]], side_prefix: str, team_pregame_total: float, team_actual_total: float) -> list[dict[str, Any]]:
            built: list[dict[str, Any]] = []
            for slot_idx, p in items:
                pid = p.get('id')
                pid_int: int | None = None
                if pid is not None:
                    try:
                        pid_int = int(pid)
                    except (ValueError, TypeError):
                        pid_int = None
                proj = float(p.get('proj') or 0.0)
                if proj <= 0.0 and pid_int is not None and pregame_proj_map and (pid_int in pregame_proj_map):
                    proj = float(pregame_proj_map[pid_int])
                actual = float(p.get('actual') or 0.0)
                pos = str(p.get('position') or p.get('slot') or 'FLEX').upper()
                pro_tid = _infer_starter_pro_tid(p, pid_to_pro_tid=pid_to_pro_tid)
                uid = f'pid:{pid_int}' if pid_int is not None else f"{side_prefix}:{m.get('matchup_id')}:{slot_idx}:{p.get('name')}"
                built.append({'uid': uid, 'espn_id': pid_int, 'name': str(p.get('name') or 'Player'), 'slot': str(p.get('slot') or pos), 'position': pos, 'pro_tid': pro_tid, 'proj': max(0.0, proj), 'raw_actual': actual, 'actual': actual, 'has_played': bool(p.get('has_played')) or actual != 0.0, 'injury_status': str(p.get('injury_status') or 'ACTIVE').upper(), 'sigma': _estimate_starter_sigma(p, player_sigmas=player_sigmas), 'init_last': build_initial_last_key(str(p.get('name') or ''))})
            sum_proj = sum((float(x['proj']) for x in built))
            if team_pregame_total > 0.0 and sum_proj > 0.0:
                scale = team_pregame_total / sum_proj
                if 0.75 <= scale <= 1.35:
                    for x in built:
                        x['proj'] = round(float(x['proj']) * scale, 3)
            pend_set = pending_pro_tids or set()
            all_played = [x for x in built if x['has_played']]
            sum_act = sum((float(x['actual']) for x in all_played))
            act_gap = team_actual_total - sum_act
            if all_played and abs(act_gap) >= 0.05:
                adj_targets = [x for x in all_played if x.get('pro_tid') not in pend_set] or all_played
                per = act_gap / len(adj_targets)
                for x in adj_targets:
                    x['actual'] = round(float(x['actual']) + per, 4)
            return built
        away_list = _build_side(away_raw, 'A', float(m.get('away_pregame_proj') or 0.0), float(m.get('away_actual') or 0.0))
        home_list = _build_side(home_raw, 'H', float(m.get('home_pregame_proj') or 0.0), float(m.get('home_actual') or 0.0))
        return (away_list, home_list)

    @staticmethod
    def _score_plays_for_starters(plays: list[dict[str, Any]], starters_by_uid: dict[str, dict[str, Any]], team_to_game: dict[int, str], opponent_pro_tid: dict[int, int], rules: dict[str, float]) -> tuple[list[list[tuple[str, float, str]]], dict[str, float], dict[int, tuple[float, float]]]:
        """Score all PBP plays for active fantasy starters and track D/ST allowed."""
        pass_yd_w = float(rules.get('Pass Yds', 0.04))
        pass_td_w = float(rules.get('Pass TD', 4.0))
        pass_400_w = float(rules.get('Pass 400+ Bonus', 0.0))
        pass_2pt_w = float(rules.get('Pass 2PT', 2.0))
        pass_int_w = float(rules.get('Pass INT', -2.0))
        qb_sack_w = float(rules.get('QB Sacked', 0.0))
        rush_yd_rb_w = float(rules.get('Rush Yds (RB)', rules.get('Rush Yds', 0.1)))
        rush_yd_oth_w = float(rules.get('Rush Yds (Other)', rules.get('Rush Yds', 0.1)))
        rush_td_w = float(rules.get('Rush TD', 6.0))
        rush_2pt_w = float(rules.get('Rush 2PT', 2.0))
        rec_yd_w = float(rules.get('Rec Yds', 0.1))
        rec_td_w = float(rules.get('Rec TD', 6.0))
        rec_2pt_w = float(rules.get('Rec 2PT', 2.0))
        ppr_w = float(rules.get('Reception (PPR)', 1.0))
        rec_200_w = float(rules.get('Rec 200+ Bonus', 0.0))
        fum_w = float(rules.get('Fumble', 0.0))
        fum_lost_w = float(rules.get('Fumble Lost', -2.0))
        pat_made_w = float(rules.get('PAT Made', 1.0))
        pat_miss_w = float(rules.get('PAT Missed', -1.0))
        fg_miss_w = float(rules.get('FG Missed', -1.0))
        fg_0_39_w = float(rules.get('FG Made (0-39 yds)', 3.0))
        fg_40_49_w = float(rules.get('FG Made (40-49 yds)', 4.0))
        fg_50_59_w = float(rules.get('FG Made (50-59 yds)', 5.0))
        fg_60_w = float(rules.get('FG Made (60+ yds)', 5.0))
        solo_tkl_w = float(rules.get('Solo Tackles', 1.0)) + float(rules.get('Total Tackles', 0.0))
        ast_tkl_w = float(rules.get('Assisted Tackles', 0.5)) + float(rules.get('Total Tackles', 0.0))
        idp_sack_w = float(rules.get('Sacks', 2.0))
        idp_pd_w = float(rules.get('Passes Defended', 1.0))
        idp_int_w = float(rules.get('Def INT', 3.0))
        idp_ff_w = float(rules.get('Forced Fumble', 2.0))
        idp_fr_w = float(rules.get('Fumble Rec', 2.0))
        idp_td_w = float(rules.get('INT Return TD', 6.0))
        dst_sack_w = float(rules.get('D/ST Sacks', rules.get('Sacks', 1.0)))
        dst_int_w = float(rules.get('D/ST Def INT', 2.0))
        dst_ff_w = float(rules.get('D/ST Forced Fumble', 0.0))
        dst_fr_w = float(rules.get('D/ST Fumble Rec', 2.0))
        dst_saf_w = float(rules.get('D/ST Safety', rules.get('Safety', 2.0)))
        dst_blk_w = float(rules.get('D/ST Blocked Kick', 2.0))
        dst_td_w = float(rules.get('INT Return TD', 6.0))
        by_espn: dict[int, list[str]] = {}
        k_by_team: dict[int, list[str]] = {}
        dst_by_team: dict[int, list[str]] = {}
        idp_lookup: dict[tuple[int, str, str], list[str]] = {}
        off_lookup: dict[tuple[int, str, str], list[str]] = {}
        idp_positions = {'DL', 'DE', 'DT', 'LB', 'DB', 'CB', 'S', 'DP'}
        for uid, s in starters_by_uid.items():
            eid = s.get('espn_id')
            pos = str(s['position'])
            slot = str(s.get('slot') or pos).upper()
            ptid_raw = s.get('pro_tid')
            ptid = int(ptid_raw) if ptid_raw is not None else None
            if eid is not None:
                by_espn.setdefault(int(eid), []).append(uid)
            if ptid and ptid in team_to_game:
                if pos == 'K':
                    k_by_team.setdefault(ptid, []).append(uid)
                elif pos == 'D/ST':
                    dst_by_team.setdefault(ptid, []).append(uid)
                else:
                    init_last = cast(tuple[str, str] | None, s.get('init_last'))
                    if (pos in idp_positions or slot in idp_positions) and init_last:
                        idp_lookup.setdefault((ptid, init_last[0], init_last[1]), []).append(uid)
                    if pos not in idp_positions and init_last:
                        off_lookup.setdefault((ptid, init_last[0], init_last[1]), []).append(uid)
        cum_pass_yds: dict[str, float] = {}
        cum_rec_yds: dict[str, float] = {}
        got_pass_400: set[str] = set()
        got_rec_200: set[str] = set()
        totals: dict[str, float] = dict.fromkeys(starters_by_uid, 0.0)
        impacts_per_play: list[list[tuple[str, float, str]]] = []
        opp_allowed_tracker: dict[int, tuple[float, float]] = {tid: (0.0, 0.0) for tid in opponent_pro_tid}

        def _resolve_off_uids(espn_id: int | None, raw_name: str, team_tid: int) -> list[str]:
            if espn_id is not None and espn_id in by_espn:
                return by_espn[espn_id]
            il = build_initial_last_key(raw_name.replace('.', '. '))
            if il and (team_tid, il[0], il[1]) in off_lookup:
                return off_lookup[team_tid, il[0], il[1]]
            return []

        def _record_delta(deltas: dict[str, tuple[float, str]], uid_list: list[str], pts: float, label: str, priority: bool=False) -> None:
            if abs(pts) < 1e-06 or not uid_list:
                return
            for u in uid_list:
                prev_pts, prev_lbl = deltas.get(u, (0.0, ''))
                if label and (priority or not prev_lbl or (abs(pts) >= abs(prev_pts) and 'TD' not in prev_lbl)):
                    new_lbl = label
                else:
                    new_lbl = prev_lbl
                deltas[u] = (prev_pts + pts, new_lbl)
        for ev in plays:
            ptype = str(ev['ptype'])
            pos_tid = int(ev['pos_tid'])
            def_tid = int(ev['def_tid'])
            yds = float(ev['yards'])
            qtr = int(ev['qtr'])
            q_lbl = 'OT' if qtr >= 5 else f'Q{qtr}'
            prev_pa, prev_ya = opp_allowed_tracker.get(def_tid, (0.0, 0.0))
            new_pa = max(prev_pa, float(ev.get('pos_live_pts', prev_pa)))
            new_ya = max(prev_ya, float(ev.get('pos_cum_yds', prev_ya)))
            opp_allowed_tracker[def_tid] = (new_pa, new_ya)
            if pos_tid in opp_allowed_tracker:
                p_pa, p_ya = opp_allowed_tracker[pos_tid]
                opp_allowed_tracker[pos_tid] = (max(p_pa, float(ev.get('def_live_pts', p_pa))), p_ya)
            play_deltas: dict[str, tuple[float, str]] = {}

            def _add(uid_list: list[str], pts: float, label: str, priority: bool=False, _d: dict[str, tuple[float, str]]=play_deltas) -> None:
                _record_delta(_d, uid_list, pts, label, priority=priority)
            if ptype in ('pass', 'run'):
                passer_uids = _resolve_off_uids(ev.get('passer_espn'), str(ev.get('passer_name', '')), pos_tid)
                rusher_uids = _resolve_off_uids(ev.get('rusher_espn'), str(ev.get('rusher_name', '')), pos_tid)
                receiver_uids = _resolve_off_uids(ev.get('receiver_espn'), str(ev.get('receiver_name', '')), pos_tid)
                if ev['two_pt']:
                    if ev['two_pt_good']:
                        if ptype == 'pass':
                            _add(passer_uids, pass_2pt_w, f'{q_lbl} 2PT传成')
                            _add(receiver_uids, rec_2pt_w, f'{q_lbl} 2PT接成')
                        else:
                            _add(rusher_uids, rush_2pt_w, f'{q_lbl} 2PT冲成')
                else:
                    if ptype == 'pass':
                        if ev['sack']:
                            _add(passer_uids, qb_sack_w, f'{q_lbl} 被擒杀')
                        elif ev['comp']:
                            _add(passer_uids, yds * pass_yd_w, f'{q_lbl} {int(yds)}码传球')
                            for u in passer_uids:
                                cum_pass_yds[u] = cum_pass_yds.get(u, 0.0) + yds
                                if pass_400_w > 0 and u not in got_pass_400 and (cum_pass_yds[u] >= 400.0):
                                    got_pass_400.add(u)
                                    _add([u], pass_400_w, f'{q_lbl} 400+传球奖', priority=True)
                            _add(receiver_uids, ppr_w + yds * rec_yd_w, f'{q_lbl} {int(yds)}码接球')
                            for u in receiver_uids:
                                cum_rec_yds[u] = cum_rec_yds.get(u, 0.0) + yds
                                if rec_200_w > 0 and u not in got_rec_200 and (cum_rec_yds[u] >= 200.0):
                                    got_rec_200.add(u)
                                    _add([u], rec_200_w, f'{q_lbl} 200+接球奖', priority=True)
                            if ev['pass_td']:
                                _add(passer_uids, pass_td_w, f'{q_lbl} {int(yds)}码传TD', priority=True)
                                _add(receiver_uids, rec_td_w, f'{q_lbl} {int(yds)}码接TD', priority=True)
                        if ev['int']:
                            _add(passer_uids, pass_int_w, f'{q_lbl} 传球被抄截', priority=True)
                    if ptype == 'run' or ev['scramble']:
                        eff_runners = rusher_uids or (passer_uids if ev['scramble'] else [])
                        for u in eff_runners:
                            pos_u = starters_by_uid[u]['position']
                            rw = rush_yd_rb_w if pos_u == 'RB' else rush_yd_oth_w
                            _add([u], yds * rw, f'{q_lbl} {int(yds)}码冲球')
                        if ev['rush_td']:
                            _add(eff_runners, rush_td_w, f'{q_lbl} {int(yds)}码冲TD', priority=True)
                    if ev['fumble'] or ev['fumble_lost']:
                        carrier_uids = receiver_uids if ptype == 'pass' and ev['comp'] and receiver_uids else rusher_uids or passer_uids
                        f_pen = (fum_w if ev['fumble'] else 0.0) + (fum_lost_w if ev['fumble_lost'] else 0.0)
                        _add(carrier_uids, f_pen, f'{q_lbl} 掉球失误')
            elif ptype == 'field_goal':
                k_uids = k_by_team.get(pos_tid, [])
                dist = int(ev.get('fg_dist') or 35)
                if ev.get('fg_good'):
                    if dist >= 60:
                        fg_pts = fg_60_w
                    elif dist >= 50:
                        fg_pts = fg_50_59_w
                    elif dist >= 40:
                        fg_pts = fg_40_49_w
                    else:
                        fg_pts = fg_0_39_w
                    _add(k_uids, fg_pts, f'{q_lbl} {dist}码FG命中')
                else:
                    _add(k_uids, fg_miss_w, f'{q_lbl} {dist}码FG偏出')
            elif ptype == 'extra_point':
                k_uids = k_by_team.get(pos_tid, [])
                if ev.get('xp_good'):
                    _add(k_uids, pat_made_w, f'{q_lbl} PAT命中')
                else:
                    _add(k_uids, pat_miss_w, f'{q_lbl} PAT失手')
            def_tokens = cast(list[tuple[str, str]], ev.get('def_tokens') or [])
            if ev['int']:
                int_tok = cast(tuple[str, str] | None, ev.get('int_def'))
                if int_tok:
                    i_uids = idp_lookup.get((def_tid, int_tok[0], int_tok[1]), [])
                    is_def_td = ev['td'] and (not ev['pass_td']) and (not ev['rush_td'])
                    pts = idp_int_w + idp_pd_w + (idp_td_w if is_def_td else 0.0)
                    lbl = f'{q_lbl} Pick-6抄截TD' if pts > idp_int_w + idp_pd_w else f'{q_lbl} 防守抄截'
                    _add(i_uids, pts, lbl, priority=True)
            ff_tok = cast(tuple[str, str] | None, ev.get('ff_def'))
            if ff_tok:
                _add(idp_lookup.get((def_tid, ff_tok[0], ff_tok[1]), []), idp_ff_w, f'{q_lbl} 迫使掉球')
            fr_tok = cast(tuple[str, str] | None, ev.get('fr_def'))
            if fr_tok:
                is_def_td = ev['td'] and (not ev['pass_td']) and (not ev['rush_td'])
                fr_pts = idp_fr_w + (idp_td_w if is_def_td else 0.0)
                _add(idp_lookup.get((def_tid, fr_tok[0], fr_tok[1]), []), fr_pts, f'{q_lbl} 拾回掉球TD' if fr_pts > idp_fr_w else f'{q_lbl} 拾回掉球', priority=fr_pts > idp_fr_w)
            if def_tokens:
                if ev['sack']:
                    if len(def_tokens) == 1:
                        t0 = def_tokens[0]
                        _add(idp_lookup.get((def_tid, t0[0], t0[1]), []), idp_sack_w + solo_tkl_w, f'{q_lbl} 独享擒杀')
                    else:
                        for tk in def_tokens[:2]:
                            _add(idp_lookup.get((def_tid, tk[0], tk[1]), []), 0.5 * idp_sack_w + ast_tkl_w, f'{q_lbl} 联合擒杀')
                elif ptype == 'pass' and (not ev['comp']) and (not ev['int']):
                    for tk in def_tokens[:2]:
                        _add(idp_lookup.get((def_tid, tk[0], tk[1]), []), idp_pd_w, f'{q_lbl} 传球破坏')
                elif ptype in ('run', 'pass') and (ptype == 'run' or ev['comp']):
                    if len(def_tokens) == 1:
                        t0 = def_tokens[0]
                        _add(idp_lookup.get((def_tid, t0[0], t0[1]), []), solo_tkl_w, f'{q_lbl} 单人擒抱')
                    else:
                        for tk in def_tokens[:2]:
                            _add(idp_lookup.get((def_tid, tk[0], tk[1]), []), ast_tkl_w, f'{q_lbl} 联合擒抱')
            dst_uids = dst_by_team.get(def_tid, [])
            if dst_uids:
                d_pts = 0.0
                d_lbl = ''
                if ev['sack']:
                    d_pts += dst_sack_w
                    d_lbl = f'{q_lbl} 防守组擒杀'
                if ev['int']:
                    d_pts += dst_int_w
                    d_lbl = f'{q_lbl} 防守组抄截'
                if ev['fumble']:
                    d_pts += dst_ff_w
                if ev['fumble_lost']:
                    d_pts += dst_fr_w
                    d_lbl = d_lbl or f'{q_lbl} 防守组夺球'
                if ev['safety']:
                    d_pts += dst_saf_w
                    d_lbl = f'{q_lbl} 安全分'
                if ev['blocked']:
                    d_pts += dst_blk_w
                    d_lbl = f'{q_lbl} 封盖踢球'
                if ev['td'] and (not ev['pass_td']) and (not ev['rush_td']):
                    d_pts += dst_td_w
                    d_lbl = f'{q_lbl} 防守/特勤TD'
                _add(dst_uids, d_pts, d_lbl)
            play_list: list[tuple[str, float, str]] = []
            for u, (d_val, lbl) in play_deltas.items():
                totals[u] = totals.get(u, 0.0) + d_val
                p_short = _short_player_label(str(starters_by_uid[u]['name']))
                full_lbl = f'{p_short} {lbl}'.strip() if lbl else p_short
                play_list.append((u, d_val, full_lbl))
            impacts_per_play.append(play_list)
        return (impacts_per_play, totals, opp_allowed_tracker)

    @classmethod
    def _simulate_single_matchup(cls, matchup: dict[str, Any], away_starters: list[dict[str, Any]], home_starters: list[dict[str, Any]], games_meta: dict[str, dict[str, Any]], team_to_game: dict[int, str], opponent_pro_tid: dict[int, int], windows: list[dict[str, Any]], plays: list[dict[str, Any]], play_impacts: list[list[tuple[str, float, str]]], final_event_totals: dict[str, float], final_opp_allowed: dict[int, tuple[float, float]], rules: dict[str, float], pending_team_to_game: dict[int, str] | None=None) -> dict[str, Any] | None:
        all_starters = [('away', s) for s in away_starters] + [('home', s) for s in home_starters]
        if not all_starters:
            return None
        pend_map = pending_team_to_game or {}
        uid_side: dict[str, str] = {str(s['uid']): side for side, s in all_starters}
        uid_name: dict[str, str] = {str(s['uid']): str(s.get('name') or '') for _side, s in all_starters}
        starter_game: dict[str, str | None] = {}
        starter_pending_game: dict[str, str | None] = {}
        starter_any_game: dict[str, str | None] = {}
        relevant_games: set[str] = set()
        for _side, s in all_starters:
            uid = str(s['uid'])
            ptid_raw = s.get('pro_tid')
            ptid = int(ptid_raw) if ptid_raw is not None else None
            gid = team_to_game.get(ptid) if ptid else None
            is_inactive_zero = s.get('injury_status', 'ACTIVE') in INACTIVE_INJURY_STATUSES and float(s['proj']) <= 0.0 and (abs(float(s['raw_actual'])) < 1e-06)
            pend_gid = pend_map.get(ptid) if ptid and gid is None and (not is_inactive_zero) and (float(s['proj']) > 0.0 or abs(float(s['raw_actual'])) > 1e-06) else None
            starter_game[uid] = gid
            starter_pending_game[uid] = pend_gid
            starter_any_game[uid] = gid or pend_gid
            if gid:
                relevant_games.add(gid)
        if not relevant_games and (not any(starter_pending_game.values())):
            return None
        away_rem_starters = sum((1 for s in away_starters if starter_pending_game[str(s['uid'])] is not None))
        home_rem_starters = sum((1 for s in home_starters if starter_pending_game[str(s['uid'])] is not None))
        exp_base_pa, exp_base_ya = (22.5, 335.0)
        base_exp_bracket = _eval_dst_total_bracket(exp_base_pa, exp_base_ya, rules)
        residuals: dict[str, float] = {}
        pbp_full_final: dict[str, float] = {}
        dst_event_proj: dict[str, float] = {}
        for _side, s in all_starters:
            uid = str(s['uid'])
            ptid_raw = s.get('pro_tid')
            gid = starter_game[uid]
            ev_tot = float(final_event_totals.get(uid, 0.0))
            if gid is not None and s['position'] == 'D/ST' and (ptid_raw is not None):
                fin_pa, fin_ya = final_opp_allowed.get(int(ptid_raw), (exp_base_pa, exp_base_ya))
                fin_brk = _eval_dst_total_bracket(fin_pa, fin_ya, rules)
                pbp_tot = ev_tot + fin_brk
                dst_event_proj[uid] = max(0.0, float(s['proj']) - base_exp_bracket)
            else:
                pbp_tot = ev_tot
            pbp_full_final[uid] = round(pbp_tot, 2)
            residuals[uid] = float(s['actual']) - pbp_tot if gid is not None else 0.0
        win_away_cnt: list[int] = []
        win_home_cnt: list[int] = []
        win_game_sets: list[set[str]] = []
        for w in windows:
            w_gset = set(cast(list[str], w['game_ids']))
            win_game_sets.append(w_gset)
            ac = sum((1 for s in away_starters if starter_any_game[str(s['uid'])] in w_gset))
            hc = sum((1 for s in home_starters if starter_any_game[str(s['uid'])] in w_gset))
            win_away_cnt.append(ac)
            win_home_cnt.append(hc)
        win_starter_cnt = [a + h for a, h in zip(win_away_cnt, win_home_cnt, strict=False)]
        raw_weights = [math.sqrt(max(0.6, float(c) + 0.6)) for c in win_starter_cnt]
        total_w = sum(raw_weights) or 1.0
        lead_pad = 0.025
        span_avail = 1.0 - lead_pad
        win_layout: list[dict[str, Any]] = []
        cursor = lead_pad
        for idx, w in enumerate(windows):
            frac = raw_weights[idx] / total_w * span_avail
            nx0 = cursor
            nx1 = 1.0 if idx == len(windows) - 1 else cursor + frac
            cursor = nx1
            win_layout.append({'index': idx, 'label': w['label'], 'start_ts': float(w['start_ts']), 'end_ts': float(w['end_ts']), 'x0': round(nx0, 5), 'x1': round(nx1, 5), 'starter_count': win_starter_cnt[idx], 'away_starters': win_away_cnt[idx], 'home_starters': win_home_cnt[idx], 'game_ids': win_game_sets[idx], 'is_pending': not bool(w.get('has_pbp', True))})

        def _map_ts_to_x(ts: float, w_idx: int) -> float:
            wl = win_layout[w_idx]
            dur = max(60.0, float(wl['end_ts']) - float(wl['start_ts']))
            ratio = max(0.0, min(1.0, (ts - float(wl['start_ts'])) / dur))
            x0 = float(wl['x0'])
            x1 = float(wl['x1'])
            return round(x0 + ratio * (x1 - x0), 5)
        game_to_win_idx: dict[str, int] = {}
        for idx, gset in enumerate(win_game_sets):
            for gid in gset:
                game_to_win_idx[gid] = idx
        game_prog: dict[str, float] = dict.fromkeys(relevant_games, 0.0)
        pbp_acc: dict[str, float] = {str(s['uid']): 0.0 for _, s in all_starters}
        live_allowed: dict[int, tuple[float, float]] = {tid: (0.0, 0.0) for tid in opponent_pro_tid}
        _export_sigma = 0.0

        def _eval_state(global_u: float=0.0) -> tuple[float, float, float]:
            nonlocal _export_sigma
            mu_a, mu_h = (0.0, 0.0)
            rem_proj_a, rem_proj_h = (0.0, 0.0)
            min_indep_var_a, min_indep_var_h = (0.0, 0.0)
            act_a, act_h = (0.0, 0.0)
            open_a, open_h = (0, 0)
            any_open_game = False
            for side, s in all_starters:
                uid = str(s['uid'])
                gid = starter_game[uid]
                pend_gid = starter_pending_game[uid]
                ptid_raw = s.get('pro_tid')
                if pend_gid is not None:
                    cur_pts = 0.0
                    rem_frac = 1.0
                    exp_pts = float(s['proj'])
                    any_open_game = True
                elif gid is None:
                    if abs(float(s['actual'])) < 1e-06:
                        cur_pts = 0.0
                        rem_frac = 0.0
                    else:
                        cur_pts = global_u * float(s['actual'])
                        rem_frac = max(0.0, 1.0 - global_u)
                    exp_pts = cur_pts + rem_frac * float(s['proj'])
                else:
                    u = game_prog.get(gid, 0.0)
                    rem_frac = max(0.0, 1.0 - u)
                    if rem_frac > 0.0001:
                        any_open_game = True
                    if s['position'] == 'D/ST' and ptid_raw is not None:
                        if u <= 0.0:
                            cur_pts = 0.0
                            exp_pts = float(s['proj'])
                        else:
                            cur_pa, cur_ya = live_allowed.get(int(ptid_raw), (0.0, 0.0))
                            live_brk = _eval_dst_total_bracket(cur_pa, cur_ya, rules)
                            cur_pts = pbp_acc[uid] + live_brk + u * residuals[uid]
                            proj_fin_pa = cur_pa + rem_frac * exp_base_pa
                            proj_fin_ya = cur_ya + rem_frac * exp_base_ya
                            proj_fin_brk = _eval_dst_total_bracket(proj_fin_pa, proj_fin_ya, rules)
                            exp_pts = pbp_acc[uid] + u * residuals[uid] + proj_fin_brk + rem_frac * dst_event_proj.get(uid, float(s['proj']))
                    else:
                        cur_pts = pbp_acc[uid] + u * residuals[uid]
                        exp_pts = cur_pts + rem_frac * float(s['proj'])
                rem_p = rem_frac * float(s['proj'])
                indep_v = rem_frac * (0.38 * max(float(s['proj']), 4.0)) ** 2
                if side == 'away':
                    act_a += cur_pts
                    mu_a += exp_pts
                    rem_proj_a += rem_p
                    min_indep_var_a += indep_v
                    if rem_frac > 0.0001 and float(s['proj']) > 0.0:
                        open_a += 1
                else:
                    act_h += cur_pts
                    mu_h += exp_pts
                    rem_proj_h += rem_p
                    min_indep_var_h += indep_v
                    if rem_frac > 0.0001 and float(s['proj']) > 0.0:
                        open_h += 1
            sig_a = max(cls.ESPN_TEAM_REM_CV * rem_proj_a, math.sqrt(min_indep_var_a))
            sig_h = max(cls.ESPN_TEAM_REM_CV * rem_proj_h, math.sqrt(min_indep_var_h))
            tot_std = math.hypot(sig_a, sig_h)
            if not any_open_game or (open_a == 0 and open_h == 0) or tot_std <= 0.0001:
                if act_a > act_h + 0.001:
                    wp = 1.0
                elif act_h > act_a + 0.001:
                    wp = 0.0
                else:
                    wp = 0.5
            elif open_h == 0 and act_a - act_h > 6.0 * max(1, open_a):
                wp = 1.0
            elif open_a == 0 and act_h - act_a > 6.0 * max(1, open_h):
                wp = 0.0
            else:
                z = (mu_a - mu_h) / tot_std
                wp = min(0.99, max(0.01, _norm_cdf(z)))
            _export_sigma = tot_std
            return (wp, act_a, act_h)
        timeline_events: list[tuple[float, int, str, int]] = []
        for p_idx, ev in enumerate(plays):
            gid = str(ev['game_id'])
            if gid in relevant_games:
                timeline_events.append((float(ev['wall_ts']), 0, gid, p_idx))
        for gid in sorted(relevant_games):
            timeline_events.append((float(games_meta[gid]['end_ts']), 1, gid, -1))
        timeline_events.sort(key=lambda x: (x[0], x[1], x[3]))
        wp0, sc_a0, sc_h0 = _eval_state(0.0)
        samples: list[dict[str, Any]] = [{'x': 0.0, 'away_wp': round(wp0, 4), 'away_score': round(sc_a0, 8), 'home_score': round(sc_h0, 8), 'win_idx': -1, 'sigma': _export_sigma}, {'x': round(lead_pad, 5), 'away_wp': round(wp0, 4), 'away_score': round(sc_a0, 8), 'home_score': round(sc_h0, 8), 'win_idx': 0, 'sigma': _export_sigma}]
        swing_candidates: list[dict[str, Any]] = []
        raw_jump_events: list[dict[str, Any]] = []
        last_recorded_ts = -1000000000000.0
        last_recorded_wp = wp0
        prev_wp = wp0
        for ts, kind, gid, p_idx in timeline_events:
            w_idx = game_to_win_idx.get(gid, 0)
            scored_on_play = False
            side_impacts: dict[str, list[tuple[float, str]]] = {'away': [], 'home': []}
            if kind == 0:
                ev = plays[p_idx]
                if float(ev['progress']) > game_prog[gid]:
                    game_prog[gid] = float(ev['progress'])
                def_tid = int(ev['def_tid'])
                pos_tid = int(ev['pos_tid'])
                prev_pa, prev_ya = live_allowed.get(def_tid, (0.0, 0.0))
                new_pa = max(prev_pa, float(ev.get('pos_live_pts', prev_pa)))
                new_ya = max(prev_ya, float(ev.get('pos_cum_yds', prev_ya)))
                if new_pa != prev_pa or new_ya != prev_ya:
                    old_brk = _eval_dst_total_bracket(prev_pa, prev_ya, rules)
                    new_brk = _eval_dst_total_bracket(new_pa, new_ya, rules)
                    live_allowed[def_tid] = (new_pa, new_ya)
                    if abs(new_brk - old_brk) >= 0.5:
                        scored_on_play = True
                if pos_tid in live_allowed:
                    ppa, pya = live_allowed[pos_tid]
                    npa = max(ppa, float(ev.get('def_live_pts', ppa)))
                    if npa != ppa:
                        live_allowed[pos_tid] = (npa, pya)
                        scored_on_play = True
                for uid, d_pts, lbl in play_impacts[p_idx]:
                    if uid in uid_side:
                        pbp_acc[uid] += d_pts
                        scored_on_play = True
                        sd = uid_side[uid]
                        side_impacts[sd].append((d_pts, lbl))
            else:
                game_prog[gid] = 1.0
                scored_on_play = True
            avg_u = sum(game_prog.values()) / max(1, len(game_prog))
            cur_wp, cur_a, cur_h = _eval_state(global_u=avg_u)
            delta_wp = cur_wp - prev_wp
            _passer_l = _short_player_label(str(ev.get('passer_name') or '')) if kind == 0 else ''
            _receiver_l = _short_player_label(str(ev.get('receiver_name') or '')) if kind == 0 else ''
            _rusher_l = _short_player_label(str(ev.get('rusher_name') or '')) if kind == 0 else ''
            # 本档实际得分的本对局首发（uid、分值、标签），用于确定 actor 与归属
            _scorers: list[tuple[str, float, str]] = []
            if kind == 0:
                for _u, _dp, _lb in play_impacts[p_idx]:
                    if _u in uid_side:
                        _scorers.append((_u, _dp, _lb))
            _top_scorer = max(_scorers, key=lambda z: abs(z[1])) if _scorers else None
            # ---- 达阵全记录：所有达阵都采集，不受胜率阈值限制 ----
            if kind == 0 and bool(ev.get('td')):
                _pos_tid_ev = int(ev.get('pos_tid'))
                _nfl_ev = get_nfl_pro_team_abbrev(_pos_tid_ev)
                _yds_ev = int(ev.get('yards') or 0)
                if _top_scorer is not None:
                    # 本对局首发达阵：actor 取阵容内得分球员，标签主语也必须是该球员。
                    _actor_uid, _actor_pts, _actor_impact_lbl = _top_scorer
                    _actor = _short_player_label(str(uid_name.get(_actor_uid, ''))) or _nfl_ev
                    _role = _fantasy_impact_role(_actor_impact_lbl)
                    _lbl, _td_impact = _build_td_jump_label(
                        _actor,
                        _role,
                        _actor_pts,
                        _actor_impact_lbl,
                        ev,
                        passer_l=_passer_l,
                        receiver_l=_receiver_l,
                        rusher_l=_rusher_l,
                    )
                    _td_nfl = (
                        get_nfl_pro_team_abbrev(int(ev.get('def_tid')))
                        if _role == 'defender'
                        else _nfl_ev
                    )
                    raw_jump_events.append({
                        'x': _map_ts_to_x(ts, w_idx), 'ts': ts,
                        'playId': int(ev.get('play_id') or p_idx), 'gameId': gid,
                        'qtr': int(ev.get('qtr') or 0), 'nflTeam': _td_nfl,
                        'rosterSide': uid_side[_actor_uid], 'isContext': False,
                        'isTouchdown': True, 'impact': _td_impact,
                        'label': _lbl, 'actor': _actor, 'subject': _actor, 'subjectRole': _role,
                        'actorRole': 'scorer', 'target': None,
                        'deltaWp': round(delta_wp, 4),
                    })
                # 阵容外达阵一律不采集：它不属于本对局任一阵容，也不影响本对局胜率。
                # （2026-12-09 用户明确要求移除「紫色的阵容外」事件。）
            # ---- 非达阵关键事件：仅当本对局首发得分且 |Δ胜率| > 1.5% 才采集 ----
            if kind == 0 and (not bool(ev.get('td'))) and abs(delta_wp) >= 0.015 and _top_scorer is not None:
                _pos_tid_ev2 = int(ev.get('pos_tid'))
                _nfl_ev2 = get_nfl_pro_team_abbrev(_pos_tid_ev2)
                # 负面回合的主语必须是「完成抄截 / 擒杀 / 拾回掉球」的防守球员，
                # 而不是被抄截 / 被擒杀 / 掉球的进攻球员。nflverse 提供精确姓名。
                _named_def = ''
                _def_kw: tuple[str, ...] = ()
                if ev.get('int'):
                    _named_def = str(ev.get('int_player') or '')
                    _def_kw = ('抄截',)
                elif ev.get('sack'):
                    _named_def = ' + '.join(x for x in [str(ev.get('sack_player') or '')] +
                                            [str(x or '') for x in (ev.get('half_sacks') or [])] if x)
                    _def_kw = ('擒杀',)
                elif ev.get('fumble_lost'):
                    if str(ev.get('fumble_recover_team') or '').upper() == str(ev.get('def_team') or '').upper():
                        _named_def = str(ev.get('fumble_recoverer') or '')
                    _def_kw = ('拾回掉球', '迫使掉球', '防守组夺球')
                _def_short = _def_player_label(_named_def) if _named_def else ''
                # 主语规则：本档在 Fantasy 阵容内产生得分变化的球员（_top_scorer）即事件主语。
                _actor2_uid, _actor2_pts, _actor2_impact_lbl = _top_scorer
                _actor2 = _short_player_label(str(uid_name.get(_actor2_uid, ''))) or _nfl_ev2
                _role2 = _fantasy_impact_role(_actor2_impact_lbl)
                _lbl2 = _build_non_td_jump_label(
                    _actor2,
                    _role2,
                    _actor2_impact_lbl,
                    ev,
                    named_def=_named_def,
                    def_short=_def_short,
                    passer_l=_passer_l,
                    receiver_l=_receiver_l,
                    rusher_l=_rusher_l,
                    nfl_ev=_nfl_ev2,
                )
                # actor 与标签主语保持一致：防守球员若在本对局阵容内，改用其 uid 决定归属与符号。
                _def_uid_in_matchup = None
                if _def_kw:
                    for _uid, _pts, _lb in play_impacts[p_idx]:
                        if _pts <= 0 or _uid not in uid_side or not any(k in _lb for k in _def_kw):
                            continue
                        _token = _lb.split(' ', 1)[0]
                        if (_def_short and _token == _def_short) or (not _named_def and 'D/ST' in _token):
                            _def_uid_in_matchup = _uid
                            break
                if _def_uid_in_matchup is not None:
                    _actor2_uid, _actor2_pts = _def_uid_in_matchup, next(
                        pts for uid, pts, _ in play_impacts[p_idx] if uid == _def_uid_in_matchup)
                    _actor2 = _short_player_label(str(uid_name.get(_actor2_uid, ''))) or _nfl_ev2
                _is_def_actor = _role2 == 'defender' or _def_uid_in_matchup is not None
                _subject_role2 = 'defender' if _is_def_actor else _role2
                _nfl_ev2_final = (
                    get_nfl_pro_team_abbrev(int(ev.get('def_tid')))
                    if _is_def_actor
                    else _nfl_ev2
                )
                raw_jump_events.append({
                    'x': _map_ts_to_x(ts, w_idx), 'ts': ts,
                    'playId': int(ev.get('play_id') or p_idx), 'gameId': gid,
                    'qtr': int(ev.get('qtr') or 0), 'nflTeam': _nfl_ev2_final,
                    'rosterSide': uid_side[_actor2_uid], 'isContext': False,
                    'isTouchdown': False,
                    'impact': 1 if _actor2_pts >= 0 else -1,
                    'label': _lbl2, 'actor': _actor2, 'subject': _actor2, 'subjectRole': _subject_role2,
                    'actorRole': 'scorer', 'target': None,
                    'deltaWp': round(delta_wp, 4),
                })
            if kind == 0 and abs(delta_wp) >= 0.012:
                beneficiary = 'away' if delta_wp > 0 else 'home'
                other_side = 'home' if beneficiary == 'away' else 'away'
                ben_pos = [(pts, lb) for pts, lb in side_impacts[beneficiary] if pts > 0 and lb]
                opp_neg = [(pts, lb) for pts, lb in side_impacts[other_side] if pts < 0 and lb]
                sum_ben_pos = sum((p for p, _ in ben_pos))
                max_opp_neg = max((abs(p) for p, _ in opp_neg), default=0.0)
                chosen_lbl = ''
                chosen_pts = 0.0
                actor_side = beneficiary
                if ben_pos and sum_ben_pos >= max_opp_neg:
                    ben_pos.sort(key=lambda item: abs(item[0]), reverse=True)
                    if len(ben_pos) >= 2 and abs(ben_pos[1][0]) >= 3.0:
                        p1_name = ben_pos[0][1].split(' ', 1)[0]
                        p2_name = ben_pos[1][1].split(' ', 1)[0]
                        action_tail = ben_pos[0][1].split(' ', 1)[1] if ' ' in ben_pos[0][1] else ''
                        chosen_lbl = f'{p1_name}+{p2_name} {action_tail}'.strip()
                        chosen_pts = ben_pos[0][0] + ben_pos[1][0]
                    else:
                        chosen_pts, chosen_lbl = ben_pos[0]
                elif opp_neg:
                    opp_neg.sort(key=lambda item: abs(item[0]), reverse=True)
                    chosen_pts, chosen_lbl = opp_neg[0]
                    actor_side = other_side
                if chosen_lbl:
                    x_pos = _map_ts_to_x(ts, w_idx)
                    win_short = str(win_layout[w_idx]['label']).replace('夜赛', '夜').replace('早场', '早').replace('下午', '午')
                    gm_info = games_meta.get(gid) or {}
                    nfl_game = f"{gm_info.get('away_abbrev', '?')}@{gm_info.get('home_abbrev', '?')}"
                    swing_candidates.append({'ts': ts, 'x': x_pos, 'prev_away_wp': round(prev_wp, 4), 'away_wp': round(cur_wp, 4), 'delta_wp': round(delta_wp, 4), 'beneficiary': beneficiary, 'actor_side': actor_side, 'pts': round(chosen_pts, 1), 'win_short': win_short, 'nfl_game': nfl_game, 'label': chosen_lbl})
            if scored_on_play or ts - last_recorded_ts >= 75.0 or abs(cur_wp - last_recorded_wp) >= 0.004:
                x_pos = _map_ts_to_x(ts, w_idx)
                if x_pos < float(samples[-1]['x']):
                    x_pos = float(samples[-1]['x'])
                samples.append({'x': x_pos, 'away_wp': round(cur_wp, 4), 'away_score': round(cur_a, 8), 'home_score': round(cur_h, 8), 'win_idx': w_idx, 'sigma': _export_sigma})
                last_recorded_ts = ts
                last_recorded_wp = cur_wp
            prev_wp = cur_wp
        off_away = round(float(matchup.get('away_actual') or 0.0), 8)
        off_home = round(float(matchup.get('home_actual') or 0.0), 8)
        played_win_indices = [int(wl['index']) for wl in win_layout if not wl['is_pending']]
        last_played_win_idx = played_win_indices[-1] if played_win_indices else len(win_layout) - 1
        has_trailing_pending = last_played_win_idx < len(win_layout) - 1
        pre_pend_x = float(win_layout[last_played_win_idx]['x1']) if has_trailing_pending else 1.0
        all_played_games_done = all((bool(games_meta[gid].get('is_completed', True)) for gid in relevant_games))
        any_pend_live = any((s['has_played'] or abs(float(s['raw_actual'])) > 1e-06 for _, s in all_starters if starter_pending_game[str(s['uid'])] is not None))
        if float(samples[-1]['x']) > pre_pend_x:
            samples[-1]['x'] = pre_pend_x
        pre_pend_wp, pre_pend_a, pre_pend_h = _eval_state(global_u=1.0)
        if any_pend_live and has_trailing_pending:
            raise ValueError('PBP coverage incomplete for played starters; no synthetic live bridge exported')
            samples.append({'x': pre_pend_x, 'away_wp': round(pre_pend_wp, 4), 'away_score': round(pre_pend_a, 8), 'home_score': round(pre_pend_h, 8), 'win_idx': last_played_win_idx, 'sigma': _export_sigma})
            live_proj_a = float(matchup.get('away_live_proj') or off_away)
            live_proj_h = float(matchup.get('home_live_proj') or off_home)
            rem_live_a = max(0.0, live_proj_a - off_away)
            rem_live_h = max(0.0, live_proj_h - off_home)
            is_matchup_final = bool(matchup.get('is_completed')) or (rem_live_a + rem_live_h <= 0.15 and all_played_games_done)
            wl_last = win_layout[-1]
            if is_matchup_final:
                frontier_x = 1.0
                end_win_idx = int(wl_last['index'])
                wl_last['is_pending'] = False
                away_rem_starters = 0
                home_rem_starters = 0
                if off_away > off_home:
                    final_wp = 1.0
                elif off_home > off_away:
                    final_wp = 0.0
                else:
                    final_wp = 0.5
            else:
                pend_pre_tot = sum((float(s['proj']) for _, s in all_starters if starter_pending_game[str(s['uid'])] is not None))
                u_live = max(0.15, min(0.92, 1.0 - (rem_live_a + rem_live_h) / max(1.0, pend_pre_tot)))
                x0_last = float(wl_last['x0'])
                x1_last = float(wl_last['x1'])
                frontier_x = round(x0_last + u_live * (x1_last - x0_last), 5)
                end_win_idx = int(wl_last['index'])
                wl_last['is_live'] = True
                if matchup.get('home_win_prob') is not None:
                    espn_awp = 1.0 - float(matchup['home_win_prob']) / 100.0
                    final_wp = round(min(0.99, max(0.01, espn_awp)), 4)
                else:
                    tot_live_std = cls.ESPN_TEAM_REM_CV * math.hypot(rem_live_a, rem_live_h)
                    z_live = (live_proj_a - live_proj_h) / max(1.0, tot_live_std)
                    final_wp = round(min(0.99, max(0.01, _norm_cdf(z_live))), 4)
            samples.append({'x': frontier_x, 'away_wp': final_wp, 'away_score': off_away, 'home_score': off_home, 'win_idx': end_win_idx, 'sigma': _export_sigma})
        else:
            is_matchup_final = bool(matchup.get('is_completed')) or (away_rem_starters == 0 and home_rem_starters == 0 and all_played_games_done)
            if is_matchup_final:
                if off_away > off_home:
                    final_wp = 1.0
                elif off_home > off_away:
                    final_wp = 0.0
                else:
                    final_wp = 0.5
            else:
                final_wp = round(pre_pend_wp, 4)
            samples.append({'x': pre_pend_x, 'away_wp': final_wp, 'away_score': off_away, 'home_score': off_home, 'win_idx': last_played_win_idx, 'sigma': _export_sigma})
        window_summaries: list[dict[str, Any]] = []
        for wl in win_layout:
            w_idx = int(wl['index'])
            w_pts = [pt for pt in samples if int(pt['win_idx']) <= w_idx]
            last_pt = w_pts[-1] if w_pts else samples[0]
            window_summaries.append({'label': wl['label'], 'x0': wl['x0'], 'x1': wl['x1'], 'starter_count': wl['starter_count'], 'away_starters': wl['away_starters'], 'home_starters': wl['home_starters'], 'away_score': last_pt['away_score'], 'home_score': last_pt['home_score'], 'is_pending': wl['is_pending'], 'is_live': bool(wl.get('is_live', False))})
        diagnostics: list[dict[str, Any]] = []
        for side, s in all_starters:
            uid = str(s['uid'])
            diagnostics.append({'side': side, 'slot': s['slot'], 'name': s['name'], 'position': s['position'], 'pro_tid': s['pro_tid'], 'has_game': starter_game[uid] is not None, 'is_pending': starter_pending_game[uid] is not None, 'proj': round(float(s['proj']), 1), 'pbp_pts': round(float(pbp_full_final.get(uid, 0.0)), 1), 'actual': round(float(s['raw_actual']), 1), 'residual': round(float(residuals.get(uid, 0.0)), 1)})
        swing_candidates.sort(key=lambda item: abs(float(item['delta_wp'])), reverse=True)
        top_candidates = [{k: v for k, v in cand.items() if k != 'ts'} for cand in swing_candidates[:12]]
        picked_swings: list[dict[str, Any]] = []
        for cand in swing_candidates:
            if len(picked_swings) >= 6:
                break
            if len(picked_swings) >= 4 and abs(float(cand['delta_wp'])) < 0.018:
                break
            if any((abs(float(cand['x']) - float(ex['x'])) < 0.016 for ex in picked_swings)):
                continue
            picked_swings.append(dict(cand))
        best_swing: dict[str, Any] | None = None
        if picked_swings:
            top_one = max(picked_swings, key=lambda item: abs(float(item['delta_wp'])))
            top_ts = float(top_one['ts'])
            picked_swings.sort(key=lambda item: float(item['ts']))
            for idx_k, item in enumerate(picked_swings, 1):
                item['seq'] = idx_k
                item['is_mvp_swing'] = float(item['ts']) == top_ts
                item.pop('ts', None)
            best_swing = dict(top_one)
            best_swing.pop('ts', None)
        # ---- 把原始事件映射到曲线点索引（pointIndex 从 1 计，前端按 pointIndex-1 取值） ----
        # 去重：同一 playId 只保留一次；同一点附近事件过多时按 |Δ胜率| 择优。
        jump_events: list[dict[str, Any]] = []
        _sample_x = [float(pt['x']) for pt in samples]
        _seen_pid: set[int] = set()
        _sorted_raw = sorted(raw_jump_events, key=lambda e: float(e['x']))
        for _re in _sorted_raw:
            _pid = int(_re['playId'])
            if _pid in _seen_pid:
                continue
            _seen_pid.add(_pid)
            # 找最近的曲线点（0-based）
            _best_i = 0
            _best_d = float('inf')
            for _si, _sx in enumerate(_sample_x):
                _d = abs(_sx - float(_re['x']))
                if _d < _best_d:
                    _best_d = _d
                    _best_i = _si
            _point_index = _best_i + 1  # 1-based
            if _point_index < 2:
                _point_index = 2 if len(_sample_x) >= 2 else _point_index
            if _point_index > len(_sample_x):
                continue
            jump_events.append({
                'actor': _re.get('actor'), 'actorRole': _re.get('actorRole'),
                'subject': _re.get('subject') or _re.get('actor'),
                'subjectRole': _re.get('subjectRole'),
                'target': _re.get('target'), 'label': _re.get('label'),
                'isTouchdown': bool(_re.get('isTouchdown')),
                'impact': int(_re.get('impact') or 0),
                'pointIndex': _point_index, 't': round(_sample_x[_point_index - 1], 6),
                'category': 'play', 'playId': _pid, 'gameId': _re.get('gameId'),
                'side': _re.get('rosterSide'), 'rosterSide': _re.get('rosterSide'),
                'nflTeam': _re.get('nflTeam'), 'isContext': bool(_re.get('isContext')),
                'deltaWp': _re.get('deltaWp'),
                'source': f"nflverse pbp {_re.get('gameId')} play {_pid}",
            })
        jump_events.sort(key=lambda e: e['t'])
        # 每场上限：达阵全保留 + 非达阵按 |Δ| 择优，总量控制在 24 条以内，避免列表过长。
        if len(jump_events) > 24:
            _td = [e for e in jump_events if e.get('isTouchdown')]
            _non = [e for e in jump_events if not e.get('isTouchdown')]
            _non.sort(key=lambda e: abs(float(e.get('deltaWp') or 0.0)), reverse=True)
            _keep = _td + _non[:max(0, 24 - len(_td))]
            jump_events = sorted(_keep, key=lambda e: e['t'])
        return {'matchup_id': matchup.get('matchup_id'), 'away_abbr': matchup.get('away_abbr', 'AWAY'), 'home_abbr': matchup.get('home_abbr', 'HOME'), 'away_pregame_proj': round(float(matchup.get('away_pregame_proj') or 0.0), 1), 'home_pregame_proj': round(float(matchup.get('home_pregame_proj') or 0.0), 1), 'away_actual': off_away, 'home_actual': off_home, 'pregame_away_wp': round(wp0, 4), 'final_away_wp': final_wp, 'is_final': is_matchup_final, 'away_rem_starters': away_rem_starters, 'home_rem_starters': home_rem_starters, 'windows': window_summaries, 'points': samples, 'swing_play': best_swing, 'key_plays': picked_swings, 'top_candidates': top_candidates, 'jump_events': jump_events, 'diagnostics': diagnostics, 'exportResiduals': residuals, 'exportPbpTotals': pbp_full_final, 'exportStarters': all_starters}


# ===== Embedded source: parsers/settings_parser.py =====
"""Parse ESPN NFL scoring rules (including `pointsOverrides`) and roster slots."""
logger = get_logger('NflSettingsParser')

class NflSettingsParser:
    """Parse NFL scoring settings, position overrides, and lineup slot counts."""

    @staticmethod
    def parse_scoring_settings(payload: dict[str, Any]) -> dict[str, Any]:
        """Extract normalized scoring weights, slot counts, and league metadata."""
        settings_obj = cast(dict[str, Any], payload.get('settings') or {})
        scoring_settings = cast(dict[str, Any], settings_obj.get('scoringSettings') or {})
        scoring_items = cast(list[dict[str, Any]], scoring_settings.get('scoringItems') or [])
        raw_rules: dict[str, float] = {}
        for item in scoring_items:
            stat_id = str(item.get('statId'))
            if stat_id not in STAT_MAPPING:
                continue
            rule_name = STAT_MAPPING[stat_id]
            points = item.get('points')
            pts_float = float(points) if points is not None else 0.0
            raw_overrides = cast(dict[str, Any], item.get('pointsOverrides') or {})
            overrides = {str(k): float(v) for k, v in raw_overrides.items() if v is not None}
            if stat_id == '24' and '2' in overrides:
                rb_pts = overrides['2']
                other_vals = [v for k, v in overrides.items() if k != '2' and v != 0.0]
                if other_vals and any((v != rb_pts for v in other_vals)):
                    raw_rules['Rush Yds (RB)'] = rb_pts
                    raw_rules['Rush Yds (Other)'] = other_vals[0]
                else:
                    raw_rules['Rush Yds'] = rb_pts
                continue
            if pts_float == 0.0 and overrides:
                non_zero = [v for v in overrides.values() if v != 0.0]
                if non_zero:
                    pts_float = non_zero[0]
            if item.get('isBonus', False) and pts_float == 0.0:
                continue
            if rule_name not in raw_rules or (raw_rules[rule_name] == 0.0 and pts_float != 0.0):
                raw_rules[rule_name] = pts_float
            dst_override = overrides.get('16')
            if dst_override is not None and dst_override != 0.0 and (pts_float != 0.0) and (dst_override != pts_float):
                raw_rules[f'D/ST {rule_name}'] = dst_override
        if any((k.startswith('D/ST ') and 'Pts Allowed' in k for k in raw_rules)):
            raw_rules.setdefault('D/ST 18-27 Pts Allowed', 0.0)
        if any((k.startswith('D/ST ') and 'Yds Allowed' in k for k in raw_rules)):
            raw_rules.setdefault('D/ST 300-349 Yds Allowed', 0.0)
        canonical_order: list[str] = []
        dst_deferred: list[str] = []
        for stat_name in STAT_MAPPING.values():
            if stat_name == 'Rush Yds':
                canonical_order.extend(['Rush Yds (RB)', 'Rush Yds (Other)', 'Rush Yds'])
            elif stat_name.startswith('D/ST ') or stat_name in ('Blocked Kick Return TD', 'KR TD', 'PR TD', 'Kickoff Return Yds', 'Punt Return Yds'):
                dst_deferred.append(stat_name)
            else:
                canonical_order.append(stat_name)
                dst_deferred.append(f'D/ST {stat_name}')
        canonical_order.extend(dst_deferred)
        rules: dict[str, float] = {}
        for key in canonical_order:
            if key in raw_rules:
                rules[key] = raw_rules[key]
        for key, val in raw_rules.items():
            if key not in rules:
                rules[key] = val
        roster_settings = cast(dict[str, Any], settings_obj.get('rosterSettings') or {})
        slot_counts_raw = cast(dict[str, Any], roster_settings.get('lineupSlotCounts') or {})
        slots_configured: dict[str, int] = {}
        total_starters = 0
        total_bench = 0
        total_ir = 0
        for slot_id_str, count in sorted(slot_counts_raw.items(), key=lambda pair: int(pair[0])):
            cnt = int(count or 0)
            if cnt <= 0:
                continue
            slot_id = int(slot_id_str)
            slot_name = SLOT_MAP.get(slot_id, f'SLOT_{slot_id}')
            slots_configured[slot_name] = cnt
            if slot_id in BENCH_SLOT_IDS:
                total_bench += cnt
            elif slot_id in IR_SLOT_IDS:
                total_ir += cnt
            else:
                total_starters += cnt
        if total_starters == 0 and total_bench == 0:
            total_starters = 15
            total_bench = 6
            total_ir = 4
        acq_sett = cast(dict[str, Any], settings_obj.get('acquisitionSettings') or {})
        waiver_order_reset = bool(acq_sett.get('waiverOrderReset', True))
        waiver_hours = int(acq_sett.get('waiverHours', 24))
        matchup_acq_limit_raw = float(acq_sett.get('matchupAcquisitionLimit', -1.0))
        teams_raw = cast(list[dict[str, Any]], payload.get('teams') or [])
        league_info: dict[str, Any] = {'name': settings_obj.get('name', 'Unknown League'), 'size': len(teams_raw), 'rules': rules, 'slots': slots_configured, 'roster_summary': {'starters': total_starters, 'bench': total_bench, 'ir': total_ir, 'total_roster': total_starters + total_bench}, 'transaction_limits': {'waiver_order_reset': waiver_order_reset, 'waiver_hours': waiver_hours, 'matchup_acquisition_limit_raw': matchup_acq_limit_raw}}
        logger.info('Parsed %d scoring rules for league: %s', len(rules), league_info['name'])
        return league_info


SOURCE_SHA256 = {'parsers/constants.py': '3fdfea955a6e3fc89a96cd259f6891a6104dcdff7f211ecad84343fba08fab7b', 'parsers/pbp_winprob_extractor.py': '13ec2d09abbe368ca9d9686b9cad8d2f215ace0bcb59e1c67ec673ed60b1ea88', 'evaluators/win_prob_evaluator.py': 'ac6759e8ae119adeb69e2c080e75e66c10477ce5a8ac4ace3b6c72610d1aa954', 'parsers/settings_parser.py': '1245dd296c42cef9647048945196f97f278d133bf79d5221b9d4854bc4cff540'}

# ===== Offline input adapter and static JSON contract =====
def sha256(path):
    with open(path, 'rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def format_curve_windows(raw_windows):
    out = []
    for w in raw_windows or []:
        if not isinstance(w, dict):
            continue
        x0 = float(w.get('x0', 0.0))
        x1 = float(w.get('x1', 0.0))
        if not (math.isfinite(x0) and math.isfinite(x1) and x1 > x0):
            continue
        out.append({
            'label': str(w.get('label') or ''),
            'x0': round(x0, 5),
            'x1': round(x1, 5),
            'awayScore': round(float(w.get('away_score') or 0.0), 2),
            'homeScore': round(float(w.get('home_score') or 0.0), 2),
            'awayStarters': int(w.get('away_starters') or 0),
            'homeStarters': int(w.get('home_starters') or 0),
            'pending': bool(w.get('is_pending', False)),
            'live': bool(w.get('is_live', False)),
        })
    return out


def require(condition, message):
    if not condition:
        raise ValueError(message)


def raw_rosters(raw):
    for team in raw['teams']:
        roster = team.get('roster', [])
        if isinstance(roster, dict):
            for entry in roster.get('entries', []):
                player = entry['playerPoolEntry']['player']
                yield int(team['id']), int(player['id']), int(entry['lineupSlotId']), player
        else:
            for player in roster:
                yield int(team['id']), int(player['playerId']), int(player['lineupSlotId']), player


class StrictRules(dict):
    """Fail closed on missing scoring weights, never substitute generic defaults."""
    def get(self, key, default=None):
        if key in self:
            return self[key]
        # Eager inner fallback is discarded by both configured positional rates.
        if key == 'Rush Yds' and 'Rush Yds (RB)' in self and 'Rush Yds (Other)' in self:
            return float('nan')
        raise ValueError('Missing explicit scoring weight: ' + key)


def export(args):
    paths = {k: Path(getattr(args, k)).resolve() for k in ('league', 'pbp', 'espn_raw', 'games', 'players')}
    output = Path(args.output).resolve()
    manifest_path = output.parent / 'pbp-manifest.json'
    require(manifest_path not in paths.values() and manifest_path != output and manifest_path != Path(__file__).resolve(), 'Manifest must not overwrite inputs, snapshot or exporter')
    require(output not in paths.values() and output != Path(__file__).resolve(), 'Output must not overwrite inputs or exporter')
    fingerprints = {k: sha256(p) for k, p in paths.items()}
    require(fingerprints['league'] == args.expected_league_sha256.lower(), 'Baseline SHA256 mismatch; no output written')
    league = json.loads(paths['league'].read_text(encoding='utf-8'))
    raw = json.loads(paths['espn_raw'].read_text(encoding='utf-8'))
    require(
        league.get('schemaVersion') == 1
        and isinstance(league.get('teams'), list)
        and len(league['teams']) >= 2
        and isinstance(league.get('matchups'), list)
        and len(league['matchups']) >= 1,
        'Unexpected baseline schema',
    )
    require(league['season'] == args.season and league['week'] == args.week and league['matchupPeriod'] == args.week,
            'Baseline season/week/matchupPeriod mismatch')
    require(int(raw.get('season', raw.get('seasonId', -1))) == args.season, 'ESPN season mismatch')
    require(int(raw.get('leagueId', raw.get('id', -1))) == int(league['leagueId']), 'ESPN league ID mismatch')
    if 'scoringPeriodId' in raw:
        require(int(raw['scoringPeriodId']) == args.week, 'ESPN week mismatch')
    settings = raw.get('scoringSettings', raw.get('settings', {}).get('scoringSettings'))
    require(isinstance(settings, dict) and settings.get('scoringItems'), 'No real scoringItems')
    items = settings['scoringItems']
    for item in items:
        require(str(item['statId']) in STAT_MAPPING, 'Unmapped statId: '+str(item['statId']))
        require('points' in item and item['points'] is not None, 'Missing points for statId '+str(item['statId']))
    parsed_rules = NflSettingsParser.parse_scoring_settings({'settings': {'scoringSettings': settings}})['rules']
    rules = StrictRules(parsed_rules)
    actual, actual_stats, roster_members, predictions = {}, {}, {}, {}
    for tid, pid, slot, player in raw_rosters(raw):
        roster_members[pid] = (tid, slot)
        predicted = [v for v in player.get('stats', []) if v.get('scoringPeriodId') == args.week and v.get('statSourceId') == 1 and v.get('statSplitTypeId') == 1]
        require(len(predicted) <= 1, 'Ambiguous prediction stats for player '+str(pid))
        if predicted:
            require(predicted[0].get('appliedTotal') is not None, 'Missing predicted appliedTotal')
            predictions[pid] = float(predicted[0]['appliedTotal'])
        stats = [s for s in player.get('stats', []) if s.get('scoringPeriodId') == args.week
                 and s.get('statSourceId') == 0 and s.get('statSplitTypeId') == 1]
        require(len(stats) <= 1, 'Ambiguous actual stats for player '+str(pid))
        if stats:
            require(stats[0].get('appliedTotal') is not None, 'Missing actual appliedTotal')
            actual[pid] = float(stats[0]['appliedTotal'])
            actual_stats[pid] = stats[0]
    pbp = pd.read_parquet(paths['pbp'])
    pbp = pbp[(pbp['season'] == args.season) & (pbp['week'] == args.week)].copy()
    require(len(pbp) > 0, 'No PBP rows for requested week')
    require('desc' in pbp or 'play_desc' in pbp, 'No play description column')
    if 'play_desc' not in pbp:
        pbp = pbp.rename(columns={'desc': 'play_desc'})
    games = pd.read_parquet(paths['games'])
    games = games[(games['season'] == args.season) & (games['week'] == args.week) & (games['game_type'] == 'REG')].copy()
    require(len(games) > 0, 'No regular-season schedule')
    games['game_date'] = games['gameday']
    games['season_type'] = games['game_type']
    games['is_completed'] = games['away_score'].notna() & games['home_score'].notna()
    require(set(pbp['game_id']).issubset(set(games['game_id'])), 'PBP game absent from selected schedule')
    require(all(games.set_index('game_id').loc[g, 'is_completed'] for g in pbp['game_id'].unique()), 'PBP game not completed')
    players = pd.read_parquet(paths['players'])[['gsis_id', 'espn_id']].rename(columns={'gsis_id': 'player_id'})
    players = players.dropna().drop_duplicates().sort_values(['player_id', 'espn_id']).copy()
    require(not players['player_id'].duplicated().any(), 'Ambiguous GSIS to ESPN mapping')
    players['season'] = args.season  # Identity-map context only; not a historical roster claim.
    with duckdb.connect(':memory:') as conn:
        conn.register('pbp_plays', pbp)
        conn.register('games', games)
        conn.register('players_season', players)
        week_pbp = NflPbpWinProbExtractor.extract_week_pbp_from_conn(conn, args.season, args.week)
    require(week_pbp is not None, 'No extractable PBP')
    game_by_tid = {}
    for game in week_pbp['games'].values():
        for tid in [game['home_pro_tid'], game['away_pro_tid']]:
            game_by_tid[int(tid)] = game
    teams = {int(t['id']): t for t in league['teams']}
    selected = sorted(set(args.matchup_id))
    matchups = {int(m['id']): m for m in league['matchups']}
    require(all(i in matchups for i in selected), 'Requested matchup absent from baseline')
    prepared, parsed_teams, audits = [], [], {}
    for mid in selected:
        m = matchups[mid]
        model = {'matchup_id': mid, 'is_completed': False}
        side_players, projection_audit = {}, {}
        for side in ['home', 'away']:
            tid = int(m['sides'][side]['teamId']); team = teams[tid]
            starters = []
            for p in team['roster']:
                if p['group'] != 'starter':
                    continue
                pid = int(p['id'])
                require(roster_members.get(pid) == (tid, p['slotId']), 'ESPN and baseline lineup mismatch for '+p['name'])
                require(isinstance(p.get('projected'), (float,int)), 'Missing player projection: '+p['name'])
                require(pid in predictions and abs(predictions[pid]-float(p['projected'])) < 1e-7, 'ESPN statSourceId=1 prediction differs from baseline: '+p['name'])
                ptid = resolve_nfl_pro_team_id(p['nflTeam'])
                require(ptid is not None and ptid > 0, 'Unmapped NFL team: '+p['nflTeam'])
                gm = game_by_tid.get(ptid)
                if gm and gm.get('is_completed'):
                    require(p['position'] != 'D/ST', 'Completed D/ST series not validated in this exporter version')
                    require(gm.get('has_pbp'), 'Completed NFL game missing PBP: '+gm['game_id'])
                    require(pid in actual, 'Missing actual statSourceId=0 for completed starter: '+p['name'])
                if pid in actual:
                    require(p.get('points') is not None and abs(float(p['points'])-actual[pid]) < 1e-6,
                            'ESPN actual vs baseline player score mismatch: '+p['name'])
                    require(gm and gm.get('has_pbp'), 'Actual score exists without PBP coverage: '+p['name'])
                starters.append({'id':pid, 'name':p['name'], 'slot':p['slot'], 'position':p['position'],
                    'pro_team_id':ptid, 'proj':float(p['projected']), 'actual':actual.get(pid,0.0),
                    'has_played':pid in actual, 'injury_status':p['injuryStatus']})
            team_actual = sum(p['actual'] for p in starters)
            require(abs(team_actual-float(m['sides'][side]['points'])) < 1e-6, 'Team actual does not equal starter sum')
            projection_sum = sum(p['proj'] for p in starters)
            model.update({side+'_name':team['name'], side+'_abbr':team['abbrev'], side+'_actual':team_actual,
                          side+'_pregame_proj':projection_sum,
                          side+'_live_proj':sum(p['actual'] if p['has_played'] else p['proj'] for p in starters)})
            side_players[side] = starters
            parsed_teams.append({'id':tid,'starters':starters})
            projection_audit[side] = {'teamId':tid, 'playerProjectionSum':round(projection_sum,8),
                'snapshotLiveProjection':m['sides'][side]['projected'],
                'players':[{'id':p['id'], 'name':p['name'], 'projection':p['proj']} for p in starters]}
        model['duels'] = [{'away_player':a,'home_player':h} for a,h in zip_longest(side_players['away'],side_players['home'])]
        prepared.append(model)
        historical = [n for n in m.get('winTrend',{}).get('nodes',[]) if n.get('stage') == 'pregame']
        audits[mid] = {'asOf':league['syncedAt'], 'policy':'sum_of_current_baseline_starter_projections',
            'note':'球员预计分来自锁定基线，不保证是开赛前冻结值；历史赛前团队总分仅供审计，不用于缩放新版阵容。',
            'historicalPregameTotals':[{'at':n['at'],'home':n.get('homeProjected'),'away':n.get('awayProjected')} for n in historical],
            **projection_audit}
    trends = NflWinProbEvaluator.build_week_wp_trends(prepared, rules, week_pbp, parsed_teams=parsed_teams)
    require(trends is not None, 'No curve for selected matchups')
    stamp = args.generated_at or datetime.now(timezone.utc).isoformat()
    require(datetime.fromisoformat(stamp.replace('Z','+00:00')).tzinfo is not None, 'generatedAt must include timezone')
    result = {'schemaVersion':1,'season':args.season,'week':args.week,'generatedAt':stamp,
        'sourceLeagueJsonSha256':fingerprints['league'], 'tag':args.tag,
        'provenance':{'inputSha256':fingerprints,'engineSourceSha256':SOURCE_SHA256,
            'nflGameIds':sorted(pbp['game_id'].unique().tolist()),'pbpRows':len(pbp),
            'projectionPolicy':'current_baseline_starter_projection_sum',
            'playersMapping':'nflverse gsis_id -> in-memory players_season.player_id; original extractor SQL retained'},
        'matchups':[]}
    for model in prepared:
        mid = model['matchup_id']; ch = trends['matchups'].get(str(mid))
        if not ch:
            continue  # No fake empty curve.
        calibration_players = []
        for side,p in ch['exportStarters']:
            uid = p['uid']
            if not any(d['name']==p['name'] and d['has_game'] for d in ch['diagnostics']):
                continue
            calibration_players.append({'id':p['espn_id'],'name':p['name'],'side':side,
                'pbpScore':ch['exportPbpTotals'][uid], 'officialScore':p['raw_actual'],
                'residual':round(ch['exportResiduals'][uid],8)})
        points = [{'t':p['x'],'homeProb':round(1-p['away_wp'],4),'awayProb':p['away_wp'],
                   'homeScore':p['home_score'],'awayScore':p['away_score'],'sigma':round(p['sigma'],8)} for p in ch['points']]
        require(points and all(math.isfinite(v) for p in points for v in p.values()), 'Nonfinite curve values')
        require(all(points[i]['t'] <= points[i+1]['t'] for i in range(len(points)-1)), 'Non-monotone x')
        require(abs(points[-1]['homeScore']-model['home_actual'])<1e-6 and abs(points[-1]['awayScore']-model['away_actual'])<1e-6, 'Endpoint mismatch')
        result['matchups'].append({'id':mid,'homeTeamId':matchups[mid]['sides']['home']['teamId'],
            'awayTeamId':matchups[mid]['sides']['away']['teamId'], 'projectionBaseline':audits[mid],
            'pbpCurve':{'source':'nflverse-ffl-fit-v1','computedAt':stamp,'points':points,'sigmaTeam':0.49,
                'windows':format_curve_windows(ch.get('windows')),
                'jumpEvents':ch.get('jump_events',[]),
                'calibration':{'applied':True,'finalHome':model['home_actual'],'finalAway':model['away_actual'],
                    'note':'截至已发布完赛 NFL 场次的终点按 ESPN statSourceId=0 官方分校准；中间节点按源码比赛进度摊入残差，是近似回溯，不是官方逐档真值；Fantasy 整周尚未结束。',
                    'players':calibration_players},'dstSeries':[]}})
    for key,path in paths.items():
        require(sha256(path)==fingerprints[key], 'Input changed during export: '+key)
    require(result['matchups'], 'No selected matchup has usable PBP; output not written')
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    # Hash bytes actually written; keep snapshot serialization and algorithms intact.
    written = json.loads(output.read_text(encoding='utf-8'))
    manifest = {'schemaVersion':1, 'season':written['season'], 'week':written['week'],
                'snapshotFile':output.name, 'snapshotSha256':sha256(output),
                'allowedIds':[m['id'] for m in written['matchups']], 'eventLabel':args.event_label}
    manifest_path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(json.dumps({'output':str(output),'sourceLeagueJsonSha256':fingerprints['league'],
          'matchups':[{'id':m['id'],'pointCount':len(m['pbpCurve']['points']),
                       'first5':m['pbpCurve']['points'][:5], 'last5':m['pbpCurve']['points'][-5:]} for m in result['matchups']]},ensure_ascii=False,indent=2))
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ['season','week']:
        parser.add_argument('--'+name,type=int,required=True)
    for name in ['tag','league','pbp','espn-raw','games','players','expected-league-sha256','output']:
        parser.add_argument('--'+name,required=True)
    parser.add_argument('--event-label',required=True,help='Published NFL games label, for example KC@LA')
    parser.add_argument('--matchup-id',type=int,action='append',required=True)
    parser.add_argument('--generated-at',help='Fixed timezone-aware ISO8601 for byte-for-byte reproduction')
    args=parser.parse_args()
    try:
        export(args)
    except (ValueError,KeyError,TypeError,OSError) as exc:
        print('Export failed: '+str(exc),file=sys.stderr)
        return 1
    return 0

if __name__=='__main__':
    raise SystemExit(main())
