from __future__ import annotations

from io import BytesIO
from pathlib import Path

import pytest
from app.core.config import settings
from app.core.exceptions import AppError
from app.core.permissions import PermissionCode
from app.storage.factory import get_image_runtime_config
from app.storage.images import inspect_image, make_thumbnail, sniff_image_mime
from app.storage.keys import assert_tenant_object_key, build_material_keys
from app.storage.local import LocalStorageProvider
from PIL import Image

from conftest import make_context


def _image_bytes(fmt: str = "PNG", size: tuple[int, int] = (32, 24)) -> bytes:
    image = Image.new("RGB", size, color=(12, 80, 160))
    buffer = BytesIO()
    image.save(buffer, format=fmt)
    return buffer.getvalue()


def test_image_config_does_not_expose_api_key() -> None:
    runtime = get_image_runtime_config()
    assert "api_key" not in runtime
    assert runtime["provider"] == settings.image_provider
    assert runtime["generation_model"] == settings.image_generation_model
    assert runtime["edit_model"] == settings.image_edit_model
    assert runtime["api_key_configured"] in {"true", "false"}
    assert settings.resolved_image_api_key() == (
        settings.image_api_key.get_secret_value().strip() or settings.dashscope_api_key.strip()
    )


def test_material_permissions_are_defined() -> None:
    assert PermissionCode.COPILOT_MATERIAL_READ == "copilot:material:read"
    assert PermissionCode.COPILOT_MATERIAL_UPLOAD == "copilot:material:upload"
    assert PermissionCode.COPILOT_MATERIAL_UPDATE == "copilot:material:update"
    assert PermissionCode.COPILOT_MATERIAL_DELETE == "copilot:material:delete"


def test_sniff_and_inspect_png_jpeg_webp() -> None:
    png = _image_bytes("PNG")
    jpeg = _image_bytes("JPEG")
    webp = _image_bytes("WEBP")
    assert sniff_image_mime(png) == "image/png"
    assert sniff_image_mime(jpeg) == "image/jpeg"
    assert sniff_image_mime(webp) == "image/webp"
    inspected = inspect_image(png, max_bytes=2_000_000, max_pixels=1_000_000)
    assert inspected.width == 32
    assert inspected.height == 24
    assert inspected.mime_type == "image/png"
    assert len(inspected.checksum) == 64
    assert inspect_image(jpeg, max_bytes=2_000_000, max_pixels=1_000_000).mime_type == "image/jpeg"
    assert inspect_image(webp, max_bytes=2_000_000, max_pixels=1_000_000).mime_type == "image/webp"
    thumb = make_thumbnail(png, max_edge=16)
    assert sniff_image_mime(thumb) == "image/webp"


def test_inspect_rejects_invalid_type_and_oversize() -> None:
    with pytest.raises(AppError) as invalid:
        inspect_image(b"%PDF-1.7 not an image", max_bytes=1000, max_pixels=1000)
    assert invalid.value.code == 40090
    payload = _image_bytes("PNG")
    with pytest.raises(AppError) as oversized:
        inspect_image(payload, max_bytes=10, max_pixels=1_000_000)
    assert oversized.value.code == 40091
    huge = _image_bytes("PNG", size=(400, 400))
    with pytest.raises(AppError) as pixels:
        inspect_image(huge, max_bytes=2_000_000, max_pixels=1000)
    assert pixels.value.code == 40092


def test_object_key_is_tenant_scoped_and_rejects_traversal(tmp_path: Path) -> None:
    original, thumb = build_material_keys(7, "png")
    assert original.startswith("tenants/7/materials/")
    assert original.endswith(".png")
    assert thumb.endswith("_thumb.webp")
    assert_tenant_object_key(original, 7)
    with pytest.raises(AppError) as crossed:
        assert_tenant_object_key(original, 8)
    assert crossed.value.code == 40093
    storage = LocalStorageProvider(tmp_path, tenant_id=7)
    with pytest.raises(AppError):
        storage.upload("../secret.png", b"abc")
    with pytest.raises(AppError):
        storage.upload("/tmp/evil.png", b"abc")
    with pytest.raises(AppError):
        storage.upload("tenants/7/materials/../materials/aa.bin", b"abc")
    storage.upload(original, b"hello-png")
    assert storage.exists(original)
    assert storage.download(original) == b"hello-png"
    storage.delete(original)
    assert not storage.exists(original)


def test_missing_file_metadata(tmp_path: Path) -> None:
    storage = LocalStorageProvider(tmp_path, tenant_id=7)
    original, _thumb = build_material_keys(7, "jpg")
    meta = storage.get_metadata(original)
    assert meta.exists is False
    with pytest.raises(AppError) as missing:
        storage.download(original)
    assert missing.value.code == 40491


def test_upload_requires_material_permission(client, authorize) -> None:
    authorize()
    response = client.post("/api/v1/materials")
    assert response.status_code == 403
    assert response.json()["code"] == 40320


def test_list_requires_material_read(client, authorize) -> None:
    authorize()
    response = client.get("/api/v1/materials")
    assert response.status_code == 403
    spec = client.get("/openapi.json").json()
    assert "/api/v1/materials" in spec["paths"]
    assert "/api/v1/materials/{material_id}/preview" in spec["paths"]
    assert "/api/v1/materials/{material_id}/download" in spec["paths"]
    assert "/api/v1/materials/nav" in spec["paths"]


def test_delete_requires_delete_permission(client, authorize) -> None:
    authorize(extra_permissions={PermissionCode.COPILOT_MATERIAL_READ.value})
    response = client.delete("/api/v1/materials/1")
    assert response.status_code == 403
    ctx = make_context(tenant_id=7, extra_permissions={PermissionCode.COPILOT_MATERIAL_READ.value})
    assert PermissionCode.COPILOT_MATERIAL_DELETE.value not in ctx.permission_codes
