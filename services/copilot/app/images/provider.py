from __future__ import annotations

from abc import ABC, abstractmethod

from app.images.types import EditSubmit, GenerationSubmit, ProviderTaskView, SubmitResult


class ImageProvider(ABC):
    """图像模型适配层。业务只认标准化结果，不解析 DashScope 原始 JSON。"""

    @abstractmethod
    async def submit_generation(self, request: GenerationSubmit) -> SubmitResult:
        raise NotImplementedError

    @abstractmethod
    async def submit_edit(self, request: EditSubmit) -> SubmitResult:
        raise NotImplementedError

    @abstractmethod
    async def get_task(self, provider_task_id: str) -> ProviderTaskView:
        raise NotImplementedError
