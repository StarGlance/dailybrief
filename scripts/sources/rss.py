"""RSS/Atom source with item-level images only; concurrent and retried."""
from __future__ import annotations

import email.utils
import html as html_lib
import re
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Tuple
from urllib.parse import urljoin

from fetch import Fetcher, gather_people
from models import ReportSpec, SourceResult, normalize_many, person_identity

FIXTURE = "rss.ok.xml"
MAX_ITEMS = 100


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


IMG_RE = re.compile(r"<img[^>]+src=[\"']([^\"']+)", re.I)


def _first_image(value: str) -> str:
    match = IMG_RE.search(html_lib.unescape(value or ""))
    return match.group(1).strip() if match else ""


def _image_url(node: ET.Element, base_url: str) -> str:
    """Pick the first item-level image; never use the feed-level logo."""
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
            url = _first_image(child.text)
            if url:
                return urljoin(base_url, url)
    return ""


def _depth_ok(root: ET.Element, limit: int = 64) -> bool:
    stack = [(root, 1)]
    while stack:
        node, depth = stack.pop()
        if depth > limit:
            return False
        stack.extend((child, depth + 1) for child in list(node))
    return True


def _valid(text: str) -> bool:
    head = text[:8192].upper()
    if "<!DOCTYPE" in head or "<!ENTITY" in head:
        return False
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return False
    return _depth_ok(root)


def parse_feed(text: str, base_url: str = "") -> List[Dict[str, Any]]:
    root = ET.fromstring(text)
    rows: List[Dict[str, Any]] = []
    for node in root.iter():
        if _local(node.tag) not in ("item", "entry"):
            continue
        if len(rows) >= MAX_ITEMS:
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
        # <guid> / Atom <id>: the only identifier a feed guarantees to keep
        # when it rewrites item links.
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


def _fetch_feed(person: Dict[str, Any], fetcher: Fetcher) -> Tuple[List[Any], str, str, str, int]:
    """Return (items, mode, fetched_at, error, budget_skipped)."""
    if fetcher.expired():
        return [], "", "", "", 1
    url = str(person.get("url") or person.get("输入") or "")
    zone = str(person.get("分区") or "关注")
    owner = str(person.get("输入") or "")
    try:
        fetched = fetcher.with_retry(
            lambda: fetcher.get_text(
                url,
                FIXTURE,
                "rss",
                validator=_valid,
                cache_key="rss",
            ),
            attempts=3,
            base=0.8,
        )
    except Exception as exc:
        return [], "", "", "%s：%s" % (owner or "RSS", str(exc)[:160]), 0
    rows = parse_feed(fetched.text, base_url=url)
    items = normalize_many(rows, "rss", zone, default_author=owner)
    owner_key = person_identity("rss", "", url)
    for item in items:
        if owner:
            item.author = owner
        item.owner_id = owner_key
    return items, fetched.mode, fetched.fetched_at, "", 0


def fetch(spec: ReportSpec, config: Dict[str, Any], fetcher: Fetcher) -> SourceResult:
    people = [
        person
        for person in (config.get("people") or [])
        if person.get("平台") == "rss" and person.get("启用", True)
    ]
    return gather_people("rss", people, lambda person: _fetch_feed(person, fetcher), unit="订阅")
