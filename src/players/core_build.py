"""WB-04B.3.1 核心名单构建管线：读取来源、dry-run、临时目录产出与动态补入 CLI。

只读仓库现有数据并在显式给定的目标目录写出 `core-roster.json` 与精简后的
`base-list.json`；不修改生产 active 指针、不联网、不写数据库、不删除原始记录。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.common.io import atomic_write
from src.pbp import nflverse
from src.players import base_list, core_roster, registry
from src.players import publish as publish_mod

POLICY_REL_PATH = Path("config/core_roster.json")
RECAP_FILE_NAME = "draft-recap-2026.json"
CORE_LOG_RELPATH = ("logs", "core_roster.jsonl")
RECAP_DIR_ENV = "JFFL_CORE_RECAP_DIR"
POOL_ENV = "JFFL_CORE_POOL_FILE"


class CoreBuildError(ValueError):
    """核心名单构建输入缺失或不可读。"""


def _now_iso() -> str:
    return datetime.now(tz=UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _mtime_iso(path: Path) -> str | None:
    try:
        return (
            datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
            .isoformat(timespec="seconds")
            .replace("+00:00", "Z")
        )
    except OSError:
        return None


def read_json_doc(path: Path) -> dict[str, Any]:
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except OSError as err:
        raise CoreBuildError(f"unreadable:{path.name}") from err
    try:
        doc = json.loads(raw)
    except json.JSONDecodeError as err:
        raise CoreBuildError(f"invalid_json:{path.name}") from err
    if not isinstance(doc, dict):
        raise CoreBuildError(f"not_object:{path.name}")
    return doc


def load_policy(
    root: Path | str,
    *,
    override: Mapping[str, Any] | Path | str | None = None,
    plan: str | None = None,
) -> dict[str, Any]:
    """读取 config/core_roster.json 并叠加显式覆盖；返回规整后的策略。"""
    root_path = Path(root)
    raw: dict[str, Any] = {}
    policy_path = root_path / POLICY_REL_PATH
    if policy_path.is_file():
        try:
            loaded = read_json_doc(policy_path)
            raw.update(loaded)
        except CoreBuildError:
            raw = {}
    if isinstance(override, (str, Path)):
        raw.update(read_json_doc(Path(override)))
    elif isinstance(override, Mapping):
        raw.update(dict(override))
    if plan:
        raw["plan"] = plan
    return core_roster.resolve_policy(raw)


def _league_name(doc: Mapping[str, Any], slug: str) -> str:
    return str(doc.get("leagueName") or slug)


def _roster_ids(league_doc: Mapping[str, Any]) -> list[str]:
    ids: set[str] = set()
    teams = league_doc.get("teams")
    if isinstance(teams, list):
        for team in teams:
            if not isinstance(team, Mapping):
                continue
            roster = team.get("roster")
            if not isinstance(roster, list):
                continue
            for row in roster:
                if not isinstance(row, Mapping):
                    continue
                pid = core_roster._clean_id(row.get("id"))
                if pid:
                    ids.add(pid)
    return sorted(ids)


def collect_hits(
    root: Path | str,
    *,
    season: int,
    week: int,
    recap_dir: Path | str | None = None,
    env_name: str = "dev",
    archives: Sequence[tuple[str, Path | str]] = (),
    now: str | None = None,
) -> dict[str, Any]:
    """读取图鉴、各联盟当前名册、可选归档名册与复盘实际选中，组成来源命中集合。"""
    root_path = Path(root)
    hits: dict[str, Any] = {
        "season": season,
        "atlas": {"ids": [], "observedAt": None},
        "rosters": [],
        "drafts": [],
        "archives": [],
        "adminObservedAt": now or _now_iso(),
    }
    atlas_path = root_path / registry.ATLAS_REL_PATH
    if atlas_path.is_file():
        atlas_doc = read_json_doc(atlas_path)
        ids: set[str] = set()
        for row in atlas_doc.get("roster") or []:
            if isinstance(row, Mapping):
                pid = core_roster._clean_id(row.get("espnId") or row.get("id"))
                if pid:
                    ids.add(pid)
        hits["atlas"] = {
            "ids": sorted(ids),
            "observedAt": atlas_doc.get("generatedAt") or _mtime_iso(atlas_path),
        }
    for spec in registry.discover_snapshot_sources(root_path):
        slug = str(spec["slug"])
        path = root_path / str(spec["path"])
        if not path.is_file():
            continue
        doc = read_json_doc(path)
        doc_season = doc.get("season")
        doc_week = doc.get("week")
        if doc_season != season:
            continue
        observed = doc.get("syncedAt") or _mtime_iso(path)
        hits["rosters"].append(
            {
                "id": f"roster:{slug}:{season}:W{doc_week}",
                "slug": slug,
                "season": season,
                "week": doc_week,
                "observedAt": observed,
                "label": f"{_league_name(doc, slug)} W{doc_week} 名册快照",
                "ids": _roster_ids(doc),
            }
        )
    for label, archive_path in archives:
        path = Path(archive_path)
        if not path.is_file():
            raise CoreBuildError(f"archive_missing:{label}")
        doc = read_json_doc(path)
        slug = str(doc.get("leagueSlug") or label.split("_")[0] or "archive")
        doc_season = doc.get("season") if isinstance(doc.get("season"), int) else season
        doc_week = doc.get("week")
        hits["rosters"].append(
            {
                "id": f"archive:{label}:{doc_season}:W{doc_week}",
                "slug": slug,
                "season": doc_season,
                "week": doc_week,
                "observedAt": doc.get("syncedAt") or _mtime_iso(path),
                "label": f"{label} 历史名册归档（赛季中曾入阵容/签约）",
                "ids": _roster_ids(doc),
            }
        )
    recap_path: Path | None = None
    if recap_dir is not None and str(recap_dir).strip():
        recap_path = Path(recap_dir) / RECAP_FILE_NAME
    else:
        env_dir = os.environ.get(RECAP_DIR_ENV, "").strip()
        if env_dir:
            recap_path = Path(env_dir) / RECAP_FILE_NAME
        else:
            candidate = root_path / "data" / "draft-center" / env_name / RECAP_FILE_NAME
            if candidate.is_file():
                recap_path = candidate
    if recap_path is not None and recap_path.is_file():
        recap_doc = read_json_doc(recap_path)
        observed = recap_doc.get("generatedAt") or _mtime_iso(recap_path)
        leagues = recap_doc.get("leagues") if isinstance(recap_doc.get("leagues"), Mapping) else {}
        assert isinstance(leagues, Mapping)
        for slug, league in leagues.items():
            if not isinstance(league, Mapping):
                continue
            ids = {
                core_roster._clean_id(ev.get("espnPlayerId"))
                for ev in (league.get("events") or [])
                if isinstance(ev, Mapping)
            }
            ids.discard("")
            hits["drafts"].append(
                {
                    "id": f"draft:{slug}:{league.get('season') or season}",
                    "slug": slug,
                    "season": league.get("season") or season,
                    "observedAt": observed,
                    "label": f"{league.get('name') or slug} 实际选秀记录",
                    "ids": sorted(ids),
                }
            )
    return hits


def read_core_document(path: Path | str | None) -> dict[str, Any] | None:
    if path is None:
        return None
    target = Path(path)
    if not target.is_file():
        return None
    try:
        doc = read_json_doc(target)
    except CoreBuildError:
        return None
    if core_roster.validate_core_roster(doc):
        return None
    return doc


def serialize_core(doc: Mapping[str, Any]) -> str:
    return json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n"


def write_core_document(
    path: Path | str, doc: Mapping[str, Any], *, keep_previous: bool = True
) -> None:
    """原子写入核心名单；替换前把上一份**可发布**的有效核心名单保存为同目录 .prev.json。

    只有同时通过结构校验与正式发布授权检查（排名来源 G2/G3）的上一版才会被保留为
    降级回退来源，避免把离线模拟产物或未授权名单当作“上一份有效核心名单”。
    """
    target = Path(path)
    if keep_previous and target.is_file() and not target.is_symlink():
        try:
            previous_doc = read_json_doc(target)
            if not core_roster.validate_core_roster(previous_doc) and not (
                core_roster.publish_authorization_problems(previous_doc)
            ):
                prev_path = target.with_name(f"{target.stem}.prev{target.suffix or '.json'}")
                atomic_write(prev_path, serialize_core(previous_doc), validate_json=True)
        except (CoreBuildError, OSError, ValueError):
            pass
    atomic_write(target, serialize_core(doc), validate_json=True)


def build_core_documents(
    root: Path | str,
    *,
    out_dir: Path | str | None = None,
    plan: str = "B",
    policy_override: Mapping[str, Any] | Path | str | None = None,
    pool_path: Path | str | None = None,
    parquet: Path | str | None = None,
    recap_dir: Path | str | None = None,
    env_name: str = "dev",
    archives: Sequence[tuple[str, Path | str]] = (),
    previous_core_path: Path | str | None = None,
    performance_candidates_path: Path | str | None = None,
    now: str | None = None,
    dry_run: bool = False,
    publish: bool = False,
) -> dict[str, Any]:
    """生成核心名单与精简基础名单；默认写显式 out_dir（仓库外临时目录）。

    ``publish=True`` 时按正式发布口径构建：排名来源必须已发布且已获展示授权，
    否则仅凭排名准入的成员一律不准入，且守卫会拒绝写出未授权产物。
    """
    root_path = Path(root).resolve()
    stamp = now or _now_iso()
    policy = load_policy(root_path, override=policy_override, plan=plan)
    season = registry.resolve_target_season(root_path)
    if season is None:
        raise CoreBuildError("target_season_missing")

    pool_raw = pool_path or os.environ.get(POOL_ENV, "").strip() or None
    if not pool_raw:
        raise CoreBuildError("pool_required")
    pool_doc = read_json_doc(Path(pool_raw))
    if pool_doc.get("season") != season:
        raise CoreBuildError("pool_season_mismatch")
    problems = _pool_problems(pool_doc)
    if problems:
        raise CoreBuildError(f"pool_invalid:{problems[0]}")

    parquet_path = Path(parquet).resolve() if parquet else None
    if parquet_path is None:
        parquet_path = nflverse.resolve_pbp_cache_dir(root_path) / nflverse.ASSET_NAME["players"]
    full_doc = base_list.build_base_list(
        root_path,
        players_parquet=parquet_path if parquet_path.is_file() else None,
        generated_at=stamp,
        season=season,
        players_pool=pool_doc,
    )
    week_raw = full_doc.get("week")
    week = week_raw if isinstance(week_raw, int) and not isinstance(week_raw, bool) else 0
    hits = collect_hits(
        root_path,
        season=season,
        week=week,
        recap_dir=recap_dir,
        env_name=env_name,
        archives=archives,
        now=stamp,
    )
    previous: dict[str, Any] | None = None
    if previous_core_path:
        previous = read_core_document(previous_core_path)
    elif out_dir is not None:
        previous = read_core_document(Path(out_dir) / core_roster.CORE_FILENAME)
    perf_items: list[Mapping[str, Any]] = []
    perf_stamp = stamp
    if performance_candidates_path:
        perf_doc = read_json_doc(Path(performance_candidates_path))
        perf_stamp = str(perf_doc.get("generatedAt") or stamp)
        perf_items = [
            item for item in (perf_doc.get("candidates") or []) if isinstance(item, Mapping)
        ]
        hits["adminObservedAt"] = hits.get("adminObservedAt") or stamp
    if perf_items and plan != "C":
        raise CoreBuildError("performance_candidates_only_for_plan_c")
    core_doc = core_roster.compute_core_roster(
        full_doc,
        pool_doc,
        hits,
        policy=policy,
        plan=plan,
        previous=previous,
        performance_candidates=perf_items,
        generated_at=perf_stamp if perf_items else stamp,
        rank_source_mode="published_only" if publish else None,
    )
    guard = core_roster.guard_core_roster(core_doc, previous, policy=policy, publish=publish)
    filtered = None if guard else core_roster.filter_base_list(full_doc, core_doc)
    summary: dict[str, Any] = {
        "ok": not guard,
        "dryRun": bool(dry_run),
        "publish": bool(publish),
        "plan": plan,
        "season": season,
        "week": week,
        "policy": core_doc.get("policy"),
        "problems": guard,
        "counts": core_doc.get("counts"),
        "stats": core_doc.get("stats"),
        "coreVersion": core_doc.get("dataVersion"),
        "sourceBaseRows": len(full_doc.get("rows") or []),
        "publishedRows": len(filtered.get("rows") or []) if filtered else 0,
        "publishedBytes": len(base_list.serialize_base_list(filtered).encode("utf-8"))
        if filtered
        else 0,
        "coreBytes": len(serialize_core(core_doc).encode("utf-8")),
        "outDir": str(Path(out_dir).resolve()) if out_dir else None,
    }
    if dry_run:
        return summary
    if guard:
        raise CoreBuildError(f"core_guard:{guard[0]}")
    if out_dir is None:
        raise CoreBuildError("out_dir_required")
    target = Path(out_dir)
    target.mkdir(parents=True, exist_ok=True)
    assert filtered is not None
    core_text = serialize_core(core_doc)
    base_text = base_list.serialize_base_list(filtered)
    if len(core_text.encode("utf-8")) > core_roster.MAX_CORE_BYTES:
        raise CoreBuildError("core_size_exceeded")
    if len(base_text.encode("utf-8")) > publish_mod.MAX_BASE_LIST_BYTES:
        raise CoreBuildError("base_list_size_exceeded")
    errors = publish_mod.validate_candidate_document(
        filtered,
        expected_season=season,
        expected_week=week if week else None,
        max_bytes=publish_mod.MAX_BASE_LIST_BYTES,
    )
    if errors:
        raise CoreBuildError(f"filtered_invalid:{errors[0]}")
    write_core_document(target / core_roster.CORE_FILENAME, core_doc)
    atomic_write(target / publish_mod.BASE_LIST_FILENAME, base_text, validate_json=True)
    summary["files"] = {
        "core": str((target / core_roster.CORE_FILENAME).resolve()),
        "baseList": str((target / publish_mod.BASE_LIST_FILENAME).resolve()),
    }
    return summary


def _pool_problems(pool_doc: Mapping[str, Any]) -> list[str]:
    from src.players import pool as pool_mod

    return pool_mod.validate_pool_doc(pool_doc)


def apply_events_document(
    core_path: Path | str,
    events_doc: Mapping[str, Any],
    *,
    out_path: Path | str | None = None,
    pool_path: Path | str | None = None,
    initial_core_path: Path | str | None = None,
    now: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """本地可调用增量入口：把事件文件并入核心名单并写回 out_path（原子写，不写库）。"""
    errors = core_roster.validate_events_doc(events_doc)
    if errors:
        raise CoreBuildError(f"events_invalid:{errors[0]}")
    core_doc = read_core_document(core_path)
    if core_doc is None and initial_core_path:
        core_doc = read_core_document(initial_core_path)
    if core_doc is None:
        raise CoreBuildError("core_roster_missing")
    pool_doc = None
    if pool_path:
        pool_doc = read_json_doc(Path(pool_path))
    season = events_doc.get("season")
    updated, report = core_roster.admit_events(
        core_doc,
        [ev for ev in (events_doc.get("events") or []) if isinstance(ev, Mapping)],
        season=season if isinstance(season, int) and not isinstance(season, bool) else None,
        now=now,
        pool_doc=pool_doc,
    )
    if out_path is not None:
        text = serialize_core(updated)
        if len(text.encode("utf-8")) > core_roster.MAX_CORE_BYTES:
            raise CoreBuildError("core_size_exceeded")
        write_core_document(Path(out_path), updated)
        report["out"] = str(Path(out_path).resolve())
    return updated, report


def collect_roster_sync_events(
    root: Path | str,
    *,
    season: int | None = None,
    now: str | None = None,
    league_slugs: Sequence[str] | None = None,
    existing_ids: set[str] | None = None,
) -> dict[str, Any]:
    """把现有 ESPN 阵容同步结果（league.json）转成 apply-events 事件（幂等）。

    只读取已配置联盟的当前赛季名册快照；同一球员按 ESPN ID 去重，事件 ID 固定为
    ``roster-sync:<slug>:<season>:<espnId>``，重复同步不会重复建人。
    """
    root_path = Path(root).resolve()
    target_season = season if isinstance(season, int) and not isinstance(season, bool) else None
    stamp = now or _now_iso()
    wanted = (
        {str(slug).strip().lower() for slug in league_slugs if str(slug).strip()}
        if league_slugs
        else None
    )
    events: list[dict[str, Any]] = []
    seen: set[str] = set()
    skipped_leagues: list[str] = []
    for spec in registry.discover_snapshot_sources(root_path):
        slug = str(spec["slug"])
        if wanted is not None and slug not in wanted:
            continue
        path = root_path / str(spec["path"])
        if not path.is_file():
            skipped_leagues.append(f"{slug}:missing")
            continue
        try:
            doc = read_json_doc(path)
        except CoreBuildError as err:
            skipped_leagues.append(f"{slug}:{err}")
            continue
        doc_season = doc.get("season")
        if (
            target_season is None
            and isinstance(doc_season, int)
            and not isinstance(doc_season, bool)
        ):
            target_season = doc_season
        if target_season is not None and doc_season != target_season:
            skipped_leagues.append(f"{slug}:season_mismatch:{doc_season}")
            continue
        teams = doc.get("teams")
        if not isinstance(teams, list):
            skipped_leagues.append(f"{slug}:teams_not_list")
            continue
        occurred = str(doc.get("syncedAt") or stamp)
        week = doc.get("week")
        for team_index, team in enumerate(teams):
            if not isinstance(team, Mapping):
                continue
            roster = team.get("roster")
            if not isinstance(roster, list):
                continue
            team_abbrev = str(team.get("abbrev") or "").strip().upper()
            for entry in roster:
                if not isinstance(entry, Mapping):
                    continue
                espn = core_roster._clean_id(entry.get("id"))
                if not espn:
                    continue
                if existing_ids is not None and espn in existing_ids:
                    continue
                event_id = f"roster-sync:{slug}:{doc_season}:{espn}"
                if event_id in seen:
                    continue
                seen.add(event_id)
                nfl_team = str(entry.get("nflTeam") or team_abbrev).strip().upper()
                events.append(
                    {
                        "eventId": event_id,
                        "type": "roster_added",
                        "espnId": espn,
                        "name": str(entry.get("name") or "").strip(),
                        "league": slug,
                        "team": nfl_team,
                        "occurredAt": occurred,
                        "note": f"espn_roster_sync:W{week}:team{team_index}",
                    }
                )
    return {
        "schema": "wb04b31-events-1",
        "season": target_season,
        "generatedAt": stamp,
        "source": "espn_roster_sync",
        "events": events,
        "skippedLeagues": sorted(set(skipped_leagues)),
    }


def apply_roster_sync_document(
    core_path: Path | str,
    *,
    root: Path | str,
    out_path: Path | str | None = None,
    pool_path: Path | str | None = None,
    season: int | None = None,
    now: str | None = None,
    league_slugs: Sequence[str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """同步后增量入口：复用现有 ESPN 名册同步结果为新增/变动球员补入核心名单。

    不联网、不写库、不新增定时任务；只对核心名单尚未收录的 ESPN ID 生成事件，
    再走 ``apply_events_document`` 的同一幂等补入与待核查逻辑。
    """
    core_doc = read_core_document(core_path)
    if core_doc is None:
        raise CoreBuildError("core_roster_missing")
    existing_ids = {
        core_roster._clean_id(item.get("espnId"))
        for item in (core_doc.get("members") or [])
        if isinstance(item, Mapping)
    }
    existing_ids.discard("")
    events_doc = collect_roster_sync_events(
        root,
        season=season if season is not None else core_doc.get("season"),
        now=now,
        league_slugs=league_slugs,
        existing_ids=existing_ids,
    )
    updated, report = apply_events_document(
        core_path,
        events_doc,
        out_path=out_path,
        pool_path=pool_path,
        now=now,
    )
    report["source"] = "espn_roster_sync"
    report["season"] = events_doc.get("season")
    report["eventsGenerated"] = len(events_doc.get("events") or [])
    report["skippedLeagues"] = events_doc.get("skippedLeagues") or []
    return updated, report


def _parse_archives(values: Sequence[str]) -> list[tuple[str, Path]]:
    out: list[tuple[str, Path]] = []
    for item in values:
        if "=" not in item:
            raise CoreBuildError(f"archive_format:expected label=path:{item}")
        label, raw_path = item.split("=", 1)
        out.append((label.strip() or Path(raw_path).stem, Path(raw_path)))
    return out


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.players.core_roster",
        description="WB-04B.3.1 核心球员名单构建、模拟与动态补入（离线，不写库，不覆盖生产指针）",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    build = sub.add_parser("build", help="生成核心名单与精简基础名单（可 --dry-run）")
    build.add_argument("--root", default=".", help="仓库根目录（默认当前目录）")
    build.add_argument("--out-dir", default=None, help="输出目录（建议仓库外临时目录）")
    build.add_argument("--plan", default="B", choices=list(core_roster.PLANS))
    build.add_argument("--pool", default=None, help="ESPN 全量球员池 JSON（含 displayRank）")
    build.add_argument("--parquet", default=None, help="players.parquet 路径（默认 nflverse 缓存）")
    build.add_argument("--recap-dir", default=None, help="含 draft-recap-2026.json 的数据目录")
    build.add_argument("--env-name", default="dev")
    build.add_argument("--archive", action="append", default=[], help="label=path 历史名册归档")
    build.add_argument("--policy", default=None, help="策略 JSON 覆盖文件")
    build.add_argument("--previous-core", default=None, help="上一份核心名单（用于粘性与骤降守卫）")
    build.add_argument("--performance-candidates", default=None, help="仅 C 方案：表现候选集合")
    build.add_argument("--now", default=None, help="固定生成时间（ISO）")
    build.add_argument("--dry-run", action="store_true", help="只计算并输出统计，不写任何文件")
    build.add_argument(
        "--publish",
        action="store_true",
        help="正式发布口径：排名来源必须已发布且已获展示授权，否则拒绝写出",
    )
    build.add_argument("--report-out", default=None, help="把统计摘要另存为 JSON")

    apply_cmd = sub.add_parser("apply-events", help="按事件文件动态补入核心名单")
    apply_cmd.add_argument("--core", required=True, help="当前核心名单 JSON")
    apply_cmd.add_argument("--events", required=True, help="事件文件 JSON")
    apply_cmd.add_argument("--out", default=None, help="写回目标（原子写）；省略时只输出报告")
    apply_cmd.add_argument(
        "--pool", default=None, help="ESPN 全量球员池 JSON（用于新成员身份与排名）"
    )
    apply_cmd.add_argument("--now", default=None, help="固定处理时间（ISO）")

    roster_cmd = sub.add_parser(
        "apply-roster-sync", help="把现有 ESPN 阵容同步结果作为增量事件补入核心名单"
    )
    roster_cmd.add_argument("--core", required=True, help="当前核心名单 JSON")
    roster_cmd.add_argument(
        "--root", default=".", help="仓库根目录（读取 config/leagues 快照路径）"
    )
    roster_cmd.add_argument("--out", default=None, help="写回目标（原子写并保留上一份 .prev）")
    roster_cmd.add_argument("--pool", default=None, help="ESPN 全量球员池 JSON（用于新成员身份）")
    roster_cmd.add_argument(
        "--season", type=int, default=None, help="限定赛季（默认取核心名单赛季）"
    )
    roster_cmd.add_argument(
        "--league", action="append", default=[], help="仅处理指定联盟 slug（可重复）"
    )
    roster_cmd.add_argument("--now", default=None, help="固定处理时间（ISO）")
    return parser


def main(argv: list[str] | None = None) -> int:
    configure_stdout = getattr(sys.stdout, "reconfigure", None)
    if callable(configure_stdout):
        try:
            configure_stdout(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "build":
            summary = build_core_documents(
                args.root,
                out_dir=args.out_dir,
                plan=args.plan,
                policy_override=args.policy,
                pool_path=args.pool,
                parquet=args.parquet,
                recap_dir=args.recap_dir,
                env_name=args.env_name,
                archives=_parse_archives(args.archive),
                previous_core_path=args.previous_core,
                performance_candidates_path=args.performance_candidates,
                now=args.now,
                dry_run=args.dry_run,
                publish=args.publish,
            )
            text = json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True)
            if args.report_out:
                Path(args.report_out).write_text(text + "\n", encoding="utf-8")
            print(text)
            return 0 if summary.get("ok") else 2
        if args.command == "apply-roster-sync":
            _updated, report = apply_roster_sync_document(
                Path(args.core),
                root=args.root,
                out_path=args.out,
                pool_path=args.pool,
                season=args.season,
                now=args.now,
                league_slugs=args.league or None,
            )
            print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        events_doc = read_json_doc(Path(args.events))
        _updated, report = apply_events_document(
            Path(args.core),
            events_doc,
            out_path=args.out,
            pool_path=args.pool,
            now=args.now,
        )
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except CoreBuildError as err:
        print(json.dumps({"ok": False, "error": str(err)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
