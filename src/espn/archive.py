"""espn_raw/ 原始响应原子归档与保留份数裁剪。"""

from __future__ import annotations

import hashlib
import os
from datetime import datetime
from pathlib import Path

from src.common.config import load_league_config

_CFG = load_league_config()
KEEP_ARCHIVES = int(_CFG.get("keepArchives", 24))


def find_latest_raw(
    raw_dir: Path,
    *,
    week: int | None = None,
    season: int | None = None,
) -> Path | None:
    """按目标赛季/周次优先选取最新归档的 espn_raw 文件，未命中时回退至最新 espn_*.json。"""
    if not raw_dir.is_dir():
        return None
    patterns: list[str] = []
    if isinstance(week, int) and not isinstance(week, bool) and week > 0:
        if isinstance(season, int) and not isinstance(season, bool) and season > 0:
            patterns.append(f"espn_{season}w{week:02d}_*.json")
        patterns.append(f"espn_*w{week:02d}_*.json")
    patterns.append("espn_*.json")
    for pattern in patterns:
        matches = sorted(raw_dir.glob(pattern), key=lambda p: p.stat().st_mtime)
        if matches:
            return matches[-1]
    return None


def archive_payload(
    root: Path,
    season: int,
    week: int,
    raw: bytes,
    now_utc: datetime,
    keep_archives: int | None = None,
    *,
    raw_dir: Path | None = None,
) -> tuple[Path, str]:
    limit = KEEP_ARCHIVES if keep_archives is None else keep_archives
    outdir = raw_dir if raw_dir is not None else (root / "espn_raw")
    outdir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(raw).hexdigest()
    stamp = now_utc.strftime("%Y%m%dT%H%M%SZ")
    name = "espn_%dw%02d_%s_%s.json" % (season, week, digest[:12], stamp)
    path = outdir / name
    if not path.exists():
        tmp = outdir / (name + ".tmp")
        tmp.write_bytes(raw)
        os.replace(tmp, path)
    # 只保留最近 limit 个，避免无限增长
    olds = sorted(outdir.glob("espn_*w*.json"), key=lambda p: p.stat().st_mtime)
    for old in olds[:-limit]:
        try:
            old.unlink()
        except OSError:
            pass
    return path, digest
