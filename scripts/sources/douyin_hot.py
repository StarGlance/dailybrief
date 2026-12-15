from typing import Any, Dict, List
from urllib.parse import quote

import limits
from models import Item, normalize_many

SOURCE = "douyin_hot"
HOT_URL = "https://www.iesdouyin.com/web/api/v2/hotsearch/billboard/word/"

def valid(data: Any) -> bool:
    if not isinstance(data, dict):
        return False
    if "status_code" in data and data.get("status_code") != 0:
        return False
    return isinstance(data.get("word_list") or data.get("data") or data.get("items"), list)

def rows(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    payload = data.get("data") or data.get("items") or data.get("word_list") or []
    if isinstance(payload, dict):
        payload = payload.get("list") or []
    return [row for row in payload if isinstance(row, dict)] if isinstance(payload, list) else []

def parse(data: Dict[str, Any]) -> List[Item]:
    items = normalize_many(rows(data)[: limits.HOT_ITEMS_FETCH], SOURCE)

    for item in items:
        if not item.url and item.title:
            item.url = "https://www.douyin.com/search/%s" % quote(item.title)
    return items
