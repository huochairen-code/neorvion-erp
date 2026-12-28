from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Query, Request
from neorvion_security import SecurityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import set_platform_context
from app.core.exceptions import AppError, from_security_error
from app.core.iam import jwt_verifier
from app.core.permissions import permissions_for
from app.db.session import get_db
from app.schemas.auth import PlatformPrincipal
from app.services.scope import ScopeService

DbSession = Annotated[AsyncSession, Depends(get_db)]


def _extract_bearer_token(request: Request) -> str:
    header = request.headers.get("Authorization")
    if not header or not header.startswith("Bearer "):
        raise AppError("未登录", code=40100, status_code=401)
    token = header.removeprefix("Bearer ").strip()
    if not token:
        raise AppError("未登录", code=40100, status_code=401)
    return token


async def get_principal(request: Request) -> PlatformPrincipal:
    """校验 JWT audience=neorvion-platform，再向 IAM 核验会话和平台角色。"""
    token = _extract_bearer_token(request)
    try:
        claims = jwt_verifier().verify_access(token)
    except SecurityError as exc:
        raise from_security_error(exc) from exc
    if claims.subject_type != "USER":
        raise AppError("服务身份不能调用 Platform 用户接口", code=40374, status_code=403)
    if not claims.session_id:
        raise AppError("登录已失效，请重新登录", code=40104, status_code=401)
    identity = await ScopeService().authorize(
        claims.user_id,
        sid=claims.session_id,
        token_version=claims.token_version,
    )
    if identity.status != "ACTIVE":
        raise AppError("账号已被禁用", code=40300, status_code=403)
    if identity.platform_role not in {"ADMIN", "VIEWER"}:
        raise AppError("需要平台身份才能访问 Platform", code=40340, status_code=403)
    principal = PlatformPrincipal(
        user_id=identity.id,
        email=identity.email,
        display_name=identity.display_name,
        platform_role=identity.platform_role,
        is_platform_admin=identity.is_platform_admin,
        status=identity.status,
        permissions=permissions_for(identity.platform_role, identity.platform_permissions),
        tenant_scope=identity.platform_tenant_scope,
        session_id=claims.session_id,
    )
    set_platform_context(user_id=principal.user_id, platform_role=principal.platform_role)
    return principal


Principal = Annotated[PlatformPrincipal, Depends(get_principal)]


async def require_admin(principal: Principal) -> PlatformPrincipal:
    if not principal.is_admin:
        raise AppError("需要平台管理员权限", code=40340, status_code=403)
    return principal


AdminPrincipal = Annotated[PlatformPrincipal, Depends(require_admin)]


def _ci_principal(claims) -> PlatformPrincipal:
    scopes = set(claims.scopes or ())
    if not scopes.intersection({"eval:ci:read", "eval:ci:gate"}):
        raise AppError("服务身份缺少 CI 门禁范围", code=40374, status_code=403)
    tenant_scope = [int(item) for item in (claims.tenant_scope or ())]
    if not tenant_scope:
        raise AppError("CI Token 未绑定租户范围", code=40370, status_code=403)
    return PlatformPrincipal(
        user_id=0,
        email=f"{claims.service_id}@ci.platform",
        display_name=f"CI {claims.service_id}",
        platform_role="CI",
        is_platform_admin=False,
        status="ACTIVE",
        permissions=sorted(scopes),
        tenant_scope=tenant_scope,
        session_id="",
        service_id=str(claims.service_id or ""),
    )


async def get_ci_principal(request: Request) -> PlatformPrincipal:
    """仅接受 IAM SERVICE Token，且范围限于 eval:ci:read / eval:ci:gate。"""
    token = _extract_bearer_token(request)
    try:
        claims = jwt_verifier().verify_access(token)
    except SecurityError as exc:
        raise from_security_error(exc) from exc
    if claims.subject_type != "SERVICE":
        raise AppError("CI 接口只接受服务身份", code=40374, status_code=403)
    principal = _ci_principal(claims)
    set_platform_context(user_id=0, platform_role="CI")
    return principal


CiPrincipal = Annotated[PlatformPrincipal, Depends(get_ci_principal)]


async def require_ci_gate(principal: CiPrincipal) -> PlatformPrincipal:
    if not principal.can("eval:ci:gate") and not principal.can("eval:ci:read"):
        raise AppError("CI 身份权限不足", code=40341, status_code=403)
    return principal


def require_permission(code: str):
    async def _inner(principal: Principal) -> PlatformPrincipal:
        if not principal.can(code) and not principal.is_admin:
            raise AppError("缺少必要的平台权限", code=40341, status_code=403)
        if principal.is_admin and code in principal.permissions:
            return principal
        if principal.is_admin:
            return principal
        if not principal.can(code):
            raise AppError("缺少必要的平台权限", code=40341, status_code=403)
        return principal

    return _inner


@dataclass
class TenantScope:
    ids: list[int]
    requested: int | None


async def get_tenant_scope(
    principal: Principal,
    tenant_id: int | None = Query(default=None, gt=0, description="不传表示全部授权租户"),
) -> TenantScope:
    ids = await ScopeService().resolve_tenant_ids(principal, tenant_id)
    return TenantScope(ids=ids, requested=tenant_id)


TenantScopeDep = Annotated[TenantScope, Depends(get_tenant_scope)]
