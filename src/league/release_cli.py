"""放行体检 CLI：用 ESPN 原始响应即时判定「本周每场能不能写」。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.common.config import REPO_ROOT, list_configured_leagues, resolve_league_context
from src.common.constants import BENCH_SLOTS, IR_SLOTS
from src.common.io import configure_utf8_stdout
from src.common.protocol import emit_release, say
from src.league.reconcile import assess_matchups, load_byes, release_summary


def latest_payload(root: Path, *, raw_dir: Path | None = None) -> Path | None:
    target = raw_dir if raw_dir is not None else (root / "espn_raw")
    archives = sorted(target.glob("espn_*.json"), key=lambda p: p.stat().st_mtime)
    return archives[-1] if archives else None


def _f(v) -> str:
    return "——" if v is None else "%.2f" % v


def run_check(payload, baseline, week, byes, verbose=True):
    verdicts = assess_matchups(payload, baseline, week, byes)
    summary = release_summary(verdicts)
    if verbose:
        say(
            "放行体检 week=%d（标准：比分存在 + 首发块齐全 + 比分 == Σ首发 + adjustment ≤ 0.05）："
            % week
        )
        for v in verdicts:
            h = v["sides"].get("home") or {}
            a = v["sides"].get("away") or {}
            line = "  matchup %-4s %-9s 主 %s=Σ%s（%d/%d 块） 客 %s=Σ%s（%d/%d 块）" % (
                v["id"],
                v["state"],
                _f(h.get("points")),
                _f(h.get("sumStarters")),
                h.get("startersWithBlock") or 0,
                h.get("starters") or 0,
                _f(a.get("points")),
                _f(a.get("sumStarters")),
                a.get("startersWithBlock") or 0,
                a.get("starters") or 0,
            )
            if v["reasons"]:
                line += "\n        ← " + "；".join(v["reasons"])
            say(line)
        say(
            "小结：可放行 %d 场 %s；部分 %d 场 %s；暂不写 %d 场 %s；不一致 %d 场 %s"
            % (
                len(summary["released"]),
                summary["released"],
                len(summary["partial"]),
                summary["partial"],
                len(summary["kept"]),
                summary["kept"],
                len(summary["held"]),
                summary["held"],
            )
        )
    return verdicts, summary


def _fake_stat(total, week):
    return [
        {"scoringPeriodId": week, "statSourceId": 0, "statSplitTypeId": 1, "appliedTotal": total}
    ]


def _fake_payload(baseline, week, overrides=None, break_recon=()):
    """按 league.json 的阵容造一份 ESPN 形状的 payload（兼容单侧 BYE 轮空对局）。"""
    overrides = overrides or {}
    schedule, teams = [], []
    for m in baseline.get("matchups") or []:
        mid = m.get("id")
        entry = {"id": mid, "matchupPeriodId": week, "winner": "UNDECIDED"}
        if m.get("playoffTierType"):
            entry["playoffTierType"] = m["playoffTierType"]
        sides = m.get("sides") or {}
        for side in ("home", "away"):
            side_obj = sides.get(side)
            if not isinstance(side_obj, dict) or side_obj.get("teamId") is None:
                continue
            entry[side] = {
                "teamId": side_obj["teamId"],
                "pointsByScoringPeriod": {},
                "adjustment": 0,
            }
        schedule.append(entry)

    for team in baseline.get("teams") or []:
        tid = team.get("id")
        entries = []
        for r in team.get("roster") or []:
            slot = r.get("slotId")
            if slot is None:
                slot = 20 if r.get("group") == "bench" else (21 if r.get("group") == "ir" else 0)
            entries.append(
                {
                    "lineupSlotId": slot,
                    "playerPoolEntry": {
                        "player": {
                            "id": r["id"],
                            "fullName": r.get("name"),
                            "defaultPositionId": 1,
                            "proTeamId": 1,
                            "stats": _fake_stat(
                                1.0 if slot not in (BENCH_SLOTS | IR_SLOTS) else 0.0, week
                            ),
                        }
                    },
                }
            )
        teams.append({"id": tid, "roster": {"entries": entries}})

    starters_by_team = {}
    for team in baseline.get("teams") or []:
        n = len(
            [
                r
                for r in team.get("roster") or []
                if (r.get("slotId") not in (20, 21)) and r.get("group") == "starter"
            ]
        )
        starters_by_team[team.get("id")] = n

    for entry in schedule:
        mid = entry["id"]
        home_side = entry.get("home")
        away_side = entry.get("away")
        home_n = starters_by_team.get(home_side["teamId"], 0) if home_side else 0
        away_n = starters_by_team.get(away_side["teamId"], 0) if away_side else 0
        default_pts = (float(home_n), float(away_n))
        home_pts, away_pts = overrides.get(mid, default_pts)
        if home_side is not None:
            home_side["pointsByScoringPeriod"][str(week)] = home_pts
        if away_side is not None:
            away_side["pointsByScoringPeriod"][str(week)] = away_pts
        for side, pts in (("home", home_pts), ("away", away_pts)):
            if side in entry and (mid, side) in break_recon:
                entry[side]["pointsByScoringPeriod"][str(week)] = pts + 3.0
    return {
        "schedule": schedule,
        "teams": teams,
        "settings": {
            "scoringSettings": {"scoringItems": [{"statId": i + 1, "points": 1} for i in range(12)]}
        },
    }


def _run_self_test(baseline, week, byes, *, emit_result=True):
    matchups = [m for m in baseline.get("matchups") or [] if m.get("id") is not None]
    matchup_ids = [m["id"] for m in matchups]
    two_sided_ids = [
        m["id"]
        for m in matchups
        if isinstance((m.get("sides") or {}).get("home"), dict)
        and isinstance((m.get("sides") or {}).get("away"), dict)
    ]
    if 104 in two_sided_ids:
        target_id = 104
    elif two_sided_ids:
        target_id = two_sided_ids[-1]
    elif 104 in matchup_ids:
        target_id = 104
    elif matchup_ids:
        target_id = matchup_ids[-1]
    else:
        target_id = 104

    say("自检 1/3：所有场次数据齐全且对账 → 期望全部 release（含 %s）" % target_id)
    good = _fake_payload(baseline, week)
    v1, s1 = run_check(good, baseline, week, byes)
    ok1 = all(v["state"] == "release" for v in v1)
    say("  → %s（release=%s）" % ("PASS" if ok1 else "FAIL", s1["released"]))

    say("自检 2/3：%s 有真实分数 → 期望 %s 单独放行，不看其它场是否完赛" % (target_id, target_id))
    v2, s2 = run_check(good, baseline, week, byes, verbose=False)
    ok2 = target_id in s2["released"] if target_id in matchup_ids else True
    say("  → %s（%s 在 release 中：%s）" % ("PASS" if ok2 else "FAIL", target_id, ok2))

    say("自检 3/3：%s 比分与首发合计对不上（块齐全）→ 期望 hold，禁止写盘" % target_id)
    broken = _fake_payload(baseline, week, break_recon={(target_id, "home")})
    v3, s3 = run_check(broken, baseline, week, byes, verbose=False)
    ok3 = (target_id in s3["held"]) and (target_id not in s3["released"])
    say(
        "  → %s（%s 在 held 中：%s）"
        % ("PASS" if ok3 else "FAIL", target_id, target_id in s3["held"])
    )

    allpass = ok1 and ok2 and ok3
    payload = {
        "status": "SELF_TEST_PASS" if allpass else "SELF_TEST_FAIL",
        "exitCode": 0 if allpass else 2,
        "targetMatchupId": target_id,
        "checks": {"full_release": ok1, "m104_release": ok2, "m104_hold_on_mismatch": ok3},
    }
    if emit_result:
        emit_release(payload)
    return (0 if allpass else 2), payload


def self_test(baseline, week, byes) -> int:
    rc, _ = _run_self_test(baseline, week, byes, emit_result=True)
    return rc


def self_test_all_leagues(root: Path) -> int:
    slugs = list_configured_leagues(root, enabled_only=True)
    leagues_summary: dict[str, dict] = {}
    all_ok = True
    checked = 0
    for slug in slugs:
        ctx = resolve_league_context(root, slug)
        league_file = ctx.data_dir / "league.json"
        if not league_file.is_file():
            leagues_summary[slug] = {"status": "SKIPPED_NO_DATA", "exitCode": 0}
            continue
        baseline = json.loads(league_file.read_text(encoding="utf-8"))
        week = baseline.get("week")
        if not isinstance(week, int):
            leagues_summary[slug] = {"status": "INVALID_WEEK", "exitCode": 2}
            all_ok = False
            continue
        byes = load_byes(root, week, data_dir=ctx.data_dir)
        say("=== [%s] 放行自检（week=%d）===" % (slug, week))
        rc, payload = _run_self_test(baseline, week, byes, emit_result=False)
        leagues_summary[slug] = payload
        checked += 1
        if rc != 0:
            all_ok = False
    ok = checked > 0 and all_ok
    emit_release(
        {
            "status": "SELF_TEST_PASS" if ok else "SELF_TEST_FAIL",
            "exitCode": 0 if ok else 2,
            "mode": "all-leagues",
            "checked": checked,
            "leagues": leagues_summary,
        }
    )
    return 0 if ok else 2


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="ESPN 数据放行体检（无 matchup 级限制）")
    ap.add_argument("--payload", help="ESPN 原始 payload 路径（默认 espn_raw/ 最新）")
    ap.add_argument("--root", help="项目根目录（默认脚本所在目录）")
    ap.add_argument("--league", help="联盟配置 slug（默认按 config/league.json 解析）")
    ap.add_argument("--all-leagues", action="store_true", help="对所有已启用联盟运行 --self-test")
    ap.add_argument("--week", type=int)
    ap.add_argument("--json-only", action="store_true")
    ap.add_argument("--self-test", action="store_true", help="不需要 Cookie 的逻辑自检")
    args = ap.parse_args(argv)

    configure_utf8_stdout()

    root = Path(args.root).resolve() if args.root else REPO_ROOT
    if args.self_test and args.all_leagues:
        return self_test_all_leagues(root)
    try:
        ctx = resolve_league_context(root, args.league)
    except ValueError as e:
        say("[RELEASE] 配置错误：%s" % e)
        return 1
    league_file = ctx.data_dir / "league.json"
    if not league_file.exists():
        say("[RELEASE] 找不到 %s" % league_file)
        return 1
    baseline = json.loads(league_file.read_text(encoding="utf-8"))
    week = args.week or baseline.get("week")
    if not isinstance(week, int):
        say("[RELEASE] 无法确定 week，请用 --week 指定")
        return 1
    byes = load_byes(root, week, data_dir=ctx.data_dir)

    if args.self_test:
        return self_test(baseline, week, byes)

    payload_path = Path(args.payload) if args.payload else latest_payload(root, raw_dir=ctx.raw_dir)
    if not payload_path or not Path(payload_path).exists():
        say("[RELEASE] 找不到 payload；请先运行 python -m src.cli fetch 或指定 --payload")
        return 1
    try:
        payload = json.loads(Path(payload_path).read_text(encoding="utf-8"))
    except Exception as e:
        say("[RELEASE] payload 解析失败：%s" % e)
        return 1

    say("[RELEASE] payload: %s" % Path(payload_path).name)
    say("[RELEASE] week=%d  轮空球队：%s" % (week, ", ".join(sorted(byes)) or "无"))
    verdicts, summary = run_check(payload, baseline, week, byes, verbose=not args.json_only)
    status = (
        "ALL_RELEASED"
        if not (summary["partial"] or summary["kept"] or summary["held"])
        else ("HOLD" if summary["held"] else "PARTIAL")
    )
    emit_release(
        {
            "status": status,
            "exitCode": 0 if status == "ALL_RELEASED" else 2,
            "week": week,
            "release": summary,
        }
    )
    return 0 if status == "ALL_RELEASED" else 2
