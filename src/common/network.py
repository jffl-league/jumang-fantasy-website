"""全站统一出站网络路由日志（7 天 TTL）、真实路由判定、旧日志迁移与统计聚合。"""

from __future__ import annotations

import json
import os
import threading
import urllib.parse
from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from src.common.constants import BJT
from src.common.io import atomic_write
from src.common.logging import collect_runtime_secrets, sanitize_value

NETWORK_LOG_REL = Path("logs") / "network-route.jsonl"
LEGACY_ESPN_LOG_REL = Path("logs") / "espn-network.jsonl"
LEGACY_ESPN_HOST = "lm-api-reads.fantasy.espn.com"
DEFAULT_NETWORK_LOG_TTL_DAYS = 7.0
DEFAULT_NETWORK_LOG_MAX = 10000
OK_OUTCOMES = frozenset({"ok", "not_modified", "FETCHED"})

_PROXY_ENV_KEYS = (
    "JFFL_ESPN_FALLBACK_PROXY",
    "JFFL_TUNNEL_PROXY",
    "HTTPS_PROXY",
    "https_proxy",
    "HTTP_PROXY",
    "http_proxy",
    "ALL_PROXY",
    "all_proxy",
)

_NETWORK_LOG_ROOT: ContextVar[Path | None] = ContextVar("jffl_network_log_root", default=None)
_LOG_WRITE_LOCK = threading.Lock()


@contextmanager
def network_log_context(root: Path | None) -> Iterator[None]:
    """在当前执行上下文绑定网络日志根目录（嵌套安全、自动恢复）。"""
    token = _NETWORK_LOG_ROOT.set(Path(root) if root is not None else None)
    try:
        yield
    finally:
        _NETWORK_LOG_ROOT.reset(token)


def resolve_network_log_root(log_root: Path | None = None) -> Path | None:
    """解析网络日志根目录：显式参数 > ContextVar > JFFL_NETWORK_LOG_ROOT（不回退 REPO_ROOT）。"""
    if log_root is not None:
        return Path(log_root)
    ctx_root = _NETWORK_LOG_ROOT.get()
    if ctx_root is not None:
        return ctx_root
    raw = os.environ.get("JFFL_NETWORK_LOG_ROOT", "").strip()
    return Path(raw) if raw else None


def resolve_network_log_ttl_days() -> float:
    """读取日志 TTL（天）；非法或 <= 0 时回退默认 7 天。"""
    raw = os.environ.get("JFFL_NETWORK_LOG_TTL_DAYS", "").strip()
    if not raw:
        return DEFAULT_NETWORK_LOG_TTL_DAYS
    try:
        val = float(raw)
    except ValueError:
        return DEFAULT_NETWORK_LOG_TTL_DAYS
    return val if val > 0 else DEFAULT_NETWORK_LOG_TTL_DAYS


def _host_matches_no_proxy(host: str, no_proxy_raw: str) -> bool:
    """判定目标 host 是否命中 NO_PROXY / no_proxy 列表。"""
    target = host.strip().lower().strip("[]")
    if not target or not no_proxy_raw.strip():
        return False
    for entry in no_proxy_raw.split(","):
        pat = entry.strip().lower()
        if not pat:
            continue
        if pat == "*":
            return True
        if ":" in pat and not pat.startswith("["):
            pat_host, _ = pat.rsplit(":", 1)
            pat = pat_host
        pat = pat.strip("[]")
        if pat.startswith("."):
            suffix = pat
            bare = pat[1:]
            if target == bare or target.endswith(suffix):
                return True
        elif target == pat or target.endswith("." + pat):
            return True
    return False


def _env_proxy_url(scheme: str, env: Mapping[str, str]) -> str:
    low = scheme.lower()
    keys = (
        ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy")
        if low == "https"
        else ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy")
    )
    for k in keys:
        val = env.get(k, "").strip()
        if val:
            return val
    return ""


def detect_effective_route(
    url: str,
    *,
    explicit_proxy: str | None = None,
    disable_env_proxy: bool = False,
    is_mirror: bool = False,
    env: Mapping[str, str] | None = None,
) -> tuple[str, str]:
    """判定请求的 (configured_mode, actual_route)，消除全局代理下误报 direct。"""
    eff_env = os.environ if env is None else env
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    scheme = (parsed.scheme or "https").lower()
    proxy_val = _env_proxy_url(scheme, eff_env)
    no_proxy_val = eff_env.get("NO_PROXY") or eff_env.get("no_proxy") or ""
    env_proxy_hit = bool(proxy_val) and not _host_matches_no_proxy(host, no_proxy_val)

    if explicit_proxy and explicit_proxy.strip():
        return ("explicit_proxy", "tunnel")
    if disable_env_proxy:
        return ("direct_forced", "mirror" if is_mirror else "direct")
    if is_mirror:
        if env_proxy_hit:
            return ("mirror_env_proxy", "mirror_via_proxy")
        return ("mirror", "mirror")
    if env_proxy_hit:
        return ("env_proxy", "env_proxy")
    return ("direct", "direct")


def collect_proxy_secrets(env: Mapping[str, str] | None = None) -> tuple[str, ...]:
    """收集环境变量中可能含凭据或内网拓扑的代理地址值用于脱敏。"""
    eff_env = os.environ if env is None else env
    vals: list[str] = []
    for k in _PROXY_ENV_KEYS:
        v = eff_env.get(k, "").strip()
        if v and v not in vals:
            vals.append(v)
    return tuple(vals)


def classify_network_exception(exc: BaseException) -> str:
    """将常见网络异常映射为稳定 outcome 枚举。"""
    name = type(exc).__name__.lower()
    if "stall" in name or "downloadstall" in name:
        return "stall"
    if isinstance(exc, TimeoutError) or "timeout" in name or "timed out" in str(exc).lower():
        return "timeout"
    return "network_error"


def _parse_iso_utc(raw: Any) -> datetime | None:
    if not isinstance(raw, str):
        return None
    s = raw.strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _normalize_route_name(raw: Any) -> str:
    val = str(raw or "").strip()
    if not val:
        return "unknown"
    if val == "fallback_proxy":
        return "tunnel"
    return val


def _compute_speed_kbps(bytes_count: int | None, duration_sec: float | None) -> float | None:
    if bytes_count is None or bytes_count <= 0 or duration_sec is None or duration_sec <= 0:
        return None
    return round((bytes_count / 1024.0) / duration_sec, 2)


def convert_legacy_espn_network_entry(legacy: Mapping[str, Any]) -> dict[str, Any] | None:
    """将旧 logs/espn-network.jsonl 记录无损转换为统一 network-route schema。"""
    dt_utc = _parse_iso_utc(legacy.get("atUtc")) or _parse_iso_utc(legacy.get("atBjt"))
    if dt_utc is None:
        return None
    dt_bjt = dt_utc.astimezone(BJT)

    raw_attempts = legacy.get("attempts")
    norm_attempts: list[dict[str, Any]] = []
    dur_sum = 0.0
    has_dur = False
    has_tunnel_attempt = False
    last_http_status: int | None = None
    if isinstance(raw_attempts, list):
        for item in raw_attempts:
            if not isinstance(item, Mapping):
                continue
            r_name = _normalize_route_name(item.get("route"))
            if r_name == "tunnel":
                has_tunnel_attempt = True
            norm_item = dict(item)
            norm_item["route"] = r_name
            norm_attempts.append(norm_item)
            d_val = item.get("durationSec")
            if isinstance(d_val, (int, float)) and not isinstance(d_val, bool):
                dur_sum += float(d_val)
                has_dur = True
            st_val = item.get("httpStatus")
            if isinstance(st_val, int) and not isinstance(st_val, bool):
                last_http_status = st_val

    duration_sec = round(dur_sum, 2) if has_dur else 0.0
    payload_bytes = legacy.get("payloadBytes")
    bytes_count = (
        int(payload_bytes)
        if isinstance(payload_bytes, int) and not isinstance(payload_bytes, bool)
        else None
    )
    used_fb = bool(legacy.get("usedFallbackProxy"))
    configured_mode = "fallback_proxy" if (used_fb or has_tunnel_attempt) else "direct"
    final_route = _normalize_route_name(legacy.get("finalRoute"))
    outcome = str(legacy.get("outcome") or "unknown")
    attempt_count = len(norm_attempts) or int(legacy.get("attemptCount") or 0)

    entry: dict[str, Any] = {
        "schemaVersion": 1,
        "atBjt": dt_bjt.isoformat(timespec="seconds"),
        "atUtc": dt_utc.isoformat(timespec="seconds"),
        "weekdayBjt": dt_bjt.strftime("%a"),
        "hourBjt": dt_bjt.hour,
        "module": "espn.league",
        "host": LEGACY_ESPN_HOST,
        "method": "GET",
        "purpose": str(legacy.get("league") or ""),
        "configuredMode": configured_mode,
        "finalRoute": final_route,
        "switchedToTunnel": used_fb,
        "directFailed": bool(legacy.get("directFailed")),
        "attemptCount": attempt_count,
        "outcome": outcome,
        "httpStatus": last_http_status,
        "bytes": bytes_count,
        "durationSec": duration_sec,
        "speedKBps": _compute_speed_kbps(bytes_count, duration_sec),
        "attempts": norm_attempts,
        "migratedFrom": "espn-network.jsonl",
    }
    for key in ("league", "season", "week", "checkpoint"):
        if key in legacy:
            entry[key] = legacy[key]
    return entry


def prune_records_by_ttl(
    records: Sequence[dict[str, Any]],
    *,
    now_utc: datetime,
    ttl_days: float = DEFAULT_NETWORK_LOG_TTL_DAYS,
    max_entries: int = DEFAULT_NETWORK_LOG_MAX,
) -> list[dict[str, Any]]:
    """按 UTC 时间戳裁剪超过 TTL 的历史记录，并限制最大安全条数。"""
    ref_utc = now_utc.replace(tzinfo=UTC) if now_utc.tzinfo is None else now_utc.astimezone(UTC)
    cutoff = ref_utc - timedelta(days=ttl_days)
    kept: list[dict[str, Any]] = []
    for rec in records:
        dt = _parse_iso_utc(rec.get("atUtc")) or _parse_iso_utc(rec.get("atBjt"))
        if dt is None or dt < cutoff:
            continue
        kept.append(rec)
    if max_entries > 0 and len(kept) > max_entries:
        kept = kept[-max_entries:]
    return kept


def _read_jsonl_dicts(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    out: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            item = json.loads(stripped)
            if isinstance(item, dict):
                out.append(item)
        except json.JSONDecodeError:
            continue
    return out


def _write_jsonl_dicts(path: Path, records: Sequence[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)
    atomic_write(path, body, validate_json=False)


def _record_dedup_key(rec: Mapping[str, Any]) -> tuple[Any, ...]:
    return (
        rec.get("atUtc"),
        rec.get("module"),
        rec.get("purpose"),
        rec.get("outcome"),
        rec.get("bytes"),
    )


def _migrate_legacy_unlocked(
    root: Path,
    *,
    now_utc: datetime,
    ttl_days: float,
) -> int:
    legacy_path = root / LEGACY_ESPN_LOG_REL
    if not legacy_path.is_file():
        return 0
    new_path = root / NETWORK_LOG_REL
    existing = _read_jsonl_dicts(new_path)
    legacy_rows = _read_jsonl_dicts(legacy_path)

    converted: list[dict[str, Any]] = []
    for row in legacy_rows:
        item = convert_legacy_espn_network_entry(row)
        if item is not None:
            converted.append(item)

    seen: set[tuple[Any, ...]] = {_record_dedup_key(r) for r in existing}
    merged = list(existing)
    added = 0
    for item in converted:
        key = _record_dedup_key(item)
        if key in seen:
            continue
        seen.add(key)
        merged.append(item)
        added += 1

    merged.sort(key=lambda r: str(r.get("atUtc") or ""))
    pruned = prune_records_by_ttl(merged, now_utc=now_utc, ttl_days=ttl_days)
    _write_jsonl_dicts(new_path, pruned)
    legacy_path.unlink(missing_ok=True)
    return min(added, len(pruned)) if added > 0 else 0


def migrate_legacy_espn_network_log(
    root: Path,
    *,
    now_utc: datetime | None = None,
    ttl_days: float | None = None,
) -> int:
    """将旧 logs/espn-network.jsonl 幂等迁移至 logs/network-route.jsonl 并删除旧文件。"""
    ref_utc = now_utc or datetime.now(UTC)
    eff_ttl = resolve_network_log_ttl_days() if ttl_days is None else ttl_days
    with _LOG_WRITE_LOCK:
        return _migrate_legacy_unlocked(root, now_utc=ref_utc, ttl_days=eff_ttl)


def record_network_event(
    root: Path | None = None,
    *,
    module: str,
    url: str,
    method: str = "GET",
    purpose: str = "",
    configured_mode: str,
    final_route: str,
    outcome: str,
    duration_sec: float,
    switched_to_tunnel: bool = False,
    direct_failed: bool | None = None,
    bytes_count: int | None = None,
    http_status: int | None = None,
    attempts: list[dict[str, Any]] | None = None,
    error: str | None = None,
    extra_fields: Mapping[str, Any] | None = None,
    extra_secrets: tuple[str, ...] = (),
    now_utc: datetime | None = None,
    ttl_days: float | None = None,
) -> dict[str, Any] | None:
    """脱敏追加一条全站网络路由日志（按 7 天 TTL 滚动，非阻断）。"""
    target_root = resolve_network_log_root(root)
    if target_root is None:
        return None
    try:
        ref_utc = now_utc or datetime.now(UTC)
        if ref_utc.tzinfo is None:
            ref_utc = ref_utc.replace(tzinfo=UTC)
        else:
            ref_utc = ref_utc.astimezone(UTC)
        dt_bjt = ref_utc.astimezone(BJT)
        host = (urllib.parse.urlparse(url).hostname or "").lower()
        dur = round(max(0.0, float(duration_sec)), 3)
        norm_bytes = int(bytes_count) if bytes_count is not None and bytes_count >= 0 else None
        eff_attempts = list(attempts) if attempts is not None else []
        eff_direct_failed = (
            bool(direct_failed)
            if direct_failed is not None
            else (final_route == "direct" and outcome not in OK_OUTCOMES)
        )
        entry: dict[str, Any] = {
            "schemaVersion": 1,
            "atBjt": dt_bjt.isoformat(timespec="seconds"),
            "atUtc": ref_utc.isoformat(timespec="seconds"),
            "weekdayBjt": dt_bjt.strftime("%a"),
            "hourBjt": dt_bjt.hour,
            "module": module,
            "host": host,
            "method": method.upper(),
            "purpose": purpose,
            "configuredMode": configured_mode,
            "finalRoute": final_route,
            "switchedToTunnel": bool(switched_to_tunnel),
            "directFailed": eff_direct_failed,
            "attemptCount": len(eff_attempts) if eff_attempts else 1,
            "outcome": outcome,
            "httpStatus": http_status,
            "bytes": norm_bytes,
            "durationSec": dur,
            "speedKBps": _compute_speed_kbps(norm_bytes, dur),
            "attempts": eff_attempts,
        }
        if error:
            entry["error"] = error
        if extra_fields:
            for k, v in extra_fields.items():
                if k not in entry:
                    entry[k] = v

        secrets = (
            collect_runtime_secrets()
            + collect_proxy_secrets()
            + tuple(s for s in extra_secrets if s)
        )
        cleaned: dict[str, Any] = sanitize_value(entry, secrets)
        eff_ttl = resolve_network_log_ttl_days() if ttl_days is None else ttl_days
        log_path = target_root / NETWORK_LOG_REL
        with _LOG_WRITE_LOCK:
            _migrate_legacy_unlocked(target_root, now_utc=ref_utc, ttl_days=eff_ttl)
            records = _read_jsonl_dicts(log_path)
            records.append(cleaned)
            pruned = prune_records_by_ttl(records, now_utc=ref_utc, ttl_days=eff_ttl)
            _write_jsonl_dicts(log_path, pruned)
        return cleaned
    except Exception:
        return None


def _load_legacy_records_readonly(
    root: Path,
    *,
    now_utc: datetime,
    ttl_days: float,
) -> list[dict[str, Any]]:
    """无写权限时的只读合并回退：读取新旧日志、转换去重并按 TTL 过滤，不落盘。"""
    existing = _read_jsonl_dicts(root / NETWORK_LOG_REL)
    legacy_rows = _read_jsonl_dicts(root / LEGACY_ESPN_LOG_REL)
    seen: set[tuple[Any, ...]] = {_record_dedup_key(r) for r in existing}
    merged = list(existing)
    for row in legacy_rows:
        item = convert_legacy_espn_network_entry(row)
        if item is None:
            continue
        key = _record_dedup_key(item)
        if key in seen:
            continue
        seen.add(key)
        merged.append(item)
    merged.sort(key=lambda r: str(r.get("atUtc") or ""))
    return prune_records_by_ttl(merged, now_utc=now_utc, ttl_days=ttl_days)


def load_network_events(
    root: Path,
    *,
    hours: float | None = None,
    host: str | None = None,
    module: str | None = None,
    failed_only: bool = False,
    now_utc: datetime | None = None,
) -> list[dict[str, Any]]:
    """读取过滤后的网络路由日志（自动迁移旧日志；无写权限时只读回退解析）。"""
    ref_utc = now_utc or datetime.now(UTC)
    if ref_utc.tzinfo is None:
        ref_utc = ref_utc.replace(tzinfo=UTC)
    else:
        ref_utc = ref_utc.astimezone(UTC)
    records: list[dict[str, Any]]
    if (root / LEGACY_ESPN_LOG_REL).is_file():
        try:
            migrate_legacy_espn_network_log(root, now_utc=ref_utc)
            records = _read_jsonl_dicts(root / NETWORK_LOG_REL)
        except OSError:
            records = _load_legacy_records_readonly(
                root, now_utc=ref_utc, ttl_days=resolve_network_log_ttl_days()
            )
    else:
        records = _read_jsonl_dicts(root / NETWORK_LOG_REL)
    cutoff = ref_utc - timedelta(hours=hours) if hours is not None and hours > 0 else None
    host_filter = host.strip().lower() if host else ""
    mod_filter = module.strip().lower() if module else ""

    out: list[dict[str, Any]] = []
    for rec in records:
        dt = _parse_iso_utc(rec.get("atUtc")) or _parse_iso_utc(rec.get("atBjt"))
        if cutoff is not None and (dt is None or dt < cutoff):
            continue
        if host_filter and host_filter not in str(rec.get("host") or "").lower():
            continue
        if mod_filter and not str(rec.get("module") or "").lower().startswith(mod_filter):
            continue
        if failed_only and str(rec.get("outcome") or "") in OK_OUTCOMES:
            continue
        out.append(rec)
    out.reverse()
    return out


def _percentile(sorted_vals: Sequence[float], pct: float) -> float | None:
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return round(sorted_vals[0], 2)
    idx = (len(sorted_vals) - 1) * pct
    lo = int(idx)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = idx - lo
    return round(sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * frac, 2)


def summarize_network_events(
    events: Sequence[dict[str, Any]],
    *,
    tz: Any = None,
    tz_label: str | None = None,
) -> dict[str, Any]:
    """纯函数：按 host×route 与展示时区小时（同时保留 byHourBjt 兼容字段）聚合网络路由统计。"""
    from src.common.time_fmt import parse_iso_timestamp, resolve_display_tz

    resolved_tz, resolved_label, _ = resolve_display_tz()
    target_tz = tz if tz is not None else resolved_tz
    label = tz_label or resolved_label

    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    hourly_bjt: dict[int, dict[str, int]] = {}
    hourly_local: dict[int, dict[str, int]] = {}
    for ev in events:
        h = str(ev.get("host") or "unknown")
        r = str(ev.get("finalRoute") or "unknown")
        groups[(h, r)].append(ev)
        hr_raw = ev.get("hourBjt")
        if isinstance(hr_raw, int) and 0 <= hr_raw <= 23:
            bucket = hourly_bjt.setdefault(
                hr_raw,
                {
                    "hourBjt": hr_raw,
                    "total": 0,
                    "directFailed": 0,
                    "failed": 0,
                    "switchedToTunnel": 0,
                },
            )
            bucket["total"] += 1
            if ev.get("directFailed"):
                bucket["directFailed"] += 1
            if str(ev.get("outcome") or "") not in OK_OUTCOMES:
                bucket["failed"] += 1
            if ev.get("switchedToTunnel"):
                bucket["switchedToTunnel"] += 1

        ev_dt = parse_iso_timestamp(ev.get("atUtc") or ev.get("atBjt"))
        hr_local = ev_dt.astimezone(target_tz).hour if ev_dt is not None else hr_raw
        if isinstance(hr_local, int) and 0 <= hr_local <= 23:
            l_bucket = hourly_local.setdefault(
                hr_local,
                {
                    "hour": hr_local,
                    "total": 0,
                    "directFailed": 0,
                    "failed": 0,
                    "switchedToTunnel": 0,
                },
            )
            l_bucket["total"] += 1
            if ev.get("directFailed"):
                l_bucket["directFailed"] += 1
            if str(ev.get("outcome") or "") not in OK_OUTCOMES:
                l_bucket["failed"] += 1
            if ev.get("switchedToTunnel"):
                l_bucket["switchedToTunnel"] += 1

    routes_summary: list[dict[str, Any]] = []
    for host, route in sorted(groups):
        items = groups[(host, route)]
        total = len(items)
        ok_cnt = sum(1 for x in items if str(x.get("outcome") or "") in ("ok", "FETCHED"))
        nm_cnt = sum(1 for x in items if str(x.get("outcome") or "") == "not_modified")
        fail_cnt = total - ok_cnt - nm_cnt
        sw_cnt = sum(1 for x in items if x.get("switchedToTunnel"))
        durs = sorted(
            float(x["durationSec"])
            for x in items
            if isinstance(x.get("durationSec"), (int, float))
            and not isinstance(x.get("durationSec"), bool)
        )
        total_bytes = 0
        speed_bytes = 0
        speed_dur = 0.0
        for x in items:
            b = x.get("bytes")
            d = x.get("durationSec")
            if isinstance(b, int) and not isinstance(b, bool) and b > 0:
                total_bytes += b
                if (
                    str(x.get("outcome") or "") in ("ok", "FETCHED")
                    and isinstance(d, (int, float))
                    and not isinstance(d, bool)
                    and d > 0
                ):
                    speed_bytes += b
                    speed_dur += float(d)
        routes_summary.append(
            {
                "host": host,
                "route": route,
                "count": total,
                "ok": ok_cnt,
                "notModified": nm_cnt,
                "failed": fail_cnt,
                "switchedToTunnel": sw_cnt,
                "successRatePct": round(((ok_cnt + nm_cnt) * 100.0) / total, 1) if total else 0.0,
                "p50Sec": _percentile(durs, 0.50),
                "p95Sec": _percentile(durs, 0.95),
                "totalBytes": total_bytes,
                "avgKBps": round((speed_bytes / 1024.0) / speed_dur, 2) if speed_dur > 0 else None,
            }
        )

    return {
        "totalEvents": len(events),
        "displayTz": label,
        "byRoute": routes_summary,
        "byHour": [hourly_local[h] for h in sorted(hourly_local)],
        "byHourBjt": [hourly_bjt[h] for h in sorted(hourly_bjt)],
    }


def _fmt_bytes_short(num: int | None) -> str:
    if num is None or num < 0:
        return "-"
    if num < 1024:
        return f"{num}B"
    if num < 1024 * 1024:
        return f"{num / 1024:.1f}KB"
    return f"{num / (1024 * 1024):.2f}MB"


def format_network_summary_table(summary: dict[str, Any]) -> str:
    """将 host × route 聚合结果格式化为易读终端表格。"""
    rows_data = summary.get("byRoute") or []
    if not rows_data:
        return "暂无网络路由日志记录。"
    header = (
        f"{'Host':<34} {'路由':<16} {'次':>4} {'成功%':>6} {'失败':>4} "
        f"{'切隧道':>6} {'P50':>7} {'P95':>7} {'流量':>9} {'均速KB/s':>9}"
    )
    lines = [header, "-" * len(header)]
    for r in rows_data:
        p50 = f"{r['p50Sec']:.2f}s" if r.get("p50Sec") is not None else "-"
        p95 = f"{r['p95Sec']:.2f}s" if r.get("p95Sec") is not None else "-"
        spd = f"{r['avgKBps']:.1f}" if r.get("avgKBps") is not None else "-"
        lines.append(
            f"{str(r['host'])[:34]:<34} {str(r['route'])[:16]:<16} "
            f"{r['count']:>4} {r['successRatePct']:>5.1f}% {r['failed']:>4} "
            f"{r['switchedToTunnel']:>6} {p50:>7} {p95:>7} "
            f"{_fmt_bytes_short(r.get('totalBytes')):>9} {spd:>9}"
        )
    return "\n".join(lines)


def format_network_hourly_table(
    summary: dict[str, Any],
    *,
    tz_label: str | None = None,
) -> str:
    """将按展示时区小时分布的统计格式化为终端表格。"""
    hourly = summary.get("byHour") or summary.get("byHourBjt") or []
    if not hourly:
        return "暂无分时段记录。"
    label = tz_label or str(summary.get("displayTz") or "BJT")
    header = f"{f'时段({label})':<12} {'总次数':>6} {'失败':>6} {'直连失败':>8} {'切隧道':>6}"
    lines = [header, "-" * len(header)]
    for h in hourly:
        hr = h.get("hour", h.get("hourBjt", 0))
        lines.append(
            f"{int(hr):02d}:00        {h['total']:>6} {h['failed']:>6} "
            f"{h['directFailed']:>8} {h['switchedToTunnel']:>6}"
        )
    return "\n".join(lines)


def format_network_raw_table(
    events: Sequence[dict[str, Any]],
    *,
    tz: Any = None,
    tz_label: str | None = None,
) -> str:
    """将明细网络事件格式化为终端表格（默认按当前 shell TZ/系统时区转换）。"""
    if not events:
        return "暂无网络路由日志记录。"
    from src.common.time_fmt import format_local_timestamp, resolve_display_tz

    resolved_tz, resolved_label, _ = resolve_display_tz()
    target_tz = tz if tz is not None else resolved_tz
    label = tz_label or resolved_label
    header = (
        f"{f'时间({label})':<22} {'模块':<21} {'Host':<30} {'路由':<14} "
        f"{'结果':<13} {'耗时':>7} {'流量':>9} {'KB/s':>7} {'切换'}"
    )
    lines = [header, "-" * len(header)]
    for ev in events:
        ts = format_local_timestamp(
            ev.get("atUtc") or ev.get("atBjt"),
            tz=target_tz,
            include_seconds=True,
        )
        dur = (
            f"{ev['durationSec']:.2f}s" if isinstance(ev.get("durationSec"), (int, float)) else "-"
        )
        spd = f"{ev['speedKBps']:.1f}" if isinstance(ev.get("speedKBps"), (int, float)) else "-"
        sw = "Y" if ev.get("switchedToTunnel") else "-"
        lines.append(
            f"{ts:<22} {str(ev.get('module') or '-')[:21]:<21} "
            f"{str(ev.get('host') or '-')[:30]:<30} {str(ev.get('finalRoute') or '-')[:14]:<14} "
            f"{str(ev.get('outcome') or '-')[:13]:<13} {dur:>7} "
            f"{_fmt_bytes_short(ev.get('bytes')):>9} {spd:>7} {sw}"
        )
    return "\n".join(lines)
