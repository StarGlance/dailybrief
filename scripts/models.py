"""Data contracts shared by sources, store, compose, and render."""
from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

MAX_URL = 2048
MAX_TITLE = 160
MAX_SUMMARY = 240

SOURCE_LABELS = {"douyin_hot": "抖音热榜", "bilibili": "B站", "rss": "RSS"}
DEGRADED_MODES = {"cache", "stale-cache", "offline", "inbox"}


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def parse_iso_strict(value: str) -> datetime:
    text = str(value or "").strip()
    if not text:
        raise ValueError("时间不能为空")
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d"):
            try:
                dt = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
        else:
            raise ValueError("无法解析时间：%s" % text[:40])
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def parse_iso(value: str) -> datetime:
    """Lenient parser for display/filter paths; never use it to validate input."""
    try:
        return parse_iso_strict(value)
    except ValueError:
        return datetime.now(timezone.utc)


def iso_from_timestamp(value: Any) -> str:
    if value in (None, ""):
        return now_iso()
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value), timezone.utc).replace(microsecond=0).isoformat()
        except (ValueError, OSError, OverflowError):
            return now_iso()
    try:
        return parse_iso_strict(str(value)).replace(microsecond=0).isoformat()
    except ValueError:
        return ""


# Query parameters that only carry share/analytics noise; they must not
# change identity.  Matched case-insensitively, plus every utm_* key.
TRACKING_PARAMS = frozenset(
    {"from", "si", "spm_id_from", "vd_source", "share_source", "share_medium", "share_plat", "share_tag"}
)
TRACKING_PREFIXES = ("utm_",)


def normalize_url(value: Any) -> str:
    """Canonical form of a URL for identity comparison.

    Lowercases scheme/host, drops default ports, the fragment and tracking
    parameters, then sorts the remaining query keys.  Never raises.
    """
    text = str(value or "").strip()
    if not text:
        return ""
    if text.startswith("//"):
        text = "https:" + text
    try:
        parsed = urlsplit(text)
    except ValueError:
        return text
    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").lower()
    if not scheme or not host:
        return text
    try:
        port = parsed.port
    except ValueError:
        port = None
    netloc = host
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = "%s:%d" % (host, port)
    pairs = []
    for key, val in parse_qsl(parsed.query, keep_blank_values=True):
        lowered = key.lower()
        if lowered in TRACKING_PARAMS or lowered.startswith(TRACKING_PREFIXES):
            continue
        pairs.append((key, val))
    pairs.sort()
    return urlunsplit((scheme, netloc, parsed.path or "", urlencode(pairs, doseq=True), ""))


def content_key(title: str = "", summary: str = "") -> str:
    return hashlib.sha1(("%s|%s" % (title or "", summary or "")).encode("utf-8")).hexdigest()


def stable_id(
    source: str,
    native_id: str = "",
    url: str = "",
    title: str = "",
    summary: str = "",
) -> str:
    """Stable identity, in priority order: native id, URL, content, title.

    A title change must never move an id while a native id or a URL exists.
    """
    if native_id:
        seed = "%s|n|%s" % (source or "", native_id)
    elif url:
        seed = "%s|u|%s" % (source or "", normalize_url(url))
    elif summary:
        seed = "%s|c|%s" % (source or "", content_key(title, summary))
    else:
        seed = "%s|t|%s" % (source or "", title or "")
    return hashlib.sha1(seed.encode("utf-8")).hexdigest()[:16]


def parse_bilibili_mid(value: Any) -> str:
    """Extract a Bilibili UID from a bare number or a space URL.

    Only exact hosts are accepted; a substring match would let
    evil.com/space.bilibili.com/123 pass.
    """
    text = str(value or "").strip()
    if not text:
        return ""
    if text.isdigit():
        return text
    if "://" not in text:
        return ""
    try:
        parsed = urlsplit(text)
    except ValueError:
        return ""
    host = (parsed.hostname or "").lower()
    if host not in ("space.bilibili.com", "m.bilibili.com"):
        return ""
    parts = [part for part in parsed.path.split("/") if part]
    if parts and parts[0].isdigit():
        return parts[0]
    return ""


def person_identity(platform: Any, uid: Any = "", url: Any = "") -> str:
    """Stable identity of one follow, independent of its display name.

    Bilibili: the UID parsed from the stored id, the space URL, or a bare
    number.  RSS: the canonical feed URL.  Never raises: an unparseable
    follow yields "" so callers can fall back to name matching.
    """
    name = str(platform or "").strip()
    if name == "bilibili":
        return parse_bilibili_mid(uid) or parse_bilibili_mid(url)
    if name == "rss":
        for value in (url, uid):
            text = str(value or "").strip()
            if text.startswith("http://") or text.startswith("https://") or text.startswith("//"):
                return normalize_url(text)
        return ""
    return ""


_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


def _clip_native_id(value: Any, limit: int = 128) -> str:
    """Native ids are opaque: keep them verbatim minus control characters."""
    text = _CONTROL_RE.sub("", str(value or "")).strip()
    return text[:limit]


def clean_text(value: Any, limit: int = MAX_SUMMARY) -> str:
    text = str(value or "")
    text = _TAG_RE.sub(" ", text)
    text = text.replace("&nbsp;", " ")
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
    cover: str = ""
    cover_data: str = ""
    zone: str = "关注"
    fetched_at: str = field(default_factory=now_iso)
    is_new: bool = False

    def validate(self) -> List[str]:
        errors: List[str] = []
        if not self.id:
            errors.append("item.id 为空")
        if not self.source:
            errors.append("item.source 为空")
        if not self.title:
            errors.append("item.title 为空")
        if len(self.title) > MAX_TITLE + 1:
            errors.append("item.title 过长")
        if len(self.summary) > MAX_SUMMARY + 1:
            errors.append("item.summary 过长")
        if self.url and not safe_url(self.url):
            errors.append("item.url 不合法")
        try:
            parse_iso_strict(self.published_at)
        except Exception:
            errors.append("item.published_at 不是可解析时间")
        return errors

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data.pop("cover_data", None)
        return data


@dataclass
class SourceResult:
    source: str
    ok: bool
    items: List[Item] = field(default_factory=list)
    error: str = ""
    checked_at: str = field(default_factory=now_iso)
    degraded: bool = False
    mode: str = "unknown"
    fetched_at: str = ""
    skipped: int = 0
    mode_counts: Dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["items"] = [item.to_dict() for item in self.items]
        return data


@dataclass
class ReportSpec:
    kind: str = "daily"
    layout: str = "standard"
    people: List[str] = field(default_factory=list)
    zones: List[str] = field(default_factory=list)
    query: str = ""
    days: int = 7
    limit: int = 0
    offline: bool = False
    fixtures: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class Section:
    id: str
    title: str
    items: List[Item] = field(default_factory=list)
    note: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "items": [item.to_dict() for item in self.items],
            "note": self.note,
        }


@dataclass
class ViewModel:
    title: str
    subtitle: str
    date: str
    sections: List[Section] = field(default_factory=list)
    notice: str = ""
    footer: str = ""
    meta: Dict[str, Any] = field(default_factory=dict)
    statuses: List[Dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "title": self.title,
            "subtitle": self.subtitle,
            "date": self.date,
            "sections": [section.to_dict() for section in self.sections],
            "notice": self.notice,
            "footer": self.footer,
            "meta": self.meta,
            "statuses": [dict(status) for status in self.statuses],
        }


@dataclass
class Delivery:
    path: str
    archive_path: str
    size_bytes: int
    tier: str
    manifest: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def cutoff_iso(days: int) -> str:
    days = max(1, min(30, int(days or 7)))
    return (datetime.now(timezone.utc) - timedelta(days=days)).replace(microsecond=0).isoformat()


def _pick(raw: Dict[str, Any], *keys: str, default: Any = "") -> Any:
    for key in keys:
        if key in raw and raw[key] not in (None, ""):
            return raw[key]
    return default


def normalize_item(raw: Dict[str, Any], source: str, zone: str = "关注", default_author: str = "") -> Item:
    """Normalize one raw source row into a validated-shape Item."""
    title = clean_text(_pick(raw, "title", "word", "name"), MAX_TITLE)
    # Never treat link/url as a native id: the URL has its own (normalized)
    # priority and must stay replaceable when a feed rewrites its links.
    native_id = _clip_native_id(_pick(raw, "id", "bvid", "sentence_id", "guid", "vid"))
    url = safe_url(_pick(raw, "url", "link", "href"))
    if not url and source == "bilibili" and raw.get("bvid"):
        url = "https://www.bilibili.com/video/%s" % raw["bvid"]
    author = clean_text(_pick(raw, "author", "up_name", "owner", default=default_author), 80)
    published = iso_from_timestamp(
        _pick(raw, "published_at", "pubdate", "published", "date", "pubDate", "created", "ctime")
    )
    summary = clean_text(_pick(raw, "summary", "desc", "description", "content"), MAX_SUMMARY)
    cover = safe_url(_pick(raw, "cover", "pic", "image"))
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
        zone=clean_text(zone or "关注", 40),
        fetched_at=now_iso(),
    )


def normalize_many(
    raw_items: Iterable[Dict[str, Any]],
    source: str,
    zone: str = "关注",
    default_author: str = "",
) -> List[Item]:
    """Normalize a batch, dropping non-dict rows, unparseable times, and duplicates."""
    items: List[Item] = []
    seen = set()
    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        item = normalize_item(raw, source, zone, default_author=default_author)
        if not item.published_at or item.id in seen:
            continue
        seen.add(item.id)
        items.append(item)
    return items
