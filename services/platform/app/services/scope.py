"""平台租户范围。全部租户由 IAM grant 决定，前端不能传 tenant_id=ALL 绕过。"""

from app.clients import iam_client
from app.core.exceptions import AppError
from app.schemas.auth import PlatformPrincipal, TenantOut, UserOut


class ScopeService:
    async def list_tenants(self) -> list[TenantOut]:
        rows = await iam_client.get("/api/v1/internal/platform/tenants")
        return [TenantOut.model_validate(item) for item in rows]

    async def resolve_tenant_ids(
        self,
        principal: PlatformPrincipal,
        requested: int | None,
    ) -> list[int]:
        """返回本次请求允许查询的租户 ID 列表。

        输入：已验证的平台身份、可选的单个 tenant_id。
        输出：授权范围内的租户 ID。未传 tenant_id 表示当前 grant 内全部 ACTIVE 租户。
        空 grant 列表不是全部，而是无权。
        """
        if principal.is_ci:
            allowed = list(principal.tenant_scope or [])
            if requested is None:
                return allowed
            if requested not in allowed:
                raise AppError("无权访问该租户", code=40310, status_code=403)
            return [requested]
        if not principal.is_viewer:
            raise AppError("需要平台身份才能访问 Platform", code=40340, status_code=403)
        tenants = [item for item in await self.list_tenants() if item.status == "ACTIVE"]
        active_ids = [item.id for item in tenants]
        if principal.tenant_scope is None:
            allowed = active_ids
        else:
            allowed = [item for item in principal.tenant_scope if item in active_ids]
        if requested is None:
            return allowed
        if requested not in allowed:
            raise AppError("无权访问该租户", code=40310, status_code=403)
        return [requested]

    async def identity(self, user_id: int) -> UserOut:
        row = await iam_client.get("/api/v1/internal/platform/identity", params={"user_id": user_id})
        return UserOut.model_validate(row)

    async def authorize(self, user_id: int, *, sid: str, token_version: int) -> UserOut:
        row = await iam_client.get(
            "/api/v1/internal/platform/identity",
            params={"user_id": user_id, "sid": sid, "token_version": token_version},
        )
        return UserOut.model_validate(row)

    async def list_users(self, q: str | None = None) -> list[UserOut]:
        params = {"q": q} if q else None
        rows = await iam_client.get("/api/v1/internal/platform/users", params=params)
        return [UserOut.model_validate(item) for item in rows]

    async def set_role(self, user_id: int, platform_role: str, *, actor_user_id: int) -> UserOut:
        row = await iam_client.patch(
            f"/api/v1/internal/platform/grants/{user_id}",
            json={"platform_role": platform_role},
            extra_headers={"X-Platform-Actor-User-Id": str(actor_user_id)},
        )
        return UserOut.model_validate(row)
