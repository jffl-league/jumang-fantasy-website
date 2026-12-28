"""跨平台文件互斥锁单测（POSIX flock / Windows msvcrt）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.common import filelock


class FileLockTests(unittest.TestCase):
    def test_acquire_release_and_contention(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "sync.lock"
            first = lock_path.open("a+b")
            second = lock_path.open("a+b")
            try:
                self.assertTrue(filelock.try_acquire_exclusive(first))
                self.assertFalse(filelock.try_acquire_exclusive(second))
                filelock.release_lock(first)
                self.assertTrue(filelock.try_acquire_exclusive(second))
            finally:
                filelock.release_lock(second)
                first.close()
                second.close()
            third = lock_path.open("a+b")
            try:
                self.assertTrue(filelock.try_acquire_exclusive(third))
                filelock.release_lock(third)
            finally:
                third.close()

    def test_text_mode_and_release_without_lock_is_safe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "scheduler.lock"
            with lock_path.open("a+", encoding="utf-8") as fh:
                self.assertTrue(filelock.try_acquire_exclusive(fh))
                filelock.release_lock(fh)
                filelock.release_lock(fh)  # 重复释放静默
                self.assertTrue(filelock.try_acquire_exclusive(fh))
                filelock.release_lock(fh)


if __name__ == "__main__":
    unittest.main()
