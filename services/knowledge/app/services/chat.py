"""知识问答。LLM 调用期间不持有数据库事务。"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.ai.factory import get_chat_client
from app.core.config import settings
from app.core.exceptions import AppError
from app.core.tenant import TenantContext
from app.models.knowledge import KnowledgeBase
from app.models.rag import (
    Conversation,
    Message,
    MessageCitation,
    MessageRole,
    MessageStatus,
)
from app.repositories.rag import ConversationRepository
from app.evaluation.prompt import SYSTEM_PROMPT, build_rag_messages
from app.memory.client import empty_memory_result, get_memory_client, memory_system_text
from app.services.retrieval import RetrievalService, RetrievedHit
from neorvion_memory import MemoryAuthError, MemoryQueryRequest

_REFUSE = "知识库中没有足够依据回答该问题。我不会把缺少证据的猜测当成事实。"
_SYSTEM = SYSTEM_PROMPT


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


class ChatService:
    def __init__(
        self,
        session: AsyncSession,
        context: TenantContext,
        *,
        access_token: str | None = None,
    ) -> None:
        self.session = session
        self.context = context
        self.access_token = access_token
        self.conversations = ConversationRepository(session, context.tenant_id)

    async def create_conversation(self, title: str | None, knowledge_base_ids: list[int] | None) -> Conversation:
        bases = await RetrievalService(self.session, self.context)._authorized_base_ids(knowledge_base_ids)
        row = Conversation(
            tenant_id=self.context.tenant_id,
            title=(title or "新对话").strip() or "新对话",
            knowledge_base_ids=bases,
            created_by=self.context.user_id,
        )
        self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def list_conversations(self, page: int, page_size: int):
        return await self.conversations.list_page(user_id=self.context.user_id, page=page, page_size=page_size)

    async def get_conversation(self, conversation_id: int) -> Conversation:
        row = await self.conversations.get_owned(conversation_id, self.context.user_id)
        if row is None:
            raise AppError("会话不存在或不可访问", code=40470, status_code=404)
        return row

    async def delete_conversation(self, conversation_id: int) -> None:
        row = await self.get_conversation(conversation_id)
        row.deleted_at = datetime.now(UTC)
        await self.session.commit()

    async def update_conversation(
        self,
        conversation_id: int,
        *,
        title: str | None,
        knowledge_base_ids: list[int] | None,
    ) -> Conversation:
        row = await self.get_conversation(conversation_id)
        if title is not None:
            row.title = title.strip() or row.title
        if knowledge_base_ids is not None:
            bases = await RetrievalService(self.session, self.context)._authorized_base_ids(
                knowledge_base_ids or None
            )
            row.knowledge_base_ids = bases
            flag_modified(row, "knowledge_base_ids")
        row.updated_at = datetime.now(UTC)
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def stream_answer(
        self,
        conversation_id: int,
        question: str,
        *,
        strategy: str,
        top_k: int | None,
        rerank: bool,
        disconnected,
        regenerate_of: int | None = None,
        client_request_id: str | None = None,
    ) -> AsyncIterator[str]:
        """产出 SSE 文本。调用方不要在流式期间占用外层事务。"""
        question_text = question.strip()
        history_cutoff: int | None = None
        current_user_id: int | None = None
        try:
            conversation, assistant, question_text, history_cutoff, current_user_id, replay = (
                await self._begin_turn(
                    conversation_id,
                    question_text,
                    strategy=strategy,
                    regenerate_of=regenerate_of,
                    client_request_id=client_request_id,
                )
            )
        except AppError as exc:
            yield _sse("error", {"message": exc.message, "code": exc.code})
            return
        if replay is not None:
            yield _sse("token", {"text": replay.content})
            yield _sse("done", {"message_id": replay.id, "usage": replay.usage, "replayed": True})
            return
        yield _sse("status", {"stage": "retrieving", "message_id": assistant.id})

        retrieval = RetrievalService(self.session, self.context)
        started = datetime.now(UTC)
        try:
            result = await retrieval.search(
                question_text,
                knowledge_base_ids=list(conversation.knowledge_base_ids or []),
                strategy=strategy,
                top_k=top_k,
                rerank=rerank,
                persist_log=True,
                conversation_id=conversation.id,
                message_id=assistant.id,
            )
        except AppError as exc:
            await self._fail_assistant(assistant.id, exc.message)
            yield _sse("error", {"message": exc.message, "code": exc.code})
            return

        for hit in result.hits:
            yield _sse(
                "citation",
                {
                    "chunk_id": hit.chunk_id,
                    "document_id": hit.document_id,
                    "knowledge_base_id": hit.knowledge_base_id,
                    "filename": hit.filename,
                    "page_no": hit.page_no,
                    "heading": hit.heading,
                    "snippet": hit.content[:400],
                    "rank": hit.final_rank,
                    "vector_score": hit.vector_score,
                    "keyword_score": hit.keyword_score,
                    "rrf_score": hit.rrf_score,
                    "rerank_score": hit.rerank_score,
                },
            )

        if not result.hits:
            refuse = await self._refuse_text(result.knowledge_base_ids)
            await self._complete_assistant(assistant.id, refuse, [], result.strategy, None, 0)
            yield _sse("token", {"text": refuse})
            yield _sse("done", {"message_id": assistant.id, "usage": None})
            return

        yield _sse("status", {"stage": "generating", "message_id": assistant.id})
        from neorvion_observability import business_attributes, record_duration_ms, start_span
        history = await self._history_messages(
            conversation.id,
            exclude_id=assistant.id,
            before_id=history_cutoff,
            exclude_user_id=current_user_id,
        )
        memory_result, memory_latency_ms = await self._load_memories(question_text)
        yield _sse(
            "memory",
            {
                "used_memory_ids": [item.memory_id for item in memory_result.items],
                "used_memory_versions": [item.version for item in memory_result.items],
                "count": len(memory_result.items),
                "latency_ms": memory_latency_ms,
                "tokens": memory_result.used_tokens,
                "degraded": memory_result.degraded,
                "degrade_reason": memory_result.degrade_reason,
            },
        )
        prompt = self._build_messages(
            question_text,
            result.hits,
            history,
            memory_text=memory_system_text(memory_result.items),
        ).messages
        chunks: list[str] = []
        usage = None
        first_token_ms = None
        gen_started = time.perf_counter()
        try:
            with start_span(
                "knowledge.rag.generate",
                attributes=business_attributes(
                    tenant_id=self.context.tenant_id,
                    conversation_id=conversation.id,
                    run_id=assistant.id,
                    request_type="RAG",
                ),
            ) as gen_span:
                from neorvion_model_gateway import ModelRequest, use_request

                client = get_chat_client()
                with use_request(
                    ModelRequest(
                        source_service="knowledge",
                        model_type="CHAT",
                        alias="knowledge.rag.answer",
                        tenant_id=self.context.tenant_id,
                        user_id=self.context.user_id,
                        scene="knowledge.rag.answer",
                        business_purpose="knowledge.rag.answer",
                        hard_budget=settings.model_gateway_hard_budget,
                    )
                ):
                    stream = client.stream(prompt)
                    async for delta in stream:
                        if await disconnected():
                            await self._cancel_assistant(assistant.id, "".join(chunks))
                            yield _sse("error", {"message": "生成已取消", "code": 49901})
                            return
                        if delta.text:
                            chunks.append(delta.text)
                            if first_token_ms is None:
                                first_token_ms = int((time.perf_counter() - gen_started) * 1000)
                                gen_span.set_attribute("neorvion.sse.first_token_ms", first_token_ms)
                                gen_span.add_event("sse.first_token")
                                record_duration_ms(
                                    "neorvion.sse.first_token",
                                    first_token_ms,
                                    {
                                        "service_name": "knowledge",
                                        "operation": "sse.first_token",
                                        "execution_source": "RAG",
                                    },
                                )
                            yield _sse("token", {"text": delta.text})
                        if delta.finished:
                            usage = {
                                "prompt_tokens": delta.prompt_tokens,
                                "completion_tokens": delta.completion_tokens,
                            }
        except AppError as exc:
            await self._fail_assistant(assistant.id, exc.message)
            yield _sse("error", {"message": exc.message, "code": exc.code})
            return
        except Exception:
            await self._fail_assistant(assistant.id, "生成失败")
            yield _sse("error", {"message": "生成失败", "code": 50264})
            return

        latency = int((datetime.now(UTC) - started).total_seconds() * 1000)
        answer = "".join(chunks).strip() or _REFUSE
        await self._complete_assistant(assistant.id, answer, result.hits, result.strategy, usage, latency)
        yield _sse("done", {"message_id": assistant.id, "usage": usage, "latency_ms": latency})

    async def _begin_turn(
        self,
        conversation_id: int,
        question_text: str,
        *,
        strategy: str,
        regenerate_of: int | None,
        client_request_id: str | None,
    ) -> tuple[Conversation, Message, str, int | None, int | None, Message | None]:
        """短事务锁定会话、处理幂等并写入占位消息。LLM 调用前必须 commit。"""
        conversation = await self.conversations.lock_conversation(conversation_id, self.context.user_id)
        if conversation is None:
            raise AppError("会话不存在或不可访问", code=40470, status_code=404)
        idempotency = (client_request_id or "").strip() or None
        if idempotency:
            existing_assistant = await self.conversations.find_request(
                conversation.id, idempotency, MessageRole.ASSISTANT.value
            )
            if existing_assistant is not None:
                existing_user = await self.conversations.find_request(
                    conversation.id, idempotency, MessageRole.USER.value
                )
                if existing_user is not None and existing_user.content.strip() != question_text:
                    raise AppError("同一幂等请求与原文冲突", code=40971, status_code=409)
                await self.session.commit()
                if existing_assistant.status == MessageStatus.COMPLETED.value:
                    return conversation, existing_assistant, question_text, None, None, existing_assistant
                if existing_assistant.status == MessageStatus.STREAMING.value:
                    raise AppError("同一请求正在生成", code=40972, status_code=409)
                raise AppError("该请求已终止，请使用新的 client_request_id", code=40973, status_code=409)
        streaming = await self.conversations.active_streaming(conversation.id)
        if streaming is not None:
            age = datetime.now(UTC) - (streaming.created_at or datetime.now(UTC))
            if age.total_seconds() < 120:
                raise AppError("该会话已有生成任务", code=40970, status_code=409)
            streaming.status = MessageStatus.FAILED.value
            streaming.error_message = "生成中断，已收敛异常 STREAMING 状态"
        history_cutoff: int | None = None
        current_user_id: int | None = None
        if regenerate_of is not None:
            original = await self.session.get(Message, regenerate_of)
            if (
                original is None
                or original.tenant_id != self.context.tenant_id
                or original.conversation_id != conversation.id
                or original.role != MessageRole.ASSISTANT.value
            ):
                raise AppError("原回答不存在或不可重新生成", code=40472, status_code=404)
            history_cutoff = original.id
            prior_user = await self.session.scalar(
                select(Message)
                .where(
                    Message.tenant_id == self.context.tenant_id,
                    Message.conversation_id == conversation.id,
                    Message.role == MessageRole.USER.value,
                    Message.id < original.id,
                )
                .order_by(Message.id.desc())
            )
            if prior_user is not None:
                question_text = prior_user.content.strip()
                current_user_id = prior_user.id
        else:
            user = Message(
                tenant_id=self.context.tenant_id,
                conversation_id=conversation.id,
                role=MessageRole.USER.value,
                content=question_text,
                status=MessageStatus.COMPLETED.value,
                created_by=self.context.user_id,
                client_request_id=idempotency,
            )
            self.session.add(user)
            await self.session.flush()
            current_user_id = user.id
        assistant = Message(
            tenant_id=self.context.tenant_id,
            conversation_id=conversation.id,
            role=MessageRole.ASSISTANT.value,
            content="",
            status=MessageStatus.STREAMING.value,
            retrieval_strategy=strategy,
            created_by=self.context.user_id,
            client_request_id=idempotency,
            regenerate_of_message_id=regenerate_of,
        )
        self.session.add(assistant)
        conversation.updated_at = datetime.now(UTC)
        if conversation.title == "新对话":
            conversation.title = question_text[:40]
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise AppError("重复请求或并发生成冲突", code=40971, status_code=409) from exc
        await self.session.refresh(assistant)
        return conversation, assistant, question_text, history_cutoff, current_user_id, None

    async def _refuse_text(self, knowledge_base_ids: list[int]) -> str:
        if not knowledge_base_ids:
            return _REFUSE
        rows = (
            await self.session.execute(
                select(KnowledgeBase.id, KnowledgeBase.name).where(
                    KnowledgeBase.tenant_id == self.context.tenant_id,
                    KnowledgeBase.id.in_(knowledge_base_ids),
                    KnowledgeBase.deleted_at.is_(None),
                )
            )
        ).all()
        names = {int(row.id): str(row.name) for row in rows}
        ordered = [names[item] for item in knowledge_base_ids if item in names]
        if not ordered:
            return _REFUSE
        return (
            f"{_REFUSE}\n当前会话检索范围：{'、'.join(ordered)}。"
            "若答案在其他知识库，请在问答页更换本会话绑定的知识库后再问。"
        )

    async def _history_messages(
        self,
        conversation_id: int,
        *,
        exclude_id: int,
        before_id: int | None = None,
        exclude_user_id: int | None = None,
    ) -> list[Message]:
        keep = settings.chat_history_turns * 2
        rows = await self.conversations.history_window(
            conversation_id,
            exclude_id=exclude_id,
            before_id=before_id,
            limit=keep + 2,
        )
        usable = [
            item
            for item in rows
            if item.id != exclude_id and (exclude_user_id is None or item.id != exclude_user_id)
        ]
        return usable[-keep:]

    def _build_messages(
        self,
        question: str,
        hits: list[RetrievedHit],
        history: list[Message],
        memory_text: str | None = None,
    ):
        return build_rag_messages(
            question,
            hits,
            history,
            budget=settings.chat_max_context_chars,
            memory_text=memory_text,
        )

    async def _load_memories(self, question: str):
        started = datetime.now(UTC)
        if self.context.api_key_id is not None or self.context.subject_type != "USER":
            return empty_memory_result("non_user"), 0
        if not (self.access_token or "").strip():
            return empty_memory_result("missing_user_token"), 0
        try:
            result = await get_memory_client().query_memories(
                MemoryQueryRequest(
                    scene="knowledge",
                    memory_keys=["copilot.response.language", "copilot.response.style"],
                    limit=4,
                    token_budget=240,
                ),
                user_access_token=self.access_token,
                tenant_id=self.context.tenant_id,
            )
        except MemoryAuthError:
            result = empty_memory_result("memory_denied")
        latency = int((datetime.now(UTC) - started).total_seconds() * 1000)
        del question
        return result, latency

    async def save_preference(self, *, memory_key: str, content: str, request_id: str) -> dict:
        if self.context.api_key_id is not None or self.context.subject_type != "USER":
            raise AppError("API Key 不能写入个人长期记忆", code=40388, status_code=403)
        if not (self.access_token or "").strip():
            raise AppError("缺少用户身份", code=40100, status_code=401)
        from neorvion_memory import MemoryAuthError, MemoryCandidateRequest, MemoryUnavailableError, MemoryValidationError

        try:
            return (
                await get_memory_client().submit_candidate(
                    MemoryCandidateRequest(
                        memory_key=memory_key,
                        content=content,
                        request_id=request_id,
                    ),
                    user_access_token=self.access_token,
                    tenant_id=self.context.tenant_id,
                )
            ).model_dump()
        except MemoryAuthError as exc:
            raise AppError(exc.message, code=exc.code, status_code=exc.status_code) from exc
        except MemoryValidationError as exc:
            raise AppError(exc.message, code=exc.code, status_code=exc.status_code) from exc
        except MemoryUnavailableError as exc:
            raise AppError(exc.message, code=exc.code, status_code=exc.status_code) from exc

    async def _complete_assistant(
        self,
        message_id: int,
        content: str,
        hits: list[RetrievedHit],
        strategy: str,
        usage: dict | None,
        latency_ms: int,
    ) -> None:
        """流式生成结束后落库：补全 assistant 正文，并写入本次检索引用。"""
        row = await self.session.get(Message, message_id)
        # 消息不存在或不属于当前租户时直接放弃，避免串写
        if row is None or row.tenant_id != self.context.tenant_id:
            return
        if row.status != MessageStatus.STREAMING.value:
            return
        # 开始时 content 为空、status=STREAMING；这里改成完整答案并标记完成
        row.content = content
        row.status = MessageStatus.COMPLETED.value
        row.retrieval_strategy = strategy
        row.usage = usage
        row.latency_ms = latency_ms
        # usage 是 JSON 字段，原地改 dict 时需显式标记，否则 SQLAlchemy 可能不更新
        if usage is not None:
            flag_modified(row, "usage")
        # 每条命中存一条引用：chunk_id 对正文，rank 对前端展示序号 / prompt 里的 [n]
        for hit in hits:
            self.session.add(
                MessageCitation(
                    tenant_id=self.context.tenant_id,
                    message_id=row.id,
                    knowledge_base_id=hit.knowledge_base_id,
                    document_id=hit.document_id,
                    chunk_id=hit.chunk_id,
                    filename=hit.filename,
                    page_no=hit.page_no,
                    heading=hit.heading,
                    snippet=hit.content[:500],
                    rank=hit.final_rank,
                    vector_score=hit.vector_score,
                    keyword_score=hit.keyword_score,
                    rrf_score=hit.rrf_score,
                    rerank_score=hit.rerank_score,
                )
            )
        await self.session.commit()

    async def _fail_assistant(self, message_id: int, message: str) -> None:
        row = await self.session.get(Message, message_id)
        if row is None or row.tenant_id != self.context.tenant_id:
            return
        if row.status != MessageStatus.STREAMING.value:
            return
        row.status = MessageStatus.FAILED.value
        row.error_message = message
        await self.session.commit()

    async def _cancel_assistant(self, message_id: int, content: str) -> None:
        row = await self.session.get(Message, message_id)
        if row is None or row.tenant_id != self.context.tenant_id:
            return
        if row.status != MessageStatus.STREAMING.value:
            return
        row.status = MessageStatus.CANCELLED.value
        row.content = content
        await self.session.commit()
