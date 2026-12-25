"""从当前句抽取定位实体。不把助手文本或旧库存金额升级成确认事实。"""

from __future__ import annotations

import re

from app.business_tasks.schemas import EntityRef
from app.intent.query import describe_query, is_sku_sales_query

_ORDER = re.compile(r"\bSO\d+\b", re.I)
_SKU = re.compile(r"\bSKU[-_]?[A-Z0-9]+\b", re.I)
_ANAPHORA = re.compile(r"(它的|这个|那个|刚才那|刚才的|上面那|上次那|同一笔|同一单)")
_SHORT_CONTINUE = re.compile(r"^(继续|接着|再看看|再查一下|好的|嗯)[！!。.?？\s]*$")
_INVENTORY = re.compile(r"库存|现存量|可用量|在库")
_AFTER_SALE = re.compile(r"售后|退款|退货")
_COMPLETE_QUERY = re.compile(
    r"查询|查一下|查看|分析|统计|盘点|汇总|了解|哪个|多少|最高|最低|最大|最小|趋势|对比|排名"
)
_SWITCH = re.compile(r"回到|切换到|继续刚才|刚才那个|之前的|那个任务|刚才的任务")
_CLOSE = re.compile(r"^(关闭任务|结束任务|完成了|这个做完了)[。.!！\s]*$")
_EXPLICIT_CANCEL = frozenset(
    {"取消", "算了", "不用了", "停止", "取消刚才的查询", "取消刚才的订单查询"}
)


def extract_entities(text: str, *, source_message_id: int | None = None) -> tuple[EntityRef, ...]:
    """只抽取订单号/SKU 等定位引用；数字本身不能当成订单主键。"""
    refs: list[EntityRef] = []
    for match in _ORDER.finditer(text):
        refs.append(
            EntityRef(
                kind="sales_order",
                value=match.group(0).upper(),
                source="current_message",
                source_message_id=source_message_id,
            )
        )
    for match in _SKU.finditer(text):
        refs.append(
            EntityRef(
                kind="sku",
                value=match.group(0).upper(),
                source="current_message",
                source_message_id=source_message_id,
            )
        )
    return tuple(refs)


def infer_task_type(text: str) -> str:
    if is_sku_sales_query(text):
        return "inventory.sku_sales_analysis"
    query = describe_query(text)
    if query.entity == "after_sale" or _AFTER_SALE.search(text):
        return "after_sale.analysis" if any(word in text for word in ("分析", "统计", "情况", "汇总", "趋势")) else "after_sale.query"
    if _INVENTORY.search(text) and query.entity != "sales_order":
        return "inventory.query"
    if query.entity == "sales_order" and query.shape == "RANK":
        return "sales_order.rank"
    if query.entity == "sales_order":
        return "sales_order.query"
    if query.entity == "customer":
        return "customer.query"
    return "generic"


def has_anaphora(text: str) -> bool:
    stripped = text.strip()
    return bool(_ANAPHORA.search(stripped) or _SHORT_CONTINUE.fullmatch(stripped))


def looks_complete_query(text: str) -> bool:
    return bool(_COMPLETE_QUERY.search(text.strip()))


def looks_switch(text: str) -> bool:
    return bool(_SWITCH.search(text.strip()))


def looks_close(text: str) -> bool:
    return bool(_CLOSE.fullmatch(text.strip()))


def is_explicit_cancel(text: str) -> bool:
    stripped = text.strip()
    if stripped in _EXPLICIT_CANCEL or stripped.startswith("取消本次"):
        return True
    return False


def is_business_cancel_talk(text: str) -> bool:
    """讨论取消订单/售后等业务动作，不是取消当前 Copilot 任务。"""
    stripped = text.strip()
    if is_explicit_cancel(stripped):
        return False
    return bool(re.search(r"取消.{0,8}(订单|采购|调拨|售后|申请)", stripped))


def domain_of(task_type: str) -> str:
    return task_type.split(".", 1)[0] if task_type else "generic"


def same_domain(left: str, right: str) -> bool:
    return domain_of(left) == domain_of(right) and domain_of(left) != "generic"
