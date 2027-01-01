"""WB-04S.2 基础名单发布器：锁内版本判定、原子发布、日志与 CLI（守卫见 publish_guard.py）。"""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.common.config import load_dotenv_if_present
from src.common.filelock import release_lock, try_acquire_exclusive
from src.common.io import atomic_write, sha256_file
from src.common.time_fmt import parse_iso_utc as _parse_iso_utc
from src.pbp import nflverse
from src.players import base_list, core_build, core_roster, registry
from src.players.publish_guard import (
    ALLOWED_EVIDENCE,
    BASE_LIST_FILENAME,
    BASE_LIST_SCHEMA,
    COUNT_KEYS,
    DEFAULT_OBSERVE_AGE_HOURS,
    MAX_AGE_ENV,
    MAX_BASE_LIST_BYTES,
    RUNTIME_ENV,
    TOP_LEVEL_KEYS,
    InputRejected,
    _collect_forbidden_names,
    _computed_counts,
    _document_batch_time,
    _first_symlink_component,
    _observe_age_hours,
    _read_existing,
    _read_raw_document,
    _text_values,
    _valid_int,
    _validate_players_pool,
    active_file_path,
    check_input_batch,
    load_valid_published,
    resolve_runtime_dir,
    validate_candidate_document,
)

LOCK_FILENAME = ".base-list.lock"
LOCK_WAIT_SECONDS = 15.0
LOCK_POLL_SECONDS = 0.1
LOG_RELPATH = ("logs", "base_list_publish.jsonl")
LOG_MAX_BYTES = 2 * 1024 * 1024

__all__ = [
    "ALLOWED_EVIDENCE",
    "BASE_LIST_FILENAME",
    "BASE_LIST_SCHEMA",
    "COUNT_KEYS",
    "DEFAULT_OBSERVE_AGE_HOURS",
    "LOCK_FILENAME",
    "LOCK_POLL_SECONDS",
    "LOCK_WAIT_SECONDS",
    "LOG_MAX_BYTES",
    "LOG_RELPATH",
    "MAX_AGE_ENV",
    "MAX_BASE_LIST_BYTES",
    "RUNTIME_ENV",
    "TOP_LEVEL_KEYS",
    "InputRejected",
    "_collect_forbidden_names",
    "_computed_counts",
    "_document_batch_time",
    "_first_symlink_component",
    "_observe_age_hours",
    "_read_existing",
    "_read_raw_document",
    "_text_values",
    "_valid_int",
    "_validate_players_pool",
    "active_file_path",
    "check_input_batch",
    "load_valid_published",
    "main",
    "publish_after_sync",
    "publish_base_list",
    "resolve_runtime_dir",
    "validate_candidate_document",
]


def _utc_now(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now(tz=UTC)
    if now.tzinfo is None:
        return now.replace(tzinfo=UTC)
    return now.astimezone(UTC)


def _iso_seconds(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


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
    """生成并原子发布基础名单；任何失败都不抛出，返回结构化状态并写脱敏日志。"""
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
