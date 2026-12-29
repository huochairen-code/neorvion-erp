from __future__ import annotations

from app.core.config import settings
from app.core.exceptions import AppError
from app.storage.base import StorageProvider
from app.storage.local import LocalStorageProvider


def get_storage_provider(*, tenant_id: int) -> StorageProvider:
    provider = settings.material_storage_provider.strip().lower()
    if provider == "local":
        return LocalStorageProvider(settings.resolved_material_storage_dir, tenant_id=tenant_id)
    raise AppError("当前仅支持本地素材存储", code=50090, status_code=500)


def get_image_runtime_config() -> dict[str, str]:
    """V1 只暴露配置是否就绪，不发起收费生图。密钥永不进入返回值。"""
    key = settings.resolved_image_api_key()
    return {
        "provider": settings.image_provider,
        "base_url": settings.image_base_url,
        "generation_model": settings.image_generation_model,
        "edit_model": settings.image_edit_model,
        "api_key_configured": "true" if key else "false",
    }
