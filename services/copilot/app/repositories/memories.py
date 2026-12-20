"""长期记忆数据访问。所有查询都带 tenant_id + user_id，不能只信前端参数。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import Select, and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.conversation import Conversation, ConversationStatus, Message
from app.models.memory import (
    MemoryAccessAudit,
    MemoryCandidateIdempotency,
    MemoryExtractionJob,
    MemoryRevision,
    MemoryShareGrant,
    MemorySource,
    TenantMemory,
    UserMemory,
    UserMemorySetting,
)


class MemoryRepository:
    def __init__(self, session: AsyncSession, tenant_id: int, user_id: int) -> None:
        self.session = session
        self.tenant_id = tenant_id
        self.user_id = user_id

    def _owned_memories(self) -> list:
        return [
            UserMemory.tenant_id == self.tenant_id,
            UserMemory.user_id == self.user_id,
        ]

    async def settings(self) -> UserMemorySetting | None:
        return await self.session.scalar(
            select(UserMemorySetting).where(
                UserMemorySetting.tenant_id == self.tenant_id,
                UserMemorySetting.user_id == self.user_id,
            )
        )

    async def get_or_create_settings(self) -> UserMemorySetting:
        row = await self.settings()
        if row is not None:
            return row
        row = UserMemorySetting(
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            auto_extract_enabled=True,
            cross_service_share_enabled=False,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def auto_extract_enabled(self) -> bool:
        row = await self.settings()
        if row is None:
            return True
        return bool(row.auto_extract_enabled)

    async def list_memories(
        self,
        *,
        memory_type: str | None = None,
        status: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[UserMemory], int]:
        filters = list(self._owned_memories())
        if memory_type:
            filters.append(UserMemory.memory_type == memory_type)
        if status:
            filters.append(UserMemory.status == status)
        else:
            filters.append(UserMemory.status.in_(("ACTIVE", "CANDIDATE")))
        statement: Select[tuple[UserMemory]] = (
            select(UserMemory).where(*filters).order_by(UserMemory.updated_at.desc())
        )
        total = int(await self.session.scalar(select(func.count()).select_from(statement.subquery())) or 0)
        rows = list(
            (
                await self.session.scalars(statement.offset((page - 1) * page_size).limit(page_size))
            ).all()
        )
        return rows, total

    async def get_memory(self, memory_id: int, *, lock: bool = False) -> UserMemory | None:
        statement = select(UserMemory).where(
            UserMemory.id == memory_id,
            *self._owned_memories(),
        )
        if lock:
            statement = statement.with_for_update()
        return await self.session.scalar(statement)

    async def lock_key_rows(
        self,
        memory_key: str,
        *,
        scope: str = "SERVICE_PRIVATE",
        owner_service: str = "copilot",
    ) -> list[UserMemory]:
        """锁定同一命名空间 Key 的现行版本，防止并发写出多条 ACTIVE。"""
        rows = list(
            (
                await self.session.scalars(
                    select(UserMemory)
                    .where(
                        *self._owned_memories(),
                        UserMemory.memory_key == memory_key,
                        UserMemory.scope == scope,
                        UserMemory.owner_service == owner_service,
                        UserMemory.status.in_(("ACTIVE", "CANDIDATE", "DELETED")),
                    )
                    .order_by(UserMemory.id.desc())
                    .with_for_update()
                )
            ).all()
        )
        return rows

    async def active_memories(self, *, limit: int = 50) -> list[UserMemory]:
        return list(
            (
                await self.session.scalars(
                    select(UserMemory)
                    .where(*self._owned_memories(), UserMemory.status == "ACTIVE")
                    .order_by(UserMemory.last_confirmed_at.desc().nullslast(), UserMemory.updated_at.desc())
                    .limit(limit)
                )
            ).all()
        )

    async def add_source(
        self,
        memory: UserMemory,
        *,
        conversation_id: int | None,
        business_task_id: int | None,
        agent_run_id: int | None,
        message_id: int | None,
        extraction_job_id: int | None,
    ) -> None:
        self.session.add(
            MemorySource(
                tenant_id=self.tenant_id,
                user_id=self.user_id,
                memory_id=memory.id,
                conversation_id=conversation_id,
                business_task_id=business_task_id,
                agent_run_id=agent_run_id,
                message_id=message_id,
                extraction_job_id=extraction_job_id,
            )
        )

    async def add_revision(
        self,
        memory: UserMemory,
        *,
        operation: str,
        actor: str,
        from_status: str | None,
        from_content: str | None,
        extraction_job_id: int | None = None,
    ) -> None:
        self.session.add(
            MemoryRevision(
                tenant_id=self.tenant_id,
                user_id=self.user_id,
                memory_id=memory.id,
                memory_key=memory.memory_key,
                operation=operation,
                actor=actor,
                from_status=from_status,
                to_status=memory.status,
                from_content=from_content,
                to_content=memory.content,
                extraction_job_id=extraction_job_id,
            )
        )

    async def sources_for(self, memory_id: int) -> list[MemorySource]:
        return list(
            (
                await self.session.scalars(
                    select(MemorySource)
                    .where(
                        MemorySource.tenant_id == self.tenant_id,
                        MemorySource.user_id == self.user_id,
                        MemorySource.memory_id == memory_id,
                    )
                    .order_by(MemorySource.id.desc())
                    .limit(20)
                )
            ).all()
        )

    async def owned_conversation(self, conversation_id: int) -> Conversation | None:
        return await self.session.scalar(
            select(Conversation).where(
                Conversation.tenant_id == self.tenant_id,
                Conversation.user_id == self.user_id,
                Conversation.id == conversation_id,
                Conversation.status == ConversationStatus.ACTIVE.value,
            )
        )

    async def owned_message(self, message_id: int) -> Message | None:
        return await self.session.scalar(
            select(Message).where(
                Message.tenant_id == self.tenant_id,
                Message.user_id == self.user_id,
                Message.id == message_id,
            )
        )

    async def job_by_assistant(self, assistant_message_id: int) -> MemoryExtractionJob | None:
        return await self.session.scalar(
            select(MemoryExtractionJob).where(
                MemoryExtractionJob.tenant_id == self.tenant_id,
                MemoryExtractionJob.assistant_message_id == assistant_message_id,
            )
        )

    async def get_job(self, job_id: int, *, lock: bool = False) -> MemoryExtractionJob | None:
        statement = select(MemoryExtractionJob).where(
            MemoryExtractionJob.tenant_id == self.tenant_id,
            MemoryExtractionJob.user_id == self.user_id,
            MemoryExtractionJob.id == job_id,
        )
        if lock:
            statement = statement.with_for_update()
        return await self.session.scalar(statement)

    async def list_jobs(
        self, *, page: int = 1, page_size: int = 20
    ) -> tuple[list[MemoryExtractionJob], int]:
        statement = (
            select(MemoryExtractionJob)
            .where(
                MemoryExtractionJob.tenant_id == self.tenant_id,
                MemoryExtractionJob.user_id == self.user_id,
            )
            .order_by(MemoryExtractionJob.id.desc())
        )
        total = int(await self.session.scalar(select(func.count()).select_from(statement.subquery())) or 0)
        rows = list(
            (
                await self.session.scalars(statement.offset((page - 1) * page_size).limit(page_size))
            ).all()
        )
        return rows, total

    async def acquire_job(
        self, job_id: int, owner: str, lease_seconds: int
    ) -> MemoryExtractionJob | None:
        """条件 UPDATE 领取租约，避免两个 Worker 重复写入同一份记忆。"""
        now = datetime.now(UTC)
        result = await self.session.execute(
            update(MemoryExtractionJob)
            .where(
                MemoryExtractionJob.tenant_id == self.tenant_id,
                MemoryExtractionJob.user_id == self.user_id,
                MemoryExtractionJob.id == job_id,
                or_(
                    MemoryExtractionJob.status.in_(("PENDING", "RUNNING")),
                    and_(
                        MemoryExtractionJob.status == "FAILED",
                        MemoryExtractionJob.retry_count < MemoryExtractionJob.max_attempts,
                    ),
                ),
                or_(
                    MemoryExtractionJob.lease_until.is_(None),
                    MemoryExtractionJob.lease_until <= now,
                    MemoryExtractionJob.lease_owner == owner,
                ),
            )
            .values(
                lease_owner=owner,
                lease_until=now + timedelta(seconds=lease_seconds),
                heartbeat_at=now,
                status="RUNNING",
                started_at=now,
            )
        )
        if int(getattr(result, "rowcount", 0) or 0) == 0:
            return None
        return await self.get_job(job_id, lock=True)

    async def query_active_for_policy(self, *, limit: int = 80) -> list[UserMemory]:
        return list(
            (
                await self.session.scalars(
                    select(UserMemory)
                    .where(*self._owned_memories(), UserMemory.status == "ACTIVE")
                    .order_by(UserMemory.last_confirmed_at.desc().nullslast(), UserMemory.updated_at.desc())
                    .limit(limit)
                )
            ).all()
        )

    async def list_grants(self) -> list[MemoryShareGrant]:
        return list(
            (
                await self.session.scalars(
                    select(MemoryShareGrant).where(
                        MemoryShareGrant.tenant_id == self.tenant_id,
                        MemoryShareGrant.user_id == self.user_id,
                    )
                )
            ).all()
        )

    async def active_granted_services(self) -> frozenset[str]:
        rows = await self.list_grants()
        return frozenset(item.target_service for item in rows if item.status == "ACTIVE")

    async def upsert_grant(self, target_service: str, *, enabled: bool) -> MemoryShareGrant:
        row = await self.session.scalar(
            select(MemoryShareGrant)
            .where(
                MemoryShareGrant.tenant_id == self.tenant_id,
                MemoryShareGrant.user_id == self.user_id,
                MemoryShareGrant.target_service == target_service,
            )
            .with_for_update()
        )
        now = datetime.now(UTC)
        if row is None:
            row = MemoryShareGrant(
                tenant_id=self.tenant_id,
                user_id=self.user_id,
                target_service=target_service,
                status="ACTIVE" if enabled else "REVOKED",
                granted_at=now,
                revoked_at=None if enabled else now,
            )
            self.session.add(row)
            await self.session.flush()
            return row
        if enabled:
            row.status = "ACTIVE"
            row.granted_at = now
            row.revoked_at = None
        else:
            row.status = "REVOKED"
            row.revoked_at = now
        await self.session.flush()
        return row

    async def get_idempotency(self, source_service: str, request_id: str) -> MemoryCandidateIdempotency | None:
        return await self.session.scalar(
            select(MemoryCandidateIdempotency).where(
                MemoryCandidateIdempotency.tenant_id == self.tenant_id,
                MemoryCandidateIdempotency.user_id == self.user_id,
                MemoryCandidateIdempotency.source_service == source_service,
                MemoryCandidateIdempotency.request_id == request_id,
            )
        )

    async def save_idempotency(
        self,
        source_service: str,
        request_id: str,
        *,
        memory_id: int | None,
        skip_reason: str | None,
    ) -> MemoryCandidateIdempotency:
        row = MemoryCandidateIdempotency(
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            source_service=source_service,
            request_id=request_id,
            memory_id=memory_id,
            skip_reason=skip_reason,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def list_tenant_memories(self, *, status: str | None = None) -> list[TenantMemory]:
        filters = [TenantMemory.tenant_id == self.tenant_id]
        if status:
            filters.append(TenantMemory.status == status)
        else:
            filters.append(TenantMemory.status.in_(("ACTIVE", "CANDIDATE")))
        return list(
            (
                await self.session.scalars(
                    select(TenantMemory).where(*filters).order_by(TenantMemory.updated_at.desc())
                )
            ).all()
        )

    async def get_tenant_memory(self, memory_id: int, *, lock: bool = False) -> TenantMemory | None:
        statement = select(TenantMemory).where(
            TenantMemory.tenant_id == self.tenant_id,
            TenantMemory.id == memory_id,
        )
        if lock:
            statement = statement.with_for_update()
        return await self.session.scalar(statement)

    async def lock_tenant_key(self, memory_key: str) -> list[TenantMemory]:
        return list(
            (
                await self.session.scalars(
                    select(TenantMemory)
                    .where(
                        TenantMemory.tenant_id == self.tenant_id,
                        TenantMemory.memory_key == memory_key,
                        TenantMemory.status.in_(("ACTIVE", "CANDIDATE", "DELETED")),
                    )
                    .with_for_update()
                )
            ).all()
        )

    async def add_access_audit(
        self,
        *,
        caller_service: str,
        action: str,
        allowed: bool,
        deny_reason: str | None,
        request_id: str | None,
        memory_ids: list[int],
        memory_versions: list[int],
        latency_ms: int | None,
    ) -> None:
        self.session.add(
            MemoryAccessAudit(
                tenant_id=self.tenant_id,
                user_id=self.user_id,
                caller_service=caller_service,
                action=action,
                allowed=allowed,
                deny_reason=deny_reason,
                request_id=request_id,
                memory_ids=memory_ids,
                memory_versions=memory_versions,
                latency_ms=latency_ms,
            )
        )
