"""上下文快照。用于回答本轮读了什么，不承诺复现非确定性模型输出。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.context.envelope import ContextEnvelope, ResolverSeed
from app.core.config import settings
from app.core.tenant import TenantContext
from app.models.context import ContextSnapshot


def compact_payload(envelope: ContextEnvelope) -> dict[str, Any]:
    debug = envelope.public_debug()
    debug["excluded_message_ids"] = envelope.excluded_message_ids[-20:]
    debug["extra_message_ids"] = envelope.extra_message_ids
    debug["evidence_refs"] = [
        {
            "citation_id": item.get("citation_id"),
            "source_type": item.get("source_type"),
            "resource_type": item.get("resource_type"),
            "observed_at": item.get("observed_at"),
        }
        for item in envelope.evidence_refs[:20]
    ]
    return debug


class ContextSnapshotService:
    def __init__(self, session: AsyncSession, context: TenantContext) -> None:
        self.session = session
        self.context = context

    async def record_envelope(
        self,
        envelope: ContextEnvelope,
        *,
        message_id: int,
        agent_run_id: int | None = None,
    ) -> ContextSnapshot | None:
        if message_id <= 0:
            return None
        try:
            row = ContextSnapshot(
                tenant_id=self.context.tenant_id,
                user_id=self.context.user_id,
                conversation_id=envelope.conversation_id,
                message_id=message_id,
                agent_run_id=agent_run_id,
                business_task_id=envelope.task_id,
                schema_version=envelope.schema_version,
                stage=envelope.stage,
                payload=compact_payload(envelope),
                expires_at=datetime.now(UTC) + timedelta(days=settings.context_snapshot_retention_days),
            )
            self.session.add(row)
            await self.session.flush()
            return row
        except Exception:
            return None

    async def record_seed(
        self,
        seed: ResolverSeed,
        *,
        message_id: int,
    ) -> ContextSnapshot | None:
        if message_id <= 0:
            return None
        try:
            return await self._record_seed_row(seed, message_id)
        except Exception:
            return None

    async def _record_seed_row(self, seed: ResolverSeed, message_id: int) -> ContextSnapshot:
        row = ContextSnapshot(
            tenant_id=self.context.tenant_id,
            user_id=self.context.user_id,
            conversation_id=seed.conversation_id,
            message_id=message_id,
            business_task_id=seed.focus_task_id,
            schema_version=seed.schema_version,
            stage="resolver_seed",
            payload={
                "candidate_ids": [item.get("id") for item in seed.candidates[:12]],
                "recent_user_count": len(seed.recent_user_texts),
                "current_message_id": seed.current_message_id,
            },
            expires_at=datetime.now(UTC) + timedelta(days=settings.context_snapshot_retention_days),
        )
        self.session.add(row)
        await self.session.flush()
        return row
