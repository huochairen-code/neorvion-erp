"""业务服务高风险回源。必须带内部密钥，读取 IAM 数据库而不是 Redis 快照。"""

from fastapi import APIRouter, Header, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import BootstrapDb
from app.core.config import settings
from app.core.exceptions import AppError
from app.core.security import decode_token
from app.models.tenant import MemberRole, MemberStatus, Tenant, TenantStatus
from app.models.user import User
from app.repositories.tenant import TenantMemberRepository
from app.repositories.user import UserRepository
from app.schemas.auth import UserOut
from app.schemas.common import ApiResponse, ok
from app.schemas.session import AuthorityCheckIn, AuthorityCheckOut
from app.services.authorization import AuthorizationService
from app.services.authz_revision import current_revision
from app.services.platform_grants import PlatformGrantService
from app.services.service_identities import ServiceIdentityService
from app.services.session import SessionService
from app.services.snapshots import SnapshotService

router = APIRouter(prefix="/internal", tags=["internal"])


@router.post("/authorize", response_model=ApiResponse[AuthorityCheckOut], summary="高风险权威授权")
def authorize(
    payload: AuthorityCheckIn,
    request: Request,
    session: BootstrapDb,
    x_internal_key: str | None = Header(default=None, alias="X-Internal-Key"),
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
) -> ApiResponse[AuthorityCheckOut]:
    """以 IAM 数据库为权威来源校验成员权限。Redis 仅用于加速，故障时仍以库为准。"""
    expected = settings.internal_service_key
    if not expected or not x_internal_key or x_internal_key != expected:
        raise AppError("内部授权密钥无效", code=40331, status_code=403)
    header = request.headers.get("Authorization") or ""
    if not header.startswith("Bearer "):
        raise AppError("未登录", code=40100, status_code=401)
    token = header.removeprefix("Bearer ").strip()
    claims = decode_token(token, expected_type="access")
    if claims.subject_type == "SERVICE":
        if not payload.audience:
            raise AppError("服务授权必须声明目标 Audience", code=40070, status_code=400)
        service = ServiceIdentityService(session)
        row = service.authorize_claims(
            claims,
            tenant_id=_tenant_id(x_tenant_id),
            audience=payload.audience,
            scopes=payload.codes,
        )
        service.require_resources(claims, payload.resources)
        return ok(
            AuthorityCheckOut(
                user_id=0,
                tenant_id=_tenant_id(x_tenant_id),
                member_id=0,
                is_owner=False,
                role="SERVICE",
                permission_codes=list(claims.scopes),
                role_codes=[],
                token_jti=claims.jti,
                token_version=claims.credential_version,
                authz_version=claims.credential_version,
                is_platform_admin=False,
                must_change_password=False,
                display_name=row.name,
                email="",
                session_id="",
                subject_type="SERVICE",
                service_id=row.public_id,
                service_scopes=list(claims.scopes),
                service_resources={key: list(value) for key, value in claims.resources.items()},
            )
        )
    if claims.subject_type != "USER":
        raise AppError("委托身份暂未开放该授权入口", code=40374, status_code=403)
    SnapshotService(session).drain_outbox()
    if claims.session_id:
        SessionService(session).require_active(user_id=claims.user_id, public_id=claims.session_id)
    user = UserRepository(session).get_by_id(claims.user_id)
    if user is None or user.status != "ACTIVE":
        raise AppError("账号已被禁用", code=40300, status_code=403)
    if not x_tenant_id or not x_tenant_id.strip():
        raise AppError("缺少租户上下文", code=40030, status_code=400)
    try:
        tenant_id = int(x_tenant_id.strip())
    except ValueError as exc:
        raise AppError("租户上下文无效", code=40030, status_code=400) from exc
    member = TenantMemberRepository(session).get_by_tenant_user(tenant_id, user.id)
    if member is None or member.tenant is None:
        raise AppError("租户不存在或不可访问", code=40410, status_code=404)
    if (
        member.status != MemberStatus.ACTIVE.value
        or member.tenant.status != TenantStatus.ACTIVE.value
    ):
        raise AppError("无权访问该租户", code=40310, status_code=403)
    from neorvion_security.tenant import TenantContext

    context = TenantContext(
        user_id=user.id,
        tenant_id=tenant_id,
        member_id=member.id,
        is_owner=member.role == MemberRole.OWNER.value,
        role=member.role,
        is_platform_admin=bool(user.is_platform_admin),
        high_risk_verified=True,
        authz_source="iam-db",
        session_id=claims.session_id,
    )
    authz = AuthorizationService(session)
    codes = sorted(authz.permission_codes(context))
    context = TenantContext(
        user_id=user.id,
        tenant_id=tenant_id,
        member_id=member.id,
        is_owner=member.role == MemberRole.OWNER.value,
        role=member.role,
        permission_codes=frozenset(codes),
        role_codes=tuple(authz.current_member_access(context).roles),
        token_jti=claims.jti,
        token_version=claims.token_version,
        authz_version=current_revision(session, user_id=user.id, tenant_id=tenant_id),
        is_platform_admin=bool(user.is_platform_admin),
        must_change_password=bool(user.must_change_password),
        display_name=member.display_name or user.display_name,
        email=user.email,
        session_id=claims.session_id,
        high_risk_verified=True,
        authz_source="iam-db",
    )
    if payload.codes:
        authz.require_all(context, payload.codes)
    return ok(
        AuthorityCheckOut(
            user_id=context.user_id,
            tenant_id=context.tenant_id,
            member_id=context.member_id,
            is_owner=context.is_owner,
            role=context.role,
            permission_codes=sorted(context.permission_codes),
            role_codes=list(context.role_codes),
            token_jti=context.token_jti,
            token_version=context.token_version,
            authz_version=context.authz_version,
            is_platform_admin=context.is_platform_admin,
            must_change_password=context.must_change_password,
            display_name=context.display_name,
            email=context.email,
            session_id=context.session_id,
        )
    )


class PlatformTenantOut(BaseModel):
    id: int
    name: str
    code: str
    status: str


class PlatformRoleUpdate(BaseModel):
    platform_role: str = Field(description="NONE / VIEWER / ADMIN")


def _require_internal_key(x_internal_key: str | None) -> None:
    expected = settings.internal_service_key
    if not expected or not x_internal_key or x_internal_key != expected:
        raise AppError("内部授权密钥无效", code=40331, status_code=403)


@router.get(
    "/platform/identity",
    response_model=ApiResponse[UserOut],
    summary="Platform 查询用户平台角色",
)
def platform_identity(
    session: BootstrapDb,
    user_id: int = Query(..., gt=0),
    sid: str | None = Query(default=None, max_length=64),
    token_version: int | None = Query(default=None, ge=0),
    x_internal_key: str | None = Header(default=None, alias="X-Internal-Key"),
) -> ApiResponse[UserOut]:
    """Platform 验完用户 JWT 后，回源核验会话、版本和平台角色。"""
    _require_internal_key(x_internal_key)
    return ok(
        PlatformGrantService(session).authorize(
            user_id,
            sid=sid,
            token_version=token_version,
        )
    )


@router.get(
    "/platform/tenants",
    response_model=ApiResponse[list[PlatformTenantOut]],
    summary="Platform 列出全部租户",
)
def platform_tenants(
    session: BootstrapDb,
    x_internal_key: str | None = Header(default=None, alias="X-Internal-Key"),
) -> ApiResponse[list[PlatformTenantOut]]:
    """全部租户由 IAM 权威返回。Platform 不得接受 tenant_id=ALL 自行绕过。"""
    _require_internal_key(x_internal_key)
    rows = list(session.scalars(select(Tenant).order_by(Tenant.id.asc())).all())
    return ok(
        [
            PlatformTenantOut(id=row.id, name=row.name, code=row.code, status=row.status)
            for row in rows
        ]
    )


@router.get(
    "/platform/users",
    response_model=ApiResponse[list[UserOut]],
    summary="Platform 列出用户",
)
def platform_users(
    session: BootstrapDb,
    q: str | None = Query(default=None, max_length=64),
    x_internal_key: str | None = Header(default=None, alias="X-Internal-Key"),
) -> ApiResponse[list[UserOut]]:
    _require_internal_key(x_internal_key)
    return ok(PlatformGrantService(session).list_users(q))


@router.patch(
    "/platform/grants/{user_id}",
    response_model=ApiResponse[UserOut],
    summary="Platform 设置平台角色",
)
def platform_set_grant(
    user_id: int,
    payload: PlatformRoleUpdate,
    session: BootstrapDb,
    x_internal_key: str | None = Header(default=None, alias="X-Internal-Key"),
    x_platform_actor_user_id: int | None = Header(default=None, alias="X-Platform-Actor-User-Id"),
) -> ApiResponse[UserOut]:
    _require_internal_key(x_internal_key)
    if x_platform_actor_user_id is None or x_platform_actor_user_id <= 0:
        raise AppError("平台授权变更必须提供操作者", code=40332, status_code=403)
    actor = session.get(User, x_platform_actor_user_id)
    return ok(
        PlatformGrantService(session).set_role(
            actor=actor,
            user_id=user_id,
            platform_role=payload.platform_role,
        ),
        "已更新平台角色",
    )


def _tenant_id(raw: str | None) -> int:
    if not raw or not raw.strip():
        raise AppError("缺少租户上下文", code=40030, status_code=400)
    try:
        value = int(raw.strip())
    except ValueError as exc:
        raise AppError("租户上下文无效", code=40030, status_code=400) from exc
    if value <= 0:
        raise AppError("租户上下文无效", code=40030, status_code=400)
    return value
