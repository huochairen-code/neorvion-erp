from typing import Any

from fastapi import APIRouter, Header
from pydantic import BaseModel, Field

from app.api.deps import DbSession
from app.core.config import settings
from app.core.exceptions import AppError
from app.schemas.common import ApiResponse, ok
from app.services.model_budget import ModelBudgetService
from app.services.model_gateway import ModelGatewayAdminService

router = APIRouter(prefix="/internal/model-gateway")


def _require_internal(x_internal_key: str | None) -> None:
    expected = (settings.iam_internal_key or "").strip()
    if not expected or not x_internal_key or x_internal_key != expected:
        raise AppError("内部调用未授权", code=40370, status_code=403)


class ReserveIn(BaseModel):
    call_id: str
    reservation_id: str | None = None
    tenant_id: int | None = None
    user_id: int | None = None
    source_service: str
    scene: str | None = None
    run_id: str | None = None
    model_key: str | None = None
    estimated_amount: str
    currency: str = "CNY"
    pricing_version: str | None = None
    hard: bool = True


class SettleIn(BaseModel):
    reservation_id: str | None = None
    call_id: str
    settled_amount: str | None = None
    released_amount: str | None = None
    currency: str | None = None
    status: str = "SETTLED"
    cost_source: str | None = None
    pricing_version: str | None = None
    usage_source: str | None = None
    uncertain: bool = False
    usage: dict[str, Any] | None = None


class AttemptIn(BaseModel):
    attempt_id: str
    call_id: str
    attempt_no: int = 1
    tenant_id: int | None = None
    user_id: int | None = None
    source_service: str
    business_purpose: str | None = None
    request_id: str | None = None
    trace_id: str | None = None
    run_id: str | None = None
    provider: str = ""
    requested_model: str | None = None
    selected_model: str | None = None
    actual_model: str | None = None
    status: str
    duration_ms: int | None = None
    usage: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    routing_policy_version: str | None = None
    routing_reason: str | None = None
    fallback_reason: str | None = None
    reservation_id: str | None = None
    governed: bool = False
    uncertain: bool = False
    extra: dict[str, Any] = Field(default_factory=dict)


@router.get("/snapshot")
async def snapshot(
    db: DbSession, x_internal_key: str | None = Header(default=None, alias="X-Internal-Key")
) -> ApiResponse[dict[str, Any]]:
    _require_internal(x_internal_key)
    return ok(await ModelGatewayAdminService(db).snapshot())


@router.post("/reserve")
async def reserve(
    payload: ReserveIn,
    db: DbSession,
    x_internal_key: str | None = Header(default=None, alias="X-Internal-Key"),
) -> ApiResponse[dict[str, Any]]:
    _require_internal(x_internal_key)
    return ok(await ModelBudgetService(db).reserve(payload.model_dump()))


@router.post("/settle")
async def settle(
    payload: SettleIn,
    db: DbSession,
    x_internal_key: str | None = Header(default=None, alias="X-Internal-Key"),
) -> ApiResponse[dict[str, Any]]:
    _require_internal(x_internal_key)
    return ok(await ModelBudgetService(db).settle(payload.model_dump()))


@router.post("/attempts")
async def attempts(
    payload: AttemptIn,
    db: DbSession,
    x_internal_key: str | None = Header(default=None, alias="X-Internal-Key"),
) -> ApiResponse[dict[str, Any]]:
    _require_internal(x_internal_key)
    await ModelGatewayAdminService(db).record_attempt(payload.model_dump())
    return ok({"accepted": True})
