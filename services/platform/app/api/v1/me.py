from fastapi import APIRouter

from app.api.deps import Principal, TenantScopeDep
from app.schemas.auth import PlatformPrincipal, TenantOut
from app.schemas.common import ApiResponse, ok
from app.services.scope import ScopeService

router = APIRouter()


@router.get("/me")
async def me(principal: Principal) -> ApiResponse[PlatformPrincipal]:
    return ok(principal)


@router.get("/tenants")
async def tenants(principal: Principal, scope: TenantScopeDep) -> ApiResponse[list[TenantOut]]:
    rows = await ScopeService().list_tenants()
    allowed = set(scope.ids)
    return ok([row for row in rows if row.id in allowed])
