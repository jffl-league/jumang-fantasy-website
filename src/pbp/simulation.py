"""单场 Fantasy 对局逐档胜率曲线推演与关键跃变事件筛选。"""

from __future__ import annotations

import math
from typing import Any, cast

from src.pbp.labels import (
    _build_non_td_jump_label,
    _build_td_jump_label,
    _def_player_label,
    _fantasy_impact_role,
    _short_player_label,
)
from src.pbp.play_scoring import (
    INACTIVE_INJURY_STATUSES,
    _eval_dst_total_bracket,
    _norm_cdf,
)
from src.scoring.constants import get_nfl_pro_team_abbrev


def _build_window_layout(
    windows: list[dict[str, Any]],
    away_starters: list[dict[str, Any]],
    home_starters: list[dict[str, Any]],
    starter_any_game: dict[str, str | None],
) -> tuple[list[dict[str, Any]], list[set[str]]]:
    win_away_cnt: list[int] = []
    win_home_cnt: list[int] = []
    win_game_sets: list[set[str]] = []
    for w in windows:
        w_gset = set(cast(list[str], w["game_ids"]))
        win_game_sets.append(w_gset)
        win_away_cnt.append(
            sum(1 for s in away_starters if starter_any_game[str(s["uid"])] in w_gset)
        )
        win_home_cnt.append(
            sum(1 for s in home_starters if starter_any_game[str(s["uid"])] in w_gset)
        )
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
        win_layout.append(
            {
                "index": idx,
                "label": w["label"],
                "start_ts": float(w["start_ts"]),
                "end_ts": float(w["end_ts"]),
                "x0": round(nx0, 5),
                "x1": round(nx1, 5),
                "starter_count": win_starter_cnt[idx],
                "away_starters": win_away_cnt[idx],
                "home_starters": win_home_cnt[idx],
                "game_ids": win_game_sets[idx],
                "is_pending": not bool(w.get("has_pbp", True)),
            }
        )
    return win_layout, win_game_sets


def _map_jump_events(
    raw_jump_events: list[dict[str, Any]], samples: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """将原始事件映射到最近曲线节点索引（1-based），并按上限裁剪。"""
    jump_events: list[dict[str, Any]] = []
    sample_x = [float(pt["x"]) for pt in samples]
    seen_pid: set[int] = set()
    for re_ev in sorted(raw_jump_events, key=lambda e: float(e["x"])):
        pid = int(re_ev["playId"])
        if pid in seen_pid:
            continue
        seen_pid.add(pid)
        best_i = 0
        best_d = float("inf")
        for si, sx in enumerate(sample_x):
            d = abs(sx - float(re_ev["x"]))
            if d < best_d:
                best_d = d
                best_i = si
        point_index = best_i + 1
        if point_index < 2:
            point_index = 2 if len(sample_x) >= 2 else point_index
        if point_index > len(sample_x):
            continue
        jump_events.append(
            {
                "actor": re_ev.get("actor"),
                "actorRole": re_ev.get("actorRole"),
                "subject": re_ev.get("subject") or re_ev.get("actor"),
                "subjectRole": re_ev.get("subjectRole"),
                "target": re_ev.get("target"),
                "label": re_ev.get("label"),
                "isTouchdown": bool(re_ev.get("isTouchdown")),
                "impact": int(re_ev.get("impact") or 0),
                "pointIndex": point_index,
                "t": round(sample_x[point_index - 1], 6),
                "category": "play",
                "playId": pid,
                "gameId": re_ev.get("gameId"),
                "side": re_ev.get("rosterSide"),
                "rosterSide": re_ev.get("rosterSide"),
                "nflTeam": re_ev.get("nflTeam"),
                "isContext": bool(re_ev.get("isContext")),
                "deltaWp": re_ev.get("deltaWp"),
                "source": f"nflverse pbp {re_ev.get('gameId')} play {pid}",
            }
        )
    jump_events.sort(key=lambda e: e["t"])
    if len(jump_events) > 24:
        td_evs = [e for e in jump_events if e.get("isTouchdown")]
        non_evs = [e for e in jump_events if not e.get("isTouchdown")]
        non_evs.sort(key=lambda e: abs(float(e.get("deltaWp") or 0.0)), reverse=True)
        keep = td_evs + non_evs[: max(0, 24 - len(td_evs))]
        jump_events = sorted(keep, key=lambda e: e["t"])
    return jump_events


def _collect_td_jump_event(
    *,
    ev: dict[str, Any],
    gid: str,
    p_idx: int,
    ts: float,
    w_idx: int,
    delta_wp: float,
    top_scorer: tuple[str, float, str],
    uid_side: dict[str, str],
    uid_name: dict[str, str],
    x_pos: float,
    passer_l: str,
    receiver_l: str,
    rusher_l: str,
) -> dict[str, Any]:
    nfl_ev = get_nfl_pro_team_abbrev(int(ev["pos_tid"]))
    actor_uid, actor_pts, actor_impact_lbl = top_scorer
    actor = _short_player_label(str(uid_name.get(actor_uid, ""))) or nfl_ev
    role = _fantasy_impact_role(actor_impact_lbl)
    lbl, td_impact = _build_td_jump_label(
        actor,
        role,
        actor_pts,
        actor_impact_lbl,
        ev,
        passer_l=passer_l,
        receiver_l=receiver_l,
        rusher_l=rusher_l,
    )
    td_nfl = get_nfl_pro_team_abbrev(int(ev["def_tid"])) if role == "defender" else nfl_ev
    return {
        "x": x_pos,
        "ts": ts,
        "playId": int(ev.get("play_id") or p_idx),
        "gameId": gid,
        "qtr": int(ev.get("qtr") or 0),
        "nflTeam": td_nfl,
        "rosterSide": uid_side[actor_uid],
        "isContext": False,
        "isTouchdown": True,
        "impact": td_impact,
        "label": lbl,
        "actor": actor,
        "subject": actor,
        "subjectRole": role,
        "actorRole": "scorer",
        "target": None,
        "deltaWp": round(delta_wp, 4),
    }


def _collect_non_td_jump_event(
    *,
    ev: dict[str, Any],
    gid: str,
    p_idx: int,
    ts: float,
    delta_wp: float,
    top_scorer: tuple[str, float, str],
    play_impacts_row: list[tuple[str, float, str]],
    uid_side: dict[str, str],
    uid_name: dict[str, str],
    x_pos: float,
    passer_l: str,
    receiver_l: str,
    rusher_l: str,
) -> dict[str, Any]:
    nfl_ev2 = get_nfl_pro_team_abbrev(int(ev["pos_tid"]))
    named_def = ""
    def_kw: tuple[str, ...] = ()
    if ev.get("int"):
        named_def = str(ev.get("int_player") or "")
        def_kw = ("抄截",)
    elif ev.get("sack"):
        named_def = " + ".join(
            x
            for x in [str(ev.get("sack_player") or "")]
            + [str(x or "") for x in (ev.get("half_sacks") or [])]
            if x
        )
        def_kw = ("擒杀",)
    elif ev.get("fumble_lost"):
        if (
            str(ev.get("fumble_recover_team") or "").upper()
            == str(ev.get("def_team") or "").upper()
        ):
            named_def = str(ev.get("fumble_recoverer") or "")
        def_kw = ("拾回掉球", "迫使掉球", "防守组夺球")
    def_short = _def_player_label(named_def) if named_def else ""
    actor2_uid, actor2_pts, actor2_impact_lbl = top_scorer
    actor2 = _short_player_label(str(uid_name.get(actor2_uid, ""))) or nfl_ev2
    role2 = _fantasy_impact_role(actor2_impact_lbl)
    lbl2 = _build_non_td_jump_label(
        actor2,
        role2,
        actor2_impact_lbl,
        ev,
        named_def=named_def,
        def_short=def_short,
        passer_l=passer_l,
        receiver_l=receiver_l,
        rusher_l=rusher_l,
        nfl_ev=nfl_ev2,
    )
    def_uid_in_matchup = None
    if def_kw:
        for uid, pts, lb in play_impacts_row:
            if pts <= 0 or uid not in uid_side or not any(k in lb for k in def_kw):
                continue
            token = lb.split(" ", 1)[0]
            if (def_short and token == def_short) or (not named_def and "D/ST" in token):
                def_uid_in_matchup = uid
                break
    if def_uid_in_matchup is not None:
        actor2_uid, actor2_pts = (
            def_uid_in_matchup,
            next(pts for uid, pts, _ in play_impacts_row if uid == def_uid_in_matchup),
        )
        actor2 = _short_player_label(str(uid_name.get(actor2_uid, ""))) or nfl_ev2
    is_def_actor = role2 == "defender" or def_uid_in_matchup is not None
    subject_role2 = "defender" if is_def_actor else role2
    nfl_ev2_final = get_nfl_pro_team_abbrev(int(ev["def_tid"])) if is_def_actor else nfl_ev2
    return {
        "x": x_pos,
        "ts": ts,
        "playId": int(ev.get("play_id") or p_idx),
        "gameId": gid,
        "qtr": int(ev.get("qtr") or 0),
        "nflTeam": nfl_ev2_final,
        "rosterSide": uid_side[actor2_uid],
        "isContext": False,
        "isTouchdown": False,
        "impact": 1 if actor2_pts >= 0 else -1,
        "label": lbl2,
        "actor": actor2,
        "subject": actor2,
        "subjectRole": subject_role2,
        "actorRole": "scorer",
        "target": None,
        "deltaWp": round(delta_wp, 4),
    }


def simulate_single_matchup(
    *,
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
    espn_team_rem_cv: float = 0.49,
) -> dict[str, Any] | None:
    """沿真实比赛时间轴推演单场 Fantasy 对局的胜率曲线、时间窗汇总与跃变事件。"""
    all_starters = [("away", s) for s in away_starters] + [("home", s) for s in home_starters]
    if not all_starters:
        return None
    pend_map = pending_team_to_game or {}
    uid_side: dict[str, str] = {str(s["uid"]): side for side, s in all_starters}
    uid_name: dict[str, str] = {
        str(s["uid"]): str(s.get("name") or "") for _side, s in all_starters
    }
    starter_game: dict[str, str | None] = {}
    starter_pending_game: dict[str, str | None] = {}
    starter_any_game: dict[str, str | None] = {}
    relevant_games: set[str] = set()
    for _side, s in all_starters:
        uid = str(s["uid"])
        ptid_raw = s.get("pro_tid")
        ptid = int(ptid_raw) if ptid_raw is not None else None
        gid = team_to_game.get(ptid) if ptid else None
        is_inactive_zero = (
            s.get("injury_status", "ACTIVE") in INACTIVE_INJURY_STATUSES
            and float(s["proj"]) <= 0.0
            and abs(float(s["raw_actual"])) < 1e-06
        )
        pend_gid = (
            pend_map.get(ptid)
            if ptid
            and gid is None
            and not is_inactive_zero
            and (float(s["proj"]) > 0.0 or abs(float(s["raw_actual"])) > 1e-06)
            else None
        )
        starter_game[uid] = gid
        starter_pending_game[uid] = pend_gid
        starter_any_game[uid] = gid or pend_gid
        if gid:
            relevant_games.add(gid)
    if not relevant_games and not any(starter_pending_game.values()):
        return None

    away_rem_starters = sum(
        1 for s in away_starters if starter_pending_game[str(s["uid"])] is not None
    )
    home_rem_starters = sum(
        1 for s in home_starters if starter_pending_game[str(s["uid"])] is not None
    )
    exp_base_pa, exp_base_ya = (22.5, 335.0)
    base_exp_bracket = _eval_dst_total_bracket(exp_base_pa, exp_base_ya, rules)
    residuals: dict[str, float] = {}
    pbp_full_final: dict[str, float] = {}
    dst_event_proj: dict[str, float] = {}
    for _side, s in all_starters:
        uid = str(s["uid"])
        ptid_raw = s.get("pro_tid")
        gid = starter_game[uid]
        ev_tot = float(final_event_totals.get(uid, 0.0))
        if gid is not None and s["position"] == "D/ST" and ptid_raw is not None:
            fin_pa, fin_ya = final_opp_allowed.get(int(ptid_raw), (exp_base_pa, exp_base_ya))
            fin_brk = _eval_dst_total_bracket(fin_pa, fin_ya, rules)
            pbp_tot = ev_tot + fin_brk
            dst_event_proj[uid] = max(0.0, float(s["proj"]) - base_exp_bracket)
        else:
            pbp_tot = ev_tot
        pbp_full_final[uid] = round(pbp_tot, 2)
        residuals[uid] = float(s["actual"]) - pbp_tot if gid is not None else 0.0

    win_layout, win_game_sets = _build_window_layout(
        windows, away_starters, home_starters, starter_any_game
    )

    def _map_ts_to_x(ts: float, w_idx: int) -> float:
        wl = win_layout[w_idx]
        dur = max(60.0, float(wl["end_ts"]) - float(wl["start_ts"]))
        ratio = max(0.0, min(1.0, (ts - float(wl["start_ts"])) / dur))
        x0 = float(wl["x0"])
        x1 = float(wl["x1"])
        return round(x0 + ratio * (x1 - x0), 5)

    game_to_win_idx: dict[str, int] = {}
    for idx, gset in enumerate(win_game_sets):
        for gid in gset:
            game_to_win_idx[gid] = idx

    game_prog: dict[str, float] = dict.fromkeys(relevant_games, 0.0)
    pbp_acc: dict[str, float] = {str(s["uid"]): 0.0 for _, s in all_starters}
    live_allowed: dict[int, tuple[float, float]] = {tid: (0.0, 0.0) for tid in opponent_pro_tid}
    _export_sigma = 0.0

    def _eval_state(global_u: float = 0.0) -> tuple[float, float, float]:
        nonlocal _export_sigma
        mu_a, mu_h = (0.0, 0.0)
        rem_proj_a, rem_proj_h = (0.0, 0.0)
        min_indep_var_a, min_indep_var_h = (0.0, 0.0)
        act_a, act_h = (0.0, 0.0)
        open_a, open_h = (0, 0)
        any_open_game = False
        for side, s in all_starters:
            uid = str(s["uid"])
            gid = starter_game[uid]
            pend_gid = starter_pending_game[uid]
            ptid_raw = s.get("pro_tid")
            if pend_gid is not None:
                cur_pts = 0.0
                rem_frac = 1.0
                exp_pts = float(s["proj"])
                any_open_game = True
            elif gid is None:
                if abs(float(s["actual"])) < 1e-06:
                    cur_pts = 0.0
                    rem_frac = 0.0
                else:
                    cur_pts = global_u * float(s["actual"])
                    rem_frac = max(0.0, 1.0 - global_u)
                exp_pts = cur_pts + rem_frac * float(s["proj"])
            else:
                u = game_prog.get(gid, 0.0)
                rem_frac = max(0.0, 1.0 - u)
                if rem_frac > 0.0001:
                    any_open_game = True
                if s["position"] == "D/ST" and ptid_raw is not None:
                    if u <= 0.0:
                        cur_pts = 0.0
                        exp_pts = float(s["proj"])
                    else:
                        cur_pa, cur_ya = live_allowed.get(int(ptid_raw), (0.0, 0.0))
                        live_brk = _eval_dst_total_bracket(cur_pa, cur_ya, rules)
                        cur_pts = pbp_acc[uid] + live_brk + u * residuals[uid]
                        proj_fin_pa = cur_pa + rem_frac * exp_base_pa
                        proj_fin_ya = cur_ya + rem_frac * exp_base_ya
                        proj_fin_brk = _eval_dst_total_bracket(proj_fin_pa, proj_fin_ya, rules)
                        exp_pts = (
                            pbp_acc[uid]
                            + u * residuals[uid]
                            + proj_fin_brk
                            + rem_frac * dst_event_proj.get(uid, float(s["proj"]))
                        )
                else:
                    cur_pts = pbp_acc[uid] + u * residuals[uid]
                    exp_pts = cur_pts + rem_frac * float(s["proj"])
            rem_p = rem_frac * float(s["proj"])
            indep_v = rem_frac * (0.38 * max(float(s["proj"]), 4.0)) ** 2
            if side == "away":
                act_a += cur_pts
                mu_a += exp_pts
                rem_proj_a += rem_p
                min_indep_var_a += indep_v
                if rem_frac > 0.0001 and float(s["proj"]) > 0.0:
                    open_a += 1
            else:
                act_h += cur_pts
                mu_h += exp_pts
                rem_proj_h += rem_p
                min_indep_var_h += indep_v
                if rem_frac > 0.0001 and float(s["proj"]) > 0.0:
                    open_h += 1
        sig_a = max(espn_team_rem_cv * rem_proj_a, math.sqrt(min_indep_var_a))
        sig_h = max(espn_team_rem_cv * rem_proj_h, math.sqrt(min_indep_var_h))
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
        gid = str(ev["game_id"])
        if gid in relevant_games:
            timeline_events.append((float(ev["wall_ts"]), 0, gid, p_idx))
    for gid in sorted(relevant_games):
        timeline_events.append((float(games_meta[gid]["end_ts"]), 1, gid, -1))
    timeline_events.sort(key=lambda x: (x[0], x[1], x[3]))

    lead_pad = 0.025
    wp0, sc_a0, sc_h0 = _eval_state(0.0)
    samples: list[dict[str, Any]] = [
        {
            "x": 0.0,
            "away_wp": round(wp0, 4),
            "away_score": round(sc_a0, 8),
            "home_score": round(sc_h0, 8),
            "win_idx": -1,
            "sigma": _export_sigma,
        },
        {
            "x": round(lead_pad, 5),
            "away_wp": round(wp0, 4),
            "away_score": round(sc_a0, 8),
            "home_score": round(sc_h0, 8),
            "win_idx": 0,
            "sigma": _export_sigma,
        },
    ]
    swing_candidates: list[dict[str, Any]] = []
    raw_jump_events: list[dict[str, Any]] = []
    last_recorded_ts = -1e12
    last_recorded_wp = wp0
    prev_wp = wp0

    for ts, kind, gid, p_idx in timeline_events:
        w_idx = game_to_win_idx.get(gid, 0)
        scored_on_play = False
        side_impacts: dict[str, list[tuple[float, str]]] = {"away": [], "home": []}
        ev: dict[str, Any] = {}
        if kind == 0:
            ev = plays[p_idx]
            if float(ev["progress"]) > game_prog[gid]:
                game_prog[gid] = float(ev["progress"])
            def_tid = int(ev["def_tid"])
            pos_tid = int(ev["pos_tid"])
            prev_pa, prev_ya = live_allowed.get(def_tid, (0.0, 0.0))
            new_pa = max(prev_pa, float(ev.get("pos_live_pts", prev_pa)))
            new_ya = max(prev_ya, float(ev.get("pos_cum_yds", prev_ya)))
            if new_pa != prev_pa or new_ya != prev_ya:
                old_brk = _eval_dst_total_bracket(prev_pa, prev_ya, rules)
                new_brk = _eval_dst_total_bracket(new_pa, new_ya, rules)
                live_allowed[def_tid] = (new_pa, new_ya)
                if abs(new_brk - old_brk) >= 0.5:
                    scored_on_play = True
            if pos_tid in live_allowed:
                ppa, pya = live_allowed[pos_tid]
                npa = max(ppa, float(ev.get("def_live_pts", ppa)))
                if npa != ppa:
                    live_allowed[pos_tid] = (npa, pya)
                    scored_on_play = True
            for uid, d_pts, lbl in play_impacts[p_idx]:
                if uid in uid_side:
                    pbp_acc[uid] += d_pts
                    scored_on_play = True
                    side_impacts[uid_side[uid]].append((d_pts, lbl))
        else:
            game_prog[gid] = 1.0
            scored_on_play = True

        avg_u = sum(game_prog.values()) / max(1, len(game_prog))
        cur_wp, cur_a, cur_h = _eval_state(global_u=avg_u)
        delta_wp = cur_wp - prev_wp
        passer_l = _short_player_label(str(ev.get("passer_name") or "")) if kind == 0 else ""
        receiver_l = _short_player_label(str(ev.get("receiver_name") or "")) if kind == 0 else ""
        rusher_l = _short_player_label(str(ev.get("rusher_name") or "")) if kind == 0 else ""

        scorers = (
            [(u, dp, lb) for u, dp, lb in play_impacts[p_idx] if u in uid_side] if kind == 0 else []
        )
        top_scorer = max(scorers, key=lambda z: abs(z[1])) if scorers else None
        if kind == 0 and bool(ev.get("td")) and top_scorer is not None:
            raw_jump_events.append(
                _collect_td_jump_event(
                    ev=ev,
                    gid=gid,
                    p_idx=p_idx,
                    ts=ts,
                    w_idx=w_idx,
                    delta_wp=delta_wp,
                    top_scorer=top_scorer,
                    uid_side=uid_side,
                    uid_name=uid_name,
                    x_pos=_map_ts_to_x(ts, w_idx),
                    passer_l=passer_l,
                    receiver_l=receiver_l,
                    rusher_l=rusher_l,
                )
            )
        if (
            kind == 0
            and not bool(ev.get("td"))
            and abs(delta_wp) >= 0.015
            and top_scorer is not None
        ):
            raw_jump_events.append(
                _collect_non_td_jump_event(
                    ev=ev,
                    gid=gid,
                    p_idx=p_idx,
                    ts=ts,
                    delta_wp=delta_wp,
                    top_scorer=top_scorer,
                    play_impacts_row=play_impacts[p_idx],
                    uid_side=uid_side,
                    uid_name=uid_name,
                    x_pos=_map_ts_to_x(ts, w_idx),
                    passer_l=passer_l,
                    receiver_l=receiver_l,
                    rusher_l=rusher_l,
                )
            )

        if kind == 0 and abs(delta_wp) >= 0.012:
            beneficiary = "away" if delta_wp > 0 else "home"
            other_side = "home" if beneficiary == "away" else "away"
            ben_pos = [(pts, lb) for pts, lb in side_impacts[beneficiary] if pts > 0 and lb]
            opp_neg = [(pts, lb) for pts, lb in side_impacts[other_side] if pts < 0 and lb]
            sum_ben_pos = sum(p for p, _ in ben_pos)
            max_opp_neg = max((abs(p) for p, _ in opp_neg), default=0.0)
            chosen_lbl = ""
            chosen_pts = 0.0
            actor_side = beneficiary
            if ben_pos and sum_ben_pos >= max_opp_neg:
                ben_pos.sort(key=lambda item: abs(item[0]), reverse=True)
                if len(ben_pos) >= 2 and abs(ben_pos[1][0]) >= 3.0:
                    p1_name = ben_pos[0][1].split(" ", 1)[0]
                    p2_name = ben_pos[1][1].split(" ", 1)[0]
                    action_tail = ben_pos[0][1].split(" ", 1)[1] if " " in ben_pos[0][1] else ""
                    chosen_lbl = f"{p1_name}+{p2_name} {action_tail}".strip()
                    chosen_pts = ben_pos[0][0] + ben_pos[1][0]
                else:
                    chosen_pts, chosen_lbl = ben_pos[0]
            elif opp_neg:
                opp_neg.sort(key=lambda item: abs(item[0]), reverse=True)
                chosen_pts, chosen_lbl = opp_neg[0]
                actor_side = other_side
            if chosen_lbl:
                x_pos = _map_ts_to_x(ts, w_idx)
                win_short = (
                    str(win_layout[w_idx]["label"])
                    .replace("夜赛", "夜")
                    .replace("早场", "早")
                    .replace("下午", "午")
                )
                gm_info = games_meta.get(gid) or {}
                nfl_game = f"{gm_info.get('away_abbrev', '?')}@{gm_info.get('home_abbrev', '?')}"
                swing_candidates.append(
                    {
                        "ts": ts,
                        "x": x_pos,
                        "prev_away_wp": round(prev_wp, 4),
                        "away_wp": round(cur_wp, 4),
                        "delta_wp": round(delta_wp, 4),
                        "beneficiary": beneficiary,
                        "actor_side": actor_side,
                        "pts": round(chosen_pts, 1),
                        "win_short": win_short,
                        "nfl_game": nfl_game,
                        "label": chosen_lbl,
                    }
                )
        if (
            scored_on_play
            or ts - last_recorded_ts >= 75.0
            or abs(cur_wp - last_recorded_wp) >= 0.004
        ):
            x_pos = _map_ts_to_x(ts, w_idx)
            if x_pos < float(samples[-1]["x"]):
                x_pos = float(samples[-1]["x"])
            samples.append(
                {
                    "x": x_pos,
                    "away_wp": round(cur_wp, 4),
                    "away_score": round(cur_a, 8),
                    "home_score": round(cur_h, 8),
                    "win_idx": w_idx,
                    "sigma": _export_sigma,
                }
            )
            last_recorded_ts = ts
            last_recorded_wp = cur_wp
        prev_wp = cur_wp

    off_away = round(float(matchup.get("away_actual") or 0.0), 8)
    off_home = round(float(matchup.get("home_actual") or 0.0), 8)
    played_win_indices = [int(wl["index"]) for wl in win_layout if not wl["is_pending"]]
    last_played_win_idx = played_win_indices[-1] if played_win_indices else len(win_layout) - 1
    has_trailing_pending = last_played_win_idx < len(win_layout) - 1
    pre_pend_x = float(win_layout[last_played_win_idx]["x1"]) if has_trailing_pending else 1.0
    all_played_games_done = all(
        bool(games_meta[gid].get("is_completed", True)) for gid in relevant_games
    )
    any_pend_live = any(
        s["has_played"] or abs(float(s["raw_actual"])) > 1e-06
        for _, s in all_starters
        if starter_pending_game[str(s["uid"])] is not None
    )
    if float(samples[-1]["x"]) > pre_pend_x:
        samples[-1]["x"] = pre_pend_x
    pre_pend_wp, _pre_pend_a, _pre_pend_h = _eval_state(global_u=1.0)
    if any_pend_live and has_trailing_pending:
        raise ValueError(
            "PBP coverage incomplete for played starters; no synthetic live bridge exported"
        )

    is_matchup_final = bool(matchup.get("is_completed")) or (
        away_rem_starters == 0 and home_rem_starters == 0 and all_played_games_done
    )
    if is_matchup_final:
        if off_away > off_home:
            final_wp = 1.0
        elif off_home > off_away:
            final_wp = 0.0
        else:
            final_wp = 0.5
    else:
        final_wp = round(pre_pend_wp, 4)
    samples.append(
        {
            "x": pre_pend_x,
            "away_wp": final_wp,
            "away_score": off_away,
            "home_score": off_home,
            "win_idx": last_played_win_idx,
            "sigma": _export_sigma,
        }
    )

    window_summaries: list[dict[str, Any]] = []
    for wl in win_layout:
        w_idx = int(wl["index"])
        w_pts = [pt for pt in samples if int(pt["win_idx"]) <= w_idx]
        last_pt = w_pts[-1] if w_pts else samples[0]
        window_summaries.append(
            {
                "label": wl["label"],
                "x0": wl["x0"],
                "x1": wl["x1"],
                "starter_count": wl["starter_count"],
                "away_starters": wl["away_starters"],
                "home_starters": wl["home_starters"],
                "away_score": last_pt["away_score"],
                "home_score": last_pt["home_score"],
                "is_pending": wl["is_pending"],
                "is_live": bool(wl.get("is_live", False)),
            }
        )

    diagnostics: list[dict[str, Any]] = []
    for side, s in all_starters:
        uid = str(s["uid"])
        diagnostics.append(
            {
                "side": side,
                "slot": s["slot"],
                "name": s["name"],
                "position": s["position"],
                "pro_tid": s["pro_tid"],
                "has_game": starter_game[uid] is not None,
                "is_pending": starter_pending_game[uid] is not None,
                "proj": round(float(s["proj"]), 1),
                "pbp_pts": round(float(pbp_full_final.get(uid, 0.0)), 1),
                "actual": round(float(s["raw_actual"]), 1),
                "residual": round(float(residuals.get(uid, 0.0)), 1),
            }
        )

    swing_candidates.sort(key=lambda item: abs(float(item["delta_wp"])), reverse=True)
    top_candidates = [
        {k: v for k, v in cand.items() if k != "ts"} for cand in swing_candidates[:12]
    ]
    picked_swings: list[dict[str, Any]] = []
    for cand in swing_candidates:
        if len(picked_swings) >= 6:
            break
        if len(picked_swings) >= 4 and abs(float(cand["delta_wp"])) < 0.018:
            break
        if any(abs(float(cand["x"]) - float(ex["x"])) < 0.016 for ex in picked_swings):
            continue
        picked_swings.append(dict(cand))
    best_swing: dict[str, Any] | None = None
    if picked_swings:
        top_one = max(picked_swings, key=lambda item: abs(float(item["delta_wp"])))
        top_ts = float(top_one["ts"])
        picked_swings.sort(key=lambda item: float(item["ts"]))
        for idx_k, item in enumerate(picked_swings, 1):
            item["seq"] = idx_k
            item["is_mvp_swing"] = float(item["ts"]) == top_ts
            item.pop("ts", None)
        best_swing = dict(top_one)
        best_swing.pop("ts", None)

    jump_events = _map_jump_events(raw_jump_events, samples)
    return {
        "matchup_id": matchup.get("matchup_id"),
        "away_abbr": matchup.get("away_abbr", "AWAY"),
        "home_abbr": matchup.get("home_abbr", "HOME"),
        "away_pregame_proj": round(float(matchup.get("away_pregame_proj") or 0.0), 1),
        "home_pregame_proj": round(float(matchup.get("home_pregame_proj") or 0.0), 1),
        "away_actual": off_away,
        "home_actual": off_home,
        "pregame_away_wp": round(wp0, 4),
        "final_away_wp": final_wp,
        "is_final": is_matchup_final,
        "away_rem_starters": away_rem_starters,
        "home_rem_starters": home_rem_starters,
        "windows": window_summaries,
        "points": samples,
        "swing_play": best_swing,
        "key_plays": picked_swings,
        "top_candidates": top_candidates,
        "jump_events": jump_events,
        "diagnostics": diagnostics,
        "exportResiduals": residuals,
        "exportPbpTotals": pbp_full_final,
        "exportStarters": all_starters,
    }
