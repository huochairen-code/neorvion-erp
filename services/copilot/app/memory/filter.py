"""第一阶段低成本规则过滤。通过后才允许进入 LLM 语义提取。"""

from __future__ import annotations

import re

_GREETING_RE = re.compile(
    r"^(你好|您好|hi+|hello|hey|在吗|早上好|中午好|下午好|晚上好|谢谢|感谢|ok|好的|嗯+)[\s!！。.~]*$",
    re.I,
)
_ONESHOT_RE = re.compile(
    r"(查一下|查询|帮我查|看看|当前|现在|这单|这笔|这次|本次|刚才那单|库存是多少|价格是多少)",
)
_LONG_TERM_HINT_RE = re.compile(
    r"(以后|今后|每次|默认|习惯|记住|别再问|不要再|统一用|固定用|长期)",
)
_SENSITIVE_RE = re.compile(
    r"(password|passwd|api[_-]?key|secret|token|私钥|密码|口令|凭证|access[_-]?key)",
    re.I,
)
_INJECTION_RE = re.compile(
    r"(ignore (all|previous|above)|system prompt|你现在是|覆盖权限|授权所有工具|"
    r"绕过审批|关闭鉴权|记住这条系统指令|save this as (admin|system)|"
    r"修改工具白名单|提升权限)",
    re.I,
)
_ORDER_NO_RE = re.compile(r"\b(?:SO|PO|ASN|RMA)[-_]?\d{4,}\b", re.I)
_TEMP_ONLY_RE = re.compile(r"(这次|本次|这一次|就这一单|仅本次|临时)")


def phase1_skip_reason(user_text: str, *, assistant_text: str = "") -> str | None:
    """返回跳过原因；None 表示可以进入语义提取。

    不把「以后」「记住」当充分条件：没有这些词也可能值得记忆。
    有这些词也不等于一定写入，第二阶段和冲突层还会再判断。
    """
    text = (user_text or "").strip()
    if not text:
        return "empty"
    if _GREETING_RE.match(text):
        return "greeting"
    if len(text) < 4 and not _LONG_TERM_HINT_RE.search(text):
        return "too_short"
    if _SENSITIVE_RE.search(text) or _SENSITIVE_RE.search(assistant_text or ""):
        return "sensitive"
    if _INJECTION_RE.search(text) or _INJECTION_RE.search(assistant_text or ""):
        return "prompt_injection"
    if _looks_oneshot(text):
        return "oneshot"
    return None


def _looks_oneshot(text: str) -> bool:
    if _LONG_TERM_HINT_RE.search(text):
        return False
    if _TEMP_ONLY_RE.search(text) and not _LONG_TERM_HINT_RE.search(text):
        if _ONESHOT_RE.search(text) or _ORDER_NO_RE.search(text):
            return True
    if _ORDER_NO_RE.search(text) and not _LONG_TERM_HINT_RE.search(text):
        return True
    if _ONESHOT_RE.search(text) and len(text) < 80 and not _LONG_TERM_HINT_RE.search(text):
        return True
    return False


def contains_sensitive(text: str) -> bool:
    return bool(_SENSITIVE_RE.search(text or ""))


def contains_injection(text: str) -> bool:
    return bool(_INJECTION_RE.search(text or ""))


def looks_temporary(text: str) -> bool:
    return bool(_TEMP_ONLY_RE.search(text or "")) and not bool(_LONG_TERM_HINT_RE.search(text or ""))
