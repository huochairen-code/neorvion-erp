"""素材 object_key 生成与校验。禁止客户端指定服务端路径。"""

from __future__ import annotations

import re
from uuid import uuid4

from app.core.exceptions import AppError

_SAFE_EXT = frozenset({"png", "jpg", "jpeg", "webp"})
_KEY_RE = re.compile(r"^tenants/(\d+)/materials/([0-9a-f]{32})(_thumb)?\.([a-z0-9]+)$")


def normalize_extension(filename: str, mime_type: str) -> str:
    suffix = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if mime_type == "image/jpeg":
        return "jpg"
    if mime_type == "image/png":
        return "png"
    if mime_type == "image/webp":
        return "webp"
    if suffix in _SAFE_EXT:
        return "jpg" if suffix == "jpeg" else suffix
    raise AppError("仅支持 PNG、JPEG、WebP 图片", code=40090, status_code=400)


def build_material_keys(tenant_id: int, ext: str) -> tuple[str, str]:
    token = uuid4().hex
    safe_ext = ext.lower().lstrip(".")
    if safe_ext == "jpeg":
        safe_ext = "jpg"
    if safe_ext not in {"png", "jpg", "webp"}:
        raise AppError("仅支持 PNG、JPEG、WebP 图片", code=40090, status_code=400)
    original = f"tenants/{tenant_id}/materials/{token}.{safe_ext}"
    thumbnail = f"tenants/{tenant_id}/materials/{token}_thumb.webp"
    return original, thumbnail


def assert_tenant_object_key(object_key: str, tenant_id: int) -> str:
    """拒绝路径穿越、绝对路径和跨租户 key。"""
    if not object_key or "\\" in object_key or ".." in object_key or object_key.startswith("/"):
        raise AppError("非法存储路径", code=40093, status_code=400)
    matched = _KEY_RE.fullmatch(object_key)
    if matched is None:
        raise AppError("非法存储路径", code=40093, status_code=400)
    key_tenant = int(matched.group(1))
    if key_tenant != tenant_id:
        raise AppError("非法存储路径", code=40093, status_code=400)
    ext = matched.group(4)
    if ext not in {"png", "jpg", "webp"}:
        raise AppError("非法存储路径", code=40093, status_code=400)
    return object_key
