from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.api.deps import AdminPrincipal, DbSession, Principal, TenantScopeDep
from app.core.exceptions import AppError
from app.schemas.common import ApiResponse, PageOut, ok
from app.services.model_gateway import ModelGatewayAdminService

router = APIRouter(prefix="/models")


class ModelIn(BaseModel):
    model_key: str = Field(min_length=1, max_length=128)
    provider_key: str = "openai_compat"
    display_name: str | None = None
    provider_model_id: str | None = None
    model_type: str = "CHAT"
    capabilities: list[str] = Field(default_factory=list)
    context_window: int | None = None
    max_output_tokens: int | None = None
    stream: bool = True
    function_calling: bool = False
    multimodal: bool = False
    embedding_dimensions: int | None = None
    embedding_index_version: str | None = None
    enabled: bool = True
    timeout_seconds: float | None = None
    max_concurrency: int | None = None
    rpm: int | None = None
    tpm: int | None = None
    region: str | None = None


class PricingIn(BaseModel):
    model_key: str
    pricing_version: str
    currency: str = "CNY"
    unit: str = "token"
    input_price: float | None = None
    output_price: float | None = None
    cached_input_price: float | None = None
    unit_quantity: int = 1_000_000
    image_price: float | None = None
    rerank_price: float | None = None


class RouteIn(BaseModel):
    alias: str
    version: str = "1"
    model_type: str = "CHAT"
    primary_model_key: str | None = None
    fallback_model_keys: list[str] = Field(default_factory=list)
    allowed_model_keys: list[str] = Field(default_factory=list)
    tenant_ids: list[int] = Field(default_factory=list)
    source_services: list[str] = Field(default_factory=list)
    required_capabilities: list[str] = Field(default_factory=list)
    max_cost: float | None = None
    allow_fallback: bool = True
    priority: int = 100
    enabled: bool = True


class BudgetIn(BaseModel):
    name: str | None = None
    scope_type: str
    scope_id: str
    currency: str = "CNY"
    amount: float
    period_kind: str = "MONTH"
    hard_limit: bool = True
    enabled: bool = True


class EnableIn(BaseModel):
    enabled: bool


@router.get("")
async def list_models(principal: Principal, db: DbSession) -> ApiResponse[list[dict[str, Any]]]:
    if not principal.can("model:read") and not principal.is_admin:
        raise AppError("缺少模型查看权限", code=40341, status_code=403)
    return ok(await ModelGatewayAdminService(db).list_models())


@router.post("")
async def upsert_model(payload: ModelIn, principal: AdminPrincipal, db: DbSession) -> ApiResponse[dict[str, Any]]:
    return ok(await ModelGatewayAdminService(db).upsert_model(principal, payload.model_dump()), "已保存模型")


@router.post("/{model_key}/enable")
async def enable_model(
    model_key: str, payload: EnableIn, principal: AdminPrincipal, db: DbSession
) -> ApiResponse[dict[str, Any]]:
    return ok(await ModelGatewayAdminService(db).set_enabled(principal, model_key, payload.enabled))


@router.post("/{model_key}/test")
async def test_model(model_key: str, principal: AdminPrincipal, db: DbSession) -> ApiResponse[dict[str, Any]]:
    return ok(await ModelGatewayAdminService(db).test_readiness(model_key), "已完成配置就绪检查")


@router.post("/{model_key}/health")
async def mark_health(
    model_key: str, payload: dict[str, Any], principal: AdminPrincipal, db: DbSession
) -> ApiResponse[dict[str, Any]]:
    state = str(payload.get("state") or "HEALTHY")
    detail = str(payload.get("detail") or "人工登记")
    return ok(await ModelGatewayAdminService(db).mark_health(model_key, state=state, detail=detail))


@router.post("/pricing")
async def add_pricing(payload: PricingIn, principal: AdminPrincipal, db: DbSession) -> ApiResponse[dict[str, Any]]:
    return ok(await ModelGatewayAdminService(db).add_pricing(principal, payload.model_dump()), "已新增价格版本")


@router.get("/routing")
async def list_routes(principal: Principal, db: DbSession) -> ApiResponse[list[dict[str, Any]]]:
    if not principal.can("model:read") and not principal.is_admin:
        raise AppError("缺少模型查看权限", code=40341, status_code=403)
    return ok(await ModelGatewayAdminService(db).list_policies())


@router.post("/routing")
async def upsert_route(payload: RouteIn, principal: AdminPrincipal, db: DbSession) -> ApiResponse[dict[str, Any]]:
    return ok(await ModelGatewayAdminService(db).upsert_policy(principal, payload.model_dump()), "已保存路由")


@router.get("/cost")
async def cost_analysis(
    principal: Principal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[dict[str, Any]]:
    if not principal.can("model:read") and not principal.is_admin:
        raise AppError("缺少模型查看权限", code=40341, status_code=403)
    return ok(await ModelGatewayAdminService(db).cost_analysis(scope.ids))


@router.get("/budgets")
async def list_budgets(principal: Principal, db: DbSession) -> ApiResponse[list[dict[str, Any]]]:
    if not principal.can("model:read") and not principal.is_admin:
        raise AppError("缺少模型查看权限", code=40341, status_code=403)
    return ok(await ModelGatewayAdminService(db).list_budgets())


@router.post("/budgets")
async def upsert_budget(payload: BudgetIn, principal: AdminPrincipal, db: DbSession) -> ApiResponse[dict[str, Any]]:
    return ok(await ModelGatewayAdminService(db).upsert_budget(principal, payload.model_dump()), "已保存预算")


@router.get("/budgets/events")
async def budget_events(
    principal: Principal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[list[dict[str, Any]]]:
    if not principal.can("model:read") and not principal.is_admin:
        raise AppError("缺少模型查看权限", code=40341, status_code=403)
    return ok(await ModelGatewayAdminService(db).budget_events(scope.ids))


@router.get("/calls")
async def list_calls(
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    source_service: str | None = None,
) -> ApiResponse[PageOut[dict[str, Any]]]:
    if not principal.can("model:read") and not principal.is_admin:
        raise AppError("缺少模型查看权限", code=40341, status_code=403)
    items, total = await ModelGatewayAdminService(db).list_attempts(
        scope.ids, source_service=source_service, page=page, page_size=page_size
    )
    return ok(PageOut(items=items, total=total, page=page, page_size=page_size))
