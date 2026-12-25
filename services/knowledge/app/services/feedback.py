from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.core.tenant import TenantContext
from app.models.rag import Message, MessageCitation, MessageFeedback, MessageRole, RetrievalLog
from app.repositories.rag import ConversationRepository
from app.schemas.feedback import MessageFeedbackIn, MessageFeedbackOut


class FeedbackService:
    def __init__(self, session: AsyncSession, context: TenantContext) -> None:
        self.session = session
        self.context = context
        self.conversations = ConversationRepository(session, context.tenant_id)

    async def upsert(
        self,
        conversation_id: int,
        message_id: int,
        payload: MessageFeedbackIn,
    ) -> MessageFeedbackOut:
        conversation = await self.conversations.get_owned(conversation_id, self.context.user_id)
        if conversation is None:
            raise AppError("会话不存在或不可访问", code=40470, status_code=404)
        message = await self.session.scalar(
            select(Message).where(
                Message.tenant_id == self.context.tenant_id,
                Message.conversation_id == conversation_id,
                Message.id == message_id,
            )
        )
        if message is None or message.created_by != self.context.user_id:
            raise AppError("消息不存在或无权反馈", code=40471, status_code=404)
        if message.role != MessageRole.ASSISTANT.value:
            raise AppError("只能反馈助手回答", code=40071, status_code=400)
        if message.status == "STREAMING":
            raise AppError("回答尚未完成，暂不能反馈", code=40072, status_code=400)
        snapshot = await self._evidence_snapshot(conversation_id, message)
        existing = await self.session.scalar(
            select(MessageFeedback).where(
                MessageFeedback.tenant_id == self.context.tenant_id,
                MessageFeedback.user_id == self.context.user_id,
                MessageFeedback.message_id == message_id,
            )
        )
        if existing is None:
            existing = MessageFeedback(
                tenant_id=self.context.tenant_id,
                conversation_id=conversation_id,
                message_id=message_id,
                user_id=self.context.user_id,
            )
            self.session.add(existing)
        existing.rating = payload.rating
        existing.reason = payload.reason
        existing.comment = payload.comment
        existing.expected_answer = payload.expected_answer
        existing.user_question = str(snapshot.get("user_question") or "")
        existing.assistant_answer = message.content or ""
        existing.request_id = str((message.usage or {}).get("request_id") or "")
        existing.evidence = snapshot
        existing.updated_at = datetime.now(UTC)
        await self.session.commit()
        await self.session.refresh(existing)
        return self._out(existing)

    async def map_for_messages(self, message_ids: list[int]) -> dict[int, MessageFeedbackOut]:
        if not message_ids:
            return {}
        rows = list(
            (
                await self.session.scalars(
                    select(MessageFeedback).where(
                        MessageFeedback.tenant_id == self.context.tenant_id,
                        MessageFeedback.user_id == self.context.user_id,
                        MessageFeedback.message_id.in_(message_ids),
                    )
                )
            ).all()
        )
        return {row.message_id: self._out(row) for row in rows}

    async def export_page(self, cursor: int, limit: int) -> tuple[list[dict[str, Any]], int]:
        rows = list(
            (
                await self.session.scalars(
                    select(MessageFeedback)
                    .where(
                        MessageFeedback.tenant_id == self.context.tenant_id,
                        MessageFeedback.id > cursor,
                    )
                    .order_by(MessageFeedback.id.asc())
                    .limit(limit)
                )
            ).all()
        )
        items: list[dict[str, Any]] = []
        for row in rows:
            evidence = dict(row.evidence or {})
            items.append(
                {
                    "source_record_id": str(row.id),
                    "tenant_id": row.tenant_id,
                    "event_type": "knowledge.feedback",
                    "occurred_at": row.created_at.isoformat() if row.created_at else None,
                    "source_updated_at": row.updated_at.isoformat() if row.updated_at else None,
                    "trace_id": row.request_id or evidence.get("trace_id"),
                    "run_id": str(row.message_id),
                    "operation_name": "feedback",
                    "payload": {
                        "feedback_id": row.id,
                        "tenant_id": row.tenant_id,
                        "user_id": row.user_id,
                        "conversation_id": row.conversation_id,
                        "message_id": row.message_id,
                        "run_id": row.message_id,
                        "trace_id": row.request_id,
                        "source_service": "knowledge",
                        "rating": row.rating,
                        "reason": row.reason,
                        "comment": row.comment,
                        "expected_answer": row.expected_answer,
                        "user_question": row.user_question,
                        "assistant_answer": row.assistant_answer,
                        "sample_kind": "RAG",
                        "citations": evidence.get("citations") or [],
                        "retrieval": evidence.get("retrieval"),
                    },
                }
            )
        next_cursor = rows[-1].id if rows else cursor
        return items, next_cursor

    async def _evidence_snapshot(self, conversation_id: int, message: Message) -> dict[str, Any]:
        question = await self.session.scalar(
            select(Message)
            .where(
                Message.tenant_id == self.context.tenant_id,
                Message.conversation_id == conversation_id,
                Message.role == MessageRole.USER.value,
                Message.id < message.id,
            )
            .order_by(Message.id.desc())
            .limit(1)
        )
        citations = list(
            (
                await self.session.scalars(
                    select(MessageCitation).where(
                        MessageCitation.tenant_id == self.context.tenant_id,
                        MessageCitation.message_id == message.id,
                    )
                )
            ).all()
        )
        retrieval = await self.session.scalar(
            select(RetrievalLog)
            .where(
                RetrievalLog.tenant_id == self.context.tenant_id,
                RetrievalLog.message_id == message.id,
            )
            .order_by(RetrievalLog.id.desc())
            .limit(1)
        )
        stages = dict(retrieval.stages or {}) if retrieval is not None else {}
        return {
            "user_question": question.content if question is not None else "",
            "assistant_answer": message.content or "",
            "trace_id": (message.usage or {}).get("request_id") or (retrieval.request_id if retrieval else None),
            "citations": [
                {
                    "chunk_id": item.chunk_id,
                    "document_id": item.document_id,
                    "knowledge_base_id": item.knowledge_base_id,
                    "filename": item.filename,
                    "rank": item.rank,
                }
                for item in citations
            ],
            "retrieval": {
                "strategy": retrieval.strategy if retrieval is not None else message.retrieval_strategy,
                "latency_ms": retrieval.latency_ms if retrieval is not None else message.latency_ms,
                "otel_trace_id": stages.get("otel_trace_id"),
                "rerank_applied": stages.get("rerank_applied"),
            }
            if retrieval is not None or message.retrieval_strategy
            else None,
            "message_status": message.status,
        }

    @staticmethod
    def _out(row: MessageFeedback) -> MessageFeedbackOut:
        return MessageFeedbackOut(
            id=row.id,
            conversation_id=row.conversation_id,
            message_id=row.message_id,
            rating=row.rating,
            reason=row.reason,
            comment=row.comment or "",
            expected_answer=row.expected_answer or "",
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
