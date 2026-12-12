"""Source registry."""
from __future__ import annotations

from typing import Any, Dict, List

from . import bilibili, douyin_hot, rss

SOURCES = {
    "douyin_hot": douyin_hot,
    "bilibili": bilibili,
    "rss": rss,
}


def enabled_sources(config: Dict[str, Any]) -> List[str]:
    configured = config.get("sources") or {}
    return [name for name in ("douyin_hot", "bilibili", "rss") if configured.get(name, True) and name in SOURCES]
