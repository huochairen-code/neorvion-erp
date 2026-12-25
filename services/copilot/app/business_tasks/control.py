"""识别明确的对话控制操作，不把 ERP 业务取消或参数修改当作任务关闭。"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

_CANCEL = re.compile(r"^(?:取消|算了|不用了|停止|cancel|取消(?:刚才的|当前|本次)(?:任务|查询|订单查询|补参|参数收集)|停止(?:当前|本次)(?:任务|查询|补参|参数收集))$", re.I)
_RESTART = re.compile(r"^(?:重新开始|换一个(?:任务|问题)?|重新来(?:一次)?|开始新任务)(?:[：:，,；;。\s]+(.*))?$", re.S)
_REPLACE = re.compile(r"^(?:算了|不用了|取消(?:当前|本次)(?:任务|查询|补参))[，,；;：:\s]+(.+)$", re.S)
_FEEDBACK = re.compile(r"^(?:傻不愣登的|答非所问|你(?:理解错了|没听懂|搞错了)|不是我问的|你答错了)$")
_ORDER_DENIAL = re.compile(r"(?:不是(?:要|想)?(?:问|查|查询|分析|审查|补充)?(?:销售)?订单|不是(?:订单主键|order_id)|不(?:是|要)(?:销售)?订单)", re.I)
_SKU_DENIAL = re.compile(r"(?:不是(?:要|想)?(?:问|查|查询|分析|补充)?(?:库存|sku)|不需要(?:sku|库存))", re.I)


@dataclass(frozen=True, slots=True)
class TaskControl:
    kind: Literal["CANCEL", "RESTART", "REPLACE", "CORRECT", "FEEDBACK"]
    goal: str = ""


def task_control(text: str, missing_fields: tuple[str, ...] | list[str] = ()) -> TaskControl | None:
    """只识别明确控制话术；纠正必须与当前缺失字段冲突，反馈不等于授权取消。"""
    clean = text.strip().rstrip("！!。.?？").strip()
    if _CANCEL.fullmatch(clean):
        return TaskControl("CANCEL")
    replacement = _REPLACE.fullmatch(clean)
    if replacement:
        return TaskControl("REPLACE", replacement.group(1).strip())
    restart = _RESTART.fullmatch(clean)
    if restart:
        goal = (restart.group(1) or "").strip()
        return TaskControl("REPLACE", goal) if goal else TaskControl("RESTART")
    # 常见没有标点的明确重开句；不匹配“重新开始订单审核流程”等业务描述。
    inline = re.match(r"^(?:重新开始|换一个任务)(帮我|请|查询|查一下|查看|分析|统计)(.+)$", clean)
    if inline:
        return TaskControl("REPLACE", inline.group(1) + inline.group(2))
    fields = {field.rsplit(".", 1)[-1] for field in missing_fields}
    if ("order_id" in fields and _ORDER_DENIAL.search(clean)) or (fields & {"sku", "sku_code"} and _SKU_DENIAL.search(clean)):
        alternative = re.search(r"(?:而是|我(?:要|想)的是)[：:，,\s]*(.+)$", clean)
        if alternative and re.match(r"(?:帮我|请)?(?:查询|查一下|查看|分析|统计|看看|看下)", alternative.group(1)):
            return TaskControl("REPLACE", alternative.group(1))
        return TaskControl("CORRECT", clean)
    if _FEEDBACK.fullmatch(clean):
        return TaskControl("FEEDBACK")
    return None


def is_task_cancel(text: str) -> bool:
    control = task_control(text)
    return control is not None and control.kind in {"CANCEL", "RESTART"}
