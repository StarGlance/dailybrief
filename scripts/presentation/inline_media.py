"""图片内联：从 database/covers/ 按预算读成 data URI（不联网、不重编码、不调整尺寸）。

v8 起图片在 grab 阶段已用 Pillow 统一归一化（480×270 封面 / 96×96 头像），
渲染侧只按字节魔数校验与预算取舍；超限或缺失的图片退化为无图/首字。
"""
from __future__ import annotations

import base64
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from presentation import composer
from shared import constants as limits


def sniff_mime(data: bytes) -> str:
    if not data:
        return ""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return ""


class _Budget:
    def __init__(self, total: int):
        self.total = int(total)
        self.used = 0

    def take(self, size: int) -> bool:
        if self.used + size > self.total:
            return False
        self.used += size
        return True


def _asset(name: str, cover_reader: Any, max_bytes: int, cache: Dict[Any, Any]) -> Optional[Tuple[str, int]]:
    key = (name, max_bytes)
    if key in cache:
        return cache[key]
    result: Optional[Tuple[str, int]] = None
    data = b""
    if name:
        try:
            data = cover_reader(name) or b""
        except Exception:
            data = b""
    if data:
        mime = sniff_mime(data)
        if mime and len(data) <= max_bytes:
            uri = "data:%s;base64,%s" % (mime, base64.b64encode(data).decode("ascii"))
            result = (uri, len(data))
    cache[key] = result
    return result


def _reader(repo_or_reader: Any):
    if hasattr(repo_or_reader, "read_cover"):
        return repo_or_reader.read_cover
    return repo_or_reader


def inline_named(
    names: List[str],
    repo: Any,
    max_bytes: int = limits.COVER_INLINE_MAX_BYTES,
    total: int = limits.PAGE_MAX_IMAGE_BYTES,
) -> Dict[str, str]:
    """按给定顺序把若干图片内联成 data URI，超出预算的丢掉（调用方退化为文字卡）。"""
    reader = _reader(repo)
    cache: Dict[Any, Any] = {}
    budget = _Budget(total)
    assets: Dict[str, str] = {}
    for name in names:
        if not name or name in assets:
            continue
        asset = _asset(name, reader, max_bytes, cache)
        if asset is None or not budget.take(asset[1]):
            continue
        assets[name] = asset[0]
    return assets


def _has_cover(repo: Any, name: str) -> bool:
    reader = _reader(repo)
    if hasattr(repo, "read_cover"):
        path_getter = getattr(repo, "cover_abs", None)
        if path_getter is not None:
            try:
                path = path_getter(name)
                return Path(path).is_file() and not Path(path).is_symlink()
            except Exception:
                return False
    try:
        return bool(reader(name))
    except Exception:
        return False


def plan_media(view: Dict[str, Any], repo: Any, covers_enabled: bool = True) -> Dict[str, Any]:
    covers: Dict[str, str] = {}
    avatars: Dict[str, str] = {}
    assets: Dict[str, str] = {}
    cache: Dict[Any, Any] = {}
    reader = _reader(repo)
    budget = _Budget(limits.PAGE_MAX_IMAGE_BYTES)
    detail_budget = _Budget(limits.DETAIL_IMAGE_MAX_BYTES)
    stats = {
        "covers": {"enabled": bool(covers_enabled), "used": 0, "skipped": 0, "skipped_page": 0, "skipped_detail": 0, "missing": 0},
        "avatars": {"used": 0, "skipped": 0, "missing": 0},
        "bytes": 0,
        "detail_bytes": 0,
        "resized": False,
    }

    def inline(name: str, max_bytes: int, pool: Optional[_Budget] = None) -> bool:
        if name in assets:
            return True
        asset = _asset(name, reader, max_bytes, cache)
        if asset is None or not (pool or budget).take(asset[1]):
            return False
        assets[name] = asset[0]
        return True

    for block in composer.iter_ordered_blocks(view):
        identity = str(block.get("identity") or "")
        if not identity or identity in avatars:
            continue
        avatar = str(block.get("avatar_file") or "")
        name = Path(avatar).name if avatar else ""
        if not name:
            continue
        if not _has_cover(repo, name):
            stats["avatars"]["missing"] += 1
            continue
        if not inline(name, limits.AVATAR_INLINE_MAX_BYTES):
            stats["avatars"]["skipped"] += 1
            continue
        avatars[identity] = name
        stats["avatars"]["used"] += 1

    if covers_enabled:
        page_ids = {item.id for item in composer.view_items(view)}
        for item in composer.view_items(view, include_detail=True):
            if item.hide_cover or item.id in covers:
                continue
            name = Path(str(item.cover_file or "")).name
            if not name:
                continue
            if not _has_cover(repo, name):
                stats["covers"]["missing"] += 1
                continue
            detail_only = item.id not in page_ids
            if detail_only:
                ok = stats["covers"]["used"] < limits.COVER_MAX_PER_PAGE and inline(name, limits.DETAIL_COVER_INLINE_MAX_BYTES, detail_budget)
            else:
                ok = stats["covers"]["used"] < limits.COVER_MAX_PER_PAGE and inline(name, limits.COVER_INLINE_MAX_BYTES)
            if not ok:
                item.hide_cover = True
                stats["covers"]["skipped"] += 1
                stats["covers"]["skipped_detail" if detail_only else "skipped_page"] += 1
                continue
            covers[item.id] = name
            stats["covers"]["used"] += 1

    stats["bytes"] = budget.used
    stats["detail_bytes"] = detail_budget.used
    return {"covers": covers, "avatars": avatars, "assets": assets, "stats": stats}