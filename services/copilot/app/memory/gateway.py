"""统一记忆查询与候选写入。本地 Copilot 与跨服务 HTTP 共用同一套 Policy。"""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.core.tenant import TenantContext
from app.memory.apply import MemoryApplyService
from app.memory.catalog import SERVICE_COPILOT, canonical_memory_key, get_spec, known_service
from app.memory.filter import contains_injection, contains_sensitive
from app.memory.policy import (
    MemoryCaller,
    can_candidate_key,
    can_query,
    can_read_item,
    can_submit_candidate,
    candidate_write_scope,
    owner_namespace,
)
from app.memory.schemas import MemoryContextItem, NormalizedCandidate
from app.models.memory import MemoryScope, MemoryStatus, UserMemory
from app.repositories.memories import MemoryRepository

logger = logging.getLogger(__name__)


class MemoryGateway:
    def __init__(self, session: AsyncSession, caller: MemoryCaller) -> None:
        self.session = session
        self.caller = caller
        self.repo = MemoryRepository(session, caller.tenant_id, caller.user_id)

    async def query(
        self,
        *,
        task_type: str | None = None,
        scene: str | None = None,
        memory_keys: list[str] | None = None,
        memory_types: list[str] | None = None,
        limit: int = 8,
        token_budget: int = 400,
        current_message: str = "",
        request_id: str | None = None,
    ) -> tuple[list[MemoryContextItem], int, str | None]:
        started = time.monotonic()
        gate = can_query(self.caller)
        if not gate.allowed:
            await self._audit("query", False, gate.reason, request_id, [], [], started)
            raise AppError("无权读取记忆", code=40380, status_code=403)
        settings_row = await self.repo.settings()
        share_enabled = bool(settings_row.cross_service_share_enabled) if settings_row else False
        granted = await self.repo.active_granted_services()
        caller = MemoryCaller(
            tenant_id=self.caller.tenant_id,
            user_id=self.caller.user_id,
            service_id=self.caller.service_id,
            user_permissions=self.caller.user_permissions,
            service_scopes=self.caller.service_scopes,
            is_local=self.caller.is_local,
            subject_type=self.caller.subject_type,
            share_enabled=share_enabled,
            granted_services=granted,
        )
        rows = await self.repo.query_active_for_policy(limit=80)
        tenant_rows = []
        if can_read_item(
            caller,
            memory_key="copilot.response.language",
            scope=MemoryScope.TENANT_SHARED.value,
            status=MemoryStatus.ACTIVE.value,
            owner_service="",
            source_service=SERVICE_COPILOT,
            allowed_services=[],
            memory_user_id=None,
        ).allowed:
            tenant_rows = await self.repo.list_tenant_memories(status=MemoryStatus.ACTIVE.value)
        wanted_keys = {canonical_memory_key(item) or item for item in (memory_keys or []) if item}
        wanted_types = {item for item in (memory_types or []) if item}
        ranked: list[tuple[int, MemoryContextItem]] = []
        for row in rows:
            if wanted_keys and row.memory_key not in wanted_keys:
                continue
            if wanted_types and row.memory_type not in wanted_types:
                continue
            decision = can_read_item(
                caller,
                memory_key=row.memory_key,
                scope=row.scope,
                status=row.status,
                owner_service=row.owner_service,
                source_service=row.source_service,
                allowed_services=list(row.allowed_services or []),
                memory_user_id=row.user_id,
            )
            if not decision.allowed:
                continue
            item = _item_from_user(row)
            ranked.append((_priority(row.scope, current_message, task_type or scene, row), item))
        for row in tenant_rows:
            if wanted_keys and row.memory_key not in wanted_keys:
                continue
            if wanted_types and row.memory_type not in wanted_types:
                continue
            spec = get_spec(row.memory_key)
            if spec is None or caller.service_id not in spec.readable_services:
                continue
            item = MemoryContextItem(
                memory_id=row.id,
                version=row.version,
                memory_type=row.memory_type,
                memory_key=row.memory_key,
                content=row.content[:240],
                scope=MemoryScope.TENANT_SHARED.value,
                source_service=row.source_service,
            )
            ranked.append((2, item))
        ranked.sort(key=lambda pair: pair[0], reverse=True)
        selected: list[MemoryContextItem] = []
        used_tokens = 0
        seen_keys: set[str] = set()
        for _score, item in ranked:
            if item.memory_key in seen_keys:
                continue
            if len(selected) >= max(1, limit):
                break
            size = _estimate_tokens(f"{item.memory_key}:{item.content}")
            if selected and used_tokens + size > max(32, token_budget):
                continue
            selected.append(item)
            seen_keys.add(item.memory_key)
            used_tokens += size
        await self._audit(
            "query",
            True,
            None,
            request_id,
            [item.memory_id for item in selected],
            [item.version for item in selected],
            started,
        )
        return selected, used_tokens, None

    async def submit_candidate(
        self,
        *,
        memory_key: str,
        content: str,
        structured_value: dict | None,
        request_id: str,
        source_event_id: str | None = None,
    ) -> dict:
        started = time.monotonic()
        gate = can_submit_candidate(self.caller)
        if not gate.allowed:
            await self._audit("candidate", False, gate.reason, request_id, [], [], started)
            raise AppError("无权提交记忆候选", code=40381, status_code=403)
        canonical = canonical_memory_key(memory_key)
        if canonical is None:
            raise AppError("不支持的记忆键", code=40091, status_code=400)
        if contains_sensitive(content) or contains_injection(content):
            raise AppError("记忆内容包含敏感信息或注入指令", code=40092, status_code=400)
        text = content.strip()
        if not text or len(text) > 500:
            raise AppError("记忆内容长度不合法", code=40093, status_code=400)
        spec = get_spec(canonical)
        if spec is None:
            raise AppError("不支持的记忆键", code=40091, status_code=400)
        try:
            scope = candidate_write_scope(canonical)
        except ValueError as exc:
            raise AppError("不支持的记忆作用域", code=40094, status_code=400) from exc
        key_gate = can_candidate_key(self.caller, canonical, scope)
        if not key_gate.allowed:
            await self._audit("candidate", False, key_gate.reason, request_id, [], [], started)
            raise AppError("该服务不能提交此记忆", code=40382, status_code=403)
        existing = await self.repo.get_idempotency(self.caller.service_id, request_id)
        if existing is not None:
            await self._audit(
                "candidate",
                True,
                "idempotent",
                request_id,
                [existing.memory_id] if existing.memory_id else [],
                [],
                started,
            )
            return {
                "memory_id": existing.memory_id,
                "memory_key": canonical,
                "status": MemoryStatus.CANDIDATE.value,
                "version": None,
                "idempotent": True,
                "skipped": existing.memory_id is None,
                "skip_reason": existing.skip_reason,
            }
        context = TenantContext(
            user_id=self.caller.user_id,
            tenant_id=self.caller.tenant_id,
            member_id=0,
            is_owner=False,
            role="USER",
            permission_codes=self.caller.user_permissions,
        )
        candidate = NormalizedCandidate(
            memory_type=spec.memory_type,
            memory_key=canonical,
            content=text,
            value=dict(structured_value or {}),
            confidence=1.0,
            explicit=True,
            inferred=False,
            evidence_message_ids=[],
            operation="UPSERT",
            auto_save=False,
        )
        apply = MemoryApplyService(self.session, context)
        try:
            stats = await apply.apply_candidates(
                [candidate],
                conversation_id=None,
                business_task_id=None,
                agent_run_id=None,
                user_message_id=None,
                extraction_job_id=None,
                user_text=text,
                evidence_at=datetime.now(UTC),
                actor="USER",
                source_kind="USER",
                scope=scope,
                source_service=self.caller.service_id,
                owner_service=owner_namespace(scope, self.caller.service_id),
                force_candidate=True,
            )
            await self.repo.save_idempotency(
                self.caller.service_id,
                request_id,
                memory_id=int(stats.get("memory_id") or 0) or None,
                skip_reason=None if stats.get("written") else "conflict",
            )
            memory_id = int(stats.get("memory_id") or 0) or None
            await self._audit(
                "candidate",
                True,
                None,
                request_id,
                [memory_id] if memory_id else [],
                [],
                started,
            )
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            replay = await self.repo.get_idempotency(self.caller.service_id, request_id)
            if replay is not None:
                return {
                    "memory_id": replay.memory_id,
                    "memory_key": canonical,
                    "status": MemoryStatus.CANDIDATE.value,
                    "version": None,
                    "idempotent": True,
                    "skipped": replay.memory_id is None,
                    "skip_reason": replay.skip_reason,
                }
            raise AppError("重复提交冲突", code=40995, status_code=409) from None
        del source_event_id
        return {
            "memory_id": memory_id,
            "memory_key": canonical,
            "status": MemoryStatus.CANDIDATE.value,
            "version": 1,
            "idempotent": False,
            "skipped": not bool(stats.get("written")),
            "skip_reason": None if stats.get("written") else "conflict",
        }

    async def _audit(
        self,
        action: str,
        allowed: bool,
        deny_reason: str | None,
        request_id: str | None,
        memory_ids: list[int],
        memory_versions: list[int],
        started: float,
    ) -> None:
        try:
            latency = int((time.monotonic() - started) * 1000)
            await self.repo.add_access_audit(
                caller_service=self.caller.service_id,
                action=action,
                allowed=allowed,
                deny_reason=deny_reason,
                request_id=request_id,
                memory_ids=[item for item in memory_ids if item],
                memory_versions=memory_versions,
                latency_ms=latency,
            )
            logger.info(
                "memory_access action=%s allowed=%s service=%s tenant_id=%s user_id=%s reason=%s ids=%s latency_ms=%s request_id=%s",
                action,
                allowed,
                self.caller.service_id,
                self.caller.tenant_id,
                self.caller.user_id,
                deny_reason,
                memory_ids,
                latency,
                request_id,
            )
        except Exception:
            logger.warning("memory audit failed tenant_id=%s", self.caller.tenant_id, exc_info=True)


def _estimate_tokens(text: str) -> int:
    from app.context.tokenizer import estimate_tokens

    return estimate_tokens(text)


def local_copilot_caller(context: TenantContext) -> MemoryCaller:
    return MemoryCaller(
        tenant_id=context.tenant_id,
        user_id=context.user_id,
        service_id=SERVICE_COPILOT,
        user_permissions=context.permission_codes,
        service_scopes=frozenset({"memory:service:read", "memory:service:candidate"}),
        is_local=True,
        subject_type="USER",
    )


def _item_from_user(row: UserMemory) -> MemoryContextItem:
    return MemoryContextItem(
        memory_id=row.id,
        version=row.version,
        memory_type=row.memory_type,
        memory_key=row.memory_key,
        content=row.content[:240],
        scope=row.scope,
        source_service=row.source_service,
        owner_service=row.owner_service,
    )


def _priority(scope: str, current_message: str, task_type: str | None, row: UserMemory) -> int:
    score = 1
    if scope == MemoryScope.SERVICE_PRIVATE.value:
        score += 20
    elif scope == MemoryScope.USER_SHARED.value:
        score += 10
    spec = get_spec(row.memory_key)
    text = (current_message or "").lower()
    task = (task_type or "").lower()
    if spec is not None:
        for prefix in spec.task_prefixes:
            if prefix and prefix in task:
                score += 5
        if spec.key.split(".")[-1] in text:
            score += 2
    if row.explicit:
        score += 1
    return score
