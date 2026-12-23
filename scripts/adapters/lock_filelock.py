"""文件锁适配器：filelock 跨平台文件锁（写操作串行化）。"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from filelock import FileLock as _FileLock
from filelock import Timeout as _FileLockTimeout

from domain.errors import BusyError
from shared import paths


class FileLockAdapter:
    def __init__(self, path: Optional[Path] = None, timeout: float = 20.0):
        self.path = Path(path) if path is not None else paths.lock_path()
        self.timeout = float(timeout)
        self._lock: Optional[_FileLock] = None

    def acquire(self, timeout: Optional[float] = None) -> "FileLockAdapter":
        wait = self.timeout if timeout is None else float(timeout)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock = _FileLock(str(self.path), timeout=max(0.0, wait), poll_interval=0.05)
        try:
            lock.acquire(timeout=max(0.0, wait))
        except _FileLockTimeout as exc:
            raise BusyError("另一个任务正在运行，请稍后再试") from exc
        self._lock = lock
        return self

    def release(self) -> None:
        lock = self._lock
        self._lock = None
        if lock is not None:
            try:
                lock.release()
            except Exception:
                pass

    def __enter__(self) -> "FileLockAdapter":
        return self.acquire()

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.release()
        return False


class LockFactory:
    """按需创建指向项目根 .dailybrief.lock 的锁（端口实现）。"""

    def __init__(self, base: Optional[Path] = None):
        self.base = base

    def lock(self, timeout: float = 20.0) -> FileLockAdapter:
        return FileLockAdapter(paths.lock_path(self.base), timeout=timeout)