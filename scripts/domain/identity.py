"""身份、URL 与内容标识（纯函数，仅标准库；行为与 v7.0.1 models.py 一致）。"""
from __future__ import annotations

import hashlib
import re
from typing import Any, Iterable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

MAX_URL = 2048
MAX_TITLE = 160
MAX_SUMMARY = 240
MAX_NATIVE_ID = 128

SOURCE_LABELS = {"douyin_hot": "抖音热榜", "bilibili": "B站", "rss": "RSS"}
SOURCE_ORDER = ("douyin_hot", "bilibili", "rss")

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


def config_sha256(config: dict) -> str:
    """排除 onboarding 后的规范化 JSON 摘要（保留数组顺序）。"""
    import json

    body = {key: value for key, value in (config or {}).items() if key != "onboarding"}
    text = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()