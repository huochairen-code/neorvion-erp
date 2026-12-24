"""Chat Run 进程内执行器：SSE 订阅与 Agent 执行分离。

执行权以 PostgreSQL AgentRun.worker_instance_id / heartbeat 为准；
Redis 仅缓存近期事件以便断线补发。进程退出后不得假设能从 Token 精确 Resume。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from redis.exceptions import RedisError

from app.core.config import settings
from app.core.tenant import TenantContext
from app.models.conversation import MessageStatus
from app.tasks.queue import async_redis


def open_run_session(tenant_id: int):
    """后台执行使用独立租户会话；测试可替换为内存 Session。"""
    from app.db.session import open_tenant_session

    return open_tenant_session(tenant_id)

logger = logging.getLogger(__name__)

WORKER_INSTANCE_ID = f"{os.getpid()}:{uuid.uuid4().hex[:8]}"

_TERMINAL_EVENTS = frozenset({"done", "error"})


def _lease_key(tenant_id: int, message_id: int) -> str:
    return f"copilot:chat-lease:{tenant_id}:{message_id}"


def _stream_key(tenant_id: int, message_id: int) -> str:
    return f"copilot:chat-events:{tenant_id}:{message_id}"


def _cancel_key(tenant_id: int, message_id: int) -> str:
    return f"copilot:chat-cancel:{tenant_id}:{message_id}"


_start_lock = asyncio.Lock()


@dataclass
class ChatLiveRun:
    """单个助手消息对应的本进程执行会话。"""

    tenant_id: int
    user_id: int
    conversation_id: int
    message_id: int
    request_id: str
    cancel: asyncio.Event = field(default_factory=asyncio.Event)
    seq: int = 0
    log: list[tuple[int, str, dict]] = field(default_factory=list)
    waiters: list[asyncio.Queue] = field(default_factory=list)
    task: asyncio.Task | None = None
    heartbeat_task: asyncio.Task | None = None
    closed: bool = False
    last_progress_at: float = field(default_factory=time.monotonic)
    execution_generation: int = 1
    phase: str = "preparing"
    business_task_id: int | None = None
    parent_run_id: int | None = None
    agent_run_id: int | None = None
    execution_source: str = "CHAT"
    started_monotonic: float = field(default_factory=time.monotonic)
    first_token_ms: int | None = None
    otel_context: Any = None

    async def cancel_requested(self) -> bool:
        return self.cancel.is_set()

    def publish(self, event: str, data: dict) -> int:
        from app.harness.events import correlate_event

        self.seq += 1
        payload = correlate_event(
            event,
            data,
            conversation_id=self.conversation_id,
            message_id=self.message_id,
            request_id=self.request_id,
            task_id=self.business_task_id,
            parent_run_id=self.parent_run_id,
            agent_run_id=self.agent_run_id,
            event_id=self.seq,
            tenant_id=self.tenant_id,
            actor_id=self.user_id,
            attempt_id=self.execution_generation,
            execution_source=self.execution_source,
        )
        payload["event_id"] = self.seq
        payload["sequence"] = self.seq
        payload["run_id"] = self.message_id
        payload["execution_generation"] = self.execution_generation
        if event == "message" and payload.get("delta") and self.first_token_ms is None:
            self.first_token_ms = int((time.monotonic() - self.started_monotonic) * 1000)
            payload["first_token_ms"] = self.first_token_ms
            try:
                from opentelemetry import trace
                from neorvion_observability import record_duration_ms

                span = trace.get_current_span()
                if span.is_recording():
                    span.set_attribute("neorvion.sse.first_token_ms", self.first_token_ms)
                    span.add_event("sse.first_token")
                record_duration_ms(
                    "neorvion.sse.first_token",
                    self.first_token_ms,
                    {
                        "service_name": "copilot",
                        "operation": "sse.first_token",
                        "execution_source": self.execution_source,
                    },
                )
            except Exception:
                pass
        item = (self.seq, event, payload)
        self.log.append(item)
        if len(self.log) > settings.chat_event_log_max:
            self.log = self.log[-settings.chat_event_log_max :]
        if event not in {"ping", "heartbeat"}:
            self.last_progress_at = time.monotonic()
        for waiter in list(self.waiters):
            try:
                waiter.put_nowait(item)
            except asyncio.QueueFull:
                pass
        return self.seq

    def close(self) -> None:
        self.closed = True
        if self.heartbeat_task is not None and not self.heartbeat_task.done():
            self.heartbeat_task.cancel()
        for waiter in list(self.waiters):
            try:
                waiter.put_nowait(None)
            except asyncio.QueueFull:
                pass
        self.waiters.clear()


class ChatRunHub:
    def __init__(self) -> None:
        self._runs: dict[tuple[int, int], ChatLiveRun] = {}

    def get(self, tenant_id: int, message_id: int) -> ChatLiveRun | None:
        return self._runs.get((tenant_id, message_id))

    def register(self, run: ChatLiveRun) -> ChatLiveRun:
        self._runs[(run.tenant_id, run.message_id)] = run
        return run

    def drop(self, tenant_id: int, message_id: int) -> None:
        self._runs.pop((tenant_id, message_id), None)

    def is_live(self, tenant_id: int, message_id: int) -> bool:
        run = self.get(tenant_id, message_id)
        if run is None or run.closed:
            return False
        if run.task is None:
            return True
        return not run.task.done()


hub = ChatRunHub()

# 仅当 Key 不存在，或 JSON 中的 instance_id 仍是当前 Worker 时才续约。
# 防止旧 Worker 在 Lease 过期、新执行者接手后，把别人的租约覆盖回去。
_LEASE_CAS = """
local current = redis.call('GET', KEYS[1])
if not current then
  redis.call('SET', KEYS[1], ARGV[1], 'EX', ARGV[3])
  return 1
end
if string.find(current, ARGV[2], 1, true) then
  redis.call('SET', KEYS[1], ARGV[1], 'EX', ARGV[3])
  return 1
end
return 0
"""


async def touch_lease(run: ChatLiveRun, agent_run_id: int | None = None) -> bool:
    """按 owner 续约。返回 False 表示租约已属于其他 Worker。Redis 故障时返回 True，改走 PostgreSQL 心跳。"""
    ttl = max(30, settings.chat_lease_seconds)
    body = json.dumps(
        {
            "instance_id": WORKER_INSTANCE_ID,
            "request_id": run.request_id,
            "seq": run.seq,
            "agent_run_id": agent_run_id,
            "execution_generation": run.execution_generation,
            "phase": run.phase,
            "heartbeat_at": datetime.now(UTC).isoformat(),
        }
    )
    owner_token = f'"instance_id": "{WORKER_INSTANCE_ID}"'
    try:
        kept = await async_redis().eval(
            _LEASE_CAS,
            1,
            _lease_key(run.tenant_id, run.message_id),
            body,
            owner_token,
            str(ttl),
        )
        return int(kept or 0) == 1
    except (RedisError, RuntimeError):
        logger.warning(
            "chat lease redis unavailable tenant_id=%s message_id=%s",
            run.tenant_id,
            run.message_id,
        )
        return True


async def probe_lease(tenant_id: int, message_id: int) -> str:
    """查看租约：alive / missing / unavailable。Redis 故障不得当成任务已死。"""
    try:
        value = await async_redis().get(_lease_key(tenant_id, message_id))
    except (RedisError, RuntimeError):
        return "unavailable"
    return "alive" if value else "missing"


async def lease_alive(tenant_id: int, message_id: int) -> bool:
    """仅在明确看到租约时为 True。补偿逻辑应使用 probe_lease，避免 Redis 故障误杀。"""
    return await probe_lease(tenant_id, message_id) == "alive"


def postgres_lease_valid(run: Any) -> bool:
    """AgentRun.lease_until 仍在未来，说明最近一次 PostgreSQL 心跳成功。"""
    until = getattr(run, "lease_until", None)
    if until is None:
        return False
    if until.tzinfo is None:
        until = until.replace(tzinfo=UTC)
    return until > datetime.now(UTC)


async def execution_claimed(tenant_id: int, message_id: int, run: Any | None = None) -> bool:
    """本进程 Hub、Redis 租约或 PostgreSQL lease_until 任一有效，则不得当孤儿回收。"""
    if hub.is_live(tenant_id, message_id):
        return True
    status = await probe_lease(tenant_id, message_id)
    if status == "alive":
        return True
    if status == "unavailable":
        # Redis 故障时不能证明任务已死，避免把仍在跑的 Graph 标成 INTERRUPTED。
        return True
    if run is not None and postgres_lease_valid(run):
        return True
    return False


async def append_event_stream(run: ChatLiveRun, seq: int, event: str, data: dict) -> None:
    try:
        await async_redis().xadd(
            _stream_key(run.tenant_id, run.message_id),
            {"seq": str(seq), "event": event, "data": json.dumps(data, ensure_ascii=False)},
            maxlen=settings.chat_event_log_max,
            approximate=True,
        )
        await async_redis().expire(_stream_key(run.tenant_id, run.message_id), max(300, settings.chat_lease_seconds * 20))
    except (RedisError, RuntimeError):
        return


async def replay_redis_events(
    tenant_id: int, message_id: int, after: int
) -> tuple[list[tuple[int, str, dict]], str]:
    last_id = "0-0"
    try:
        rows = await async_redis().xrange(_stream_key(tenant_id, message_id), min="-", max="+")
    except (RedisError, RuntimeError):
        return [], last_id
    items: list[tuple[int, str, dict]] = []
    for redis_id, fields in rows or []:
        last_id = str(redis_id)
        try:
            seq = int(fields.get("seq") or 0)
            event = str(fields.get("event") or "message")
            data = json.loads(fields.get("data") or "{}")
        except (TypeError, ValueError):
            continue
        if seq > after:
            items.append((seq, event, data if isinstance(data, dict) else {}))
    return items, last_id


async def cancel_flag_set(tenant_id: int, message_id: int) -> None:
    try:
        await async_redis().set(
            _cancel_key(tenant_id, message_id),
            "1",
            ex=max(300, settings.chat_lease_seconds * 20),
        )
    except (RedisError, RuntimeError):
        return


async def cancel_flag_raised(tenant_id: int, message_id: int) -> bool:
    try:
        return bool(await async_redis().get(_cancel_key(tenant_id, message_id)))
    except (RedisError, RuntimeError):
        return False


def _ping(message_id: int, seq: int) -> tuple[int, str, dict]:
    return seq, "ping", {
        "sequence": seq,
        "run_id": message_id,
        "debug_execution": settings.debug_execution_enabled(),
    }


async def _follow_live(
    live: ChatLiveRun,
    after: int,
    disconnected: Callable[[], Any] | None,
) -> AsyncIterator[tuple[int, str, dict]]:
    queue: asyncio.Queue = asyncio.Queue(maxsize=512)
    live.waiters.append(queue)
    try:
        while True:
            if disconnected is not None and await disconnected():
                return
            try:
                item = await asyncio.wait_for(queue.get(), timeout=settings.chat_heartbeat_seconds)
            except TimeoutError:
                yield _ping(live.message_id, live.seq)
                continue
            if item is None:
                return
            seq, event, data = item
            if seq > after:
                yield seq, event, data
            if event in _TERMINAL_EVENTS:
                return
    finally:
        if queue in live.waiters:
            live.waiters.remove(queue)


async def subscribe(
    tenant_id: int,
    user_id: int,
    message_id: int,
    after: int = 0,
    *,
    disconnected: Callable[[], Any] | None = None,
) -> AsyncIterator[tuple[int, str, dict]]:
    """按 sequence 补发后再接直播。HTTP 断开只结束本订阅，不取消 Run。"""
    del user_id
    last_seq = after
    live = hub.get(tenant_id, message_id)
    if live is not None:
        for seq, event, data in list(live.log):
            if seq <= last_seq:
                continue
            last_seq = seq
            yield seq, event, data
            if event in _TERMINAL_EVENTS:
                return
        if live.closed:
            return
        async for item in _follow_live(live, last_seq, disconnected):
            yield item
        return

    replayed, last_id = await replay_redis_events(tenant_id, message_id, after)
    if after > 0 and replayed and replayed[0][0] > after + 1:
        gap = {
            "sequence": after,
            "run_id": message_id,
            "message_id": message_id,
            "after": after,
            "available_from": replayed[0][0],
            "reason": "redis_stream_trimmed",
        }
        yield after, "replay_gap", gap
    for seq, event, data in replayed:
        last_seq = seq
        yield seq, event, data
        if event in _TERMINAL_EVENTS:
            return

    live = hub.get(tenant_id, message_id)
    if live is not None and not live.closed:
        for seq, event, data in list(live.log):
            if seq <= last_seq:
                continue
            last_seq = seq
            yield seq, event, data
            if event in _TERMINAL_EVENTS:
                return
        async for item in _follow_live(live, last_seq, disconnected):
            yield item
        return

    stream_key = _stream_key(tenant_id, message_id)
    empty_reads = 0
    while True:
        if disconnected is not None and await disconnected():
            return
        live = hub.get(tenant_id, message_id)
        if live is not None and not live.closed:
            for seq, event, data in list(live.log):
                if seq <= last_seq:
                    continue
                last_seq = seq
                yield seq, event, data
                if event in _TERMINAL_EVENTS:
                    return
            async for item in _follow_live(live, last_seq, disconnected):
                yield item
            return
        try:
            result = await async_redis().xread(
                {stream_key: last_id},
                block=int(settings.chat_heartbeat_seconds * 1000),
                count=100,
            )
        except (RedisError, RuntimeError):
            yield _ping(message_id, last_seq)
            await asyncio.sleep(settings.chat_heartbeat_seconds)
            empty_reads += 1
            if empty_reads >= 3 and not await lease_alive(tenant_id, message_id):
                return
            continue
        if not result:
            yield _ping(message_id, last_seq)
            if not await lease_alive(tenant_id, message_id) and hub.get(tenant_id, message_id) is None:
                return
            continue
        empty_reads = 0
        for _key, entries in result:
            for redis_id, fields in entries:
                last_id = str(redis_id)
                try:
                    seq = int(fields.get("seq") or 0)
                    event = str(fields.get("event") or "message")
                    data = json.loads(fields.get("data") or "{}")
                except (TypeError, ValueError):
                    continue
                if seq <= last_seq:
                    continue
                last_seq = seq
                yield seq, event, data if isinstance(data, dict) else {}
                if event in _TERMINAL_EVENTS:
                    return


async def request_cancel(tenant_id: int, message_id: int) -> bool:
    await cancel_flag_set(tenant_id, message_id)
    live = hub.get(tenant_id, message_id)
    if live is not None:
        live.cancel.set()
        return True
    return await lease_alive(tenant_id, message_id)


@dataclass(frozen=True, slots=True)
class ChatRunAuth:
    """仅存在于当前进程内存，禁止写入 Redis 任务参数。"""

    context: TenantContext
    access_token: str
    jwt_audiences: frozenset[str]
    request_id: str
    skill_mode: str
    skill_key: str | None
    user_message: str


async def ensure_live_run(turn: Any, auth: ChatRunAuth, *, generation: int = 1) -> ChatLiveRun:
    """预检开始前登记 Hub 与租约，避免 Intent/Skill 窗口被当成无 Run 孤儿。

    只复用同一 request_id 且仍活着的 Run。不同请求、已取消或已关闭的条目必须丢掉，
    否则测试夹具或重试会把旧 Hub 上的 cancel/seq 带到新任务。
    """
    async with _start_lock:
        existing = hub.get(auth.context.tenant_id, turn.message_id)
        same_request = existing is not None and existing.request_id == turn.request_id
        if (
            same_request
            and not existing.closed
            and not existing.cancel.is_set()
            and hub.is_live(auth.context.tenant_id, turn.message_id)
        ):
            return existing
        if same_request and existing.closed:
            return existing
        if existing is not None:
            if not existing.closed:
                existing.cancel.set()
                existing.close()
            hub.drop(auth.context.tenant_id, turn.message_id)
        live = ChatLiveRun(
            tenant_id=auth.context.tenant_id,
            user_id=auth.context.user_id,
            conversation_id=turn.conversation_id,
            message_id=turn.message_id,
            request_id=turn.request_id,
            execution_generation=generation,
            phase="preparing",
            business_task_id=getattr(turn, "business_task_id", None),
        )
        hub.register(live)
        live.heartbeat_task = asyncio.create_task(
            _preparing_heartbeat(live),
            name=f"chat-preflight-{turn.message_id}",
        )
        await touch_lease(live)
        logger.info(
            "RUN_PREPARING tenant_id=%s message_id=%s request_id=%s instance=%s generation=%s",
            live.tenant_id,
            live.message_id,
            turn.request_id,
            WORKER_INSTANCE_ID,
            live.execution_generation,
        )
        return live


async def _preparing_heartbeat(live: ChatLiveRun) -> None:
    """预检阶段不依赖模型事件。进程被断点暂停时本协程也会停，不能覆盖生产租约。"""
    try:
        while not live.closed and live.phase == "preparing":
            await touch_lease(live)
            await asyncio.sleep(max(1.0, settings.chat_heartbeat_seconds))
    except asyncio.CancelledError:
        return


async def start_persistent_run(
    *,
    turn: Any,
    auth: ChatRunAuth,
    reservation: Any | None = None,
    prepared_context: Any | None = None,
    skip_intent: bool = False,
    intent_resolution: Any | None = None,
    workflow: Any | None = None,
    live: ChatLiveRun | None = None,
) -> ChatLiveRun:
    """在独立租户会话中执行 Intent/Skill/Graph；测试也必须重建 Runtime，不得传原 HTTP Runtime。"""
    async with _start_lock:
        current = live or hub.get(auth.context.tenant_id, turn.message_id)
        stale = (
            current is not None
            and (
                current.closed
                or current.cancel.is_set()
                or current.request_id != turn.request_id
            )
        )
        if stale:
            if current is not None and not current.closed:
                current.cancel.set()
                current.close()
            hub.drop(auth.context.tenant_id, turn.message_id)
            current = None
        if current is None:
            current = ChatLiveRun(
                tenant_id=auth.context.tenant_id,
                user_id=auth.context.user_id,
                conversation_id=turn.conversation_id,
                message_id=turn.message_id,
                request_id=turn.request_id,
                execution_generation=getattr(prepared_context, "execution_generation", 1) or 1,
                business_task_id=getattr(prepared_context, "business_task_id", None)
                or getattr(turn, "business_task_id", None),
                parent_run_id=getattr(prepared_context, "parent_run_id", None),
            )
            hub.register(current)
        # 保持 preparing：预检心跳在 Runtime 重建期间仍需续租，避免出现无心跳空窗。
        logger.info(
            "RUN_STARTED tenant_id=%s message_id=%s request_id=%s instance=%s generation=%s",
            current.tenant_id,
            current.message_id,
            turn.request_id,
            WORKER_INSTANCE_ID,
            current.execution_generation,
        )
    # 锁只保护 Hub 登记。Graph 执行不得占着 _start_lock，否则心跳/重入会互相卡住。
    if settings.is_test:
        await _execute(
            current,
            turn,
            auth,
            reservation,
            prepared_context,
            skip_intent,
            intent_resolution,
            workflow,
        )
    else:
        from neorvion_observability import copy_context, use_copied_context

        current.otel_context = copy_context()

        async def _run_with_trace() -> None:
            with use_copied_context(current.otel_context):
                await _execute(
                    current,
                    turn,
                    auth,
                    reservation,
                    prepared_context,
                    skip_intent,
                    intent_resolution,
                    workflow,
                )

        current.task = asyncio.create_task(
            _run_with_trace(),
            name=f"chat-run-{turn.message_id}",
        )
    return current


async def _execute(
    live: ChatLiveRun,
    turn: Any,
    auth: ChatRunAuth,
    reservation: Any | None,
    prepared_context: Any | None = None,
    skip_intent: bool = False,
    intent_resolution: Any | None = None,
    workflow: Any | None = None,
) -> None:
    from app.api.deps import get_workflow
    from app.api.v1.chat import McpGateway, _active_skill, _prepare_with_intent, _runtime_from_auth
    from app.core.exceptions import AppError
    from app.execution.context import PreparedExecutionContext, apply_constraint_intersection
    from app.execution.reload import reload_prepared_skill
    from app.intent.integration import IntentClarification, apply_resolution_to_runtime
    from app.intent.schemas import IntentResolution
    from app.services.persistent_chat import PersistentChatService
    from app.services.quotas import enforce_runtime_governance, usage_tokens
    from app.skills.pending import PendingSkillPrompt

    session = open_run_session(auth.context.tenant_id)
    completed = False
    quota_released = reservation is None
    prepared = (
        prepared_context
        if isinstance(prepared_context, PreparedExecutionContext)
        else PreparedExecutionContext.model_validate(prepared_context)
        if prepared_context is not None
        else None
    )

    async def _quota(action: str, usage: Any | None = None) -> None:
        nonlocal quota_released
        if reservation is None or quota_released:
            return
        try:
            if action == "settle":
                await reservation.settle(usage_tokens(usage))
            elif action == "release":
                await reservation.release()
            else:
                await reservation.cancel()
            quota_released = True
        except Exception:
            logger.warning(
                "quota finalize failed action=%s message_id=%s",
                action,
                live.message_id,
                exc_info=True,
            )

    async def cancel_requested() -> bool:
        return live.cancel.is_set()

    try:
        workflow = workflow or get_workflow()
        service = PersistentChatService(session, auth.context, workflow)
        from app.api.v1.chat import _preflight_active

        async def publish_terminal_snapshot() -> None:
            """预检和终态竞争时，以数据库快照结束当前 SSE，不发送迟到的澄清。"""
            from app.services.conversations import ConversationService

            snapshot = await ConversationService(session, auth.context).prepare_subscribe(
                turn.conversation_id, turn.message_id
            )
            seq = live.publish(snapshot.event_name(), snapshot.to_event() | {"conversation_id": turn.conversation_id})
            await append_event_stream(live, seq, snapshot.event_name(), snapshot.to_event())

        governance = await enforce_runtime_governance(session, auth.context.tenant_id, "CHAT")
        mcp_gateway = await McpGateway.load(
            session,
            auth.context,
            allowed_tools=governance.allowed_tools,
            request_id=auth.request_id,
        )
        runtime = _runtime_from_auth(
            auth,
            session,
            conversation_id=turn.conversation_id,
            source_message_id=turn.message_id,
            governance=governance,
            mcp_gateway=mcp_gateway,
        )
        logger.info(
            "RUNTIME_REBUILT tenant_id=%s message_id=%s request_id=%s %s",
            live.tenant_id,
            live.message_id,
            turn.request_id,
            prepared.diagnostic_log() if prepared is not None else {"prepared": False},
        )
        from app.harness.coordinator import AgentHarness

        harness = AgentHarness()
        skill_session = None
        if prepared is not None and prepared.skip_intent:
            skip_intent = True
            if prepared.intent_resolution:
                intent_resolution = IntentResolution.model_validate(prepared.intent_resolution)
            apply_constraint_intersection(runtime, prepared)
            if intent_resolution is not None:
                apply_resolution_to_runtime(runtime, intent_resolution)
            skill_session = await reload_prepared_skill(session, auth.context, prepared, runtime)
            apply_constraint_intersection(runtime, prepared)
        elif skip_intent and intent_resolution is not None:
            apply_resolution_to_runtime(runtime, intent_resolution)
        if turn.duplicate_answer is None and not skip_intent:
            from neorvion_observability import business_attributes, start_span

            with start_span(
                "copilot.prepare",
                attributes=business_attributes(
                    request_id=turn.request_id,
                    run_id=live.message_id,
                    conversation_id=live.conversation_id,
                    tenant_id=live.tenant_id,
                    execution_source=live.execution_source,
                    request_type="CHAT",
                ),
            ):
                skill_session, intent_resolution = await _prepare_with_intent(
                session,
                auth.context,
                auth.user_message,
                turn.request_id,
                runtime,
                conversation_id=turn.conversation_id,
                message_id=turn.message_id,
                skill_mode=auth.skill_mode,
                explicit_skill_key=auth.skill_key,
                selector_adapter=workflow.adapter,
                recent_messages=[
                    {"role": str(item.get("role") or ""), "content": str(item.get("content") or "")}
                    for item in turn.history
                    if item.get("role") in {"user", "assistant"} and item.get("content")
                ],
            )
            if not await _preflight_active(service, turn, auth.context):
                await publish_terminal_snapshot()
                completed = True
                await _quota("release")
                return
            if intent_resolution is not None and intent_resolution.public_status:
                seq = live.publish("intent_resolved", intent_resolution.public_payload() | {
                    "request_id": turn.request_id,
                    "conversation_id": turn.conversation_id,
                    "message_id": turn.message_id,
                })
                await append_event_stream(live, seq, "intent_resolved", intent_resolution.public_payload())
            if isinstance(skill_session, (PendingSkillPrompt, IntentClarification)):
                if not await service.complete_without_run(turn, skill_session.answer, runtime):
                    await _preflight_active(service, turn, auth.context)
                    await publish_terminal_snapshot()
                    completed = True
                    await _quota("release")
                    return
                event_name = (
                    "skill_input_required"
                    if isinstance(skill_session, PendingSkillPrompt)
                    else "intent_clarification"
                )
                ids = {
                    "request_id": turn.request_id,
                    "conversation_id": turn.conversation_id,
                    "message_id": turn.message_id,
                }
                for name, data in (
                    (event_name, skill_session.public_data | ids),
                    ("message", ids | {"delta": skill_session.answer}),
                    ("done", ids | {"answer": skill_session.answer}),
                ):
                    seq = live.publish(name, data)
                    await append_event_stream(live, seq, name, data)
                completed = True
                await _quota("release")
                return
        if not await _preflight_active(service, turn, auth.context):
            await publish_terminal_snapshot()
            completed = True
            await _quota("release")
            return
        harness.bind_runtime(
            runtime,
            governance=governance,
            prepared=prepared,
            source=prepared.execution_source if prepared is not None else "CHAT",
        )
        if live.business_task_id is None:
            live.business_task_id = getattr(runtime, "business_task_id", None) or getattr(
                turn, "business_task_id", None
            )
        live.phase = "running"
        answer_prefix: list[str] = []
        last_snapshot = 0.0
        run_started_at = time.monotonic()

        async def owned_heartbeat() -> None:
            """独立短事务续租。禁止与 Graph 共用 AsyncSession，否则 LLM 等待期间会并发 commit。"""
            from app.repositories.conversations import ConversationRepository

            try:
                while not live.closed:
                    owned = True
                    if runtime.agent_run_id:
                        heartbeat_session = open_run_session(auth.context.tenant_id)
                        try:
                            repo = ConversationRepository(
                                heartbeat_session,
                                auth.context.tenant_id,
                                auth.context.user_id,
                            )
                            usage = None
                            control = getattr(runtime, "control", None)
                            if control is not None:
                                usage = control.snapshot()
                                usage["execution_source"] = getattr(runtime, "execution_source", "CHAT")
                            else:
                                usage = {"execution_source": getattr(runtime, "execution_source", "CHAT")}
                            if live.first_token_ms is not None:
                                usage["first_token_ms"] = live.first_token_ms
                            owned = await repo.heartbeat_agent_run(
                                int(runtime.agent_run_id),
                                event_seq=live.seq,
                                progress=False,
                                usage=usage,
                            )
                            await heartbeat_session.commit()
                        finally:
                            await heartbeat_session.close()
                    if not owned:
                        live.cancel.set()
                        return
                    kept = await touch_lease(
                        live, int(runtime.agent_run_id) if runtime.agent_run_id else None
                    )
                    if not kept:
                        live.cancel.set()
                        return
                    await asyncio.sleep(max(1.0, settings.chat_heartbeat_seconds))
            except asyncio.CancelledError:
                return
            except Exception:
                logger.warning("execution heartbeat failed message_id=%s", live.message_id, exc_info=True)

        if live.heartbeat_task is not None and not live.heartbeat_task.done():
            live.heartbeat_task.cancel()
        live.heartbeat_task = asyncio.create_task(owned_heartbeat(), name=f"chat-heartbeat-{live.message_id}")
        from neorvion_observability import business_attributes, start_span

        with start_span(
            "copilot.agent.run",
            attributes=business_attributes(
                request_id=turn.request_id,
                run_id=live.message_id,
                agent_run_id=live.agent_run_id,
                conversation_id=live.conversation_id,
                tenant_id=live.tenant_id,
                execution_source=live.execution_source,
                request_type="CHAT",
            ),
        ):
            async for event in service.events(turn, runtime, cancel_requested, _active_skill(skill_session)):
                if runtime.agent_run_id:
                    live.agent_run_id = int(runtime.agent_run_id)
                live.execution_source = str(getattr(runtime, "execution_source", None) or live.execution_source)
                name = str(event.get("event") or "message")
                data = event.get("data") if isinstance(event.get("data"), dict) else {}
                seq = live.publish(name, data)
                await append_event_stream(live, seq, name, data)
                if await cancel_flag_raised(live.tenant_id, live.message_id):
                    live.cancel.set()
                if name == "message" and data.get("delta"):
                    answer_prefix.append(str(data.get("delta") or ""))
                    now = time.monotonic()
                    if now - last_snapshot >= max(2.0, settings.chat_heartbeat_seconds):
                        last_snapshot = now
                        await service.save_answer_snapshot(turn, "".join(answer_prefix), seq)
                if name == "done":
                    completed = True
                    await _quota("settle", data.get("usage"))
                idle_timeout = settings.execution_timeout_enabled() and (
                    time.monotonic() - live.last_progress_at > settings.chat_execution_timeout_seconds
                )
                wall = runtime.max_execution_seconds
                wall_timeout = wall is not None and (time.monotonic() - run_started_at) > wall
                if idle_timeout or wall_timeout:
                    runtime.termination_status = MessageStatus.TIMED_OUT.value
                    runtime.termination_code = 50482
                    raise AppError("任务执行超时", code=50482, status_code=504)
        if not completed:
            from app.services.conversations import ConversationService

            try:
                snapshot = await ConversationService(session, auth.context).prepare_subscribe(
                    turn.conversation_id, turn.message_id
                )
            except AppError as exc:
                # 假会话或消息已不存在时，不能把补快照的 404 伪装成模型失败。
                logger.info(
                    "terminal snapshot unavailable tenant_id=%s message_id=%s code=%s",
                    live.tenant_id,
                    live.message_id,
                    exc.code,
                )
                snapshot = None
            if snapshot is not None and snapshot.status != MessageStatus.RUNNING.value:
                seq = live.publish("done", snapshot.to_event() | {"conversation_id": turn.conversation_id})
                await append_event_stream(live, seq, "done", snapshot.to_event())
                completed = True
    except AppError as exc:
        if not completed:
            try:
                await service.fail_before_run(turn, exc.code)
            except Exception:
                logger.exception("fail_before_run after AppError message_id=%s", live.message_id)
        seq = live.publish(
            "error",
            {
                "code": exc.code,
                "message": exc.message,
                "request_id": turn.request_id,
                "conversation_id": turn.conversation_id,
                "message_id": turn.message_id,
                "stop_reason": (
                    exc.data.get("stop_reason")
                    if isinstance(exc.data, dict)
                    else None
                ),
            },
        )
        await append_event_stream(live, seq, "error", {"code": exc.code, "message": exc.message})
        logger.info(
            "RUN_FAILED tenant_id=%s message_id=%s request_id=%s code=%s",
            live.tenant_id,
            live.message_id,
            turn.request_id,
            exc.code,
        )
    except Exception:
        if not completed:
            try:
                await service.fail_before_run(turn, 50268)
            except Exception:
                logger.exception("fail_before_run after error message_id=%s", live.message_id)
        logger.exception(
            "RUN_FAILED tenant_id=%s message_id=%s request_id=%s",
            live.tenant_id,
            live.message_id,
            turn.request_id,
        )
        seq = live.publish(
            "error",
            {
                "code": 50268,
                "message": "模型生成失败",
                "request_id": turn.request_id,
                "conversation_id": turn.conversation_id,
                "message_id": turn.message_id,
            },
        )
        await append_event_stream(live, seq, "error", {"code": 50268})
    finally:
        await _quota("cancel")
        live.close()
        asyncio.create_task(_expire_run(live), name=f"expire-chat-run-{live.message_id}")
        await session.close()
        logger.info(
            "RUN_%s tenant_id=%s message_id=%s request_id=%s instance=%s",
            "COMPLETED" if completed else "INTERRUPTED",
            live.tenant_id,
            live.message_id,
            turn.request_id,
            WORKER_INSTANCE_ID,
        )


async def _expire_run(live: ChatLiveRun) -> None:
    delay = 0.05 if settings.is_test else min(120, max(30, settings.chat_lease_seconds))
    await asyncio.sleep(delay)
    current = hub.get(live.tenant_id, live.message_id)
    if current is live:
        hub.drop(live.tenant_id, live.message_id)
