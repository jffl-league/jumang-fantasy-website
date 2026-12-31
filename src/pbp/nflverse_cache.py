"""NFLverse 常量表、本地缓存目录解析、ETag/SHA256 元数据缓存与进度格式化。"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from src.common.io import atomic_write, sha256_file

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


def _validate_table_keys(tables: Sequence[str]) -> list[str]:
    selected = list(tables)
    unknown = [k for k in selected if k not in ASSET_NAME]
    if unknown:
        raise ValueError(f"未知 nflverse 表名: {', '.join(unknown)}")
    return selected
