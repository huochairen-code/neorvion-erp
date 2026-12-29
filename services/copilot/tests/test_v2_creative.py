from __future__ import annotations

import httpx
import pytest
from app.core.exceptions import AppError
from app.core.permissions import PermissionCode
from app.images.dashscope import DashScopeImageProvider
from app.images.download import assert_safe_image_url
from app.images.sizes import validate_generation_params
from app.images.types import ProviderTaskStatus, SubmissionOutcome
from app.services.creative import _public_parameters

from conftest import make_context


def test_wan26_size_and_count_validation() -> None:
    prompt, negative, size, n = validate_generation_params(
        prompt="黑色无线耳机",
        negative_prompt="文字",
        size="1280*1280",
        n=1,
        seed=1,
    )
    assert size == "1280*1280"
    assert n == 1
    with pytest.raises(AppError) as oversized:
        validate_generation_params(prompt="x", negative_prompt="", size="512*512", n=1, seed=None)
    assert oversized.value.code == 40071
    with pytest.raises(AppError) as too_many:
        validate_generation_params(prompt="x", negative_prompt="", size="1280*1280", n=8, seed=None)
    assert too_many.value.code == 40072


def test_download_rejects_ssrf_urls() -> None:
    with pytest.raises(AppError) as http:
        assert_safe_image_url("http://dashscope-result-bj.oss-cn-beijing.aliyuncs.com/a.png")
    assert http.value.code == 40074
    with pytest.raises(AppError):
        assert_safe_image_url("https://127.0.0.1/secret.png")
    with pytest.raises(AppError):
        assert_safe_image_url("https://evil.example.com/a.png")


@pytest.mark.asyncio
async def test_dashscope_submit_and_poll_are_normalized() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/generation"):
            assert request.headers.get("X-DashScope-Async") == "enable"
            assert request.headers.get("Authorization") == "Bearer test-key"
            return httpx.Response(
                200,
                json={"output": {"task_id": "task-1", "task_status": "PENDING"}, "request_id": "req-1"},
            )
        return httpx.Response(
            200,
            json={
                "request_id": "req-2",
                "output": {
                    "task_id": "task-1",
                    "task_status": "SUCCEEDED",
                    "finished": True,
                    "choices": [
                        {
                            "message": {
                                "content": [
                                    {"type": "image", "image": "https://dashscope-result-bj.oss-cn-beijing.aliyuncs.com/a.png"}
                                ]
                            }
                        }
                    ],
                },
                "usage": {"image_count": 1, "size": "1280*1280"},
            },
        )

    provider = DashScopeImageProvider(
        api_key="test-key",
        base_url="https://example.invalid/api/v1",
        transport=httpx.MockTransport(handler),
    )
    from app.images.types import GenerationSubmit

    submitted = await provider.submit_generation(
        GenerationSubmit(model="wan2.6-t2i", prompt="cat", size="1280*1280", n=1)
    )
    assert submitted.outcome == SubmissionOutcome.ACCEPTED
    assert submitted.provider_task_id == "task-1"
    view = await provider.get_task("task-1")
    assert view.status == ProviderTaskStatus.SUCCEEDED
    assert view.images[0].url.endswith("a.png")
    await provider.aclose()


@pytest.mark.asyncio
async def test_dashscope_content_safety_is_rejected() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"code": "IPInfringementSuspect", "message": "copyright", "request_id": "r"},
        )

    provider = DashScopeImageProvider(
        api_key="test-key",
        base_url="https://example.invalid/api/v1",
        transport=httpx.MockTransport(handler),
    )
    from app.images.types import GenerationSubmit

    result = await provider.submit_generation(GenerationSubmit(model="wan2.6-t2i", prompt="x"))
    assert result.outcome == SubmissionOutcome.REJECTED
    assert "内容安全" in (result.error_message or "")
    await provider.aclose()


def test_task_parameters_never_expose_temp_urls() -> None:
    public = _public_parameters({"size": "1280*1280", "n": 1, "_images": [{"url": "https://secret"}]})
    assert "_images" not in public
    assert public["size"] == "1280*1280"


def test_generate_requires_permission(client, authorize) -> None:
    authorize()
    response = client.post("/api/v1/creative/generations", json={"prompt": "a", "client_request_id": "client-01"})
    assert response.status_code == 403
    spec = client.get("/openapi.json").json()
    assert "/api/v1/creative/generations" in spec["paths"]
    assert "/api/v1/creative/models" in spec["paths"]


def test_read_cannot_generate(client, authorize) -> None:
    authorize(extra_permissions={PermissionCode.COPILOT_CREATIVE_READ.value})
    response = client.post(
        "/api/v1/creative/generations",
        json={"prompt": "耳机", "size": "1280*1280", "n": 1, "client_request_id": "client-read-1"},
    )
    assert response.status_code == 403


def test_creative_permissions_exist() -> None:
    assert PermissionCode.COPILOT_CREATIVE_READ == "copilot:creative:read"
    assert PermissionCode.COPILOT_CREATIVE_GENERATE == "copilot:creative:generate"
    ctx = make_context(extra_permissions={PermissionCode.COPILOT_CREATIVE_READ.value})
    assert PermissionCode.COPILOT_CREATIVE_GENERATE.value not in ctx.permission_codes
