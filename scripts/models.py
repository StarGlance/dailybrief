import hashlib
import html as html_lib
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

MAX_URL = 2048
MAX_TITLE = 160
MAX_SUMMARY = 240
MAX_NATIVE_ID = 128

SOURCE_LABELS = {"douyin_hot": "抖音热榜", "bilibili": "B站", "rss": "RSS"}

class TimeError(ValueError):
    pass

def _local_tz():
    return datetime.now().astimezone().tzinfo

def now_iso() -> str:
    return datetime.now().astimezone().replace(microsecond=0).isoformat()

def today_str() -> str:
    return datetime.now().astimezone().date().isoformat()

def parse_iso_strict(value: Any) -> datetime:
    text = str(value or "").strip()
    if not text:
        raise TimeError("时间不能为空")
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d"):
            try:
                parsed = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
        else:
            raise TimeError("无法解析时间：%s" % text[:40])
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_local_tz())
    return parsed

def safe_timestamp(value: Any) -> int:
    try:
        return int(parse_iso_strict(value).timestamp())
    except Exception:
        return 0

def iso_from_timestamp(value: Any) -> str:
    if value in (None, ""):
        return ""
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value), _local_tz()).replace(microsecond=0).isoformat()
        except (ValueError, OSError, OverflowError):
            return ""
    try:
        return parse_iso_strict(str(value)).replace(microsecond=0).isoformat()
    except TimeError:
        return ""

def local_date_of(value: Any) -> str:
    try:
        return parse_iso_strict(value).astimezone().date().isoformat()
    except TimeError:
        return ""

def shift_date(date_str: str, days: int) -> str:
    base = datetime.strptime(date_str, "%Y-%m-%d").date()
    return (base + timedelta(days=int(days))).isoformat()

def date_minus_days(days: int) -> str:
    return (datetime.now().astimezone().date() - timedelta(days=int(days))).isoformat()

def time_label(value: Any, fmt: str = "%m-%d %H:%M") -> str:
    try:
        return parse_iso_strict(value).astimezone().strftime(fmt)
    except TimeError:
        return str(value or "")[:16]

TRACKING_PARAMS = frozenset(
    {
        "from",
        "si",
        "spm_id_from",
        "vd_source",
        "share_source",
        "share_medium",
        "share_plat",
        "share_tag",
        "share_from",
        "share_token",
    }
)
TRACKING_PREFIXES = ("utm_",)

def normalize_url(value: Any) -> str:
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

def stable_id(source: str, native_id: str = "", url: str = "", title: str = "", summary: str = "") -> str:
    if native_id:
        seed = "%s|n|%s" % (source or "", native_id)
    elif url:
        seed = "%s|u|%s" % (source or "", normalize_url(url))
    elif summary:
        seed = "%s|c|%s" % (source or "", content_key(title, summary))
    else:
        seed = "%s|t|%s" % (source or "", title or "")
    return hashlib.sha1(seed.encode("utf-8")).hexdigest()[:16]

def content_fingerprint(items: Iterable[Any]) -> str:
    rows = []
    for item in items:
        rows.append("%s|%s|%s" % (getattr(item, "id", ""), getattr(item, "title", ""), getattr(item, "published_at", "")))
    rows.sort()
    return hashlib.sha1("\n".join(rows).encode("utf-8")).hexdigest()

def parse_bilibili_mid(value: Any) -> str:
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

def rss_slug(url: Any) -> str:
    try:
        host = (urlsplit(str(url or "")).hostname or "").lower()
    except ValueError:
        host = ""
    text = re.sub(r"[^a-z0-9]+", "-", host).strip("-")[:24]
    return text or "feed"

def rss_feed_key(url: Any) -> str:
    normalized = normalize_url(url)
    if not normalized:
        return ""
    return "%s-%s" % (rss_slug(normalized), hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:8])

def person_identity(platform: Any, uid: Any = "", url: Any = "") -> str:
    name = str(platform or "").strip().lower()
    if name == "bilibili":
        mid = parse_bilibili_mid(uid) or parse_bilibili_mid(url)
        return "bilibili:%s" % mid if mid else ""
    if name == "rss":
        key = rss_feed_key(url or uid)
        return "rss:%s" % key if key else ""
    return ""

def subject_dir_name(source: str, key: str) -> str:
    text = str(key or "").strip()
    if source == "douyin_hot":
        return "hot"
    if source == "bilibili":
        mid = text.split(":", 1)[-1]
        if not mid.isdigit():
            raise ValueError("B 站 UID 必须是数字：%s" % text[:40])
        return mid
    if source == "rss":
        if ":" in text:
            text = text.split(":", 1)[-1]
        if not text or any(ch in text for ch in "/\\:") or ".." in text:
            raise ValueError("RSS 目录名不合法：%s" % text[:40])
        return text
    raise ValueError("未知来源：%s" % source)

_TAG_RE = re.compile(r"<[^>]+>")
_INVISIBLE_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")
_SPACE_RE = re.compile(r"\s+")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")

def clean_text(value: Any, limit: int = MAX_SUMMARY) -> str:
    text = html_lib.unescape(str(value or ""))
    text = _TAG_RE.sub(" ", text)
    text = _INVISIBLE_RE.sub("", text)
    text = text.replace(" ", " ")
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

def normalize_item(raw: Dict[str, Any], source: str, default_author: str = "") -> Item:
    title = clean_text(_pick(raw, ("title", "word", "name")), MAX_TITLE)
    native_id = _CONTROL_RE.sub("", str(_pick(raw, ("id", "bvid", "sentence_id", "guid", "vid")) or "")).strip()[:MAX_NATIVE_ID]
    url = safe_url(_pick(raw, ("url", "link", "href")))
    if not url and source == "bilibili" and raw.get("bvid"):
        url = safe_url("https://www.bilibili.com/video/%s" % raw["bvid"])
    author = clean_text(_pick(raw, ("author", "up_name", "owner"), default_author), 80)
    published = iso_from_timestamp(
        _pick(raw, ("published_at", "pubdate", "published", "date", "pubDate", "created", "ctime"))
    )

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
