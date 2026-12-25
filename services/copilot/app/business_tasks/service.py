"""业务 Task 的持久化与状态转换。PostgreSQL 是权威来源。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.business_tasks.entities import extract_entities, infer_task_type
from app.business_tasks.repository import BusinessTaskRepository
from app.business_tasks.resolver import TaskResolver
from app.business_tasks.schemas import (
    EntityRef,
    TaskCandidate,
    TaskResolution,
    TaskResolveRequest,
)
from app.core.config import settings
from app.core.exceptions import AppError
from app.core.tenant import TenantContext
from app.models.business_task import BusinessTask, BusinessTaskStatus
from app.models.conversation import Conversation

_SUSPENDABLE = {
    BusinessTaskStatus.ACTIVE.value,
    BusinessTaskStatus.WAITING_INPUT.value,
}
_REOPENABLE = {
    BusinessTaskStatus.COMPLETED.value,
    BusinessTaskStatus.CANCELLED.value,
    BusinessTaskStatus.EXPIRED.value,
    BusinessTaskStatus.SUSPENDED.value,
}


def _entity_dicts(refs: tuple[EntityRef, ...] | list[dict[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for item in refs:
        payload = item.as_dict() if isinstance(item, EntityRef) else dict(item)
        key = (str(payload.get("kind") or ""), str(payload.get("value") or ""))
        if not key[1] or key in seen:
            continue
        seen.add(key)
        result.append(payload)
    return result


def candidate_from_row(row: BusinessTask) -> TaskCandidate:
    refs = []
    for item in row.entity_refs or []:
        if not isinstance(item, dict):
            continue
        refs.append(
            EntityRef(
                kind=str(item.get("kind") or ""),
                value=str(item.get("value") or ""),
                source=str(item.get("source") or "task"),
                source_message_id=item.get("source_message_id"),
                trusted=bool(item.get("trusted", True)),
            )
        )
    return TaskCandidate(
        id=row.id,
        status=row.status,
        goal=row.goal,
        task_type=row.task_type,
        version=row.version,
        missing_params=tuple(row.missing_params or []),
        entity_refs=tuple(item for item in refs if item.kind and item.value),
        confirmed_params=dict(row.confirmed_params or {}),
        expires_at=row.expires_at,
        origin_message_id=row.origin_message_id,
    )


class BusinessTaskService:
    """创建、切换、补参和取消业务 Task。切焦点不取消旧任务，也不撤销 ERP 操作。"""

    def __init__(self, session: AsyncSession, context: TenantContext) -> None:
        self.session = session
        self.context = context
        self.repo = BusinessTaskRepository(session, context.tenant_id, context.user_id)
        self.resolver = TaskResolver()

    async def expire_due(self, conversation_id: int, rows: list[BusinessTask]) -> list[BusinessTask]:
        now = datetime.now(UTC)
        changed = False
        for row in rows:
            if row.status == BusinessTaskStatus.WAITING_INPUT.value and row.expires_at is not None:
                expires = row.expires_at
                if expires.tzinfo is None:
                    continue
                if expires <= now:
                    row.status = BusinessTaskStatus.EXPIRED.value
                    row.version += 1
                    changed = True
        if changed:
            await self.session.flush()
        return rows

    async def candidates(self, conversation_id: int) -> list[BusinessTask]:
        rows = await self.repo.list_recent(conversation_id)
        return await self.expire_due(conversation_id, rows)

    async def resolve_and_apply(
        self,
        *,
        conversation_id: int,
        text: str,
        request_id: str,
        user_message_id: int | None,
        assistant_message_id: int | None,
        retry_of_message_id: int | None = None,
        requested_task_id: int | None = None,
        reply_to_message_id: int | None = None,
        task_action: str | None = None,
        expected_task_version: int | None = None,
        waiting_skill_key: str | None = None,
        waiting_missing: list[str] | None = None,
        adapter=None,
        recent_user_texts: list[str] | None = None,
    ) -> tuple[TaskResolution, BusinessTask | None]:
        """判定本轮任务并落库。幂等重放应在外层短路，这里不再次创建 Task。"""
        conversation = await self.session.get(Conversation, conversation_id)
        if conversation is None or conversation.tenant_id != self.context.tenant_id or conversation.user_id != self.context.user_id:
            raise AppError("会话不存在", code=40480, status_code=404)
        rows = await self.candidates(conversation_id)
        retry_source_task_id = None
        if retry_of_message_id is not None:
            retry_source_task_id = await self.repo.message_task_id(conversation_id, retry_of_message_id)
            if retry_source_task_id is None:
                user_id = await self._retry_user_task(conversation_id, retry_of_message_id)
                retry_source_task_id = user_id
        reply_to_task_id = None
        if reply_to_message_id is not None:
            reply_to_task_id = await self.repo.message_task_id(conversation_id, reply_to_message_id)
            if reply_to_task_id is None and requested_task_id is None:
                # 显式引用旧消息但无任务归属：只继承该消息，不并入当前焦点。
                pass
        if requested_task_id is not None:
            owned = await self.repo.get_owned(conversation_id, requested_task_id)
            if owned is None:
                raise AppError("指定的任务不存在或不属于当前会话", code=40486, status_code=404)
        request = TaskResolveRequest(
            text=text,
            conversation_id=conversation_id,
            user_message_id=user_message_id,
            request_id=request_id,
            retry_of_message_id=retry_of_message_id,
            retry_source_task_id=retry_source_task_id,
            requested_task_id=requested_task_id,
            reply_to_message_id=reply_to_message_id,
            reply_to_task_id=reply_to_task_id,
            task_action=task_action if task_action in {"new", "continue", "cancel", "update"} else None,
            expected_task_version=expected_task_version,
            focus_task_id=conversation.active_task_id,
            candidates=tuple(candidate_from_row(row) for row in rows),
            waiting_skill_key=waiting_skill_key,
            waiting_missing=tuple(waiting_missing or ()),
            recent_user_texts=tuple(recent_user_texts or ()),
        )
        resolution = self.resolver.resolve(request)
        from app.intent.flags import intent_llm_allowed

        if resolution.relation == "AMBIGUOUS" and adapter is not None and intent_llm_allowed():
            resolution = await self.resolver.maybe_llm_fallback(request, resolution, adapter)
        task = await self.apply(conversation, resolution, text, user_message_id, assistant_message_id, expected_task_version, request_id=request_id)
        return resolution, task

    async def _retry_user_task(self, conversation_id: int, assistant_message_id: int) -> int | None:
        from sqlalchemy import select

        from app.models.conversation import Message

        assistant = await self.session.scalar(
            select(Message).where(
                Message.tenant_id == self.context.tenant_id,
                Message.user_id == self.context.user_id,
                Message.conversation_id == conversation_id,
                Message.id == assistant_message_id,
            )
        )
        if assistant is None:
            return None
        source = assistant
        seen = {assistant.id}
        while source.retry_of_message_id is not None and source.retry_of_message_id not in seen:
            seen.add(source.retry_of_message_id)
            parent = await self.session.scalar(
                select(Message).where(
                    Message.tenant_id == self.context.tenant_id,
                    Message.user_id == self.context.user_id,
                    Message.conversation_id == conversation_id,
                    Message.id == source.retry_of_message_id,
                )
            )
            if parent is None:
                break
            source = parent
        user = await self.session.scalar(
            select(Message).where(
                Message.tenant_id == self.context.tenant_id,
                Message.user_id == self.context.user_id,
                Message.conversation_id == conversation_id,
                Message.role == "user",
                Message.id < source.id,
            ).order_by(Message.id.desc())
        )
        if user is not None and user.business_task_id is not None:
            return int(user.business_task_id)
        return int(source.business_task_id) if source.business_task_id is not None else None

    async def apply(
        self,
        conversation: Conversation,
        resolution: TaskResolution,
        text: str,
        user_message_id: int | None,
        assistant_message_id: int | None,
        expected_task_version: int | None,
        *, request_id: str = "task-control",
    ) -> BusinessTask | None:
        if resolution.relation == "AMBIGUOUS":
            return None
        if resolution.relation == "NEW_TASK":
            if resolution.replaced_task_id is not None:
                old = await self.repo.get_owned(conversation.id, resolution.replaced_task_id, lock=True)
                if old is None or old.status != BusinessTaskStatus.WAITING_INPUT.value:
                    raise AppError("等待任务已发生变化，请刷新后重试", code=40986, status_code=409)
                if expected_task_version is not None and old.version != expected_task_version:
                    raise AppError("任务已被更新，请刷新后重试", code=40986, status_code=409)
                await self._cancel_owned_task(conversation.id, old, request_id)
            elif resolution.reason == "control_replace" and conversation.active_task_id is None:
                await self._cancel_pending(conversation.id, None, request_id)
            await self._suspend_open(conversation.id, except_id=None)
            entities = _entity_dicts(resolution.inherit_entities) or [
                item.as_dict() for item in extract_entities(resolution.goal or text, source_message_id=user_message_id)
            ]
            task = await self.repo.create(
                conversation_id=conversation.id,
                origin_message_id=user_message_id,
                goal=resolution.goal or text,
                task_type=resolution.task_type or infer_task_type(text),
                entity_refs=entities,
                status=BusinessTaskStatus.ACTIVE.value,
            )
            await self.repo.set_focus(conversation.id, task.id)
            conversation.active_task_id = task.id
            await self._stamp(conversation.id, user_message_id, assistant_message_id, task.id)
            return task
        if resolution.business_task_id is None:
            if resolution.relation == "CANCEL_TASK" and conversation.active_task_id is None:
                await self._cancel_pending(conversation.id, None, request_id)
            return None
        task = await self.repo.get_owned(conversation.id, resolution.business_task_id, lock=True)
        if task is None:
            raise AppError("指定的任务不存在或不属于当前会话", code=40486, status_code=404)
        if expected_task_version is not None and expected_task_version != task.version:
            raise AppError("任务已被更新，请刷新后重试", code=40986, status_code=409)
        if resolution.relation == "CANCEL_TASK":
            await self._cancel_owned_task(conversation.id, task, request_id)
            if conversation.active_task_id == task.id:
                await self.repo.set_focus(conversation.id, None)
                conversation.active_task_id = None
            await self._stamp(conversation.id, user_message_id, assistant_message_id, task.id)
            await self.session.refresh(task)
            return task
        if resolution.relation == "SWITCH_TASK":
            await self._suspend_open(conversation.id, except_id=task.id)
            await self._reopen_if_needed(task, resolution)
            await self.repo.set_focus(conversation.id, task.id)
            conversation.active_task_id = task.id
            await self._stamp(conversation.id, user_message_id, assistant_message_id, task.id)
            await self.session.refresh(task)
            return task
        await self._reopen_if_needed(task, resolution)
        if resolution.relation == "SUPPLEMENT_INPUT":
            pass
        merged = _entity_dicts(list(task.entity_refs or []) + list(resolution.inherit_entities))
        if merged != list(task.entity_refs or []):
            ok = await self.repo.update_if_version(
                conversation.id,
                task.id,
                task.version,
                entity_refs=merged,
                status=BusinessTaskStatus.ACTIVE.value
                if task.status == BusinessTaskStatus.SUSPENDED.value
                else task.status,
            )
            if not ok:
                raise AppError("任务已被更新，请刷新后重试", code=40986, status_code=409)
            await self.session.refresh(task)
        await self.repo.set_focus(conversation.id, task.id)
        conversation.active_task_id = task.id
        await self._stamp(conversation.id, user_message_id, assistant_message_id, task.id)
        return task

    async def _cancel_pending(self, conversation_id: int, task_id: int | None, request_id: str) -> None:
        """在 Task 状态事务内同步撤销 Skill 和 Intent 补参。"""
        from app.intent.store import IntentContextStore
        from app.skills.pending import PendingSkillService

        await PendingSkillService(self.session, self.context).cancel_active(
            conversation_id, request_id, business_task_id=task_id, legacy_only=task_id is None, commit=False,
        )
        await IntentContextStore(self.session, self.context).cancel_for_task(conversation_id, request_id, task_id)

    async def _cancel_owned_task(self, conversation_id: int, task: BusinessTask, request_id: str) -> None:
        ok = await self.repo.update_if_version(conversation_id, task.id, task.version,
            status=BusinessTaskStatus.CANCELLED.value, completed_at=datetime.now(UTC), expires_at=None)
        if not ok:
            raise AppError("任务已被更新，请刷新后重试", code=40986, status_code=409)
        await self._cancel_pending(conversation_id, task.id, request_id)

    async def _reopen_if_needed(self, task: BusinessTask, resolution: TaskResolution) -> None:
        if not resolution.reopen and task.status not in _REOPENABLE:
            return
        if task.status not in _REOPENABLE:
            return
        ok = await self.repo.update_if_version(
            task.conversation_id,
            task.id,
            task.version,
            status=BusinessTaskStatus.ACTIVE.value,
            completed_at=None,
            expires_at=None,
        )
        if not ok:
            raise AppError("任务已被更新，请刷新后重试", code=40986, status_code=409)
        await self.session.refresh(task)

    async def _suspend_open(self, conversation_id: int, except_id: int | None) -> None:
        rows = await self.repo.list_recent(conversation_id, limit=50)
        for row in rows:
            if except_id is not None and row.id == except_id:
                continue
            if row.status in _SUSPENDABLE:
                await self.repo.update_if_version(
                    conversation_id,
                    row.id,
                    row.version,
                    status=BusinessTaskStatus.SUSPENDED.value,
                    expires_at=row.expires_at if row.status == BusinessTaskStatus.WAITING_INPUT.value else None,
                )

    async def _stamp(
        self,
        conversation_id: int,
        user_message_id: int | None,
        assistant_message_id: int | None,
        task_id: int,
    ) -> None:
        ids = [item for item in (user_message_id, assistant_message_id) if item]
        await self.repo.stamp_messages(conversation_id, ids, task_id)

    async def mark_waiting(
        self,
        task: BusinessTask,
        *,
        missing: list[str],
        confirmed: dict[str, Any] | None = None,
    ) -> BusinessTask:
        ttl = max(60, settings.intent_pending_ttl_seconds)
        payload: dict[str, Any] = {
            "status": BusinessTaskStatus.WAITING_INPUT.value,
            "missing_params": missing,
            "expires_at": datetime.now(UTC) + timedelta(seconds=ttl),
        }
        if confirmed is not None:
            payload["confirmed_params"] = confirmed
        ok = await self.repo.update_if_version(task.conversation_id, task.id, task.version, **payload)
        if not ok:
            raise AppError("任务已被更新，请刷新后重试", code=40986, status_code=409)
        await self.session.refresh(task)
        return task

    async def mark_ready(
        self,
        task: BusinessTask,
        *,
        confirmed: dict[str, Any],
        entities: list[dict[str, Any]] | None = None,
    ) -> BusinessTask:
        merged_entities = _entity_dicts(list(task.entity_refs or []) + (entities or []))
        ok = await self.repo.update_if_version(
            task.conversation_id,
            task.id,
            task.version,
            status=BusinessTaskStatus.ACTIVE.value,
            confirmed_params=confirmed,
            missing_params=[],
            entity_refs=merged_entities,
            expires_at=None,
        )
        if not ok:
            raise AppError("任务已被更新，请刷新后重试", code=40986, status_code=409)
        await self.session.refresh(task)
        return task

    async def remember_run(self, task: BusinessTask, agent_run_id: int, expected_version: int) -> None:
        """Run 完成后只记录引用；版本变化时忽略，避免迟到结果覆盖新参数。"""
        await self.repo.update_if_version(
            task.conversation_id,
            task.id,
            expected_version,
            last_agent_run_id=agent_run_id,
            status=task.status if task.status != BusinessTaskStatus.WAITING_INPUT.value else BusinessTaskStatus.ACTIVE.value,
        )

    async def focus(self, conversation_id: int, task_id: int) -> BusinessTask:
        task = await self.repo.get_owned(conversation_id, task_id)
        if task is None:
            raise AppError("指定的任务不存在或不属于当前会话", code=40486, status_code=404)
        await self.repo.set_focus(conversation_id, task.id)
        return task

    async def cancel(self, conversation_id: int, task_id: int, expected_version: int | None = None) -> BusinessTask:
        task = await self.repo.get_owned(conversation_id, task_id, lock=True)
        if task is None:
            raise AppError("指定的任务不存在或不属于当前会话", code=40486, status_code=404)
        if expected_version is not None and expected_version != task.version:
            raise AppError("任务已被更新，请刷新后重试", code=40986, status_code=409)
        await self._cancel_owned_task(conversation_id, task, f"task-cancel-{task.id}")
        conversation = await self.session.get(Conversation, conversation_id)
        if conversation is not None and conversation.active_task_id == task.id:
            await self.repo.set_focus(conversation_id, None)
        await self.session.refresh(task)
        return task
