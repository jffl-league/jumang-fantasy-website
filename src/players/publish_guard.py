"""WB-04S.2 基础名单发布守卫：运行目录校验、输入批次核验、文档合同与隐私校验。"""

from __future__ import annotations

import json
import os
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, TypeGuard

from src.common.io import sha256_file
from src.common.time_fmt import parse_iso_utc as _parse_iso_utc
from src.players import base_list, registry

BASE_LIST_FILENAME = "base-list.json"
BASE_LIST_SCHEMA = base_list.BASE_LIST_SCHEMA
RUNTIME_ENV = "JFFL_BASE_LIST_DIR"
MAX_AGE_ENV = "JFFL_BASE_LIST_MAX_AGE_HOURS"
DEFAULT_OBSERVE_AGE_HOURS = 168.0
MAX_BASE_LIST_BYTES = 5 * 1024 * 1024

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


def _iso_seconds(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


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
