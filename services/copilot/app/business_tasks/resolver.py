"""判断本轮在处理哪一件业务事。不授权、不代替 Skill/工具能力判断。"""

from __future__ import annotations

import json
import logging
from dataclasses import replace
from datetime import UTC, datetime

from app.business_tasks.control import task_control
from app.business_tasks.entities import (
    domain_of,
    extract_entities,
    has_anaphora,
    infer_task_type,
    is_business_cancel_talk,
    is_explicit_cancel,
    looks_close,
    looks_complete_query,
    looks_switch,
    same_domain,
)
from app.business_tasks.schemas import (
    EntityRef,
    TaskCandidate,
    TaskResolution,
    TaskResolveRequest,
)
from app.intent.query import describe_query, is_order_after_sale_followup, is_sku_sales_query
from app.skills.inputs import SkillInputCollector

logger = logging.getLogger(__name__)

_OPEN = {"ACTIVE", "WAITING_INPUT", "SUSPENDED"}
_REOPENABLE = {"COMPLETED", "CANCELLED", "EXPIRED", "SUSPENDED"}


def _expired(candidate: TaskCandidate) -> bool:
    expires = candidate.expires_at
    if expires is None or candidate.status != "WAITING_INPUT":
        return False
    if getattr(expires, "tzinfo", None) is None:
        return False
    return expires <= datetime.now(UTC)


def _alive_waiting(candidates: tuple[TaskCandidate, ...]) -> list[TaskCandidate]:
    return [
        item
        for item in candidates
        if item.status == "WAITING_INPUT" and not _expired(item)
    ]


def _by_id(candidates: tuple[TaskCandidate, ...], task_id: int | None) -> TaskCandidate | None:
    if task_id is None:
        return None
    return next((item for item in candidates if item.id == task_id), None)


def _inherit(candidate: TaskCandidate, source_ids: list[int]) -> tuple[EntityRef, ...]:
    return tuple(
        EntityRef(
            kind=item.kind,
            value=item.value,
            source="confirmed_task",
            source_message_id=item.source_message_id,
            trusted=True,
        )
        for item in candidate.entity_refs
        if item.trusted
    )


def _continue(candidate: TaskCandidate, reason: str, *, reopen: bool = False, missing: tuple[str, ...] = ()) -> TaskResolution:
    sources = [candidate.origin_message_id] if candidate.origin_message_id else []
    return TaskResolution(
        relation="CONTINUE_TASK",
        business_task_id=candidate.id,
        reason=reason,
        source_message_ids=tuple(item for item in sources if item),
        inherit_entities=_inherit(candidate, sources),
        inherit_constraints={"time": candidate.confirmed_params} if candidate.confirmed_params else {},
        missing=missing or tuple(candidate.missing_params),
        task_type=candidate.task_type,
        goal=candidate.goal,
        reopen=reopen,
    )


class TaskResolver:
    """先确定性规则，必要时才用结构化 LLM。归属不明必须澄清。"""

    def resolve(self, request: TaskResolveRequest) -> TaskResolution:
        retry = self._retry(request)
        if retry is not None:
            return retry
        controlled = self._control(request)
        if controlled is not None:
            return controlled
        explicit = self._explicit(request)
        if explicit is not None:
            return explicit
        if request.task_action == "cancel" or (
            is_explicit_cancel(request.text) and not is_business_cancel_talk(request.text)
        ):
            return self._cancel(request)
        if looks_close(request.text):
            focus = _by_id(request.candidates, request.focus_task_id)
            if focus is not None:
                return TaskResolution(
                    relation="CANCEL_TASK",
                    business_task_id=focus.id,
                    reason="user_close",
                    task_type=focus.task_type,
                    goal=focus.goal,
                    clarification="已关闭当前任务。已发生的 ERP 操作不会被撤销。",
                )
        if request.task_action == "new":
            return self._new(request, "explicit_new")
        decided = self._from_text(request)
        return decided

    def _control(self, request: TaskResolveRequest) -> TaskResolution | None:
        """先处理对话控制，再进入任务匹配；只结束明确选定的等待任务。"""
        explicit_id = request.requested_task_id or request.reply_to_task_id
        selected = _by_id(request.candidates, explicit_id or request.focus_task_id)
        if explicit_id is not None and selected is None:
            return None  # 交原有显式任务归属校验
        waiting = _alive_waiting(request.candidates)
        target = selected if selected is not None and selected.status in _OPEN else None
        if selected is None and len(waiting) == 1:
            target = waiting[0]
        fields = target.missing_params if target and target.status == "WAITING_INPUT" else ()
        control = task_control(request.text, fields)
        if control is None or request.task_action in {"new", "cancel"}:
            return None
        if control.kind == "FEEDBACK":
            if not fields:
                return None
            return TaskResolution(relation="AMBIGUOUS", business_task_id=None, reason="control_feedback",
                clarification="抱歉，可能理解错了。请说明你想查询什么，或发送“重新开始”结束当前补参。")
        if selected is None and len(waiting) > 1:
            # 不猜测要取消哪个任务。
            return TaskResolution(relation="AMBIGUOUS", business_task_id=None, reason="control_multiple_waiting",
                candidates=tuple(waiting), clarification="当前有多个等待补参的任务，请先选择要结束的任务。")
        if control.kind in {"CANCEL", "RESTART", "CORRECT"}:
            if control.kind == "CORRECT" and not fields:
                return None
            if control.kind == "CORRECT" and is_sku_sales_query(control.goal):
                result = self._new(replace(request, text=control.goal), "control_replace", entities=extract_entities(control.goal, source_message_id=request.user_message_id))
                return replace(result, replaced_task_id=target.id if target else None)
            # 普通取消仍由已有 _cancel 处理；显式控制不误当 ERP 业务取消。
            if control.kind == "CANCEL" and target is None:
                return None
            return TaskResolution(relation="CANCEL_TASK", business_task_id=target.id if target else None,
                reason="control_cancel" if control.kind == "CANCEL" else "control_restart",
                task_type=target.task_type if target else "generic", goal=target.goal if target else "",
                clarification="已取消该任务。已发生的 ERP 操作不会被撤销。" if control.kind == "CANCEL" else "已停止之前的参数收集，请重新说明你想查询或分析什么。")
        if control.kind == "REPLACE":
            result = self._new(replace(request, text=control.goal), "control_replace",
                entities=extract_entities(control.goal, source_message_id=request.user_message_id))
            return replace(result, replaced_task_id=target.id if target and target.status == "WAITING_INPUT" else None)
        return None

    def _retry(self, request: TaskResolveRequest) -> TaskResolution | None:
        if request.retry_of_message_id is None:
            return None
        if request.retry_source_task_id is None:
            return TaskResolution(
                relation="NEW_TASK",
                business_task_id=None,
                reason="retry_legacy_unassigned",
                task_type=infer_task_type(request.text),
                goal=request.text,
            )
        source = _by_id(request.candidates, request.retry_source_task_id)
        if source is None:
            return TaskResolution(
                relation="AMBIGUOUS",
                business_task_id=None,
                reason="retry_task_not_owned",
                clarification="无法重试：原任务不属于当前会话。",
            )
        reopen = source.status in _REOPENABLE
        return _continue(source, "retry_original_task", reopen=reopen)

    def _explicit(self, request: TaskResolveRequest) -> TaskResolution | None:
        target_id = request.requested_task_id or request.reply_to_task_id
        if target_id is None:
            return None
        target = _by_id(request.candidates, target_id)
        if target is None:
            return TaskResolution(
                relation="AMBIGUOUS",
                business_task_id=None,
                reason="explicit_task_not_owned",
                clarification="指定的任务不存在，或不属于当前会话。",
            )
        if request.task_action == "cancel" or is_explicit_cancel(request.text):
            return TaskResolution(
                relation="CANCEL_TASK",
                business_task_id=target.id,
                reason="explicit_cancel",
                task_type=target.task_type,
                goal=target.goal,
                clarification="已取消该任务。已发生的 ERP 操作不会被撤销。",
            )
        if request.focus_task_id and target.id != request.focus_task_id:
            return TaskResolution(
                relation="SWITCH_TASK",
                business_task_id=target.id,
                reason="explicit_switch",
                source_message_ids=(target.origin_message_id,) if target.origin_message_id else (),
                inherit_entities=_inherit(target, []),
                task_type=target.task_type,
                goal=target.goal,
                reopen=target.status in _REOPENABLE,
            )
        if target.status in {"COMPLETED", "CANCELLED", "EXPIRED"}:
            return _continue(target, "explicit_reopen", reopen=True)
        if self._is_supplement(request, target):
            return self._supplement(request, target, "explicit_supplement")
        return _continue(target, "explicit_continue")

    def _cancel(self, request: TaskResolveRequest) -> TaskResolution:
        focus = _by_id(request.candidates, request.focus_task_id)
        waiting = _alive_waiting(request.candidates)
        target = focus if focus is not None else (waiting[0] if len(waiting) == 1 else None)
        if target is None and len(waiting) > 1:
            return TaskResolution(
                relation="AMBIGUOUS", business_task_id=None, reason="control_multiple_waiting",
                candidates=tuple(waiting), clarification="当前有多个等待补参的任务，请先选择要结束的任务。",
            )
        if target is None:
            return TaskResolution(
                relation="CANCEL_TASK",
                business_task_id=None,
                reason="cancel_without_task",
                clarification="没有可取消的等待任务。",
            )
        return TaskResolution(
            relation="CANCEL_TASK",
            business_task_id=target.id,
            reason="explicit_cancel_text",
            task_type=target.task_type,
            goal=target.goal,
            clarification="已取消该任务。已发生的 ERP 操作不会被撤销。",
        )

    def _from_text(self, request: TaskResolveRequest) -> TaskResolution:
        current_type = infer_task_type(request.text)
        current_entities = extract_entities(request.text, source_message_id=request.user_message_id)
        query = describe_query(request.text)
        waiting = _alive_waiting(request.candidates)
        focus = _by_id(request.candidates, request.focus_task_id)
        expired_waiting = [
            item
            for item in request.candidates
            if item.status in {"WAITING_INPUT", "EXPIRED"} and _expired(item)
        ]

        if request.text.strip().startswith(("重新开始", "重新查询")) and is_sku_sales_query(request.text):
            return self._new(request, "explicit_restart_sku_sales", current_type, current_entities)
        if is_sku_sales_query(request.text) and focus is not None and focus.task_type != current_type:
            return self._new(request, "sku_sales_not_order", current_type, current_entities)
        if is_order_after_sale_followup(request.text) and not current_entities and focus is not None:
            orders = tuple(item for item in _inherit(focus, []) if item.kind == "sales_order")
            if focus.task_type.startswith("sales_order.") and focus.status in {"ACTIVE", "COMPLETED"} and orders:
                if len({item.value for item in orders}) != 1:
                    return TaskResolution(relation="AMBIGUOUS", business_task_id=None, reason="multiple_order_refs",
                        clarification="刚才涉及多张订单，请指定要查询售后的订单号。")
                return self._new(request, "focused_order_after_sale", "after_sale.query", orders)

        if looks_switch(request.text):
            matched = self._match_switch(request, current_type)
            if matched is not None:
                return matched

        if self._isolated_supplement_after_expiry(request, expired_waiting, waiting):
            return TaskResolution(
                relation="AMBIGUOUS",
                business_task_id=None,
                reason="expired_pending_orphan_param",
                clarification="之前的参数收集已过期。请重新说明现在要处理的任务。",
            )

        supplement_target = None
        if waiting:
            if focus is not None and focus.status == "WAITING_INPUT" and not _expired(focus):
                supplement_target = focus
            elif len(waiting) == 1:
                supplement_target = waiting[0]

        if supplement_target is not None and "order_id" in supplement_target.missing_params and current_entities and all(item.kind == "sku" for item in current_entities):
            result = self._new(request, "sku_not_order_id", current_type, current_entities)
            return replace(result, replaced_task_id=supplement_target.id)
        if supplement_target is not None and any(field.rsplit(".", 1)[-1] in {"sku", "sku_code"} for field in supplement_target.missing_params) and current_entities and all(item.kind == "sales_order" for item in current_entities) and not looks_complete_query(request.text):
            result = self._new(request, "order_not_sku", current_type, current_entities)
            return replace(result, replaced_task_id=supplement_target.id)

        if supplement_target is not None and self._is_supplement(request, supplement_target):
            if looks_complete_query(request.text) and not same_domain(current_type, supplement_target.task_type):
                return self._new(request, "complete_new_vs_waiting", current_type, current_entities)
            if looks_complete_query(request.text) and current_type != supplement_target.task_type and query.entity:
                return self._new(request, "complete_new_vs_waiting", current_type, current_entities)
            return self._supplement(request, supplement_target, "waiting_supplement")

        if waiting and looks_complete_query(request.text) and (
            query.entity is not None or current_type != "generic"
        ):
            if supplement_target is None or not same_domain(current_type, supplement_target.task_type):
                return self._new(request, "complete_new_vs_waiting", current_type, current_entities)

        if has_anaphora(request.text) or request.task_action == "continue":
            anaphora = self._anaphora(request, current_type, current_entities)
            if anaphora is not None:
                return anaphora

        if focus is not None and focus.status in _OPEN:
            if self._is_param_update(request, focus):
                return TaskResolution(
                    relation="UPDATE_TASK",
                    business_task_id=focus.id,
                    reason="param_update",
                    inherit_entities=_inherit(focus, []),
                    task_type=focus.task_type,
                    goal=focus.goal,
                )
            if current_entities and same_domain(current_type, focus.task_type):
                return _continue(focus, "same_domain_focus")
            if not looks_complete_query(request.text) and current_type in {"generic", focus.task_type}:
                return _continue(focus, "short_followup_focus")

        if looks_complete_query(request.text) or current_type != "generic" or current_entities:
            return self._new(request, "new_goal", current_type, current_entities)

        if focus is not None and focus.status in _OPEN:
            return _continue(focus, "default_focus")
        return self._new(request, "default_new", current_type, current_entities)

    def _isolated_supplement_after_expiry(
        self,
        request: TaskResolveRequest,
        expired_waiting: list[TaskCandidate],
        alive: list[TaskCandidate],
    ) -> bool:
        if alive or not expired_waiting:
            return False
        if looks_complete_query(request.text):
            return False
        text = request.text.strip()
        return SkillInputCollector.is_date_supplement(text) or text.isdigit()

    def _is_supplement(self, request: TaskResolveRequest, target: TaskCandidate) -> bool:
        if _expired(target) or target.status not in {"WAITING_INPUT", "ACTIVE"}:
            return False
        missing = list(target.missing_params) or list(request.waiting_missing)
        text = request.text.strip()
        if any(field.rsplit(".", 1)[-1] in {"start_date", "end_date"} for field in missing):
            if SkillInputCollector.is_date_supplement(text):
                return True
        entities = extract_entities(text, source_message_id=request.user_message_id)
        if any(field.rsplit(".", 1)[-1] in {"sku", "sku_code"} for field in missing):
            if len(entities) == 1 and entities[0].kind == "sku" and text.upper() == entities[0].value:
                return True
        if "order_id" in missing and (text.isdigit() or (len(entities) == 1 and entities[0].kind == "sales_order")):
            return describe_query(text).shape != "RANK"
        if looks_complete_query(text) and infer_task_type(text) != target.task_type:
            return False
        return False

    def _is_param_update(self, request: TaskResolveRequest, target: TaskCandidate) -> bool:
        text = request.text.strip()
        if not text.startswith(("改成", "改为", "换成")):
            return False
        if looks_complete_query(text) and describe_query(text).entity:
            return False
        return bool(target.confirmed_params or target.missing_params)

    def _supplement(self, request: TaskResolveRequest, target: TaskCandidate, reason: str) -> TaskResolution:
        sources = [request.user_message_id, target.origin_message_id]
        return TaskResolution(
            relation="SUPPLEMENT_INPUT",
            business_task_id=target.id,
            reason=reason,
            source_message_ids=tuple(item for item in sources if item),
            inherit_entities=tuple(dict.fromkeys((*_inherit(target, []), *extract_entities(request.text, source_message_id=request.user_message_id)))),
            missing=tuple(target.missing_params),
            task_type=target.task_type,
            goal=target.goal,
        )

    def _anaphora(
        self,
        request: TaskResolveRequest,
        current_type: str,
        current_entities: tuple[EntityRef, ...],
    ) -> TaskResolution | None:
        open_tasks = [item for item in request.candidates if item.status in _OPEN]
        if looks_switch(request.text) or request.text.strip() in {"继续刚才那个", "刚才那个", "继续刚才的"}:
            if len(open_tasks) > 1:
                return TaskResolution(
                    relation="AMBIGUOUS",
                    business_task_id=None,
                    reason="multiple_open_tasks",
                    candidates=tuple(open_tasks[:8]),
                    clarification="当前有多个进行中的任务，请选择要继续的那一个。",
                )
        focus = _by_id(request.candidates, request.focus_task_id)
        if focus is not None and focus.status in _OPEN:
            inherit = _inherit(focus, [])
            if current_type == "inventory.query" or current_entities:
                return TaskResolution(
                    relation="CONTINUE_TASK",
                    business_task_id=focus.id,
                    reason="anaphora_inherit_entities",
                    source_message_ids=(focus.origin_message_id,) if focus.origin_message_id else (),
                    inherit_entities=inherit,
                    task_type=focus.task_type if current_type == "generic" else current_type,
                    goal=focus.goal,
                )
            return _continue(focus, "anaphora_focus")
        same = [item for item in open_tasks if same_domain(item.task_type, current_type) or current_type == "generic"]
        if len(same) == 1:
            return _continue(same[0], "anaphora_unique_domain")
        if len(open_tasks) == 1:
            return _continue(open_tasks[0], "anaphora_single_open")
        if len(open_tasks) > 1:
            return TaskResolution(
                relation="AMBIGUOUS",
                business_task_id=None,
                reason="anaphora_ambiguous",
                candidates=tuple(open_tasks[:8]),
                clarification="请选择要继续的任务，或说明要开始新的查询。",
            )
        reopenable = [item for item in request.candidates if item.status in _REOPENABLE]
        if len(reopenable) == 1:
            return _continue(reopenable[0], "anaphora_reopen", reopen=True)
        return None

    def _match_switch(self, request: TaskResolveRequest, current_type: str) -> TaskResolution | None:
        matches = [
            item
            for item in request.candidates
            if item.status in _OPEN | _REOPENABLE
            and (same_domain(item.task_type, current_type) or current_type == "generic" or domain_of(item.task_type) in request.text)
        ]
        if "售后" in request.text:
            matches = [item for item in request.candidates if domain_of(item.task_type) == "after_sale"]
        if len(matches) == 1:
            target = matches[0]
            if request.focus_task_id and target.id != request.focus_task_id:
                return TaskResolution(
                    relation="SWITCH_TASK",
                    business_task_id=target.id,
                    reason="switch_unique_match",
                    inherit_entities=_inherit(target, []),
                    task_type=target.task_type,
                    goal=target.goal,
                    reopen=target.status in _REOPENABLE,
                )
            return _continue(target, "switch_continue", reopen=target.status in _REOPENABLE)
        if len(matches) > 1:
            return TaskResolution(
                relation="AMBIGUOUS",
                business_task_id=None,
                reason="switch_ambiguous",
                candidates=tuple(matches[:8]),
                clarification="有多个可继续的任务，请选择其中一个。",
            )
        return None

    def _new(
        self,
        request: TaskResolveRequest,
        reason: str,
        task_type: str | None = None,
        entities: tuple[EntityRef, ...] = (),
    ) -> TaskResolution:
        inferred = task_type or infer_task_type(request.text)
        return TaskResolution(
            relation="NEW_TASK",
            business_task_id=None,
            reason=reason,
            source_message_ids=tuple(dict.fromkeys(item for item in (request.user_message_id, *(entity.source_message_id for entity in entities)) if item)),
            inherit_entities=entities,
            task_type=inferred,
            goal=request.text.strip()[:4000],
        )

    async def maybe_llm_fallback(self, request: TaskResolveRequest, current: TaskResolution, adapter) -> TaskResolution:
        """仅在规则仍为 AMBIGUOUS 且调用方提供适配器时尝试结构化兜底。失败则保持澄清。"""
        if current.relation != "AMBIGUOUS" or current.reason == "multiple_order_refs" or current.reason.startswith("control_") or adapter is None:
            return current
        try:
            payload = {
                "text": request.text,
                "candidates": [
                    {"id": item.id, "goal": item.goal[:120], "type": item.task_type, "status": item.status}
                    for item in request.candidates[:8]
                ],
                "recent_user_texts": list(request.recent_user_texts[-4:]),
            }
            prompt = (
                "判断用户这句话与候选业务任务的关系。"
                "只返回 JSON：relation, business_task_id, reason。"
                "relation 只能是 CONTINUE_TASK、SWITCH_TASK、NEW_TASK、SUPPLEMENT_INPUT、AMBIGUOUS。"
                "不能确定时必须 AMBIGUOUS。不要合并不同任务。\n"
                f"{json.dumps(payload, ensure_ascii=False)}"
            )
            from app.ai.types import ModelMessage

            messages: list[ModelMessage] = [
                {"role": "system", "content": "你只输出 JSON 对象。"},
                {"role": "user", "content": prompt},
            ]
            answer, _usage = await adapter.complete(messages)
            data = json.loads(answer.strip().strip("`"))
            if isinstance(data, dict) and data.get("relation") in {
                "CONTINUE_TASK",
                "SWITCH_TASK",
                "NEW_TASK",
                "SUPPLEMENT_INPUT",
                "AMBIGUOUS",
            }:
                task_id = data.get("business_task_id")
                if data["relation"] == "NEW_TASK":
                    return self._new(request, f"llm:{data.get('reason') or 'fallback'}")
                if task_id is not None:
                    target = _by_id(request.candidates, int(task_id))
                    if target is None:
                        return current
                    if data["relation"] == "SUPPLEMENT_INPUT":
                        return self._supplement(request, target, "llm_supplement")
                    if data["relation"] == "SWITCH_TASK":
                        return TaskResolution(
                            relation="SWITCH_TASK",
                            business_task_id=target.id,
                            reason=f"llm:{data.get('reason') or 'switch'}",
                            inherit_entities=_inherit(target, []),
                            task_type=target.task_type,
                            goal=target.goal,
                        )
                    return _continue(target, f"llm:{data.get('reason') or 'continue'}")
        except Exception:
            logger.info("task_resolver_llm_fallback_failed request_id=%s", request.request_id)
        return current
