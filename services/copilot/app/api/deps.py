from collections.abc import AsyncIterator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, Request
from neorvion_security import SecurityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.factory import get_chat_adapter
from app.core.context import set_tenant_context
from app.core.exceptions import AppError, from_security_error
from app.core.iam import authority_client, jwt_verifier, snapshot_store, verify_tenant_access
from app.core.config import settings
from app.core.permissions import PermissionCode
from app.memory.catalog import known_service
from app.memory.policy import MemoryCaller
from app.core.tenant import TENANT_HEADER, TenantContext
from app.db.session import open_tenant_session
from app.erp.client import get_erp_client
from app.graph.multi_agent import MultiAgentWorkflow
from app.knowledge.client import get_knowledge_client
from app.services.authorization import AuthorizationService
from app.tools.executor import ToolExecutor
from app.tools.registry import build_tool_registry


def _extract_bearer_token(request: Request) -> str:
    header = request.headers.get("Authorization")
    if not header or not header.startswith("Bearer "):
        raise AppError("未登录", code=40100, status_code=401)
    token = header.removeprefix("Bearer ").strip()
    if not token:
        raise AppError("未登录", code=40100, status_code=401)
    return token


def _parse_tenant_id(raw: str | None) -> int:
    if raw is None or not raw.strip():
        raise AppError("缺少租户上下文", code=40030, status_code=400)
    try:
        tenant_id = int(raw.strip())
    except ValueError as exc:
        raise AppError("租户上下文无效", code=40030, status_code=400) from exc
    if tenant_id <= 0:
        raise AppError("租户上下文无效", code=40030, status_code=400)
    return tenant_id


async def get_tenant_context(request: Request) -> TenantContext:
    """JWT 只证明用户身份；租户成员关系与权限必须再从 IAM 快照校验。"""
    token = _extract_bearer_token(request)
    tenant_id = _parse_tenant_id(request.headers.get(TENANT_HEADER))
    try:
        claims, context = await verify_tenant_access(token, tenant_id)
    except TimeoutError as exc:
        raise AppError("身份授权服务响应超时", code=50313, status_code=503) from exc
    except SecurityError as exc:
        raise from_security_error(exc) from exc
    set_tenant_context(tenant_id=context.tenant_id, user_id=context.user_id)
    if claims.subject_type != "USER":
        raise AppError("服务身份不能调用用户专属 Copilot API", code=40374, status_code=403)
    request.state.access_token = token
    request.state.jwt_audiences = claims.audience
    return context


TenantContextDep = Annotated[TenantContext, Depends(get_tenant_context)]


async def get_copilot_context(context: TenantContextDep) -> TenantContext:
    AuthorizationService().require_all(context, (PermissionCode.COPILOT_USE,))
    return context


CopilotContext = Annotated[TenantContext, Depends(get_copilot_context)]


async def get_insight_read_context(context: CopilotContext) -> TenantContext:
    AuthorizationService().require_all(context, (PermissionCode.COPILOT_INSIGHT_READ,))
    return context


async def get_insight_manage_context(context: CopilotContext) -> TenantContext:
    AuthorizationService().require_all(
        context,
        (PermissionCode.COPILOT_INSIGHT_READ, PermissionCode.COPILOT_INSIGHT_MANAGE),
    )
    return context


InsightReadContext = Annotated[TenantContext, Depends(get_insight_read_context)]
InsightManageContext = Annotated[TenantContext, Depends(get_insight_manage_context)]


async def get_evaluation_read_context(context: CopilotContext) -> TenantContext:
    AuthorizationService().require_all(context, (PermissionCode.COPILOT_EVALUATION_READ,))
    return context


async def get_evaluation_manage_context(context: CopilotContext) -> TenantContext:
    AuthorizationService().require_all(
        context,
        (
            PermissionCode.COPILOT_EVALUATION_READ,
            PermissionCode.COPILOT_EVALUATION_MANAGE,
        ),
    )
    return context


EvaluationReadContext = Annotated[TenantContext, Depends(get_evaluation_read_context)]
EvaluationManageContext = Annotated[TenantContext, Depends(get_evaluation_manage_context)]


async def get_governance_read_context(context: CopilotContext) -> TenantContext:
    AuthorizationService().require_all(context, (PermissionCode.COPILOT_GOVERNANCE_READ,))
    return context


async def get_governance_manage_context(context: CopilotContext) -> TenantContext:
    AuthorizationService().require_all(
        context,
        (PermissionCode.COPILOT_GOVERNANCE_READ, PermissionCode.COPILOT_GOVERNANCE_MANAGE),
    )
    return context


GovernanceReadContext = Annotated[TenantContext, Depends(get_governance_read_context)]
GovernanceManageContext = Annotated[TenantContext, Depends(get_governance_manage_context)]


async def get_mcp_read_context(context: CopilotContext) -> TenantContext:
    AuthorizationService().require_all(context, (PermissionCode.COPILOT_MCP_READ,))
    return context


async def get_mcp_manage_context(context: CopilotContext) -> TenantContext:
    AuthorizationService().require_all(
        context,
        (PermissionCode.COPILOT_MCP_READ, PermissionCode.COPILOT_MCP_MANAGE),
    )
    return context


async def get_skill_read_context(context: CopilotContext) -> TenantContext:
    AuthorizationService().require_all(context, (PermissionCode.COPILOT_SKILL_READ,))
    return context


async def get_skill_manage_context(context: CopilotContext) -> TenantContext:
    AuthorizationService().require_all(
        context,
        (PermissionCode.COPILOT_SKILL_READ, PermissionCode.COPILOT_SKILL_MANAGE),
    )
    return context


async def get_skill_run_context(context: CopilotContext) -> TenantContext:
    AuthorizationService().require_all(
        context,
        (PermissionCode.COPILOT_SKILL_READ, PermissionCode.COPILOT_SKILL_RUN),
    )
    return context


async def get_skill_discover_context(context: CopilotContext) -> TenantContext:
    """普通运行用户可发现自己能执行的 Skill，不授予管理或历史审计权限。"""
    AuthorizationService().require_all(context, (PermissionCode.COPILOT_SKILL_RUN,))
    return context


McpReadContext = Annotated[TenantContext, Depends(get_mcp_read_context)]
McpManageContext = Annotated[TenantContext, Depends(get_mcp_manage_context)]
SkillReadContext = Annotated[TenantContext, Depends(get_skill_read_context)]
SkillDiscoverContext = Annotated[TenantContext, Depends(get_skill_discover_context)]
SkillRunContext = Annotated[TenantContext, Depends(get_skill_run_context)]
SkillManageContext = Annotated[TenantContext, Depends(get_skill_manage_context)]


async def get_db(context: CopilotContext) -> AsyncIterator[AsyncSession]:
    """只为已认证租户打开带 SQL 守卫的会话。"""
    session = open_tenant_session(context.tenant_id)
    try:
        yield session
    finally:
        await session.close()


DbSession = Annotated[AsyncSession, Depends(get_db)]


@lru_cache
def get_workflow() -> MultiAgentWorkflow:
    adapter = get_chat_adapter()
    executor = ToolExecutor(build_tool_registry(), get_erp_client(), get_knowledge_client())
    return MultiAgentWorkflow(adapter, executor)


def build_experiment_workflow(
    *,
    provider: str | None = None,
    model: str | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    system_prompt: str | None = None,
) -> MultiAgentWorkflow:
    """实验级工作流：独立适配器与 Prompt，不替换全局 get_workflow() 缓存。"""
    from app.ai.factory import build_chat_adapter

    adapter = build_chat_adapter(
        provider=provider,
        model=model,
        max_output_tokens=max_tokens,
        temperature=temperature,
    )
    executor = ToolExecutor(build_tool_registry(), get_erp_client(), get_knowledge_client())
    return MultiAgentWorkflow(adapter, executor, system_prompt=system_prompt)


WorkflowDep = Annotated[MultiAgentWorkflow, Depends(get_workflow)]

_USER_AUTH_HEADER = "X-User-Authorization"


def _logical_service_code(claims) -> str:
    codes = claims.resources.get("service") or ()
    if len(codes) != 1 or not known_service(str(codes[0])):
        raise AppError("服务身份必须声明唯一的可验证服务编码", code=40373, status_code=403)
    return str(codes[0])


async def get_memory_dual_context(request: Request) -> MemoryCaller:
    """同时校验 Service Token 与用户 Token。Service Token 不能代替用户授权。"""
    service_token = _extract_bearer_token(request)
    user_header = request.headers.get(_USER_AUTH_HEADER) or ""
    if not user_header.startswith("Bearer "):
        raise AppError("跨服务记忆必须同时提供用户身份", code=40100, status_code=401)
    user_token = user_header.removeprefix("Bearer ").strip()
    if not user_token:
        raise AppError("跨服务记忆必须同时提供用户身份", code=40100, status_code=401)
    tenant_id = _parse_tenant_id(request.headers.get(TENANT_HEADER))
    try:
        service_claims = jwt_verifier().verify_access(service_token)
        user_claims = jwt_verifier().verify_access(user_token)
    except TimeoutError as exc:
        raise AppError("身份授权服务响应超时", code=50313, status_code=503) from exc
    except SecurityError as exc:
        raise from_security_error(exc) from exc
    if service_claims.subject_type != "SERVICE":
        raise AppError("内部记忆接口必须使用服务身份", code=40374, status_code=403)
    if user_claims.subject_type != "USER":
        raise AppError("内部记忆接口必须附带真实用户身份", code=40374, status_code=403)
    if tenant_id not in service_claims.tenant_scope:
        raise AppError("服务身份不能访问该租户", code=40370, status_code=403)
    if settings.iam_jwt_audience not in service_claims.audience:
        raise AppError("服务 Token Audience 不匹配", code=40371, status_code=403)
    if settings.iam_authorize_url.strip() and settings.iam_internal_key.strip():
        try:
            authority_client().authorize(
                access_token=service_token,
                tenant_id=tenant_id,
                audience=settings.iam_jwt_audience,
                codes=[],
            )
        except SecurityError as exc:
            raise from_security_error(exc) from exc
    try:
        user_context = snapshot_store().load(claims=user_claims, tenant_id=tenant_id)
    except SecurityError as exc:
        raise from_security_error(exc) from exc
    if user_context.user_id <= 0 or user_context.tenant_id != tenant_id:
        raise AppError("用户不属于该租户", code=40311, status_code=403)
    set_tenant_context(tenant_id=user_context.tenant_id, user_id=user_context.user_id)
    request.state.access_token = user_token
    request.state.service_token = service_token
    return MemoryCaller(
        tenant_id=user_context.tenant_id,
        user_id=user_context.user_id,
        service_id=_logical_service_code(service_claims),
        user_permissions=user_context.permission_codes,
        service_scopes=frozenset(service_claims.scopes),
        is_local=False,
        subject_type="USER",
    )


MemoryDualContext = Annotated[MemoryCaller, Depends(get_memory_dual_context)]


async def get_memory_dual_db(caller: MemoryDualContext) -> AsyncIterator[AsyncSession]:
    session = open_tenant_session(caller.tenant_id)
    try:
        yield session
    finally:
        await session.close()


MemoryDualDb = Annotated[AsyncSession, Depends(get_memory_dual_db)]


async def get_tenant_memory_manage_context(context: CopilotContext) -> TenantContext:
    AuthorizationService().require_all(context, (PermissionCode.MEMORY_TENANT_MANAGE,))
    return context


TenantMemoryManageContext = Annotated[TenantContext, Depends(get_tenant_memory_manage_context)]


async def get_material_read_context(context: CopilotContext) -> TenantContext:
    AuthorizationService().require_all(context, (PermissionCode.COPILOT_MATERIAL_READ,))
    return context


async def get_material_upload_context(context: CopilotContext) -> TenantContext:
    AuthorizationService().require_all(
        context,
        (PermissionCode.COPILOT_MATERIAL_READ, PermissionCode.COPILOT_MATERIAL_UPLOAD),
    )
    return context


async def get_material_update_context(context: CopilotContext) -> TenantContext:
    AuthorizationService().require_all(
        context,
        (PermissionCode.COPILOT_MATERIAL_READ, PermissionCode.COPILOT_MATERIAL_UPDATE),
    )
    return context


async def get_material_delete_context(context: CopilotContext) -> TenantContext:
    AuthorizationService().require_all(
        context,
        (PermissionCode.COPILOT_MATERIAL_READ, PermissionCode.COPILOT_MATERIAL_DELETE),
    )
    return context


MaterialReadContext = Annotated[TenantContext, Depends(get_material_read_context)]
MaterialUploadContext = Annotated[TenantContext, Depends(get_material_upload_context)]
MaterialUpdateContext = Annotated[TenantContext, Depends(get_material_update_context)]
MaterialDeleteContext = Annotated[TenantContext, Depends(get_material_delete_context)]


async def get_creative_read_context(context: CopilotContext) -> TenantContext:
    AuthorizationService().require_all(context, (PermissionCode.COPILOT_CREATIVE_READ,))
    return context


async def get_creative_generate_context(context: CopilotContext) -> TenantContext:
    AuthorizationService().require_all(
        context,
        (PermissionCode.COPILOT_CREATIVE_READ, PermissionCode.COPILOT_CREATIVE_GENERATE),
    )
    return context


async def get_creative_edit_context(context: CopilotContext) -> TenantContext:
    AuthorizationService().require_all(
        context,
        (PermissionCode.COPILOT_CREATIVE_READ, PermissionCode.COPILOT_CREATIVE_EDIT),
    )
    return context


async def get_creative_mutate_context(context: CopilotContext) -> TenantContext:
    AuthorizationService().require_all(context, (PermissionCode.COPILOT_CREATIVE_READ,))
    AuthorizationService().require_any(
        context,
        (PermissionCode.COPILOT_CREATIVE_GENERATE, PermissionCode.COPILOT_CREATIVE_EDIT),
    )
    return context


CreativeReadContext = Annotated[TenantContext, Depends(get_creative_read_context)]
CreativeGenerateContext = Annotated[TenantContext, Depends(get_creative_generate_context)]
CreativeEditContext = Annotated[TenantContext, Depends(get_creative_edit_context)]
CreativeMutateContext = Annotated[TenantContext, Depends(get_creative_mutate_context)]


async def get_advertising_read_context(context: CopilotContext) -> TenantContext:
    AuthorizationService().require_all(context, (PermissionCode.COPILOT_ADVERTISING_READ,))
    return context


async def get_advertising_create_context(context: CopilotContext) -> TenantContext:
    AuthorizationService().require_all(
        context,
        (PermissionCode.COPILOT_ADVERTISING_READ, PermissionCode.COPILOT_ADVERTISING_CREATE),
    )
    return context


async def get_advertising_update_context(context: CopilotContext) -> TenantContext:
    AuthorizationService().require_all(
        context,
        (PermissionCode.COPILOT_ADVERTISING_READ, PermissionCode.COPILOT_ADVERTISING_UPDATE),
    )
    return context


AdvertisingReadContext = Annotated[TenantContext, Depends(get_advertising_read_context)]
AdvertisingCreateContext = Annotated[TenantContext, Depends(get_advertising_create_context)]
AdvertisingUpdateContext = Annotated[TenantContext, Depends(get_advertising_update_context)]
