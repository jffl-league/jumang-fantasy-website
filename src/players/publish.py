"""WB-04S.2 基础名单发布器：批次守卫、锁内版本判定、原子发布、共享合同校验与路由辅助。

复用 WB-04A 的生成器/校验器、配置发现、原子写盘与 nflverse 缓存解析：
- 运行目录必须显式配置（`JFFL_BASE_LIST_DIR`），不得位于仓库、站点目录内或经软链接越界；
- 按目标赛季（配置 `defaultSeason`）动态校验各联盟快照、图鉴与 parquet 批次；
- 发布与读取共用同一合同校验（体积、版本、字段、隐私、实体、计数、目标赛季）；
- 跨进程互斥并在锁内复核输入与已有版本，防止同周旧批次晚写与跨周倒退；
- 异常不抛出到同步主流程，返回结构化状态并写入脱敏日志。
"""

from __future__ import annotations

import json
import os
import sys
import time
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, TypeGuard

from src.common.config import load_dotenv_if_present
from src.common.filelock import release_lock, try_acquire_exclusive
from src.common.io import atomic_write, sha256_file
from src.pbp import nflverse
from src.players import base_list, core_build, core_roster, registry

BASE_LIST_FILENAME = "base-list.json"
BASE_LIST_SCHEMA = base_list.BASE_LIST_SCHEMA
RUNTIME_ENV = "JFFL_BASE_LIST_DIR"
MAX_AGE_ENV = "JFFL_BASE_LIST_MAX_AGE_HOURS"
DEFAULT_OBSERVE_AGE_HOURS = 168.0
MAX_BASE_LIST_BYTES = 5 * 1024 * 1024
LOCK_FILENAME = ".base-list.lock"
LOCK_WAIT_SECONDS = 15.0
LOCK_POLL_SECONDS = 0.1
LOG_RELPATH = ("logs", "base_list_publish.jsonl")
LOG_MAX_BYTES = 2 * 1024 * 1024

ALLOWED_EVIDENCE = frozenset(
    {
        base_list.SOURCE_ATLAS,
        base_list.SOURCE_ROSTER,
        base_list.SOURCE_PARQUET,
        base_list.SOURCE_ESPN_POOL,
    }
)
TOP_LEVEL_KEYS = frozenset(
    {
        "schema",
        "generatedAt",
        "season",
        "week",
        "weekLabel",
        "scope",
        "counts",
        "sources",
        "exclusions",
        "rows",
        "dataVersion",
    }
)
COUNT_KEYS = frozenset(
    {
        "all",
        "atlas",
        "baseOnly",
        "dst",
        "personal",
        "missingPosition",
        "freeAgentTeam",
        "missingTeam",
    }
)


class InputRejected(Exception):
    """输入批次不满足发布条件（携带可判定的赛季与原因）。"""

    def __init__(self, reason: str, season: int | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.season = season


def _utc_now(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now(tz=UTC)
    if now.tzinfo is None:
        return now.replace(tzinfo=UTC)
    return now.astimezone(UTC)


def _iso_seconds(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso_utc(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _first_symlink_component(path: Path) -> Path | None:
    parts = path.parts
    if not parts:
        return None
    current = Path(parts[0])
    for part in parts[1:]:
        current = current / part
        try:
            if current.is_symlink():
                return current
        except OSError:
            return None
        if not current.exists():
            break
    return None


def resolve_runtime_dir(
    root: Path | str,
    *,
    runtime_dir: Path | str | None = None,
    site_dir: Path | str | None = None,
) -> Path:
    """解析独立运行目录：必须显式配置，拒绝仓库/站点内、软链接与越界路径。"""
    raw = str(runtime_dir) if runtime_dir is not None else os.environ.get(RUNTIME_ENV, "")
    if not raw.strip():
        raise ValueError("runtime_dir_not_configured")
    lexical = Path(os.path.abspath(str(Path(raw.strip()).expanduser())))
    if _first_symlink_component(lexical) is not None:
        raise ValueError("runtime_dir_symlink")
    resolved = lexical.resolve()
    root_abs = Path(os.path.abspath(str(root)))
    root_resolved = Path(root).resolve()
    for value, label in (
        (lexical, "runtime_dir_inside_repo"),
        (resolved, "runtime_dir_inside_repo"),
    ):
        if value == root_abs or value.is_relative_to(root_abs):
            raise ValueError(label)
        if value == root_resolved or value.is_relative_to(root_resolved):
            raise ValueError("runtime_dir_inside_repo")
    if site_dir is not None:
        site_abs = Path(os.path.abspath(str(site_dir)))
        site_resolved = Path(site_dir).resolve()
        for value in (lexical, resolved):
            if value == site_abs or value.is_relative_to(site_abs):
                raise ValueError("runtime_dir_inside_site")
            if value == site_resolved or value.is_relative_to(site_resolved):
                raise ValueError("runtime_dir_inside_site")
    return resolved


def active_file_path(runtime_dir: Path) -> Path:
    return runtime_dir / BASE_LIST_FILENAME


def _observe_age_hours(max_age_hours: float | None) -> float:
    if max_age_hours is not None and max_age_hours > 0:
        return float(max_age_hours)
    raw = os.environ.get(MAX_AGE_ENV, "").strip()
    if raw:
        try:
            value = float(raw)
        except ValueError:
            value = 0.0
        if value > 0:
            return value
    return DEFAULT_OBSERVE_AGE_HOURS


def _collect_forbidden_names(root: Path) -> tuple[str, ...]:
    """从当前联盟快照收集不应出现在展示缓存中的队名与经理名（不回传）。"""
    names: set[str] = set()
    candidates: list[Any] = []
    for spec in registry.discover_snapshot_sources(root):
        path = root / str(spec["path"])
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(doc, Mapping):
            continue
        for entry in doc.get("managers") or []:
            candidates.append(entry)
        teams = doc.get("teams")
        if isinstance(teams, list):
            for team in teams:
                if not isinstance(team, Mapping):
                    continue
                candidates.append(team.get("name"))
                for manager in team.get("managers") or []:
                    candidates.append(manager)
                for manager in team.get("owners") or []:
                    candidates.append(manager)
    for entry in candidates:
        if isinstance(entry, str):
            if len(entry.strip()) >= 2:
                names.add(entry.strip())
        elif isinstance(entry, Mapping):
            for key in ("name", "displayName", "managerName"):
                value = entry.get(key)
                if isinstance(value, str) and len(value.strip()) >= 2:
                    names.add(value.strip())
    return tuple(sorted(names))


def _text_values(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value.casefold()
    elif isinstance(value, Mapping):
        for item in value.values():
            yield from _text_values(item)
    elif isinstance(value, list):
        for item in value:
            yield from _text_values(item)


def _valid_int(value: Any) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def check_input_batch(
    root: Path,
    *,
    parquet: Path | None,
    now: datetime,
    max_age_hours: float | None = None,
) -> dict[str, Any]:
    """校验目标赛季、全部联盟快照、图鉴覆盖期、时间与 parquet；不通过抛 InputRejected。"""
    target_season = registry.resolve_target_season(root)
    if target_season is None:
        raise InputRejected("target_season_missing")
    sources = registry.discover_snapshot_sources(root)
    if not sources:
        raise InputRejected("no_configured_leagues", target_season)

    seasons: set[int] = set()
    weeks: set[int] = set()
    hashes: dict[str, str] = {}
    warnings: list[str] = []
    synced_times: list[datetime] = []
    observe_hours = _observe_age_hours(max_age_hours)
    season_hint: int | None = target_season

    for spec in sources:
        slug = str(spec["slug"])
        path = root / str(spec["path"])
        if not path.is_file():
            raise InputRejected(f"snapshot_missing:{slug}", season_hint)
        try:
            raw = path.read_bytes()
            doc = json.loads(raw.decode("utf-8"))
        except Exception as err:
            raise InputRejected(f"snapshot_corrupt:{slug}:{type(err).__name__}") from err
        if not isinstance(doc, Mapping):
            raise InputRejected(f"snapshot_corrupt:{slug}")
        teams = doc.get("teams")
        if not isinstance(teams, list) or not teams:
            raise InputRejected(f"snapshot_corrupt:{slug}:teams")
        season = doc.get("season")
        if not _valid_int(season):
            raise InputRejected(f"snapshot_season_missing:{slug}")
        seasons.add(season)
        season_hint = season
        week = doc.get("week")
        if not _valid_int(week) or week < 1:
            raise InputRejected(f"snapshot_week_missing:{slug}", season)
        weeks.add(week)
        expected_id = spec.get("leagueId")
        doc_id = doc.get("leagueId")
        if expected_id is not None and str(doc_id) != str(expected_id):
            raise InputRejected(f"snapshot_league_mismatch:{slug}", season)
        synced_at = _parse_iso_utc(doc.get("syncedAt"))
        if synced_at is None:
            raise InputRejected(f"snapshot_time_missing:{slug}", season)
        age = now - synced_at
        if age < timedelta(minutes=-5):
            raise InputRejected(f"snapshot_time_future:{slug}", season)
        if age > timedelta(hours=observe_hours):
            warnings.append(f"snapshot_stale_warning:{slug}")
        synced_times.append(synced_at)
        hashes[str(path)] = sha256_file(path)

    if len(seasons) != 1:
        raise InputRejected("season_mismatch:snapshots", season_hint)
    season = next(iter(seasons))
    if season != target_season:
        raise InputRejected(
            f"season_mismatch:target={target_season}:snapshots={season}", target_season
        )
    if len(weeks) != 1:
        raise InputRejected("week_mismatch:snapshots", season)
    week = next(iter(weeks))

    atlas_path = root / registry.ATLAS_REL_PATH
    if not atlas_path.is_file():
        raise InputRejected("atlas_missing", season)
    try:
        atlas = registry.load_atlas(root)
    except Exception as err:
        raise InputRejected(f"atlas_corrupt:{type(err).__name__}", season) from err
    atlas_season = atlas.get("season")
    if not _valid_int(atlas_season):
        raise InputRejected("atlas_season_missing", season)
    if atlas_season != season:
        raise InputRejected(f"season_mismatch:atlas={atlas_season}:snapshots={season}", season)
    roster = atlas.get("roster")
    if not isinstance(roster, list) or not roster:
        raise InputRejected("atlas_empty", season)
    weeks_reg = atlas.get("weeksReg")
    if not isinstance(weeks_reg, list) or not weeks_reg:
        raise InputRejected("atlas_weeks_empty", season)
    if any(not _valid_int(item) or item < 1 for item in weeks_reg):
        raise InputRejected("atlas_weeks_invalid", season)
    if len(set(weeks_reg)) != len(weeks_reg):
        raise InputRejected("atlas_weeks_invalid", season)
    if max(weeks_reg) > week:
        raise InputRejected(f"atlas_ahead:maxWeek={max(weeks_reg)}:rosterWeek={week}", season)
    hashes[str(atlas_path)] = sha256_file(atlas_path)

    if parquet is None or not Path(parquet).is_file():
        raise InputRejected("parquet_missing", season)
    try:
        hashes[str(parquet)] = sha256_file(Path(parquet))
    except OSError as err:
        raise InputRejected("parquet_missing", season) from err

    latest_synced = max(synced_times)
    return {
        "season": season,
        "week": week,
        "weekLabel": f"W{week}",
        "slugs": [str(spec["slug"]) for spec in sources],
        "inputHashes": hashes,
        "warnings": warnings,
        "atlasWeeksReg": [int(item) for item in weeks_reg],
        "latestSnapshotSyncedAt": _iso_seconds(latest_synced),
    }


def _computed_counts(rows: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    status_counts = Counter(str(row.get("status") or "") for row in rows)
    return {
        "all": len(rows),
        "atlas": status_counts.get("atlas", 0),
        "baseOnly": status_counts.get("base_only", 0),
        "dst": status_counts.get("team_entity", 0),
        "personal": status_counts.get("atlas", 0) + status_counts.get("base_only", 0),
        "missingPosition": sum(1 for row in rows if row.get("positionMissing") is True),
        "freeAgentTeam": sum(1 for row in rows if row.get("teamState") == "free_agent"),
        "missingTeam": sum(1 for row in rows if row.get("teamState") == "missing"),
    }


def validate_candidate_document(
    doc: Mapping[str, Any],
    *,
    expected_season: int,
    expected_week: int | None = None,
    forbidden_names: Sequence[str] = (),
    max_bytes: int | None = None,
) -> list[str]:
    """发布与读取共用的合同校验：结构、白名单、赛季周次、身份分层、计数、版本与脱敏。"""
    errors: list[str] = []
    if set(doc.keys()) != TOP_LEVEL_KEYS:
        extra = sorted(set(doc.keys()) - TOP_LEVEL_KEYS)
        missing = sorted(TOP_LEVEL_KEYS - set(doc.keys()))
        errors.append(f"top_level_keys_extra={extra}_missing={missing}")
    errors.extend(base_list.validate_base_list(doc))
    sources = doc.get("sources")
    if isinstance(sources, list):
        for source in sources:
            if not isinstance(source, Mapping) or not isinstance(source.get("id"), str):
                errors.append("source_invalid")
                break
    if doc.get("season") != expected_season:
        errors.append("season_mismatch")
    week = doc.get("week")
    if not _valid_int(week) or week < 1:
        errors.append("week_invalid")
    else:
        if expected_week is not None and week != expected_week:
            errors.append("week_mismatch")
        if doc.get("weekLabel") != f"W{week}":
            errors.append("week_label_mismatch")
    if doc.get("scope") != "verified_identity":
        errors.append("scope_mismatch")
    generated_at = doc.get("generatedAt")
    if _parse_iso_utc(generated_at) is None:
        errors.append("generated_at_invalid")
    counts = doc.get("counts")
    if not isinstance(counts, Mapping) or set(counts.keys()) != COUNT_KEYS:
        errors.append("counts_keys_invalid")
    rows = doc.get("rows")
    if not isinstance(rows, list):
        return errors + ["rows_not_list"]
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            errors.append(f"row_{index}_not_object")
            continue
        entity = row.get("entityType")
        status = row.get("status")
        key = str(row.get("playerKey") or "")
        evidence = row.get("evidence")
        if not isinstance(evidence, list) or not evidence:
            errors.append(f"row_{index}_evidence_missing")
        elif any(not isinstance(item, str) or item not in ALLOWED_EVIDENCE for item in evidence):
            errors.append(f"row_{index}_evidence_invalid")
        if entity == "team_entity":
            if status != "team_entity" or row.get("hasAtlas") is not False:
                errors.append(f"row_{index}_team_status_invalid")
            if (
                row.get("position") != "D/ST"
                or row.get("rawPosition") != "D/ST"
                or row.get("atlasRank") is not None
                or row.get("positionMissing") is not False
            ):
                errors.append(f"row_{index}_team_fields_invalid")
            if not key.startswith("DST:") or not row.get("team"):
                errors.append(f"row_{index}_team_key_invalid")
        elif entity == "player":
            if status not in ("atlas", "base_only"):
                errors.append(f"row_{index}_player_status_invalid")
            if bool(row.get("hasAtlas")) != (status == "atlas"):
                errors.append(f"row_{index}_atlas_flag_invalid")
            if status == "base_only" and (row.get("atlasId") or row.get("atlasRank") is not None):
                errors.append(f"row_{index}_base_only_atlas_fields_invalid")
            if status == "atlas" and not row.get("atlasId"):
                errors.append(f"row_{index}_atlas_fields_invalid")
            if not key:
                errors.append(f"row_{index}_missing_key")
        else:
            errors.append(f"row_{index}_entity_type_invalid")
    if any(not isinstance(row, Mapping) for row in rows):
        return errors
    if isinstance(counts, Mapping) and dict(counts) != _computed_counts(rows):
        errors.append("counts_mismatch")
    if doc.get("dataVersion") != base_list.compute_data_version(doc):
        errors.append("data_version_mismatch")
    serialized = json.dumps(doc, ensure_ascii=False)
    if max_bytes is not None and len(serialized.encode("utf-8")) > max_bytes:
        errors.append("size_exceeded")
    # 短队名与位置、球队代码及球员姓氏可能相同。只在展示名中精确匹配；
    # 对多词或较长的标识仍拦截拼接泄漏，结构字段继续由白名单校验。
    names = {name.strip().casefold() for name in forbidden_names if name.strip()}
    distinctive = [n for n in names if " " in n or len(n) >= 8]
    if any(str(row.get("name") or "").strip().casefold() in names for row in rows) or (
        distinctive and any(n in value for value in _text_values(doc) for n in distinctive)
    ):
        errors.append("sensitive_name_leak")
    return errors


def _read_raw_document(path: Path, *, max_bytes: int) -> tuple[str | None, Any, list[str]]:
    if path.is_symlink():
        return None, None, ["published_file_symlink"]
    try:
        if not path.is_file():
            return None, None, ["published_file_missing"]
        if path.stat().st_size > max_bytes:
            return None, None, ["size_exceeded"]
        raw_bytes = path.read_bytes()
    except OSError:
        return None, None, ["published_file_unreadable"]
    if len(raw_bytes) > max_bytes:
        return None, None, ["size_exceeded"]
    try:
        raw_text = raw_bytes.decode("utf-8")
        doc = json.loads(raw_text)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None, None, ["published_file_corrupt"]
    if not isinstance(doc, Mapping):
        return None, None, ["published_file_not_object"]
    return raw_text, doc, []


def load_valid_published(
    path: Path,
    *,
    root: Path,
    target_season: int,
    forbidden_names: Sequence[str] | None = None,
    max_bytes: int | None = None,
) -> tuple[str | None, dict[str, Any] | None, list[str]]:
    """读取已发布文件并做完整合同校验（目标赛季/体积/隐私/实体/计数/版本）。"""
    limit = MAX_BASE_LIST_BYTES if max_bytes is None else max_bytes
    raw_text, doc, errors = _read_raw_document(path, max_bytes=limit)
    if raw_text is None or not isinstance(doc, Mapping):
        return None, None, errors
    names = forbidden_names if forbidden_names is not None else _collect_forbidden_names(root)
    problems = validate_candidate_document(
        doc,
        expected_season=target_season,
        expected_week=None,
        forbidden_names=names,
        max_bytes=limit,
    )
    if problems:
        return None, None, problems
    return raw_text, dict(doc), []


def _read_existing(
    active_path: Path,
    *,
    root: Path,
    forbidden_names: Sequence[str],
) -> tuple[dict[str, Any] | None, str]:
    if active_path.is_symlink():
        return None, "symlink"
    if not active_path.is_file():
        return None, "missing"
    raw_text, doc, errors = _read_raw_document(active_path, max_bytes=MAX_BASE_LIST_BYTES)
    if raw_text is None or not isinstance(doc, Mapping):
        return None, errors[0] if errors else "corrupt"
    season = doc.get("season")
    week = doc.get("week")
    if not _valid_int(season) or not _valid_int(week):
        return None, "corrupt"
    problems = validate_candidate_document(
        doc,
        expected_season=season,
        expected_week=week,
        forbidden_names=forbidden_names,
        max_bytes=MAX_BASE_LIST_BYTES,
    )
    if problems:
        return None, f"invalid:{problems[0]}"
    return dict(doc), "valid"


def _document_batch_time(doc: Mapping[str, Any]) -> datetime | None:
    """批次时间取已发布文档中各联盟名册快照的最晚观测时间（不含 parquet 文件 mtime）。"""
    latest: datetime | None = None
    for source in doc.get("sources") or []:
        if not isinstance(source, Mapping):
            continue
        if source.get("type") != base_list.SOURCE_ROSTER:
            continue
        parsed = _parse_iso_utc(source.get("observedAt"))
        if parsed is not None and (latest is None or parsed > latest):
            latest = parsed
    return latest


def _result(
    status: str,
    *,
    reason: str | None = None,
    doc: Mapping[str, Any] | None = None,
    target_season: int | None = None,
    target_week: int | None = None,
    warnings: Sequence[str] = (),
) -> dict[str, Any]:
    payload: dict[str, Any] = {"status": status}
    if reason:
        payload["reason"] = reason
    payload["targetSeason"] = target_season
    payload["targetWeek"] = target_week
    payload["warnings"] = list(warnings)
    if doc is not None:
        payload["season"] = doc.get("season")
        payload["dataVersion"] = doc.get("dataVersion")
        payload["week"] = doc.get("week")
        payload["generatedAt"] = doc.get("generatedAt")
        payload["counts"] = doc.get("counts")
    return payload


@contextmanager
def _publish_lock(lock_path: Path, wait_seconds: float) -> Iterator[bool]:
    fh: Any = None
    acquired = False
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        fh = lock_path.open("a+b")
        deadline = time.monotonic() + max(0.0, wait_seconds)
        while True:
            if try_acquire_exclusive(fh):
                acquired = True
                break
            if time.monotonic() >= deadline:
                break
            time.sleep(LOCK_POLL_SECONDS)
    except OSError:
        acquired = False
    try:
        yield acquired
    finally:
        if fh is not None:
            if acquired:
                release_lock(fh)
            try:
                fh.close()
            except OSError:
                pass


def _write_publish_log(
    root: Path,
    *,
    now: datetime,
    env_name: str,
    result: Mapping[str, Any],
) -> None:
    record = {
        "timestamp": _iso_seconds(now),
        "envName": env_name,
        "status": result.get("status"),
        "reason": result.get("reason"),
        "targetSeason": result.get("targetSeason"),
        "targetWeek": result.get("targetWeek"),
        "servedSeason": result.get("season"),
        "servedWeek": result.get("week"),
        "dataVersion": result.get("dataVersion"),
        "lastSuccessAt": result.get("generatedAt"),
        "warnings": result.get("warnings") or [],
    }
    try:
        log_path = root.joinpath(*LOG_RELPATH)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        if log_path.is_file() and log_path.stat().st_size >= LOG_MAX_BYTES:
            rotated = log_path.with_name(log_path.name + ".1")
            os.replace(log_path, rotated)
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    except OSError:
        pass


def _validate_players_pool(
    players_pool: Mapping[str, Any] | Path | str | None,
    *,
    season: int,
) -> Mapping[str, Any] | None:
    """显式传入的球员池须通过池合同校验且赛季一致；未传时保持既有合法来源，不自动合并。"""
    if players_pool is None:
        return None
    from src.players import pool as pool_mod

    if isinstance(players_pool, (str, Path)):
        try:
            doc = json.loads(Path(players_pool).read_text(encoding="utf-8-sig"))
        except Exception as err:  # noqa: BLE001
            raise InputRejected("players_pool_unreadable", season) from err
    else:
        doc = players_pool
    if not isinstance(doc, Mapping):
        raise InputRejected("players_pool_not_object", season)
    problems = pool_mod.validate_pool_doc(doc)
    if problems:
        raise InputRejected(f"players_pool_invalid:{problems[0]}", season)
    if doc.get("season") != season:
        raise InputRejected("players_pool_season_mismatch", season)
    return doc


def _apply_core_policy(
    root: Path,
    *,
    runtime_dir: Path,
    candidate: Mapping[str, Any],
    pool_doc: Mapping[str, Any] | None,
    batch: Mapping[str, Any],
    now_dt: datetime,
    core_policy: Mapping[str, Any] | Path | str | bool,
    env_name: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """按核心名单策略过滤发布视图；守卫失败抛 InputRejected（由外层保留上一版本）。"""
    season = int(batch["season"])
    if pool_doc is None:
        raise InputRejected("core_pool_required", season)
    override: Mapping[str, Any] | Path | str | None
    override = None if isinstance(core_policy, bool) else core_policy
    policy = core_build.load_policy(root, override=override)
    previous = core_build.read_core_document(runtime_dir / core_roster.CORE_FILENAME)
    if previous is not None and previous.get("season") != candidate.get("season"):
        previous = None
    recap_dir = os.environ.get("JFFL_CORE_RECAP_DIR", "").strip() or None
    try:
        hits = core_build.collect_hits(
            root,
            season=season,
            week=int(batch["week"]),
            recap_dir=recap_dir,
            env_name=env_name,
            now=_iso_seconds(now_dt),
        )
    except core_build.CoreBuildError as err:
        raise InputRejected(f"core_source_unreadable:{err}", season) from err
    core_doc = core_roster.compute_core_roster(
        candidate,
        pool_doc,
        hits,
        policy=policy,
        previous=previous,
        generated_at=_iso_seconds(now_dt),
        rank_source_mode="published_only",
    )
    problems = core_roster.guard_core_roster(core_doc, previous, policy=policy, publish=True)
    if problems:
        raise InputRejected(problems[0], season)
    filtered = core_roster.filter_base_list(
        candidate, core_doc, generated_at=candidate.get("generatedAt")
    )
    return core_doc, filtered


def _publish_locked(
    root: Path,
    *,
    runtime_dir: Path,
    active_path: Path,
    parquet_path: Path | None,
    now_dt: datetime,
    max_age_hours: float | None,
    forbidden_names: Sequence[str],
    players_pool: Mapping[str, Any] | Path | str | None = None,
    core_policy: Mapping[str, Any] | Path | str | bool | None = None,
    env_name: str = "dev",
) -> dict[str, Any]:
    if active_path.is_symlink():
        return _result("failed", reason="published_file_symlink", target_season=None)
    previous_doc, _previous_state = _read_existing(
        active_path, root=root, forbidden_names=forbidden_names
    )
    target_season = registry.resolve_target_season(root)
    warnings: list[str] = []
    batch: dict[str, Any] | None = None
    candidate: dict[str, Any] | None = None
    core_doc: dict[str, Any] | None = None
    serialized = ""
    try:
        batch = check_input_batch(
            root, parquet=parquet_path, now=now_dt, max_age_hours=max_age_hours
        )
        warnings = list(batch["warnings"])
        hashes_before = dict(batch["inputHashes"])
        pool_doc = _validate_players_pool(players_pool, season=batch["season"])
        candidate = base_list.build_base_list(
            root,
            players_parquet=parquet_path,
            generated_at=_iso_seconds(now_dt),
            season=batch["season"],
            players_pool=pool_doc,
        )
        if core_policy is not None:
            core_doc, candidate = _apply_core_policy(
                root,
                runtime_dir=runtime_dir,
                candidate=candidate,
                pool_doc=pool_doc,
                batch=batch,
                now_dt=now_dt,
                core_policy=core_policy,
                env_name=env_name,
            )
        for path_text, digest in hashes_before.items():
            input_path = Path(path_text)
            if not input_path.is_file() or sha256_file(input_path) != digest:
                raise InputRejected("inputs_changed_during_build", batch["season"])
        serialized = base_list.serialize_base_list(candidate)
        if len(serialized.encode("utf-8")) > MAX_BASE_LIST_BYTES:
            raise InputRejected("size_exceeded", batch["season"])
        errors = validate_candidate_document(
            candidate,
            expected_season=batch["season"],
            expected_week=batch["week"],
            forbidden_names=forbidden_names,
            max_bytes=MAX_BASE_LIST_BYTES,
        )
        if errors:
            raise InputRejected(f"validation:{errors[0]}", batch["season"])
    except InputRejected as rejected:
        season_hint = rejected.season if rejected.season is not None else (target_season or None)
        keep = previous_doc is not None and (
            season_hint is None or previous_doc.get("season") == season_hint
        )
        target_week = batch["week"] if batch is not None else None
        if keep:
            return _result(
                "kept_previous",
                reason=rejected.reason,
                doc=previous_doc,
                target_season=target_season,
                target_week=target_week,
                warnings=warnings,
            )
        return _result(
            "unavailable",
            reason=rejected.reason,
            target_season=target_season,
            target_week=target_week,
            warnings=warnings,
        )
    except Exception as err:  # noqa: BLE001 - 发布失败不破坏既有版本与同步结果
        season_hint = batch["season"] if batch is not None else target_season
        keep = previous_doc is not None and (
            season_hint is None or previous_doc.get("season") == season_hint
        )
        reason = f"build_failed:{type(err).__name__}"
        target_week = batch["week"] if batch is not None else None
        if keep:
            return _result(
                "kept_previous",
                reason=reason,
                doc=previous_doc,
                target_season=target_season,
                target_week=target_week,
                warnings=warnings,
            )
        return _result(
            "unavailable",
            reason=reason,
            target_season=target_season,
            target_week=target_week,
            warnings=warnings,
        )

    assert batch is not None and candidate is not None
    # 锁内复核已有版本：防止同周旧批次晚写、跨周倒退
    latest_previous, _state2 = _read_existing(
        active_path, root=root, forbidden_names=forbidden_names
    )
    if latest_previous is not None and latest_previous.get("season") == candidate.get("season"):
        prev_week = latest_previous.get("week")
        if _valid_int(prev_week) and candidate["week"] < prev_week:
            return _result(
                "kept_previous",
                reason="stale_week",
                doc=latest_previous,
                target_season=batch["season"],
                target_week=batch["week"],
                warnings=warnings,
            )

        # A newer peer can mask a rollback in one league's snapshot.
        def roster_times(doc: Mapping[str, Any]) -> dict[str, datetime]:
            times: dict[str, datetime] = {}
            for source in doc["sources"]:
                observed = _parse_iso_utc(source.get("observedAt"))
                if source.get("type") == base_list.SOURCE_ROSTER and observed is not None:
                    times[source["id"]] = observed
            return times

        old_times = roster_times(latest_previous)
        new_times = roster_times(candidate)
        if any(new_times[key] < old_times[key] for key in old_times.keys() & new_times.keys()):
            return _result(
                "kept_previous",
                reason="stale_batch",
                doc=latest_previous,
                target_season=batch["season"],
                target_week=batch["week"],
                warnings=warnings,
            )
        prev_batch_time = _document_batch_time(latest_previous)
        cand_batch_time = _parse_iso_utc(batch.get("latestSnapshotSyncedAt"))
        if prev_batch_time is not None and cand_batch_time is not None:
            # 批次时间按秒对齐：上游 syncedAt 含微秒，而批次摘录截断到秒，
            # 未对齐会把同一批次的再次发布（如动态补入后刷新）误判为旧批次。
            if cand_batch_time < prev_batch_time.replace(microsecond=0):
                return _result(
                    "kept_previous",
                    reason="stale_batch",
                    doc=latest_previous,
                    target_season=batch["season"],
                    target_week=batch["week"],
                    warnings=warnings,
                )
        if candidate.get("week") == prev_week and candidate.get(
            "dataVersion"
        ) == latest_previous.get("dataVersion"):
            return _result(
                "unchanged",
                doc=latest_previous,
                target_season=batch["season"],
                target_week=batch["week"],
                warnings=warnings,
            )

    try:
        atomic_write(active_path, serialized, validate_json=True)
    except Exception as err:  # noqa: BLE001 - 写盘失败保留上一版本
        keep = latest_previous is not None and latest_previous.get("season") == candidate.get(
            "season"
        )
        reason = f"write_failed:{type(err).__name__}"
        if keep:
            return _result(
                "kept_previous",
                reason=reason,
                doc=latest_previous,
                target_season=batch["season"],
                target_week=batch["week"],
                warnings=warnings,
            )
        return _result(
            "unavailable",
            reason=reason,
            target_season=batch["season"],
            target_week=batch["week"],
            warnings=warnings,
        )

    payload = _result(
        "published",
        doc=candidate,
        target_season=batch["season"],
        target_week=batch["week"],
        warnings=warnings,
    )
    payload["path"] = active_path.as_posix()
    if core_doc is not None:
        try:
            core_build.write_core_document(runtime_dir / core_roster.CORE_FILENAME, core_doc)
            core_entry: dict[str, Any] = {
                "dataVersion": core_doc.get("dataVersion"),
                "plan": core_doc.get("plan"),
                "members": (core_doc.get("counts") or {}).get("members"),
                "path": (runtime_dir / core_roster.CORE_FILENAME).as_posix(),
            }
            payload["coreRoster"] = core_entry
        except Exception as err:  # noqa: BLE001 - 核心名单写入失败仅告警，基础名单已发布
            payload["warnings"] = [
                *payload.get("warnings", []),
                f"core_roster_write_failed:{type(err).__name__}",
            ]
    return payload


def publish_base_list(
    root: Path | str,
    *,
    runtime_dir: Path | str | None = None,
    site_dir: Path | str | None = None,
    env_name: str | None = None,
    parquet: Path | str | None = None,
    now: datetime | None = None,
    max_age_hours: float | None = None,
    lock_wait_seconds: float | None = None,
    players_pool: Mapping[str, Any] | Path | str | None = None,
    core_policy: Mapping[str, Any] | Path | str | bool | None = None,
) -> dict[str, Any]:
    """生成并原子发布基础名单；任何失败都不抛出，返回结构化状态并写脱敏日志。

    ``players_pool`` 默认 None（不合并全量池）；只有显式传入通过校验且赛季一致的
    球员池文档/路径时才合并，未获许可时保持既有合法来源。
    ``core_policy`` 默认 None（不启用核心名单精简）；显式为策略路径/映射/True 时，
    在合并全量池后按核心名单过滤发布视图（原始池与已发布旧版均不删除）。
    """
    root_path = Path(root)
    now_dt = _utc_now(now)
    env_label = (
        env_name.strip()
        if isinstance(env_name, str) and env_name.strip()
        else (os.environ.get("JFFL_APP_ENV", "dev").strip() or "dev")
    )
    parquet_path = Path(parquet).resolve() if parquet is not None else None
    if parquet_path is None:
        parquet_path = nflverse.resolve_pbp_cache_dir(root_path) / nflverse.ASSET_NAME["players"]
    wait_seconds = LOCK_WAIT_SECONDS if lock_wait_seconds is None else max(0.0, lock_wait_seconds)

    try:
        target_dir = resolve_runtime_dir(root_path, runtime_dir=runtime_dir, site_dir=site_dir)
    except ValueError as err:
        result = _result(
            "failed",
            reason=str(err),
            target_season=registry.resolve_target_season(root_path),
        )
        _write_publish_log(root_path, now=now_dt, env_name=env_label, result=result)
        return result

    active_path = active_file_path(target_dir)
    target_season = registry.resolve_target_season(root_path)
    if active_path.is_symlink():
        result = _result("failed", reason="published_file_symlink", target_season=target_season)
        _write_publish_log(root_path, now=now_dt, env_name=env_label, result=result)
        return result
    forbidden_names = _collect_forbidden_names(root_path)
    result: dict[str, Any]
    with _publish_lock(target_dir / LOCK_FILENAME, wait_seconds) as locked:
        if locked:
            result = _publish_locked(
                root_path,
                runtime_dir=target_dir,
                active_path=active_path,
                parquet_path=parquet_path,
                now_dt=now_dt,
                max_age_hours=max_age_hours,
                forbidden_names=forbidden_names,
                players_pool=players_pool,
                core_policy=core_policy,
                env_name=env_label,
            )
        else:
            previous_doc, _state = _read_existing(
                active_path, root=root_path, forbidden_names=forbidden_names
            )
            keep = previous_doc is not None and previous_doc.get("season") == target_season
            if keep:
                result = _result(
                    "kept_previous",
                    reason="publish_lock_busy",
                    doc=previous_doc,
                    target_season=target_season,
                )
            else:
                result = _result(
                    "unavailable", reason="publish_lock_busy", target_season=target_season
                )
    _write_publish_log(root_path, now=now_dt, env_name=env_label, result=result)
    return result


def publish_after_sync(
    root: Path | str,
    *,
    db_path: Path | str | None = None,
    env_name: str | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """同步后钩子入口：永不抛出，失败只作为步骤状态回报；不读写数据库。"""
    _ = db_path
    try:
        return publish_base_list(root, env_name=env_name, **kwargs)
    except Exception as err:  # noqa: BLE001
        return {"status": "failed", "reason": f"hook_exception:{type(err).__name__}"}


def _build_parser() -> Any:
    import argparse

    parser = argparse.ArgumentParser(
        description="发布球员数据中心基础名单（离线、无数据库写入、失败不改主同步结果）"
    )
    parser.add_argument("--root", required=True, help="工作区根目录")
    parser.add_argument("--env-name", default=None, help="环境标识（prod / dev）")
    parser.add_argument("--parquet", default=None, help="可选本地 players.parquet 路径")
    parser.add_argument(
        "--players-pool",
        default=None,
        help="可选：显式传入通过校验的全量球员池 JSON（默认不合并）",
    )
    parser.add_argument(
        "--core-policy",
        default=None,
        help="可选：启用核心名单精简；传策略 JSON 路径、JSON 字符串或 enabled（默认不启用）",
    )
    return parser


def _parse_core_policy_arg(raw: str | None) -> Mapping[str, Any] | Path | str | bool | None:
    if raw is None:
        return None
    text = raw.strip()
    if not text:
        return None
    if text.lower() in ("1", "true", "yes", "on", "enabled"):
        return True
    if text.startswith("{"):
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            return text
        return parsed if isinstance(parsed, Mapping) else True
    return text


def main(argv: list[str] | None = None) -> int:
    configure_stdout = getattr(sys.stdout, "reconfigure", None)
    if callable(configure_stdout):
        try:
            configure_stdout(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass
    args = _build_parser().parse_args(argv)
    root = Path(args.root).resolve()
    load_dotenv_if_present(root)
    result = publish_after_sync(
        root,
        env_name=args.env_name,
        parquet=args.parquet,
        players_pool=args.players_pool,
        core_policy=_parse_core_policy_arg(args.core_policy),
    )
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0 if result.get("status") in {"published", "unchanged"} else 1


if __name__ == "__main__":
    sys.exit(main())
