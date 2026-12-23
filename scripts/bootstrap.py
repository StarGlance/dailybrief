"""组合根（composition root）：把适配器装配成命令可用的服务集合。"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from adapters import atomic_fs, commit_journal, images_pillow
from adapters.http_urllib3 import Urllib3HttpClient
from adapters.json_repository import JsonRepository
from adapters.lock_filelock import LockFactory
from adapters.staging_store import StagingStore
from adapters.sources import bilibili, douyin, rss
from ports.clock import SystemClock
from shared import paths


@dataclass
class AppContext:
    base: Path
    repo: JsonRepository
    staging: StagingStore
    clock: Any
    lock_factory: LockFactory
    http_factory: Callable[[], Any]
    media: Any
    sources: Any = None
    journal: Any = None
    atomic: Any = None

    def lock(self, timeout: float = 20.0):
        return self.lock_factory.lock(timeout=timeout)

    def http(self) -> Any:
        return self.http_factory()


class SourceModules:
    """来源适配器集合：由组合根注入用例，用例层不直接 import adapters。"""

    def __init__(self, bilibili_mod: Any, douyin_mod: Any, rss_mod: Any):
        self.bilibili = bilibili_mod
        self.douyin = douyin_mod
        self.rss = rss_mod


def build_app(base: Optional[Path] = None) -> AppContext:
    root = paths.root(base)
    clock = SystemClock()
    return AppContext(
        base=root,
        repo=JsonRepository(root),
        staging=StagingStore(root),
        clock=clock,
        lock_factory=LockFactory(root),
        http_factory=lambda: Urllib3HttpClient(clock=clock),
        media=images_pillow,
        sources=SourceModules(bilibili, douyin, rss),
        journal=commit_journal,
        atomic=atomic_fs,
    )