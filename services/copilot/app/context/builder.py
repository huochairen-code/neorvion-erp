"""两阶段 Context Builder。TaskResolver 之前只提供种子，确定任务后再装配 Envelope。

禁止 Builder 调用 TaskResolver，也禁止 Resolver 为了判定去构建完整 Envelope，避免循环依赖。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.business_tasks.schemas import TaskResolution
from app.context.budget import apply_history_budget, build_report, history_budget
from app.context.envelope import (
    ContextEnvelope,
    ContextSource,
    ResolverSeed,
    TokenBudgetReport,
)
from app.context.rewrite import rewrite_knowledge_query
from app.context.snapshot import ContextSnapshotService
from app.context.summary import TaskSummaryService
from app.context.views import for_single_agent
from app.core.config import settings
from app.memory.context import load_memory_context
from app.core.tenant import TenantContext
from app.graph.workflow import _SYSTEM_PROMPT
from app.models.business_task import BusinessTask
from app.models.conversation import Message, MessageStatus
from app.repositories.conversations import ConversationRepository
from app.services.history_context import sanitize_history


class ContextBuilder:
    """统一读取授权范围内的任务、历史、摘要，并按预算裁剪。"""

    def __init__(self, session: AsyncSession, context: TenantContext, adapter: Any | None = None) -> None:
        self.session = session
        self.context = context
        self.adapter = adapter
        self.repo = ConversationRepository(session, context.tenant_id, context.user_id)
        self.summaries = TaskSummaryService(session, context)
        self.snapshots = ContextSnapshotService(session, context)

    async def build_resolver_seed(
        self,
        *,
        conversation_id: int,
        text: str,
        current_message_id: int | None,
        candidates: list[Any],
        focus_task_id: int | None,
        request_id: str,
        persist: bool = False,
        assistant_message_id: int | None = None,
    ) -> ResolverSeed:
        """第一阶段：当前消息、候选任务、必要近期用户句。不含完整工具协议。"""
        recent = await self._recent_user_texts(conversation_id, before_id=current_message_id)
        seed = ResolverSeed(
            tenant_id=self.context.tenant_id,
            user_id=self.context.user_id,
            conversation_id=conversation_id,
            current_message=text,
            current_message_id=current_message_id,
            focus_task_id=focus_task_id,
            candidates=[
                {
                    "id": getattr(item, "id", None) or item.get("id"),
                    "status": getattr(item, "status", None) or item.get("status"),
                    "goal": str(getattr(item, "goal", None) or item.get("goal") or "")[:80],
                    "task_type": getattr(item, "task_type", None) or item.get("task_type"),
                    "version": getattr(item, "version", None) or item.get("version"),
                }
                for item in candidates[:12]
            ],
            recent_user_texts=recent,
            auth_scope=sorted(self.context.permission_codes),
            trace_id=request_id,
        )
        if persist and assistant_message_id:
            await self.snapshots.record_seed(seed, message_id=assistant_message_id)
        return seed

    async def build_execution(
        self,
        *,
        conversation_id: int,
        text: str,
        request_id: str,
        task_row: BusinessTask | None,
        resolution: TaskResolution | None,
        before_id: int | None,
        current_message_id: int | None,
        extra_message_ids: list[int] | None = None,
        legacy_unassigned: bool = False,
        persist_snapshot: bool = True,
        assistant_message_id: int | None = None,
        system_prompt: str | None = None,
    ) -> ContextEnvelope:
        """第二阶段：任务边界明确后再加载历史、摘要、实体，并应用预算。"""
        task_id = task_row.id if task_row is not None else None
        extra = [item for item in (extra_message_ids or []) if item]
        rows = await self.repo.recent_completed_messages(
            conversation_id,
            before_id=before_id,
            limit=max(80, settings.context_history_load_limit),
            business_task_id=task_id,
            extra_message_ids=extra or None,
            legacy_unassigned=legacy_unassigned,
        )
        knowledge_ids = {
            item.message_id
            for item in await self.repo.evidences(conversation_id)
            if item.source_type == "KNOWLEDGE" and (before_id is None or item.message_id < before_id)
        }
        messages, history_trace = sanitize_history(rows, knowledge_message_ids=knowledge_ids)
        if current_message_id is not None:
            user = await self.repo.get_owned_message(conversation_id, current_message_id)
            if user is not None and (
                not messages
                or messages[-1].get("role") != "user"
                or messages[-1].get("content") != user.content
            ):
                messages.append({"role": "user", "content": user.content})
        elif not messages or messages[-1].get("role") != "user" or messages[-1].get("content") != text:
            messages.append({"role": "user", "content": text})

        entities = list(task_row.entity_refs or []) if task_row is not None else []
        if resolution is not None:
            for item in resolution.inherit_entities:
                payload = item.as_dict()
                if payload not in entities:
                    entities.append(payload)
        confirmed = dict(task_row.confirmed_params or {}) if task_row is not None else {}
        summary_row = None
        if task_id is not None:
            summary_row = await self.summaries.maybe_update(
                conversation_id=conversation_id,
                task_id=task_id,
                task_goal=(task_row.goal if task_row is not None else "") or text,
                entities=entities,
                confirmed=confirmed,
                rows=rows,
                adapter=self.adapter,
            )
        summary_text = summary_row.content if summary_row is not None and summary_row.status == "READY" else None
        report = build_report(
            system_prompt=system_prompt or _SYSTEM_PROMPT,
            user_message=text,
            history=messages,
            summary_text=summary_text,
        )
        budget = min(history_budget(report), settings.conversation_context_tokens)
        trimmed, trim_reasons, trim_report = apply_history_budget(
            messages,
            budget=budget,
            summary_text=summary_text,
        )
        memories, memory_tokens = await load_memory_context(
            self.session,
            self.context,
            current_message=text,
            task_type=(task_row.task_type if task_row is not None else None)
            or (resolution.task_type if resolution is not None else None),
        )
        rewrite = await rewrite_knowledge_query(
            original=text,
            history=[{"role": row.role, "content": row.content, "id": row.id} for row in rows],
            entities=entities,
            task_goal=(task_row.goal if task_row is not None else "") or "",
            adapter=self.adapter,
        )
        sources = [
            ContextSource(kind="message", ref=str(item), message_id=item)
            for item in history_trace.get("selected_message_ids") or []
        ]
        if summary_row is not None:
            sources.append(ContextSource(kind="summary", ref=str(summary_row.version)))
        for item in memories:
            sources.append(ContextSource(kind="memory", ref=f"{item.memory_key}@{item.version}"))
        for item in entities:
            if item.get("value"):
                sources.append(ContextSource(kind="entity", ref=f"{item.get('kind')}={item.get('value')}"))
        token = TokenBudgetReport(
            window=report.window,
            system=report.system,
            tools=report.tools,
            user=report.user,
            history=trim_report.history,
            summary=trim_report.summary,
            memory=memory_tokens,
            output_reserve=report.output_reserve,
            safety_margin=report.safety_margin,
            used=report.system
            + report.tools
            + report.user
            + trim_report.history
            + trim_report.summary
            + memory_tokens,
            remaining=report.window
            - report.output_reserve
            - report.safety_margin
            - report.system
            - report.tools
            - report.user
            - trim_report.history
            - trim_report.summary
            - memory_tokens,
            method="estimate",
            trim_steps=trim_report.trim_steps,
        )
        envelope = ContextEnvelope(
            tenant_id=self.context.tenant_id,
            user_id=self.context.user_id,
            conversation_id=conversation_id,
            task_id=task_id,
            task_version=task_row.version if task_row is not None else None,
            task_relation=resolution.relation if resolution is not None else None,
            task_status=task_row.status if task_row is not None else None,
            task_goal=(task_row.goal if task_row is not None else "") or text[:4000],
            task_type=(task_row.task_type if task_row is not None else None)
            or (resolution.task_type if resolution is not None else "generic"),
            current_message=text,
            original_query=text,
            current_message_id=current_message_id,
            entities=entities,
            confirmed_params=confirmed,
            missing_params=list(task_row.missing_params or []) if task_row is not None else [],
            history_messages=trimmed,
            loaded_message_ids=list(history_trace.get("selected_message_ids") or []),
            excluded_message_ids=list(history_trace.get("excluded_message_ids") or []),
            extra_message_ids=extra,
            summary_text=summary_text,
            summary_version=summary_row.version if summary_row is not None else None,
            summary_covered_through=summary_row.covered_through_message_id if summary_row is not None else None,
            evidence_refs=[],
            sources=sources,
            auth_scope=sorted(self.context.permission_codes),
            token=token,
            rewrite=rewrite,
            trim_reasons=trim_reasons,
            memories=memories,
            used_memory_ids=[item.memory_id for item in memories],
            used_memory_versions=[item.version for item in memories],
            memory_context_tokens=memory_tokens,
            trace_id=request_id,
            stage="execution",
            view="single_agent",
        )
        if persist_snapshot and assistant_message_id:
            await self.snapshots.record_envelope(envelope, message_id=assistant_message_id)
        return envelope

    async def _recent_user_texts(self, conversation_id: int, *, before_id: int | None) -> list[str]:
        try:
            return await self._load_recent_user_texts(conversation_id, before_id=before_id)
        except Exception:
            return []

    async def _load_recent_user_texts(self, conversation_id: int, *, before_id: int | None) -> list[str]:
        filters = [
            Message.tenant_id == self.context.tenant_id,
            Message.user_id == self.context.user_id,
            Message.conversation_id == conversation_id,
            Message.role == "user",
            Message.status == MessageStatus.COMPLETED.value,
        ]
        if before_id is not None:
            filters.append(Message.id < before_id)
        rows = list(
            (
                await self.session.scalars(
                    select(Message)
                    .where(*filters)
                    .order_by(Message.id.desc())
                    .limit(4)
                )
            ).all()
        )
        rows.reverse()
        return [row.content[: settings.chat_max_message_chars] for row in rows]


def execution_messages(envelope: ContextEnvelope) -> list[dict[str, Any]]:
    """Single Agent / 默认 Chat 实际送入 Graph 的 messages。"""
    return for_single_agent(envelope)
