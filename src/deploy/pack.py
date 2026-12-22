"""生成腾讯云部署 zip，并校验文件完整与无凭据泄露。"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from src.common.config import REPO_ROOT
from src.common.constants import BJT
from src.common.io import sha256_file

FILES = [
    "app.js",
    "build-info.json",
    "consolation-ladder.js",
    "dual-sync.js",
    "favicon.ico",
    "fusion.js",
    "index.html",
    "league-registry.js",
    "manifest.json",
    "match-card.js",
    "pbp-chart.js",
    "playoffs.js",
    "pwa.js",
    "seat-status.js",
    "skin-classic.css",
    "skin-friend.css",
    "style.css",
    "sw.js",
    "theme.css",
    "weekly-report.js",
    "win-trend.js",
    "周报长图.png",
]

OPTIONAL_FILES = [
    "match-detail.js",
    "pbp-legacy.js",
    "pbp-svg.js",
    "standings.js",
]

DIRS = ["assets", "data"]
OPTIONAL_DIRS = ["shared", "atlas", "ops", "entries", "bundles"]

DIST_REQUIRED_FILES = [
    "index.html",
    "favicon.ico",
    "manifest.json",
    "sw.js",
    "data/league.json",
    "周报长图.png",
]
DIST_EXCLUDED_TOP_DIRS = {"_build-history"}
DIST_EXCLUDED_SUFFIXES = (".cjs", ".map")
DIST_EXCLUDED_NAMES = {".DS_Store", ".build-state.json"}

CREDENTIAL_PATTERNS = (
    b"espn_s2",
    b"ESPN_S2",
    b"ESPN_SWID",
    b"SWID=",
    b"cookie",
    b"Cookie",
    b"EDGEONE_API_TOKEN",
)
SCAN_EXTENSIONS = (".json", ".js", ".mjs", ".cjs", ".html", ".css", ".txt", ".py", ".env", ".md")


def default_out_path(root: Path, site: Path) -> Path:
    week = None
    league_path = site / "data" / "league.json"
    if league_path.is_file():
        try:
            week = json.loads(league_path.read_text(encoding="utf-8")).get("week")
        except Exception:
            week = None
    week_tag = f"W{week}" if isinstance(week, int) else "W0"
    stamp = datetime.now(BJT).strftime("%Y%m%d")
    return root / f"JFFL_{week_tag}_腾讯云部署包_{stamp}.zip"


def resolve_site_dir(root: Path, site_dir: str | Path | None = None) -> Path:
    """解析静态站点目录，默认兼容源码目录 preview-fusion/。"""
    if not site_dir:
        return root / "preview-fusion"
    candidate = Path(site_dir)
    return candidate.resolve() if candidate.is_absolute() else (root / candidate).resolve()


def is_built_dist(site: Path) -> bool:
    """判断目标目录是否为 Vite 构建产物（含 bundles/ 且无源码根 app.js）。"""
    return (site / "bundles").is_dir() and not (site / "app.js").is_file()


def _is_dist_excluded(rel_posix: str, name: str) -> bool:
    if name in DIST_EXCLUDED_NAMES or name.startswith(".build-state"):
        return True
    if rel_posix.lower().endswith(DIST_EXCLUDED_SUFFIXES):
        return True
    top = rel_posix.split("/", 1)[0]
    return top in DIST_EXCLUDED_TOP_DIRS


def collect(site: Path) -> list[str]:
    if is_built_dist(site):
        rel_dist: list[str] = []
        for root_dir, dir_names, names in os.walk(site):
            dir_names[:] = sorted(d for d in dir_names if d not in DIST_EXCLUDED_TOP_DIRS)
            for n in sorted(names):
                full = Path(root_dir) / n
                posix = full.relative_to(site).as_posix()
                if _is_dist_excluded(posix, n):
                    continue
                rel_dist.append(posix)
        return sorted(set(rel_dist))

    rel: list[str] = list(FILES)
    for opt in OPTIONAL_FILES:
        if (site / opt).is_file():
            rel.append(opt)
    for d in DIRS:
        base = site / d
        for root_dir, _, names in os.walk(base):
            for n in sorted(names):
                full = Path(root_dir) / n
                rel.append(full.relative_to(site).as_posix())
    for d in OPTIONAL_DIRS:
        base = site / d
        if not base.is_dir():
            continue
        for root_dir, _, names in os.walk(base):
            for n in sorted(names):
                full = Path(root_dir) / n
                if _is_dist_excluded(full.relative_to(site).as_posix(), n):
                    continue
                rel.append(full.relative_to(site).as_posix())
    return sorted(set(rel))


def validate_site(site: Path) -> tuple[list[str], list[str], list[str]]:
    """收集部署白名单文件并执行完整性及凭据防泄露扫描。"""
    if is_built_dist(site):
        missing = [r for r in DIST_REQUIRED_FILES if not (site / r).is_file()]
        rel = collect(site)
        if missing:
            return rel, missing, []
    else:
        rel = collect(site)
        missing = [r for r in rel if not (site / r).is_file()]
        if missing:
            return rel, missing, []

    bad: list[str] = []
    for r in rel:
        if r.lower().endswith(SCAN_EXTENSIONS):
            b = (site / r).read_bytes()
            for pat in CREDENTIAL_PATTERNS:
                if pat in b:
                    bad.append(f"{r}:{pat.decode()}")
    return rel, [], bad


def stage_site(site: Path, dest_dir: Path, rel_files: list[str]) -> int:
    """仅复制白名单内的静态文件到临时发布目录，排除构建脚本与无关文件。"""
    count = 0
    for r in rel_files:
        src_file = site / r
        dst_file = dest_dir / r
        dst_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_file, dst_file)
        count += 1
    return count


def build_zip(site: Path, out: Path, rel_files: list[str]) -> dict[str, Any]:
    """将白名单文件打包为 zip 并执行 SHA256 与 CRC 校验。"""
    if out.exists():
        out.unlink()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for r in rel_files:
            z.write(site / r, r)
    digest = sha256_file(out)
    size = out.stat().st_size
    with zipfile.ZipFile(out) as z:
        names = z.namelist()
        crc_ok = z.testzip() is None
    return {
        "entries": len(names),
        "bytes": size,
        "sha256": digest,
        "crc_ok": crc_ok,
        "out": out.name,
        "names": names,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="生成腾讯云部署包 zip")
    ap.add_argument("--root", help="项目根目录（默认脚本所在目录）")
    ap.add_argument(
        "--site-dir", help="待打包静态站点目录（相对 root 或绝对路径，默认 preview-fusion）"
    )
    ap.add_argument("--out", help="输出 zip 路径")
    args = ap.parse_args(argv)

    root = Path(args.root).resolve() if args.root else REPO_ROOT
    site = resolve_site_dir(root, args.site_dir)
    out = Path(args.out).resolve() if args.out else default_out_path(root, site)

    rel, missing, bad = validate_site(site)
    if missing:
        print("MISSING:", missing)
        sys.exit(1)
    if bad:
        print("CREDENTIAL_RISK:", bad)
        sys.exit(2)

    result = build_zip(site, out, rel)
    names = result.pop("names")
    print(json.dumps(result, ensure_ascii=False))
    for key in (
        "index.html",
        "pbp-chart.js",
        "fusion.js",
        "data/pbp-snapshot.json",
        "data/pbp-manifest.json",
        "skin-friend.css",
        "skin-classic.css",
        "周报长图.png",
    ):
        print("  ", "OK " if key in names else "MISS", key)
    return 0
