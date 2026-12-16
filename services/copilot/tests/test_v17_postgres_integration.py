from __future__ import annotations

import os

import pytest
from app.business_tasks.service import BusinessTaskService
from app.core.tenant import TenantContext
from app.db.base import Base
from app.db.isolation import REGISTRY
from app.models.conversation import Conversation, Message, MessageStatus
from neorvion_db import TenantAsyncSession
from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine


def _integration_url() -> str:
    url = os.getenv("COPILOT_TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("未配置 COPILOT_TEST_DATABASE_URL，跳过 V17 真实 PostgreSQL 集成测试")
    name = make_url(url).database or ""
    if not name.endswith("_test"):
        pytest.fail("COPILOT_TEST_DATABASE_URL 必须指向名称以 _test 结尾的专用测试数据库")
    return url


def _context(tenant_id: int = 1701, user_id: int = 17001) -> TenantContext:
    return TenantContext(
        user_id=user_id,
        tenant_id=tenant_id,
        member_id=1,
        is_owner=False,
        role="OPERATOR",
        role_codes=("OPERATOR",),
        permission_codes=frozenset({"copilot:use"}),
        token_jti="v17",
        token_version=1,
        authz_version=1,
    )


@pytest.mark.asyncio
async def test_v17_task_constraints_and_isolation() -> None:
    engine = create_async_engine(_integration_url())
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.drop_all)
            await connection.run_sync(Base.metadata.create_all)
            names = (
                await connection.execute(
                    text("SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename = 'copilot_business_tasks'")
                )
            ).scalars().all()
            assert names == ["copilot_business_tasks"]
        session = TenantAsyncSession(1701, registry=REGISTRY, bind=engine, expire_on_commit=False, autoflush=False)
        other = TenantAsyncSession(1702, registry=REGISTRY, bind=engine, expire_on_commit=False, autoflush=False)
        try:
            owner = _context()
            conversation = Conversation(tenant_id=1701, user_id=17001, title="V17")
            session.add(conversation)
            await session.flush()
            user = Message(
                tenant_id=1701,
                user_id=17001,
                conversation_id=conversation.id,
                role="user",
                content="查订单 SO1",
                status=MessageStatus.COMPLETED.value,
                client_request_id="v17-a" * 2,
                request_id="req-a",
            )
            assistant = Message(
                tenant_id=1701,
                user_id=17001,
                conversation_id=conversation.id,
                role="assistant",
                content="",
                status=MessageStatus.RUNNING.value,
                client_request_id="v17-a" * 2,
                request_id="req-a",
            )
            session.add_all([user, assistant])
            await session.flush()
            service = BusinessTaskService(session, owner)
            resolution, task = await service.resolve_and_apply(
                conversation_id=conversation.id,
                text="查订单 SO1",
                request_id="req-a",
                user_message_id=user.id,
                assistant_message_id=assistant.id,
            )
            assert resolution.relation == "NEW_TASK"
            assert task is not None
            await session.commit()
            follow, same = await service.resolve_and_apply(
                conversation_id=conversation.id,
                text="查它的库存",
                request_id="req-b",
                user_message_id=None,
                assistant_message_id=None,
            )
            assert follow.relation == "CONTINUE_TASK"
            assert same is not None and same.id == task.id
            stranger = BusinessTaskService(other, _context(tenant_id=1702, user_id=99))
            stolen = await stranger.repo.get_owned(conversation.id, task.id)
            assert stolen is None
            bumped = await service.repo.update_if_version(conversation.id, task.id, 999, goal="late")
            assert bumped is False
        finally:
            await session.close()
            await other.close()
    finally:
        await engine.dispose()
