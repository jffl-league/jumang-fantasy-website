"""NFLverse GitHub Releases parquet 下载、SHA256 缓存与缓存回退。"""

from __future__ import annotations

import os
from pathlib import Path

from src.common.io import sha256_file
from src.common.protocol import redact, say

GITHUB_API = "https://api.github.com/repos/nflverse/nflverse-data"
GITHUB_RELEASE_BASE = "https://github.com/nflverse/nflverse-data/releases/download"
RELEASE_TAG = {"pbp": "pbp", "games": "schedules", "players": "players"}
ASSET_NAME = {
    "pbp": "play_by_play_{season}.parquet",
    "games": "games.parquet",
    "players": "players.parquet",
}
CACHE_DIR = "_pbp_cache"
RATE_LIMIT_CODES = (403, 429)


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


def download_direct(session, tag: str, name: str, dest: Path) -> bool:
    """不消耗 GitHub REST API 配额，直接从 Releases 下载页面通道获取文件。"""
    url = f"{GITHUB_RELEASE_BASE}/{tag}/{name}"
    resp = session.get(
        url,
        timeout=(15, 180),
        stream=True,
        headers={"User-Agent": "jffl-fantasy-web/1.0"},
        allow_redirects=True,
    )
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
    rel.raise_for_status()
    assets = rel.json().get("assets") or []
    asset = next((a for a in assets if a["name"] == name), None)
    if not asset:
        raise OSError("asset 未找到: " + name + " @ " + tag)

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
    resp.raise_for_status()
    tmp = dest.with_name(dest.name + ".tmp")
    expected = int(asset["size"]) if asset.get("size") else None
    _stream_to_file(resp, tmp, expected)
    os.replace(tmp, dest)
    return True


def ensure_parquet(root: Path, season: int, force: bool):
    """下载/缓存三类 parquet，返回 (paths, changed, meta)。"""
    import requests

    token = _github_token()
    cache = root / CACHE_DIR
    cache.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    paths, changed, meta = {}, {}, {}
    last_err = None
    for key in ("pbp", "games", "players"):
        name = ASSET_NAME[key].format(season=season)
        dest = cache / name
        try:
            was_new = download_asset(session, RELEASE_TAG[key], name, dest)
        except Exception as e:
            if not dest.exists():
                raise
            last_err = e
            was_new = False
            say("[PBP] %s 下载失败(%s)，回退本地缓存" % (key, type(e).__name__))
        changed[key] = was_new
        paths[key] = dest
        meta[key] = {
            "file": dest.relative_to(root).as_posix(),
            "sha256": sha256_file(dest),
            "bytes": dest.stat().st_size,
        }
        say(
            "[PBP] %s %s sha=%s%s"
            % (key, meta[key]["bytes"], meta[key]["sha256"][:12], " (新)" if was_new else " (缓存)")
        )
    if last_err is not None:
        meta["_cacheFallback"] = True
        meta["_cacheFallbackReason"] = redact(
            "%s: %s" % (type(last_err).__name__, last_err),
            token,
        )
    return paths, changed, meta
