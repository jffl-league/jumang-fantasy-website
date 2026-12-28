"""跨平台文件互斥锁单测（POSIX flock / Windows msvcrt）。"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import IO, Any

from src.common import filelock

_REPO_ROOT = Path(__file__).resolve().parents[1]
_CHILD_PROBE = (
    "import sys; from src.common import filelock; "
    "fh = open(sys.argv[1], 'a+b'); "
    "ok = filelock.try_acquire_exclusive(fh); "
    "filelock.release_lock(fh) if ok else None; "
    "fh.close(); "
    "print('1' if ok else '0')"
)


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

    def _probe_from_child_process(self, lock_path: Path) -> bool:
        result = subprocess.run(
            [sys.executable, "-c", _CHILD_PROBE, str(lock_path)],
            cwd=_REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=20,
            check=True,
        )
        return result.stdout.strip() == "1"

    def test_second_process_contention_and_release(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "cross-process.lock"
            with lock_path.open("a+b") as holder:
                self.assertTrue(filelock.try_acquire_exclusive(holder))
                self.assertFalse(self._probe_from_child_process(lock_path))
                filelock.release_lock(holder)
            self.assertTrue(self._probe_from_child_process(lock_path))

    def test_exception_path_releases_lock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "exception.lock"
            with lock_path.open("a+b") as holder, lock_path.open("a+b") as waiter:
                with self.assertRaises(RuntimeError):
                    try:
                        self.assertTrue(filelock.try_acquire_exclusive(holder))
                        raise RuntimeError("simulated sync failure")
                    finally:
                        filelock.release_lock(holder)
                self.assertTrue(filelock.try_acquire_exclusive(waiter))
                filelock.release_lock(waiter)

    def test_nonblocking_guard_prevents_duplicate_sync(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "sync-guard.lock"
            runs: list[int] = []

            def guarded_sync(fh: IO[Any]) -> bool:
                if not filelock.try_acquire_exclusive(fh):
                    return False
                try:
                    runs.append(1)
                    return True
                finally:
                    filelock.release_lock(fh)

            with lock_path.open("a+b") as holder:
                self.assertTrue(filelock.try_acquire_exclusive(holder))
                started = time.monotonic()
                with lock_path.open("a+b") as busy:
                    for _ in range(3):
                        self.assertFalse(guarded_sync(busy))
                self.assertLess(time.monotonic() - started, 2.0)
                self.assertEqual(runs, [])
                filelock.release_lock(holder)

            with lock_path.open("a+b") as free:
                self.assertTrue(guarded_sync(free))
            self.assertEqual(len(runs), 1)


if __name__ == "__main__":
    unittest.main()
