from __future__ import annotations

import os

import pytest
from app.core.tenant import TenantContext
from app.db.base import Base
from app.memory.apply import MemoryApplyService
from app.memory.catalog import SERVICE_COPILOT, SERVICE_KNOWLEDGE
from app.memory.gateway import MemoryGateway, local_copilot_caller
from app.memory.policy import MemoryCaller
from app.memory.schemas import NormalizedCandidate
from app.models.conversation import Conversation
from app.models.memory import MemoryScope, MemoryType, UserMemory
from neorvion_db import TenantAsyncSession
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine


def _integration_url() -> str:
    url = os.getenv("COPILOT_TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("未配置 COPILOT_TEST_DATABASE_URL，跳过 V21 真实 PostgreSQL 集成测试")
    name = make_url(url).database or ""
    if not name.endswith("_test"):
        pytest.fail("COPILOT_TEST_DATABASE_URL 必须指向名称以 _test 结尾的专用测试数据库")
    return url


def _context(tenant_id: int, user_id: int) -> TenantContext:
    return TenantContext(
        user_id=user_id,
        tenant_id=tenant_id,
        member_id=1,
        is_owner=False,
        role="OPERATOR",
        role_codes=("OPERATOR",),
        permission_codes=frozenset({"copilot:use", "memory:read", "memory:manage"}),
        token_jti="v21",
        token_version=1,
        authz_version=1,
    )


def _candidate(**overrides) -> NormalizedCandidate:
    payload = dict(
        memory_type=MemoryType.USER_PREFERENCE,
        memory_key="copilot.response.language",
        content="默认使用中文，解释尽量通俗",
        value={"language": "zh"},
        confidence=1.0,
        explicit=True,
        inferred=False,
        evidence_message_ids=[],
        operation="UPSERT",
        auto_save=False,
    )
    payload.update(overrides)
    return NormalizedCandidate(**payload)


@pytest.mark.asyncio
async def test_v21_scope_namespace_and_share_revocation() -> None:
    engine = create_async_engine(_integration_url())
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.drop_all)
            await connection.run_sync(Base.metadata.create_all)
        from app.db.isolation import REGISTRY

        session = TenantAsyncSession(2101, registry=REGISTRY, bind=engine, expire_on_commit=False, autoflush=False)
        try:
            ctx = _context(2101, 41)
            session.add(Conversation(tenant_id=2101, user_id=41, title="v21"))
            await session.flush()
            apply = MemoryApplyService(session, ctx)
            await apply.apply_candidates(
                [_candidate(auto_save=True, memory_key="copilot.response.language")],
                conversation_id=None,
                business_task_id=None,
                agent_run_id=None,
                user_message_id=None,
                extraction_job_id=None,
                user_text="以后用中文",
                evidence_at=None,
                scope=MemoryScope.SERVICE_PRIVATE.value,
                source_service=SERVICE_COPILOT,
                owner_service=SERVICE_COPILOT,
            )
            await apply.apply_candidates(
                [_candidate(memory_key="copilot.response.language", content="默认英文")],
                conversation_id=None,
                business_task_id=None,
                agent_run_id=None,
                user_message_id=None,
                extraction_job_id=None,
                user_text="保存英文偏好",
                evidence_at=None,
                actor="USER",
                source_kind="USER",
                scope=MemoryScope.USER_SHARED.value,
                source_service=SERVICE_KNOWLEDGE,
                owner_service="",
                force_candidate=True,
            )
            await session.commit()
            rows = list(
                (
                    await session.scalars(
                        select(UserMemory).where(
                            UserMemory.tenant_id == 2101,
                            UserMemory.user_id == 41,
                            UserMemory.memory_key == "copilot.response.language",
                        )
                    )
                ).all()
            )
            scopes = {row.scope for row in rows}
            assert MemoryScope.SERVICE_PRIVATE.value in scopes
            assert MemoryScope.USER_SHARED.value in scopes

            from app.memory.service import MemoryService

            service = MemoryService(session, ctx)
            shared = next(item for item in rows if item.scope == MemoryScope.USER_SHARED.value)
            shared.status = "ACTIVE"
            await session.flush()
            await service.share_memory(shared.id, SERVICE_KNOWLEDGE, enabled=True)
            knowledge = MemoryCaller(
                tenant_id=2101,
                user_id=41,
                service_id=SERVICE_KNOWLEDGE,
                user_permissions=frozenset({"memory:read", "knowledge:read"}),
                service_scopes=frozenset({"memory:service:read"}),
                share_enabled=True,
                granted_services=frozenset({SERVICE_KNOWLEDGE}),
            )
            items, _tokens, _reason = await MemoryGateway(session, knowledge).query(
                memory_keys=["copilot.response.language"]
            )
            assert any(item.memory_key == "copilot.response.language" for item in items)
            await service.patch_grant(SERVICE_KNOWLEDGE, enabled=False)
            knowledge_revoked = MemoryCaller(
                tenant_id=2101,
                user_id=41,
                service_id=SERVICE_KNOWLEDGE,
                user_permissions=frozenset({"memory:read", "knowledge:read"}),
                service_scopes=frozenset({"memory:service:read"}),
                share_enabled=True,
                granted_services=frozenset(),
            )
            empty, _, _ = await MemoryGateway(session, knowledge_revoked).query(
                memory_keys=["copilot.response.language"]
            )
            assert empty == []
            local_items, _, _ = await MemoryGateway(session, local_copilot_caller(ctx)).query(
                current_message="请用中文回答"
            )
            assert local_items
        finally:
            await session.close()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_v21_candidate_idempotency() -> None:
    engine = create_async_engine(_integration_url())
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.drop_all)
            await connection.run_sync(Base.metadata.create_all)
        from app.db.isolation import REGISTRY

        session = TenantAsyncSession(2102, registry=REGISTRY, bind=engine, expire_on_commit=False, autoflush=False)
        try:
            caller = MemoryCaller(
                tenant_id=2102,
                user_id=42,
                service_id=SERVICE_KNOWLEDGE,
                user_permissions=frozenset({"memory:manage", "knowledge:read"}),
                service_scopes=frozenset({"memory:service:candidate"}),
            )
            gateway = MemoryGateway(session, caller)
            first = await gateway.submit_candidate(
                memory_key="copilot.response.style",
                content="解释尽量通俗",
                structured_value={},
                request_id="req-v21-idem-001",
            )
            second = await gateway.submit_candidate(
                memory_key="copilot.response.style",
                content="解释尽量通俗",
                structured_value={},
                request_id="req-v21-idem-001",
            )
            assert second["idempotent"] is True
            assert second["memory_id"] == first["memory_id"]
        finally:
            await session.close()
    finally:
        await engine.dispose()
