"""平台管理员在 IAM 内管理 Platform 角色。租户管理员不能调用。"""

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.api.deps import BootstrapDb, PlatformAdmin
from app.schemas.auth import UserOut
from app.schemas.common import ApiResponse, ok
from app.services.platform_grants import PlatformGrantService

router = APIRouter(prefix="/platform-grants", tags=["platform-grants"])


class PlatformRoleUpdate(BaseModel):
    platform_role: str = Field(description="NONE / VIEWER / ADMIN")


@router.get("", response_model=ApiResponse[list[UserOut]], summary="平台授权用户")
def list_platform_users(
    _admin: PlatformAdmin,
    session: BootstrapDb,
    q: str | None = Query(default=None, max_length=64),
) -> ApiResponse[list[UserOut]]:
    return ok(PlatformGrantService(session).list_users(q))


@router.patch("/{user_id}", response_model=ApiResponse[UserOut], summary="设置平台角色")
def update_platform_role(
    user_id: int,
    payload: PlatformRoleUpdate,
    admin: PlatformAdmin,
    session: BootstrapDb,
) -> ApiResponse[UserOut]:
    return ok(
        PlatformGrantService(session).set_role(
            actor=admin,
            user_id=user_id,
            platform_role=payload.platform_role,
        ),
        "已更新平台角色",
    )
