"""NFLverse GitHub Releases parquet 下载、SHA256 缓存与缓存回退。"""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable, Collection, Sequence
from pathlib import Path
from typing import Any

from src.common.io import atomic_write, sha256_file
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
    progress_interval: float = PROGRESS_INTERVAL_SECONDS,
) -> int:
    n = 0
    started = time.monotonic()
    last_report = started
    tag = label or tmp.stem
    with tmp.open("wb") as f:
        for chunk in resp.iter_content(65536):
            if chunk:
                f.write(chunk)
                n += len(chunk)
                now = time.monotonic()
                if now - last_report >= progress_interval:
                    elapsed = max(0.001, now - started)
                    kbps = (n / 1024.0) / elapsed
                    if expected_size and expected_size > 0:
                        pct = min(100.0, n * 100.0 / expected_size)
                        _progress(
                            f"[PBP] 下载 {tag}: {n / (1024 * 1024):.2f}/"
                            f"{expected_size / (1024 * 1024):.2f} MB ({pct:.0f}%, {kbps:.0f} KB/s)"
                        )
                    else:
                        _progress(f"[PBP] 下载 {tag}: {n / (1024 * 1024):.2f} MB ({kbps:.0f} KB/s)")
                    last_report = now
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
    try:
        if session is None:
            import requests as _requests

            resp = _requests.head(url, headers=headers, timeout=timeout, allow_redirects=True)
        else:
            resp = session.head(url, headers=headers, timeout=timeout, allow_redirects=True)
    except Exception as exc:
        return {"status": "error", "error": str(exc), "httpStatus": None, "etag": prev_etag}

    code = int(resp.status_code)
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
    owns_session = session is None
    active_session = session
    if active_session is None:
        import requests as _requests

        active_session = _requests.Session()
    try:
        resp = active_session.get(url, headers=headers, timeout=timeout)
    except Exception:
        return None
    finally:
        if owns_session:
            close_fn = getattr(active_session, "close", None)
            if callable(close_fn):
                close_fn()

    code = int(resp.status_code)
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
) -> dict[str, Any]:
    """优先走 api.github.com 探测 asset 指纹；限流/异常时自动回退直链 HEAD。"""
    if session is not None and not hasattr(session, "get"):
        return _probe_via_direct_head(
            tag, name, prev_etag=prev_etag, timeout=timeout, session=session
        )
    api_result = _probe_via_github_api(
        tag, name, prev_etag=prev_etag, timeout=timeout, session=session
    )
    if api_result is not None:
        return api_result
    return _probe_via_direct_head(tag, name, prev_etag=prev_etag, timeout=timeout, session=session)


def download_direct(
    session,
    tag: str,
    name: str,
    dest: Path,
    *,
    cache_entry: dict[str, Any] | None = None,
) -> bool:
    """不消耗 GitHub REST API 配额，直接从 Releases 下载页面通道获取文件（支持 HEAD/ETag 短路）。"""
    url = f"{GITHUB_RELEASE_BASE}/{tag}/{name}"
    base_headers: dict[str, str] = {"User-Agent": "jffl-fantasy-web/1.0"}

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

    get_headers = dict(base_headers)
    if dest.exists() and cache_entry is not None:
        cached_etag = cache_entry.get("etag")
        if isinstance(cached_etag, str) and cached_etag:
            get_headers["If-None-Match"] = cached_etag

    resp = session.get(
        url,
        timeout=(15, 90),
        stream=True,
        headers=get_headers,
        allow_redirects=True,
    )
    if resp.status_code == 304 and dest.exists():
        return False
    if resp.status_code == 404:
        raise AssetNotFoundError(f"asset 未找到 (HTTP 404): {name} @ {tag}")
    resp.raise_for_status()
    resp_headers = resp.headers or {}
    cl = resp_headers.get("Content-Length")
    expected_size = int(cl) if cl and str(cl).isdigit() else None
    resp_fp = _http_fingerprint(resp_headers)
    resp_etag = _extract_etag(resp_headers)
    tmp = dest.with_name(dest.name + ".tmp")
    _stream_to_file(resp, tmp, expected_size, label=name)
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
) -> bool:
    """优先带令牌走 GitHub Releases API；若遇 403/429 限流自动回退直链下载并记住限流状态。"""
    if prefer_direct or (rate_limit_state is not None and rate_limit_state.get("apiRateLimited")):
        return download_direct(session, tag, name, dest, cache_entry=cache_entry)

    token = _github_token()
    rel = session.get(
        GITHUB_API + "/releases/tags/" + tag,
        timeout=30,
        headers=_api_headers("application/vnd.github+json", token),
    )
    if rel.status_code in RATE_LIMIT_CODES:
        if rate_limit_state is not None:
            rate_limit_state["apiRateLimited"] = True
        say("[PBP] GitHub API 限流 (HTTP %d)，切换 Releases 直链下载 %s" % (rel.status_code, name))
        return download_direct(session, tag, name, dest, cache_entry=cache_entry)
    if rel.status_code == 404:
        raise AssetNotFoundError(f"release tag 未找到 (HTTP 404): {name} @ {tag}")
    rel.raise_for_status()
    assets = rel.json().get("assets") or []
    asset = next((a for a in assets if a["name"] == name), None)
    if not asset:
        raise AssetNotFoundError("asset 未找到: " + name + " @ " + tag)

    digest_str = str(asset.get("digest") or "").strip()
    api_fp = digest_str or f"{asset.get('updated_at', '')}|{asset.get('size', '')}"
    if dest.exists() and digest_str.startswith("sha256:"):
        want = digest_str.split(":", 1)[1]
        if _cached_sha256(dest, cache_entry) == want:
            if cache_entry is not None:
                _update_file_meta(cache_entry, dest, want, api_fp=api_fp)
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

    resp = session.get(
        GITHUB_API + "/releases/assets/%d" % asset["id"],
        timeout=(15, 90),
        stream=True,
        headers=_api_headers("application/octet-stream", token),
    )
    if resp.status_code in RATE_LIMIT_CODES:
        if rate_limit_state is not None:
            rate_limit_state["apiRateLimited"] = True
        say(
            "[PBP] GitHub asset 限流 (HTTP %d)，切换 Releases 直链下载 %s"
            % (resp.status_code, name)
        )
        return download_direct(session, tag, name, dest, cache_entry=cache_entry)
    if resp.status_code == 404:
        raise AssetNotFoundError(f"asset 未找到 (HTTP 404): {name} @ {tag}")
    resp.raise_for_status()
    tmp = dest.with_name(dest.name + ".tmp")
    expected = int(asset["size"]) if asset.get("size") else None
    _stream_to_file(resp, tmp, expected, label=name)
    tmp_sha = sha256_file(tmp)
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
                        _progress(f"[PBP] [{idx}/{total}] {key} 命中 404 冷却缓存，跳过远端探测")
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
                        "missing_upstream" if isinstance(e, AssetNotFoundError) else "unavailable"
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
