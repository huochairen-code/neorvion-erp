from __future__ import annotations

import os
from datetime import UTC, datetime

import pytest
from app.core.tenant import TenantContext
from app.db.base import Base
from app.memory.apply import MemoryApplyService
from app.memory.schemas import NormalizedCandidate
from app.models.conversation import Conversation
from app.models.memory import MemoryType, UserMemory
from app.repositories.memories import MemoryRepository
from neorvion_db import TenantAsyncSession
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine


def _integration_url() -> str:
    url = os.getenv("COPILOT_TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("未配置 COPILOT_TEST_DATABASE_URL，跳过 V20 真实 PostgreSQL 集成测试")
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
        permission_codes=frozenset({"copilot:use"}),
        token_jti="v20",
        token_version=1,
        authz_version=1,
    )


@pytest.mark.asyncio
async def test_memory_tenant_and_user_isolation() -> None:
    engine = create_async_engine(_integration_url())
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.drop_all)
            await connection.run_sync(Base.metadata.create_all)
        from app.db.isolation import REGISTRY

        session_a = TenantAsyncSession(2001, registry=REGISTRY, bind=engine, expire_on_commit=False, autoflush=False)
        session_b = TenantAsyncSession(2002, registry=REGISTRY, bind=engine, expire_on_commit=False, autoflush=False)
        try:
            ctx_a = _context(2001, 21)
            ctx_b = _context(2002, 22)
            session_a.add(Conversation(tenant_id=2001, user_id=21, title="a"))
            session_b.add(Conversation(tenant_id=2002, user_id=22, title="b"))
            await session_a.flush()
            await session_b.flush()
            apply_a = MemoryApplyService(session_a, ctx_a)
            await apply_a.apply_candidates(
                [
                    NormalizedCandidate(
                        memory_type=MemoryType.USER_PREFERENCE,
                        memory_key="sales.analysis.currency",
                        content="销售分析默认使用人民币",
                        value={"currency": "CNY"},
                        confidence=0.99,
                        explicit=True,
                        inferred=False,
                        evidence_message_ids=[1],
                        operation="UPSERT",
                        auto_save=True,
                    )
                ],
                conversation_id=None,
                business_task_id=None,
                agent_run_id=None,
                user_message_id=None,
                extraction_job_id=None,
                user_text="以后进行销售分析时，金额默认使用人民币。",
                evidence_at=datetime.now(UTC),
            )
            await session_a.commit()
            repo_b = MemoryRepository(session_b, 2002, 22)
            visible = await repo_b.active_memories()
            assert visible == []
            other_user = TenantAsyncSession(
                2001,
                registry=REGISTRY,
                bind=engine,
                expire_on_commit=False,
                autoflush=False,
            )
            try:
                repo_other = MemoryRepository(other_user, 2001, 99)
                assert await repo_other.active_memories() == []
                owned = MemoryRepository(session_a, 2001, 21)
                rows = await owned.active_memories()
                assert len(rows) == 1
                assert rows[0].memory_key == "sales.analysis.currency"
            finally:
                await other_user.close()
        finally:
            await session_a.close()
            await session_b.close()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_deleted_memory_not_resurrected_by_old_job() -> None:
    engine = create_async_engine(_integration_url())
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.drop_all)
            await connection.run_sync(Base.metadata.create_all)
        from app.db.isolation import REGISTRY

        session = TenantAsyncSession(2003, registry=REGISTRY, bind=engine, expire_on_commit=False)
        try:
            ctx = _context(2003, 31)
            apply = MemoryApplyService(session, ctx)
            candidate = NormalizedCandidate(
                memory_type=MemoryType.USER_PREFERENCE,
                memory_key="sales.analysis.currency",
                content="销售分析默认使用人民币",
                value={"currency": "CNY"},
                confidence=0.99,
                explicit=True,
                inferred=False,
                evidence_message_ids=[1],
                operation="UPSERT",
                auto_save=True,
            )
            await apply.apply_candidates(
                [candidate],
                conversation_id=None,
                business_task_id=None,
                agent_run_id=None,
                user_message_id=None,
                extraction_job_id=None,
                user_text="以后进行销售分析时，金额默认使用人民币。",
                evidence_at=datetime.now(UTC),
            )
            repo = MemoryRepository(session, 2003, 31)
            active = (await repo.active_memories())[0]
            active.status = "DELETED"
            active.deleted_at = datetime.now(UTC)
            await session.commit()
            old_time = datetime(2026, 1, 1, tzinfo=UTC)
            await apply.apply_candidates(
                [candidate],
                conversation_id=None,
                business_task_id=None,
                agent_run_id=None,
                user_message_id=None,
                extraction_job_id=None,
                user_text="以后进行销售分析时，金额默认使用人民币。",
                evidence_at=old_time,
            )
            await session.commit()
            rows = list(
                (
                    await session.scalars(
                        select(UserMemory).where(
                            UserMemory.tenant_id == 2003,
                            UserMemory.user_id == 31,
                            UserMemory.status == "ACTIVE",
                        )
                    )
                ).all()
            )
            assert rows == []
        finally:
            await session.close()
    finally:
        await engine.dispose()
