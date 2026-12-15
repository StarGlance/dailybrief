import email.utils
import html as html_lib
import re
import xml.etree.ElementTree as ET
from typing import Any, Dict, List
from urllib.parse import urljoin

import limits
from models import Item, https_url, normalize_many

SOURCE = "rss"
MAX_DEPTH = 64
IMG_RE = re.compile(r"<img[^>]+src=[\"']([^\"']+)", re.I)
DTD_RE = re.compile(r"<!\s*(DOCTYPE|ENTITY)\b", re.IGNORECASE)

def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()

def _text(node: ET.Element, names: List[str]) -> str:
    for child in list(node):
        if _local(child.tag) in names and child.text:
            return child.text.strip()
    return ""

def _date(value: str) -> str:
    if not value:
        return ""
    try:
        return email.utils.parsedate_to_datetime(value).isoformat()
    except (TypeError, ValueError):
        return value

def _first_image(value: str) -> str:
    match = IMG_RE.search(html_lib.unescape(value or ""))
    return match.group(1).strip() if match else ""

def _image_url(node: ET.Element, base_url: str) -> str:
    for child in node.iter():
        tag = _local(child.tag)
        if tag in ("enclosure", "content", "thumbnail", "image", "link"):
            url = child.attrib.get("url") or child.attrib.get("href") or ""
            mime = (child.attrib.get("type") or "").lower()
            medium = (child.attrib.get("medium") or "").lower()
            rel = (child.attrib.get("rel") or "").lower()
            if url and (
                mime.startswith("image/")
                or medium == "image"
                or tag in ("thumbnail", "image")
                or (tag == "link" and rel in ("enclosure", "image"))
            ):
                return urljoin(base_url, url)
        if tag in ("description", "summary", "encoded", "content") and child.text:
            found = _first_image(child.text)
            if found:
                return urljoin(base_url, found)
    return ""

def _depth_ok(root: ET.Element, limit: int = MAX_DEPTH) -> bool:
    stack = [(root, 1)]
    while stack:
        node, depth = stack.pop()
        if depth > limit:
            return False
        stack.extend((child, depth + 1) for child in list(node))
    return True

def _feed_avatar_url(raw: str, base_url: str) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    joined = urljoin(base_url, text) if base_url else text
    return https_url(joined)

def _avatar_from_node(node: ET.Element, base_url: str) -> str:
    tag = _local(node.tag)
    if tag in ("item", "entry"):
        return ""
    if tag in ("icon", "logo"):
        raw = (node.text or "").strip() or node.attrib.get("href") or node.attrib.get("url") or ""
        found = _feed_avatar_url(raw, base_url)
        if found:
            return found
    if tag == "image":
        for child in node.iter():
            if _local(child.tag) == "url":
                raw = (child.text or "").strip() or child.attrib.get("href") or child.attrib.get("url") or ""
                found = _feed_avatar_url(raw, base_url)
                if found:
                    return found
    for child in list(node):
        found = _avatar_from_node(child, base_url)
        if found:
            return found
    return ""

def feed_avatar(text: str, base_url: str = "") -> str:
    try:
        body = str(text or "")
        if not body or not validate_feed(body):
            return ""
        root = ET.fromstring(body)
        container = root
        for node in root.iter():
            if _local(node.tag) == "channel":
                container = node
                break
        return _avatar_from_node(container, base_url)
    except Exception:
        return ""

def validate_feed(text: str) -> bool:
    body = str(text or "")
    if DTD_RE.search(body):
        return False
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return False
    return _depth_ok(root)

def parse_rows(text: str, base_url: str = "") -> List[Dict[str, Any]]:
    root = ET.fromstring(text)
    rows: List[Dict[str, Any]] = []
    for node in root.iter():
        if _local(node.tag) not in ("item", "entry"):
            continue
        if len(rows) >= limits.RSS_ITEMS_MAX:
            break
        title = _text(node, ["title"])
        link = _text(node, ["link", "id"])
        if not link:
            for child in list(node):
                if _local(child.tag) == "link":
                    link = child.attrib.get("href", "")
                    break
        summary = _text(node, ["description", "summary", "content"])
        author = _text(node, ["author", "creator"])

        guid = _text(node, ["guid", "id"])
        published = _text(node, ["pubdate", "published", "updated", "date"])
        link = urljoin(base_url, link) if link else ""
        rows.append(
            {
                "title": title,
                "guid": guid,
                "link": link,
                "summary": summary,
                "author": author,
                "published_at": _date(published),
                "cover": _image_url(node, base_url),
            }
        )
    return rows

def parse(text: str, base_url: str, owner_id: str, name: str = "") -> List[Item]:
    items = normalize_many(parse_rows(text, base_url=base_url), SOURCE, default_author=name)
    for item in items:
        if name:
            item.author = name
        item.owner_id = owner_id
    return items
