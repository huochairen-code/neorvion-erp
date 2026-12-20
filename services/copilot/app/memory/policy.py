"""统一 Memory Access Policy。服务授权和用户授权必须同时成立。

判断顺序：
1. 拒绝 GLOBAL
2. 调用服务身份与租户范围
3. 服务 Memory Scope
4. 真实用户身份与租户成员
5. 用户记忆权限
6. 共享总开关与目标服务授权
7. 目录对 memory_key 的服务白名单
8. 记忆作用域、状态与服务命名空间
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.memory.catalog import (
    PERM_MEMORY_MANAGE,
    PERM_MEMORY_READ,
    PERM_MEMORY_SERVICE_CANDIDATE,
    PERM_MEMORY_SERVICE_READ,
    PERM_MEMORY_TENANT_MANAGE,
    PERM_MEMORY_TENANT_READ,
    SERVICE_COPILOT,
    get_spec,
    known_service,
)
from app.models.memory import MemoryScope, MemoryStatus


@dataclass(frozen=True, slots=True)
class MemoryCaller:
    """已验证的调用者。tenant_id / user_id / service_id 不得来自未校验请求体。"""

    tenant_id: int
    user_id: int
    service_id: str
    user_permissions: frozenset[str]
    service_scopes: frozenset[str]
    is_local: bool = False
    subject_type: str = "USER"
    share_enabled: bool = False
    granted_services: frozenset[str] = field(default_factory=frozenset)


@dataclass(frozen=True, slots=True)
class PolicyDecision:
    allowed: bool
    reason: str = ""


def deny_global(scope: str | None) -> PolicyDecision | None:
    if (scope or "").upper() == MemoryScope.GLOBAL.value:
        return PolicyDecision(False, "global_forbidden")
    return None


def can_query(caller: MemoryCaller) -> PolicyDecision:
    """查询入口：服务读权限 + 用户读权限。本地 Copilot 可用 copilot:use 兼容 V20。"""
    if caller.user_id <= 0 or caller.tenant_id <= 0:
        return PolicyDecision(False, "missing_user")
    if caller.subject_type != "USER":
        return PolicyDecision(False, "user_required")
    if not known_service(caller.service_id):
        return PolicyDecision(False, "unknown_service")
    if not caller.is_local and PERM_MEMORY_SERVICE_READ not in caller.service_scopes:
        return PolicyDecision(False, "service_scope")
    if PERM_MEMORY_READ in caller.user_permissions:
        return PolicyDecision(True, "ok")
    if caller.is_local and caller.service_id == SERVICE_COPILOT and "copilot:use" in caller.user_permissions:
        return PolicyDecision(True, "local_copilot")
    return PolicyDecision(False, "user_permission")


def can_submit_candidate(caller: MemoryCaller) -> PolicyDecision:
    if caller.user_id <= 0 or caller.tenant_id <= 0:
        return PolicyDecision(False, "missing_user")
    if caller.subject_type != "USER":
        return PolicyDecision(False, "user_required")
    if not known_service(caller.service_id):
        return PolicyDecision(False, "unknown_service")
    if PERM_MEMORY_SERVICE_CANDIDATE not in caller.service_scopes and not (
        caller.is_local and caller.service_id == SERVICE_COPILOT
    ):
        return PolicyDecision(False, "service_candidate_scope")
    if PERM_MEMORY_MANAGE not in caller.user_permissions and "copilot:use" not in caller.user_permissions:
        if "knowledge:read" not in caller.user_permissions:
            return PolicyDecision(False, "user_permission")
    return PolicyDecision(True, "ok")


def can_read_item(
    caller: MemoryCaller,
    *,
    memory_key: str,
    scope: str,
    status: str,
    owner_service: str,
    source_service: str,
    allowed_services: list[str] | tuple[str, ...] | None,
    memory_user_id: int | None,
) -> PolicyDecision:
    """过滤单条记忆。SUPERSEDED / CANDIDATE / DELETED 不得进入 LLM。"""
    del source_service
    blocked = deny_global(scope)
    if blocked is not None:
        return blocked
    if status != MemoryStatus.ACTIVE.value:
        return PolicyDecision(False, "inactive")
    if memory_user_id is not None and memory_user_id != caller.user_id:
        return PolicyDecision(False, "other_user")
    spec = get_spec(memory_key)
    if spec is None:
        return PolicyDecision(False, "unknown_key")
    if caller.service_id not in spec.readable_services:
        return PolicyDecision(False, "catalog_service")
    if scope == MemoryScope.SERVICE_PRIVATE.value:
        if owner_service != caller.service_id:
            return PolicyDecision(False, "private_owner")
        return PolicyDecision(True, "service_private")
    if scope == MemoryScope.USER_SHARED.value:
        if not caller.share_enabled:
            return PolicyDecision(False, "share_disabled")
        if caller.service_id not in caller.granted_services:
            return PolicyDecision(False, "not_granted")
        allowed = [str(item) for item in (allowed_services or []) if str(item)]
        if allowed and caller.service_id not in allowed:
            return PolicyDecision(False, "memory_allowlist")
        return PolicyDecision(True, "user_shared")
    if scope == MemoryScope.TENANT_SHARED.value:
        if PERM_MEMORY_TENANT_READ not in caller.user_permissions and not caller.is_local:
            if "copilot:use" not in caller.user_permissions and "knowledge:read" not in caller.user_permissions:
                return PolicyDecision(False, "tenant_read_permission")
        if caller.service_id not in spec.readable_services:
            return PolicyDecision(False, "catalog_service")
        return PolicyDecision(True, "tenant_shared")
    return PolicyDecision(False, "scope_forbidden")


def can_candidate_key(caller: MemoryCaller, memory_key: str, scope: str) -> PolicyDecision:
    blocked = deny_global(scope)
    if blocked is not None:
        return blocked
    spec = get_spec(memory_key)
    if spec is None:
        return PolicyDecision(False, "unknown_key")
    if caller.service_id not in spec.candidate_services:
        return PolicyDecision(False, "catalog_candidate")
    if scope not in spec.allowed_scopes:
        return PolicyDecision(False, "scope_not_allowed")
    if scope == MemoryScope.TENANT_SHARED.value:
        return PolicyDecision(False, "no_auto_tenant_promote")
    return PolicyDecision(True, "ok")


def can_manage_tenant_memory(caller: MemoryCaller) -> PolicyDecision:
    if PERM_MEMORY_TENANT_MANAGE not in caller.user_permissions:
        return PolicyDecision(False, "tenant_manage_permission")
    return PolicyDecision(True, "ok")


def candidate_write_scope(memory_key: str, requested: str | None = None) -> str:
    """作用域由服务端目录决定，不允许 LLM 或请求体指定 GLOBAL/TENANT_SHARED。"""
    if (requested or "").upper() == MemoryScope.GLOBAL.value:
        raise ValueError("global_forbidden")
    spec = get_spec(memory_key)
    if spec is None:
        raise ValueError("unknown_key")
    scope = requested or spec.default_candidate_scope
    if scope not in spec.allowed_scopes:
        return spec.default_candidate_scope
    if scope == MemoryScope.TENANT_SHARED.value:
        raise ValueError("no_auto_tenant_promote")
    return scope


def owner_namespace(scope: str, service_id: str) -> str:
    if scope == MemoryScope.SERVICE_PRIVATE.value:
        return service_id
    return ""
