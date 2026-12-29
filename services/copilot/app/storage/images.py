"""校验真实图片类型、尺寸并生成缩略图。不信任客户端后缀或 Content-Type。"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from io import BytesIO

from PIL import Image, ImageFile, UnidentifiedImageError

from app.core.exceptions import AppError

ImageFile.LOAD_TRUNCATED_IMAGES = False

_ALLOWED_FORMATS = {
    "PNG": ("png", "image/png"),
    "JPEG": ("jpg", "image/jpeg"),
    "WEBP": ("webp", "image/webp"),
}
_MAX_EDGE = 8192


@dataclass(frozen=True)
class InspectedImage:
    mime_type: str
    extension: str
    width: int
    height: int
    checksum: str
    file_size: int


def sniff_image_mime(payload: bytes) -> str | None:
    if payload.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if payload.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(payload) >= 12 and payload[:4] == b"RIFF" and payload[8:12] == b"WEBP":
        return "image/webp"
    return None


def inspect_image(payload: bytes, *, max_bytes: int, max_pixels: int) -> InspectedImage:
    if not payload:
        raise AppError("文件为空", code=40090, status_code=400)
    if len(payload) > max_bytes:
        raise AppError(f"文件超过 {max_bytes // (1024 * 1024)}MB 上传限制", code=40091, status_code=400)
    sniffed = sniff_image_mime(payload)
    if sniffed is None:
        raise AppError("仅支持 PNG、JPEG、WebP 图片", code=40090, status_code=400)
    previous_limit = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = max_pixels
    try:
        try:
            with Image.open(BytesIO(payload)) as verified:
                verified.verify()
        except Image.DecompressionBombError as exc:
            raise AppError("图片像素过多，已拒绝解码", code=40092, status_code=400) from exc
        except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
            raise AppError("不是有效的 PNG、JPEG 或 WebP 图片", code=40090, status_code=400) from exc
        try:
            with Image.open(BytesIO(payload)) as image:
                fmt = (image.format or "").upper()
                if fmt not in _ALLOWED_FORMATS:
                    raise AppError("仅支持 PNG、JPEG、WebP 图片", code=40090, status_code=400)
                extension, mime_type = _ALLOWED_FORMATS[fmt]
                if mime_type != sniffed:
                    raise AppError("文件内容与声明类型不一致", code=40090, status_code=400)
                width, height = image.size
        except Image.DecompressionBombError as exc:
            raise AppError("图片像素过多，已拒绝解码", code=40092, status_code=400) from exc
        except AppError:
            raise
        except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
            raise AppError("不是有效的 PNG、JPEG 或 WebP 图片", code=40090, status_code=400) from exc
    finally:
        Image.MAX_IMAGE_PIXELS = previous_limit
    if width < 1 or height < 1:
        raise AppError("图片尺寸无效", code=40092, status_code=400)
    if width > _MAX_EDGE or height > _MAX_EDGE:
        raise AppError(f"图片宽或高不能超过 {_MAX_EDGE} 像素", code=40092, status_code=400)
    if width * height > max_pixels:
        raise AppError("图片像素过多，已拒绝解码", code=40092, status_code=400)
    return InspectedImage(
        mime_type=mime_type,
        extension=extension,
        width=width,
        height=height,
        checksum=hashlib.sha256(payload).hexdigest(),
        file_size=len(payload),
    )


def make_thumbnail(payload: bytes, *, max_edge: int) -> bytes:
    with Image.open(BytesIO(payload)) as image:
        frame = image.convert("RGBA") if image.mode not in {"RGB", "RGBA"} else image.copy()
        frame.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
        buffer = BytesIO()
        frame.save(buffer, format="WEBP", quality=80, method=4)
        return buffer.getvalue()
