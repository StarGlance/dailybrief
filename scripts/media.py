"""图片内联：把 database/covers/ 的图片按预算压成 data URI，供单文件 HTML 内联。

单文件交付后没有 images/ 目录可引用，页面里的每张图都必须以 data URI 出现在 HTML 里。
为了不让体积失控，这里做三件事：
1. 有 Pillow 时按目标尺寸重编码（封面 480x270、头像 96x96），没有 Pillow 时原样使用；
2. 单张与整期都设原始字节预算，超限的封面退化成文字卡、头像退化成首字；
3. 同一张图（内容寻址同名）只编码一次，页面与详情共用一个 data URI。
"""
import base64
import io
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import compose
import database
import limits
import paths

try:  # Pillow 可选：没有就退回原图，靠预算兜底
    from PIL import Image as _PILImage
except Exception:  # pragma: no cover - 取决于运行环境
    _PILImage = None

def _sniff_mime(data: bytes) -> str:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return ""


def _shrink(data: bytes, mime: str, target: Tuple[int, int], max_bytes: int) -> Optional[Tuple[str, bytes]]:
    """按目标尺寸重编码；不可用或重编码后仍超限则返回 None（调用方退化为文字卡）。"""
    if _PILImage is not None:
        try:
            with _PILImage.open(io.BytesIO(data)) as image:
                image.load()
                if image.mode not in ("RGB", "L"):
                    image = image.convert("RGB")
                image.thumbnail(target, _PILImage.LANCZOS)
                buffer = io.BytesIO()
                image.save(buffer, format="JPEG", quality=74, optimize=True, progressive=True)
                shrunk = buffer.getvalue()
            if len(shrunk) <= max_bytes:
                return ("image/jpeg", shrunk)
        except Exception:
            pass
    if len(data) <= max_bytes:
        return (mime, data)
    return None


class _Budget:
    def __init__(self, total: int):
        self.total = int(total)
        self.used = 0

    def take(self, size: int) -> bool:
        if self.used + size > self.total:
            return False
        self.used += size
        return True


def _asset(name: str, base: Optional[Path], target: Tuple[int, int], max_bytes: int, cache: Dict[str, Any]) -> Optional[Tuple[str, int]]:
    if name in cache:
        return cache[name]
    result: Optional[Tuple[str, int]] = None
    try:
        data = (paths.covers_dir(base) / name).read_bytes()
    except OSError:
        data = b""
    if data:
        mime = _sniff_mime(data)
        if mime:
            shrunk = _shrink(data, mime, target, max_bytes)
            if shrunk is not None:
                uri = "data:%s;base64,%s" % (shrunk[0], base64.b64encode(shrunk[1]).decode("ascii"))
                result = (uri, len(shrunk[1]))
    cache[name] = result
    return result


def inline_named(names: List[str], base: Optional[Path] = None, target: Tuple[int, int] = limits.COVER_TARGET, max_bytes: int = limits.COVER_INLINE_MAX_BYTES, total: int = limits.PAGE_MAX_IMAGE_BYTES) -> Dict[str, str]:
    """按给定顺序把若干图片内联成 data URI，超出预算的丢掉（调用方退化为文字卡）。"""
    cache: Dict[str, Any] = {}
    budget = _Budget(total)
    assets: Dict[str, str] = {}
    for name in names:
        if not name or name in assets:
            continue
        asset = _asset(name, base, target, max_bytes, cache)
        if asset is None or not budget.take(asset[1]):
            continue
        assets[name] = asset[0]
    return assets


def plan_media(view: Dict[str, Any], base: Optional[Path] = None, covers_enabled: bool = True) -> Dict[str, Any]:
    """规划本期要内联的图片。

    返回 covers={条目 id: 文件名}、avatars={身份: 文件名}、assets={文件名: data URI}、
    stats={covers/avatars 的 used/skipped/missing 与整期 bytes}。
    """
    covers: Dict[str, str] = {}
    avatars: Dict[str, str] = {}
    assets: Dict[str, str] = {}
    cache: Dict[str, Any] = {}
    budget = _Budget(limits.PAGE_MAX_IMAGE_BYTES)
    detail_budget = _Budget(limits.DETAIL_IMAGE_MAX_BYTES)
    stats = {
        "covers": {"enabled": bool(covers_enabled), "used": 0, "skipped": 0, "skipped_page": 0, "skipped_detail": 0, "missing": 0},
        "avatars": {"used": 0, "skipped": 0, "missing": 0},
        "bytes": 0,
        "detail_bytes": 0,
        "resized": _PILImage is not None,
    }

    def inline(name: str, target: Tuple[int, int], max_bytes: int, pool: Optional[_Budget] = None) -> bool:
        if name in assets:
            return True
        asset = _asset(name, base, target, max_bytes, cache)
        if asset is None or not (pool or budget).take(asset[1]):
            return False
        assets[name] = asset[0]
        return True

    for block in compose.iter_ordered_blocks(view):
        identity = str(block.get("identity") or "")
        if not identity or identity in avatars:
            continue
        avatar = database.normalize_avatar_file(block.get("avatar_file"))
        if not avatar:
            continue
        name = Path(avatar).name
        if not (paths.covers_dir(base) / name).is_file():
            stats["avatars"]["missing"] += 1
            continue
        if not inline(name, limits.AVATAR_TARGET, limits.AVATAR_INLINE_MAX_BYTES):
            stats["avatars"]["skipped"] += 1
            continue
        avatars[identity] = name
        stats["avatars"]["used"] += 1

    if covers_enabled:
        page_ids = {item.id for item in compose.view_items(view)}
        for item in compose.view_items(view, include_detail=True):
            if item.hide_cover or item.id in covers:
                continue
            name = Path(str(item.cover_file or "")).name
            if not name:
                continue
            if not (paths.covers_dir(base) / name).is_file():
                stats["covers"]["missing"] += 1
                continue
            detail_only = item.id not in page_ids
            if detail_only:
                ok = stats["covers"]["used"] < limits.COVER_MAX_PER_PAGE and inline(name, limits.DETAIL_COVER_TARGET, limits.DETAIL_COVER_INLINE_MAX_BYTES, detail_budget)
            else:
                ok = stats["covers"]["used"] < limits.COVER_MAX_PER_PAGE and inline(name, limits.COVER_TARGET, limits.COVER_INLINE_MAX_BYTES)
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
