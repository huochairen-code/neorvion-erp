"""把规范化候选落到 PostgreSQL。短事务 + 行锁，不在 LLM 调用期间持有事务。"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenant import TenantContext
from app.memory.catalog import SERVICE_COPILOT
from app.memory.conflict import decide_write
from app.memory.schemas import ExistingMemoryView, NormalizedCandidate
from app.models.memory import MemoryScope, MemoryStatus, UserMemory
from app.repositories.memories import MemoryRepository


class MemoryApplyService:
    def __init__(self, session: AsyncSession, context: TenantContext) -> None:
        self.session = session
        self.context = context
        self.repo = MemoryRepository(session, context.tenant_id, context.user_id)

    async def apply_candidates(
        self,
        candidates: list[NormalizedCandidate],
        *,
        conversation_id: int | None,
        business_task_id: int | None,
        agent_run_id: int | None,
        user_message_id: int | None,
        extraction_job_id: int | None,
        user_text: str,
        evidence_at: datetime | None,
        actor: str = "EXTRACTION",
        source_kind: str = "EXTRACTION",
        scope: str = MemoryScope.SERVICE_PRIVATE.value,
        source_service: str = SERVICE_COPILOT,
        owner_service: str | None = None,
        force_candidate: bool = False,
    ) -> dict[str, int]:
        stats = {"written": 0, "candidate": 0, "skipped": 0, "extracted": len(candidates), "memory_id": 0}
        namespace = owner_service if owner_service is not None else (
            source_service if scope == MemoryScope.SERVICE_PRIVATE.value else ""
        )
        for item in candidates:
            try:
                async with self.session.begin_nested():
                    result = await self._apply_one(
                        item,
                        conversation_id=conversation_id,
                        business_task_id=business_task_id,
                        agent_run_id=agent_run_id,
                        user_message_id=user_message_id,
                        extraction_job_id=extraction_job_id,
                        user_text=user_text,
                        evidence_at=evidence_at,
                        actor=actor,
                        source_kind=source_kind,
                        scope=scope,
                        source_service=source_service,
                        owner_service=namespace,
                        force_candidate=force_candidate,
                    )
            except IntegrityError:
                stats["skipped"] += 1
                continue
            action = result.get("action")
            if result.get("memory_id"):
                stats["memory_id"] = int(result["memory_id"] or 0)
            if action in {"CREATE", "SUPERSEDE", "DEDUP", "DELETE"}:
                stats["written"] += 1
                if result.get("status") == MemoryStatus.CANDIDATE.value:
                    stats["candidate"] += 1
            elif action == "CANDIDATE":
                stats["written"] += 1
                stats["candidate"] += 1
            else:
                stats["skipped"] += 1
        return stats

    async def _apply_one(
        self,
        candidate: NormalizedCandidate,
        *,
        conversation_id: int | None,
        business_task_id: int | None,
        agent_run_id: int | None,
        user_message_id: int | None,
        extraction_job_id: int | None,
        user_text: str,
        evidence_at: datetime | None,
        actor: str,
        source_kind: str,
        scope: str,
        source_service: str,
        owner_service: str,
        force_candidate: bool,
    ) -> dict[str, str | int | None]:
        rows = await self.repo.lock_key_rows(
            candidate.memory_key, scope=scope, owner_service=owner_service
        )
        existing_row = _pick_existing(rows)
        existing = _view(existing_row) if existing_row is not None else None
        decision = decide_write(
            existing, candidate, evidence_at=evidence_at, current_user_text=user_text
        )
        now = datetime.now(UTC)
        if force_candidate and decision.action in {"CREATE", "SUPERSEDE"}:
            decision = decision.model_copy(
                update={"action": "CANDIDATE", "target_status": MemoryStatus.CANDIDATE}
            )
        if decision.action == "SKIP":
            return {"action": "SKIP", "status": None, "memory_id": existing_row.id if existing_row else 0}
        if decision.action == "DEDUP" and existing_row is not None:
            existing_row.last_confirmed_at = now
            await self.repo.add_source(
                existing_row,
                conversation_id=conversation_id,
                business_task_id=business_task_id,
                agent_run_id=agent_run_id,
                message_id=user_message_id,
                extraction_job_id=extraction_job_id,
            )
            await self.repo.add_revision(
                existing_row,
                operation="DEDUP",
                actor=actor,
                from_status=existing_row.status,
                from_content=existing_row.content,
                extraction_job_id=extraction_job_id,
            )
            await self.session.flush()
            return {"action": "DEDUP", "status": existing_row.status, "memory_id": existing_row.id}
        if decision.action == "DELETE" and existing_row is not None:
            previous = existing_row.status
            previous_content = existing_row.content
            existing_row.status = MemoryStatus.DELETED.value
            existing_row.deleted_at = now
            await self.repo.add_revision(
                existing_row,
                operation="DELETE",
                actor=actor,
                from_status=previous,
                from_content=previous_content,
                extraction_job_id=extraction_job_id,
            )
            await self.session.flush()
            return {"action": "DELETE", "status": MemoryStatus.DELETED.value, "memory_id": existing_row.id}

        target = decision.target_status or MemoryStatus.CANDIDATE
        if decision.action in {"SUPERSEDE", "CANDIDATE"} and existing_row is not None:
            if (
                decision.action == "CANDIDATE"
                and existing_row.status == MemoryStatus.ACTIVE.value
            ):
                created = await self._insert_memory(
                    candidate,
                    status=MemoryStatus.CANDIDATE,
                    version=existing_row.version,
                    supersedes_id=existing_row.id,
                    now=now,
                    source_kind=source_kind,
                    scope=scope,
                    source_service=source_service,
                    owner_service=owner_service,
                )
                await self._attach(
                    created,
                    conversation_id=conversation_id,
                    business_task_id=business_task_id,
                    agent_run_id=agent_run_id,
                    user_message_id=user_message_id,
                    extraction_job_id=extraction_job_id,
                    actor=actor,
                    operation="CREATE",
                    from_status=None,
                )
                await self.session.flush()
                return {"action": "CANDIDATE", "status": created.status, "memory_id": created.id}
            previous = existing_row.status
            previous_content = existing_row.content
            existing_row.status = MemoryStatus.SUPERSEDED.value
            created = await self._insert_memory(
                candidate,
                status=target,
                version=existing_row.version + 1,
                supersedes_id=existing_row.id,
                now=now,
                source_kind=source_kind,
                scope=scope,
                source_service=source_service,
                owner_service=owner_service,
            )
            await self.repo.add_revision(
                existing_row,
                operation="SUPERSEDE",
                actor=actor,
                from_status=previous,
                from_content=previous_content,
                extraction_job_id=extraction_job_id,
            )
            await self._attach(
                created,
                conversation_id=conversation_id,
                business_task_id=business_task_id,
                agent_run_id=agent_run_id,
                user_message_id=user_message_id,
                extraction_job_id=extraction_job_id,
                actor=actor,
                operation="SUPERSEDE",
                from_status=previous,
            )
            await self.session.flush()
            return {"action": "SUPERSEDE", "status": created.status, "memory_id": created.id}

        created = await self._insert_memory(
            candidate,
            status=target,
            version=1,
            supersedes_id=None,
            now=now,
            source_kind=source_kind,
            scope=scope,
            source_service=source_service,
            owner_service=owner_service,
        )
        await self._attach(
            created,
            conversation_id=conversation_id,
            business_task_id=business_task_id,
            agent_run_id=agent_run_id,
            user_message_id=user_message_id,
            extraction_job_id=extraction_job_id,
            actor=actor,
            operation="CREATE",
            from_status=None,
        )
        await self.session.flush()
        return {"action": "CREATE", "status": created.status, "memory_id": created.id}

    async def _insert_memory(
        self,
        candidate: NormalizedCandidate,
        *,
        status: MemoryStatus,
        version: int,
        supersedes_id: int | None,
        now: datetime,
        source_kind: str,
        scope: str,
        source_service: str,
        owner_service: str,
    ) -> UserMemory:
        row = UserMemory(
            tenant_id=self.context.tenant_id,
            user_id=self.context.user_id,
            memory_type=candidate.memory_type.value,
            memory_key=candidate.memory_key,
            content=candidate.content,
            structured_value=candidate.value,
            status=status.value,
            source=source_kind,
            explicit=candidate.explicit,
            confidence=candidate.confidence,
            version=version,
            supersedes_id=supersedes_id,
            last_confirmed_at=now if status == MemoryStatus.ACTIVE else None,
            scope=scope,
            source_service=source_service,
            owner_service=owner_service,
            allowed_services=[],
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def _attach(
        self,
        memory: UserMemory,
        *,
        conversation_id: int | None,
        business_task_id: int | None,
        agent_run_id: int | None,
        user_message_id: int | None,
        extraction_job_id: int | None,
        actor: str,
        operation: str,
        from_status: str | None,
    ) -> None:
        await self.repo.add_source(
            memory,
            conversation_id=conversation_id,
            business_task_id=business_task_id,
            agent_run_id=agent_run_id,
            message_id=user_message_id,
            extraction_job_id=extraction_job_id,
        )
        await self.repo.add_revision(
            memory,
            operation=operation,
            actor=actor,
            from_status=from_status,
            from_content=None,
            extraction_job_id=extraction_job_id,
        )


def _pick_existing(rows: list[UserMemory]) -> UserMemory | None:
    for status in ("ACTIVE", "CANDIDATE", "DELETED"):
        for row in rows:
            if row.status == status:
                return row
    return None


def _view(row: UserMemory) -> ExistingMemoryView:
    return ExistingMemoryView(
        memory_id=row.id,
        memory_key=row.memory_key,
        status=MemoryStatus(row.status),
        version=row.version,
        content=row.content,
        structured_value=dict(row.structured_value or {}),
        explicit=bool(row.explicit),
        deleted_at=row.deleted_at,
    )
