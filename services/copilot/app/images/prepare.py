"""把本地素材转成万相可接受的 data URL。不落库、不写日志。"""

from __future__ import annotations

import asyncio
import base64
import logging
from dataclasses import dataclass
from io import BytesIO

from PIL import Image, UnidentifiedImageError

from app.core.config import settings
from app.core.exceptions import AppError

logger = logging.getLogger(__name__)

EDIT_MIN_EDGE = 240
EDIT_MAX_EDGE = 8000
EDIT_MAX_BYTES = 10 * 1024 * 1024
_ENCODE_GATE = asyncio.Semaphore(1)


@dataclass(frozen=True)
class PreparedEditImage:
    material_id: int
    mime_type: str
    width: int
    height: int
    byte_size: int
    converted: bool
    flattened_alpha: bool
    data_url: str


def prepare_reference_image(payload: bytes, *, material_id: int) -> PreparedEditImage:
    if not payload:
        raise AppError("参考图文件为空", code=40079, status_code=400)
    try:
        with Image.open(BytesIO(payload)) as image:
            image.load()
            width, height = image.size
            if width < EDIT_MIN_EDGE or height < EDIT_MIN_EDGE:
                raise AppError(
                    f"参考图宽高需在 {EDIT_MIN_EDGE}～{EDIT_MAX_EDGE} 像素内，当前为 {width}×{height}",
                    code=40079,
                    status_code=400,
                )
            converted = False
            flattened = False
            if width > EDIT_MAX_EDGE or height > EDIT_MAX_EDGE:
                scale = min(EDIT_MAX_EDGE / width, EDIT_MAX_EDGE / height)
                image = image.resize(
                    (max(EDIT_MIN_EDGE, int(width * scale)), max(EDIT_MIN_EDGE, int(height * scale))),
                    Image.Resampling.LANCZOS,
                )
                converted = True
            has_alpha = image.mode in {"RGBA", "LA"} or (image.mode == "P" and "transparency" in image.info)
            if has_alpha:
                rgba = image.convert("RGBA")
                background = Image.new("RGB", rgba.size, (255, 255, 255))
                background.paste(rgba, mask=rgba.getchannel("A"))
                image = background
                flattened = True
                converted = True
            else:
                image = image.convert("RGB")
                if (image.format or "").upper() == "PNG":
                    converted = True
            data = _jpeg_under_limit(image)
    except AppError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        raise AppError("参考图无法解码，不能用于图片编辑", code=40079, status_code=400) from exc
    if len(data) > EDIT_MAX_BYTES:
        raise AppError("参考图超过模型 10MB 限制，且压缩后仍超限", code=40079, status_code=400)
    with Image.open(BytesIO(data)) as fitted:
        out_width, out_height = fitted.size
    data_url = "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")
    logger.info(
        "prepared edit image material_id=%s %sx%s bytes=%s converted=%s flattened=%s",
        material_id,
        out_width,
        out_height,
        len(data),
        converted,
        flattened,
    )
    return PreparedEditImage(
        material_id=material_id,
        mime_type="image/jpeg",
        width=out_width,
        height=out_height,
        byte_size=len(data),
        converted=converted,
        flattened_alpha=flattened,
        data_url=data_url,
    )


def _jpeg_under_limit(image: Image.Image) -> bytes:
    for quality in (90, 80, 70, 55):
        buffer = BytesIO()
        image.save(buffer, format="JPEG", quality=quality, optimize=True)
        data = buffer.getvalue()
        if len(data) <= EDIT_MAX_BYTES:
            return data
    current = image
    while True:
        width, height = current.size
        if width <= EDIT_MIN_EDGE or height <= EDIT_MIN_EDGE:
            buffer = BytesIO()
            current.save(buffer, format="JPEG", quality=50, optimize=True)
            return buffer.getvalue()
        current = current.resize((max(EDIT_MIN_EDGE, width // 2), max(EDIT_MIN_EDGE, height // 2)), Image.Resampling.LANCZOS)
        buffer = BytesIO()
        current.save(buffer, format="JPEG", quality=70, optimize=True)
        data = buffer.getvalue()
        if len(data) <= EDIT_MAX_BYTES:
            return data


async def prepare_reference_image_async(payload: bytes, *, material_id: int) -> PreparedEditImage:
    async with _ENCODE_GATE:
        return await asyncio.to_thread(prepare_reference_image, payload, material_id=material_id)


def assert_material_fits_edit(*, width: int, height: int, file_size: int) -> None:
    if width < EDIT_MIN_EDGE or height < EDIT_MIN_EDGE:
        raise AppError(
            f"素材 {width}×{height} 小于模型最小边长 {EDIT_MIN_EDGE}，不能用于编辑",
            code=40079,
            status_code=400,
        )
    if width > settings.material_max_edge or height > settings.material_max_edge:
        raise AppError("素材边长超出本地存储上限", code=40079, status_code=400)
    del file_size
