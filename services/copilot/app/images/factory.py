from __future__ import annotations

from app.core.config import settings
from app.core.exceptions import AppError
from app.images.dashscope import DashScopeImageProvider
from app.images.provider import ImageProvider
from app.images.types import ProviderTaskStatus, ProviderTaskView

_provider: ImageProvider | None = None


class UsageReportingImageProvider:
    """复用现有 ImageProvider。成功时把图片数量写入 usage，不重写生成/轮询流程。"""

    def __init__(self, inner: ImageProvider) -> None:
        self._inner = inner

    async def submit_generation(self, request):
        return await self._inner.submit_generation(request)

    async def submit_edit(self, request):
        return await self._inner.submit_edit(request)

    async def get_task(self, provider_task_id: str) -> ProviderTaskView:
        view = await self._inner.get_task(provider_task_id)
        if view.status == ProviderTaskStatus.SUCCEEDED and not view.usage:
            usage = dict(view.usage or {})
            usage["image_count"] = len(view.images)
            usage["usage_source"] = "PROVIDER" if view.images else "UNKNOWN"
            usage["model"] = settings.image_generation_model
            usage["governed"] = False
            usage["note"] = "图片生成未走统一硬预算预占，仅采集用量"
            return ProviderTaskView(
                provider_task_id=view.provider_task_id,
                status=view.status,
                request_id=view.request_id,
                images=view.images,
                error_code=view.error_code,
                error_message=view.error_message,
                usage=usage,
                finished=view.finished,
            )
        return view


def get_image_provider() -> ImageProvider:
    global _provider
    if _provider is None:
        name = settings.image_provider.strip().lower()
        if name != "dashscope":
            raise AppError("当前仅支持 dashscope 图像供应商", code=40076, status_code=400)
        inner: ImageProvider = DashScopeImageProvider()
        _provider = UsageReportingImageProvider(inner)
    return _provider
