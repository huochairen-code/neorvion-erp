"""用户记忆管理：查看、确认、修改、删除、开关。与自动提取写入共用同一套行锁。"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.core.tenant import TenantContext
from app.models.memory import MemoryStatus, UserMemory
from app.repositories.memories import MemoryRepository
from app.schemas.memory import (
    MemoryExtractionJobOut,
    MemoryJobListOut,
    MemoryListOut,
    MemorySettingsOut,
    MemorySourceOut,
    UserMemoryOut,
    UserMemoryPatch,
)


class MemoryService:
    def __init__(self, session: AsyncSession, context: TenantContext) -> None:
        self.session = session
        self.context = context
        self.repo = MemoryRepository(session, context.tenant_id, context.user_id)

    async def list_memories(
        self,
        *,
        memory_type: str | None,
        status: str | None,
        page: int,
        page_size: int,
    ) -> MemoryListOut:
        rows, total = await self.repo.list_memories(
            memory_type=memory_type, status=status, page=page, page_size=page_size
        )
        items = [await self._to_out(row) for row in rows]
        return MemoryListOut(items=items, total=total, page=page, page_size=page_size)

    async def get_memory(self, memory_id: int) -> UserMemoryOut:
        row = await self._require(memory_id)
        return await self._to_out(row)

    async def patch_memory(self, memory_id: int, payload: UserMemoryPatch) -> UserMemoryOut:
        row = await self._require(memory_id, lock=True)
        if row.status in {MemoryStatus.DELETED.value, MemoryStatus.SUPERSEDED.value}:
            raise AppError("已删除或已替代的记忆不能直接修改", code=40992, status_code=409)
        previous = row.content
        if payload.content is not None:
            row.content = payload.content
        if payload.structured_value is not None:
            row.structured_value = payload.structured_value
        row.source = "USER"
        await self.repo.add_revision(
            row,
            operation="PATCH",
            actor="USER",
            from_status=row.status,
            from_content=previous,
        )
        await self.session.commit()
        return await self._to_out(row)

    async def confirm_memory(self, memory_id: int) -> UserMemoryOut:
        row = await self._require(memory_id, lock=True)
        if row.status != MemoryStatus.CANDIDATE.value:
            raise AppError("只有待确认记忆可以确认", code=40993, status_code=409)
        siblings = await self.repo.lock_key_rows(row.memory_key)
        active = next((item for item in siblings if item.status == MemoryStatus.ACTIVE.value), None)
        now = datetime.now(UTC)
        if active is not None and active.id != row.id:
            previous = active.status
            previous_content = active.content
            active.status = MemoryStatus.SUPERSEDED.value
            await self.repo.add_revision(
                active,
                operation="SUPERSEDE",
                actor="USER",
                from_status=previous,
                from_content=previous_content,
            )
            row.version = active.version + 1
            row.supersedes_id = active.id
        row.status = MemoryStatus.ACTIVE.value
        row.last_confirmed_at = now
        row.source = "USER"
        row.explicit = True
        await self.repo.add_revision(
            row,
            operation="CONFIRM",
            actor="USER",
            from_status=MemoryStatus.CANDIDATE.value,
            from_content=row.content,
        )
        await self.session.commit()
        return await self._to_out(row)

    async def reject_memory(self, memory_id: int) -> UserMemoryOut:
        row = await self._require(memory_id, lock=True)
        if row.status != MemoryStatus.CANDIDATE.value:
            raise AppError("只有待确认记忆可以拒绝", code=40993, status_code=409)
        previous = row.status
        row.status = MemoryStatus.DELETED.value
        row.deleted_at = datetime.now(UTC)
        await self.repo.add_revision(
            row,
            operation="REJECT",
            actor="USER",
            from_status=previous,
            from_content=row.content,
        )
        await self.session.commit()
        return await self._to_out(row)

    async def delete_memory(self, memory_id: int) -> UserMemoryOut:
        """删除有效记忆。与关闭自动提取不同：已有记忆进入 DELETED 墓碑，旧任务重放不得复活。"""
        row = await self._require(memory_id, lock=True)
        if row.status == MemoryStatus.DELETED.value:
            return await self._to_out(row)
        previous = row.status
        row.status = MemoryStatus.DELETED.value
        row.deleted_at = datetime.now(UTC)
        await self.repo.add_revision(
            row,
            operation="DELETE",
            actor="USER",
            from_status=previous,
            from_content=row.content,
        )
        await self.session.commit()
        return await self._to_out(row)

    async def settings(self) -> MemorySettingsOut:
        row = await self.repo.get_or_create_settings()
        await self.session.commit()
        return MemorySettingsOut(auto_extract_enabled=bool(row.auto_extract_enabled))

    async def patch_settings(self, enabled: bool) -> MemorySettingsOut:
        row = await self.repo.get_or_create_settings()
        row.auto_extract_enabled = enabled
        await self.session.commit()
        return MemorySettingsOut(auto_extract_enabled=bool(row.auto_extract_enabled))

    async def list_jobs(self, page: int, page_size: int) -> MemoryJobListOut:
        rows, total = await self.repo.list_jobs(page=page, page_size=page_size)
        return MemoryJobListOut(
            items=[MemoryExtractionJobOut.model_validate(row, from_attributes=True) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def source_conversation_id(self, memory_id: int, conversation_id: int) -> int:
        """来源跳转必须再次校验当前用户与租户，且会话仍有效。"""
        await self._require(memory_id)
        conversation = await self.repo.owned_conversation(conversation_id)
        if conversation is None:
            raise AppError("来源会话不存在或已删除", code=40494, status_code=404)
        sources = await self.repo.sources_for(memory_id)
        if not any(item.conversation_id == conversation_id for item in sources):
            raise AppError("来源会话不存在或已删除", code=40494, status_code=404)
        return conversation.id

    async def _require(self, memory_id: int, *, lock: bool = False) -> UserMemory:
        row = await self.repo.get_memory(memory_id, lock=lock)
        if row is None:
            raise AppError("记忆不存在", code=40491, status_code=404)
        return row

    async def _to_out(self, row: UserMemory) -> UserMemoryOut:
        sources = await self.repo.sources_for(row.id)
        payload = []
        for item in sources:
            accessible = False
            if item.conversation_id is not None:
                conversation = await self.repo.owned_conversation(item.conversation_id)
                accessible = conversation is not None
            payload.append(
                MemorySourceOut(
                    id=item.id,
                    conversation_id=item.conversation_id if accessible else item.conversation_id,
                    business_task_id=item.business_task_id if accessible else None,
                    agent_run_id=item.agent_run_id if accessible else None,
                    message_id=item.message_id if accessible else None,
                    extraction_job_id=item.extraction_job_id,
                    created_at=item.created_at,
                    conversation_accessible=accessible,
                )
            )
        return UserMemoryOut(
            id=row.id,
            memory_type=row.memory_type,
            memory_key=row.memory_key,
            content=row.content,
            structured_value=dict(row.structured_value or {}),
            status=row.status,
            source=row.source,
            explicit=bool(row.explicit),
            confidence=row.confidence,
            version=row.version,
            last_confirmed_at=row.last_confirmed_at,
            created_at=row.created_at,
            updated_at=row.updated_at,
            sources=payload,
        )
