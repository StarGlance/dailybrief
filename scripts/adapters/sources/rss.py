"""RSS/Atom 来源适配器：安全解析统一走 adapters.feed_secure（defusedxml + feedparser）。"""
from __future__ import annotations

from typing import Any, Dict

from adapters import feed_secure
from domain.identity import rss_feed_key
from domain.models import https_url, item_to_wire, normalize_many
from shared import constants as limits

SOURCE = "rss"


def headers() -> Dict[str, str]:
    return {"Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml;q=0.9, */*;q=0.5"}


def fetch_feed(person: Dict[str, str], http: Any, *, deadline: float) -> Dict[str, Any]:
    url = str(person.get("url") or "")
    name = str(person.get("name") or "")
    key = "rss:%s" % rss_feed_key(url)
    response = http.get(url, headers=headers(), timeout=limits.REQUEST_TIMEOUT, max_bytes=limits.MAX_FEED_BYTES, deadline=deadline)
    parsed = feed_secure.parse_feed(response.body, base_url=response.url or url)
    items = normalize_many(parsed["rows"], SOURCE, default_author=name)
    for item in items:
        if name:
            item.author = name
        item.owner_id = key
        item.cover = https_url(item.cover)
    avatar = https_url(parsed.get("avatar_url") or "")
    return {
        "source": SOURCE,
        "key": key,
        "name": name or key,
        "items": [item_to_wire(item) for item in items],
        "avatar_url": avatar,
    }