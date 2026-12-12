"""Bilibili UP source: concurrent, retried, per-person isolated."""
from __future__ import annotations

import re
import urllib.parse
from typing import Any, Dict, List, Tuple

from fetch import Fetcher, gather_people
from models import ReportSpec, SourceResult, normalize_many, parse_bilibili_mid

FIXTURE = "bilibili.ok.json"
SPACE_URL = "https://api.bilibili.com/x/space/arc/search?mid=%s&pn=1&ps=10"
MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)


def _mid(person: Dict[str, Any]) -> str:
    for key in ("id", "url", "输入"):
        mid = parse_bilibili_mid(person.get(key))
        if mid:
            return mid
    return ""


def _valid(data: Dict[str, Any]) -> bool:
    if not isinstance(data, dict):
        return False
    if "code" in data and data.get("code") != 0:
        return False
    return True


def _rows(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    payload = data.get("data") if isinstance(data.get("data"), dict) else data
    if isinstance(payload, dict):
        if isinstance(payload.get("list"), dict):
            return payload["list"].get("vlist") or []
        if isinstance(payload.get("result"), list):
            return payload["result"]
        if isinstance(payload.get("items"), list):
            return payload["items"]
    if isinstance(data.get("items"), list):
        return data["items"]
    return []


def _fetch_person(person: Dict[str, Any], fetcher: Fetcher) -> Tuple[List[Any], str, str, str, int]:
    """Return (items, mode, fetched_at, error, budget_skipped)."""
    if fetcher.expired():
        return [], "", "", "", 1
    name = str(person.get("输入") or "")
    zone = str(person.get("分区") or "关注")
    mid = _mid(person)
    if not mid:
        return [], "", "", "%s：缺少 UID 或空间链接" % (name or "B站"), 0
    url = SPACE_URL % urllib.parse.quote(mid)
    referer = "https://m.bilibili.com/space/%s" % mid
    headers = {
        "User-Agent": MOBILE_UA,
        "Referer": referer,
        "Origin": "https://m.bilibili.com",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9",
    }
    cache_key = "bilibili-%s" % re.sub(r"[^0-9A-Za-z_.-]", "_", mid or "default")[:40]
    try:
        fetched = fetcher.with_retry(
            lambda: fetcher.get_json(
                url,
                FIXTURE,
                "bilibili",
                validator=_valid,
                headers=headers,
                cache_key=cache_key,
                inbox_subject=mid or name,
            ),
            attempts=3,
            base=1.0,
        )
    except Exception as exc:
        return [], "", "", "%s：%s" % (name or "B站", str(exc)[:160]), 0
    rows = _rows(fetched.data or {})
    items = normalize_many(rows[:10], "bilibili", zone, default_author=name)
    for item in items:
        if not item.author:
            item.author = name
        # Identity, not display name: two follows may share a name.
        item.owner_id = mid
    return items, fetched.mode, fetched.fetched_at, "", 0


def fetch(spec: ReportSpec, config: Dict[str, Any], fetcher: Fetcher) -> SourceResult:
    people = [
        person
        for person in (config.get("people") or [])
        if person.get("平台") == "bilibili" and person.get("启用", True)
    ]
    return gather_people("bilibili", people, lambda person: _fetch_person(person, fetcher), unit="关注")
