"""WB-04B.3 2026 真实选秀复盘：两盟 draftDetail 事件模型、对账与最小展示数据。

数据只来自既有只读归档（draftDetail + league settings + 球员池姓名/位置），
不推算交易后的选秀归属、不生成蛇形轮次给工资帽盟、不混入 ADP / 参考价。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

RECAP_SCHEMA = "wb04b3-recap-1"
ELITE_LEAGUE_ID = "1669256142"
SALARYCAP_LEAGUE_ID = "1677762573"

LEAGUE_SPECS: tuple[dict[str, Any], ...] = (
    {
        "slug": "elite",
        "leagueId": ELITE_LEAGUE_ID,
        "draftType": "SNAKE",
        "baseline": {
            "teamCount": 16,
            "rounds": 21,
            "pickCount": 336,
            "totalBid": None,
            "maxBid": None,
            "nonzeroBid": 0,
        },
    },
    {
        "slug": "salarycap",
        "leagueId": SALARYCAP_LEAGUE_ID,
        "draftType": "AUCTION",
        "baseline": {
            "teamCount": 14,
            "rounds": 19,
            "pickCount": 266,
            "totalBid": 4151,
            "maxBid": 130,
            "nonzeroBid": 266,
        },
    },
)


class RecapError(ValueError):
    """复盘输入结构校验失败。"""


def _number(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)) and float(value).is_integer():
        return int(value)
    return None


def _from_ms(value: Any) -> str | None:
    number = _number(value)
    if number is None or number <= 0:
        return None
    return (
        datetime.fromtimestamp(number / 1000.0, tz=UTC)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _team_map(settings: Mapping[str, Any]) -> dict[int, dict[str, Any]]:
    teams: dict[int, dict[str, Any]] = {}
    for team in settings.get("teams") or []:
        if not isinstance(team, Mapping):
            continue
        team_id = _number(team.get("id"))
        if team_id is None:
            continue
        # 仅保留展示所需字段：不复制 primaryOwner / owners / logo 等。
        teams[team_id] = {
            "teamId": team_id,
            "abbrev": str(team.get("abbrev") or ""),
            "name": str(team.get("name") or ""),
        }
    return teams


def build_league_recap(
    spec: Mapping[str, Any],
    *,
    detail: Mapping[str, Any],
    settings: Mapping[str, Any],
    pool_by_espn: Mapping[str, Mapping[str, Any]],
    season: int = 2026,
    source: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """从单盟 draftDetail + settings 构建事件列表与对账结果（不丢未映射签）。"""
    slug = str(spec.get("slug") or "")
    league_id = str(spec.get("leagueId") or "")
    draft_type = str(spec.get("draftType") or "").upper()
    if not slug or not league_id or draft_type not in ("SNAKE", "AUCTION"):
        raise RecapError("league_spec_invalid")
    raw_detail = detail.get("draftDetail")
    draft_detail: Mapping[str, Any] = raw_detail if isinstance(raw_detail, Mapping) else detail
    picks = draft_detail.get("picks")
    if not isinstance(picks, list):
        raise RecapError("draft_picks_missing")
    teams = _team_map(settings)
    settings_block = settings.get("settings")
    settings_map: Mapping[str, Any] = settings_block if isinstance(settings_block, Mapping) else {}
    raw_draft_settings = settings_map.get("draftSettings")
    draft_settings: Mapping[str, Any] = (
        raw_draft_settings if isinstance(raw_draft_settings, Mapping) else {}
    )
    events: list[dict[str, Any]] = []
    unresolved_players = 0
    unresolved_teams = 0
    source_round_ids: set[int] = set()
    for order, pick in enumerate(picks, start=1):
        if not isinstance(pick, Mapping):
            continue
        pick_round_id = _number(pick.get("roundId"))
        if pick_round_id is not None:
            source_round_ids.add(pick_round_id)
        team_id = _number(pick.get("teamId"))
        team = teams.get(team_id or -1, {})
        team_abbrev = str(team.get("abbrev") or "")
        team_name = str(team.get("name") or "")
        if not team_abbrev:
            unresolved_teams += 1
        player_id = str(pick.get("playerId") if pick.get("playerId") is not None else "")
        pool_row = pool_by_espn.get(player_id)
        if pool_row is None:
            unresolved_players += 1
        position = str((pool_row or {}).get("position") or "")
        bid = _number(pick.get("bidAmount"))
        events.append(
            {
                "sourceEventId": str(pick.get("id") if pick.get("id") is not None else order),
                "leagueId": league_id,
                "leagueSlug": slug,
                "season": season,
                "draftType": draft_type,
                "sourceOrder": order,
                "overallPickNumber": _number(pick.get("overallPickNumber")),
                # 工资帽（AUCTION）不生成/不展示蛇形轮次：轮次字段仅 SNAKE 提供，且原值仅保留在 sourceRounds 统计
                "roundId": pick_round_id if draft_type == "SNAKE" else None,
                "roundPickNumber": _number(pick.get("roundPickNumber"))
                if draft_type == "SNAKE"
                else None,
                "teamId": team_id,
                "teamAbbrev": team_abbrev,
                "teamName": team_name or (f"队伍 {team_id}" if team_id is not None else ""),
                "espnPlayerId": player_id,
                "playerName": str((pool_row or {}).get("name") or "") or f"ESPN 球员 {player_id}",
                "position": position,
                "eligiblePositions": list((pool_row or {}).get("eligiblePositions") or []),
                "poolMatched": pool_row is not None,
                "bidAmount": bid if draft_type == "AUCTION" else None,
                "isKeeper": bool(pick.get("keeper")),
                "source": "espn_draftDetail",
            }
        )
    raw_start_ms = _number(draft_settings.get("date"))
    started = _from_ms(raw_start_ms) if draft_type == "SNAKE" else None
    completed = _from_ms(draft_detail.get("completeDate"))
    scheduled_date = _from_ms(raw_start_ms)
    bids = [event["bidAmount"] or 0 for event in events] if draft_type == "AUCTION" else []
    overall_values = [
        e["overallPickNumber"] for e in events if isinstance(e["overallPickNumber"], int)
    ]
    rounds = sorted(
        {e["roundId"] for e in events if isinstance(e["roundId"], int)} or source_round_ids
    )
    if draft_type == "SNAKE":
        time_note = (
            f"开选时间取自原 draftSettings.date（timestamp {raw_start_ms}，UTC）；页面同时显示 UTC 与 UTC+8"
            if raw_start_ms is not None
            else "原记录缺少 draftSettings.date，开选时间不可考，不推算"
        )
    else:
        time_note = "仅取得结束时间（draftDetail.completeDate）；不反推开选时间，页面只显示结束时间"
    league: dict[str, Any] = {
        "leagueId": league_id,
        "slug": slug,
        "name": str(((settings.get("settings") or {}).get("name")) or slug),
        "season": season,
        "draftType": draft_type,
        "teamCount": len(teams),
        "rounds": len(rounds),
        "maxRound": max(rounds) if rounds else None,
        "pickCount": len(events),
        "totalBid": sum(bids) if draft_type == "AUCTION" else None,
        "maxBid": max(bids) if bids else None,
        "nonzeroBid": sum(1 for value in bids if value) if draft_type == "AUCTION" else 0,
        "startAtUTC": started,
        "completeAtUTC": completed,
        "scheduledDateUTC": scheduled_date if draft_type == "AUCTION" else None,
        "scheduledDateNote": (
            "settings.draftSettings.date 为联盟设定时间，非实际首签记录，不作为开选时间展示或推算依据"
            if draft_type == "AUCTION"
            else None
        ),
        "timeNote": time_note,
        "teams": [teams[key] for key in sorted(teams)],
        "unresolvedPlayers": unresolved_players,
        "unresolvedTeams": unresolved_teams,
        "source": dict(source or {}),
        "events": events,
    }
    league["reconciliation"] = reconcile_league(league, spec.get("baseline") or {})
    # 对账字段只基于公开字段统计
    if overall_values:
        league["overallRange"] = [min(overall_values), max(overall_values)]
    return league


def reconcile_league(league: Mapping[str, Any], baseline: Mapping[str, Any]) -> dict[str, Any]:
    """独立对账：数量、轮次、球队、金额与基线逐项比较，返回差异清单（不修补数据）。"""
    events = list(league.get("events") or [])
    overall = [
        e.get("overallPickNumber") for e in events if isinstance(e.get("overallPickNumber"), int)
    ]
    bids = (
        [int(e.get("bidAmount") or 0) for e in events]
        if league.get("draftType") == "AUCTION"
        else []
    )
    checks: list[dict[str, Any]] = []

    def check(key: str, actual: Any, expected: Any) -> None:
        checks.append(
            {"item": key, "actual": actual, "expected": expected, "ok": actual == expected}
        )

    check("teamCount", league.get("teamCount"), baseline.get("teamCount"))
    check("rounds", league.get("rounds"), baseline.get("rounds"))
    check("pickCount", league.get("pickCount"), baseline.get("pickCount"))
    check("uniqueOverallPickNumber", len(set(overall)), len(events))
    check("overallContinuity", overall == list(range(1, len(events) + 1)), True)
    check("uniqueEventIds", len({e.get("sourceEventId") for e in events}), len(events))
    check("unresolvedPlayers", league.get("unresolvedPlayers"), 0)
    check("unresolvedTeams", league.get("unresolvedTeams"), 0)
    if baseline.get("totalBid") is not None:
        check("totalBid", sum(bids), baseline.get("totalBid"))
        check("maxBid", max(bids) if bids else 0, baseline.get("maxBid"))
        check("nonzeroBid", sum(1 for value in bids if value), baseline.get("nonzeroBid"))
    diffs = [item for item in checks if not item["ok"]]
    return {
        "baseline": dict(baseline),
        "checks": checks,
        "diffs": diffs,
        "reconciled": not diffs,
    }


def reconcile_recap(doc: Mapping[str, Any]) -> dict[str, Any]:
    """顶层对账汇总（两盟逐项），供交付与页面状态复用。"""
    summary: dict[str, Any] = {}
    all_ok = True
    for slug, league in (doc.get("leagues") or {}).items():
        rec = league.get("reconciliation") or {}
        ok = bool(rec.get("reconciled")) and not rec.get("diffs")
        all_ok = all_ok and ok
        summary[slug] = {
            "reconciled": ok,
            "pickCount": league.get("pickCount"),
            "teamCount": league.get("teamCount"),
            "rounds": league.get("rounds"),
            "totalBid": league.get("totalBid"),
            "maxBid": league.get("maxBid"),
            "diffs": rec.get("diffs") or [],
        }
    return {"reconciled": all_ok, "leagues": summary}


def build_recap(
    league_inputs: Sequence[Mapping[str, Any]],
    pool_doc: Mapping[str, Any],
    *,
    season: int = 2026,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """构建两盟复盘文档；league_inputs 每项含 spec/detail/settings/source。"""
    pool_by_espn = {
        str(row.get("sourcePlayerId")): row
        for row in pool_doc.get("rows") or []
        if isinstance(row, Mapping)
    }
    leagues: dict[str, Any] = {}
    for item in league_inputs:
        spec = item.get("spec") or {}
        slug = str(spec.get("slug") or "")
        if not slug:
            raise RecapError("league_slug_missing")
        leagues[slug] = build_league_recap(
            spec,
            detail=item.get("detail") or {},
            settings=item.get("settings") or {},
            pool_by_espn=pool_by_espn,
            season=season,
            source=item.get("source") or {},
        )
    pool_rows = [row for row in pool_doc.get("rows") or [] if isinstance(row, Mapping)]
    search_pool = sorted(
        (
            {
                "sourcePlayerId": str(row.get("sourcePlayerId") or ""),
                "name": str(row.get("name") or ""),
                "position": str(row.get("position") or ""),
                "eligiblePositions": list(row.get("eligiblePositions") or []),
                "teamAtRead": str(row.get("teamAtRead") or ""),
            }
            for row in pool_rows
            if str(row.get("sourcePlayerId") or "")
        ),
        key=lambda item: (item["name"].casefold(), item["sourcePlayerId"]),
    )
    doc: dict[str, Any] = {
        "schema": RECAP_SCHEMA,
        "generatedAt": generated_at
        or datetime.now(tz=UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "season": season,
        "title": "选秀复盘",
        "displayNote": (
            "仅展示实际选秀记录（精英盟按实际总顺位，工资帽盟按来源成交顺序并可依成交价排序）；"
            "不包含模拟顺位设置、预测红线、ADP、参考价或交易后的选秀归属推算"
        ),
        "usage": "recap_real_records",
        "leagues": leagues,
        "searchPool": search_pool,
        "searchPoolNote": "仅用于复盘搜索区分「实际选中」与「未选中」；未选中球员不会被插入成交记录",
    }
    doc["summary"] = reconcile_recap(doc)
    return doc


def build_from_raw_dir(
    raw_dir: Path,
    pool_doc: Mapping[str, Any],
    *,
    season: int = 2026,
) -> dict[str, Any]:
    """从既有归档目录读取 draftDetail_<id>.json 与 league_settings_<id>.json 构建。"""
    inputs: list[dict[str, Any]] = []
    for spec in LEAGUE_SPECS:
        league_id = spec["leagueId"]
        detail_path = raw_dir / f"draftDetail_{league_id}.json"
        settings_path = raw_dir / f"league_settings_{league_id}.json"
        if not detail_path.is_file() or not settings_path.is_file():
            continue
        detail_text = detail_path.read_text(encoding="utf-8")
        settings_text = settings_path.read_text(encoding="utf-8")
        inputs.append(
            {
                "spec": spec,
                "detail": json.loads(detail_text),
                "settings": json.loads(settings_text),
                "source": {
                    "detailFile": detail_path.name,
                    "detailSha256": _sha256_text(detail_text),
                    "settingsFile": settings_path.name,
                    "settingsSha256": _sha256_text(settings_text),
                },
            }
        )
    return build_recap(inputs, pool_doc, season=season)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="WB-04B.3 2026 选秀复盘数据构建（离线）")
    parser.add_argument(
        "--raw-dir", required=True, help="含 draftDetail_* 与 league_settings_* 的目录"
    )
    parser.add_argument("--pool", required=True, help="全量球员池 JSON")
    parser.add_argument("--out", required=True, help="输出 recap JSON（仓库外）")
    parser.add_argument("--season", type=int, default=2026)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    pool_doc = json.loads(Path(args.pool).read_text(encoding="utf-8"))
    doc = build_from_raw_dir(Path(args.raw_dir), pool_doc, season=args.season)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    summary = {
        "status": "ok",
        "out": str(out),
        "leagues": {
            slug: {
                "pickCount": league.get("pickCount"),
                "teamCount": league.get("teamCount"),
                "rounds": league.get("rounds"),
                "totalBid": league.get("totalBid"),
                "maxBid": league.get("maxBid"),
                "reconciled": (league.get("reconciliation") or {}).get("reconciled"),
            }
            for slug, league in doc["leagues"].items()
        },
    }
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
