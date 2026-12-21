"""NFLverse GitHub Releases parquet 下载、SHA256 缓存与缓存回退。"""

from __future__ import annotations

import os
from collections.abc import Collection, Sequence
from pathlib import Path
from typing import Any

from src.common.io import sha256_file
from src.common.protocol import redact, say

GITHUB_API = "https://api.github.com/repos/nflverse/nflverse-data"
GITHUB_RELEASE_BASE = "https://github.com/nflverse/nflverse-data/releases/download"
RELEASE_TAG: dict[str, str] = {
    "pbp": "pbp",
    "games": "schedules",
    "players": "players",
    "player_stats": "stats_player",
    "pbp_participation": "pbp_participation",
    "ftn_charting": "ftn_charting",
    "snap_counts": "snap_counts",
}
ASSET_NAME: dict[str, str] = {
    "pbp": "play_by_play_{season}.parquet",
    "games": "games.parquet",
    "players": "players.parquet",
    "player_stats": "stats_player_week_{season}.parquet",
    "pbp_participation": "pbp_participation_{season}.parquet",
    "ftn_charting": "ftn_charting_{season}.parquet",
    "snap_counts": "snap_counts_{season}.parquet",
}
CORE_TABLES: tuple[str, ...] = ("pbp", "games", "players")
ATLAS_TABLES: tuple[str, ...] = (
    "pbp",
    "games",
    "players",
    "player_stats",
    "pbp_participation",
    "ftn_charting",
    "snap_counts",
)
OPTIONAL_TABLES: frozenset[str] = frozenset({"pbp_participation", "ftn_charting", "snap_counts"})
CACHE_DIR = "_pbp_cache"
RATE_LIMIT_CODES = (403, 429)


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


def _stream_to_file(resp, tmp: Path, expected_size: int | None = None) -> int:
    n = 0
    with tmp.open("wb") as f:
        for chunk in resp.iter_content(262144):
            if chunk:
                f.write(chunk)
                n += len(chunk)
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


def probe_release_etag(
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


def download_direct(session, tag: str, name: str, dest: Path) -> bool:
    """不消耗 GitHub REST API 配额，直接从 Releases 下载页面通道获取文件。"""
    url = f"{GITHUB_RELEASE_BASE}/{tag}/{name}"
    resp = session.get(
        url,
        timeout=(15, 300),
        stream=True,
        headers={"User-Agent": "jffl-fantasy-web/1.0"},
        allow_redirects=True,
    )
    if resp.status_code == 404:
        raise AssetNotFoundError(f"asset 未找到 (HTTP 404): {name} @ {tag}")
    resp.raise_for_status()
    cl = resp.headers.get("Content-Length")
    expected_size = int(cl) if cl and cl.isdigit() else None
    tmp = dest.with_name(dest.name + ".tmp")
    _stream_to_file(resp, tmp, expected_size)
    if dest.exists() and sha256_file(tmp) == sha256_file(dest):
        tmp.unlink(missing_ok=True)
        return False
    os.replace(tmp, dest)
    return True


def download_asset(session, tag: str, name: str, dest: Path) -> bool:
    """优先带令牌走 GitHub Releases API；若遇 403/429 限流自动回退直链下载。"""
    token = _github_token()
    rel = session.get(
        GITHUB_API + "/releases/tags/" + tag,
        timeout=30,
        headers=_api_headers("application/vnd.github+json", token),
    )
    if rel.status_code in RATE_LIMIT_CODES:
        say("[PBP] GitHub API 限流 (HTTP %d)，切换 Releases 直链下载 %s" % (rel.status_code, name))
        return download_direct(session, tag, name, dest)
    if rel.status_code == 404:
        raise AssetNotFoundError(f"release tag 未找到 (HTTP 404): {name} @ {tag}")
    rel.raise_for_status()
    assets = rel.json().get("assets") or []
    asset = next((a for a in assets if a["name"] == name), None)
    if not asset:
        raise AssetNotFoundError("asset 未找到: " + name + " @ " + tag)

    if dest.exists() and asset.get("digest", "").startswith("sha256:"):
        want = asset["digest"].split(":", 1)[1]
        if sha256_file(dest) == want:
            return False

    resp = session.get(
        GITHUB_API + "/releases/assets/%d" % asset["id"],
        timeout=(15, 180),
        stream=True,
        headers=_api_headers("application/octet-stream", token),
    )
    if resp.status_code in RATE_LIMIT_CODES:
        say(
            "[PBP] GitHub asset 限流 (HTTP %d)，切换 Releases 直链下载 %s"
            % (resp.status_code, name)
        )
        return download_direct(session, tag, name, dest)
    if resp.status_code == 404:
        raise AssetNotFoundError(f"asset 未找到 (HTTP 404): {name} @ {tag}")
    resp.raise_for_status()
    tmp = dest.with_name(dest.name + ".tmp")
    expected = int(asset["size"]) if asset.get("size") else None
    _stream_to_file(resp, tmp, expected)
    os.replace(tmp, dest)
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
) -> tuple[dict[str, Path], dict[str, bool], dict[str, Any]]:
    """下载/缓存指定 nflverse parquet 表，返回 (paths, changed, meta)。"""
    selected = _validate_table_keys(tables or CORE_TABLES)
    optional_set = set(optional_tables or ())
    cache = root / CACHE_DIR
    cache.mkdir(parents=True, exist_ok=True)
    _ = force

    paths: dict[str, Path] = {}
    changed: dict[str, bool] = {}
    meta: dict[str, Any] = {}

    if offline:
        for key in selected:
            name = ASSET_NAME[key].format(season=season)
            dest = cache / name
            rel_path = dest.relative_to(root).as_posix()
            if dest.exists():
                paths[key] = dest
                changed[key] = False
                meta[key] = {
                    "file": rel_path,
                    "sha256": sha256_file(dest),
                    "bytes": dest.stat().st_size,
                    "status": "cached",
                }
            elif key in optional_set:
                changed[key] = False
                meta[key] = {
                    "file": rel_path,
                    "status": "missing_local",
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
    last_err: Exception | None = None
    try:
        for key in selected:
            name = ASSET_NAME[key].format(season=season)
            dest = cache / name
            rel_path = dest.relative_to(root).as_posix()
            try:
                was_new = download_asset(active_session, RELEASE_TAG[key], name, dest)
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
                    reason = redact(f"{type(e).__name__}: {e}", token)
                    meta[key] = {
                        "file": rel_path,
                        "status": status,
                        "optional": True,
                        "reason": reason,
                    }
                    say(f"[ATLAS] 可选表 {key} ({name}) 暂不可用（{status}），已启用优雅降级")
                    continue
                else:
                    raise
            changed[key] = was_new
            paths[key] = dest
            meta[key] = {
                "file": rel_path,
                "sha256": sha256_file(dest),
                "bytes": dest.stat().st_size,
                "status": status,
            }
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
    )
