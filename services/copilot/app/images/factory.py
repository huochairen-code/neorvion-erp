from __future__ import annotations

from app.core.config import settings
from app.core.exceptions import AppError
from app.images.dashscope import DashScopeImageProvider
from app.images.provider import ImageProvider

_provider: ImageProvider | None = None


def get_image_provider() -> ImageProvider:
    global _provider
    if _provider is None:
        name = settings.image_provider.strip().lower()
        if name != "dashscope":
            raise AppError("当前仅支持 dashscope 图像供应商", code=40076, status_code=400)
        _provider = DashScopeImageProvider()
    return _provider
