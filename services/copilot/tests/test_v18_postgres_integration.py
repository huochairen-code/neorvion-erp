from __future__ import annotations

import os

import pytest
from app.core.tenant import TenantContext
from app.db.base import Base
from app.db.isolation import REGISTRY
from app.models.business_task import BusinessTask
from app.models.context import ContextSnapshot, TaskSummary
from app.models.conversation import Conversation, Message, MessageStatus
from neorvion_db import TenantAsyncSession
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine


def _integration_url() -> str:
    url = os.getenv("COPILOT_TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("未配置 COPILOT_TEST_DATABASE_URL，跳过 V18 真实 PostgreSQL 集成测试")
    name = make_url(url).database or ""
    if not name.endswith("_test"):
        pytest.fail("COPILOT_TEST_DATABASE_URL 必须指向名称以 _test 结尾的专用测试数据库")
    return url


def _context(tenant_id: int = 1801, user_id: int = 18001) -> TenantContext:
    return TenantContext(
        user_id=user_id,
        tenant_id=tenant_id,
        member_id=1,
        is_owner=False,
        role="OPERATOR",
        role_codes=("OPERATOR",),
        permission_codes=frozenset({"copilot:use"}),
        token_jti="v18",
        token_version=1,
        authz_version=1,
    )


@pytest.mark.asyncio
async def test_v18_summary_snapshot_isolation() -> None:
    engine = create_async_engine(_integration_url())
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.drop_all)
            await connection.run_sync(Base.metadata.create_all)
            names = (
                await connection.execute(
                    text(
                        "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                        "AND tablename IN ('copilot_task_summaries','copilot_context_snapshots')"
                    )
                )
            ).scalars().all()
            assert set(names) == {"copilot_task_summaries", "copilot_context_snapshots"}
        session = TenantAsyncSession(1801, registry=REGISTRY, bind=engine, expire_on_commit=False, autoflush=False)
        other = TenantAsyncSession(1802, registry=REGISTRY, bind=engine, expire_on_commit=False, autoflush=False)
        try:
            conversation = Conversation(tenant_id=1801, user_id=18001, title="V18")
            session.add(conversation)
            await session.flush()
            user = Message(
                tenant_id=1801,
                user_id=18001,
                conversation_id=conversation.id,
                role="user",
                content="查订单",
                status=MessageStatus.COMPLETED.value,
                client_request_id="v18-user-1",
                request_id="req-1",
            )
            assistant = Message(
                tenant_id=1801,
                user_id=18001,
                conversation_id=conversation.id,
                role="assistant",
                content="ok",
                status=MessageStatus.COMPLETED.value,
                client_request_id="v18-asst-1",
                request_id="req-1",
            )
            session.add_all([user, assistant])
            await session.flush()
            task = BusinessTask(
                tenant_id=1801,
                user_id=18001,
                conversation_id=conversation.id,
                origin_message_id=user.id,
                goal="查订单",
                task_type="sales_order.query",
                entity_refs=[{"kind": "sales_order", "value": "SO1", "trusted": True}],
            )
            session.add(task)
            await session.flush()
            summary = TaskSummary(
                tenant_id=1801,
                user_id=18001,
                conversation_id=conversation.id,
                business_task_id=task.id,
                version=1,
                status="READY",
                content="任务目标：查订单",
                covered_through_message_id=assistant.id,
                source_message_ids=[user.id, assistant.id],
                model_name="extractive",
            )
            snap = ContextSnapshot(
                tenant_id=1801,
                user_id=18001,
                conversation_id=conversation.id,
                message_id=assistant.id,
                business_task_id=task.id,
                schema_version="v18",
                stage="execution",
                payload={"business_task_id": task.id, "history_message_count": 2},
            )
            session.add_all([summary, snap])
            await session.commit()
            from sqlalchemy import select

            stolen = await other.scalar(select(TaskSummary).where(TaskSummary.id == summary.id))
            assert stolen is None
            visible = await session.scalar(select(TaskSummary).where(TaskSummary.business_task_id == task.id))
            assert visible is not None
            assert visible.content.startswith("任务目标")
        finally:
            await session.close()
            await other.close()
    finally:
        await engine.dispose()
