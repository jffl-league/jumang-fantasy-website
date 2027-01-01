"""只读运维监控数据聚合、日志读取与口令校验（供 /api/ops/* 使用）。"""

from __future__ import annotations

import hmac
import json
import os
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from src.common.http_tunnel import (
    resolve_direct_timeout,
    resolve_stall_config,
    resolve_tunnel_proxy,
    resolve_tunnel_range_workers,
)
from src.common.job_status import assess_active_job
from src.common.logging import collect_runtime_secrets, sanitize_value
from src.common.network import (
    LEGACY_ESPN_LOG_REL,
    NETWORK_LOG_REL,
    OK_OUTCOMES,
    collect_proxy_secrets,
    load_network_events,
    summarize_network_events,
)
from src.common.protocol import redact
from src.db.store import SHARED_LEAGUE_SLUG, JfflStore
from src.pbp.nflverse import ASSET_NAME, resolve_pbp_cache_dir

if TYPE_CHECKING:
    from src.server.app import ServerConfig
    from src.server.scheduler import AutoSyncScheduler

_PROCESS_STARTED_MONO = time.monotonic()

_LOG_LINE_RE = re.compile(
    r"^\[(?P<bjt>[^|\]]+?)\s*\|\s*(?P<utc>[^\]]+?)\]\s*\[(?P<level>[A-Z]+)\]\s*(?P<msg>.*)$"
)


@dataclass(frozen=True)
class OpsPaths:
    """监控面板读取的运行时文件路径集合。"""

    state_file: Path
    active_job_file: Path
    auto_sync_log: Path
    sync_history_jsonl: Path
    network_log_roots: tuple[Path, ...]
    pbp_cache_dir: Path


def _epoch_to_utc_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def resolve_ops_paths(root: Path, db_path: Path) -> OpsPaths:
    """根据工作目录与数据库路径解析状态文件、日志与 PBP 缓存目录。"""
    resolved_root = root.resolve()
    resolved_db = db_path.resolve()
    state_file = resolved_db.parent / "sync-scheduler-state.json"
    active_job_file = resolved_db.parent / "active-job.json"
    if resolved_db.parent.name == "data":
        auto_sync_log = resolved_db.parent.parent / "logs" / "auto-sync.log"
    else:
        auto_sync_log = resolved_db.parent / "auto-sync.log"

    root_candidates = [
        resolved_root,
        resolved_root / ".live-release",
        resolved_db.parent.parent,
    ]
    network_log_roots: list[Path] = []
    seen_roots: set[Path] = set()
    for base in root_candidates:
        norm_base = base.resolve()
        if norm_base not in seen_roots:
            seen_roots.add(norm_base)
            network_log_roots.append(norm_base)

    deduped = [base / "logs" / "sync-history.jsonl" for base in network_log_roots]
    sync_history_jsonl = next((p for p in deduped if p.is_file()), deduped[0])

    return OpsPaths(
        state_file=state_file,
        active_job_file=active_job_file,
        auto_sync_log=auto_sync_log,
        sync_history_jsonl=sync_history_jsonl,
        network_log_roots=tuple(network_log_roots),
        pbp_cache_dir=resolve_pbp_cache_dir(resolved_root),
    )


def verify_ops_token(
    request_headers: Mapping[str, str],
    expected_token: str | None,
) -> tuple[bool, int, str]:
    """仅从请求头校验运维口令（fail-closed：未配置返回 503）。"""
    if not expected_token:
        return (False, 503, "Ops monitor disabled: JFFL_OPS_TOKEN not configured")

    lowered = {str(k).lower(): str(v) for k, v in request_headers.items()}
    provided = ""
    auth_header = lowered.get("authorization", "").strip()
    if auth_header:
        parts = auth_header.split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            provided = parts[1].strip()
    if not provided:
        provided = lowered.get("x-jffl-ops-token", "").strip()

    if not provided or not hmac.compare_digest(provided, expected_token):
        return (False, 401, "Unauthorized")
    return (True, 200, "OK")


def parse_auto_sync_log_line(raw: str) -> dict[str, Any]:
    """解析单行 auto-sync.log 结构化文本。"""
    match = _LOG_LINE_RE.match(raw)
    if not match:
        return {
            "bjt": None,
            "utc": None,
            "level": "RAW",
            "message": raw,
            "raw": raw,
        }
    return {
        "bjt": match.group("bjt").strip(),
        "utc": match.group("utc").strip(),
        "level": match.group("level").strip().upper(),
        "message": match.group("msg"),
        "raw": raw,
    }


def read_tail_lines(
    path: Path,
    *,
    max_lines: int = 500,
    max_bytes: int = 512 * 1024,
) -> list[str]:
    """从文件末尾按字节窗口安全读取最近 max_lines 行。"""
    if not path.is_file():
        return []
    try:
        size = path.stat().st_size
        if size <= 0:
            return []
        with path.open("rb") as fh:
            truncated = size > max_bytes
            if truncated:
                fh.seek(size - max_bytes)
            chunk = fh.read()
    except OSError:
        return []

    text = chunk.decode("utf-8", errors="replace")
    lines = text.splitlines()
    if truncated and lines:
        lines = lines[1:]
    if max_lines > 0 and len(lines) > max_lines:
        return lines[-max_lines:]
    return lines


def read_ops_logs(
    log_path: Path,
    *,
    lines: int = 200,
    level: str | None = None,
    q: str | None = None,
) -> dict[str, Any]:
    """读取、脱敏、统计并过滤 auto-sync.log 尾部记录（按时间正序返回）。"""
    safe_lines = max(1, min(int(lines), 500))
    if not log_path.is_file():
        return {
            "exists": False,
            "fileName": log_path.name,
            "sizeBytes": 0,
            "updatedAtUtc": None,
            "totalScanned": 0,
            "matched": 0,
            "levelCounts": {"INFO": 0, "WARN": 0, "ERROR": 0, "RAW": 0},
            "entries": [],
        }

    try:
        stat = log_path.stat()
        size_bytes = stat.st_size
        updated_at = _epoch_to_utc_iso(stat.st_mtime)
    except OSError:
        size_bytes = 0
        updated_at = None

    secrets = collect_runtime_secrets()
    raw_lines = read_tail_lines(log_path, max_lines=max(safe_lines * 3, 500))
    level_counts: dict[str, int] = {"INFO": 0, "WARN": 0, "ERROR": 0, "RAW": 0}
    parsed_entries: list[dict[str, Any]] = []

    for raw in raw_lines:
        safe_raw = redact(raw, *secrets)
        entry = parse_auto_sync_log_line(safe_raw)
        lvl = str(entry["level"])
        level_counts[lvl] = level_counts.get(lvl, 0) + 1
        parsed_entries.append(entry)

    want_level = (level or "").strip().upper()
    filter_by_level = bool(want_level and want_level != "ALL")
    want_query = (q or "").strip().lower()

    filtered: list[dict[str, Any]] = []
    for entry in parsed_entries:
        if filter_by_level and str(entry["level"]).upper() != want_level:
            continue
        if want_query and want_query not in str(entry["raw"]).lower():
            continue
        filtered.append(entry)

    matched = len(filtered)
    sliced = filtered[-safe_lines:]
    return {
        "exists": True,
        "fileName": log_path.name,
        "sizeBytes": size_bytes,
        "updatedAtUtc": updated_at,
        "totalScanned": len(parsed_entries),
        "matched": matched,
        "levelCounts": level_counts,
        "entries": sliced,
    }


def collect_pbp_cache_status(cache_dir: Path) -> dict[str, Any]:
    """收集 nflverse PBP Parquet 缓存文件大小与更新时间。"""
    if not cache_dir.is_dir():
        return {
            "exists": False,
            "fileCount": 0,
            "totalBytes": 0,
            "gamesReady": False,
            "files": [],
        }

    files: list[dict[str, Any]] = []
    total_bytes = 0
    games_name = ASSET_NAME["games"]
    games_ready = False
    try:
        children = sorted(cache_dir.iterdir(), key=lambda p: p.name)
    except OSError:
        children = []

    for child in children:
        if child.name.startswith("."):
            continue
        try:
            if not child.is_file():
                continue
            st = child.stat()
        except OSError:
            continue
        total_bytes += st.st_size
        if child.name == games_name:
            games_ready = True
        files.append(
            {
                "name": child.name,
                "sizeBytes": st.st_size,
                "updatedAtUtc": _epoch_to_utc_iso(st.st_mtime),
            }
        )

    return {
        "exists": True,
        "fileCount": len(files),
        "totalBytes": total_bytes,
        "gamesReady": games_ready,
        "files": files,
    }


def _normalize_sync_run(
    raw: Mapping[str, Any], *, source: str, default_league: str
) -> dict[str, Any]:
    raw_steps = raw.get("steps")
    steps: dict[str, Any] = dict(raw_steps) if isinstance(raw_steps, dict) else {}
    raw_exit = raw.get("exitCode")
    exit_code = (
        int(raw_exit)
        if isinstance(raw_exit, (int, float)) and not isinstance(raw_exit, bool)
        else 0
    )
    return {
        "source": source,
        "league": str(raw.get("league") or default_league),
        "runId": str(raw.get("runId") or ""),
        "trigger": str(raw.get("trigger") or "unknown"),
        "checkpoint": raw.get("checkpoint"),
        "status": str(raw.get("status") or "UNKNOWN"),
        "exitCode": exit_code,
        "startedAt": raw.get("startedAt"),
        "finishedAt": raw.get("finishedAt"),
        "durationSec": raw.get("durationSec"),
        "scheduleDriftMin": raw.get("scheduleDriftMin"),
        "inWindow": raw.get("inWindow"),
        "changed": bool(raw.get("changed", False)),
        "deployed": bool(raw.get("deployed", False)),
        "failedStage": raw.get("failedStage"),
        "error": raw.get("error"),
        "steps": steps,
    }


def _run_richness(entry: Mapping[str, Any]) -> int:
    score = 0
    if entry.get("steps"):
        score += len(entry["steps"])
    if entry.get("error"):
        score += 2
    if entry.get("failedStage"):
        score += 1
    if entry.get("source") == "db":
        score += 1
    return score


def _read_jsonl_runs(jsonl_path: Path, *, limit: int) -> list[dict[str, Any]]:
    if not jsonl_path.is_file():
        return []
    records: list[dict[str, Any]] = []
    try:
        lines = jsonl_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        try:
            item = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict):
            records.append(item)
    records.reverse()
    return records[:limit]


def collect_sync_runs(
    store: JfflStore | None,
    jsonl_path: Path,
    *,
    limit: int = 30,
) -> list[dict[str, Any]]:
    """合并 SQLite sync_runs 与 sync-history.jsonl，去重并按开始时间倒序返回。"""
    safe_limit = max(1, min(int(limit), 100))
    candidates: list[dict[str, Any]] = []

    if store is not None:
        for row in store.list_sync_runs_with_league(limit=safe_limit):
            candidates.append(_normalize_sync_run(row, source="db", default_league="elite"))

    for row in _read_jsonl_runs(jsonl_path, limit=safe_limit):
        candidates.append(_normalize_sync_run(row, source="jsonl", default_league="all"))

    deduped: dict[tuple[str, str, str], dict[str, Any]] = {}
    for entry in candidates:
        key = (
            str(entry.get("league") or ""),
            str(entry.get("runId") or ""),
            str(entry.get("startedAt") or ""),
        )
        prev = deduped.get(key)
        if prev is None or _run_richness(entry) > _run_richness(prev):
            deduped[key] = entry

    merged = list(deduped.values())
    merged.sort(key=lambda item: str(item.get("startedAt") or ""), reverse=True)
    return merged[:safe_limit]


def _load_persisted_scheduler_state(state_file: Path) -> dict[str, Any]:
    if not state_file.is_file():
        return {}
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _build_scheduler_snapshot(
    scheduler: AutoSyncScheduler | None,
    state_file: Path,
    *,
    paused: bool,
) -> dict[str, Any]:
    persisted = _load_persisted_scheduler_state(state_file)
    if scheduler is not None:
        info = dict(scheduler.get_runtime_state().to_public_dict())
        info["source"] = "live"
        info["paused"] = paused
        info["lastPbpEtag"] = persisted.get("lastPbpEtag")
        info["lastWeekOpenDate"] = persisted.get("lastWeekOpenDate")
        info["lastWeekRolloverDate"] = persisted.get("lastWeekRolloverDate")
        info["lastAtlasSyncDate"] = persisted.get("lastAtlasSyncDate")
        info["lastStatCorrectionDate"] = persisted.get("lastStatCorrectionDate")
        return info

    if persisted:
        return {
            "enabled": False,
            "daemonRunning": False,
            "phase": "disabled",
            "source": "persisted_file",
            "paused": paused,
            "startupGraceUntilUtc": None,
            "targetGameday": None,
            "nextCheckAtUtc": None,
            "retryAttempt": 0,
            "cooldownReason": persisted.get("cooldownReason"),
            "cooldownUntilUtc": persisted.get("cooldownUntilUtc"),
            "lastSyncedGameday": persisted.get("lastSyncedGameday"),
            "lastPbpEtag": persisted.get("lastPbpEtag"),
            "lastWeekOpenDate": persisted.get("lastWeekOpenDate"),
            "lastWeekRolloverDate": persisted.get("lastWeekRolloverDate"),
            "lastAtlasSyncDate": persisted.get("lastAtlasSyncDate"),
            "lastStatCorrectionDate": persisted.get("lastStatCorrectionDate"),
            "lastRunAtUtc": persisted.get("lastRunAtUtc"),
            "lastRunStatus": persisted.get("lastRunStatus"),
            "lastRunDetail": persisted.get("lastRunDetail"),
        }

    return {
        "enabled": False,
        "daemonRunning": False,
        "phase": "disabled",
        "source": "unavailable",
        "paused": paused,
        "startupGraceUntilUtc": None,
        "targetGameday": None,
        "nextCheckAtUtc": None,
        "retryAttempt": 0,
        "cooldownReason": None,
        "cooldownUntilUtc": None,
        "lastSyncedGameday": None,
        "lastPbpEtag": None,
        "lastWeekOpenDate": None,
        "lastWeekRolloverDate": None,
        "lastAtlasSyncDate": None,
        "lastStatCorrectionDate": None,
        "lastRunAtUtc": None,
        "lastRunStatus": None,
        "lastRunDetail": None,
    }


def _extract_league_names(store: JfflStore) -> dict[str, str]:
    doc = store.get_document(SHARED_LEAGUE_SLUG, "leagues")
    if doc is None:
        return {}
    try:
        parsed = doc.parsed()
    except (ValueError, TypeError):
        return {}
    raw_items = parsed.get("leagues") if isinstance(parsed, dict) else parsed
    if not isinstance(raw_items, list):
        return {}
    names: dict[str, str] = {}
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        slug = str(item.get("slug") or "").strip()
        label = str(item.get("shortName") or item.get("name") or "").strip()
        if slug and label:
            names[slug] = label
    return names


def collect_active_job_snapshot(
    active_job_file: Path,
    *,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """读取并评估 active-job.json 心跳快照（不含 pid 与服务器路径）。"""
    empty: dict[str, Any] = {
        "exists": False,
        "state": "idle",
        "status": "idle",
        "job": "",
        "stage": "",
        "substep": "",
        "route": "",
        "bytesDone": None,
        "bytesTotal": None,
        "progressPct": None,
        "speedKBps": None,
        "etaSec": None,
        "elapsedSec": None,
        "ageSinceUpdateSec": None,
        "pidAlive": None,
        "startedAtUtc": None,
        "updatedAtUtc": None,
        "finishedAtUtc": None,
        "lastJob": "",
        "lastStatus": "idle",
        "message": "",
        "summary": "空闲（无运行中任务）",
    }
    if not active_job_file.is_file():
        return empty
    try:
        raw = json.loads(active_job_file.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return empty
    if not isinstance(raw, dict):
        return empty

    assessed = assess_active_job(raw, now_utc=now_utc)
    b_done = raw.get("bytesDone")
    b_tot = raw.get("bytesTotal")
    done_int = b_done if isinstance(b_done, int) and not isinstance(b_done, bool) else None
    tot_int = b_tot if isinstance(b_tot, int) and not isinstance(b_tot, bool) else None
    progress_pct = (
        round(min(100.0, done_int * 100.0 / tot_int), 1)
        if done_int is not None and tot_int is not None and tot_int > 0
        else None
    )
    raw_speed = raw.get("instSpeedKBps")
    if not isinstance(raw_speed, (int, float)) or isinstance(raw_speed, bool) or raw_speed <= 0:
        raw_speed = raw.get("speedKBps")
    speed_kbps = (
        round(float(raw_speed), 2)
        if isinstance(raw_speed, (int, float)) and not isinstance(raw_speed, bool) and raw_speed > 0
        else None
    )
    raw_eta = raw.get("etaSec")
    eta_sec = (
        round(float(raw_eta), 1)
        if isinstance(raw_eta, (int, float)) and not isinstance(raw_eta, bool) and raw_eta >= 0
        else None
    )
    payload: dict[str, Any] = {
        "exists": True,
        "state": str(assessed.get("state") or "idle"),
        "status": str(raw.get("status") or "idle"),
        "job": str(raw.get("job") or ""),
        "stage": str(raw.get("stage") or ""),
        "substep": str(raw.get("substep") or ""),
        "route": str(raw.get("route") or ""),
        "bytesDone": done_int,
        "bytesTotal": tot_int,
        "progressPct": progress_pct,
        "speedKBps": speed_kbps,
        "etaSec": eta_sec,
        "elapsedSec": (
            round(float(assessed["elapsedSec"]), 1)
            if isinstance(assessed.get("elapsedSec"), (int, float))
            else None
        ),
        "ageSinceUpdateSec": (
            round(float(assessed["ageSinceUpdateSec"]), 1)
            if isinstance(assessed.get("ageSinceUpdateSec"), (int, float))
            else None
        ),
        "pidAlive": assessed.get("pidAlive"),
        "startedAtUtc": raw.get("startedAtUtc"),
        "updatedAtUtc": raw.get("updatedAtUtc"),
        "finishedAtUtc": raw.get("finishedAtUtc"),
        "lastJob": str(raw.get("lastJob") or ""),
        "lastStatus": str(raw.get("lastStatus") or "idle"),
        "message": str(raw.get("message") or ""),
        "summary": str(assessed.get("summary") or ""),
    }
    return sanitize_value(payload, collect_runtime_secrets() + collect_proxy_secrets())


def _network_event_dedup_key(ev: Mapping[str, Any]) -> tuple[Any, ...]:
    return (
        ev.get("atUtc"),
        ev.get("module"),
        ev.get("host"),
        ev.get("purpose"),
        ev.get("outcome"),
        ev.get("bytes"),
        ev.get("durationSec"),
    )


def read_ops_network(
    log_roots: Sequence[Path],
    *,
    hours: float = 24.0,
    host: str | None = None,
    route: str | None = None,
    failed_only: bool = False,
    switched_only: bool = False,
    limit: int = 100,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """合并多运行目录的出站网络路由日志，返回脱敏汇总、明细与隧道策略状态。"""
    ref_utc = now_utc or datetime.now(UTC)
    if ref_utc.tzinfo is None:
        ref_utc = ref_utc.replace(tzinfo=UTC)
    else:
        ref_utc = ref_utc.astimezone(UTC)

    safe_hours = max(1.0, min(float(hours), 168.0))
    safe_limit = max(1, min(int(limit), 500))

    exists = False
    latest_mtime: float | None = None
    deduped: dict[tuple[Any, ...], dict[str, Any]] = {}
    for root in log_roots:
        has_file = False
        for rel in (NETWORK_LOG_REL, LEGACY_ESPN_LOG_REL):
            candidate = root / rel
            if candidate.is_file():
                has_file = True
                try:
                    mtime = candidate.stat().st_mtime
                except OSError:
                    continue
                if latest_mtime is None or mtime > latest_mtime:
                    latest_mtime = mtime
        if not has_file:
            continue
        exists = True
        for ev in load_network_events(root, hours=safe_hours, now_utc=ref_utc):
            key = _network_event_dedup_key(ev)
            if key not in deduped:
                deduped[key] = ev

    window_events = sorted(
        deduped.values(),
        key=lambda ev: str(ev.get("atUtc") or ev.get("atBjt") or ""),
        reverse=True,
    )
    available_hosts = sorted(
        {str(ev.get("host") or "").strip() for ev in window_events if ev.get("host")}
    )
    available_routes = sorted(
        {str(ev.get("finalRoute") or "").strip() for ev in window_events if ev.get("finalRoute")}
    )

    host_filter = (host or "").strip().lower()
    if host_filter == "all":
        host_filter = ""
    route_filter = (route or "").strip().lower()
    if route_filter == "all":
        route_filter = ""

    filtered: list[dict[str, Any]] = []
    for ev in window_events:
        if host_filter and host_filter not in str(ev.get("host") or "").lower():
            continue
        if route_filter and str(ev.get("finalRoute") or "").strip().lower() != route_filter:
            continue
        if failed_only and str(ev.get("outcome") or "") in OK_OUTCOMES:
            continue
        if switched_only and not bool(ev.get("switchedToTunnel")):
            continue
        filtered.append(ev)

    summary = summarize_network_events(filtered)
    total_events = len(filtered)
    ok_count = sum(1 for ev in filtered if str(ev.get("outcome") or "") in OK_OUTCOMES)
    failed_count = total_events - ok_count
    direct_failed_count = sum(1 for ev in filtered if bool(ev.get("directFailed")))
    switched_count = sum(1 for ev in filtered if bool(ev.get("switchedToTunnel")))
    total_bytes = sum(
        int(ev["bytes"])
        for ev in filtered
        if isinstance(ev.get("bytes"), int) and not isinstance(ev.get("bytes"), bool)
    )
    stall_timeout_sec, min_speed_kbps = resolve_stall_config()
    tunnel_policy: dict[str, Any] = {
        "tunnelConfigured": bool(resolve_tunnel_proxy()),
        "envProxyActive": any(
            os.environ.get(k, "").strip()
            for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy")
        ),
        "directTimeoutSec": resolve_direct_timeout(),
        "tunnelRangeWorkers": resolve_tunnel_range_workers(),
        "stallTimeoutSec": stall_timeout_sec,
        "minSpeedKBps": min_speed_kbps,
    }

    payload: dict[str, Any] = {
        "generatedAtUtc": ref_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "exists": exists,
        "updatedAtUtc": _epoch_to_utc_iso(latest_mtime) if latest_mtime is not None else None,
        "hours": safe_hours,
        "totalInWindow": len(window_events),
        "matched": total_events,
        "availableHosts": available_hosts,
        "availableRoutes": available_routes,
        "tunnelPolicy": tunnel_policy,
        "totals": {
            "totalEvents": total_events,
            "okCount": ok_count,
            "failedCount": failed_count,
            "directFailedCount": direct_failed_count,
            "switchedCount": switched_count,
            "successRatePct": round(ok_count * 100.0 / total_events, 1) if total_events else None,
            "totalBytes": total_bytes,
        },
        "byRoute": summary.get("byRoute") or [],
        "events": filtered[:safe_limit],
    }
    return sanitize_value(payload, collect_runtime_secrets() + collect_proxy_secrets())


def build_ops_overview(
    config: ServerConfig,
    *,
    scheduler: AutoSyncScheduler | None = None,
    git_commit: str | None = None,
    runs_limit: int = 30,
) -> dict[str, Any]:
    """聚合服务状态、调度器快照、多盟与图鉴新鲜度、PBP 缓存、活跃任务与同步历史。"""
    paths = resolve_ops_paths(config.root, config.db_path)
    pause_configured = config.pause_file is not None
    paused = bool(config.pause_file is not None and config.pause_file.exists())
    site_dir_mode = "dist" if config.site_dir.name == "dist" else config.site_dir.name

    store: JfflStore | None = (
        JfflStore(config.db_path, readonly=True)
        if (config.db_path.is_file() and config.db_path.stat().st_size > 0)
        else None
    )
    try:
        if store is not None:
            summary = store.status_summary()
            league_names = _extract_league_names(store)
            enriched_leagues = []
            for item in summary.get("leagues") or []:
                slug = str(item.get("slug") or "")
                enriched_leagues.append(
                    {
                        **item,
                        "name": league_names.get(slug, slug),
                    }
                )
            database_info: dict[str, Any] = {
                "ready": True,
                "dbName": config.db_path.name,
                "schemaVersion": summary.get("schemaVersion"),
                "journalMode": summary.get("journalMode"),
                "sizeBytes": summary.get("sizeBytes"),
                "counts": summary.get("counts"),
                "leagues": enriched_leagues,
                "atlasSeasons": summary.get("atlasSeasons"),
                "lastIngestAt": summary.get("lastIngestAt"),
            }
        else:
            database_info = {
                "ready": False,
                "dbName": config.db_path.name,
                "schemaVersion": None,
                "journalMode": None,
                "sizeBytes": 0,
                "counts": {},
                "leagues": [],
                "atlasSeasons": [],
                "lastIngestAt": None,
            }

        sync_runs = collect_sync_runs(store, paths.sync_history_jsonl, limit=runs_limit)
    finally:
        if store is not None:
            store.close()

    payload: dict[str, Any] = {
        "generatedAtUtc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "service": {
            "env": config.env_name,
            "commit": git_commit,
            "defaultLeague": config.default_league,
            "autoSyncEnabled": config.auto_sync,
            "paused": paused,
            "pauseSentinelConfigured": pause_configured,
            "siteDirMode": site_dir_mode,
            "uptimeSec": round(max(0.0, time.monotonic() - _PROCESS_STARTED_MONO), 1),
        },
        "scheduler": _build_scheduler_snapshot(
            scheduler,
            paths.state_file,
            paused=paused,
        ),
        "activeJob": collect_active_job_snapshot(paths.active_job_file),
        "database": database_info,
        "pbpCache": collect_pbp_cache_status(paths.pbp_cache_dir),
        "syncRuns": sync_runs,
    }
    return sanitize_value(payload, collect_runtime_secrets() + collect_proxy_secrets())
