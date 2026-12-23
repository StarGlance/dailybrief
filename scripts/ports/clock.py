"""系统时钟（默认端口实现；测试可注入 FakeClock）。"""
from __future__ import annotations

import time
from datetime import datetime


class SystemClock:
    def now(self) -> datetime:
        return datetime.now().astimezone()

    def now_iso(self) -> str:
        return self.now().replace(microsecond=0).isoformat()

    def today(self) -> str:
        return self.now().date().isoformat()

    def monotonic(self) -> float:
        return time.monotonic()


class FakeClock:
    """测试用：时间单调前进，可手动推进。"""

    def __init__(self, start: float = 1_000_000.0, iso: str = "2026-06-10T08:00:00+08:00"):
        from datetime import timedelta

        self._mono = float(start)
        self._dt = datetime.fromisoformat(iso)

    def now(self) -> datetime:
        return self._dt

    def now_iso(self) -> str:
        return self._dt.replace(microsecond=0).isoformat()

    def today(self) -> str:
        return self._dt.date().isoformat()

    def monotonic(self) -> float:
        return self._mono

    def advance(self, seconds: float) -> None:
        from datetime import timedelta

        self._mono += float(seconds)
        self._dt = self._dt + timedelta(seconds=float(seconds))

    def set_iso(self, iso: str) -> None:
        self._dt = datetime.fromisoformat(iso)