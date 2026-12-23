"""Item 模型、文本清洗、URL 安全与标准化（纯函数，仅标准库）。"""
from __future__ import annotations

import html as html_lib
import re
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List
from urllib.parse import urlsplit

from domain.identity import (
    MAX_NATIVE_ID,
    MAX_SUMMARY,
    MAX_TITLE,
    MAX_URL,
    SOURCE_LABELS,
    stable_id,
)
from shared.time import iso_from_timestamp, now_iso

_TAG_RE = re.compile(r"<[^>]+>")
_INVISIBLE_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")
_SPACE_RE = re.compile(r"\s+")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


def clean_text(value: Any, limit: int = MAX_SUMMARY) -> str:
    text = html_lib.unescape(str(value or ""))
    text = _TAG_RE.sub(" ", text)
    text = _INVISIBLE_RE.sub("", text)
    text = text.replace("\u00a0", " ")
    text = _SPACE_RE.sub(" ", text).strip()
    if len(text) > limit:
        text = text[: max(0, limit - 1)].rstrip() + "…"
    return text


def safe_url(value: Any) -> str:
    text = str(value or "").strip()
    if not text or len(text) > MAX_URL or _CONTROL_RE.search(text):
        return ""
    if text.startswith("//"):
        text = "https:" + text
    try:
        parsed = urlsplit(text)
    except ValueError:
        return ""
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return ""
    if parsed.username or parsed.password:
        return ""
    return text


def https_url(value: Any) -> str:
    text = str(value or "").strip()
    if text.startswith("//"):
        text = "https:" + text
    elif text.lower().startswith("http://"):
        text = "https://" + text[7:]
    safe = safe_url(text)
    if not safe:
        return ""
    try:
        scheme = urlsplit(safe).scheme.lower()
    except ValueError:
        return ""
    return safe if scheme == "https" else ""


@dataclass
class Item:
    id: str
    source: str
    title: str
    url: str = ""
    native_id: str = ""
    owner_id: str = ""
    author: str = ""
    published_at: str = ""
    summary: str = ""
    cover_file: str = ""
    cover: str = ""
    is_new: bool = False
    hide_cover: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "source": self.source,
            "native_id": self.native_id,
            "owner_id": self.owner_id,
            "title": self.title,
            "url": self.url,
            "author": self.author,
            "published_at": self.published_at,
            "summary": self.summary,
            "cover_file": self.cover_file,
        }

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "Item":
        data = raw if isinstance(raw, dict) else {}
        return cls(
            id=str(data.get("id") or ""),
            source=str(data.get("source") or ""),
            title=str(data.get("title") or ""),
            url=safe_url(data.get("url") or ""),
            native_id=str(data.get("native_id") or ""),
            owner_id=str(data.get("owner_id") or ""),
            author=str(data.get("author") or ""),
            published_at=str(data.get("published_at") or ""),
            summary=str(data.get("summary") or ""),
            cover_file=str(data.get("cover_file") or ""),
        )


def _pick(raw: Dict[str, Any], keys: Iterable[str], default: Any = "") -> Any:
    for key in keys:
        if key in raw and raw[key] not in (None, ""):
            return raw[key]
    return default


def strip_controls(value: Any) -> str:
    return _CONTROL_RE.sub("", str(value or ""))


def normalize_item(raw: Dict[str, Any], source: str, default_author: str = "") -> Item:
    title = clean_text(_pick(raw, ("title", "word", "name")), MAX_TITLE)
    native_id = strip_controls(_pick(raw, ("id", "bvid", "sentence_id", "guid", "vid")) or "").strip()[:MAX_NATIVE_ID]
    url = safe_url(_pick(raw, ("url", "link", "href")))
    if not url and source == "bilibili" and raw.get("bvid"):
        url = safe_url("https://www.bilibili.com/video/%s" % raw["bvid"])
    author = clean_text(_pick(raw, ("author", "up_name", "owner"), default_author), 80)
    published = iso_from_timestamp(_pick(raw, ("published_at", "pubdate", "published", "date", "pubDate", "created", "ctime")))
    if not published and source == "douyin_hot":
        published = now_iso()
    summary = clean_text(_pick(raw, ("summary", "desc", "description", "content")), MAX_SUMMARY)
    cover = safe_url(_pick(raw, ("cover", "pic", "image")))
    return Item(
        id=stable_id(source, native_id, url, title, summary),
        source=source,
        title=title or "（无标题）",
        url=url,
        native_id=native_id,
        author=author,
        published_at=published,
        summary=summary,
        cover=cover,
    )


def normalize_many(raw_items: Iterable[Any], source: str, default_author: str = "") -> List[Item]:
    items: List[Item] = []
    seen = set()
    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        item = normalize_item(raw, source, default_author=default_author)
        if item.id in seen:
            continue
        seen.add(item.id)
        items.append(item)
    return items


def source_label(source: str) -> str:
    return SOURCE_LABELS.get(source, source or "来源")


def item_to_wire(item: Item) -> Dict[str, Any]:
    """web-read.json 中的条目表示：规范化字段 + 远端封面 URL。"""
    row = item.to_dict()
    row.pop("cover_file", None)
    row["cover"] = item.cover
    return row


def item_from_wire(raw: Dict[str, Any]) -> Item:
    data = raw if isinstance(raw, dict) else {}
    return Item(
        id=str(data.get("id") or ""),
        source=str(data.get("source") or ""),
        title=str(data.get("title") or ""),
        url=safe_url(data.get("url") or ""),
        native_id=str(data.get("native_id") or ""),
        owner_id=str(data.get("owner_id") or ""),
        author=str(data.get("author") or ""),
        published_at=str(data.get("published_at") or ""),
        summary=str(data.get("summary") or ""),
        cover_file=str(data.get("cover_file") or ""),
        cover=str(data.get("cover") or ""),
    )