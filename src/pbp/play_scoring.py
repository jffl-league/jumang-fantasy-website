"""首发解析、D/ST 分档计分与逐档 Play 得分归因。"""

from __future__ import annotations

import math
from typing import Any, cast

from src.pbp.extractor import build_initial_last_key
from src.pbp.labels import _short_player_label
from src.scoring.constants import resolve_nfl_pro_team_id

INACTIVE_INJURY_STATUSES: frozenset[str] = frozenset(
    {"OUT", "INJURY_RESERVE", "IR", "SUSPENSION", "DOUBTFUL"}
)
DST_NAME_TO_ABBREV: dict[str, str] = {
    "falcons": "ATL",
    "bills": "BUF",
    "bears": "CHI",
    "bengals": "CIN",
    "browns": "CLE",
    "cowboys": "DAL",
    "broncos": "DEN",
    "lions": "DET",
    "packers": "GB",
    "titans": "TEN",
    "colts": "IND",
    "chiefs": "KC",
    "raiders": "LV",
    "rams": "LAR",
    "dolphins": "MIA",
    "vikings": "MIN",
    "patriots": "NE",
    "saints": "NO",
    "giants": "NYG",
    "jets": "NYJ",
    "eagles": "PHI",
    "cardinals": "ARI",
    "steelers": "PIT",
    "chargers": "LAC",
    "49ers": "SF",
    "seahawks": "SEA",
    "buccaneers": "TB",
    "commanders": "WSH",
    "panthers": "CAR",
    "jaguars": "JAX",
    "ravens": "BAL",
    "texans": "HOU",
}
POS_SIGMA_PRIORS: dict[str, tuple[float, float]] = {
    "QB": (7.5, 0.3),
    "RB": (6.2, 0.42),
    "WR": (6.5, 0.46),
    "TE": (5.2, 0.46),
    "K": (3.8, 0.42),
    "D/ST": (6.2, 0.38),
    "LB": (4.8, 0.34),
    "DL": (5.2, 0.48),
    "DE": (5.2, 0.48),
    "DT": (5.0, 0.48),
    "DB": (5.0, 0.44),
    "CB": (5.0, 0.45),
    "S": (5.0, 0.43),
    "DP": (5.0, 0.4),
}


def _norm_cdf(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def _eval_dst_pts_bracket(pts_allowed: float, rules: dict[str, float]) -> float:
    if not any(k.startswith("D/ST ") and "Pts Allowed" in k for k in rules):
        return 0.0
    p = round(max(0.0, pts_allowed))
    if p == 0:
        return float(rules.get("D/ST 0 Pts Allowed", 0.0))
    if p <= 6:
        return float(rules.get("D/ST 1-6 Pts Allowed", 0.0))
    if p <= 13:
        return float(rules.get("D/ST 7-13 Pts Allowed", 0.0))
    if p <= 17:
        return float(rules.get("D/ST 14-17 Pts Allowed", 0.0))
    if p <= 27:
        return float(rules.get("D/ST 18-27 Pts Allowed", 0.0))
    if p <= 34:
        return float(rules.get("D/ST 28-34 Pts Allowed", 0.0))
    if p <= 45:
        return float(rules.get("D/ST 35-45 Pts Allowed", 0.0))
    return float(rules.get("D/ST 46+ Pts Allowed", 0.0))


def _eval_dst_yds_bracket(yds_allowed: float, rules: dict[str, float]) -> float:
    if not any(k.startswith("D/ST ") and "Yds Allowed" in k for k in rules):
        return 0.0
    y = max(0.0, yds_allowed)
    if y < 100:
        return float(rules.get("D/ST <100 Yds Allowed", 0.0))
    if y < 200:
        return float(rules.get("D/ST 100-199 Yds Allowed", 0.0))
    if y < 300:
        return float(rules.get("D/ST 200-299 Yds Allowed", 0.0))
    if y < 350:
        return float(rules.get("D/ST 300-349 Yds Allowed", 0.0))
    if y < 400:
        return float(rules.get("D/ST 350-399 Yds Allowed", 0.0))
    if y < 450:
        return float(rules.get("D/ST 400-449 Yds Allowed", 0.0))
    if y < 500:
        return float(rules.get("D/ST 450-499 Yds Allowed", 0.0))
    if y < 550:
        return float(rules.get("D/ST 500-549 Yds Allowed", 0.0))
    return float(rules.get("D/ST 550+ Yds Allowed", 0.0))


def _eval_dst_total_bracket(
    pts_allowed: float, yds_allowed: float, rules: dict[str, float]
) -> float:
    return _eval_dst_pts_bracket(pts_allowed, rules) + _eval_dst_yds_bracket(yds_allowed, rules)


def _infer_starter_pro_tid(
    starter: dict[str, Any], pid_to_pro_tid: dict[int, int] | None = None
) -> int | None:
    raw_tid = starter.get("pro_team_id")
    if raw_tid is not None:
        try:
            tid = int(raw_tid)
            if tid > 0:
                return tid
        except (ValueError, TypeError):
            pass
    pid = starter.get("id")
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
    nm_low = str(starter.get("name") or "").lower()
    pos_or_slot = str(starter.get("position") or starter.get("slot") or "").upper()
    if pos_or_slot == "D/ST" or "d/st" in nm_low:
        for mascot, abbr in DST_NAME_TO_ABBREV.items():
            if mascot in nm_low:
                return resolve_nfl_pro_team_id(abbr)
    return None


def _estimate_starter_sigma(
    starter: dict[str, Any], player_sigmas: dict[int, float] | None = None
) -> float:
    pid = starter.get("id")
    if player_sigmas and pid is not None:
        try:
            custom = player_sigmas.get(int(pid))
            if custom is not None and custom > 1.0:
                return float(custom)
        except (ValueError, TypeError):
            pass
    pos = str(starter.get("position") or starter.get("slot") or "FLEX").upper()
    floor_s, cv = POS_SIGMA_PRIORS.get(pos, (5.8, 0.42))
    proj = max(0.0, float(starter.get("proj") or 0.0))
    actual = float(starter.get("actual") or 0.0)
    if proj <= 0.0 and actual == 0.0 and not starter.get("has_played"):
        return 0.5
    return max(floor_s, cv * max(proj, 6.0))


def extract_matchup_starters(
    m: dict[str, Any],
    pid_to_pro_tid: dict[int, int],
    pregame_proj_map: dict[int, float] | None,
    player_sigmas: dict[int, float] | None,
    pending_pro_tids: set[int] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """解析对局双方的首发名单、预计分与残差目标。"""
    away_raw: list[tuple[int, dict[str, Any]]] = []
    home_raw: list[tuple[int, dict[str, Any]]] = []
    for idx, duel in enumerate(cast(list[dict[str, Any]], m.get("duels") or [])):
        pa = duel.get("away_player")
        ph = duel.get("home_player")
        if isinstance(pa, dict):
            away_raw.append((idx, cast(dict[str, Any], pa)))
        if isinstance(ph, dict):
            home_raw.append((idx, cast(dict[str, Any], ph)))

    def _build_side(
        items: list[tuple[int, dict[str, Any]]],
        side_prefix: str,
        team_pregame_total: float,
        team_actual_total: float,
    ) -> list[dict[str, Any]]:
        built: list[dict[str, Any]] = []
        for slot_idx, p in items:
            pid = p.get("id")
            pid_int: int | None = None
            if pid is not None:
                try:
                    pid_int = int(pid)
                except (ValueError, TypeError):
                    pid_int = None
            proj = float(p.get("proj") or 0.0)
            if (
                proj <= 0.0
                and pid_int is not None
                and pregame_proj_map
                and pid_int in pregame_proj_map
            ):
                proj = float(pregame_proj_map[pid_int])
            actual = float(p.get("actual") or 0.0)
            pos = str(p.get("position") or p.get("slot") or "FLEX").upper()
            pro_tid = _infer_starter_pro_tid(p, pid_to_pro_tid=pid_to_pro_tid)
            uid = (
                f"pid:{pid_int}"
                if pid_int is not None
                else f"{side_prefix}:{m.get('matchup_id')}:{slot_idx}:{p.get('name')}"
            )
            built.append(
                {
                    "uid": uid,
                    "espn_id": pid_int,
                    "name": str(p.get("name") or "Player"),
                    "slot": str(p.get("slot") or pos),
                    "position": pos,
                    "pro_tid": pro_tid,
                    "proj": max(0.0, proj),
                    "raw_actual": actual,
                    "actual": actual,
                    "has_played": bool(p.get("has_played")) or actual != 0.0,
                    "injury_status": str(p.get("injury_status") or "ACTIVE").upper(),
                    "sigma": _estimate_starter_sigma(p, player_sigmas=player_sigmas),
                    "init_last": build_initial_last_key(str(p.get("name") or "")),
                }
            )
        sum_proj = sum(float(x["proj"]) for x in built)
        if team_pregame_total > 0.0 and sum_proj > 0.0:
            scale = team_pregame_total / sum_proj
            if 0.75 <= scale <= 1.35:
                for x in built:
                    x["proj"] = round(float(x["proj"]) * scale, 3)
        pend_set = pending_pro_tids or set()
        all_played = [x for x in built if x["has_played"]]
        sum_act = sum(float(x["actual"]) for x in all_played)
        act_gap = team_actual_total - sum_act
        if all_played and abs(act_gap) >= 0.05:
            adj_targets = [x for x in all_played if x.get("pro_tid") not in pend_set] or all_played
            per = act_gap / len(adj_targets)
            for x in adj_targets:
                x["actual"] = round(float(x["actual"]) + per, 4)
        return built

    away_list = _build_side(
        away_raw,
        "A",
        float(m.get("away_pregame_proj") or 0.0),
        float(m.get("away_actual") or 0.0),
    )
    home_list = _build_side(
        home_raw,
        "H",
        float(m.get("home_pregame_proj") or 0.0),
        float(m.get("home_actual") or 0.0),
    )
    return (away_list, home_list)


def score_plays_for_starters(
    plays: list[dict[str, Any]],
    starters_by_uid: dict[str, dict[str, Any]],
    team_to_game: dict[int, str],
    opponent_pro_tid: dict[int, int],
    rules: dict[str, float],
) -> tuple[list[list[tuple[str, float, str]]], dict[str, float], dict[int, tuple[float, float]]]:
    """Score all PBP plays for active fantasy starters and track D/ST allowed."""
    pass_yd_w = float(rules.get("Pass Yds", 0.04))
    pass_td_w = float(rules.get("Pass TD", 4.0))
    pass_400_w = float(rules.get("Pass 400+ Bonus", 0.0))
    pass_2pt_w = float(rules.get("Pass 2PT", 2.0))
    pass_int_w = float(rules.get("Pass INT", -2.0))
    qb_sack_w = float(rules.get("QB Sacked", 0.0))
    rush_yd_rb_w = float(rules.get("Rush Yds (RB)", rules.get("Rush Yds", 0.1)))
    rush_yd_oth_w = float(rules.get("Rush Yds (Other)", rules.get("Rush Yds", 0.1)))
    rush_td_w = float(rules.get("Rush TD", 6.0))
    rush_2pt_w = float(rules.get("Rush 2PT", 2.0))
    rec_yd_w = float(rules.get("Rec Yds", 0.1))
    rec_td_w = float(rules.get("Rec TD", 6.0))
    rec_2pt_w = float(rules.get("Rec 2PT", 2.0))
    ppr_w = float(rules.get("Reception (PPR)", 1.0))
    rec_200_w = float(rules.get("Rec 200+ Bonus", 0.0))
    fum_w = float(rules.get("Fumble", 0.0))
    fum_lost_w = float(rules.get("Fumble Lost", -2.0))
    pat_made_w = float(rules.get("PAT Made", 1.0))
    pat_miss_w = float(rules.get("PAT Missed", -1.0))
    fg_miss_w = float(rules.get("FG Missed", -1.0))
    fg_0_39_w = float(rules.get("FG Made (0-39 yds)", 3.0))
    fg_40_49_w = float(rules.get("FG Made (40-49 yds)", 4.0))
    fg_50_59_w = float(rules.get("FG Made (50-59 yds)", 5.0))
    fg_60_w = float(rules.get("FG Made (60+ yds)", 5.0))
    solo_tkl_w = float(rules.get("Solo Tackles", 1.0)) + float(rules.get("Total Tackles", 0.0))
    ast_tkl_w = float(rules.get("Assisted Tackles", 0.5)) + float(rules.get("Total Tackles", 0.0))
    idp_sack_w = float(rules.get("Sacks", 2.0))
    idp_pd_w = float(rules.get("Passes Defended", 1.0))
    idp_int_w = float(rules.get("Def INT", 3.0))
    idp_ff_w = float(rules.get("Forced Fumble", 2.0))
    idp_fr_w = float(rules.get("Fumble Rec", 2.0))
    idp_td_w = float(rules.get("INT Return TD", 6.0))
    dst_sack_w = float(rules.get("D/ST Sacks", rules.get("Sacks", 1.0)))
    dst_int_w = float(rules.get("D/ST Def INT", 2.0))
    dst_ff_w = float(rules.get("D/ST Forced Fumble", 0.0))
    dst_fr_w = float(rules.get("D/ST Fumble Rec", 2.0))
    dst_saf_w = float(rules.get("D/ST Safety", rules.get("Safety", 2.0)))
    dst_blk_w = float(rules.get("D/ST Blocked Kick", 2.0))
    dst_td_w = float(rules.get("INT Return TD", 6.0))

    by_espn: dict[int, list[str]] = {}
    k_by_team: dict[int, list[str]] = {}
    dst_by_team: dict[int, list[str]] = {}
    idp_lookup: dict[tuple[int, str, str], list[str]] = {}
    off_lookup: dict[tuple[int, str, str], list[str]] = {}
    idp_positions = {"DL", "DE", "DT", "LB", "DB", "CB", "S", "DP"}

    for uid, s in starters_by_uid.items():
        eid = s.get("espn_id")
        pos = str(s["position"])
        slot = str(s.get("slot") or pos).upper()
        ptid_raw = s.get("pro_tid")
        ptid = int(ptid_raw) if ptid_raw is not None else None
        if eid is not None:
            by_espn.setdefault(int(eid), []).append(uid)
        if ptid and ptid in team_to_game:
            if pos == "K":
                k_by_team.setdefault(ptid, []).append(uid)
            elif pos == "D/ST":
                dst_by_team.setdefault(ptid, []).append(uid)
            else:
                init_last = cast(tuple[str, str] | None, s.get("init_last"))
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
    opp_allowed_tracker: dict[int, tuple[float, float]] = {
        tid: (0.0, 0.0) for tid in opponent_pro_tid
    }

    def _resolve_off_uids(espn_id: int | None, raw_name: str, team_tid: int) -> list[str]:
        if espn_id is not None and espn_id in by_espn:
            return by_espn[espn_id]
        il = build_initial_last_key(raw_name.replace(".", ". "))
        if il and (team_tid, il[0], il[1]) in off_lookup:
            return off_lookup[team_tid, il[0], il[1]]
        return []

    def _record_delta(
        deltas: dict[str, tuple[float, str]],
        uid_list: list[str],
        pts: float,
        label: str,
        priority: bool = False,
    ) -> None:
        if abs(pts) < 1e-06 or not uid_list:
            return
        for u in uid_list:
            prev_pts, prev_lbl = deltas.get(u, (0.0, ""))
            if label and (
                priority or not prev_lbl or (abs(pts) >= abs(prev_pts) and "TD" not in prev_lbl)
            ):
                new_lbl = label
            else:
                new_lbl = prev_lbl
            deltas[u] = (prev_pts + pts, new_lbl)

    for ev in plays:
        ptype = str(ev["ptype"])
        pos_tid = int(ev["pos_tid"])
        def_tid = int(ev["def_tid"])
        yds = float(ev["yards"])
        qtr = int(ev["qtr"])
        q_lbl = "OT" if qtr >= 5 else f"Q{qtr}"
        prev_pa, prev_ya = opp_allowed_tracker.get(def_tid, (0.0, 0.0))
        new_pa = max(prev_pa, float(ev.get("pos_live_pts", prev_pa)))
        new_ya = max(prev_ya, float(ev.get("pos_cum_yds", prev_ya)))
        opp_allowed_tracker[def_tid] = (new_pa, new_ya)
        if pos_tid in opp_allowed_tracker:
            p_pa, p_ya = opp_allowed_tracker[pos_tid]
            opp_allowed_tracker[pos_tid] = (max(p_pa, float(ev.get("def_live_pts", p_pa))), p_ya)
        play_deltas: dict[str, tuple[float, str]] = {}

        def _add(
            uid_list: list[str],
            pts: float,
            label: str,
            priority: bool = False,
            _d: dict[str, tuple[float, str]] = play_deltas,
        ) -> None:
            _record_delta(_d, uid_list, pts, label, priority=priority)

        if ptype in ("pass", "run"):
            passer_uids = _resolve_off_uids(
                ev.get("passer_espn"), str(ev.get("passer_name", "")), pos_tid
            )
            rusher_uids = _resolve_off_uids(
                ev.get("rusher_espn"), str(ev.get("rusher_name", "")), pos_tid
            )
            receiver_uids = _resolve_off_uids(
                ev.get("receiver_espn"), str(ev.get("receiver_name", "")), pos_tid
            )
            if ev["two_pt"]:
                if ev["two_pt_good"]:
                    if ptype == "pass":
                        _add(passer_uids, pass_2pt_w, f"{q_lbl} 2PT传成")
                        _add(receiver_uids, rec_2pt_w, f"{q_lbl} 2PT接成")
                    else:
                        _add(rusher_uids, rush_2pt_w, f"{q_lbl} 2PT冲成")
            else:
                if ptype == "pass":
                    if ev["sack"]:
                        _add(passer_uids, qb_sack_w, f"{q_lbl} 被擒杀")
                    elif ev["comp"]:
                        _add(passer_uids, yds * pass_yd_w, f"{q_lbl} {int(yds)}码传球")
                        for u in passer_uids:
                            cum_pass_yds[u] = cum_pass_yds.get(u, 0.0) + yds
                            if (
                                pass_400_w > 0
                                and u not in got_pass_400
                                and cum_pass_yds[u] >= 400.0
                            ):
                                got_pass_400.add(u)
                                _add([u], pass_400_w, f"{q_lbl} 400+传球奖", priority=True)
                        _add(receiver_uids, ppr_w + yds * rec_yd_w, f"{q_lbl} {int(yds)}码接球")
                        for u in receiver_uids:
                            cum_rec_yds[u] = cum_rec_yds.get(u, 0.0) + yds
                            if rec_200_w > 0 and u not in got_rec_200 and cum_rec_yds[u] >= 200.0:
                                got_rec_200.add(u)
                                _add([u], rec_200_w, f"{q_lbl} 200+接球奖", priority=True)
                        if ev["pass_td"]:
                            _add(passer_uids, pass_td_w, f"{q_lbl} {int(yds)}码传TD", priority=True)
                            _add(
                                receiver_uids, rec_td_w, f"{q_lbl} {int(yds)}码接TD", priority=True
                            )
                    if ev["int"]:
                        _add(passer_uids, pass_int_w, f"{q_lbl} 传球被抄截", priority=True)
                if ptype == "run" or ev["scramble"]:
                    eff_runners = rusher_uids or (passer_uids if ev["scramble"] else [])
                    for u in eff_runners:
                        pos_u = starters_by_uid[u]["position"]
                        rw = rush_yd_rb_w if pos_u == "RB" else rush_yd_oth_w
                        _add([u], yds * rw, f"{q_lbl} {int(yds)}码冲球")
                    if ev["rush_td"]:
                        _add(eff_runners, rush_td_w, f"{q_lbl} {int(yds)}码冲TD", priority=True)
                if ev["fumble"] or ev["fumble_lost"]:
                    carrier_uids = (
                        receiver_uids
                        if ptype == "pass" and ev["comp"] and receiver_uids
                        else rusher_uids or passer_uids
                    )
                    f_pen = (fum_w if ev["fumble"] else 0.0) + (
                        fum_lost_w if ev["fumble_lost"] else 0.0
                    )
                    _add(carrier_uids, f_pen, f"{q_lbl} 掉球失误")
        elif ptype == "field_goal":
            k_uids = k_by_team.get(pos_tid, [])
            dist = int(ev.get("fg_dist") or 35)
            if ev.get("fg_good"):
                if dist >= 60:
                    fg_pts = fg_60_w
                elif dist >= 50:
                    fg_pts = fg_50_59_w
                elif dist >= 40:
                    fg_pts = fg_40_49_w
                else:
                    fg_pts = fg_0_39_w
                _add(k_uids, fg_pts, f"{q_lbl} {dist}码FG命中")
            else:
                _add(k_uids, fg_miss_w, f"{q_lbl} {dist}码FG偏出")
        elif ptype == "extra_point":
            k_uids = k_by_team.get(pos_tid, [])
            if ev.get("xp_good"):
                _add(k_uids, pat_made_w, f"{q_lbl} PAT命中")
            else:
                _add(k_uids, pat_miss_w, f"{q_lbl} PAT失手")

        def_tokens = cast(list[tuple[str, str]], ev.get("def_tokens") or [])
        if ev["int"]:
            int_tok = cast(tuple[str, str] | None, ev.get("int_def"))
            if int_tok:
                i_uids = idp_lookup.get((def_tid, int_tok[0], int_tok[1]), [])
                is_def_td = ev["td"] and not ev["pass_td"] and not ev["rush_td"]
                pts = idp_int_w + idp_pd_w + (idp_td_w if is_def_td else 0.0)
                lbl = f"{q_lbl} Pick-6抄截TD" if pts > idp_int_w + idp_pd_w else f"{q_lbl} 防守抄截"
                _add(i_uids, pts, lbl, priority=True)
        ff_tok = cast(tuple[str, str] | None, ev.get("ff_def"))
        if ff_tok:
            _add(
                idp_lookup.get((def_tid, ff_tok[0], ff_tok[1]), []),
                idp_ff_w,
                f"{q_lbl} 迫使掉球",
            )
        fr_tok = cast(tuple[str, str] | None, ev.get("fr_def"))
        if fr_tok:
            is_def_td = ev["td"] and not ev["pass_td"] and not ev["rush_td"]
            fr_pts = idp_fr_w + (idp_td_w if is_def_td else 0.0)
            _add(
                idp_lookup.get((def_tid, fr_tok[0], fr_tok[1]), []),
                fr_pts,
                f"{q_lbl} 拾回掉球TD" if fr_pts > idp_fr_w else f"{q_lbl} 拾回掉球",
                priority=fr_pts > idp_fr_w,
            )
        if def_tokens:
            if ev["sack"]:
                if len(def_tokens) == 1:
                    t0 = def_tokens[0]
                    _add(
                        idp_lookup.get((def_tid, t0[0], t0[1]), []),
                        idp_sack_w + solo_tkl_w,
                        f"{q_lbl} 独享擒杀",
                    )
                else:
                    for tk in def_tokens[:2]:
                        _add(
                            idp_lookup.get((def_tid, tk[0], tk[1]), []),
                            0.5 * idp_sack_w + ast_tkl_w,
                            f"{q_lbl} 联合擒杀",
                        )
            elif ptype == "pass" and not ev["comp"] and not ev["int"]:
                for tk in def_tokens[:2]:
                    _add(
                        idp_lookup.get((def_tid, tk[0], tk[1]), []),
                        idp_pd_w,
                        f"{q_lbl} 传球破坏",
                    )
            elif ptype in ("run", "pass") and (ptype == "run" or ev["comp"]):
                if len(def_tokens) == 1:
                    t0 = def_tokens[0]
                    _add(
                        idp_lookup.get((def_tid, t0[0], t0[1]), []),
                        solo_tkl_w,
                        f"{q_lbl} 单人擒抱",
                    )
                else:
                    for tk in def_tokens[:2]:
                        _add(
                            idp_lookup.get((def_tid, tk[0], tk[1]), []),
                            ast_tkl_w,
                            f"{q_lbl} 联合擒抱",
                        )
        dst_uids = dst_by_team.get(def_tid, [])
        if dst_uids:
            d_pts = 0.0
            d_lbl = ""
            if ev["sack"]:
                d_pts += dst_sack_w
                d_lbl = f"{q_lbl} 防守组擒杀"
            if ev["int"]:
                d_pts += dst_int_w
                d_lbl = f"{q_lbl} 防守组抄截"
            if ev["fumble"]:
                d_pts += dst_ff_w
            if ev["fumble_lost"]:
                d_pts += dst_fr_w
                d_lbl = d_lbl or f"{q_lbl} 防守组夺球"
            if ev["safety"]:
                d_pts += dst_saf_w
                d_lbl = f"{q_lbl} 安全分"
            if ev["blocked"]:
                d_pts += dst_blk_w
                d_lbl = f"{q_lbl} 封盖踢球"
            if ev["td"] and not ev["pass_td"] and not ev["rush_td"]:
                d_pts += dst_td_w
                d_lbl = f"{q_lbl} 防守/特勤TD"
            _add(dst_uids, d_pts, d_lbl)

        play_list: list[tuple[str, float, str]] = []
        for u, (d_val, lbl) in play_deltas.items():
            totals[u] = totals.get(u, 0.0) + d_val
            p_short = _short_player_label(str(starters_by_uid[u]["name"]))
            full_lbl = f"{p_short} {lbl}".strip() if lbl else p_short
            play_list.append((u, d_val, full_lbl))
        impacts_per_play.append(play_list)
    return (impacts_per_play, totals, opp_allowed_tracker)
