"""跨平台文件互斥锁（POSIX fcntl.flock / Windows msvcrt.locking）。

供基础名单发布、自动同步与图鉴同步等模块共用，避免在业务模块中直接依赖
仅 Unix 可用的 ``fcntl`` 属性；对无法加锁的平台采取显式失败/调用方降级。
"""

from __future__ import annotations

import sys
from typing import IO, Any

_POSIX_LOCK: tuple[Any, int, int, int] | None = None
if sys.platform != "win32":  # pragma: no cover - platform branch
    try:
        import fcntl as _fcntl
    except ImportError:  # pragma: no cover - non-POSIX fallback
        _POSIX_LOCK = None
    else:
        _POSIX_LOCK = (_fcntl, _fcntl.LOCK_EX, _fcntl.LOCK_UN, _fcntl.LOCK_NB)


def _is_binary(fh: IO[Any]) -> bool:
    return "b" in str(getattr(fh, "mode", ""))


if sys.platform == "win32":  # pragma: no cover - platform branch

    def _windows_lock(fh: IO[Any], *, unlock: bool) -> bool:
        import msvcrt

        mode = msvcrt.LK_UNLCK if unlock else msvcrt.LK_NBLCK
        try:
            fh.seek(0)
            if not unlock and fh.read(1) == (b"" if _is_binary(fh) else ""):
                fh.seek(0, 2)
                fh.write(b"0" if _is_binary(fh) else "0")
                fh.flush()
            fh.seek(0)
            msvcrt.locking(fh.fileno(), mode, 1)
        except OSError:
            return False
        return True

else:  # pragma: no cover - platform branch

    def _windows_lock(fh: IO[Any], *, unlock: bool) -> bool:
        return False


def try_acquire_exclusive(fh: IO[Any]) -> bool:
    """尝试非阻塞独占锁；成功返回 True，已被占用或不可用返回 False。"""
    if _POSIX_LOCK is not None:  # pragma: no cover - POSIX branch
        module, lock_ex, _lock_un, lock_nb = _POSIX_LOCK
        try:
            module.flock(fh.fileno(), lock_ex | lock_nb)
        except (BlockingIOError, OSError):
            return False
        return True
    if sys.platform == "win32":
        return _windows_lock(fh, unlock=False)
    return False


def release_lock(fh: IO[Any]) -> None:
    """释放 ``try_acquire_exclusive`` 取得的锁；失败静默（进程退出内核会回收）。"""
    if _POSIX_LOCK is not None:  # pragma: no cover - POSIX branch
        module, _lock_ex, lock_un, _lock_nb = _POSIX_LOCK
        try:
            module.flock(fh.fileno(), lock_un)
        except OSError:
            pass
        return
    if sys.platform == "win32":
        _windows_lock(fh, unlock=True)
