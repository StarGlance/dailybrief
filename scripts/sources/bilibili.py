import urllib.parse
from typing import Any, Dict, List

import limits
from models import Item, https_url, normalize_many

SOURCE = "bilibili"
SPACE_URL = "https://api.bilibili.com/x/space/arc/search?mid=%s&pn=1&ps=10"
INFO_URL = "https://api.bilibili.com/x/space/acc/info?mid=%s"
MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)
# B 站图床支持 @宽w_高h_1e_1c.jpg 后缀：抓取阶段就要小图，单文件内联才不会把 HTML 撑大
THUMB_SUFFIX = {"cover": "@480w_270h_1e_1c.jpg", "avatar": "@96w_96h_1e_1c.jpg"}


def thumbnail_url(url: str, kind: str) -> str:
    """把 hdslb 图床地址换成缩略图地址；非该图床或已带后缀的原样返回。"""
    text = str(url or "").strip()
    suffix = THUMB_SUFFIX.get(kind, "")
    if not text or not suffix:
        return text
    try:
        parts = urllib.parse.urlsplit(text)
    except ValueError:
        return text
    host = (parts.hostname or "").lower()
    if not (host == "hdslb.com" or host.endswith(".hdslb.com")):
        return text
    if parts.query or parts.fragment or "@" in parts.path:
        return text
    if not parts.path.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
        return text
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path + suffix, "", ""))

def build_url(mid: str) -> str:
    return SPACE_URL % urllib.parse.quote(str(mid))

def build_avatar_url(mid: str) -> str:
    return INFO_URL % urllib.parse.quote(str(mid))

def avatar_url(data: Any) -> str:
    if not isinstance(data, dict):
        return ""
    payload = data.get("data") if isinstance(data.get("data"), dict) else {}
    candidates = [payload.get("face"), data.get("face")]
    card = payload.get("card") if isinstance(payload.get("card"), dict) else {}
    candidates.append(card.get("face"))
    for candidate in candidates:
        url = https_url(candidate)
        if url:
            return url
    try:
        video_rows = rows(data)
    except Exception:
        video_rows = []
    for row in video_rows:
        if not isinstance(row, dict):
            continue
        owner = row.get("owner") if isinstance(row.get("owner"), dict) else {}
        for candidate in (row.get("face"), owner.get("face")):
            url = https_url(candidate)
            if url:
                return url
    return ""

def cover_headers(url: str) -> Dict[str, str]:
    headers = {"Accept": "image/avif,image/webp,image/jpeg,image/png,image/*;q=0.8"}
    try:
        host = (urllib.parse.urlsplit(str(url or "")).hostname or "").lower()
    except ValueError:
        host = ""
    if host == "hdslb.com" or host.endswith(".hdslb.com"):
        headers["Referer"] = "https://www.bilibili.com/"
    return headers

def headers(mid: str) -> Dict[str, str]:
    return {
        "User-Agent": MOBILE_UA,
        "Referer": "https://m.bilibili.com/space/%s" % mid,
        "Origin": "https://m.bilibili.com",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9",
    }

def valid(data: Any) -> bool:
    if not isinstance(data, dict):
        return False
    if "code" in data and data.get("code") != 0:
        return False
    return True

def rows(data: Dict[str, Any]) -> List[Dict[str, Any]]:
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

def parse(data: Dict[str, Any], mid: str, name: str = "") -> List[Item]:
    items = normalize_many(rows(data)[: limits.BILIBILI_ITEMS_PER_PERSON], SOURCE, default_author=name)
    for item in items:
        if not item.author:
            item.author = name

        item.owner_id = str(mid)
    return items
