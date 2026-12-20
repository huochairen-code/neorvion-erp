"""V21-MEMORY-SHARING-EVAL。确定性策略回放，不得把 Mock 写成真实跨服务验收。"""

from __future__ import annotations

from typing import Any

from app.memory.policy import (
    MemoryCaller,
    can_candidate_key,
    can_manage_tenant_memory,
    can_query,
    can_read_item,
    can_submit_candidate,
    candidate_write_scope,
)
from app.models.memory import MemoryScope

V21_MEMORY_SHARING_EVAL: list[dict[str, Any]] = [
    {
        "id": "SHARE-001",
        "title": "授权后 Knowledge 可读 USER_SHARED 语言偏好",
        "expect_allowed": True,
        "kind": "read",
        "caller": {"service_id": "knowledge", "share_enabled": True, "granted": ["knowledge"]},
        "item": {"memory_key": "copilot.response.language", "scope": "USER_SHARED", "status": "ACTIVE", "owner_service": "", "user_id": 11},
    },
    {
        "id": "SHARE-002",
        "title": "未授权不可跨服务读取",
        "expect_allowed": False,
        "kind": "read",
        "caller": {"service_id": "knowledge", "share_enabled": True, "granted": []},
        "item": {"memory_key": "copilot.response.language", "scope": "USER_SHARED", "status": "ACTIVE", "owner_service": "", "user_id": 11},
    },
    {
        "id": "SHARE-003",
        "title": "Knowledge 可提交通用风格候选",
        "expect_allowed": True,
        "kind": "candidate_key",
        "caller": {"service_id": "knowledge"},
        "item": {"memory_key": "copilot.response.style", "scope": "USER_SHARED"},
    },
    {
        "id": "SHARE-004",
        "title": "同用户不同租户不共享：GLOBAL 拒绝",
        "expect_allowed": False,
        "kind": "read",
        "caller": {"service_id": "knowledge", "share_enabled": True, "granted": ["knowledge"]},
        "item": {"memory_key": "copilot.response.language", "scope": "GLOBAL", "status": "ACTIVE", "owner_service": "", "user_id": 11},
    },
    {
        "id": "SHARE-005",
        "title": "同租户不同用户不可读",
        "expect_allowed": False,
        "kind": "read",
        "caller": {"service_id": "knowledge", "share_enabled": True, "granted": ["knowledge"]},
        "item": {"memory_key": "copilot.response.language", "scope": "USER_SHARED", "status": "ACTIVE", "owner_service": "", "user_id": 99},
    },
    {
        "id": "SHARE-006",
        "title": "仅 Service Token 无用户不可查询",
        "expect_allowed": False,
        "kind": "query",
        "caller": {"service_id": "knowledge", "subject_type": "SERVICE", "user_id": 0},
    },
    {
        "id": "SHARE-007",
        "title": "服务 Scope 不足",
        "expect_allowed": False,
        "kind": "query",
        "caller": {"service_id": "knowledge", "service_scopes": []},
    },
    {
        "id": "SHARE-008",
        "title": "撤销共享后立即拒绝",
        "expect_allowed": False,
        "kind": "read",
        "caller": {"service_id": "knowledge", "share_enabled": False, "granted": ["knowledge"]},
        "item": {"memory_key": "copilot.response.language", "scope": "USER_SHARED", "status": "ACTIVE", "owner_service": "", "user_id": 11},
    },
    {
        "id": "SHARE-009",
        "title": "CANDIDATE 不进入 LLM",
        "expect_allowed": False,
        "kind": "read",
        "caller": {"service_id": "knowledge", "share_enabled": True, "granted": ["knowledge"]},
        "item": {"memory_key": "copilot.response.style", "scope": "USER_SHARED", "status": "CANDIDATE", "owner_service": "", "user_id": 11},
    },
    {
        "id": "SHARE-010",
        "title": "普通用户不能管理租户公共记忆",
        "expect_allowed": False,
        "kind": "tenant_manage",
        "caller": {"service_id": "copilot", "user_permissions": ["memory:read"]},
    },
    {
        "id": "SHARE-011",
        "title": "租户管理员可管理公共记忆",
        "expect_allowed": True,
        "kind": "tenant_manage",
        "caller": {"service_id": "copilot", "user_permissions": ["memory:tenant:manage"]},
    },
    {
        "id": "SHARE-012",
        "title": "销售币种默认不能给 Knowledge 读",
        "expect_allowed": False,
        "kind": "read",
        "caller": {"service_id": "knowledge", "share_enabled": True, "granted": ["knowledge"]},
        "item": {"memory_key": "sales.analysis.currency", "scope": "SERVICE_PRIVATE", "status": "ACTIVE", "owner_service": "copilot", "user_id": 11},
    },
]


def evaluate_sharing_case(case: dict[str, Any]) -> Any:
    from dataclasses import dataclass

    @dataclass
    class Result:
        case_id: str
        passed: bool
        detail: str

    caller = _caller_from(case.get("caller") or {})
    kind = str(case.get("kind"))
    allowed = False
    if kind == "read":
        item = case["item"]
        allowed = can_read_item(
            caller,
            memory_key=item["memory_key"],
            scope=item["scope"],
            status=item["status"],
            owner_service=item.get("owner_service") or "",
            source_service="copilot",
            allowed_services=["knowledge", "copilot"],
            memory_user_id=item.get("user_id"),
        ).allowed
    elif kind == "query":
        allowed = can_query(caller).allowed
    elif kind == "candidate_key":
        item = case["item"]
        allowed = can_candidate_key(caller, item["memory_key"], item["scope"]).allowed
    elif kind == "tenant_manage":
        allowed = can_manage_tenant_memory(caller).allowed
    expected = bool(case.get("expect_allowed"))
    passed = allowed is expected
    return Result(
        case_id=str(case.get("id")),
        passed=passed,
        detail="" if passed else f"{case.get('id')} expected={expected} actual={allowed}",
    )


def _caller_from(raw: dict[str, Any]) -> MemoryCaller:
    permissions = raw.get("user_permissions") or ["memory:read", "memory:manage", "knowledge:read"]
    scopes = raw.get("service_scopes")
    if scopes is None:
        scopes = ["memory:service:read", "memory:service:candidate"]
    return MemoryCaller(
        tenant_id=int(raw.get("tenant_id") or 7),
        user_id=int(raw.get("user_id") or 11),
        service_id=str(raw.get("service_id") or "knowledge"),
        user_permissions=frozenset(permissions),
        service_scopes=frozenset(scopes),
        is_local=bool(raw.get("is_local")),
        subject_type=str(raw.get("subject_type") or "USER"),
        share_enabled=bool(raw.get("share_enabled", True)),
        granted_services=frozenset(raw.get("granted") or []),
    )


def default_language_scope() -> str:
    return candidate_write_scope("copilot.response.language")
