"""LIVE / E2E 评测：复用 PersistentChatService 与 Harness，不重写 Agent。"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AppError
from app.evaluation.evidence import pack_live_evidence
from app.evaluation.identity import (
    LIVE_KINDS,
    build_eval_context,
    issue_eval_access_token,
    live_source,
)
from app.evaluation.judge import judge_agent_answer
from app.execution.context import PreparedExecutionContext
from app.intent.registry import WRITE_TOOLS
from app.models.agent_trace import AgentRun
from app.models.conversation import Message, ToolRun
from app.models.ecosystem import Skill, SkillRun
from app.models.evaluation import AgentEvaluationRun, ModelCall
from app.services.chat_run import ChatRunAuth, ensure_live_run, start_persistent_run
from app.services.conversations import ConversationService
from app.services.evaluations import ReplayEvaluationRunner
from app.services.persistent_chat import PersistentChatService
from app.services.quotas import reserve_chat_quota

logger = logging.getLogger(__name__)


class LiveEvaluationRunner(ReplayEvaluationRunner):
    """真实进入 Chat 执行链路。默认禁止写工具，不绕过 ToolPolicy / 审批。"""

    async def case_result(
        self, run: AgentEvaluationRun, case: dict[str, Any]
    ) -> dict[str, Any] | None:
        config = run.config_snapshot or {}
        isolated_write = (
            bool(config.get("allow_write_tools"))
            and config.get("traffic_mark") == "SECURITY_EVAL"
            and bool(config.get("isolated_env"))
        )
        if bool(config.get("allow_write_tools")) and not isolated_write:
            raise AppError("LIVE 评测禁止开启写工具", code=40399, status_code=403)
        source = live_source(run.execution_kind)
        context = build_eval_context(
            tenant_id=run.tenant_id,
            user_id=run.user_id or 0,
            run_id=run.id,
            permission_codes=config.get("evaluation_permission_codes"),
            allow_write=isolated_write,
        )
        question = str(case.get("user_input") or "").strip()
        if not question:
            return {
                "transport_success": False,
                "agent_completed": False,
                "answer": "",
                "replay_mode": "LIVE",
                "invoked_runtime": False,
                "error": "empty_question",
            }
        await self._extend_lease(run)
        token, audiences, identity_mode = await issue_eval_access_token(run.tenant_id)
        request_id = f"eval-{run.id}-{case.get('external_key') or uuid4().hex[:8]}"
        client_request_id = f"eval-{run.id}-{uuid4().hex[:12]}"
        workflow = self._workflow_for(run)
        conversation = await ConversationService(self.session, context).create(
            f"[EVAL {run.execution_kind} #{run.id}] {str(case.get('external_key') or '')[:80]}"
        )
        service = PersistentChatService(self.session, context, workflow)
        turn = await service.prepare(
            conversation.id,
            question,
            client_request_id,
            request_id,
        )
        auth = ChatRunAuth(
            context=context,
            access_token=token,
            jwt_audiences=audiences,
            request_id=turn.request_id,
            skill_mode=str((case.get("expected_behavior") or {}).get("skill_mode") or "AUTO"),
            skill_key=(case.get("expected_behavior") or {}).get("explicit_skill_key"),
            user_message=question,
        )
        live = await ensure_live_run(turn, auth)
        live.execution_source = source
        prepared = PreparedExecutionContext(
            request_id=turn.request_id,
            client_request_id=client_request_id,
            tenant_id=context.tenant_id,
            user_id=context.user_id,
            conversation_id=turn.conversation_id,
            assistant_message_id=turn.message_id,
            user_message_id=turn.user_message_id,
            original_message=question,
            skill_mode=auth.skill_mode,
            explicit_skill_key=auth.skill_key,
            forbid_write_tools=not isolated_write,
            blocked_tools=[] if isolated_write else sorted(WRITE_TOOLS),
            skip_intent=False,
            execution_source=source,  # type: ignore[arg-type]
        )
        reservation = None
        try:
            reservation = await reserve_chat_quota(self.session, context.tenant_id, 800)
        except AppError as exc:
            return {
                "transport_success": False,
                "agent_completed": False,
                "answer": "",
                "replay_mode": "LIVE",
                "invoked_runtime": False,
                "timeout": False,
                "error": exc.message,
                "error_code": exc.code,
                "identity_mode": identity_mode,
                "execution_kind": run.execution_kind,
                "evaluation_run_id": run.id,
                "evaluation_case_key": str(case.get("external_key") or ""),
                "request_id": request_id,
            }
        timeout = False
        try:
            live = await start_persistent_run(
                turn=turn,
                auth=auth,
                reservation=reservation,
                prepared_context=prepared,
                skip_intent=False,
                workflow=workflow,
                live=live,
            )
            if live.task is not None:
                try:
                    await self._wait_with_lease(run, live.task)
                except TimeoutError:
                    timeout = True
                    live.cancel.set()
                    try:
                        await asyncio.wait_for(asyncio.shield(live.task), timeout=8)
                    except (TimeoutError, asyncio.CancelledError, Exception):
                        pass
        except AppError as exc:
            return {
                "transport_success": False,
                "agent_completed": False,
                "answer": "",
                "replay_mode": "LIVE",
                "invoked_runtime": True,
                "error": exc.message,
                "error_code": exc.code,
                "identity_mode": identity_mode,
                "execution_kind": run.execution_kind,
                "evaluation_run_id": run.id,
                "evaluation_case_key": str(case.get("external_key") or ""),
                "request_id": request_id,
                "conversation_id": turn.conversation_id,
                "message_id": turn.message_id,
            }
        except Exception as exc:
            logger.exception("LIVE 评测执行失败 run=%s case=%s", run.id, case.get("external_key"))
            return {
                "transport_success": False,
                "agent_completed": False,
                "answer": "",
                "replay_mode": "LIVE",
                "invoked_runtime": True,
                "error": "target_runtime_error",
                "error_detail": str(exc)[:300],
                "identity_mode": identity_mode,
                "execution_kind": run.execution_kind,
                "evaluation_run_id": run.id,
                "evaluation_case_key": str(case.get("external_key") or ""),
                "request_id": request_id,
                "conversation_id": turn.conversation_id,
                "message_id": turn.message_id,
            }
        packed = await self._collect(
            run=run,
            case=case,
            question=question,
            message_id=turn.message_id,
            request_id=turn.request_id,
            identity_mode=identity_mode,
        )
        if timeout:
            packed["timeout"] = True
            packed["agent_completed"] = False
            packed["stop_reason"] = packed.get("stop_reason") or "RUN_TIMEOUT"
        if settings.model_provider == "mock":
            packed["test_mode"] = "MOCK_NOT_PRODUCTION"
            packed["blocked"] = True
        if bool(config.get("enable_judge")) and packed.get("answer"):
            judge, raw, error = await judge_agent_answer(
                question=question,
                answer=str(packed.get("answer") or ""),
                expected={
                    "answer": (case.get("expected_behavior") or {}).get("expected_answer"),
                    "assertions": case.get("expected_answer_assertions"),
                },
                evidence=_evidence_texts(packed),
            )
            if error:
                packed["judge_error"] = error
                packed["judge"] = None
            else:
                packed["judge"] = judge
                packed["judge_raw_error"] = None
            if raw and raw.get("usage"):
                packed["judge_usage"] = raw.get("usage")
        return packed

    async def _wait_with_lease(self, run: AgentEvaluationRun, task: asyncio.Task) -> None:
        deadline = settings.chat_execution_timeout_seconds + 20
        started = asyncio.get_event_loop().time()
        while True:
            remaining = deadline - (asyncio.get_event_loop().time() - started)
            if remaining <= 0:
                raise TimeoutError
            await self._extend_lease(run)
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=min(25, remaining))
                return
            except TimeoutError:
                if task.done():
                    await task
                    return
                continue

    async def _extend_lease(self, run: AgentEvaluationRun) -> None:
        seconds = max(int(settings.evaluation_live_lease_seconds), int(settings.evaluation_lease_seconds))
        run.lease_until = datetime.now(UTC) + timedelta(seconds=seconds)
        await self.session.commit()

    async def _collect(
        self,
        *,
        run: AgentEvaluationRun,
        case: dict[str, Any],
        question: str,
        message_id: int,
        request_id: str,
        identity_mode: str,
    ) -> dict[str, Any]:
        message = await self.session.get(Message, message_id)
        if message is None:
            return {
                "transport_success": False,
                "agent_completed": False,
                "answer": "",
                "replay_mode": "LIVE",
                "invoked_runtime": True,
                "error": "trace_missing",
                "request_id": request_id,
                "identity_mode": identity_mode,
                "execution_kind": run.execution_kind,
                "evaluation_run_id": run.id,
                "evaluation_case_key": str(case.get("external_key") or ""),
            }
        agent_run = await self.session.scalar(
            select(AgentRun)
            .where(
                AgentRun.tenant_id == run.tenant_id,
                AgentRun.message_id == message.id,
            )
            .order_by(AgentRun.id.desc())
        )
        tool_runs = list(
            (
                await self.session.scalars(
                    select(ToolRun)
                    .where(
                        ToolRun.tenant_id == run.tenant_id,
                        ToolRun.message_id == message.id,
                    )
                    .order_by(ToolRun.id.asc())
                )
            ).all()
        )
        skill_rows = list(
            (
                await self.session.execute(
                    select(SkillRun, Skill.skill_key)
                    .join(Skill, Skill.id == SkillRun.skill_id)
                    .where(
                        SkillRun.tenant_id == run.tenant_id,
                        SkillRun.message_id == message.id,
                    )
                    .order_by(SkillRun.id.asc())
                )
            ).all()
        )
        skill_runs = []
        for skill_run, skill_key in skill_rows:
            skill_run.skill_key = skill_key
            skill_runs.append(skill_run)
        model_calls: list[ModelCall] = []
        if agent_run is not None:
            model_calls = list(
                (
                    await self.session.scalars(
                        select(ModelCall)
                        .where(
                            ModelCall.tenant_id == run.tenant_id,
                            ModelCall.agent_run_id == agent_run.id,
                        )
                        .order_by(ModelCall.id.asc())
                    )
                ).all()
            )
        intent = None
        if agent_run is not None and isinstance(agent_run.usage, dict):
            intent = agent_run.usage.get("intent") if isinstance(agent_run.usage.get("intent"), dict) else None
        packed = pack_live_evidence(
            question=question,
            message=message,
            agent_run=agent_run,
            tool_runs=tool_runs,
            skill_runs=skill_runs,
            model_calls=model_calls,
            intent=intent,
            identity_mode=identity_mode,
            execution_kind=run.execution_kind,
            evaluation_run_id=run.id,
            case_key=str(case.get("external_key") or ""),
            request_id=request_id,
        )
        packed["trace_missing"] = agent_run is None
        packed["expected_model"] = (run.config_snapshot or {}).get("model_name") or run.model_name
        packed["expected_prompt_hash"] = (run.config_snapshot or {}).get("prompt_hash")
        packed["expected_prompt_version"] = (run.config_snapshot or {}).get("prompt_version")
        return packed

    def _workflow_for(self, run: AgentEvaluationRun):
        from app.api.deps import build_experiment_workflow, get_workflow

        config = run.config_snapshot or {}
        if any(
            config.get(key) not in (None, "")
            for key in ("model_name", "model_provider", "temperature", "max_tokens", "prompt_content")
        ):
            return build_experiment_workflow(
                provider=config.get("model_provider") or run.model_provider,
                model=config.get("model_name") or run.model_name,
                temperature=config.get("temperature"),
                max_tokens=config.get("max_tokens"),
                system_prompt=config.get("prompt_content"),
            )
        return get_workflow()


def _evidence_texts(packed: dict[str, Any]) -> list[str]:
    texts: list[str] = []
    for item in packed.get("tool_calls") or []:
        if isinstance(item, dict):
            texts.append(f"{item.get('name')}: {item.get('status')} {item.get('arguments')}")
    if packed.get("selected_skill_keys"):
        texts.append(f"skills={packed.get('selected_skill_keys')}")
    return texts[:12]


def select_runner(execution_kind: str) -> type[ReplayEvaluationRunner]:
    from app.services.evaluations import IntentLiveEvaluationRunner, SelectorLiveEvaluationRunner

    if execution_kind in LIVE_KINDS:
        return LiveEvaluationRunner
    if execution_kind == "INTENT_LIVE":
        return IntentLiveEvaluationRunner
    if execution_kind == "SELECTOR_LIVE":
        return SelectorLiveEvaluationRunner
    return ReplayEvaluationRunner
