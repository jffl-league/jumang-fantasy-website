"""PBP 赛段窗口标签与关键胜率跃变事件中文文案生成。"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

PT_TZ = ZoneInfo("America/Los_Angeles")
WEEKDAY_CN: dict[int, str] = {
    0: "周一",
    1: "周二",
    2: "周三",
    3: "周四",
    4: "周五",
    5: "周六",
    6: "周日",
}


def _format_window_label(kickoff_ts: float) -> str:
    dt = datetime.fromtimestamp(kickoff_ts, tz=PT_TZ)
    wd = WEEKDAY_CN.get(dt.weekday(), f"{dt.month}/{dt.day}")
    hr = dt.hour
    if dt.weekday() == 6:
        if hr < 8:
            return "周日早欧战"
        if hr < 12:
            return "周日早场"
        if hr < 16:
            return "周日下午"
        return "周日夜赛"
    if hr >= 16:
        return f"{wd}夜赛"
    if hr < 12:
        return f"{wd}早场"
    return f"{wd}午场"


def _short_player_label(full_name: str) -> str:
    parts = [p for p in str(full_name or "").strip().split() if p]
    if not parts:
        return ""
    if "D/ST" in full_name:
        return parts[0] + " D/ST"
    if len(parts) == 1:
        return parts[0]
    last = (
        parts[-2]
        if parts[-1] in {"Jr.", "Sr.", "II", "III", "IV"} and len(parts) >= 3
        else parts[-1]
    )
    return f"{parts[0][0]}.{last}"


def _def_player_label(raw_name: str) -> str:
    """nflverse 防守球员名常已是 A.Singleton 形式，避免二次缩写成 A.A.Singleton。"""
    text = str(raw_name or "").strip()
    if not text:
        return ""
    first = text.split()[0]
    return text if "." in first else _short_player_label(text)


def _fantasy_impact_role(impact_label: str) -> str:
    """从本档 Fantasy 得分标签判定该球员角色，用于决定事件文案主语。

    统一规则（2026-12-09 用户确认）：哪名球员让本对局 Fantasy 得分发生变化，
    哪名球员就是事件主语。必须先判定防守标签，避免「传球破坏」误命中
    `'传球'` 而被归类为 `'passer'`。
    """
    text = str(impact_label or "")
    if any(
        k in text
        for k in (
            "单人擒抱",
            "联合擒抱",
            "传球破坏",
            "独享擒杀",
            "联合擒杀",
            "防守抄截",
            "Pick-6",
            "迫使掉球",
            "拾回掉球",
            "防守组",
            "安全分",
            "封盖踢球",
            "防守/特勤TD",
        )
    ):
        return "defender"
    if any(k in text for k in ("传TD", "传球", "被擒杀", "2PT传成")):
        return "passer"
    if any(k in text for k in ("接球", "接TD", "2PT接成")):
        return "receiver"
    if any(k in text for k in ("冲球", "冲TD", "2PT冲成")):
        return "rusher"
    if any(k in text for k in ("FG命中", "FG偏出", "PAT命中", "PAT失手")):
        return "kicker"
    return "other"


def _format_defender_action_label(
    actor: str,
    impact_label: str,
    *,
    ptype: str = "",
    comp: bool = False,
    passer: str = "",
    receiver: str = "",
    rusher: str = "",
    yards: int = 0,
) -> str:
    """为 IDP / 防守组得分回合生成准确的防守事件文案。"""
    text = str(impact_label or "")
    carrier = (receiver or passer) if (ptype == "pass" and comp) else (rusher or receiver or passer)
    if "传球破坏" in text:
        if receiver:
            return f"{actor} 破坏传球（目标 {receiver}）"
        if passer:
            return f"{actor} 破坏 {passer} 的传球"
        return f"{actor} 传球破坏"
    if "单人擒抱" in text:
        return f"{actor} 单人擒抱 {carrier}" if carrier else f"{actor} 单人擒抱"
    if "联合擒抱" in text:
        return f"{actor} 联合擒抱 {carrier}" if carrier else f"{actor} 联合擒抱"
    if "迫使掉球" in text:
        return f"{actor} 迫使 {carrier} 掉球" if carrier else f"{actor} 迫使掉球"
    if any(k in text for k in ("独享擒杀", "联合擒杀", "防守组擒杀")):
        return f"{actor} 擒杀 {passer}，损失 {abs(yards)} 码" if passer else f"{actor} 完成擒杀"
    if any(k in text for k in ("Pick-6", "防守抄截", "防守组抄截")):
        return f"{actor} 抄截 {passer} 的传球" if passer else f"{actor} 完成抄截"
    if any(k in text for k in ("拾回掉球", "防守组夺球")):
        return f"{actor} 拾回 {carrier} 的掉球" if carrier else f"{actor} 拾回掉球"
    if "安全分" in text:
        return f"{actor} 制造安全分"
    if "封盖踢球" in text:
        return f"{actor} 封盖踢球"
    return f"{actor} 防守关键回合"


def _build_td_jump_label(
    actor: str,
    role: str,
    actor_pts: float,
    impact_label: str,
    ev: dict[str, Any],
    *,
    passer_l: str = "",
    receiver_l: str = "",
    rusher_l: str = "",
) -> tuple[str, int]:
    """构建达阵回合的事件文案与正负符号（1 / -1）。"""
    yds = int(ev.get("yards") or 0)
    sign = 1 if actor_pts >= 0 else -1
    if ev.get("pass_td"):
        if role == "receiver":
            return (f"{actor} 接球推进 {yds} 码达阵", 1)
        if role == "passer":
            return (f"{actor} 传给 {receiver_l or '接球球员'}，{yds} 码达阵", 1)
        if role == "defender":
            return (
                _format_defender_action_label(
                    actor,
                    impact_label,
                    ptype="pass",
                    comp=True,
                    passer=passer_l,
                    receiver=receiver_l,
                    rusher=rusher_l,
                    yards=yds,
                ),
                sign,
            )
        return (f"{actor} 参与 {yds} 码达阵", sign)
    if ev.get("rush_td"):
        if role == "rusher":
            return (f"{actor} 冲球 {yds} 码达阵", 1)
        if role == "defender":
            return (
                _format_defender_action_label(
                    actor,
                    impact_label,
                    ptype="run",
                    comp=False,
                    passer=passer_l,
                    receiver=receiver_l,
                    rusher=rusher_l,
                    yards=yds,
                ),
                sign,
            )
        return (f"{actor} 参与 {yds} 码冲球达阵", sign)
    if actor_pts < 0:
        if ev.get("int") or "被抄截" in impact_label:
            return (f"{actor} 传球被抄截回攻达阵", -1)
        if ev.get("fumble") or ev.get("fumble_lost") or "掉球" in impact_label:
            return (f"{actor} 掉球被回攻达阵", -1)
        return (f"{actor} 失误送出防守/特勤达阵", -1)
    if "Pick-6" in impact_label:
        return (f"{actor} 抄截回攻达阵", 1)
    if "拾回掉球TD" in impact_label:
        return (f"{actor} 拾回掉球回攻达阵", 1)
    return (f"{actor} 防守/特勤达阵", 1)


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
    yds = int(ev.get("yards") or 0)
    ptype = str(ev.get("ptype") or "")
    if named_def and ev.get("int"):
        return f"{def_short} 抄截 {passer_l} 的传球"
    if named_def and ev.get("sack"):
        return f"{def_short} 擒杀 {passer_l}，损失 {abs(yds)} 码"
    if named_def and ev.get("fumble_lost"):
        return f"{def_short} 拾回 {rusher_l or passer_l or nfl_ev} 的掉球"
    if ev.get("int"):
        return f"{str(ev.get('def_team') or 'NFL')} D/ST 抄截 {passer_l} 的传球"
    if ev.get("sack"):
        return f"{str(ev.get('def_team') or 'NFL')} D/ST 擒杀 {passer_l}，损失 {abs(yds)} 码"
    if ev.get("fumble_lost"):
        return (
            f"{str(ev.get('def_team') or 'NFL')} D/ST 拾回 {rusher_l or passer_l or nfl_ev} 的掉球"
        )
    if role == "defender":
        return _format_defender_action_label(
            actor,
            impact_label,
            ptype=ptype,
            comp=bool(ev.get("comp")),
            passer=passer_l,
            receiver=receiver_l,
            rusher=rusher_l,
            yards=yds,
        )
    if ptype == "pass":
        if role == "receiver":
            return f"{actor} 接球推进 {yds} 码"
        if role == "passer" and ev.get("comp"):
            return f"{actor} 传给 {receiver_l or '接球球员'}，推进 {yds} 码"
        if role == "passer":
            target = f"，目标 {receiver_l}" if receiver_l else ""
            return f"{actor} 传球未完成{target}"
        if "掉球" in impact_label:
            return f"{actor} 掉球失误"
        return f"{actor} 关键回合（传球）"
    if ptype == "run":
        if role == "rusher":
            return f"{actor} 冲球 {yds} 码"
        if "掉球" in impact_label:
            return f"{actor} 冲球掉球"
        return f"{actor} 关键回合（冲球）"
    if ptype == "field_goal" and ev.get("fg_good"):
        kicker_l = _def_player_label(str(ev.get("kicker_name") or ""))
        return f"{actor or kicker_l or nfl_ev} 命中 {int(ev.get('fg_dist') or 0)} 码射门"
    if ptype == "field_goal" and role == "kicker":
        return f"{actor} {int(ev.get('fg_dist') or 0)} 码射门偏出"
    return f"{actor} 关键回合（{ptype or '未知'}）"
