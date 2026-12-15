"""espn_raw/ 原始响应原子归档与保留份数裁剪。"""

from __future__ import annotations

import hashlib
import os
from datetime import datetime
from pathlib import Path

from src.common.config import load_league_config

_CFG = load_league_config()
KEEP_ARCHIVES = int(_CFG.get("keepArchives", 24))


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
