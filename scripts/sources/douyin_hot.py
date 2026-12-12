"""Douyin hot list source."""
from __future__ import annotations

from typing import Any, Dict
from urllib.parse import quote

from fetch import Fetcher
from models import DEGRADED_MODES, ReportSpec, SourceResult, normalize_many, now_iso

HOT_URL = "https://www.iesdouyin.com/web/api/v2/hotsearch/billboard/word/"
FIXTURE = "douyin_hot.ok.json"


def _valid(data: Dict[str, Any]) -> bool:
    if not isinstance(data, dict):
        return False
    if "status_code" in data and data.get("status_code") != 0:
        return False
    return isinstance(data.get("word_list") or data.get("data") or data.get("items"), list)


def fetch(spec: ReportSpec, config: Dict[str, Any], fetcher: Fetcher) -> SourceResult:
    try:
        fetched = fetcher.with_retry(
            lambda: fetcher.get_json(HOT_URL, FIXTURE, "douyin_hot", validator=_valid),
            attempts=2,
            base=0.6,
        )
        data = fetched.data or {}
        rows = data.get("data") or data.get("items") or data.get("word_list") or []
        if isinstance(rows, dict):
            rows = rows.get("list") or []
        items = normalize_many(rows[:30], "douyin_hot", "热榜")
        # The live endpoint returns words without links; synthesize a search link.
        for item in items:
            if not item.url and item.title:
                item.url = "https://www.douyin.com/search/%s" % quote(item.title)
        return SourceResult(
            source="douyin_hot",
            ok=True,
            items=items,
            checked_at=now_iso(),
            degraded=fetched.mode in DEGRADED_MODES,
            mode=fetched.mode,
            fetched_at=fetched.fetched_at,
        )
    except Exception as exc:
        return SourceResult(
            source="douyin_hot",
            ok=False,
            items=[],
            error=str(exc)[:300],
            checked_at=now_iso(),
            degraded=True,
            mode="unknown",
        )
