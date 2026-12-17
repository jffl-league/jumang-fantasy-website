"""NFL Play-by-Play high-frequency win-probability curve & WPA key-play engine."""

from __future__ import annotations

import contextlib
import logging
from typing import Any, cast

from src.pbp.labels import _format_window_label
from src.pbp.play_scoring import extract_matchup_starters, score_plays_for_starters
from src.pbp.simulation import simulate_single_matchup

logger = logging.getLogger("NflWinProbEvaluator")


class NflWinProbEvaluator:
    """Compute high-frequency NFL matchup win-probability curves from PBP."""

    ESPN_TEAM_REM_CV: float = 0.49
    CACHE_SCHEMA_VERSION: int = 3

    @classmethod
    def build_week_wp_trends(
        cls,
        matchups: list[dict[str, Any]],
        scoring_rules: dict[str, float] | None,
        week_pbp: dict[str, Any] | None,
        parsed_teams: list[dict[str, Any]] | None = None,
        pregame_proj_map: dict[int, float] | None = None,
        player_sigmas: dict[int, float] | None = None,
    ) -> dict[str, Any] | None:
        """Build per-matchup WP curves, key plays, and league Top 10 WPA plays."""
        if not matchups or not week_pbp:
            return None
        games_meta = cast(dict[str, dict[str, Any]], week_pbp.get("games") or {})
        plays = cast(list[dict[str, Any]], week_pbp.get("plays") or [])
        if not games_meta or not plays:
            return None
        pid_to_pro_tid: dict[int, int] = {}
        if parsed_teams:
            for t in parsed_teams:
                combined = list(t.get("starters") or []) + list(t.get("bench") or [])
                for p in combined:
                    pid_raw = p.get("id")
                    ptid_raw = p.get("pro_team_id")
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
            a_tid = int(gm["away_pro_tid"])
            h_tid = int(gm["home_pro_tid"])
            if gm.get("has_pbp"):
                team_to_game[a_tid] = gid
                team_to_game[h_tid] = gid
                opponent_pro_tid[a_tid] = h_tid
                opponent_pro_tid[h_tid] = a_tid
            elif not gm.get("is_completed"):
                pending_team_to_game[a_tid] = gid
                pending_team_to_game[h_tid] = gid
        pending_pro_tids = set(pending_team_to_game.keys())
        all_starters_by_key: dict[str, dict[str, Any]] = {}
        matchup_rosters: dict[str, dict[str, list[dict[str, Any]]]] = {}
        for m in matchups:
            mid_str = str(m.get("matchup_id"))
            a_list, h_list = cls._extract_matchup_starters(
                m,
                pid_to_pro_tid=pid_to_pro_tid,
                pregame_proj_map=pregame_proj_map,
                player_sigmas=player_sigmas,
                pending_pro_tids=pending_pro_tids,
            )
            matchup_rosters[mid_str] = {"away": a_list, "home": h_list}
            for s in a_list + h_list:
                all_starters_by_key[s["uid"]] = s
        play_impacts, final_event_totals, final_opp_allowed = cls._score_plays_for_starters(
            plays=plays,
            starters_by_uid=all_starters_by_key,
            team_to_game=team_to_game,
            opponent_pro_tid=opponent_pro_tid,
            rules=rules,
        )
        out_matchups: dict[str, dict[str, Any]] = {}
        league_swings: list[dict[str, Any]] = []
        for m in matchups:
            mid_str = str(m.get("matchup_id"))
            rosters = matchup_rosters.get(mid_str)
            if not rosters:
                continue
            chart_data = cls._simulate_single_matchup(
                matchup=m,
                away_starters=rosters["away"],
                home_starters=rosters["home"],
                games_meta=games_meta,
                team_to_game=team_to_game,
                pending_team_to_game=pending_team_to_game,
                opponent_pro_tid=opponent_pro_tid,
                windows=windows,
                plays=plays,
                play_impacts=play_impacts,
                final_event_totals=final_event_totals,
                final_opp_allowed=final_opp_allowed,
                rules=rules,
            )
            if chart_data:
                raw_cands = cast(list[dict[str, Any]], chart_data.pop("top_candidates", []) or [])
                away_abbr = str(m.get("away_abbr") or "AWAY")
                home_abbr = str(m.get("home_abbr") or "HOME")
                away_name = str(m.get("away_name") or away_abbr)
                home_name = str(m.get("home_name") or home_abbr)
                away_logo = str(m.get("away_logo") or "")
                home_logo = str(m.get("home_logo") or "")
                for cand in raw_cands:
                    actor_side = str(cand.get("actor_side") or cand.get("beneficiary") or "away")
                    prev_awp = float(
                        cand.get("prev_away_wp", float(cand["away_wp"]) - float(cand["delta_wp"]))
                    )
                    cur_awp = float(cand["away_wp"])
                    d_awp = float(cand["delta_wp"])
                    if actor_side == "away":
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
                    league_swings.append(
                        {
                            "matchup_id": m.get("matchup_id"),
                            "actor_side": actor_side,
                            "actor_team_name": actor_name,
                            "actor_team_abbr": actor_abbr,
                            "actor_team_logo": actor_logo,
                            "opp_team_name": opp_name,
                            "opp_team_abbr": opp_abbr,
                            "win_short": cand.get("win_short", ""),
                            "nfl_game": cand.get("nfl_game", ""),
                            "label": cand.get("label", ""),
                            "pts": float(cand.get("pts") or 0.0),
                            "actor_wp_before": wp_before,
                            "actor_wp_after": wp_after,
                            "actor_delta_wp": actor_d_wp,
                        }
                    )
                out_matchups[mid_str] = chart_data
        if not out_matchups:
            return None
        league_swings.sort(
            key=lambda item: (abs(float(item["actor_delta_wp"])), abs(float(item["pts"]))),
            reverse=True,
        )
        top_plays = league_swings[:10]
        return {
            "schema_version": cls.CACHE_SCHEMA_VERSION,
            "season": week_pbp.get("season"),
            "week": week_pbp.get("week"),
            "watermark": week_pbp.get("watermark"),
            "matchups": out_matchups,
            "top_plays": top_plays,
        }

    @staticmethod
    def _cluster_slate_windows(games_meta: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        valid_games = sorted(
            (gm for gm in games_meta.values() if gm.get("has_pbp") or not gm.get("is_completed")),
            key=lambda g: (float(g["kickoff_ts"]), str(g["game_id"])),
        )
        if not valid_games:
            return []
        clusters: list[dict[str, Any]] = []
        for gm in valid_games:
            k_ts = float(gm["kickoff_ts"])
            e_ts = float(gm["end_ts"])
            has_p = bool(gm.get("has_pbp"))
            if clusters and k_ts - float(clusters[-1]["first_kickoff_ts"]) <= 4500.0:
                clusters[-1]["end_ts"] = max(float(clusters[-1]["end_ts"]), e_ts)
                cast(list[str], clusters[-1]["game_ids"]).append(str(gm["game_id"]))
                clusters[-1]["has_pbp"] = bool(clusters[-1]["has_pbp"]) or has_p
            else:
                clusters.append(
                    {
                        "start_ts": k_ts,
                        "first_kickoff_ts": k_ts,
                        "end_ts": e_ts,
                        "label": _format_window_label(k_ts),
                        "game_ids": [str(gm["game_id"])],
                        "has_pbp": has_p,
                    }
                )
        seen_labels: dict[str, int] = {}
        for c in clusters:
            lbl = str(c["label"])
            seen_labels[lbl] = seen_labels.get(lbl, 0) + 1
        if any(cnt > 1 for cnt in seen_labels.values()):
            idx_tracker: dict[str, int] = {}
            for c in clusters:
                lbl = str(c["label"])
                if seen_labels[lbl] > 1:
                    idx_tracker[lbl] = idx_tracker.get(lbl, 0) + 1
                    c["label"] = f"{lbl}{idx_tracker[lbl]}"
        return clusters

    @staticmethod
    def _extract_matchup_starters(
        m: dict[str, Any],
        pid_to_pro_tid: dict[int, int],
        pregame_proj_map: dict[int, float] | None,
        player_sigmas: dict[int, float] | None,
        pending_pro_tids: set[int] | None = None,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        return extract_matchup_starters(
            m,
            pid_to_pro_tid=pid_to_pro_tid,
            pregame_proj_map=pregame_proj_map,
            player_sigmas=player_sigmas,
            pending_pro_tids=pending_pro_tids,
        )

    @staticmethod
    def _score_plays_for_starters(
        plays: list[dict[str, Any]],
        starters_by_uid: dict[str, dict[str, Any]],
        team_to_game: dict[int, str],
        opponent_pro_tid: dict[int, int],
        rules: dict[str, float],
    ) -> tuple[
        list[list[tuple[str, float, str]]], dict[str, float], dict[int, tuple[float, float]]
    ]:
        return score_plays_for_starters(
            plays=plays,
            starters_by_uid=starters_by_uid,
            team_to_game=team_to_game,
            opponent_pro_tid=opponent_pro_tid,
            rules=rules,
        )

    @classmethod
    def _simulate_single_matchup(
        cls,
        matchup: dict[str, Any],
        away_starters: list[dict[str, Any]],
        home_starters: list[dict[str, Any]],
        games_meta: dict[str, dict[str, Any]],
        team_to_game: dict[int, str],
        opponent_pro_tid: dict[int, int],
        windows: list[dict[str, Any]],
        plays: list[dict[str, Any]],
        play_impacts: list[list[tuple[str, float, str]]],
        final_event_totals: dict[str, float],
        final_opp_allowed: dict[int, tuple[float, float]],
        rules: dict[str, float],
        pending_team_to_game: dict[int, str] | None = None,
    ) -> dict[str, Any] | None:
        return simulate_single_matchup(
            matchup=matchup,
            away_starters=away_starters,
            home_starters=home_starters,
            games_meta=games_meta,
            team_to_game=team_to_game,
            opponent_pro_tid=opponent_pro_tid,
            windows=windows,
            plays=plays,
            play_impacts=play_impacts,
            final_event_totals=final_event_totals,
            final_opp_allowed=final_opp_allowed,
            rules=rules,
            pending_team_to_game=pending_team_to_game,
            espn_team_rem_cv=cls.ESPN_TEAM_REM_CV,
        )
