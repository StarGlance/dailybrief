"""B 站公开接口来源适配器：只负责请求形状与解析（网络经 ports.http.HttpClient）。"""
from __future__ import annotations

import urllib.parse
from typing import Any, Dict, List

from domain.models import Item, https_url, normalize_many, safe_url
from ports.http import HttpError
from shared import constants as limits

SOURCE = "bilibili"
SPACE_URL = "https://api.bilibili.com/x/space/arc/search?mid=%s&pn=1&ps=10"
INFO_URL = "https://api.bilibili.com/x/space/acc/info?mid=%s"
MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)
THUMB_SUFFIX = {"cover": "@480w_270h_1e_1c.jpg", "avatar": "@96w_96h_1e_1c.jpg"}


def _is_hdslb_host(host: str) -> bool:
    return host == "hdslb.com" or host.endswith(".hdslb.com")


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
    if not _is_hdslb_host(host):
        return text
    if parts.query or parts.fragment or "@" in parts.path:
        return text
    if not parts.path.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
        return text
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path + suffix, "", ""))


def fallback_urls(url: str) -> List[str]:
    """缩略图地址优先，失败时可回退到去掉缩略图后缀的原图；非 hdslb 原样返回。"""
    text = str(url or "").strip()
    if not text:
        return []
    try:
        parts = urllib.parse.urlsplit(text)
    except ValueError:
        return [text]
    host = (parts.hostname or "").lower()
    if not _is_hdslb_host(host):
        return [text]
    for suffix in THUMB_SUFFIX.values():
        if parts.path.endswith(suffix):
            original_path = parts.path[: -len(suffix)]
            if original_path:
                return [text, urllib.parse.urlunsplit((parts.scheme, parts.netloc, original_path, parts.query, parts.fragment))]
    return [text]


def build_url(mid: str) -> str:
    return SPACE_URL % urllib.parse.quote(str(mid))


def build_avatar_url(mid: str) -> str:
    return INFO_URL % urllib.parse.quote(str(mid))


def headers(mid: str) -> Dict[str, str]:
    return {
        "User-Agent": MOBILE_UA,
        "Referer": "https://m.bilibili.com/space/%s" % mid,
        "Origin": "https://m.bilibili.com",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9",
    }


def cover_headers(url: str) -> Dict[str, str]:
    result = {"Accept": "image/avif,image/webp,image/jpeg,image/png,image/*;q=0.8"}
    try:
        host = (urllib.parse.urlsplit(str(url or "")).hostname or "").lower()
    except ValueError:
        host = ""
    if _is_hdslb_host(host):
        result["Referer"] = "https://www.bilibili.com/"
    return result


def valid(data: Any) -> bool:
    if not isinstance(data, dict) or data.get("code") != 0:
        return False
    payload = data.get("data")
    listing = payload.get("list") if isinstance(payload, dict) else None
    videos = listing.get("vlist") if isinstance(listing, dict) else None
    return isinstance(videos, list) and all(isinstance(row, dict) for row in videos)


def rows(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    if not isinstance(data, dict):
        return []
    payload = data.get("data")
    if not isinstance(payload, dict):
        return []
    listing = payload.get("list")
    if not isinstance(listing, dict):
        return []
    videos = listing.get("vlist")
    return list(videos) if isinstance(videos, list) else []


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
    for row in rows(data):
        if not isinstance(row, dict):
            continue
        owner = row.get("owner") if isinstance(row.get("owner"), dict) else {}
        for candidate in (row.get("face"), owner.get("face")):
            url = https_url(candidate)
            if url:
                return url
    return ""


def parse(data: Dict[str, Any], mid: str, name: str = "") -> List[Item]:
    items = normalize_many(rows(data)[: limits.BILIBILI_ITEMS_PER_PERSON], SOURCE, default_author=name)
    for item in items:
        if not item.author:
            item.author = name
        item.owner_id = str(mid)
        item.cover = https_url(thumbnail_url(item.cover, "cover"))
    return items


def fetch_person(person: Dict[str, str], http: Any, *, deadline: float) -> Dict[str, Any]:
    """抓取单个 UP 主：items + 尽力而为的头像；失败抛出网络层错误，由调用方记录。"""
    from domain.models import item_to_wire

    mid = str(person.get("uid") or "")
    name = str(person.get("name") or "")
    response = http.get(build_url(mid), headers=headers(mid), timeout=limits.REQUEST_TIMEOUT, max_bytes=limits.MAX_JSON_BYTES, deadline=deadline)
    data = response.json()
    if not valid(data):
        message = data.get("message") if isinstance(data, dict) else ""
        raise HttpError("B 站接口返回错误：%s（code=%s）" % (message or "未知错误", data.get("code") if isinstance(data, dict) else "?"))
    items = parse(data, mid, name)
    avatar = ""
    try:
        info = http.get(build_avatar_url(mid), headers=headers(mid), timeout=min(limits.REQUEST_TIMEOUT, 6.0), max_bytes=limits.MAX_JSON_BYTES, deadline=deadline).json()
        avatar = avatar_url(info)
    except Exception:
        avatar = ""
    if not avatar:
        avatar = avatar_url(data)
    if avatar:
        avatar = https_url(thumbnail_url(avatar, "avatar"))
    return {
        "source": SOURCE,
        "key": "bilibili:%s" % mid,
        "name": name or ("UP %s" % mid),
        "items": [item_to_wire(item) for item in items],
        "avatar_url": safe_url(avatar) if avatar.startswith("https://") else "",
    }