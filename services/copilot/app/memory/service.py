"""用户记忆管理：查看、确认、修改、删除、开关。与自动提取写入共用同一套行锁。"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.core.tenant import TenantContext
from app.memory.catalog import SERVICE_COPILOT, get_spec, known_service
from app.memory.gateway import local_copilot_caller
from app.memory.policy import can_manage_tenant_memory
from app.models.memory import MemoryScope, MemoryStatus, TenantMemory, UserMemory
from app.repositories.memories import MemoryRepository
from app.schemas.memory import (
    MemoryExtractionJobOut,
    MemoryGrantOut,
    MemoryJobListOut,
    MemoryListOut,
    MemorySettingsOut,
    MemorySourceOut,
    TenantMemoryIn,
    TenantMemoryOut,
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
        if payload.scope is not None:
            await self._apply_scope(row, payload.scope)
        if payload.allowed_services is not None:
            await self._apply_allowed_services(row, payload.allowed_services)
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
        grants = await self.repo.list_grants()
        await self.session.commit()
        return MemorySettingsOut(
            auto_extract_enabled=bool(row.auto_extract_enabled),
            cross_service_share_enabled=bool(row.cross_service_share_enabled),
            grants=[
                MemoryGrantOut(
                    target_service=item.target_service,
                    status=item.status,
                    granted_at=item.granted_at,
                    revoked_at=item.revoked_at,
                )
                for item in grants
            ],
        )

    async def patch_settings(
        self,
        *,
        auto_extract_enabled: bool | None = None,
        cross_service_share_enabled: bool | None = None,
    ) -> MemorySettingsOut:
        row = await self.repo.get_or_create_settings()
        if auto_extract_enabled is not None:
            row.auto_extract_enabled = auto_extract_enabled
        if cross_service_share_enabled is not None:
            row.cross_service_share_enabled = cross_service_share_enabled
        await self.session.commit()
        return await self.settings()

    async def share_memory(self, memory_id: int, target_service: str, *, enabled: bool) -> UserMemoryOut:
        if not known_service(target_service):
            raise AppError("未知的目标服务", code=40095, status_code=400)
        row = await self._require(memory_id, lock=True)
        if row.status in {MemoryStatus.DELETED.value, MemoryStatus.SUPERSEDED.value}:
            raise AppError("已删除或已替代的记忆不能共享", code=40992, status_code=409)
        spec = get_spec(row.memory_key)
        if spec is None or target_service not in spec.readable_services:
            raise AppError("该记忆不能授权给目标服务", code=40383, status_code=403)
        if MemoryScope.USER_SHARED.value not in spec.allowed_scopes:
            raise AppError("该记忆不能跨服务共享", code=40384, status_code=403)
        settings_row = await self.repo.get_or_create_settings()
        if enabled:
            settings_row.cross_service_share_enabled = True
            await self._apply_scope(row, MemoryScope.USER_SHARED.value)
            allowed = {str(item) for item in (row.allowed_services or []) if str(item)}
            allowed.add(target_service)
            allowed.add(SERVICE_COPILOT)
            row.allowed_services = sorted(allowed)
            await self.repo.upsert_grant(SERVICE_COPILOT, enabled=True)
            await self.repo.upsert_grant(target_service, enabled=True)
            await self.repo.add_revision(
                row,
                operation="SHARE",
                actor="USER",
                from_status=row.status,
                from_content=row.content,
            )
        else:
            allowed = [str(item) for item in (row.allowed_services or []) if item != target_service]
            row.allowed_services = allowed
            await self.repo.add_revision(
                row,
                operation="UNSHARE",
                actor="USER",
                from_status=row.status,
                from_content=row.content,
            )
        await self.session.commit()
        return await self._to_out(row)

    async def patch_grant(self, target_service: str, *, enabled: bool) -> MemorySettingsOut:
        if not known_service(target_service):
            raise AppError("未知的目标服务", code=40095, status_code=400)
        settings_row = await self.repo.get_or_create_settings()
        if enabled:
            settings_row.cross_service_share_enabled = True
        await self.repo.upsert_grant(target_service, enabled=enabled)
        await self.session.commit()
        return await self.settings()

    async def list_tenant_memories(self) -> list[TenantMemoryOut]:
        rows = await self.repo.list_tenant_memories()
        return [TenantMemoryOut.model_validate(row, from_attributes=True) for row in rows]

    async def create_tenant_memory(self, payload: TenantMemoryIn) -> TenantMemoryOut:
        caller = local_copilot_caller(self.context)
        decision = can_manage_tenant_memory(caller)
        if not decision.allowed:
            raise AppError("无权管理租户公共记忆", code=40385, status_code=403)
        spec = get_spec(payload.memory_key)
        if spec is None:
            raise AppError("不支持的记忆键", code=40091, status_code=400)
        if MemoryScope.TENANT_SHARED.value not in spec.allowed_scopes:
            raise AppError("该记忆不能作为租户公共记忆", code=40386, status_code=403)
        rows = await self.repo.lock_tenant_key(payload.memory_key)
        active = next((item for item in rows if item.status == MemoryStatus.ACTIVE.value), None)
        now = datetime.now(UTC)
        if active is not None:
            active.status = MemoryStatus.SUPERSEDED.value
            active.deleted_at = now
        row = TenantMemory(
            tenant_id=self.context.tenant_id,
            memory_type=spec.memory_type.value,
            memory_key=payload.memory_key,
            content=payload.content.strip(),
            structured_value=dict(payload.structured_value or {}),
            status=MemoryStatus.ACTIVE.value,
            source_service=SERVICE_COPILOT,
            version=(active.version + 1) if active is not None else 1,
            created_by=self.context.user_id,
            updated_by=self.context.user_id,
        )
        self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        return TenantMemoryOut.model_validate(row, from_attributes=True)

    async def delete_tenant_memory(self, memory_id: int) -> TenantMemoryOut:
        caller = local_copilot_caller(self.context)
        if not can_manage_tenant_memory(caller).allowed:
            raise AppError("无权管理租户公共记忆", code=40385, status_code=403)
        row = await self.repo.get_tenant_memory(memory_id, lock=True)
        if row is None:
            raise AppError("租户公共记忆不存在", code=40495, status_code=404)
        row.status = MemoryStatus.DELETED.value
        row.deleted_at = datetime.now(UTC)
        row.updated_by = self.context.user_id
        await self.session.commit()
        return TenantMemoryOut.model_validate(row, from_attributes=True)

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
            scope=row.scope,
            source_service=row.source_service,
            owner_service=row.owner_service,
            allowed_services=list(row.allowed_services or []),
        )

    async def _apply_scope(self, row: UserMemory, scope: str) -> None:
        if scope == MemoryScope.GLOBAL.value:
            raise AppError("不开放跨租户全局记忆", code=40094, status_code=400)
        if scope == MemoryScope.TENANT_SHARED.value:
            raise AppError("个人记忆不能提升为租户公共记忆", code=40386, status_code=403)
        spec = get_spec(row.memory_key)
        if spec is None or scope not in spec.allowed_scopes:
            raise AppError("该记忆不能使用该作用域", code=40384, status_code=403)
        if row.scope == scope:
            return
        previous = row.scope
        if scope == MemoryScope.USER_SHARED.value:
            row.owner_service = ""
        else:
            row.owner_service = row.source_service or SERVICE_COPILOT
        row.scope = scope
        await self.repo.add_revision(
            row,
            operation="SCOPE",
            actor="USER",
            from_status=previous,
            from_content=row.content,
        )

    async def _apply_allowed_services(self, row: UserMemory, services: list[str]) -> None:
        cleaned = []
        for item in services:
            if not known_service(item):
                raise AppError("未知的目标服务", code=40095, status_code=400)
            if item not in cleaned:
                cleaned.append(item)
        row.allowed_services = cleaned
