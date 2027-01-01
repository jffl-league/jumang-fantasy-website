"""离线单元测试：过期备份目录与临时文件清理 CLI（src/deploy/cleanup.py）。"""

from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from src.cli import main as cli_main
from src.deploy.cleanup import (
    run_cleanup,
    select_expired_backups,
    select_expired_tmp_entries,
)


def _touch_dir(path: Path, mtime: float, payload: bytes = b"x" * 64) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    f = path / "league.json"
    f.write_bytes(payload)
    os.utime(f, (mtime, mtime))
    os.utime(path, (mtime, mtime))
    return path


class TestCleanup(unittest.TestCase):
    def test_select_expired_backups_across_layouts_and_guards(self) -> None:
        now_ts = 1_800_000_000.0
        old_ts = now_ts - 10 * 86400.0
        fresh_ts = now_ts - 2 * 86400.0

        with tempfile.TemporaryDirectory() as tmp:
            root = (Path(tmp) / "ws").resolve()
            root.mkdir()

            # 根级 _backup_sync：3 个时间戳目录（keep_latest=1，仅老旧的超额项被选中）
            _touch_dir(root / "_backup_sync" / "20261201_010000", old_ts)
            _touch_dir(root / "_backup_sync" / "20261202_010000", fresh_ts)
            _touch_dir(root / "_backup_sync" / "20261203_010000", fresh_ts)
            # 非时间戳目录不应被触碰
            _touch_dir(root / "_backup_sync" / "manual_keep", old_ts)

            # 二级联赛 slug 子目录：_backup_sync/elite
            _touch_dir(root / "_backup_sync" / "elite" / "20261120_010000", old_ts)
            _touch_dir(root / "_backup_sync" / "elite" / "20261220_010000", old_ts)

            # _backup_pbp 与 .live-release/_backup_sync
            _touch_dir(root / "_backup_pbp" / "20261115_010000", old_ts)
            _touch_dir(root / "_backup_pbp" / "20261225_010000", old_ts)
            _touch_dir(root / ".live-release" / "_backup_sync" / "20261110_010000", old_ts)
            _touch_dir(root / ".live-release" / "_backup_sync" / "20261228_010000", old_ts)

            # 软链目录不应被选中
            outside = _touch_dir(Path(tmp) / "outside_keep", old_ts)
            link_path = root / "_backup_sync" / "20261101_010000"
            link_path.symlink_to(outside, target_is_directory=True)

            selected = select_expired_backups(
                root,
                keep_latest=1,
                max_age_days=7.0,
                now_ts=now_ts,
            )
            names = sorted(str(item.path.relative_to(root)) for item in selected)
            self.assertEqual(
                names,
                [
                    ".live-release/_backup_sync/20261110_010000",
                    "_backup_pbp/20261115_010000",
                    "_backup_sync/20261201_010000",
                    "_backup_sync/elite/20261120_010000",
                ],
            )
            self.assertTrue(all(item.kind == "backup_dir" for item in selected))
            self.assertTrue(all(item.size_bytes >= 64 for item in selected))

    def test_select_expired_tmp_entries_respects_prefix_age_and_symlinks(self) -> None:
        now_ts = 1_800_000_000.0
        old_ts = now_ts - 30 * 3600.0
        fresh_ts = now_ts - 2 * 3600.0

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp) / "fake_tmp"
            tdir.mkdir()

            old_file = tdir / "jffl-old.sh"
            old_file.write_text("echo old\n", encoding="utf-8")
            os.utime(old_file, (old_ts, old_ts))

            old_sub = _touch_dir(tdir / "jffl-work-dir", old_ts, payload=b"abc")

            fresh_file = tdir / "jffl-fresh.log"
            fresh_file.write_text("fresh\n", encoding="utf-8")
            os.utime(fresh_file, (fresh_ts, fresh_ts))

            other_file = tdir / "other-old.tmp"
            other_file.write_text("keep\n", encoding="utf-8")
            os.utime(other_file, (old_ts, old_ts))

            target = Path(tmp) / "target_keep.txt"
            target.write_text("keep\n", encoding="utf-8")
            sym = tdir / "jffl-link"
            sym.symlink_to(target)

            selected = select_expired_tmp_entries(
                tdir,
                max_age_hours=24.0,
                now_ts=now_ts,
            )
            got = {item.path: item.kind for item in selected}
            self.assertEqual(got, {old_file: "tmp_file", old_sub: "tmp_dir"})

    def test_run_cleanup_dry_run_execute_and_cli_json(self) -> None:
        now_ts = time.time()
        old_ts = now_ts - 10 * 86400.0

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ws"
            tdir = Path(tmp) / "tmp"
            root.mkdir()
            tdir.mkdir()

            old_bk = _touch_dir(root / "_backup_sync" / "20261201_000000", old_ts)
            keep_bk = _touch_dir(root / "_backup_sync" / "20261229_000000", old_ts)
            old_tmp = tdir / "jffl-temp.txt"
            old_tmp.write_text("cleanup-me\n", encoding="utf-8")
            os.utime(old_tmp, (old_ts, old_ts))

            dry = run_cleanup(
                root,
                keep_backups=1,
                max_age_days=7.0,
                clean_tmp=True,
                tmp_dir=tdir,
                tmp_age_hours=24.0,
                dry_run=True,
                now_ts=now_ts,
            )
            self.assertTrue(dry.dry_run)
            self.assertEqual(len(dry.candidates), 2)
            self.assertEqual(len(dry.removed), 0)
            self.assertTrue(old_bk.exists())
            self.assertTrue(old_tmp.exists())

            buf = StringIO()
            with redirect_stdout(buf):
                rc = cli_main(
                    [
                        "cleanup",
                        "--root",
                        str(root),
                        "--keep-backups",
                        "1",
                        "--max-age-days",
                        "7",
                        "--clean-tmp",
                        "--tmp-dir",
                        str(tdir),
                        "--tmp-age-hours",
                        "24",
                        "--json",
                    ]
                )
            self.assertEqual(rc, 0)
            data = json.loads(buf.getvalue())
            self.assertFalse(data["dryRun"])
            self.assertEqual(data["removedCount"], 2)
            self.assertEqual(data["errorCount"], 0)
            self.assertFalse(old_bk.exists())
            self.assertTrue(keep_bk.exists())
            self.assertFalse(old_tmp.exists())


if __name__ == "__main__":
    unittest.main()
