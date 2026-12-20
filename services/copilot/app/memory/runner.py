"""记忆提取任务执行器。领取租约后释放数据库事务，再调用模型。"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.factory import get_chat_adapter
from app.core.config import settings
from app.core.tenant import TenantContext
from app.memory.apply import MemoryApplyService
from app.memory.extractor import MemoryExtractor
from app.memory.filter import phase1_skip_reason
from app.models.conversation import MessageStatus
from app.models.memory import MemoryExtractionJob
from app.repositories.memories import MemoryRepository

logger = logging.getLogger(__name__)


class MemoryExtractionRunner:
    def __init__(self, session: AsyncSession, context: TenantContext, owner: str) -> None:
        self.session = session
        self.context = context
        self.owner = owner
        self.repo = MemoryRepository(session, context.tenant_id, context.user_id)

    async def execute(self, job_id: int) -> bool:
        job = await self.repo.acquire_job(job_id, self.owner, settings.memory_lease_seconds)
        if job is None:
            return False
        if job.retry_count >= job.max_attempts:
            await self._finish(job, "FAILED", error_message="retry_exhausted", error_code=50091)
            return False
        if not await self.repo.auto_extract_enabled():
            await self._finish(job, "SKIPPED", skip_reason="auto_extract_disabled")
            return True
        user_text, assistant_text, evidence_at = await self._load_turn(job)
        if user_text is None:
            await self._finish(job, "SKIPPED", skip_reason="source_unavailable")
            return True
        skip = phase1_skip_reason(user_text, assistant_text=assistant_text or "")
        if skip:
            await self._finish(job, "SKIPPED", skip_reason=skip)
            return True
        await self.session.commit()
        try:
            extractor = MemoryExtractor(get_chat_adapter())
            candidates, usage = await extractor.extract(
                user_text=user_text,
                assistant_text=assistant_text or "",
                user_message_id=job.user_message_id,
                assistant_message_id=job.assistant_message_id,
            )
        except TimeoutError:
            return await self._retry_or_fail(job_id, "llm_timeout", 50491)
        except Exception:
            logger.exception("memory extraction llm failed job_id=%s", job_id)
            return await self._retry_or_fail(job_id, "llm_invalid_output", 50291)

        job = await self.repo.get_job(job_id, lock=True)
        if job is None or job.lease_owner != self.owner:
            return False
        if not await self.repo.auto_extract_enabled():
            await self._finish(job, "SKIPPED", skip_reason="auto_extract_disabled")
            return True
        apply = MemoryApplyService(self.session, self.context)
        stats = await apply.apply_candidates(
            candidates,
            conversation_id=job.conversation_id,
            business_task_id=job.business_task_id,
            agent_run_id=job.agent_run_id,
            user_message_id=job.user_message_id,
            extraction_job_id=job.id,
            user_text=user_text,
            evidence_at=evidence_at,
        )
        job.extracted_count = stats["extracted"]
        job.written_count = stats["written"]
        job.candidate_count = stats["candidate"]
        job.skipped_count = stats["skipped"]
        job.model_latency_ms = int(usage.get("latency_ms") or 0)
        job.prompt_tokens = usage.get("prompt_tokens")
        job.completion_tokens = usage.get("completion_tokens")
        job.model_name = usage.get("model_name")
        await self._finish(job, "SUCCEEDED")
        return True

    async def _load_turn(self, job: MemoryExtractionJob) -> tuple[str | None, str | None, datetime | None]:
        assistant = await self.repo.owned_message(job.assistant_message_id)
        if assistant is None or assistant.status != MessageStatus.COMPLETED.value:
            return None, None, None
        user_text = ""
        evidence_at = assistant.created_at
        if job.user_message_id is not None:
            user = await self.repo.owned_message(job.user_message_id)
            if user is None:
                return None, None, None
            user_text = user.content or ""
            evidence_at = user.created_at
        return user_text, assistant.content or "", evidence_at

    async def _retry_or_fail(self, job_id: int, reason: str, code: int) -> bool:
        job = await self.repo.get_job(job_id, lock=True)
        if job is None:
            return False
        job.retry_count += 1
        job.error_code = code
        job.error_message = reason
        if job.retry_count >= job.max_attempts:
            await self._finish(job, "FAILED", error_message=reason, error_code=code)
            return False
        delay = min(300, max(1, settings.memory_worker_poll_seconds) * (2 ** max(0, job.retry_count - 1)))
        now = datetime.now(UTC)
        job.status = "FAILED"
        job.lease_owner = None
        job.lease_until = now + timedelta(seconds=delay)
        await self.session.commit()
        return False

    async def _finish(
        self,
        job: MemoryExtractionJob,
        status: str,
        *,
        skip_reason: str | None = None,
        error_message: str | None = None,
        error_code: int | None = None,
    ) -> None:
        now = datetime.now(UTC)
        job.status = status
        job.skip_reason = skip_reason
        if error_message:
            job.error_message = error_message
        if error_code is not None:
            job.error_code = error_code
        job.completed_at = now
        job.lease_owner = None
        job.lease_until = None
        await self.session.commit()
