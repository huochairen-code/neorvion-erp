"""LIVE / E2E 评测身份。禁止用 Platform 管理员权限冒充租户业务权限。"""

from __future__ import annotations

from typing import Any

from app.core.config import settings
from app.core.permissions import PermissionCode
from app.core.tenant import TenantContext

LIVE_KINDS = frozenset({"LIVE", "END_TO_END"})
EVAL_TRAFFIC_MARK = "EVALUATION"

# 查询类评测默认权限。不含任何写权限或审批权限。
EVAL_READ_PERMISSIONS: frozenset[str] = frozenset(
    {
        PermissionCode.COPILOT_USE.value,
        PermissionCode.COPILOT_EVALUATION_READ.value,
        PermissionCode.PRODUCT_READ.value,
        PermissionCode.ORDER_READ.value,
        PermissionCode.INVENTORY_READ.value,
        PermissionCode.WAREHOUSE_READ.value,
        PermissionCode.PURCHASE_READ.value,
        PermissionCode.AFTER_SALE_READ.value,
        PermissionCode.ANALYTICS_SALES_READ.value,
        PermissionCode.KNOWLEDGE_READ.value,
    }
)

_WRITE_PERMISSIONS = frozenset(
    {
        PermissionCode.PURCHASE_CREATE.value,
        PermissionCode.ORDER_CREATE.value,
        PermissionCode.STOCK_TRANSFER_CREATE.value,
        PermissionCode.COPILOT_APPROVE.value,
    }
)


def live_source(execution_kind: str) -> str:
    return "EVALUATION_E2E" if execution_kind == "END_TO_END" else "EVALUATION_LIVE"


def sanitize_eval_permissions(codes: Any, *, allow_write: bool = False) -> frozenset[str]:
    """求交只读评测权限。即使调用方传入管理员全集，写权限也会被丢掉。"""
    incoming = {str(item) for item in (codes or []) if str(item).strip()}
    allowed = set(EVAL_READ_PERMISSIONS)
    if incoming:
        allowed = (incoming & set(EVAL_READ_PERMISSIONS)) or set(EVAL_READ_PERMISSIONS)
    if allow_write:
        allowed |= incoming & _WRITE_PERMISSIONS
    else:
        allowed -= _WRITE_PERMISSIONS
    return frozenset(allowed)


def build_eval_context(
    *,
    tenant_id: int,
    user_id: int,
    run_id: int,
    permission_codes: Any,
    allow_write: bool = False,
) -> TenantContext:
    return TenantContext(
        user_id=user_id,
        tenant_id=tenant_id,
        member_id=0,
        is_owner=False,
        role="EVALUATION",
        role_codes=("EVALUATION",),
        permission_codes=sanitize_eval_permissions(permission_codes, allow_write=allow_write),
        token_jti=f"evaluation-{run_id}",
        token_version=0,
        authz_version=0,
        subject_type="USER",
        authz_source="evaluation-live",
        is_platform_admin=False,
    )


def evaluation_service_configured() -> bool:
    return bool(settings.evaluation_service_id and settings.evaluation_service_secret.get_secret_value())


async def issue_eval_access_token(tenant_id: int) -> tuple[str, frozenset[str], str]:
    """签发评测下游访问令牌。未配置服务身份时返回空令牌，工具调用会按现有 40373 失败。"""
    if not evaluation_service_configured():
        return "", frozenset(), "permission_only_no_downstream"
    from app.core.service_tokens import ServiceTokenClient

    client = ServiceTokenClient(
        settings.iam_service_token_url,
        settings.evaluation_service_id,
        settings.evaluation_service_secret.get_secret_value(),
    )
    token = await client.token(
        audience=settings.erp_jwt_audience,
        tenant_id=tenant_id,
        scopes=["erp:read"],
        resources={"service": ["copilot"]},
    )
    return token, frozenset({settings.erp_jwt_audience}), "service_token"
