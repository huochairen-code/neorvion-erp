"""业务 Task 的租户隔离查询。所有读写都绑定 tenant/user/conversation。"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.business_task import BusinessTask
from app.models.conversation import Conversation, Message


class BusinessTaskRepository:
    def __init__(self, session: AsyncSession, tenant_id: int, user_id: int) -> None:
        self.session = session
        self.tenant_id = tenant_id
        self.user_id = user_id

    def _owned(self, conversation_id: int):
        return (
            BusinessTask.tenant_id == self.tenant_id,
            BusinessTask.user_id == self.user_id,
            BusinessTask.conversation_id == conversation_id,
        )

    async def get_owned(self, conversation_id: int, task_id: int, *, lock: bool = False) -> BusinessTask | None:
        statement = select(BusinessTask).where(*self._owned(conversation_id), BusinessTask.id == task_id)
        if lock:
            statement = statement.with_for_update()
        return await self.session.scalar(statement)

    async def list_recent(self, conversation_id: int, *, limit: int = 20) -> list[BusinessTask]:
        return list(
            (
                await self.session.scalars(
                    select(BusinessTask)
                    .where(*self._owned(conversation_id))
                    .order_by(BusinessTask.updated_at.desc(), BusinessTask.id.desc())
                    .limit(limit)
                )
            ).all()
        )

    async def create(
        self,
        *,
        conversation_id: int,
        origin_message_id: int | None,
        goal: str,
        task_type: str,
        entity_refs: list[dict],
        confirmed_params: dict | None = None,
        missing_params: list[str] | None = None,
        constraints: dict | None = None,
        status: str = "ACTIVE",
        expires_at: datetime | None = None,
    ) -> BusinessTask:
        row = BusinessTask(
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            conversation_id=conversation_id,
            origin_message_id=origin_message_id,
            status=status,
            goal=goal[:4000],
            task_type=task_type[:64],
            entity_refs=entity_refs,
            confirmed_params=confirmed_params or {},
            missing_params=missing_params or [],
            constraints=constraints or {},
            version=1,
            expires_at=expires_at,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def update_if_version(
        self,
        conversation_id: int,
        task_id: int,
        expected_version: int,
        **values,
    ) -> bool:
        """乐观锁更新。版本不匹配时返回 False，调用方不得覆盖新状态。"""
        values = {key: value for key, value in values.items() if value is not None or key in values}
        payload = dict(values)
        payload["version"] = expected_version + 1
        payload["updated_at"] = datetime.now(UTC)
        result = await self.session.execute(
            update(BusinessTask)
            .where(
                *self._owned(conversation_id),
                BusinessTask.id == task_id,
                BusinessTask.version == expected_version,
            )
            .values(**payload)
        )
        return bool(result.rowcount)

    async def stamp_messages(
        self, conversation_id: int, message_ids: list[int], task_id: int
    ) -> None:
        if not message_ids:
            return
        await self.session.execute(
            update(Message)
            .where(
                Message.tenant_id == self.tenant_id,
                Message.user_id == self.user_id,
                Message.conversation_id == conversation_id,
                Message.id.in_(message_ids),
            )
            .values(business_task_id=task_id)
        )

    async def set_focus(self, conversation_id: int, task_id: int | None) -> None:
        await self.session.execute(
            update(Conversation)
            .where(
                Conversation.tenant_id == self.tenant_id,
                Conversation.user_id == self.user_id,
                Conversation.id == conversation_id,
            )
            .values(active_task_id=task_id)
        )

    async def message_task_id(self, conversation_id: int, message_id: int) -> int | None:
        row = await self.session.scalar(
            select(Message.business_task_id).where(
                Message.tenant_id == self.tenant_id,
                Message.user_id == self.user_id,
                Message.conversation_id == conversation_id,
                Message.id == message_id,
            )
        )
        return int(row) if row is not None else None
