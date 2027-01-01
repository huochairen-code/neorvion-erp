"""价格与费用。只用 Decimal。未知用量不得写成 0。历史费用绑定价格快照。"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from neorvion_model_gateway.types import CostBreakdown, NormalizedUsage, PricingRecord

TWOPLACE = Decimal("0.00000001")


def as_decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except Exception:
        return None


def quantize(amount: Decimal | None) -> Decimal | None:
    if amount is None:
        return None
    return amount.quantize(TWOPLACE, rounding=ROUND_HALF_UP)


def estimate_ceiling(
    usage: NormalizedUsage,
    pricing: PricingRecord | None,
    *,
    max_output_tokens: int | None = None,
    image_count: int | None = None,
    rerank_documents: int | None = None,
) -> CostBreakdown:
    """调用前的费用上限。缺价格或未知用量时金额为 None。"""
    if pricing is None:
        return CostBreakdown(
            amount=None,
            currency=None,
            cost_source="UNKNOWN",
            pricing_version=None,
            usage_source=usage.usage_source,
            uncertain=True,
            note="缺少价格快照",
        )
    unit = Decimal(pricing.unit_quantity or 1)
    total = Decimal("0")
    known = False
    if pricing.input_price is not None and usage.input_tokens is not None:
        total += Decimal(usage.input_tokens) * pricing.input_price / unit
        known = True
    output = usage.output_tokens if usage.output_tokens is not None else max_output_tokens
    if pricing.output_price is not None and output is not None:
        total += Decimal(output) * pricing.output_price / unit
        known = True
    if pricing.cached_input_price is not None and usage.cached_tokens is not None:
        total += Decimal(usage.cached_tokens) * pricing.cached_input_price / unit
        known = True
    if pricing.input_price is not None and usage.embedding_tokens is not None:
        total += Decimal(usage.embedding_tokens) * pricing.input_price / unit
        known = True
    docs = usage.rerank_documents if usage.rerank_documents is not None else rerank_documents
    if pricing.rerank_price is not None and docs is not None:
        total += Decimal(docs) * pricing.rerank_price
        known = True
    images = usage.image_count if usage.image_count is not None else image_count
    if pricing.image_price is not None and images is not None:
        total += Decimal(images) * pricing.image_price
        known = True
    if not known:
        return CostBreakdown(
            amount=None,
            currency=pricing.currency,
            cost_source="UNKNOWN",
            pricing_version=pricing.pricing_version,
            usage_source=usage.usage_source,
            uncertain=True,
            note="用量未知，不能计算费用上限",
        )
    return CostBreakdown(
        amount=quantize(total),
        currency=pricing.currency,
        cost_source="PRICE_TABLE",
        pricing_version=pricing.pricing_version,
        usage_source=usage.usage_source,
        uncertain=usage.usage_source != "PROVIDER",
        note="按价格表估算，不等于供应商账单",
    )


def settle_cost(usage: NormalizedUsage, pricing: PricingRecord | None) -> CostBreakdown:
    if usage.usage_source == "UNKNOWN":
        return CostBreakdown(
            amount=None,
            currency=pricing.currency if pricing else None,
            cost_source="UNKNOWN",
            pricing_version=pricing.pricing_version if pricing else None,
            usage_source="UNKNOWN",
            uncertain=True,
            note="未知用量不得记为 0",
        )
    return estimate_ceiling(usage, pricing)


def add_same_currency(amounts: list[tuple[Decimal | None, str | None]]) -> tuple[Decimal | None, str | None, str]:
    """不同币种不得直接相加。"""
    known = [(amount, currency) for amount, currency in amounts if amount is not None and currency]
    if not known:
        return None, None, "无已知金额"
    currencies = {item[1] for item in known}
    if len(currencies) > 1:
        return None, None, "跨币种金额不可直接汇总"
    total = sum((item[0] for item in known), Decimal("0"))
    return quantize(total), next(iter(currencies)), "OK"
