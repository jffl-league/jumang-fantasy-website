"""过期备份目录与临时文件清理 CLI（`python -m src.cli cleanup`）。"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

BACKUP_DIR_NAMES = ("_backup_sync", "_backup_pbp")
STAMP_DIR_RE = re.compile(r"^\d{8}_\d{6}$")
TMP_PREFIX = "jffl-"
DEFAULT_KEEP_BACKUPS = 10
DEFAULT_BACKUP_MAX_AGE_DAYS = 7.0
DEFAULT_TMP_MAX_AGE_HOURS = 24.0

CleanupKind = Literal["backup_dir", "tmp_file", "tmp_dir"]


@dataclass(frozen=True)
class CleanupItem:
    """单个待清理或已清理的文件/目录条目。"""

    path: Path
    kind: CleanupKind
    size_bytes: int
    age_sec: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": str(self.path),
            "kind": self.kind,
            "sizeBytes": self.size_bytes,
            "ageHours": round(self.age_sec / 3600.0, 2),
        }


@dataclass(frozen=True)
class CleanupReport:
    """一次清理执行（或干跑）的汇总报告。"""

    dry_run: bool
    scanned_roots: tuple[str, ...]
    candidates: tuple[CleanupItem, ...]
    removed: tuple[CleanupItem, ...]
    errors: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        total_candidate_bytes = sum(item.size_bytes for item in self.candidates)
        total_removed_bytes = sum(item.size_bytes for item in self.removed)
        return {
            "dryRun": self.dry_run,
            "scannedRoots": list(self.scanned_roots),
            "candidateCount": len(self.candidates),
            "candidateBytes": total_candidate_bytes,
            "removedCount": len(self.removed),
            "removedBytes": total_removed_bytes,
            "errorCount": len(self.errors),
            "candidates": [item.to_dict() for item in self.candidates],
            "removed": [item.to_dict() for item in self.removed],
            "errors": list(self.errors),
        }


def _compute_entry_size(path: Path) -> int:
    """估算文件或目录字节大小（不跟随软链，忽略权限/竞态异常）。"""
    try:
        if path.is_symlink():
            return 0
        if path.is_file():
            return int(path.lstat().st_size)
        if not path.is_dir():
            return 0
    except OSError:
        return 0

    total = 0
    for dirpath, dirnames, filenames in os.walk(path, followlinks=False):
        base = Path(dirpath)
        dirnames[:] = [d for d in dirnames if not (base / d).is_symlink()]
        for fname in filenames:
            fp = base / fname
            try:
                if not fp.is_symlink():
                    total += int(fp.lstat().st_size)
            except OSError:
                continue
    return total


def _iter_backup_buckets(root: Path) -> tuple[list[Path], list[Path]]:
    """返回 (scanned_bases, buckets)，兼容根级与 <slug>/YYYYMMDD_HHMMSS 两层结构。"""
    resolved_root = root.resolve()
    bases: list[Path] = [resolved_root]
    live_release = resolved_root / ".live-release"
    if live_release.exists() and live_release.is_dir() and not live_release.is_symlink():
        norm_live = live_release.resolve()
        if norm_live not in bases:
            bases.append(norm_live)

    buckets: list[Path] = []
    seen: set[Path] = set()
    for base in bases:
        for dir_name in BACKUP_DIR_NAMES:
            broot = base / dir_name
            if not broot.exists() or not broot.is_dir() or broot.is_symlink():
                continue
            try:
                children = sorted(broot.iterdir(), key=lambda p: p.name)
            except OSError:
                continue
            has_direct_stamp = False
            for child in children:
                if child.is_symlink() or not child.is_dir():
                    continue
                if STAMP_DIR_RE.match(child.name):
                    has_direct_stamp = True
                    continue
                # 检查二级联赛 slug 子目录（如 _backup_sync/elite/YYYYMMDD_HHMMSS）
                try:
                    nested = any(
                        not p.is_symlink() and p.is_dir() and STAMP_DIR_RE.match(p.name)
                        for p in child.iterdir()
                    )
                except OSError:
                    nested = False
                if nested and child not in seen:
                    seen.add(child)
                    buckets.append(child)
            if has_direct_stamp and broot not in seen:
                seen.add(broot)
                buckets.append(broot)
    return bases, buckets


def select_expired_backups(
    root: Path,
    *,
    keep_latest: int = DEFAULT_KEEP_BACKUPS,
    max_age_days: float = DEFAULT_BACKUP_MAX_AGE_DAYS,
    now_ts: float | None = None,
) -> list[CleanupItem]:
    """纯筛选：每个备份桶保留最新 keep_latest 份，超出且达到 max_age_days 的旧目录入选。"""
    ref_ts = time.time() if now_ts is None else float(now_ts)
    keep_n = max(0, int(keep_latest))
    min_age_sec = max(0.0, float(max_age_days)) * 86400.0
    _, buckets = _iter_backup_buckets(root)

    selected: list[CleanupItem] = []
    for bucket in buckets:
        entries: list[tuple[str, float, Path]] = []
        try:
            children = list(bucket.iterdir())
        except OSError:
            continue
        for child in children:
            if child.is_symlink() or not child.is_dir():
                continue
            if not STAMP_DIR_RE.match(child.name):
                continue
            try:
                mtime = float(child.lstat().st_mtime)
            except OSError:
                continue
            entries.append((child.name, mtime, child))

        entries.sort(key=lambda item: (item[0], item[1]), reverse=True)
        for _, mtime, path in entries[keep_n:]:
            age_sec = max(0.0, ref_ts - mtime)
            if max_age_days <= 0 or age_sec >= min_age_sec:
                selected.append(
                    CleanupItem(
                        path=path,
                        kind="backup_dir",
                        size_bytes=_compute_entry_size(path),
                        age_sec=age_sec,
                    )
                )
    return selected


def select_expired_tmp_entries(
    tmp_dir: Path,
    *,
    prefix: str = TMP_PREFIX,
    max_age_hours: float = DEFAULT_TMP_MAX_AGE_HOURS,
    now_ts: float | None = None,
) -> list[CleanupItem]:
    """纯筛选：仅匹配 tmp_dir 直接子项中以 prefix 开头、非软链且超过年龄阈值的条目。"""
    if not tmp_dir.exists() or not tmp_dir.is_dir():
        return []
    ref_ts = time.time() if now_ts is None else float(now_ts)
    min_age_sec = max(0.0, float(max_age_hours)) * 3600.0

    selected: list[CleanupItem] = []
    try:
        children = sorted(tmp_dir.iterdir(), key=lambda p: p.name)
    except OSError:
        return []

    for entry in children:
        if entry.is_symlink() or not entry.name.startswith(prefix):
            continue
        try:
            st = entry.lstat()
        except OSError:
            continue
        age_sec = max(0.0, ref_ts - float(st.st_mtime))
        if age_sec < min_age_sec:
            continue
        kind: CleanupKind = "tmp_dir" if entry.is_dir() else "tmp_file"
        selected.append(
            CleanupItem(
                path=entry,
                kind=kind,
                size_bytes=_compute_entry_size(entry),
                age_sec=age_sec,
            )
        )
    return selected


def run_cleanup(
    root: Path,
    *,
    keep_backups: int = DEFAULT_KEEP_BACKUPS,
    max_age_days: float = DEFAULT_BACKUP_MAX_AGE_DAYS,
    clean_tmp: bool = False,
    tmp_dir: Path | None = None,
    tmp_age_hours: float = DEFAULT_TMP_MAX_AGE_HOURS,
    dry_run: bool = False,
    now_ts: float | None = None,
) -> CleanupReport:
    """执行过期备份与可选临时文件清理（支持 dry_run）。"""
    bases, _ = _iter_backup_buckets(root)
    scanned: list[str] = [str(p) for p in bases]
    candidates: list[CleanupItem] = select_expired_backups(
        root,
        keep_latest=keep_backups,
        max_age_days=max_age_days,
        now_ts=now_ts,
    )
    if clean_tmp:
        target_tmp = tmp_dir if tmp_dir is not None else Path(tempfile.gettempdir())
        scanned.append(str(target_tmp))
        candidates.extend(
            select_expired_tmp_entries(
                target_tmp,
                prefix=TMP_PREFIX,
                max_age_hours=tmp_age_hours,
                now_ts=now_ts,
            )
        )

    if dry_run:
        return CleanupReport(
            dry_run=True,
            scanned_roots=tuple(scanned),
            candidates=tuple(candidates),
            removed=(),
            errors=(),
        )

    removed: list[CleanupItem] = []
    errors: list[str] = []
    for item in candidates:
        try:
            if item.kind in ("backup_dir", "tmp_dir"):
                shutil.rmtree(item.path)
            else:
                item.path.unlink(missing_ok=True)
            removed.append(item)
        except OSError as exc:
            errors.append(f"{item.path}: {exc}")

    return CleanupReport(
        dry_run=False,
        scanned_roots=tuple(scanned),
        candidates=tuple(candidates),
        removed=tuple(removed),
        errors=tuple(errors),
    )


def _fmt_bytes(num: int) -> str:
    if num < 1024:
        return f"{num} B"
    if num < 1024 * 1024:
        return f"{num / 1024:.1f} KB"
    return f"{num / (1024 * 1024):.2f} MB"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.cli cleanup",
        description="清理过期时间戳备份目录（_backup_sync / _backup_pbp）与 /tmp/jffl-* 临时文件",
    )
    parser.add_argument("--root", default=".", help="工作区根目录（默认当前目录）")
    parser.add_argument(
        "--keep-backups",
        type=int,
        default=DEFAULT_KEEP_BACKUPS,
        help=f"每个备份桶至少保留的最新份数（默认 {DEFAULT_KEEP_BACKUPS}）",
    )
    parser.add_argument(
        "--max-age-days",
        type=float,
        default=DEFAULT_BACKUP_MAX_AGE_DAYS,
        help=f"超出保留份数后至少超过多少天才删除（默认 {DEFAULT_BACKUP_MAX_AGE_DAYS}）",
    )
    parser.add_argument(
        "--clean-tmp",
        action="store_true",
        help="同时清理临时目录中超过阈值的 jffl-* 文件/目录",
    )
    parser.add_argument(
        "--tmp-dir",
        default=None,
        help="临时目录路径（默认系统 tempfile.gettempdir()）",
    )
    parser.add_argument(
        "--tmp-age-hours",
        type=float,
        default=DEFAULT_TMP_MAX_AGE_HOURS,
        help=f"jffl-* 临时文件至少超过多少小时未修改才删除（默认 {DEFAULT_TMP_MAX_AGE_HOURS}）",
    )
    parser.add_argument("--dry-run", action="store_true", help="仅预览待清理项，不执行删除")
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出报告")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    report = run_cleanup(
        Path(args.root),
        keep_backups=args.keep_backups,
        max_age_days=args.max_age_days,
        clean_tmp=bool(args.clean_tmp),
        tmp_dir=Path(args.tmp_dir) if args.tmp_dir else None,
        tmp_age_hours=args.tmp_age_hours,
        dry_run=bool(args.dry_run),
    )

    if args.json:
        sys.stdout.write(json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n")
    else:
        tag = "[CLEANUP DRY-RUN]" if report.dry_run else "[CLEANUP]"
        cand_bytes = sum(i.size_bytes for i in report.candidates)
        rem_bytes = sum(i.size_bytes for i in report.removed)
        if report.dry_run:
            sys.stdout.write(
                f"{tag} 命中 {len(report.candidates)} 项（{_fmt_bytes(cand_bytes)}），未执行删除。\n"
            )
            for item in report.candidates:
                sys.stdout.write(
                    f"  - [{item.kind}] {item.path} ({_fmt_bytes(item.size_bytes)}, "
                    f"{item.age_sec / 3600.0:.1f}h)\n"
                )
        else:
            sys.stdout.write(
                f"{tag} 命中 {len(report.candidates)} 项，已清理 {len(report.removed)} 项"
                f"（释放 {_fmt_bytes(rem_bytes)}），失败 {len(report.errors)} 项。\n"
            )
            for err in report.errors:
                sys.stderr.write(f"  [ERROR] {err}\n")

    return 0 if not report.errors else 1


if __name__ == "__main__":
    sys.exit(main())
