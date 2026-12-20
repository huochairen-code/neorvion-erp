from fastapi import APIRouter, Query

from app.api.deps import AdminPrincipal, Principal
from app.schemas.auth import RoleUpdate, TenantOut, UserOut
from app.schemas.common import ApiResponse, ok
from app.services.scope import ScopeService

router = APIRouter(prefix="/admin")


@router.get("/users")
async def list_users(
    principal: AdminPrincipal,
    q: str | None = Query(default=None, max_length=64),
) -> ApiResponse[list[UserOut]]:
    return ok(await ScopeService().list_users(q))


@router.patch("/users/{user_id}/role")
async def set_role(
    user_id: int, payload: RoleUpdate, principal: AdminPrincipal
) -> ApiResponse[UserOut]:
    if user_id == principal.user_id and payload.platform_role != "ADMIN":
        from app.core.exceptions import AppError

        raise AppError("不能取消当前登录平台管理员的平台权限", code=40041, status_code=400)
    return ok(
        await ScopeService().set_role(
            user_id, payload.platform_role, actor_user_id=principal.user_id
        ),
        "已更新平台角色",
    )


@router.get("/tenants")
async def list_tenants(principal: Principal) -> ApiResponse[list[TenantOut]]:
    return ok(await ScopeService().list_tenants())
