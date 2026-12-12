"""Cover selection, sequential deadline, cache, and data URI embedding.

No threads: a slow image must never leave a worker behind.  The total budget is
enforced between images and by the HTTP deadline passed into safe_http.
"""
from __future__ import annotations

import base64
import hashlib
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit, urlunsplit

from paths import atomic_write_bytes, covers_dir
from safe_http import get

IMAGE_SIZES = {
    "small": (320, 60 * 1024),
    "medium": (480, 100 * 1024),
    "large": (640, 160 * 1024),
}
SIZE_ALIASES = {"小": "small", "中": "medium", "大": "large"}
TIER_BUDGET = {"economy": 900 * 1024, "standard": 1800 * 1024, "hd": 3200 * 1024}
TIER_MAX_IMAGES = {"economy": 8, "standard": 12, "hd": 16}
ALLOWED_MIME = {"image/jpeg": "jpg", "image/jpg": "jpg", "image/png": "png", "image/webp": "webp"}
TOTAL_TIMEOUT = 12.0
IMAGE_TIMEOUT = 8.0
CACHE_MAX_AGE = 30 * 24 * 3600


def _host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def _is_hdslb(host: str) -> bool:
    return host == "hdslb.com" or host.endswith(".hdslb.com")


def _image_url(raw: str, width: int) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    if text.startswith("//"):
        text = "https:" + text
    try:
        parsed = urlsplit(text)
    except ValueError:
        return ""
    if parsed.scheme not in ("http", "https"):
        return ""
    host = (parsed.hostname or "").lower()
    scheme = "https" if _is_hdslb(host) else parsed.scheme
    path = parsed.path
    if _is_hdslb(host):
        path = path.split("@", 1)[0]
        height = 200 if width <= 320 else round(width * 9 / 16)
        path = "%s@%dw_%dh_1c.jpg" % (path, width, height)
    return urlunsplit((scheme, parsed.netloc, path, parsed.query, ""))


def _cache_key(url: str, width: int) -> str:
    return hashlib.sha1(("%s|%s" % (url, width)).encode("utf-8")).hexdigest()[:24]


def _find_cached(folder: Path, key: str, cap: int = 1024 * 1024) -> Optional[Tuple[bytes, str, float]]:
    for path in folder.glob(key + ".*"):
        ext = path.suffix.lower().lstrip(".")
        expected = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}.get(ext)
        if not expected or path.is_symlink():
            continue
        try:
            stat = path.stat()
            if not path.is_file() or stat.st_size > cap:
                continue
            data = path.read_bytes()
        except OSError:
            continue
        actual = _sniff_mime(data)
        if not actual or actual != expected:
            continue
        return data, actual, stat.st_mtime
    return None


def _sniff_mime(data: bytes) -> str:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return ""


def _data_uri(data: bytes, mime: str) -> str:
    return "data:%s;base64,%s" % (mime, base64.b64encode(data).decode("ascii"))


def _load_one(
    url: str,
    width: int,
    cap: int,
    folder: Path,
    offline: bool,
    fixtures: bool,
    allow_http: bool,
    deadline: float,
) -> Tuple[Optional[bytes], str, bool, str]:
    key = _cache_key(url, width)
    cached = _find_cached(folder, key)
    if cached and (offline or time.time() - cached[2] < CACHE_MAX_AGE):
        return cached[0], cached[1], True, ""
    if fixtures:
        return None, "", False, "fixture"
    if offline:
        if cached:
            return cached[0], cached[1], True, ""
        return None, "", False, "offline"
    headers = {
        "Accept": "image/avif,image/webp,image/jpeg,image/png,image/*;q=0.8",
    }
    if _is_hdslb(_host(url)):
        headers["Referer"] = "https://www.bilibili.com/"
    try:
        response = get(
            url,
            headers=headers,
            timeout=min(IMAGE_TIMEOUT, max(0.5, deadline - time.monotonic())),
            max_bytes=cap,
            deadline=deadline,
            allow_http=allow_http,
        )
        data = response.body
        mime = (response.mime or "").lower()
        if mime not in ALLOWED_MIME:
            mime = _sniff_mime(data)
        if mime not in ALLOWED_MIME:
            return None, "", False, "非图片类型"
        folder.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(folder / ("%s.%s" % (key, ALLOWED_MIME[mime])), data)
        return data, mime, False, ""
    except Exception as exc:
        if cached:
            return cached[0], cached[1], True, ""
        return None, "", False, str(exc)[:120]


def _collect_items(view_model: Any) -> List[Any]:
    items = []
    seen = set()
    for section in view_model.sections:
        for item in section.items:
            if item.id in seen or not getattr(item, "cover", ""):
                continue
            seen.add(item.id)
            items.append(item)
    return items


def enrich(view_model: Any, fetcher: Any, config: Dict[str, Any]) -> Dict[str, Any]:
    appearance = config.get("appearance") or {}
    enabled = bool(appearance.get("images", True))
    size_key = SIZE_ALIASES.get(str(appearance.get("image_size", "large")), str(appearance.get("image_size", "large")))
    width, per_image_cap = IMAGE_SIZES.get(size_key, IMAGE_SIZES["large"])
    tier = str((config.get("content") or {}).get("size_tier", "standard"))
    max_images = TIER_MAX_IMAGES.get(tier, 12)
    budget = TIER_BUDGET.get(tier, TIER_BUDGET["standard"])
    stats: Dict[str, Any] = {
        "enabled": enabled,
        "requested": 0,
        "selected": 0,
        "loaded": 0,
        "cached": 0,
        "failed": 0,
        "dropped": 0,
        "bytes": 0,
        "size": size_key,
        "notice": "",
    }
    if not enabled or str(getattr(fetcher.spec, "layout", "")) == "list":
        return stats
    if bool(getattr(fetcher.spec, "fixtures", "")):
        return stats

    items = _collect_items(view_model)
    stats["requested"] = len(items)
    selected = items[:max_images]
    stats["selected"] = len(selected)
    dropped_for_count = max(0, len(items) - len(selected))
    urls: Dict[str, str] = {}
    for item in selected:
        url = _image_url(getattr(item, "cover", ""), width)
        if url:
            urls[url] = item.id

    results: Dict[str, Tuple[Optional[bytes], str, bool, str]] = {}
    total_deadline = time.monotonic() + TOTAL_TIMEOUT
    folders = covers_dir(fetcher.workspace)
    for url in urls:
        if time.monotonic() >= total_deadline:
            results[url] = (None, "", False, "timeout")
            continue
        results[url] = _load_one(
            url,
            width,
            per_image_cap,
            folders,
            bool(fetcher.spec.offline),
            bool(fetcher.spec.fixtures),
            bool(getattr(fetcher, "allow_http", False)),
            total_deadline,
        )

    priorities: Dict[str, int] = {}
    for section in view_model.sections:
        rank = 0 if section.id == "following" else (1 if section.id == "digest" else 2)
        for item in section.items:
            priorities.setdefault(item.id, rank)
    order = {item.id: index for index, item in enumerate(selected)}
    allocation = sorted(selected, key=lambda item: (priorities.get(item.id, 2), order.get(item.id, 0)))
    total = 0
    for item in allocation:
        url = _image_url(getattr(item, "cover", ""), width)
        data, mime, from_cache, error = results.get(url, (None, "", False, "no-url"))
        if not data or not mime:
            stats["failed"] += 1
            continue
        if total + len(data) > budget:
            stats["dropped"] += 1
            continue
        item.cover_data = _data_uri(data, mime)
        total += len(data)
        stats["loaded"] += 1
        if from_cache:
            stats["cached"] += 1
    stats["bytes"] = total
    stats["dropped"] += dropped_for_count
    if stats["failed"]:
        stats["notice"] = "部分封面未加载，已用文字卡。"
    elif stats["dropped"]:
        stats["notice"] = "为控制体积省略 %d 张封面。" % stats["dropped"]
    return stats
