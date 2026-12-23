"""Pillow 图片适配器：魔数嗅探、像素上限、等比裁剪、压到预算内且不大于原输入。"""
from __future__ import annotations

import io
import warnings

from domain.errors import MediaError
from shared import constants as C

try:  # 可选依赖：未安装 Pillow 时原样返回合规字节
    from PIL import Image, ImageOps

    _AVAILABLE = True
except Exception:  # pragma: no cover - 由环境决定
    Image = None  # type: ignore[assignment]
    ImageOps = None  # type: ignore[assignment]
    _AVAILABLE = False

_MAGIC = (
    (b"\xff\xd8\xff", "jpg"),
    (b"\x89PNG\r\n\x1a\n", "png"),
)


def available() -> bool:
    return _AVAILABLE


def sniff(data: bytes) -> str:
    if not isinstance(data, (bytes, bytearray)) or not data:
        return ""
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return ""


def _target(kind: str):
    if kind == "avatar":
        return C.AVATAR_TARGET
    return C.COVER_TARGET


def _to_rgb(image):
    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        canvas = Image.new("RGB", rgba.size, (255, 255, 255))
        canvas.paste(rgba, mask=rgba.split()[-1])
        return canvas
    if image.mode != "RGB":
        return image.convert("RGB")
    return image


def normalize(data: bytes, kind: str = "cover") -> bytes:
    """校验并重编码为预算内的缩略图。失败抛 MediaError；成功结果不大于原输入。"""
    magic = sniff(data)
    if not magic:
        raise MediaError("不支持的图片格式（只接受 jpeg/png/webp）")
    if not data or len(data) > C.COVER_MAX_BYTES:
        raise MediaError("图片超过下载上限")
    if not _AVAILABLE:
        return bytes(data)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as probe:
                width, height = probe.size
                if width <= 0 or height <= 0:
                    raise MediaError("图片尺寸不合法")
                if width * height > C.IMAGE_MAX_PIXELS:
                    raise MediaError("图片像素数超过上限（拒绝解压炸弹）")
                probe.verify()
            with Image.open(io.BytesIO(data)) as image:
                image.load()
                rgb = _to_rgb(image)
                fitted = ImageOps.fit(rgb, _target(kind), method=Image.Resampling.LANCZOS)
                buffer = io.BytesIO()
                fitted.save(buffer, format="JPEG", quality=C.IMAGE_JPEG_QUALITY, optimize=True)
                out = buffer.getvalue()
    except MediaError:
        raise
    except Exception as exc:
        raise MediaError("图片无法解析：%s" % exc) from exc
    if not out or len(out) >= len(data):
        return bytes(data)
    return out