"""NFLverse 流式下载、Range 并发分片、卡流检测与隧道路由切换（兼容单测门面 mock）。"""

from __future__ import annotations

import os
import sys
import threading
import time as _std_time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from src.common.http_tunnel import (
    DownloadStallError,
    build_route_plan,
    resolve_stall_config,
    resolve_tunnel_proxy,
    resolve_tunnel_range_workers,
)
from src.common.job_status import format_eta, update_active_job
from src.common.network import (
    classify_network_exception,
    record_network_event,
)
from src.common.protocol import redact
from src.pbp.nflverse_cache import (
    DEFAULT_DOWNLOAD_RETRIES,
    PROGRESS_INTERVAL_SECONDS,
    RANGE_CHUNK_BACKOFFS,
    RANGE_CHUNK_BYTES,
    RANGE_CHUNK_RETRIES,
    RANGE_MIN_BYTES,
    RANGE_WORKERS,
    RATE_LIMIT_CODES,
    RETRY_BACKOFF_SECONDS,
    AssetNotFoundError,
)
from src.pbp.nflverse_cache import _progress as _default_progress

time = _std_time


def _facade() -> Any:
    return sys.modules.get("src.pbp.nflverse")


def _time_mod() -> Any:
    mod = _facade()
    return mod.time if mod is not None else _std_time


def _progress(msg: str) -> None:
    mod = _facade()
    fn = mod._progress if mod is not None else _default_progress
    fn(msg)


def _dl_tmp_fn() -> Any:
    mod = _facade()
    return mod._download_url_to_tmp if mod is not None else _download_url_to_tmp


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
    started = _time_mod().monotonic()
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
                                now_m = _time_mod().monotonic()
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
                        _maybe_report_unlocked(_time_mod().monotonic())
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
    started = _time_mod().monotonic()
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
                now = _time_mod().monotonic()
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
            t0 = _time_mod().monotonic()
            try:
                not_mod, resp_headers = _dl_tmp_fn()(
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
                dur = round(_time_mod().monotonic() - t0, 3)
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
                dur = round(_time_mod().monotonic() - t0, 3)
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
                dur = round(_time_mod().monotonic() - t0, 3)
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
