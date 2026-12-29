from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from app.ai.types import ChatDelta, ModelMessage
from app.core.permissions import PermissionCode
from app.schemas.advertising import AdvertisingPlan
from app.services.advertising_plan import (
    AdvertisingPlanner,
    deterministic_warnings,
    parse_plan_json,
)

VALID_PLAN = {
    "product_summary": "wireless earbuds",
    "selling_points": ["long battery"],
    "headline": "Stay charged",
    "primary_text": "Lightweight earbuds for travel.",
    "description": "Compact case",
    "cta": "Shop now",
    "keywords": ["earbuds"],
    "image_prompt": "studio photo of black earbuds on marble",
    "negative_prompt": "text, watermark",
    "warnings": [],
}


class JsonAdapter:
    def __init__(self, payload: str) -> None:
        self.model = "mock-ad"
        self.payload = payload

    async def stream(self, messages: list[ModelMessage], **_kwargs) -> AsyncIterator[ChatDelta]:
        del messages
        yield ChatDelta(text=self.payload)
        yield ChatDelta(finished=True, usage={"prompt_tokens": 12, "completion_tokens": 40})


def test_parse_plan_accepts_json_and_rejects_garbage() -> None:
    import json

    plan = parse_plan_json(json.dumps(VALID_PLAN))
    assert plan.headline == "Stay charged"
    wrapped = parse_plan_json("```json\n" + json.dumps(VALID_PLAN) + "\n```")
    assert wrapped.cta == "Shop now"
    with pytest.raises(Exception) as invalid:
        parse_plan_json("not json at all")
    assert invalid.value.code == 40085  # type: ignore[attr-defined]


def test_public_snapshot_strips_secrets_not_sku_fields() -> None:
    from app.services.advertising import _public_snapshot

    cleaned = _public_snapshot(
        {
            "product_name": "earbuds",
            "sku_id": 201,
            "access_token": "secret",
            "api_key": "k",
            "keywords": ["keep"],
        }
    )
    assert cleaned["product_name"] == "earbuds"
    assert cleaned["sku_id"] == 201
    assert cleaned["keywords"] == ["keep"]
    assert "access_token" not in cleaned
    assert "api_key" not in cleaned


def test_deterministic_warnings_flag_unverified_claims() -> None:
    plan = AdvertisingPlan(
        headline="全球第一 保证治愈" + "x" * 40,
        primary_text="ok",
        image_prompt="earbuds",
        selling_points=["第一"],
    )
    warnings = deterministic_warnings(
        plan,
        snapshot={"product_name": "earbuds", "description": "wireless"},
        platform="META",
    )
    assert any("第一" in item or "保证" in item or "治愈" in item for item in warnings)
    assert any("预设长度" in item for item in warnings)


@pytest.mark.asyncio
async def test_planner_parses_model_json() -> None:
    import json

    planner = AdvertisingPlanner(adapter=JsonAdapter(json.dumps(VALID_PLAN)))
    plan, usage = await planner.generate(
        snapshot={"product_name": "earbuds", "description": "wireless"},
        platform="CUSTOM",
        market="US",
        language="en",
        style="studio",
        form="product_ad",
        extra_requirements="",
    )
    assert plan.cta == "Shop now"
    assert usage["attempts"] == 1


@pytest.mark.asyncio
async def test_planner_retries_invalid_json_then_fails() -> None:
    planner = AdvertisingPlanner(adapter=JsonAdapter("NOPE"))
    with pytest.raises(Exception) as failed:
        await planner.generate(
            snapshot={"product_name": "x"},
            platform="CUSTOM",
            market="US",
            language="en",
            style="studio",
            form="product_ad",
            extra_requirements="",
        )
    assert failed.value.code == 40085  # type: ignore[attr-defined]


def test_advertising_requires_permission(client, authorize) -> None:
    authorize()
    response = client.post("/api/v1/advertising/projects", json={"product_name": "demo"})
    assert response.status_code == 403
    spec = client.get("/openapi.json").json()
    assert "/api/v1/advertising/projects" in spec["paths"]
    assert "/api/v1/advertising/projects/{project_id}/confirm" in spec["paths"]


def test_advertising_read_cannot_create(client, authorize) -> None:
    authorize(extra_permissions={PermissionCode.COPILOT_ADVERTISING_READ.value})
    response = client.post("/api/v1/advertising/projects", json={"product_name": "demo", "source_type": "MANUAL"})
    assert response.status_code == 403


def test_advertising_options_with_read(client, authorize) -> None:
    authorize(extra_permissions={PermissionCode.COPILOT_ADVERTISING_READ.value})
    response = client.get("/api/v1/advertising/options")
    assert response.status_code == 200
    data = response.json()["data"]
    assert "AMAZON" in [item["value"] for item in data["platforms"]]
    assert "真实广告投放" in data["note"] or "广告 API" in data["note"]


def test_advertising_permission_exists() -> None:
    assert PermissionCode.COPILOT_ADVERTISING_READ == "copilot:advertising:read"
    assert PermissionCode.COPILOT_ADVERTISING_CREATE == "copilot:advertising:create"
    assert PermissionCode.COPILOT_ADVERTISING_UPDATE == "copilot:advertising:update"
