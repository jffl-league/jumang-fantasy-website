"""NFLverse GitHub Releases parquet 下载、SHA256 缓存与缓存回退。"""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Collection, Sequence
from contextlib import nullcontext
from pathlib import Path
from typing import Any

from src.common.http_tunnel import execute_http_with_tunnel
from src.common.io import sha256_file
from src.common.network import (
    classify_network_exception,
    detect_effective_route,
    network_log_context,
    record_network_event,
)
from src.common.protocol import redact, say
from src.pbp.nflverse_cache import (
    ASSET_NAME,
    ATLAS_TABLES,
    CACHE_DIR,
    CORE_TABLES,
    DEFAULT_DOWNLOAD_RETRIES,
    GITHUB_API,
    GITHUB_RELEASE_BASE,
    META_CACHE_FILE,
    OPTIONAL_MISSING_COOLDOWN_SECONDS,
    OPTIONAL_TABLES,
    PROGRESS_INTERVAL_SECONDS,
    RANGE_CHUNK_BACKOFFS,
    RANGE_CHUNK_BYTES,
    RANGE_CHUNK_RETRIES,
    RANGE_MIN_BYTES,
    RANGE_WORKERS,
    RATE_LIMIT_CODES,
    RELEASE_TAG,
    RETRY_BACKOFF_SECONDS,
    AssetNotFoundError,
    _api_headers,
    _cached_sha256,
    _extract_etag,
    _format_bytes,
    _github_token,
    _http_fingerprint,
    _load_meta_cache,
    _progress,
    _rel_display_path,
    _save_meta_cache,
    _update_file_meta,
    _validate_table_keys,
    check_deps,
    local_cached_asset_sha256,
    resolve_pbp_cache_dir,
)
from src.pbp.nflverse_download import (
    _close_quietly,
    _download_range_chunked,
    _download_url_to_tmp,
    _download_with_route_plan,
    _is_real_requests_session,
    _RangeUnsupportedError,
    _run_with_retry,
    _session_for_route,
    _stream_to_file,
    _supports_range_download,
    build_mirror_download_url,
    nflverse_mirror,
    range_workers,
)

__all__ = [
    "ASSET_NAME",
    "ATLAS_TABLES",
    "CACHE_DIR",
    "CORE_TABLES",
    "DEFAULT_DOWNLOAD_RETRIES",
    "GITHUB_API",
    "GITHUB_RELEASE_BASE",
    "META_CACHE_FILE",
    "OPTIONAL_MISSING_COOLDOWN_SECONDS",
    "OPTIONAL_TABLES",
    "PROGRESS_INTERVAL_SECONDS",
    "RANGE_CHUNK_BACKOFFS",
    "RANGE_CHUNK_BYTES",
    "RANGE_CHUNK_RETRIES",
    "RANGE_MIN_BYTES",
    "RANGE_WORKERS",
    "RATE_LIMIT_CODES",
    "RELEASE_TAG",
    "RETRY_BACKOFF_SECONDS",
    "AssetNotFoundError",
    "_RangeUnsupportedError",
    "_api_headers",
    "_cached_sha256",
    "_close_quietly",
    "_download_range_chunked",
    "_download_url_to_tmp",
    "_download_with_route_plan",
    "_extract_etag",
    "_format_bytes",
    "_github_token",
    "_http_fingerprint",
    "_is_real_requests_session",
    "_load_meta_cache",
    "_progress",
    "_rel_display_path",
    "_run_with_retry",
    "_save_meta_cache",
    "_session_for_route",
    "_stream_to_file",
    "_supports_range_download",
    "_update_file_meta",
    "_validate_table_keys",
    "build_mirror_download_url",
    "check_deps",
    "download_asset",
    "download_direct",
    "ensure_atlas_parquet",
    "ensure_parquet",
    "local_cached_asset_sha256",
    "nflverse_mirror",
    "probe_release_etag",
    "range_workers",
    "resolve_pbp_cache_dir",
    "time",
]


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
