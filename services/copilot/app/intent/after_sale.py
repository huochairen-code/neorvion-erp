"""售后分析的任务补参边界，复用 V15 IntentContext 存储，不恢复旧执行 Run。"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.registry import build_agent_registry
from app.core.config import settings
from app.core.exceptions import AppError
from app.core.tenant import TenantContext
from app.graph.workflow import AgentRuntime
from app.intent.integration import IntentClarification
from app.intent.query import describe_query
from app.intent.store import IntentContextStore
from app.models.conversation import Message, MessageStatus
from app.models.intent import IntentContext
from app.skills.inputs import SkillInputCollector
from app.skills.time_range import parse_business_range
from app.tools.registry import build_tool_registry

_KEY = "after_sale.analysis"
_PROMPT = "请补充分析时间范围，例如“最近30天”或明确的开始、结束日期。"


def _effective_task(origin: str, period: tuple[date, date]) -> str:
    """售后申请创建时间按业务时区展开；退款时间或处理时间需另行定义接口。"""
    zone = ZoneInfo(settings.skill_business_timezone)
    start = datetime.combine(period[0], time.min, zone).isoformat()
    end = datetime.combine(period[1], time.max, zone).isoformat()
    return (
        f"{origin}\n当前任务已确认的时间参数：售后申请创建时间 created_from={start}，created_to={end}（含两端）。"
        "请调用 list_after_sales；按页核对 total，不得将单页推断为全量；按币种分别统计退款金额。"
    )


def _analysis(text: str) -> bool:
    query = describe_query(text)
    return query.entity == "after_sale" and any(word in text for word in ("分析", "统计", "情况", "汇总", "趋势", "盘点"))


def _capability(context: TenantContext, runtime: AgentRuntime) -> IntentClarification | None:
    """检查工具是否已暴露；实际执行仍由 ToolExecutor 和 ERP IAM 重新鉴权。"""
    name = "list_after_sales"
    tool = build_tool_registry().get(name)
    if tool is not None and tool.permission not in context.permission_codes:
        raise AppError("当前用户没有售后列表读取权限", code=40372, status_code=403)
    if runtime.tools is None or not runtime.tools.access_token or not runtime.tools.erp_audience_authorized:
        raise AppError("当前令牌不能访问 ERP 售后列表", code=40373, status_code=403)
    allowed = runtime.tools.allowed_tools if runtime.tools else None
    blocked = (runtime.tools.blocked_tools or frozenset()) if runtime.tools else frozenset()
    agent = build_agent_registry().get("sales_agent")
    if tool is None or name not in agent.allowed_tools or (allowed is not None and name not in allowed) or name in blocked:
        return IntentClarification(
            "当前环境没有可用于售后集合分析的查询工具，请联系管理员配置售后列表读取能力。",
            {"status": "CAPABILITY_UNAVAILABLE", "pending": False, "required_tool": name},
        )
    return None


async def prepare_order_after_sale_scope(
    context: TenantContext, runtime: AgentRuntime, order_no: str, text: str, request_id: str,
) -> IntentClarification | None:
    """先精确查单号，再把真实订单主键作为本轮只读工具约束交给后台。"""
    unavailable = _capability(context, runtime)
    if unavailable:
        return unavailable
    from app.skills.chat import _lookup_order_number

    try:
        order_id = await _lookup_order_number(order_no, request_id, runtime)
    except AppError as exc:
        if exc.code != 40471:
            raise
        return IntentClarification(exc.message, {"status": "ORDER_NOT_FOUND", "pending": False})
    runtime.confirmed_inputs = {**runtime.confirmed_inputs, "order_after_sale_id": order_id}
    runtime.tools.order_after_sale_id = order_id
    # _capability 已验证该工具在既有 Agent 及治理权限范围内，只收窄，不扩大。
    runtime.tools.allowed_tools = frozenset({"list_after_sales"})
    runtime.tools.forbid_write_tools = True
    runtime.allow_multi_agent = False
    from app.agents.router import AgentRoute

    runtime.intent_route = AgentRoute("single", ("sales_agent",), "按已验证销售订单查询售后")
    runtime.effective_task = (
        f"{text}\n已通过 ERP 精确定位销售订单 {order_no}，真实主键 {order_id}。"
        f"请调用 list_after_sales(sales_order_id={order_id})，依据真实结果回答；需要完整列表时按页核查 total。"
    )
    return None


async def resume_after_sale(
    db: AsyncSession, context: TenantContext, conversation_id: int | None,
    text: str, request_id: str, runtime: AgentRuntime,
) -> IntentClarification | None:
    """仅同会话的有效追问可补参；关联消息、过期时间及权限都在恢复前重新核验。"""
    if conversation_id is None:
        return None
    store = IntentContextStore(db, context)
    row = await store.load(conversation_id)
    if row is None or row.intent_key != _KEY:
        return None
    current_task = getattr(runtime, "business_task_id", None)
    if current_task is not None and row.business_task_id not in {None, current_task}:
        return None
    supplement = SkillInputCollector.is_date_supplement(text)
    if row.status != "COLLECTING":
        if row.status == "EXPIRED" and supplement:
            return IntentClarification("之前的时间参数收集已过期，请重新描述要分析的任务。", {"status": "EXPIRED", "pending": False})
        return None
    if _analysis(text) or not supplement:
        if _analysis(text) or describe_query(text).entity is not None:
            row.status = "CANCELLED"
            await db.commit()
        elif any(char.isdigit() for char in text) or "月" in text or "周" in text:
            return IntentClarification(_PROMPT, {"status": "COLLECTING", "pending": True, "missing_slots": ["start_date", "end_date"], "status_text": "等待补充售后申请时间范围"})
        return None
    snapshot = row.last_resolution or {}
    origin = snapshot.get("origin_task")
    origin_id = snapshot.get("origin_message_id")
    if not isinstance(origin, str) or not isinstance(origin_id, int) or row.last_request_id == request_id[:64]:
        row.status = "CANCELLED"
        await db.commit()
        return None
    assistant = await db.scalar(select(Message.id).where(
        Message.id == origin_id, Message.tenant_id == context.tenant_id,
        Message.user_id == context.user_id, Message.conversation_id == conversation_id,
        Message.request_id == row.last_request_id, Message.role == "assistant",
        Message.status == MessageStatus.COMPLETED.value,
    ))
    user = await db.scalar(select(Message.id).where(
        Message.tenant_id == context.tenant_id, Message.user_id == context.user_id,
        Message.conversation_id == conversation_id, Message.request_id == row.last_request_id,
        Message.role == "user", Message.content == origin,
    ))
    if assistant is None or user is None:
        row.status = "CANCELLED"
        await db.commit()
        return None
    unavailable = _capability(context, runtime)
    if unavailable:
        return unavailable
    period = parse_business_range(text, SkillInputCollector.business_today())
    if period is None:
        return IntentClarification(_PROMPT, {"status": "COLLECTING", "pending": True, "missing_slots": ["start_date", "end_date"], "status_text": "等待补充售后申请时间范围"})
    row.status = "READY"
    row.missing_slots = []
    row.collected_slots = {"start_date": period[0].isoformat(), "end_date": period[1].isoformat()}
    row.last_request_id = request_id[:64]
    await db.commit()
    # 只给本次新 Run 构造明确且有来源的参数，保留持久化的原始用户消息。
    runtime.effective_task = _effective_task(f"{origin}\n用户本次补充：{text}", period)
    runtime.confirmed_inputs = {"start_date": period[0].isoformat(), "end_date": period[1].isoformat()}
    runtime.source_message_ids = [origin_id]
    return None


def resume_after_sale_from_task(task, text: str, runtime: AgentRuntime) -> IntentClarification | None:
    """IntentContext 仍是会话级投影。切回售后任务时，以 Task.missing_params 为权威补参。"""
    if task is None or not str(getattr(task, "task_type", "")).startswith("after_sale"):
        return None
    missing = list(getattr(task, "missing_params", None) or [])
    if not any(item.rsplit(".", 1)[-1] in {"start_date", "end_date"} for item in missing):
        return None
    if getattr(task, "status", None) not in {"WAITING_INPUT", "ACTIVE", "SUSPENDED"}:
        return None
    if not SkillInputCollector.is_date_supplement(text):
        return None
    period = parse_business_range(text, SkillInputCollector.business_today())
    if period is None:
        return IntentClarification(
            _PROMPT,
            {
                "status": "COLLECTING",
                "pending": True,
                "missing_slots": ["start_date", "end_date"],
                "status_text": "等待补充售后申请时间范围",
            },
        )
    origin = str(getattr(task, "goal", "") or text)
    runtime.effective_task = _effective_task(f"{origin}\n用户本次补充：{text}", period)
    runtime.confirmed_inputs = {
        "start_date": period[0].isoformat(),
        "end_date": period[1].isoformat(),
    }
    origin_id = getattr(task, "origin_message_id", None)
    runtime.source_message_ids = [origin_id] if origin_id else []
    return None


async def request_after_sale_time(
    db: AsyncSession, context: TenantContext, conversation_id: int | None,
    message_id: int | None, text: str, request_id: str, runtime: AgentRuntime,
) -> IntentClarification | None:
    """能力就绪后才追问时间；每次完整新任务重置参数来源，不继承旧 Pending。"""
    if not _analysis(text):
        return None
    unavailable = _capability(context, runtime)
    if unavailable:
        return unavailable
    period = parse_business_range(text, SkillInputCollector.business_today())
    if period is not None:
        runtime.effective_task = _effective_task(text, period)
        runtime.confirmed_inputs = {"start_date": period[0].isoformat(), "end_date": period[1].isoformat()}
        return None
    if conversation_id is None or message_id is None:
        return IntentClarification(_PROMPT, {"status": "COLLECTING", "pending": True, "missing_slots": ["start_date", "end_date"], "status_text": "等待补充售后申请时间范围"})
    store = IntentContextStore(db, context)
    row = await store.load(conversation_id)
    if row is None:
        row = IntentContext(tenant_id=context.tenant_id, user_id=context.user_id, conversation_id=conversation_id)
        db.add(row)
    row.status = "COLLECTING"
    row.intent_key = _KEY
    row.business_task_id = getattr(runtime, "business_task_id", None)
    row.collected_slots = {}
    row.missing_slots = ["start_date", "end_date"]
    row.entities = []  # 仅清理旧任务的实体快照；会话消息与审计记录继续保留
    row.last_resolution = {"origin_task": text, "origin_message_id": message_id, "source": "current_message"}
    row.last_request_id = request_id[:64]
    row.expires_at = datetime.now(UTC) + timedelta(seconds=settings.intent_pending_ttl_seconds)
    await db.commit()
    return IntentClarification(_PROMPT, {"status": "COLLECTING", "pending": True, "missing_slots": row.missing_slots, "status_text": "等待补充售后申请时间范围"})
