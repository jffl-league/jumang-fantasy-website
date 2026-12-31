"""NFLverse GitHub Releases parquet 下载、SHA256 缓存与缓存回退。"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from collections.abc import Callable, Collection, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path
from typing import Any

from src.common.http_tunnel import (
    DownloadStallError,
    build_route_plan,
    execute_http_with_tunnel,
    resolve_stall_config,
    resolve_tunnel_proxy,
    resolve_tunnel_range_workers,
)
from src.common.io import atomic_write, sha256_file
from src.common.job_status import format_eta, update_active_job
from src.common.network import (
    classify_network_exception,
    detect_effective_route,
    network_log_context,
    record_network_event,
)
from src.common.protocol import redact, say

GITHUB_API = "https://api.github.com/repos/nflverse/nflverse-data"
GITHUB_RELEASE_BASE = "https://github.com/nflverse/nflverse-data/releases/download"
RELEASE_TAG: dict[str, str] = {
    "pbp": "pbp",
    "games": "schedules",
    "players": "players",
    "player_stats": "stats_player",
    "ftn_charting": "ftn_charting",
    "snap_counts": "snap_counts",
}
ASSET_NAME: dict[str, str] = {
    "pbp": "play_by_play_{season}.parquet",
    "games": "games.parquet",
    "players": "players.parquet",
    "player_stats": "stats_player_week_{season}.parquet",
    "ftn_charting": "ftn_charting_{season}.parquet",
    "snap_counts": "snap_counts_{season}.parquet",
}
CORE_TABLES: tuple[str, ...] = ("pbp", "games", "players")
ATLAS_TABLES: tuple[str, ...] = (
    "pbp",
    "games",
    "players",
    "player_stats",
    "ftn_charting",
    "snap_counts",
)
OPTIONAL_TABLES: frozenset[str] = frozenset({"ftn_charting", "snap_counts"})
CACHE_DIR = "_pbp_cache"
META_CACHE_FILE = ".nflverse-meta.json"
OPTIONAL_MISSING_COOLDOWN_SECONDS = 12 * 3600
RATE_LIMIT_CODES = (403, 429)
DEFAULT_DOWNLOAD_RETRIES = 3
RETRY_BACKOFF_SECONDS: tuple[float, ...] = (2.0, 5.0)
PROGRESS_INTERVAL_SECONDS = 3.0
RANGE_MIN_BYTES = 2 * 1024 * 1024
RANGE_CHUNK_BYTES = 2 * 1024 * 1024
RANGE_WORKERS = 4
RANGE_CHUNK_RETRIES = 3
RANGE_CHUNK_BACKOFFS: tuple[float, ...] = (1.0, 3.0)


def nflverse_mirror() -> str:
    """读取可选公开 nflverse 下载镜像前缀（环境变量 JFFL_NFLVERSE_MIRROR）。"""
    return (os.environ.get("JFFL_NFLVERSE_MIRROR") or "").strip()


def range_workers() -> int:
    """读取大文件 Range 分片并发数（环境变量 JFFL_NFLVERSE_RANGE_WORKERS，默认 4，范围 1..8）。"""
    raw = (os.environ.get("JFFL_NFLVERSE_RANGE_WORKERS") or "").strip()
    if not raw:
        return RANGE_WORKERS
    try:
        parsed = int(raw)
    except ValueError:
        return RANGE_WORKERS
    return max(1, min(8, parsed))


def build_mirror_download_url(raw_url: str, mirror: str) -> str | None:
    """基于镜像前缀或 {url} 模板生成加速下载 URL；未配置时返回 None。"""
    cleaned = mirror.strip()
    if not cleaned:
        return None
    if "{url}" in cleaned:
        return cleaned.replace("{url}", raw_url)
    return f"{cleaned.rstrip('/')}/{raw_url}"


def _supports_range_download(
    headers: Any,
    total_size: int | None,
    *,
    workers: int | None = None,
) -> bool:
    eff_workers = range_workers() if workers is None else workers
    if eff_workers <= 1 or total_size is None or total_size < RANGE_MIN_BYTES:
        return False
    accept_ranges = str(
        (headers or {}).get("Accept-Ranges") or (headers or {}).get("accept-ranges") or ""
    ).lower()
    return "bytes" in accept_ranges


class _RangeUnsupportedError(OSError):
    """服务端忽略 Range 请求头（如返回 200），需回退单流下载。"""


def _is_real_requests_session(session: Any) -> bool:
    if session is None:
        return False
    try:
        import requests as _requests

        return isinstance(session, _requests.Session)
    except ImportError:
        return False


def _download_range_chunked(
    url: str,
    tmp: Path,
    total_size: int,
    *,
    headers: dict[str, str] | None = None,
    session: Any = None,
    label: str = "",
    route_label: str = "",
    workers: int | None = None,
    chunk_bytes: int = RANGE_CHUNK_BYTES,
    chunk_retries: int = RANGE_CHUNK_RETRIES,
    backoffs: Sequence[float] = RANGE_CHUNK_BACKOFFS,
    sleep_fn: Callable[[float], None] = time.sleep,
    progress_interval: float = PROGRESS_INTERVAL_SECONDS,
    stall_timeout_sec: float = 0.0,
    min_speed_kbps: float = 0.0,
) -> int:
    """对支持 Accept-Ranges 的大文件执行并发分片下载，单分片失败独立重试并实时输出字节进度。"""
    eff_workers = max(1, range_workers() if workers is None else int(workers))
    eff_chunk = max(1, int(chunk_bytes))
    ranges: list[tuple[int, int]] = [
        (start, min(start + eff_chunk - 1, total_size - 1))
        for start in range(0, total_size, eff_chunk)
    ]
    use_per_thread_session = session is None or _is_real_requests_session(session)
    base_headers = dict(headers or {"User-Agent": "jffl-fantasy-web/1.0"})
    tag = label or tmp.stem
    route_tag = f" [{route_label}]" if route_label else ""

    tmp.parent.mkdir(parents=True, exist_ok=True)
    with tmp.open("wb") as init_f:
        init_f.truncate(total_size)

    file_lock = threading.Lock()
    started = time.monotonic()
    state: dict[str, float | int] = {
        "written": 0,
        "received": 0,
        "active": 0,
        "last_report": started,
        "last_bytes": 0,
        "stall_ref_time": started,
        "stall_ref_bytes": 0,
    }

    def _check_stall_unlocked(now: float) -> None:
        if stall_timeout_sec <= 0 or min_speed_kbps <= 0:
            return
        win_elapsed = now - float(state["stall_ref_time"])
        if win_elapsed < stall_timeout_sec:
            return
        rec = int(state["received"])
        win_bytes = max(0, rec - int(state["stall_ref_bytes"]))
        win_kbps = (win_bytes / 1024.0) / max(0.001, win_elapsed)
        if win_kbps < min_speed_kbps:
            raise DownloadStallError(
                f"分片下载持续低速 ({win_kbps:.1f} < {min_speed_kbps:.1f} KB/s，"
                f"窗口 {win_elapsed:.0f}s): {tag}"
            )
        state["stall_ref_time"] = now
        state["stall_ref_bytes"] = rec

    def _maybe_report_unlocked(now: float) -> None:
        if now - float(state["last_report"]) < progress_interval:
            return
        elapsed = max(0.001, now - started)
        dt = max(0.001, now - float(state["last_report"]))
        rec = int(state["received"])
        delta = max(0, rec - int(state["last_bytes"]))
        inst_kbps = (delta / 1024.0) / dt
        avg_kbps = (rec / 1024.0) / elapsed
        pct = min(100.0, rec * 100.0 / total_size) if total_size > 0 else 0.0
        eff_rate_bps = (inst_kbps if inst_kbps > 0 else avg_kbps) * 1024.0
        eta_sec = (
            max(0.0, (total_size - rec) / eff_rate_bps)
            if eff_rate_bps > 0 and total_size > rec
            else None
        )
        msg = (
            f"[PBP] 分片下载 {tag}{route_tag}: {rec / (1024 * 1024):.2f}/"
            f"{total_size / (1024 * 1024):.2f} MB ({pct:.0f}%) | "
            f"inst {inst_kbps:.0f} KB/s avg {avg_kbps:.0f} KB/s | "
            f"ETA {format_eta(eta_sec)} | active {int(state['active'])}/{eff_workers}"
        )
        _progress(msg)
        update_active_job(
            stage="pbp.download",
            substep=tag,
            route=route_label,
            bytes_done=rec,
            bytes_total=total_size,
            speed_kbps=avg_kbps,
            inst_speed_kbps=inst_kbps,
            eta_sec=eta_sec,
            message=msg,
        )
        state["last_report"] = now
        state["last_bytes"] = rec

    def _fetch_one(start: int, end: int) -> int:
        expected_len = end - start + 1
        req_headers = dict(base_headers)
        req_headers["Range"] = f"bytes={start}-{end}"
        attempts = max(1, int(chunk_retries))

        owns = use_per_thread_session
        worker_session = session
        if owns:
            import requests as _requests

            worker_session = _requests.Session()
        assert worker_session is not None
        try:
            for attempt in range(1, attempts + 1):
                resp = None
                got = 0
                entered = False
                try:
                    with file_lock:
                        state["active"] = int(state["active"]) + 1
                    entered = True
                    resp = worker_session.get(
                        url,
                        headers=req_headers,
                        timeout=(15, 60),
                        stream=True,
                        allow_redirects=True,
                    )
                    code = int(resp.status_code)
                    if code == 200:
                        raise _RangeUnsupportedError(f"Range 被忽略 (HTTP 200): {tag}")
                    if code == 404:
                        raise AssetNotFoundError(f"asset 未找到 (HTTP 404): {tag}")
                    if code != 206:
                        resp.raise_for_status()
                        raise _RangeUnsupportedError(f"非预期的分片状态码 HTTP {code}: {tag}")

                    chunks: list[bytes] = []
                    for part in resp.iter_content(65536):
                        if part:
                            chunks.append(part)
                            plen = len(part)
                            got += plen
                            with file_lock:
                                state["received"] = min(total_size, int(state["received"]) + plen)
                                now_m = time.monotonic()
                                _maybe_report_unlocked(now_m)
                                _check_stall_unlocked(now_m)
                    if got != expected_len:
                        raise OSError(f"分片长度不符 ({start}-{end}): {got} vs {expected_len}")
                    data = b"".join(chunks)
                    with file_lock:
                        with tmp.open("r+b") as out_f:
                            out_f.seek(start)
                            out_f.write(data)
                        state["written"] = int(state["written"]) + got
                        state["received"] = max(int(state["received"]), int(state["written"]))
                        _maybe_report_unlocked(time.monotonic())
                    return got
                except (_RangeUnsupportedError, AssetNotFoundError, DownloadStallError):
                    if got > 0:
                        with file_lock:
                            state["received"] = max(
                                int(state["written"]), int(state["received"]) - got
                            )
                    raise
                except Exception as exc:
                    if got > 0:
                        with file_lock:
                            state["received"] = max(
                                int(state["written"]), int(state["received"]) - got
                            )
                    if attempt >= attempts:
                        raise
                    wait_sec = backoffs[min(attempt - 1, len(backoffs) - 1)] if backoffs else 0.0
                    _progress(
                        f"[PBP] 分片 {tag}{route_tag} [{start}-{end}] 第 {attempt}/{attempts} 次失败 "
                        f"({type(exc).__name__})，{wait_sec:.0f}s 后重试..."
                    )
                    if wait_sec > 0:
                        sleep_fn(wait_sec)
                finally:
                    if entered:
                        with file_lock:
                            state["active"] = max(0, int(state["active"]) - 1)
                    if resp is not None:
                        close_fn = getattr(resp, "close", None)
                        if callable(close_fn):
                            close_fn()
            raise AssertionError("unreachable")
        finally:
            if owns:
                close_fn = getattr(worker_session, "close", None)
                if callable(close_fn):
                    close_fn()

    try:
        with ThreadPoolExecutor(max_workers=min(eff_workers, len(ranges))) as pool:
            total_written = sum(pool.map(lambda se: _fetch_one(se[0], se[1]), ranges))
        if total_written != total_size:
            raise OSError(f"分片总长度不符 ({tag}): {total_written} vs {total_size}")
        return total_written
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _close_quietly(obj: Any) -> None:
    close_fn = getattr(obj, "close", None)
    if callable(close_fn):
        try:
            close_fn()
        except Exception:
            pass


def _download_url_to_tmp(
    session: Any,
    url: str,
    tmp: Path,
    *,
    headers: dict[str, str],
    label: str,
    route_label: str = "",
    expected_size: int | None = None,
    allow_range: bool = True,
    range_headers: dict[str, str] | None = None,
    allow_range_on_same_host_only: bool = False,
    range_host_exclude: str | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    workers_override: int | None = None,
    stall_timeout_sec: float = 0.0,
    min_speed_kbps: float = 0.0,
) -> tuple[bool, Any]:
    """拉取 URL 到 tmp；若返回 304 则返回 (True, resp_headers)，大文件支持 Range 并发升级。"""
    resp = session.get(
        url,
        timeout=(15, 90),
        stream=True,
        headers=headers,
        allow_redirects=True,
    )
    try:
        code = int(resp.status_code)
        if code == 304:
            return True, resp.headers or {}
        if code == 404:
            raise AssetNotFoundError(f"asset 未找到 (HTTP 404): {label}")
        if code in RATE_LIMIT_CODES:
            return False, resp
        resp.raise_for_status()
        resp_headers = resp.headers or {}
        cl = resp_headers.get("Content-Length")
        resolved_size = int(cl) if cl and str(cl).isdigit() else expected_size
        final_url = str(getattr(resp, "url", "") or url)
        host_ok = True
        if range_host_exclude and range_host_exclude in final_url:
            host_ok = False
        if allow_range_on_same_host_only and not final_url.startswith(("http://", "https://")):
            host_ok = False

        if (
            allow_range
            and host_ok
            and _supports_range_download(resp_headers, resolved_size, workers=workers_override)
        ):
            assert resolved_size is not None
            _close_quietly(resp)
            resp = None
            eff_range_headers = (
                dict(range_headers)
                if range_headers is not None
                else {"User-Agent": headers.get("User-Agent", "jffl-fantasy-web/1.0")}
            )
            try:
                _download_range_chunked(
                    final_url,
                    tmp,
                    resolved_size,
                    headers=eff_range_headers,
                    session=session,
                    label=label,
                    route_label=route_label,
                    workers=workers_override,
                    sleep_fn=sleep_fn,
                    stall_timeout_sec=stall_timeout_sec,
                    min_speed_kbps=min_speed_kbps,
                )
                return False, resp_headers
            except DownloadStallError:
                raise
            except _RangeUnsupportedError:
                _progress(f"[PBP] {label} 服务端不支持 Range 分片，回退单流下载")
                fallback_resp = session.get(
                    final_url,
                    timeout=(15, 90),
                    stream=True,
                    headers=eff_range_headers,
                    allow_redirects=True,
                )
                try:
                    fallback_resp.raise_for_status()
                    _stream_to_file(
                        fallback_resp,
                        tmp,
                        resolved_size,
                        label=label,
                        route_label=route_label,
                        stall_timeout_sec=stall_timeout_sec,
                        min_speed_kbps=min_speed_kbps,
                    )
                    return False, fallback_resp.headers or resp_headers
                finally:
                    _close_quietly(fallback_resp)
            except Exception:
                _progress(f"[PBP] {label} Range 分片下载异常，回退单流下载")
                fallback_resp = session.get(
                    final_url,
                    timeout=(15, 90),
                    stream=True,
                    headers=eff_range_headers,
                    allow_redirects=True,
                )
                try:
                    fallback_resp.raise_for_status()
                    _stream_to_file(
                        fallback_resp,
                        tmp,
                        resolved_size,
                        label=label,
                        route_label=route_label,
                        stall_timeout_sec=stall_timeout_sec,
                        min_speed_kbps=min_speed_kbps,
                    )
                    return False, fallback_resp.headers or resp_headers
                finally:
                    _close_quietly(fallback_resp)

        _stream_to_file(
            resp,
            tmp,
            resolved_size,
            label=label,
            route_label=route_label,
            stall_timeout_sec=stall_timeout_sec,
            min_speed_kbps=min_speed_kbps,
        )
        return False, resp_headers
    finally:
        if resp is not None:
            _close_quietly(resp)


def resolve_pbp_cache_dir(root: Path) -> Path:
    """解析 nflverse Parquet 缓存目录（支持 JFFL_PBP_CACHE_DIR 跨工作树共享）。"""
    override = (os.environ.get("JFFL_PBP_CACHE_DIR") or "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return (root / CACHE_DIR).resolve()


def _progress(msg: str) -> None:
    """向 stderr 实时打印进度日志（绝不污染 stdout JSON 协议）。"""
    sys.stderr.write(msg + "\n")
    sys.stderr.flush()


def _format_bytes(num_bytes: int) -> str:
    if num_bytes >= 1024 * 1024:
        return f"{num_bytes / (1024 * 1024):.2f} MB"
    if num_bytes >= 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes} B"


def _rel_display_path(root: Path, target: Path) -> str:
    try:
        return target.relative_to(root).as_posix()
    except ValueError:
        return str(target)


def _run_with_retry(
    fn: Callable[[], bool],
    *,
    label: str,
    retries: int = DEFAULT_DOWNLOAD_RETRIES,
    backoffs: Sequence[float] = RETRY_BACKOFF_SECONDS,
    sleep_fn: Callable[[float], None] = time.sleep,
    secrets: Sequence[str] = (),
) -> bool:
    """对瞬时网络/SSL 错误执行短退避重试；404 (AssetNotFoundError) 立即抛出。"""
    attempts = max(1, int(retries))
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except AssetNotFoundError:
            raise
        except Exception as exc:
            if attempt >= attempts:
                raise
            wait_sec = backoffs[min(attempt - 1, len(backoffs) - 1)] if backoffs else 0.0
            safe_err = redact(f"{type(exc).__name__}: {exc}", *secrets)
            _progress(
                f"[PBP] {label} 第 {attempt}/{attempts} 次拉取失败 "
                f"({safe_err})，{wait_sec:.0f}s 后重试..."
            )
            if wait_sec > 0:
                sleep_fn(wait_sec)
    raise AssertionError("unreachable")


class AssetNotFoundError(OSError):
    """目标赛季或数据表在上游 nflverse Releases 中尚未发布（HTTP 404 / asset 缺失）。"""


def check_deps() -> bool:
    for m in ("pandas", "pyarrow", "duckdb"):
        try:
            __import__(m)
        except ImportError:
            return False
    return True


def _github_token() -> str:
    """读取可选 GitHub 认证令牌（环境变量 GITHUB_TOKEN / GH_TOKEN）。"""
    return (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()


def _api_headers(accept: str, token: str = "") -> dict[str, str]:
    headers = {
        "User-Agent": "jffl-fantasy-web/1.0",
        "Accept": accept,
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _stream_to_file(
    resp,
    tmp: Path,
    expected_size: int | None = None,
    *,
    label: str = "",
    route_label: str = "",
    progress_interval: float = PROGRESS_INTERVAL_SECONDS,
    stall_timeout_sec: float = 0.0,
    min_speed_kbps: float = 0.0,
) -> int:
    n = 0
    started = time.monotonic()
    last_report = started
    last_bytes = 0
    stall_ref_time = started
    stall_ref_bytes = 0
    tag = label or tmp.stem
    route_tag = f" [{route_label}]" if route_label else ""
    with tmp.open("wb") as f:
        for chunk in resp.iter_content(65536):
            if chunk:
                f.write(chunk)
                n += len(chunk)
                now = time.monotonic()
                if stall_timeout_sec > 0 and min_speed_kbps > 0:
                    win_elapsed = now - stall_ref_time
                    if win_elapsed >= stall_timeout_sec:
                        win_kbps = ((n - stall_ref_bytes) / 1024.0) / max(0.001, win_elapsed)
                        if win_kbps < min_speed_kbps:
                            raise DownloadStallError(
                                f"下载持续低速 ({win_kbps:.1f} < {min_speed_kbps:.1f} KB/s，"
                                f"窗口 {win_elapsed:.0f}s): {tag}"
                            )
                        stall_ref_time = now
                        stall_ref_bytes = n
                if now - last_report >= progress_interval:
                    elapsed = max(0.001, now - started)
                    dt = max(0.001, now - last_report)
                    inst_kbps = ((n - last_bytes) / 1024.0) / dt
                    avg_kbps = (n / 1024.0) / elapsed
                    eff_rate_bps = (inst_kbps if inst_kbps > 0 else avg_kbps) * 1024.0
                    eta_sec = (
                        max(0.0, (expected_size - n) / eff_rate_bps)
                        if expected_size and expected_size > n and eff_rate_bps > 0
                        else None
                    )
                    if expected_size and expected_size > 0:
                        pct = min(100.0, n * 100.0 / expected_size)
                        msg = (
                            f"[PBP] 下载 {tag}{route_tag}: {n / (1024 * 1024):.2f}/"
                            f"{expected_size / (1024 * 1024):.2f} MB ({pct:.0f}%) | "
                            f"inst {inst_kbps:.0f} KB/s avg {avg_kbps:.0f} KB/s | ETA {format_eta(eta_sec)}"
                        )
                    else:
                        msg = (
                            f"[PBP] 下载 {tag}{route_tag}: {n / (1024 * 1024):.2f} MB | "
                            f"inst {inst_kbps:.0f} KB/s avg {avg_kbps:.0f} KB/s"
                        )
                    _progress(msg)
                    update_active_job(
                        stage="pbp.download",
                        substep=tag,
                        route=route_label,
                        bytes_done=n,
                        bytes_total=expected_size,
                        speed_kbps=avg_kbps,
                        inst_speed_kbps=inst_kbps,
                        eta_sec=eta_sec,
                        message=msg,
                    )
                    last_report = now
                    last_bytes = n
    if expected_size is not None and n != expected_size:
        tmp.unlink(missing_ok=True)
        raise OSError("下载长度不符: %d vs %d" % (n, expected_size))
    return n


def _http_fingerprint(headers: Any) -> str | None:
    etag = str(headers.get("ETag") or headers.get("etag") or "").strip()
    if etag:
        return etag
    last_mod = str(headers.get("Last-Modified") or headers.get("last-modified") or "").strip()
    content_len = str(headers.get("Content-Length") or headers.get("content-length") or "").strip()
    if last_mod or content_len:
        return f"{last_mod}|{content_len}"
    return None


def _extract_etag(headers: Any) -> str | None:
    etag = str(headers.get("ETag") or headers.get("etag") or "").strip()
    return etag or None


def _load_meta_cache(cache_dir: Path) -> dict[str, dict[str, Any]]:
    """安全读取 _pbp_cache/.nflverse-meta.json（缺失或损坏时返回空字典）。"""
    path = cache_dir / META_CACHE_FILE
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    files = raw.get("files")
    if not isinstance(files, dict):
        return {}
    return {str(k): dict(v) for k, v in files.items() if isinstance(v, dict)}


def _save_meta_cache(cache_dir: Path, entries: dict[str, dict[str, Any]]) -> None:
    """原子写出 _pbp_cache/.nflverse-meta.json（只读目录等 IO 异常静默忽略）。"""
    path = cache_dir / META_CACHE_FILE
    payload = {"schemaVersion": 1, "files": entries}
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        atomic_write(
            path,
            json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
            validate_json=True,
        )
    except OSError:
        pass


def _cached_sha256(dest: Path, entry: dict[str, Any] | None) -> str:
    """命中 (size, mtimeNs) 时复用已缓存 sha256，避免对大 parquet 重复做全量哈希。"""
    if entry is not None:
        try:
            st = dest.stat()
        except OSError:
            return sha256_file(dest)
        cached = entry.get("sha256")
        if (
            isinstance(cached, str)
            and len(cached) == 64
            and entry.get("size") == st.st_size
            and entry.get("mtimeNs") == st.st_mtime_ns
        ):
            return cached
    return sha256_file(dest)


def local_cached_asset_sha256(cache_dir: Path, filename: str) -> str | None:
    """读取本地 _pbp_cache 中指定文件的 sha256（优先命中 .nflverse-meta.json 缓存，不存在返回 None）。"""
    dest = cache_dir / filename
    if not dest.is_file():
        return None
    meta_cache = _load_meta_cache(cache_dir)
    try:
        return _cached_sha256(dest, meta_cache.get(filename))
    except OSError:
        return None


def _update_file_meta(
    entry: dict[str, Any],
    dest: Path,
    digest: str,
    *,
    http_fp: str | None = None,
    etag: str | None = None,
    api_fp: str | None = None,
) -> None:
    """更新缓存条目元数据并清除历史缺失冷却标记。"""
    st = dest.stat()
    entry["size"] = st.st_size
    entry["mtimeNs"] = st.st_mtime_ns
    entry["sha256"] = digest
    entry.pop("missingAt", None)
    entry.pop("missingStatus", None)
    if http_fp:
        entry["httpFingerprint"] = http_fp
    if etag:
        entry["etag"] = etag
    if api_fp:
        entry["apiFingerprint"] = api_fp


def _session_for_route(
    base_session: Any,
    *,
    proxy: str | None,
    disable_env_proxy: bool,
) -> tuple[Any, bool]:
    """按路由配置临时 requests.Session（仅在真实 Session 或 None 且需覆盖代理时创建）。"""
    if not proxy and not disable_env_proxy:
        return base_session, False
    if base_session is not None and not _is_real_requests_session(base_session):
        return base_session, False
    import requests as _requests

    sess = _requests.Session()
    if proxy:
        sess.trust_env = False
        sess.proxies.update({"http": proxy, "https": proxy})
    elif disable_env_proxy:
        sess.trust_env = False
    return sess, True


def _download_with_route_plan(
    base_session: Any,
    url: str,
    tmp: Path,
    *,
    headers: dict[str, str],
    label: str,
    expected_size: int | None = None,
    allow_range: bool = True,
    range_headers: dict[str, str] | None = None,
    range_host_exclude: str | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    extra_secrets: tuple[str, ...] = (),
) -> tuple[bool, Any]:
    """按统一路由计划拉取大文件：直连 4 并发 + 卡流检测，失败/卡流切隧道限并发重试。"""
    plan = build_route_plan(url)
    has_tunnel = any(step["route"] == "tunnel" for step in plan)
    stall_sec, min_kbps = resolve_stall_config() if has_tunnel else (0.0, 0.0)
    tunnel_workers = resolve_tunnel_range_workers()
    proxy_val = resolve_tunnel_proxy()
    secrets = tuple(s for s in extra_secrets if s) + ((proxy_val,) if proxy_val else ())

    attempts: list[dict[str, Any]] = []
    direct_failed = False
    switched_to_tunnel = False
    total_dur = 0.0
    final_route = str(plan[0]["route"])
    configured_mode = str(plan[0]["configuredMode"])
    outcome = "ok"
    dl_status: int | None = None
    dl_bytes: int | None = None
    dl_error: str | None = None

    try:
        for idx, step in enumerate(plan):
            route = str(step["route"])
            proxy = step["proxy"]
            disable_env = bool(step["disableEnvProxy"])
            is_last = idx == len(plan) - 1
            workers_override = tunnel_workers if route == "tunnel" else None
            eff_stall = stall_sec if (not is_last and has_tunnel) else 0.0
            eff_min_kbps = min_kbps if (not is_last and has_tunnel) else 0.0
            final_route = route

            route_sess, owns_route_sess = _session_for_route(
                base_session, proxy=proxy, disable_env_proxy=disable_env
            )
            t0 = time.monotonic()
            try:
                not_mod, resp_headers = _download_url_to_tmp(
                    route_sess,
                    url,
                    tmp,
                    headers=headers,
                    label=label,
                    route_label=route,
                    expected_size=expected_size,
                    allow_range=allow_range,
                    range_headers=range_headers,
                    range_host_exclude=range_host_exclude,
                    sleep_fn=sleep_fn,
                    workers_override=workers_override,
                    stall_timeout_sec=eff_stall,
                    min_speed_kbps=eff_min_kbps,
                )
                dur = round(time.monotonic() - t0, 3)
                total_dur += dur
                if hasattr(resp_headers, "status_code") and int(resp_headers.status_code) >= 400:
                    code = int(resp_headers.status_code)
                    attempts.append(
                        {
                            "attempt": idx + 1,
                            "route": route,
                            "ok": False,
                            "durationSec": dur,
                            "httpStatus": code,
                            "error": f"HTTP {code}",
                        }
                    )
                    dl_status = code
                    dl_error = f"HTTP {code}"
                    if route == "direct":
                        direct_failed = True
                    if code in (500, 502, 503, 504) and not is_last:
                        _progress(f"[PBP] {label} [{route}] HTTP {code}，切换至下一路由重试...")
                        continue
                    outcome = "http_error"
                    return not_mod, resp_headers

                outcome = "not_modified" if not_mod else "ok"
                dl_status = 304 if not_mod else 200
                dl_bytes = 0 if not_mod else (tmp.stat().st_size if tmp.is_file() else None)
                if idx > 0 and route == "tunnel":
                    switched_to_tunnel = True
                attempts.append(
                    {
                        "attempt": idx + 1,
                        "route": route,
                        "ok": True,
                        "durationSec": dur,
                        "httpStatus": dl_status,
                        "bytes": dl_bytes,
                    }
                )
                dl_error = None
                return not_mod, resp_headers
            except AssetNotFoundError:
                dur = round(time.monotonic() - t0, 3)
                total_dur += dur
                outcome = "http_error"
                dl_status = 404
                dl_error = "HTTP 404"
                attempts.append(
                    {
                        "attempt": idx + 1,
                        "route": route,
                        "ok": False,
                        "durationSec": dur,
                        "httpStatus": 404,
                        "error": dl_error,
                    }
                )
                raise
            except Exception as exc:
                dur = round(time.monotonic() - t0, 3)
                total_dur += dur
                exc_outcome = classify_network_exception(exc)
                dl_error = f"{type(exc).__name__}: {exc}"
                attempts.append(
                    {
                        "attempt": idx + 1,
                        "route": route,
                        "ok": False,
                        "durationSec": dur,
                        "error": dl_error,
                    }
                )
                if route == "direct":
                    direct_failed = True
                tmp.unlink(missing_ok=True)
                if not is_last:
                    next_route = plan[idx + 1]["route"]
                    _progress(
                        f"[PBP] {label} [{route}] {exc_outcome} ({type(exc).__name__})，"
                        f"切换至 [{next_route}] 重试（tunnel 并发上限={tunnel_workers}）..."
                    )
                    continue
                outcome = exc_outcome
                raise
            finally:
                if owns_route_sess:
                    _close_quietly(route_sess)
        raise AssertionError("unreachable")
    finally:
        record_network_event(
            module="pbp.download",
            url=url,
            method="GET",
            purpose=label,
            configured_mode=configured_mode,
            final_route=final_route,
            outcome=outcome,
            duration_sec=total_dur,
            switched_to_tunnel=switched_to_tunnel,
            direct_failed=direct_failed,
            bytes_count=dl_bytes,
            http_status=dl_status,
            attempts=attempts,
            error=dl_error,
            extra_secrets=secrets,
        )


def _probe_via_direct_head(
    tag: str,
    name: str,
    *,
    prev_etag: str | None = None,
    timeout: float = 15.0,
    session: Any = None,
) -> dict[str, Any]:
    """向 GitHub Releases 直链发轻量 HEAD 探针（不消耗 REST API 配额），判定上游是否更新。"""
    url = f"{GITHUB_RELEASE_BASE}/{tag}/{name}"
    headers: dict[str, str] = {"User-Agent": "jffl-fantasy-web/1.0"}
    if prev_etag and not prev_etag.startswith("|") and "|" not in prev_etag:
        headers["If-None-Match"] = prev_etag

    def _do_head(
        proxy: str | None, disable_env: bool, eff_timeout: float
    ) -> tuple[int, bytes, Any]:
        route_sess, owns_sess = _session_for_route(
            session, proxy=proxy, disable_env_proxy=disable_env
        )
        try:
            if route_sess is None:
                import requests as _requests

                req_sess, created = _session_for_route(
                    None, proxy=proxy, disable_env_proxy=disable_env
                )
                try:
                    if created:
                        resp_obj = req_sess.head(
                            url, headers=headers, timeout=eff_timeout, allow_redirects=True
                        )
                    else:
                        resp_obj = _requests.head(
                            url, headers=headers, timeout=eff_timeout, allow_redirects=True
                        )
                finally:
                    if created:
                        _close_quietly(req_sess)
            else:
                resp_obj = route_sess.head(
                    url, headers=headers, timeout=eff_timeout, allow_redirects=True
                )
            return int(resp_obj.status_code), b"", resp_obj
        finally:
            if owns_sess:
                _close_quietly(route_sess)

    try:
        code, _, resp = execute_http_with_tunnel(
            url=url,
            method="HEAD",
            module="pbp.probe_head",
            purpose=f"{tag}/{name}",
            request_fn=_do_head,
            base_timeout=timeout,
        )
    except Exception as exc:
        return {"status": "error", "error": str(exc), "httpStatus": None, "etag": prev_etag}
    if code == 304:
        return {"status": "not_modified", "etag": prev_etag, "httpStatus": 304}
    if code == 404:
        return {"status": "not_found", "etag": None, "httpStatus": 404}
    if code >= 400:
        return {
            "status": "error",
            "error": f"HTTP {code}",
            "httpStatus": code,
            "etag": prev_etag,
        }

    resp_headers = resp.headers or {}
    fp = _http_fingerprint(resp_headers)
    if prev_etag and fp and fp == prev_etag:
        return {"status": "not_modified", "etag": fp, "httpStatus": code}
    return {
        "status": "changed",
        "etag": fp,
        "lastModified": resp_headers.get("Last-Modified"),
        "contentLength": resp_headers.get("Content-Length"),
        "httpStatus": code,
    }


def _probe_via_github_api(
    tag: str,
    name: str,
    *,
    prev_etag: str | None = None,
    timeout: float = 15.0,
    session: Any = None,
) -> dict[str, Any] | None:
    """优先通过 api.github.com 探测 asset sha256 指纹；限流或异常返回 None 触发直链回退。"""
    token = _github_token()
    url = f"{GITHUB_API}/releases/tags/{tag}"
    headers = _api_headers("application/vnd.github+json", token)

    def _do_get(proxy: str | None, disable_env: bool, eff_timeout: float) -> tuple[int, bytes, Any]:
        route_sess, owns_sess = _session_for_route(
            session, proxy=proxy, disable_env_proxy=disable_env
        )
        if route_sess is None:
            import requests as _requests

            route_sess = _requests.Session()
            owns_sess = True
        try:
            resp_obj = route_sess.get(url, headers=headers, timeout=eff_timeout)
            raw_content = getattr(resp_obj, "content", None)
            raw_bytes = raw_content if isinstance(raw_content, (bytes, bytearray)) else b""
            return int(resp_obj.status_code), bytes(raw_bytes), resp_obj
        finally:
            if owns_sess:
                _close_quietly(route_sess)

    try:
        code, _, resp = execute_http_with_tunnel(
            url=url,
            method="GET",
            module="pbp.probe_api",
            purpose=f"{tag}/{name}",
            request_fn=_do_get,
            base_timeout=timeout,
            extra_secrets=(token,) if token else (),
        )
    except Exception:
        return None
    if code in RATE_LIMIT_CODES:
        return None
    if code == 304:
        return {"status": "not_modified", "etag": prev_etag, "httpStatus": 304}
    if code == 404:
        return {"status": "not_found", "etag": None, "httpStatus": 404}
    if code >= 400:
        return None

    try:
        assets = resp.json().get("assets") or []
    except Exception:
        return None
    asset = next((a for a in assets if a.get("name") == name), None)
    if not asset:
        return {"status": "not_found", "etag": None, "httpStatus": code}
    fp = (
        str(asset.get("digest") or "").strip()
        or f"{asset.get('updated_at', '')}|{asset.get('size', '')}"
    )
    if prev_etag and fp and fp == prev_etag:
        return {"status": "not_modified", "etag": fp, "httpStatus": code}
    return {
        "status": "changed",
        "etag": fp,
        "contentLength": str(asset.get("size")) if asset.get("size") is not None else None,
        "httpStatus": code,
    }


def probe_release_etag(
    tag: str,
    name: str,
    *,
    prev_etag: str | None = None,
    timeout: float = 15.0,
    session: Any = None,
    log_root: Path | None = None,
) -> dict[str, Any]:
    """优先走 api.github.com 探测 asset 指纹；限流/异常时自动回退直链 HEAD。"""
    with network_log_context(log_root) if log_root is not None else nullcontext():
        if session is not None and not hasattr(session, "get"):
            return _probe_via_direct_head(
                tag, name, prev_etag=prev_etag, timeout=timeout, session=session
            )
        api_result = _probe_via_github_api(
            tag, name, prev_etag=prev_etag, timeout=timeout, session=session
        )
        if api_result is not None:
            return api_result
        return _probe_via_direct_head(
            tag, name, prev_etag=prev_etag, timeout=timeout, session=session
        )


def _download_via_mirror(
    session: Any,
    raw_url: str,
    mirror_url: str,
    tmp: Path,
    *,
    label: str,
    expected_size: int | None = None,
    expected_sha: str | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[bool, Any]:
    """经由可选公开镜像下载（绝不发送 Authorization），可选校验 SHA-256。"""
    headers = {"User-Agent": "jffl-fantasy-web/1.0"}
    _progress(f"[PBP] 尝试通过镜像拉取 {label}...")
    configured_mode, actual_route = detect_effective_route(mirror_url, is_mirror=True)
    t0 = time.monotonic()
    outcome = "ok"
    byte_count: int | None = None
    http_status: int | None = None
    err_text: str | None = None
    try:
        not_mod, resp_headers = _download_url_to_tmp(
            session,
            mirror_url,
            tmp,
            headers=headers,
            label=label,
            route_label=actual_route,
            expected_size=expected_size,
            allow_range=True,
            range_headers=headers,
            sleep_fn=sleep_fn,
        )
        if not_mod:
            outcome = "not_modified"
            byte_count = 0
            http_status = 304
            return False, resp_headers
        if hasattr(resp_headers, "status_code"):
            http_status = int(resp_headers.status_code)
            raise OSError(f"镜像返回 HTTP {resp_headers.status_code}")
        if expected_sha and sha256_file(tmp) != expected_sha:
            tmp.unlink(missing_ok=True)
            raise OSError(f"镜像 SHA-256 校验失败: {label}")
        byte_count = tmp.stat().st_size if tmp.is_file() else None
        http_status = 200
        return True, resp_headers
    except Exception as exc:
        outcome = (
            "http_error"
            if http_status is not None and http_status >= 400
            else classify_network_exception(exc)
        )
        err_text = f"{type(exc).__name__}: {exc}"
        tmp.unlink(missing_ok=True)
        _progress(f"[PBP] {label} 镜像拉取失败 ({type(exc).__name__}: {exc})，回退 GitHub 直链")
        say(f"[PBP] {label} 镜像不可用（{type(exc).__name__}），回退 {raw_url}")
        return False, None
    finally:
        record_network_event(
            module="pbp.download",
            url=mirror_url,
            method="GET",
            purpose=label,
            configured_mode=configured_mode,
            final_route=actual_route,
            outcome=outcome,
            duration_sec=time.monotonic() - t0,
            bytes_count=byte_count,
            http_status=http_status,
            error=err_text,
        )


def download_direct(
    session,
    tag: str,
    name: str,
    dest: Path,
    *,
    cache_entry: dict[str, Any] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> bool:
    """不消耗 GitHub REST API 配额，直接从 Releases 下载页面通道获取文件（支持镜像与 Range 分片）。"""
    url = f"{GITHUB_RELEASE_BASE}/{tag}/{name}"
    base_headers: dict[str, str] = {"User-Agent": "jffl-fantasy-web/1.0"}
    tmp = dest.with_name(dest.name + ".tmp")
    mirror_url = build_mirror_download_url(url, nflverse_mirror())

    if mirror_url and not (dest.exists() and cache_entry is not None and cache_entry.get("etag")):
        ok_m, m_headers = _download_via_mirror(
            session,
            url,
            mirror_url,
            tmp,
            label=name,
            sleep_fn=sleep_fn,
        )
        if ok_m:
            tmp_sha = sha256_file(tmp)
            if dest.exists() and tmp_sha == _cached_sha256(dest, cache_entry):
                tmp.unlink(missing_ok=True)
                if cache_entry is not None:
                    _update_file_meta(cache_entry, dest, tmp_sha)
                return False
            os.replace(tmp, dest)
            if cache_entry is not None:
                _update_file_meta(cache_entry, dest, tmp_sha)
            return True

    if dest.exists() and cache_entry is not None and hasattr(session, "head"):
        prev_fp = cache_entry.get("httpFingerprint")
        prev_etag = cache_entry.get("etag")
        prev_size = cache_entry.get("size")
        if prev_fp or prev_etag:
            head_headers = dict(base_headers)
            if isinstance(prev_etag, str) and prev_etag:
                head_headers["If-None-Match"] = prev_etag
            try:
                head_resp = session.head(
                    url, headers=head_headers, timeout=15, allow_redirects=True
                )
            except Exception:
                head_resp = None
            if head_resp is not None:
                h_code = int(head_resp.status_code)
                if h_code == 404:
                    raise AssetNotFoundError(f"asset 未找到 (HTTP 404): {name} @ {tag}")
                local_size = dest.stat().st_size
                if h_code == 304 and (prev_size is None or local_size == prev_size):
                    return False
                if 200 <= h_code < 300:
                    h_headers = head_resp.headers or {}
                    cl_raw = h_headers.get("Content-Length")
                    size_ok = True
                    if cl_raw is not None and str(cl_raw).isdigit():
                        size_ok = int(cl_raw) == local_size
                    head_fp = _http_fingerprint(h_headers)
                    head_etag = _extract_etag(h_headers)
                    if head_fp and prev_fp and head_fp == prev_fp and size_ok:
                        if head_etag:
                            cache_entry["etag"] = head_etag
                        return False

    if mirror_url and dest.exists():
        ok_m, _m_headers = _download_via_mirror(
            session,
            url,
            mirror_url,
            tmp,
            label=name,
            sleep_fn=sleep_fn,
        )
        if ok_m:
            tmp_sha = sha256_file(tmp)
            if tmp_sha == _cached_sha256(dest, cache_entry):
                tmp.unlink(missing_ok=True)
                if cache_entry is not None:
                    _update_file_meta(cache_entry, dest, tmp_sha)
                return False
            os.replace(tmp, dest)
            if cache_entry is not None:
                _update_file_meta(cache_entry, dest, tmp_sha)
            return True

    get_headers = dict(base_headers)
    if dest.exists() and cache_entry is not None:
        cached_etag = cache_entry.get("etag")
        if isinstance(cached_etag, str) and cached_etag:
            get_headers["If-None-Match"] = cached_etag

    not_mod, resp_headers = _download_with_route_plan(
        session,
        url,
        tmp,
        headers=get_headers,
        label=name,
        allow_range=True,
        range_headers=base_headers,
        sleep_fn=sleep_fn,
    )
    if not_mod and dest.exists():
        return False
    if hasattr(resp_headers, "status_code"):
        resp_headers.raise_for_status()
    resp_fp = _http_fingerprint(resp_headers)
    resp_etag = _extract_etag(resp_headers)
    tmp_sha = sha256_file(tmp)
    if dest.exists() and tmp_sha == _cached_sha256(dest, cache_entry):
        tmp.unlink(missing_ok=True)
        if cache_entry is not None:
            _update_file_meta(cache_entry, dest, tmp_sha, http_fp=resp_fp, etag=resp_etag)
        return False
    os.replace(tmp, dest)
    if cache_entry is not None:
        _update_file_meta(cache_entry, dest, tmp_sha, http_fp=resp_fp, etag=resp_etag)
    return True


def download_asset(
    session,
    tag: str,
    name: str,
    dest: Path,
    *,
    cache_entry: dict[str, Any] | None = None,
    prefer_direct: bool = False,
    rate_limit_state: dict[str, bool] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> bool:
    """优先带令牌走 GitHub Releases API；支持可选镜像（SHA-256 校验）与大文件 Range 分片并发。"""
    if prefer_direct or (rate_limit_state is not None and rate_limit_state.get("apiRateLimited")):
        return download_direct(session, tag, name, dest, cache_entry=cache_entry, sleep_fn=sleep_fn)

    token = _github_token()
    api_url = GITHUB_API + "/releases/tags/" + tag
    configured_mode, actual_route = detect_effective_route(api_url)
    t_api = time.monotonic()
    api_outcome = "ok"
    api_status: int | None = None
    api_bytes: int | None = None
    api_err: str | None = None
    try:
        rel = session.get(
            api_url,
            timeout=30,
            headers=_api_headers("application/vnd.github+json", token),
        )
        api_status = int(rel.status_code)
        raw_c = getattr(rel, "content", None)
        if isinstance(raw_c, (bytes, bytearray)):
            api_bytes = len(raw_c)
        if api_status >= 400:
            api_outcome = "http_error"
            api_err = f"HTTP {api_status}"
    except Exception as exc:
        api_outcome = classify_network_exception(exc)
        api_err = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        record_network_event(
            module="pbp.probe_api",
            url=api_url,
            method="GET",
            purpose=f"{tag}/{name}",
            configured_mode=configured_mode,
            final_route=actual_route,
            outcome=api_outcome,
            duration_sec=time.monotonic() - t_api,
            bytes_count=api_bytes,
            http_status=api_status,
            error=api_err,
            extra_secrets=(token,) if token else (),
        )
    if rel.status_code in RATE_LIMIT_CODES:
        if rate_limit_state is not None:
            rate_limit_state["apiRateLimited"] = True
        say("[PBP] GitHub API 限流 (HTTP %d)，切换 Releases 直链下载 %s" % (rel.status_code, name))
        return download_direct(session, tag, name, dest, cache_entry=cache_entry, sleep_fn=sleep_fn)
    if rel.status_code == 404:
        raise AssetNotFoundError(f"release tag 未找到 (HTTP 404): {name} @ {tag}")
    rel.raise_for_status()
    assets = rel.json().get("assets") or []
    asset = next((a for a in assets if a["name"] == name), None)
    if not asset:
        raise AssetNotFoundError("asset 未找到: " + name + " @ " + tag)

    digest_str = str(asset.get("digest") or "").strip()
    expected_sha = digest_str.split(":", 1)[1] if digest_str.startswith("sha256:") else None
    api_fp = digest_str or f"{asset.get('updated_at', '')}|{asset.get('size', '')}"
    if dest.exists() and expected_sha:
        if _cached_sha256(dest, cache_entry) == expected_sha:
            if cache_entry is not None:
                _update_file_meta(cache_entry, dest, expected_sha, api_fp=api_fp)
            return False
    elif (
        dest.exists()
        and cache_entry is not None
        and api_fp
        and cache_entry.get("apiFingerprint") == api_fp
    ):
        expected_sz = asset.get("size")
        if not expected_sz or int(expected_sz) == dest.stat().st_size:
            return False

    tmp = dest.with_name(dest.name + ".tmp")
    expected = int(asset["size"]) if asset.get("size") else None
    browser_url = str(asset.get("browser_download_url") or f"{GITHUB_RELEASE_BASE}/{tag}/{name}")
    mirror_url = build_mirror_download_url(browser_url, nflverse_mirror())
    if mirror_url:
        ok_m, _m_headers = _download_via_mirror(
            session,
            browser_url,
            mirror_url,
            tmp,
            label=name,
            expected_size=expected,
            expected_sha=expected_sha,
            sleep_fn=sleep_fn,
        )
        if ok_m:
            tmp_sha = sha256_file(tmp)
            os.replace(tmp, dest)
            if cache_entry is not None:
                _update_file_meta(cache_entry, dest, tmp_sha, api_fp=api_fp)
            return True

    asset_url = GITHUB_API + "/releases/assets/%d" % asset["id"]
    not_mod, resp_headers = _download_with_route_plan(
        session,
        asset_url,
        tmp,
        headers=_api_headers("application/octet-stream", token),
        label=name,
        expected_size=expected,
        allow_range=True,
        range_headers={"User-Agent": "jffl-fantasy-web/1.0"},
        range_host_exclude="api.github.com",
        sleep_fn=sleep_fn,
        extra_secrets=(token,) if token else (),
    )
    if hasattr(resp_headers, "status_code") and int(resp_headers.status_code) in RATE_LIMIT_CODES:
        if rate_limit_state is not None:
            rate_limit_state["apiRateLimited"] = True
        say(
            "[PBP] GitHub asset 限流 (HTTP %d)，切换 Releases 直链下载 %s"
            % (resp_headers.status_code, name)
        )
        return download_direct(session, tag, name, dest, cache_entry=cache_entry, sleep_fn=sleep_fn)
    if not_mod and dest.exists():
        return False
    tmp_sha = sha256_file(tmp)
    if expected_sha and tmp_sha != expected_sha:
        tmp.unlink(missing_ok=True)
        raise OSError(f"SHA-256 校验失败 ({name}): {tmp_sha} vs {expected_sha}")
    os.replace(tmp, dest)
    if cache_entry is not None:
        _update_file_meta(cache_entry, dest, tmp_sha, api_fp=api_fp)
    return True


def _validate_table_keys(tables: Sequence[str]) -> list[str]:
    selected = list(tables)
    unknown = [k for k in selected if k not in ASSET_NAME]
    if unknown:
        raise ValueError(f"未知 nflverse 表名: {', '.join(unknown)}")
    return selected


def ensure_parquet(
    root: Path,
    season: int,
    force: bool = False,
    *,
    tables: Sequence[str] | None = None,
    optional_tables: Collection[str] | None = None,
    offline: bool = False,
    session: Any = None,
    retries: int = DEFAULT_DOWNLOAD_RETRIES,
    sleep_fn: Callable[[float], None] = time.sleep,
    rate_limit_state: dict[str, bool] | None = None,
    now_fn: Callable[[], float] = time.time,
    missing_cooldown_sec: float = OPTIONAL_MISSING_COOLDOWN_SECONDS,
) -> tuple[dict[str, Path], dict[str, bool], dict[str, Any]]:
    """下载/缓存指定 nflverse parquet 表，返回 (paths, changed, meta)。"""
    selected = _validate_table_keys(tables or CORE_TABLES)
    optional_set = set(optional_tables or ())
    cache = resolve_pbp_cache_dir(root)
    cache.mkdir(parents=True, exist_ok=True)
    meta_cache = _load_meta_cache(cache)

    paths: dict[str, Path] = {}
    changed: dict[str, bool] = {}
    meta: dict[str, Any] = {}

    if offline:
        for key in selected:
            name = ASSET_NAME[key].format(season=season)
            dest = cache / name
            rel_path = _rel_display_path(root, dest)
            if dest.exists():
                paths[key] = dest
                changed[key] = False
                meta[key] = {
                    "file": rel_path,
                    "sha256": _cached_sha256(dest, meta_cache.get(name)),
                    "bytes": dest.stat().st_size,
                    "status": "cached",
                }
            elif key in optional_set:
                changed[key] = False
                cached_missing = str(
                    (meta_cache.get(name) or {}).get("missingStatus") or ""
                ).strip()
                meta[key] = {
                    "file": rel_path,
                    "status": cached_missing or "missing_local",
                    "optional": True,
                }
            else:
                raise FileNotFoundError(f"离线模式缺少必需缓存文件: {dest}")
        return paths, changed, meta

    token = _github_token()
    owns_session = session is None
    active_session = session
    if active_session is None:
        import requests

        active_session = requests.Session()
    rl_state = rate_limit_state if rate_limit_state is not None else {"apiRateLimited": False}
    meta_dirty = False
    last_err: Exception | None = None
    total = len(selected)
    try:
        with network_log_context(root):
            for idx, key in enumerate(selected, start=1):
                name = ASSET_NAME[key].format(season=season)
                dest = cache / name
                rel_path = _rel_display_path(root, dest)
                entry = dict(meta_cache.get(name) or {})

                if not force and key in optional_set and not dest.exists():
                    missing_at = entry.get("missingAt")
                    if isinstance(missing_at, (int, float)) and not isinstance(missing_at, bool):
                        age_sec = now_fn() - float(missing_at)
                        if 0 <= age_sec < missing_cooldown_sec:
                            changed[key] = False
                            meta[key] = {
                                "file": rel_path,
                                "status": str(entry.get("missingStatus") or "missing_upstream"),
                                "optional": True,
                                "reason": "cooldown_cached_404",
                            }
                            _progress(
                                f"[PBP] [{idx}/{total}] {key} 命中 404 冷却缓存，跳过远端探测"
                            )
                            continue

                t0 = time.monotonic()
                _progress(f"[PBP] [{idx}/{total}] 检查/拉取 {key} ({name})...")
                try:
                    was_new = _run_with_retry(
                        lambda k=key, n=name, d=dest, ce=entry: download_asset(
                            active_session,
                            RELEASE_TAG[k],
                            n,
                            d,
                            cache_entry=ce,
                            rate_limit_state=rl_state,
                        ),
                        label=name,
                        retries=retries,
                        sleep_fn=sleep_fn,
                        secrets=(token,),
                    )
                    status = "downloaded" if was_new else "cached"
                except Exception as e:
                    if dest.exists():
                        last_err = e
                        was_new = False
                        status = "cached_fallback"
                        say("[PBP] %s 下载失败(%s)，回退本地缓存" % (key, type(e).__name__))
                    elif key in optional_set:
                        changed[key] = False
                        status = (
                            "missing_upstream"
                            if isinstance(e, AssetNotFoundError)
                            else "unavailable"
                        )
                        if isinstance(e, AssetNotFoundError):
                            entry["missingAt"] = now_fn()
                            entry["missingStatus"] = status
                            meta_cache[name] = entry
                            meta_dirty = True
                        reason = redact(f"{type(e).__name__}: {e}", token)
                        meta[key] = {
                            "file": rel_path,
                            "status": status,
                            "optional": True,
                            "reason": reason,
                        }
                        _progress(
                            f"[PBP] [{idx}/{total}] {key} 暂不可用 ({status}, {time.monotonic() - t0:.1f}s)，已优雅降级"
                        )
                        say(f"[ATLAS] 可选表 {key} ({name}) 暂不可用（{status}），已启用优雅降级")
                        continue
                    else:
                        raise
                size_bytes = dest.stat().st_size
                digest = _cached_sha256(dest, entry)
                _update_file_meta(entry, dest, digest)
                meta_cache[name] = entry
                meta_dirty = True
                elapsed = time.monotonic() - t0
                changed[key] = was_new
                paths[key] = dest
                meta[key] = {
                    "file": rel_path,
                    "sha256": digest,
                    "bytes": size_bytes,
                    "status": status,
                }
                _progress(
                    f"[PBP] [{idx}/{total}] {key} 就绪 ({_format_bytes(size_bytes)}, {status}, {elapsed:.1f}s)"
                )
                say(
                    "[PBP] %s %s sha=%s%s"
                    % (
                        key,
                        meta[key]["bytes"],
                        meta[key]["sha256"][:12],
                        " (新)" if was_new else " (缓存)",
                    )
                )
    finally:
        if meta_dirty:
            _save_meta_cache(cache, meta_cache)
        if owns_session:
            close_fn = getattr(active_session, "close", None)
            if callable(close_fn):
                close_fn()
    if last_err is not None:
        meta["_cacheFallback"] = True
        meta["_cacheFallbackReason"] = redact(
            "%s: %s" % (type(last_err).__name__, last_err),
            token,
        )
    return paths, changed, meta


def ensure_atlas_parquet(
    root: Path,
    season: int,
    *,
    force: bool = False,
    offline: bool = False,
    tables: Sequence[str] | None = None,
    session: Any = None,
    retries: int = DEFAULT_DOWNLOAD_RETRIES,
    sleep_fn: Callable[[float], None] = time.sleep,
    rate_limit_state: dict[str, bool] | None = None,
    now_fn: Callable[[], float] = time.time,
    missing_cooldown_sec: float = OPTIONAL_MISSING_COOLDOWN_SECONDS,
) -> tuple[dict[str, Path], dict[str, bool], dict[str, Any]]:
    """拉取/缓存图鉴所需的全部 nflverse 表，可选扩展表缺失时自动优雅降级。"""
    return ensure_parquet(
        root,
        season,
        force,
        tables=tables or ATLAS_TABLES,
        optional_tables=OPTIONAL_TABLES,
        offline=offline,
        session=session,
        retries=retries,
        sleep_fn=sleep_fn,
        rate_limit_state=rate_limit_state,
        now_fn=now_fn,
        missing_cooldown_sec=missing_cooldown_sec,
    )
