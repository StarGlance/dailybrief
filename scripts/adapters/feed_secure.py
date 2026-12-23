"""RSS/Atom 安全解析适配器：defusedxml 做安全校验，feedparser 做字段映射。

- 拒绝任何 DOCTYPE / ENTITY / 外部实体（defusedxml：forbid_dtd/forbid_entities/forbid_external）；
- 文档体积 ≤ 2 MB、XML 深度 ≤ 64、单源最多 100 条；
- 不做任何 RSS/Atom 字段名解析规则，交给 feedparser；输出仅映射为物品字典行。
"""
from __future__ import annotations

from html.parser import HTMLParser
from typing import Any, Dict, List
from urllib.parse import urljoin
from xml.etree import ElementTree as ET

import feedparser
from defusedxml import ElementTree as DefusedET
from defusedxml.common import DefusedXmlException

from domain.models import https_url, safe_url
from shared import constants as C

class _FirstImageParser(HTMLParser):
    """只提取首个 img/src；HTML 词法解析交给 CPython 成熟实现。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.url = ""

    def handle_starttag(self, tag: str, attrs: List[Any]) -> None:
        if self.url or tag.lower() != "img":
            return
        for key, value in attrs:
            if key.lower() == "src" and value:
                self.url = value.strip()
                return


class FeedError(ValueError):
    pass


def _to_bytes(raw: Any) -> bytes:
    if isinstance(raw, bytes):
        return raw
    if isinstance(raw, bytearray):
        return bytes(raw)
    if isinstance(raw, str):
        return raw.encode("utf-8")
    raise FeedError("订阅内容类型不支持")


def validate_feed(raw: Any) -> bytes:
    data = _to_bytes(raw)
    if not data:
        raise FeedError("订阅内容为空")
    if len(data) > C.RSS_MAX_DOCUMENT_BYTES:
        raise FeedError("订阅源超过大小上限（%d 字节）" % C.RSS_MAX_DOCUMENT_BYTES)
    try:
        root = DefusedET.fromstring(data, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except DefusedXmlException as exc:
        raise FeedError("订阅源包含 DTD/实体声明，已拒绝") from exc
    except Exception as exc:
        raise FeedError("订阅源不是合法的 XML：%s" % exc) from exc
    stack = [(root, 1)]
    while stack:
        node, depth = stack.pop()
        if depth > C.RSS_MAX_DEPTH:
            raise FeedError("订阅源 XML 嵌套过深（超过 %d 层）" % C.RSS_MAX_DEPTH)
        for child in list(node):
            stack.append((child, depth + 1))
    # 不让 feedparser 再次接触原始 XML：只接收 defusedxml 已验证树的
    # UTF-8 规范化结果，避免“校验一棵树、实际解析另一份字节”的双解析差异。
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _first_image(value: str) -> str:
    parser = _FirstImageParser()
    try:
        parser.feed(value or "")
        parser.close()
    except Exception:
        return ""
    return parser.url


def _published(entry: Any) -> str:
    raw = str(entry.get("published") or entry.get("updated") or "").strip()
    if not raw:
        parsed = entry.get("published_parsed") or entry.get("updated_parsed")
        if parsed:
            try:
                from datetime import datetime, timezone

                return datetime(*tuple(parsed)[:6], tzinfo=timezone.utc).isoformat()
            except Exception:
                return ""
        return ""
    import email.utils

    try:
        return email.utils.parsedate_to_datetime(raw).isoformat()
    except (TypeError, ValueError, IndexError):
        return raw


def _entry_image(entry: Any, base_url: str) -> str:
    for key in ("media_content", "media_thumbnail"):
        for row in entry.get(key) or []:
            if not isinstance(row, dict):
                continue
            url = str(row.get("url") or "").strip()
            medium = str(row.get("medium") or "").lower()
            mime = str(row.get("type") or "").lower()
            if url and (key == "media_thumbnail" or medium == "image" or mime.startswith("image/") or not medium and not mime):
                return urljoin(base_url, url)
    for link in entry.get("links") or []:
        if not isinstance(link, dict):
            continue
        rel = str(link.get("rel") or "").lower()
        mime = str(link.get("type") or "").lower()
        href = str(link.get("href") or "").strip()
        if href and rel == "enclosure" and mime.startswith("image/"):
            return urljoin(base_url, href)
    for key in ("summary", "description"):
        found = _first_image(str(entry.get(key) or ""))
        if found:
            return urljoin(base_url, found)
    for block in entry.get("content") or []:
        if isinstance(block, dict):
            found = _first_image(str(block.get("value") or ""))
            if found:
                return urljoin(base_url, found)
    return ""


def _entry_author(entry: Any) -> str:
    author = str(entry.get("author") or "").strip()
    if author:
        return author
    for detail in entry.get("authors") or []:
        if isinstance(detail, dict) and str(detail.get("name") or "").strip():
            return str(detail["name"]).strip()
    return ""


def _feed_avatar(parsed: Any, base_url: str) -> str:
    feed = parsed.get("feed") or {}
    candidates: List[str] = []
    image = feed.get("image")
    if isinstance(image, dict):
        candidates.append(str(image.get("href") or image.get("url") or ""))
    elif isinstance(image, str):
        candidates.append(image)
    for key in ("icon", "logo"):
        value = feed.get(key)
        if isinstance(value, str) and value.strip():
            candidates.append(value.strip())
    for raw in candidates:
        if not raw:
            continue
        joined = urljoin(base_url, raw) if base_url else raw
        url = https_url(safe_url(joined) or joined)
        if url:
            return url
    return ""


def parse_feed(raw: Any, base_url: str = "") -> Dict[str, Any]:
    """返回 {"rows": [{title,guid,link,summary,author,published_at,cover}], "avatar_url": str}。"""
    data = validate_feed(raw)
    parsed = feedparser.parse(data)
    entries = list(parsed.get("entries") or [])
    if not entries and parsed.get("bozo") and not parsed.get("feed"):
        raise FeedError("订阅源解析失败")
    rows: List[Dict[str, Any]] = []
    for entry in entries[: C.RSS_ITEMS_MAX]:
        link_raw = str(entry.get("link") or entry.get("id") or "").strip()
        link = urljoin(base_url, link_raw) if link_raw else ""
        summary = str(entry.get("summary") or "").strip()
        if not summary:
            for block in entry.get("content") or []:
                if isinstance(block, dict) and str(block.get("value") or "").strip():
                    summary = str(block["value"]).strip()
                    break
        rows.append(
            {
                "title": str(entry.get("title") or "").strip(),
                "guid": str(entry.get("id") or entry.get("guid") or "").strip(),
                "link": link,
                "summary": summary,
                "author": _entry_author(entry),
                "published_at": _published(entry),
                "cover": _entry_image(entry, base_url),
            }
        )
    return {"rows": rows, "avatar_url": _feed_avatar(parsed, base_url)}