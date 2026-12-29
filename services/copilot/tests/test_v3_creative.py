from __future__ import annotations

from io import BytesIO

import httpx
import pytest
from app.core.exceptions import AppError
from app.core.permissions import PermissionCode
from app.images.dashscope import DashScopeImageProvider
from app.images.prepare import prepare_reference_image
from app.images.sizes import validate_edit_params
from app.images.types import EditSubmit, SubmissionOutcome
from PIL import Image


def _png(*, size: tuple[int, int] = (320, 240), alpha: bool = False) -> bytes:
    mode = "RGBA" if alpha else "RGB"
    color = (20, 90, 180, 80) if alpha else (20, 90, 180)
    image = Image.new(mode, size, color=color)
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_edit_size_and_input_count() -> None:
    prompt, _, size, n = validate_edit_params(
        prompt="换成白底",
        negative_prompt="",
        size="1K",
        n=1,
        seed=None,
        input_count=2,
    )
    assert size == "1K"
    assert n == 1
    with pytest.raises(AppError) as too_many:
        validate_edit_params(prompt="x", negative_prompt="", size="1K", n=1, seed=None, input_count=5)
    assert too_many.value.code == 40078
    with pytest.raises(AppError) as bad_size:
        validate_edit_params(prompt="x", negative_prompt="", size="1280*1280", n=1, seed=None, input_count=1)
    assert bad_size.value.code == 40071


def test_prepare_flattens_png_alpha_and_rejects_tiny() -> None:
    prepared = prepare_reference_image(_png(alpha=True), material_id=9)
    assert prepared.flattened_alpha is True
    assert prepared.mime_type == "image/jpeg"
    assert not prepared.data_url.startswith("data:image/png")
    with pytest.raises(AppError) as tiny:
        prepare_reference_image(_png(size=(32, 32)), material_id=9)
    assert tiny.value.code == 40079


@pytest.mark.asyncio
async def test_dashscope_edit_payload_is_not_t2i() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["async"] = request.headers.get("X-DashScope-Async")
        captured["body"] = request.read()
        return httpx.Response(
            200,
            json={"output": {"task_id": "edit-1", "task_status": "PENDING"}, "request_id": "req-e"},
        )

    provider = DashScopeImageProvider(
        api_key="test-key",
        base_url="https://example.invalid/api/v1",
        transport=httpx.MockTransport(handler),
    )
    result = await provider.submit_edit(
        EditSubmit(
            model="wan2.6-image",
            prompt="白底",
            images=("data:image/jpeg;base64,abc",),
            size="1K",
            n=1,
        )
    )
    assert result.outcome == SubmissionOutcome.ACCEPTED
    assert captured["async"] == "enable"
    body = str(captured["body"])
    assert "wan2.6-image" in body
    assert "enable_interleave" in body
    assert "data:image/jpeg;base64,abc" in body
    await provider.aclose()


def test_edit_requires_permission(client, authorize) -> None:
    authorize()
    response = client.post(
        "/api/v1/creative/edits",
        json={"prompt": "白底", "source_material_ids": [1], "client_request_id": "client-ed-1"},
    )
    assert response.status_code == 403
    spec = client.get("/openapi.json").json()
    assert "/api/v1/creative/edits" in spec["paths"]
    assert "/api/v1/creative/lineage/{material_id}" in spec["paths"]


def test_read_cannot_edit(client, authorize) -> None:
    authorize(extra_permissions={PermissionCode.COPILOT_CREATIVE_READ.value})
    response = client.post(
        "/api/v1/creative/edits",
        json={"prompt": "白底", "source_material_ids": [1], "client_request_id": "client-ed-2"},
    )
    assert response.status_code == 403


def test_edit_permission_exists() -> None:
    assert PermissionCode.COPILOT_CREATIVE_EDIT == "copilot:creative:edit"


def test_edit_with_permission_is_not_forbidden(client, authorize) -> None:
    authorize(
        extra_permissions={
            PermissionCode.COPILOT_CREATIVE_READ.value,
            PermissionCode.COPILOT_CREATIVE_EDIT.value,
        }
    )
    response = client.post(
        "/api/v1/creative/edits",
        json={"prompt": "白底", "source_material_ids": [1], "client_request_id": "client-ed-3"},
    )
    assert response.status_code != 403
