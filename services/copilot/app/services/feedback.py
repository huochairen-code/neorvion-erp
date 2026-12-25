from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.core.tenant import TenantContext
from app.models.agent_trace import AgentRun, AgentTaskRun
from app.models.conversation import Message, MessageFeedback, ToolRun
from app.models.ecosystem import Skill, SkillRun
from app.models.intent import IntentContext
from app.repositories.conversations import ConversationRepository
from app.schemas.feedback import MessageFeedbackIn, MessageFeedbackOut


class FeedbackService:
    def __init__(self, session: AsyncSession, context: TenantContext) -> None:
        self.session = session
        self.context = context
        self.repo = ConversationRepository(session, context.tenant_id, context.user_id)

    async def upsert(
        self,
        conversation_id: int,
        message_id: int,
        payload: MessageFeedbackIn,
    ) -> MessageFeedbackOut:
        conversation = await self.repo.get(conversation_id)
        if conversation is None:
            raise AppError("会话不存在", code=40480, status_code=404)
        message = await self.session.scalar(
            select(Message).where(
                Message.tenant_id == self.context.tenant_id,
                Message.user_id == self.context.user_id,
                Message.conversation_id == conversation_id,
                Message.id == message_id,
            )
        )
        if message is None:
            raise AppError("消息不存在或无权反馈", code=40481, status_code=404)
        if message.role != "assistant":
            raise AppError("只能反馈助手回答", code=40081, status_code=400)
        if message.status == "RUNNING":
            raise AppError("回答尚未完成，暂不能反馈", code=40082, status_code=400)
        snapshot = await self._evidence_snapshot(conversation_id, message)
        existing = await self.session.scalar(
            select(MessageFeedback).where(
                MessageFeedback.tenant_id == self.context.tenant_id,
                MessageFeedback.user_id == self.context.user_id,
                MessageFeedback.message_id == message_id,
            )
        )
        now = datetime.now(UTC)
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
        existing.request_id = message.request_id or ""
        existing.business_task_id = message.business_task_id
        existing.evidence = snapshot
        existing.updated_at = now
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
                    "event_type": "copilot.feedback",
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
                        "task_id": row.business_task_id,
                        "run_id": row.message_id,
                        "trace_id": row.request_id,
                        "source_service": "copilot",
                        "rating": row.rating,
                        "reason": row.reason,
                        "comment": row.comment,
                        "expected_answer": row.expected_answer,
                        "user_question": row.user_question,
                        "assistant_answer": row.assistant_answer,
                        "sample_kind": "COPILOT",
                        "intent": evidence.get("intent"),
                        "agent_route": evidence.get("agent_route"),
                        "skill": evidence.get("skill"),
                        "tool_runs": evidence.get("tool_runs") or [],
                        "model": evidence.get("model"),
                        "otel_trace_id": evidence.get("otel_trace_id"),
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
                Message.role == "user",
                Message.id < message.id,
            )
            .order_by(Message.id.desc())
            .limit(1)
        )
        agent_run = await self.session.scalar(
            select(AgentRun).where(
                AgentRun.tenant_id == self.context.tenant_id,
                AgentRun.message_id == message.id,
            )
        )
        tool_rows = list(
            (
                await self.session.scalars(
                    select(ToolRun).where(
                        ToolRun.tenant_id == self.context.tenant_id,
                        ToolRun.message_id == message.id,
                    )
                )
            ).all()
        )
        skill_row = await self.session.scalar(
            select(SkillRun).where(
                SkillRun.tenant_id == self.context.tenant_id,
                SkillRun.message_id == message.id,
            )
        )
        intent = await self.session.scalar(
            select(IntentContext).where(
                IntentContext.tenant_id == self.context.tenant_id,
                IntentContext.user_id == self.context.user_id,
                IntentContext.conversation_id == conversation_id,
            )
        )
        usage = dict(agent_run.usage or {}) if agent_run is not None else {}
        tasks: list[dict[str, Any]] = []
        if agent_run is not None:
            task_rows = list(
                (
                    await self.session.scalars(
                        select(AgentTaskRun).where(
                            AgentTaskRun.tenant_id == self.context.tenant_id,
                            AgentTaskRun.agent_run_id == agent_run.id,
                        )
                    )
                ).all()
            )
            tasks = [
                {
                    "agent_name": item.agent_name,
                    "task_id": item.task_id,
                    "status": item.status,
                }
                for item in task_rows
            ]
        skill_payload: dict[str, Any] | None = None
        if skill_row is not None:
            skill = await self.session.get(Skill, skill_row.skill_id)
            skill_payload = {
                "skill_id": skill_row.skill_id,
                "skill_key": getattr(skill, "skill_key", None) if skill is not None else None,
                "skill_name": getattr(skill, "name", None) if skill is not None else None,
                "skill_version": skill_row.skill_version,
                "status": skill_row.status,
            }
        return {
            "user_question": question.content if question is not None else "",
            "assistant_answer": message.content or "",
            "trace_id": message.request_id,
            "run_id": message.id,
            "task_id": message.business_task_id,
            "intent": {
                "intent_key": intent.intent_key if intent is not None else None,
                "status": intent.status if intent is not None else None,
                "last_resolution": intent.last_resolution if intent is not None else {},
                "missing_slots": intent.missing_slots if intent is not None else [],
            }
            if intent is not None
            else None,
            "agent_route": {
                "graph_type": agent_run.graph_type if agent_run is not None else None,
                "status": agent_run.status if agent_run is not None else None,
                "route_reason": agent_run.route_reason if agent_run is not None else None,
                "tasks": tasks,
            }
            if agent_run is not None
            else None,
            "skill": skill_payload,
            "tool_runs": [
                {
                    "tool_name": item.tool_name,
                    "status": item.status,
                    "error_code": item.error_code,
                    "input_summary": (item.input_summary or "")[:240],
                    "output_summary": (item.output_summary or "")[:240],
                }
                for item in tool_rows
            ],
            "model": {
                "name": usage.get("model_name") or usage.get("model"),
                "provider": usage.get("provider"),
            },
            "otel_trace_id": usage.get("otel_trace_id"),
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
